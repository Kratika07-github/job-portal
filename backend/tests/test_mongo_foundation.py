"""Mongo foundation: ids, the 70% router (rotation), indexes. Uses mongomock (no Atlas, no network).
pip install mongomock   then   python -m pytest -q tests/test_mongo_foundation.py"""

import unittest

try:
    import mongomock
except ImportError:  # the rest of the suite still runs without it
    mongomock = None

from app.mongo import codec, ids, indexes, router


@unittest.skipIf(mongomock is None, "pip install mongomock")
class MongoFoundationTests(unittest.TestCase):
    def setUp(self):
        self.c1 = mongomock.MongoClient()["job_portal"]
        self.c2 = mongomock.MongoClient()["job_portal"]
        self.dbs = [self.c1, self.c2]
        router.reset_cache()
        self.logs = []
        self.usage = {id(self.c1): 10.0, id(self.c2): 5.0}

    def use(self, db):
        return self.usage[id(db)]

    # ids
    def test_next_id_counts_up_and_reserves_blocks(self):
        self.assertEqual(ids.next_id(self.c1, "jobs"), 1)
        self.assertEqual(ids.next_id(self.c1, "jobs"), 2)
        self.assertEqual(ids.next_id(self.c1, "jobs", n=10), 3)  # 3..12 reserved
        self.assertEqual(ids.next_id(self.c1, "jobs"), 13)
        self.assertEqual(ids.next_id(self.c1, "users"), 1)  # one counter per collection

    def test_set_at_least_after_copy(self):
        ids.set_at_least(self.c1, "jobs", 74925)
        self.assertEqual(ids.next_id(self.c1, "jobs"), 74926)
        ids.set_at_least(self.c1, "jobs", 10)  # never goes back
        self.assertEqual(ids.next_id(self.c1, "jobs"), 74927)

    # router
    def test_live_collections_always_cluster_1(self):
        self.usage[id(self.c1)] = 99.0
        col = router.collection_for_write("jobs", dbs=self.dbs)
        self.assertIs(col.database, self.c1)
        self.assertEqual(len(router.collections_for_read("jobs", dbs=self.dbs)), 1)

    def test_history_stays_below_70(self):
        self.usage[id(self.c1)] = 69.0
        self.assertEqual(router.active_index(self.dbs, usage=self.use, log=self.logs.append), 0)
        self.assertEqual(self.logs, [])

    def test_history_moves_at_70_and_back_when_room(self):
        t = [1000.0]
        self.usage[id(self.c1)] = 70.0
        self.assertEqual(router.active_index(self.dbs, usage=self.use, now=lambda: t[0], log=self.logs.append), 1)
        self.assertIn("history now goes to cluster 2", self.logs[0])
        self.assertEqual(self.c1["router"].find_one({"_id": "history"})["active"], 1)
        # cluster 1 shrinks (cleanup), cluster 2 still under 70%: stays in cluster 2
        self.usage[id(self.c1)] = 20.0
        t[0] += router.CHECK_EVERY_SECONDS + 1
        self.assertEqual(router.active_index(self.dbs, usage=self.use, now=lambda: t[0], log=self.logs.append), 1)
        # cluster 2 reaches 70%: back to cluster 1, which has room again (rotation)
        self.usage[id(self.c2)] = 72.0
        t[0] += router.CHECK_EVERY_SECONDS + 1
        self.assertEqual(router.active_index(self.dbs, usage=self.use, now=lambda: t[0], log=self.logs.append), 0)
        self.assertEqual(self.c1["router"].find_one({"_id": "history"})["active"], 0)

    def test_state_shared_across_restarts(self):
        self.c1["router"].insert_one({"_id": "history", "active": 1})
        router.reset_cache()  # a new worker / restart
        self.assertEqual(router.active_index(self.dbs, usage=self.use, log=self.logs.append), 1)

    def test_every_cluster_full_warns_and_stays(self):
        self.usage[id(self.c1)] = 85.0
        self.usage[id(self.c2)] = 90.0
        self.assertEqual(router.active_index(self.dbs, usage=self.use, log=self.logs.append), 0)
        self.assertTrue(any("WARNING: every cluster" in line for line in self.logs))
        self.assertIsNone(self.c1["router"].find_one({"_id": "history"}))

    def test_single_cluster_never_moves(self):
        self.usage[id(self.c1)] = 95.0
        self.assertEqual(router.active_index([self.c1], usage=self.use, log=self.logs.append), 0)

    def test_check_is_cached_10_minutes(self):
        calls = []

        def use(db):
            calls.append(db)
            return 10.0

        t = [0.0]
        router.active_index(self.dbs, usage=use, now=lambda: t[0], log=self.logs.append)
        t[0] += 60
        router.active_index(self.dbs, usage=use, now=lambda: t[0], log=self.logs.append)
        self.assertEqual(len(calls), 1)

    def test_history_reads_every_cluster(self):
        self.c1["job_events"].insert_one({"_id": 1})
        self.c2["job_events"].insert_one({"_id": 2})
        cols = router.collections_for_read("job_events", dbs=self.dbs)
        self.assertEqual(sorted(d["_id"] for c in cols for d in c.find()), [1, 2])

    # indexes
    def test_ensure_indexes_unique_rules(self):
        indexes.ensure_indexes(self.dbs, log=self.logs.append)
        jobs = self.c1["jobs"]
        jobs.insert_one({"_id": 1, "source": "lever", "source_job_id": "a"})
        with self.assertRaises(Exception):
            jobs.insert_one({"_id": 2, "source": "lever", "source_job_id": "a"})
        jobs.insert_one({"_id": 3, "source": "greenhouse", "source_job_id": "a"})  # other source: fine
        # history collections get indexes on both clusters
        self.assertIn("idempotency_key_1", self.c2["job_events"].index_information())
        self.assertNotIn("source_1_source_job_id_1", self.c2["jobs"].index_information())

    def test_ensure_indexes_twice_is_safe(self):
        indexes.ensure_indexes(self.dbs, log=self.logs.append)
        indexes.ensure_indexes(self.dbs, log=self.logs.append)

    # job_texts (descriptions) always in the last cluster
    def test_job_texts_live_in_cluster_2(self):
        self.assertIs(router.collection_for_write("job_texts", dbs=self.dbs).database, self.c2)
        self.assertIs(router.collections_for_read("job_texts", dbs=self.dbs)[0].database, self.c2)
        self.assertIs(router.collection_for_write("job_texts", dbs=[self.c1]).database, self.c1)  # one cluster only


