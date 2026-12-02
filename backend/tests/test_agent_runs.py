"""
Agent Run trace and source format-change check (2 Dec). Mongomock; no network.

    python -m unittest tests.test_agent_runs -v
"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from app import agent_runs
from app.ingest import health

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)


def run(fetched, fill=None, errors=0, hours_ago=0):
    return {"jobs_fetched": fetched, "field_fill": fill or {}, "normalise_errors": errors,
            "started_at": NOW - timedelta(hours=hours_ago)}


FULL = {"title": 1.0, "company": 1.0, "location_raw": 0.98, "description": 0.95, "job_url": 1.0, "posted_at": 0.9}


class FormatChecks(unittest.TestCase):
    def test_field_suddenly_empty(self):
        runs = [run(50, {**FULL, "location_raw": 0.0})] + [run(50, FULL, hours_ago=h) for h in (2, 4, 6, 8)]
        [(level, msg)] = health.format_problems(runs, is_ats=True)
        self.assertEqual(level, "warning")
        self.assertIn("location 0% (usually 98%)", msg)

    def test_no_alarm_without_history_or_with_few_jobs(self):
        self.assertEqual(health.format_problems([run(50, {**FULL, "description": 0.0}), run(50, FULL, hours_ago=2)],
                                                is_ats=False), [])
        runs = [run(3, {**FULL, "description": 0.0})] + [run(50, FULL, hours_ago=h) for h in (2, 4, 6, 8)]
        self.assertEqual(health.format_problems(runs, is_ats=False), [])
        steady = [run(50, {**FULL, "posted_at": 0.1}, hours_ago=h) for h in (0, 2, 4, 6, 8)]  # never had dates
        self.assertEqual(health.format_problems(steady, is_ats=False), [])

    def test_unreadable_jobs_and_empty_board(self):
        [(level, msg)] = health.format_problems([run(4, FULL, errors=40)], is_ats=True)
        self.assertEqual(level, "critical")
        self.assertIn("40 of 44 jobs could not be read", msg)
        runs = [run(0)] + [run(80, FULL, hours_ago=h) for h in (2, 4, 6)]
        self.assertIn("0 jobs (usually ~80)", health.format_problems(runs, is_ats=False)[0][1])
        self.assertEqual(health.format_problems(runs, is_ats=True), [])  # an ATS skips unchanged boards: 0 is normal

    def test_field_fill(self):
        from app.ingest.service import field_fill

        out = field_fill([{"title": "a", "company": "b", "location_raw": None}, {"title": "c", "description": "d"}])
        self.assertEqual((out["title"], out["company"], out["location_raw"], out["description"]), (1.0, 0.5, 0.0, 0.5))
        self.assertEqual(field_fill([]), {})


class Summary(unittest.TestCase):
    def test_numbers_and_short_texts_only(self):
        out = agent_runs.summarize({"new": 3, "record": {"days": 1, "rows": [1, 2]}, "ids": [1, 2, 3], "doc": None,
                                    "note": "x" * 500, "ok": True})
        self.assertEqual(out["new"], 3)
        self.assertEqual(out["record.days"], 1)
        self.assertEqual(out["ids"], 3)
        self.assertEqual(len(out["note"]), 120)
        self.assertNotIn("doc", out)
        self.assertNotIn("record.rows", out)


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "mongomock not installed")
class Trace(MongoTestCase):
    def rows(self):
        return list(self.c1["agent_runs"].find().sort("started_at", 1))

    def test_quiet_runs_are_not_recorded(self):
        for result in (None, False, {"skipped": "already done today"}):
            self.assertEqual(agent_runs.traced("4", "daily", lambda r=result: r), result)
        self.assertEqual(self.rows(), [])

    def test_ok_error_result_and_exception(self):
        agent_runs.traced("4", "daily", lambda: {"recorded": 12, "triggers": {"new": 2}})
        agent_runs.traced("4", "news", lambda: {"error": "SEC busy"})
        with self.assertRaises(ValueError):
            agent_runs.traced("4", "daily", self._boom)
        ok, err, boom = self.rows()
        self.assertEqual((ok["status"], ok["summary"]), ("ok", {"recorded": 12, "triggers.new": 2}))
        self.assertEqual((err["status"], err["error"]), ("failed", "SEC busy"))
        self.assertEqual((boom["status"], boom["error"]), ("failed", "ValueError: bad input"))
        st = agent_runs.stats("4")
        self.assertEqual((st["runs"], st["failed"], st["failing_steps"]), (3, 2, ["daily", "news"]))
        agent_runs.traced("4", "daily", lambda: {"recorded": 1})  # a newer good run of that step
        self.assertEqual(agent_runs.stats("4")["failing_steps"], ["news"])
        self.assertEqual([r["step"] for r in agent_runs.recent("4", 2)], ["daily", "daily"])
        self.assertEqual(agent_runs.recent("1"), [])

    @staticmethod
    def _boom():
        raise ValueError("bad input")

    def test_old_runs_are_pruned(self):
        old = datetime.now(timezone.utc) - timedelta(days=agent_runs.KEEP_DAYS + 1)
        self.c1["agent_runs"].insert_one({"agent": "1", "step": "fetch", "status": "ok", "started_at": old})
        agent_runs._pruned["day"] = None
        agent_runs.record("1", "fetch", "ok", datetime.now(timezone.utc))
        self.assertEqual(len(self.rows()), 1)

    def test_health_shows_runs_and_failing_step(self):
        from app import agents_health as ah

        agent_runs.traced("5", "weekly forecast", lambda: {"error": "no data"})
        with mock.patch("app.ingest.health.check", return_value=[]):
            report = ah.check()
        a5 = next(a for a in report["agents"] if a["agent"] == "5")
        runs_check = next(c for c in a5["checks"] if c["label"] == "Runs (7 days)")
        self.assertEqual((runs_check["value"], runs_check["level"]), ("1 runs, 1 failed", "warning"))
        self.assertIn("weekly forecast", runs_check["note"])
        self.assertEqual(a5["runs"][0]["step"], "weekly forecast")

    def test_format_problem_rings_its_own_bell(self):
        from app import agents_health as ah

        problem = {"source": "remoteok", "display_name": "RemoteOK", "level": "warning", "kind": "format",
                   "message": "fields suddenly empty in the last run: location 0% (usually 98%)", "since": None}
        with mock.patch("app.ingest.health.check", return_value=[problem]), \
                mock.patch("app.notify.notify", return_value=True) as bell:
            ah.notify_problems(log=lambda *_: None)
        titles = [c.args[1] for c in bell.call_args_list]
        self.assertIn("Source format changed? RemoteOK", titles)


if __name__ == "__main__":
    unittest.main()
