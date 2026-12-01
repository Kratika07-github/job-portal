"""Agent 1 on MongoDB (app/mongo/radar.py + service / events / cleanup / scheduler), on mongomock: no Atlas,
no network. pip install mongomock   then   python -m pytest -q tests/test_mongo_radar.py"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

try:
    import mongomock
except ImportError:
    mongomock = None

from app.mongo import codec, router

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def _bulk_write(self, requests, ordered=True, **_):
    """mongomock's bulk_write does not accept new pymongo operations: apply them one by one, like Atlas would."""
    from pymongo import DeleteOne, InsertOne, ReplaceOne, UpdateOne
    from pymongo.errors import BulkWriteError, DuplicateKeyError

    errors = []
    for i, op in enumerate(requests):
        try:
            if isinstance(op, InsertOne):
                self.insert_one(dict(op._doc))
            elif isinstance(op, ReplaceOne):
                self.replace_one(op._filter, op._doc, upsert=bool(op._upsert))
            elif isinstance(op, UpdateOne):
                self.update_one(op._filter, op._doc, upsert=bool(op._upsert))
            elif isinstance(op, DeleteOne):
                self.delete_one(op._filter)
            else:
                raise NotImplementedError(type(op).__name__)
        except DuplicateKeyError as exc:
            errors.append({"index": i, "code": 11000, "errmsg": str(exc), "op": getattr(op, "_doc", None)})
            if ordered:
                break
    if errors:
        raise BulkWriteError({"writeErrors": errors, "nInserted": 0})


def job(sid, title="Data Engineer", desc="<p>Python and SQL</p>", **extra):
    row = {"source_job_id": sid, "title": title, "company": "Acme", "location_raw": "Austin, TX",
           "countries_allowed": None, "timezones": None, "employment_type": "Contract", "seniority": None,
           "salary_min": None, "salary_max": None, "currency": None, "salary_period": None, "workplace_type": "remote",
           "tags": "python", "description": desc, "job_url": f"https://x/{sid}", "apply_url": None,
           "posted_at": NOW - timedelta(days=1)}
    row.update(extra)
    return row