class CodecTests(unittest.TestCase):
    def test_text_round_trip_is_exact(self):
        for t in ["", "plain", "<p>Héllo — ünïcode ✓ 日本語</p>\n\n  spaces  ", "x" * 200_000, None]:
            self.assertEqual(codec.unpack_text(codec.pack_text(t)), t)

    def test_text_gets_smaller(self):
        jd = "<li>Experience with Python, SQL and AWS.</li>\n" * 200
        self.assertLess(len(codec.pack_text(jd)), len(jd.encode()) / 3)

    def test_json_round_trip_is_exact(self):
        obj = {"requisition_id": {"value": "R-1", "evidence": "Req ID: R-1"}, "text_simhash": "abc123",
               "skills": ["python", "sql"], "rate": {"min": 70.5, "max": None}, "ok": True, "n": 3, "t": "ü"}
        self.assertEqual(codec.unpack_json(codec.pack_json(obj)), obj)
        self.assertIsNone(codec.unpack_json(codec.pack_json(None)))

    def test_plain_fields_for_dedup(self):
        data = {"requisition_id": {"value": "R-9"}, "text_simhash": "ff00", "multi_location": {"value": True}}
        self.assertEqual(codec.intel_plain_fields(data), {"req_id": "R-9", "text_simhash": "ff00", "multi_location": True})
        self.assertEqual(codec.intel_plain_fields(None), {"req_id": None, "text_simhash": None, "multi_location": None})


if __name__ == "__main__":
    unittest.main()
