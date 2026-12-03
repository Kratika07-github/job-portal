"""Storage guard (app/mongo/guard.py) on mongomock: each step only at its level, pause and resume, nothing a person
entered is touched. python -m pytest -q tests/test_guard.py"""

from datetime import datetime, timedelta, timezone
from unittest import mock

from app.mongo import guard, router
from tests.test_mongo_radar import MongoTestCase

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


class GuardTests(MongoTestCase):
    def setUp(self):
        super().setUp()
        self.use = {id(self.c1): 50.0, id(self.c2): 50.0}
        self.usage = lambda db: self.use[id(db)]
        p = mock.patch("app.ingest.cleanup.delete_old_jobs", return_value=0)
        self.jobs_step = p.start()
        self.addCleanup(p.stop)

    def run_guard(self):
        return guard.check(NOW, log=self.log, dbs=self.dbs, usage=self.usage)

    def bells(self):
        return [d["title"] for d in self.c1["notifications"].find({"kind": "storage"})]

    def test_quiet_under_75(self):
        out = self.run_guard()
        self.assertEqual(out["actions"], {})
        self.assertFalse(out["paused"])
        self.assertEqual(self.bells(), [])
        self.jobs_step.assert_not_called()

    def test_75_moves_old_history_out_of_cluster_1(self):
        self.use[id(self.c1)] = 78.0
        self.c1["job_events"].insert_many([{"_id": i, "idempotency_key": f"k{i}", "created_at": NOW}
                                           for i in range(1, 11)])
        self.c1["requirements"].insert_one({"_id": 1})  # live data: never moved
        out = self.run_guard()
        self.assertEqual(out["actions"]["history_moved"], 10)
        self.assertEqual(self.c2["job_events"].count_documents({}), 10)
        self.assertEqual(self.c1["requirements"].count_documents({}), 1)
        self.assertEqual(self.bells(), [])  # under 85: no bell

    def test_75_also_moves_assessments_to_their_new_home(self):
        from app.mongo import assessments

        self.use[id(self.c1)] = 80.0
        self.c1["job_assessments"].insert_many([{"_id": i, "classification": "Likely"} for i in range(1, 6)])
        out = self.run_guard()
        self.assertEqual(out["actions"]["job_assessments_moved"], 5)
        self.assertEqual(self.c1["job_assessments"].count_documents({}), 0)
        self.assertEqual(assessments.counts("classification"), {"Likely": 5})

    def test_75_does_not_fill_a_full_target(self):
        self.use[id(self.c1)] = 78.0
        self.use[id(self.c2)] = 86.0
        self.c1["job_events"].insert_one({"_id": 1, "idempotency_key": "k1", "created_at": NOW})
        out = self.run_guard()
        self.assertNotIn("history_moved", out["actions"])
        self.assertEqual(self.c1["job_events"].count_documents({}), 1)

    def test_85_bell_once_a_day(self):
        self.use[id(self.c2)] = 86.0
        self.run_guard()
        self.run_guard()
        self.assertEqual(self.bells(), ["MongoDB cluster 2 is 86% full"])
        self.jobs_step.assert_not_called()

    def test_90_events_one_day_93_jobs_three_days(self):
        self.use[id(self.c2)] = 91.0
        for i, days in enumerate((0.5, 1.5, 3), 1):
            self.c2["job_events"].insert_one({"_id": i, "idempotency_key": f"k{i}",
                                              "created_at": datetime.now(timezone.utc) - timedelta(days=days)})
        out = self.run_guard()
        self.assertEqual(out["actions"]["events_deleted"], 2)
        self.jobs_step.assert_not_called()
        self.use[id(self.c2)] = 94.0
        self.run_guard()
        self.jobs_step.assert_called_once()
        self.assertEqual(self.jobs_step.call_args[0][1], guard.JOBS_DAYS_TIGHT)

    def test_97_pauses_fetching_until_under_90(self):
        self.use[id(self.c1)] = 97.5
        with mock.patch("app.mongo.client.cluster_dbs", return_value=self.dbs):
            self.assertTrue(self.run_guard()["paused"])
            self.assertTrue(guard.fetch_paused())
            self.assertTrue(any(t.startswith("Fetching paused") for t in self.bells()))
            self.use[id(self.c1)] = 92.0  # freed some room, not enough: still paused
            self.assertTrue(self.run_guard()["paused"])
            self.use[id(self.c1)] = 88.0
            self.assertFalse(self.run_guard()["paused"])
            self.assertFalse(guard.fetch_paused())
            self.assertIn("Fetching resumed", self.bells())

    def test_paused_fetch_refuses_to_start(self):
        from app.ingest.service import run_sync

        with mock.patch("app.mongo.guard.fetch_paused", return_value=True):
            with self.assertRaises(RuntimeError) as ctx:
                run_sync(["remoteok"], log=self.log)
        self.assertIn("paused", str(ctx.exception))

    def test_switched_off_only_reports(self):
        self.use[id(self.c1)] = 99.0
        self.c1["router"].insert_one({"_id": "guard", "paused": True})
        with mock.patch("app.mongo.guard.enabled", return_value=False):
            out = self.run_guard()
            self.assertFalse(out["paused"])
            self.assertEqual(out["actions"], {})
            self.assertFalse(guard.fetch_paused())
        self.assertEqual(self.bells(), [])

    def test_status_reads_only(self):
        self.use[id(self.c1)] = 91.0
        st = guard.status(self.dbs, self.usage)
        self.assertEqual(st["usage"], {1: 91.0, 2: 50.0})
        self.assertEqual(st["steps"], ["bell", "events_1_day"])
        self.assertEqual(list(self.c1["notifications"].find()), [])

    def test_database_space_on_agents_health(self):
        from app import agents_health

        with mock.patch("app.mongo.router.usage_pct", side_effect=lambda db: {id(self.c1): 94.0, id(self.c2): 60.0}[id(db)]):
            c = agents_health._database_space()
        self.assertEqual(c["value"], "cluster 1: 94%, cluster 2: 60%")
        self.assertEqual(c["level"], "critical")
        self.assertIn("jobs kept 3 days", c["note"])


class RouterRotationWithGuard(MongoTestCase):
    def test_history_reads_see_moved_documents(self):
        self.c1["sync_runs"].insert_one({"_id": 1})
        self.c2["sync_runs"].insert_one({"_id": 2})
        self.assertEqual(sorted(d["_id"] for c in router.collections_for_read("sync_runs") for d in c.find()), [1, 2])