@unittest.skipIf(mongomock is None, "pip install mongomock")
class MongoTestCase(unittest.TestCase):
    def setUp(self):
        self.c1 = mongomock.MongoClient(tz_aware=True)["job_portal"]
        self.c2 = mongomock.MongoClient(tz_aware=True)["job_portal"]
        self.dbs = [self.c1, self.c2]
        router.reset_cache()
        patches = [mock.patch("app.mongo.client.cluster_dbs", return_value=self.dbs),
                   mock.patch("app.mongo.router.usage_pct", return_value=10.0),
                   mock.patch("mongomock.collection.Collection.bulk_write", _bulk_write),
                   # the S3 archive status depends on backend/.env: off in tests (tests/test_archive.py tests it)
                   mock.patch("app.archive.s3.health", return_value=None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        from app.mongo.indexes import ensure_indexes

        ensure_indexes(self.dbs, log=lambda *_: None)
        self.logs = []

    def log(self, msg):
        self.logs.append(msg)


class UpsertTests(MongoTestCase):
    def test_new_jobs_get_ids_texts_and_events(self):
        from app.mongo import ids, radar

        ids.set_at_least(self.c1, "jobs", 100)
        new, updated, changed = radar.upsert_jobs("lever", [job("acme:1"), job("acme:2", desc=None)], NOW, run_id=7)
        self.assertEqual((new, updated, changed), (2, 0, 0))
        j1 = self.c1["jobs"].find_one({"source_job_id": "acme:1"})
        self.assertEqual((j1["_id"], j1["id"]), (101, 101))
        self.assertEqual(j1["board_slug"], "acme")
        self.assertNotIn("description", j1)
        self.assertEqual(j1["first_seen_at"], NOW)
        self.assertEqual(j1["job_type"], "contract")
        # description: compressed in cluster 2, exact text back
        self.assertEqual(codec.unpack_text(self.c2["job_texts"].find_one({"_id": 101})["z"]), "<p>Python and SQL</p>")
        self.assertIsNone(self.c2["job_texts"].find_one({"_id": 102}))  # no description: no text
        self.assertIsNone(self.c1["job_texts"].find_one({"_id": 101}))
        ev = list(self.c1["job_events"].find({"event_type": "job.discovered"}))
        self.assertEqual(sorted(e["job_id"] for e in ev), [101, 102])
        self.assertEqual({e["run_id"] for e in ev}, {7})

    def test_update_keeps_first_seen_and_detects_changes(self):
        from app.mongo import radar

        radar.upsert_jobs("lever", [job("acme:1"), job("acme:2")], NOW)
        later = NOW + timedelta(hours=2)
        new, updated, changed = radar.upsert_jobs(
            "lever", [job("acme:1", title="Senior Data Engineer", desc="<p>New text</p>"), job("acme:2")], later)
        self.assertEqual((new, updated, changed), (0, 2, 1))
        j1 = self.c1["jobs"].find_one({"source_job_id": "acme:1"})
        self.assertEqual(j1["first_seen_at"], NOW)
        self.assertEqual(j1["last_seen_at"], later)
        self.assertEqual(j1["title"], "Senior Data Engineer")
        self.assertEqual(codec.unpack_text(self.c2["job_texts"].find_one({"_id": j1["_id"]})["z"]), "<p>New text</p>")
        ch = self.c1["job_events"].find_one({"event_type": "job.changed"})
        self.assertEqual(set(ch["payload"]["changes"]), {"title", "description"})
        self.assertEqual(self.c1["jobs"].count_documents({}), 2)

    def test_description_removed_deletes_text(self):
        from app.mongo import radar

        radar.upsert_jobs("lever", [job("acme:1")], NOW)
        radar.upsert_jobs("lever", [job("acme:1", desc=None)], NOW)
        self.assertEqual(self.c2["job_texts"].count_documents({}), 0)

    def test_copied_jobs_without_desc_hash_use_the_stored_text(self):
        from app.mongo import radar

        # like a job copied from Postgres: no desc_hash / board_slug yet
        self.c1["jobs"].insert_one({**{k: v for k, v in job("acme:9").items() if k != "description"},
                                    "_id": 9, "id": 9, "source": "lever", "first_seen_at": NOW, "last_seen_at": NOW})
        self.c2["job_texts"].insert_one({"_id": 9, "z": codec.pack_text("<p>Python and SQL</p>")})
        self.assertEqual(radar.upsert_jobs("lever", [job("acme:9")], NOW), (0, 1, 0))  # same text: no change
        self.assertEqual(self.c1["job_events"].count_documents({"event_type": "job.changed"}), 0)

    def test_events_are_written_once(self):
        from app.mongo import radar

        e = {"event_type": "source.sync.completed", "source": "lever", "source_job_id": None, "company": None,
             "payload": {}, "run_id": 1, "idempotency_key": "source.sync.completed:1"}
        radar.write_events([e])
        radar.write_events([dict(e)])
        self.assertEqual(self.c1["job_events"].count_documents({}), 1)


class BoardsAndSeenTests(MongoTestCase):
    def test_due_boards_order_and_save(self):
        from app.mongo import radar

        self.c1["ats_boards"].insert_many([
            {"_id": 1, "id": 1, "provider": "lever", "slug": "a", "status": "verified", "enabled": True,
             "last_synced_at": NOW},
            {"_id": 2, "id": 2, "provider": "lever", "slug": "b", "status": "verified", "enabled": True,
             "last_synced_at": None},
            {"_id": 3, "id": 3, "provider": "lever", "slug": "c", "status": "not_found", "enabled": False},
        ])
        boards = radar.due_boards("lever")
        self.assertEqual([b.slug for b in boards], ["b", "a"])  # never fetched first
        boards[0].last_synced_at = NOW
        boards[1].status, boards[1].enabled = "not_found", False
        self.assertEqual(radar.save_boards(boards), 2)
        self.assertFalse(self.c1["ats_boards"].find_one({"_id": 1})["enabled"])
        self.assertEqual(radar.due_boards("lever", max_boards=1)[0].slug, "b")

    def test_mark_seen_and_unchanged_boards(self):
        from app.mongo import radar

        radar.upsert_jobs("lever", [job("acme:1"), job("acme:2"), job("beta:1")], NOW)
        later = NOW + timedelta(hours=1)
        radar.mark_boards_seen("lever", ["acme"], later)
        radar.mark_seen("lever", ["beta:1"], later + timedelta(hours=1))
        seen = {d["source_job_id"]: d["last_seen_at"] for d in self.c1["jobs"].find()}
        self.assertEqual(seen["acme:1"], later)
        self.assertEqual(seen["acme:2"], later)
        self.assertEqual(seen["beta:1"], later + timedelta(hours=1))

    def test_known_ids_include_skipped(self):
        from app.mongo import radar

        radar.upsert_jobs("workday", [job("acme:1")], NOW)
        radar.remember_skipped([{"source": "workday", "source_job_id": "acme:7", "reason": "language:de",
                                 "created_at": NOW}])
        radar.remember_skipped([{"source": "workday", "source_job_id": "acme:7", "reason": "language:de",
                                 "created_at": NOW}])  # twice: kept once
        self.assertEqual(radar.known_ids("workday"), {"acme": {"1", "7"}})
        self.assertEqual(self.c1["skipped_jobs"].count_documents({}), 1)


class CleanupTests(MongoTestCase):
    def test_old_jobs_go_with_text_intel_and_assessment(self):
        from app.mongo import radar

        radar.upsert_jobs("lever", [job("acme:old", posted_at=NOW - timedelta(days=9)),
                                    job("acme:new", posted_at=NOW - timedelta(days=1)),
                                    job("acme:nodate", posted_at=None)], NOW - timedelta(days=8))
        ids_of = {d["source_job_id"]: d["_id"] for d in self.c1["jobs"].find()}
        for jid in ids_of.values():
            self.c1["job_intel"].insert_one({"_id": jid, "job_id": jid})
            self.c1["job_assessments"].insert_one({"_id": jid, "job_id": jid})
        self.assertEqual(radar.count_old_jobs(4, NOW), {"lever": 2})  # old by date + no date, first seen 8 days ago
        self.assertEqual(radar.delete_old_jobs(4, NOW), 2)
        left = ids_of["acme:new"]
        self.assertEqual([d["_id"] for d in self.c1["jobs"].find()], [left])
        self.assertEqual([d["_id"] for d in self.c2["job_texts"].find()], [left])
        self.assertEqual([d["_id"] for d in self.c1["job_intel"].find()], [left])
        self.assertEqual([d["_id"] for d in self.c1["job_assessments"].find()], [left])

    def test_old_events_and_skipped_go_from_every_cluster(self):
        from app.mongo import radar

        for db in self.dbs:
            db["job_events"].insert_many([{"_id": 1, "idempotency_key": "a", "created_at": NOW - timedelta(days=20)},
                                          {"_id": 2, "idempotency_key": "b", "created_at": NOW}])
        self.assertEqual(radar.delete_old_events(14, NOW), 2)
        self.assertEqual(sum(db["job_events"].count_documents({}) for db in self.dbs), 2)
        self.c1["skipped_jobs"].insert_one({"_id": 1, "source": "x", "source_job_id": "1", "created_at": NOW - timedelta(days=30)})
        self.assertEqual(radar.delete_old_skipped(14, NOW), 1)


class RunsAndSchedulerTests(MongoTestCase):
    def add_source(self, name, **kw):
        self.c1["sources"].insert_one({"_id": len(list(self.c1["sources"].find())) + 1, "name": name, "enabled": True,
                                       "access_status": "approved", "status": "idle", **kw})

    def test_runs_across_clusters_and_backoff(self):
        from app import scheduler
        from app.mongo import radar

        self.add_source("lever")
        self.c1["sync_runs"].insert_many([{"_id": 1, "source": "lever", "status": "failed", "started_at": NOW - timedelta(hours=5)},
                                          {"_id": 2, "source": "lever", "status": "failed", "started_at": NOW - timedelta(hours=4)}])
        self.c2["sync_runs"].insert_one({"_id": 3, "source": "lever", "status": "failed", "started_at": NOW - timedelta(hours=3)})
        self.assertEqual([r["_id"] for r in radar.recent_runs("lever", 3)], [3, 2, 1])
        row = scheduler.plan(None, {"lever": 2}, now=NOW)[0]
        self.assertTrue(row["backoff"])  # 3 failures: waits 4 hours instead of 2
        self.assertFalse(row["due"])

    def test_interrupted_runs(self):
        from app.mongo import radar

        self.add_source("lever", status="running")
        self.add_source("greenhouse", status="running")
        self.c1["sync_runs"].insert_many([
            {"_id": 1, "source": "lever", "status": "running", "started_at": NOW - timedelta(hours=5)},
            {"_id": 2, "source": "greenhouse", "status": "running", "started_at": NOW - timedelta(minutes=5)}])
        self.assertEqual(radar.mark_interrupted(timedelta(hours=3), NOW), 1)
        self.assertEqual(self.c1["sync_runs"].find_one({"_id": 1})["status"], "failed")
        self.assertEqual(self.c1["sources"].find_one({"name": "lever"})["status"], "failed")
        self.assertEqual(self.c1["sources"].find_one({"name": "greenhouse"})["status"], "running")  # still going

    def test_sync_one_end_to_end(self):
        from app.ingest import service
        from app.ingest.connectors import FetchOptions

        self.add_source("fakeboard")
        jobs = [{"id": "1", "title": "SAP Consultant"}, {"id": "2", "title": "Java Developer"}]

        def fetch(session, opts):
            return {"jobs": jobs}, jobs

        def normalise(j):
            return job(j["id"], title=j["title"])

        with mock.patch.dict(service.CONNECTORS, {"fakeboard": (fetch, normalise)}), \
                mock.patch.object(service, "write_raw", return_value="raw.json"), \
                mock.patch.object(service, "cleanup_raw"):
            run = service._sync_one("fakeboard", FetchOptions(user_agent="test", ats_posted_within_days=0), self.log)
            again = service._sync_one("fakeboard", FetchOptions(user_agent="test", ats_posted_within_days=0), self.log)
        self.assertEqual((run.status, run.jobs_new, run.jobs_updated), ("ok", 2, 0))
        self.assertEqual((again.jobs_new, again.jobs_updated), (0, 2))
        stored = self.c1["sync_runs"].find_one({"_id": run.id})
        self.assertEqual((stored["status"], stored["jobs_fetched"]), ("ok", 2))
        self.assertNotIn("_changed", stored)
        src = self.c1["sources"].find_one({"name": "fakeboard"})
        self.assertEqual((src["status"], src["last_job_count"], src["failure_count"]), ("ok", 2, 0))
        self.assertEqual(self.c1["jobs"].count_documents({"source": "fakeboard"}), 2)
        self.assertNotIn("raw", self.c1["jobs"].find_one({"source": "fakeboard"}))
        self.assertEqual(self.c1["job_events"].count_documents({"event_type": "source.sync.completed"}), 2)

    def test_sync_one_failure_is_recorded(self):
        from app.ingest import service
        from app.ingest.connectors import FetchOptions

        self.add_source("fakeboard", failure_count=1)

        def fetch(session, opts):
            raise RuntimeError("site down")

        with mock.patch.dict(service.CONNECTORS, {"fakeboard": (fetch, lambda j: j)}):
            run = service._sync_one("fakeboard", FetchOptions(user_agent="test"), self.log)
        self.assertEqual(run.status, "failed")
        src = self.c1["sources"].find_one({"name": "fakeboard"})
        self.assertEqual((src["status"], src["failure_count"]), ("failed", 2))
        self.assertIn("site down", self.c1["sync_runs"].find_one({"_id": run.id})["error"])


class SetupTests(MongoTestCase):
    def test_backfill_board_slug_and_desc_hash(self):
        from app.ingest.events import text_hash
        from app.mongo.setup import backfill

        self.c1["jobs"].insert_many([{"_id": 1, "source": "lever", "source_job_id": "acme:1"},
                                     {"_id": 2, "source": "remoteok", "source_job_id": "12345"}])
        self.c2["job_texts"].insert_one({"_id": 1, "z": codec.pack_text("Hello  World")})
        done = backfill(self.dbs, log=self.log)
        self.assertEqual(done, {"board_slug": 2, "desc_hash": 2, "search_key": 2})
        j1, j2 = self.c1["jobs"].find_one({"_id": 1}), self.c1["jobs"].find_one({"_id": 2})
        self.assertEqual((j1["board_slug"], j1["desc_hash"]), ("acme", text_hash("hello world")))
        self.assertIsNone(j2["desc_hash"])
        self.assertEqual(backfill(self.dbs, log=self.log), {"board_slug": 0, "desc_hash": 0, "search_key": 0})  # again


if __name__ == "__main__":
    unittest.main()
