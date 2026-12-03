"""app/mongo/move_history.py on mongomock. python -m pytest -q tests/test_move_history.py"""

from app.mongo import move_history, router
from tests.test_mongo_radar import MongoTestCase


class MoveHistoryTests(MongoTestCase):
    def test_moves_history_keeps_live_and_conflicts(self):
        self.c1["job_events"].insert_many([{"_id": i, "event_type": "job.discovered", "idempotency_key": f"k{i}"}
                                           for i in range(1, 2501)])
        self.c1["audit_log"].insert_one({"_id": 1, "action": "x"})
        self.c1["jobs"].insert_one({"_id": 1, "title": "live"})
        self.c2["job_events"].insert_one({"_id": 7, "event_type": "other", "idempotency_key": "other"})  # same _id, other content: kept
        self.c2["job_events"].insert_one({"_id": 8, "event_type": "job.discovered", "idempotency_key": "k8"})  # an earlier partial run
        self.c1["router"].insert_one({"_id": "history", "active": 1})

        names = {r["collection"] for r in move_history.plan(self.dbs)}
        self.assertEqual(names, {"job_events", "audit_log"})
        out = move_history.move(self.dbs, log=self.log)
        self.assertEqual(out["job_events"], {"moved": 2499, "kept": 1, "stopped": None})
        self.assertEqual([d["_id"] for d in self.c1["job_events"].find()], [7])
        self.assertEqual(self.c2["job_events"].count_documents({}), 2500)
        self.assertEqual(self.c1["audit_log"].count_documents({}), 0)
        self.assertEqual(self.c1["jobs"].count_documents({}), 1)  # live data is never moved
        # reads see every document once (apart from the conflicting one, which was there twice before too)
        total = sum(c.count_documents({}) for c in router.collections_for_read("job_events", dbs=self.dbs))
        self.assertEqual(total, 2501)

    def test_only_and_stops_at_the_target_limit(self):
        self.c1["job_events"].insert_one({"_id": 1})
        self.c1["audit_log"].insert_one({"_id": 1})
        out = move_history.move(self.dbs, only=["audit_log"], log=self.log)
        self.assertEqual(list(out), ["audit_log"])
        self.assertEqual(self.c1["job_events"].count_documents({}), 1)
        out = move_history.move(self.dbs, usage=lambda db: 95.0, log=self.log)
        self.assertTrue(out["job_events"]["stopped"])
        self.assertEqual(self.c1["job_events"].count_documents({}), 1)

    def test_one_cluster_does_nothing(self):
        self.c1["job_events"].insert_one({"_id": 1})
        self.assertEqual(move_history.move([self.c1], log=self.log), {})
        self.assertEqual(self.c1["job_events"].count_documents({}), 1)


class MoveAssessmentsTests(MongoTestCase):
    def test_assessments_read_both_write_last_one_copy(self):
        from app.mongo import assessments

        self.c1["job_assessments"].insert_many([{"_id": 1, "classification": "Eligible"},
                                                {"_id": 2, "classification": "Restricted"}])
        self.assertEqual(assessments.find_one(1)["classification"], "Eligible")
        self.assertEqual(assessments.counts("classification"), {"Eligible": 1, "Restricted": 1})
        # Agent 3 writes job 2 again: last cluster, and the cluster 1 copy goes
        assessments.write_collection().replace_one({"_id": 2}, {"_id": 2, "classification": "Likely"}, upsert=True)
        assessments.after_write([2])
        self.assertIsNone(self.c1["job_assessments"].find_one({"_id": 2}))
        self.assertEqual(assessments.by_ids([1, 2], {"classification": 1})[2]["classification"], "Likely")
        self.assertEqual(sorted(assessments.ids_where({"classification": {"$in": ["Eligible", "Likely"]}})), [1, 2])
        self.assertEqual(assessments.count(), 2)

    def test_move_to_last_newer_copy_wins(self):
        from app.mongo import assessments

        self.c1["job_assessments"].insert_many([{"_id": i, "classification": "Review"} for i in range(1, 1501)])
        self.c2["job_assessments"].insert_one({"_id": 5, "classification": "Eligible"})  # newer, written after
        out = move_history.move_to_last(self.dbs, "job_assessments", log=self.log)
        self.assertEqual(out["moved"], 1500)
        self.assertEqual(self.c1["job_assessments"].count_documents({}), 0)
        self.assertEqual(self.c2["job_assessments"].count_documents({}), 1500)
        self.assertEqual(assessments.find_one(5)["classification"], "Eligible")

    def test_guard_step_moves_at_most_max_docs(self):
        self.c1["job_events"].insert_many([{"_id": i, "idempotency_key": f"k{i}"} for i in range(1, 3001)])
        out = move_history.move(self.dbs, max_docs=1000, log=self.log)
        self.assertEqual(out["job_events"]["moved"], 1000)
        self.assertEqual(self.c1["job_events"].count_documents({}), 2000)
