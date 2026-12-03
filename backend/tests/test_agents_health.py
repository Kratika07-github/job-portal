"""
Agents health (plan section 8, 2 Dec): every agent's checks on mongomock, the levels, and the bell.

    python -m unittest tests.test_agents_health -v
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from app import agents_health as ah

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


class Pure(unittest.TestCase):
    def test_worst_ignores_info_and_off(self):
        self.assertEqual(ah.worst([ah._c("a", 1, "ok"), ah._c("b", 2, "warning"), ah._c("c", 3, "info")]), "warning")
        self.assertEqual(ah.worst([ah._c("a", 1, "critical"), ah._c("b", 2, "warning")]), "critical")
        self.assertEqual(ah.worst([ah._c("a", 1, "info")]), "ok")  # nothing to act on
        self.assertEqual(ah.worst([ah._c("a", 1, "off")]), "off")

    def test_ago(self):
        self.assertEqual(ah._ago(None, NOW), "never")
        self.assertEqual(ah._ago(NOW - timedelta(minutes=5), NOW), "5 min ago")
        self.assertEqual(ah._ago(NOW - timedelta(hours=5), NOW), "5 h ago")
        self.assertEqual(ah._ago(NOW - timedelta(days=4), NOW), "4 days ago")


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Report(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.intel.rules import RULES_VERSION

        from app.config import get_settings

        # the server's setting, whatever the local .env says (a laptop usually has SCHEDULER_ENABLED=false)
        for p in (mock.patch("app.scheduler.scheduler_running", return_value=True),
                  mock.patch.object(get_settings(), "scheduler_enabled", True)):
            p.start()
            self.addCleanup(p.stop)
        self.c1["sync_runs"].insert_one({"_id": 1, "source": "greenhouse", "status": "ok", "jobs_new": 40,
                                         "started_at": NOW - timedelta(hours=1), "finished_at": NOW - timedelta(minutes=50)})
        for i in range(10):
            self.c1["jobs"].insert_one({"_id": i, "id": i, "source": "greenhouse", "source_job_id": f"g{i}"})
            self.c1["job_intel"].insert_one({"_id": i, "job_id": i, "rules_version": RULES_VERSION,
                                             "processed_at": NOW - timedelta(minutes=40)})
            self.c1["job_assessments"].insert_one({"_id": i, "classification": "Likely",
                                                   "assessed_at": NOW - timedelta(minutes=40)})
        self.c1["demand_runs"].insert_one({"_id": datetime(2026, 12, 2, tzinfo=timezone.utc),
                                           "day": datetime(2026, 12, 2, tzinfo=timezone.utc), "coverage_pct": 100.0})

    def agents(self):
        return {a["agent"]: a for a in ah.check(NOW)["agents"]}

    def test_healthy_system(self):
        with mock.patch("app.ingest.health.check", return_value=[]):
            a = self.agents()
        self.assertEqual({k: v["status"] for k, v in a.items() if k in "1234"},
                         {"1": "ok", "2": "ok", "3": "ok", "4": "ok"})
        edgar = next(c for c in a["4"]["checks"] if c["label"] == "News signals (SEC EDGAR)")
        self.assertEqual(edgar["level"], "off")  # EDGAR off: shown, not a problem
        self.assertEqual(a["2"]["summary"], "All checks OK")

    def test_problems_are_named(self):
        from app.intel.rules import RULES_VERSION

        self.c1["sync_runs"].update_one({"_id": 1}, {"$set": {"finished_at": NOW - timedelta(hours=20)}})
        self.c1["job_intel"].update_many({"_id": {"$lt": 5}}, {"$set": {"rules_version": "old"}})  # 50% coverage
        self.c1["job_assessments"].delete_many({"_id": {"$lt": 3}})
        self.c1["demand_runs"].delete_many({})
        self.c1["demand_runs"].insert_one({"_id": datetime(2026, 11, 26, tzinfo=timezone.utc),
                                           "day": datetime(2026, 11, 26, tzinfo=timezone.utc)})
        with mock.patch("app.ingest.health.check", return_value=[
                {"level": "critical", "display_name": "Lever", "source": "lever"}]):
            a = self.agents()
        self.assertEqual(a["1"]["status"], "critical")  # no fetch for 20 h
        self.assertIn("Last finished fetch: 20 h ago", a["1"]["summary"])
        self.assertEqual(a["2"]["status"], "critical")  # 50% < 70%
        self.assertIn(RULES_VERSION, a["2"]["checks"][0]["note"])
        self.assertEqual(a["3"]["status"], "warning")  # 7 of 10 labelled
        self.assertEqual(a["4"]["status"], "critical")  # last record 6 days ago
        self.assertIn("Waiting for Agent 2 coverage", a["4"]["checks"][0]["note"])
        self.assertEqual(ah.check(NOW)["status"], "critical")

    def test_bell_once_a_day_per_agent_and_level(self):
        self.c1["demand_runs"].delete_many({})
        with mock.patch("app.ingest.health.check", return_value=[]):
            self.assertEqual(ah.notify_problems(NOW, log=lambda *_: None), 1)  # agent 4 never recorded
            self.assertEqual(ah.notify_problems(NOW + timedelta(hours=2), log=lambda *_: None), 0)
        bell = self.c1["notifications"].find_one({"kind": "agents"})
        self.assertEqual((bell["level"], bell["link"]), ("critical", "/admin/agents"))
        self.assertIn("Agent 4 (Project Trigger Detective): critical", bell["title"])

    def test_one_failing_check_does_not_hide_the_others(self):
        with mock.patch("app.agents_health.agent2", side_effect=RuntimeError("boom")), \
                mock.patch("app.ingest.health.check", return_value=[]):
            a = self.agents()
        self.assertEqual((a["2"]["status"], a["1"]["status"]), ("critical", "ok"))
        self.assertIn("boom", a["2"]["checks"][0]["note"])

    def test_route_is_admin_only(self):
        from app.routes import agents

        deps = [d.dependency.__name__ for d in agents.router.dependencies]
        self.assertEqual(deps, ["require_admin"])


if __name__ == "__main__":
    unittest.main()
