"""Agent 2 weekly reports (app/intel/weekly.py, routes/intel_reports.py).
python -m pytest -q tests/test_intel_weekly.py"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from app.intel import weekly

IST = timezone(timedelta(hours=5, minutes=30))


class WhenTests(unittest.TestCase):
    def test_last_slot_is_sunday_23_india_time(self):
        # Monday 30 Nov 2026, 16:00 India time -> Sunday 29 Nov 23:00 India time = 17:30 UTC
        now = datetime(2026, 11, 30, 16, 0, tzinfo=IST)
        self.assertEqual(weekly.last_slot(now), datetime(2026, 11, 29, 17, 30, tzinfo=timezone.utc))
        # Sunday 22:59 -> the Sunday before; Sunday 23:00 -> today
        self.assertEqual(weekly.last_slot(datetime(2026, 11, 29, 22, 59, tzinfo=IST)).date().isoformat(), "2026-11-22")
        self.assertEqual(weekly.last_slot(datetime(2026, 11, 29, 23, 0, tzinfo=IST)),
                         datetime(2026, 11, 29, 17, 30, tzinfo=timezone.utc))
        self.assertEqual(weekly.last_slot(now, "wed 09:30").astimezone(IST).strftime("%a %H:%M"), "Wed 09:30")

    def test_clean_keys_for_mongo(self):
        self.assertEqual(weekly._clean({"a.b": (1, {"$c": 2})}), {"a·b": [1, {"c": 2}]})


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import NOW, MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK, NOW = unittest.TestCase, False, None


def fake_report(acc=90.0):
    def run_one(key, tmp, log):
        summary = {"accuracy": {"fields_vs_ats": {"work_model": {"accuracy_pct": acc}, "engagement": {"accuracy_pct": 91.0},
                                                  "is_tech": {"accuracy_pct": 89.0}},
                                "dedup_vs_requisition_id": {"precision_pct": 100.0}}}.get(key, {"written": 2})
        return {"summary": summary, "rows": [{"term": "Git", "companies": "9"}], "total": 2, "seconds": 0.1}
    return run_one


@unittest.skipUnless(HAS_MONGOMOCK, "pip install mongomock")
class RunTests(MongoTestCase):
    def test_saved_headline_bell_and_keep_12(self):
        with mock.patch.object(weekly, "_run_one", side_effect=fake_report()):
            for i in range(14):
                weekly.run_weekly(trigger="test", log=self.log, now=NOW + timedelta(days=7 * i))
        docs = list(self.c1["intel_reports"].find().sort("at", -1))
        self.assertEqual(len(docs), weekly.KEEP_WEEKS)
        h = docs[0]["headline"]
        self.assertEqual((h["work_model"], h["engagement"], h["is_tech"], h["new_skills"]), (90.0, 91.0, 89.0, 2))
        self.assertEqual(docs[0]["reports"]["unknown_skills"]["rows"][0]["term"], "Git")
        bells = [d["title"] for d in self.c1["notifications"].find({"kind": "agent2.report"})]
        self.assertEqual(len(bells), 14)
        self.assertTrue(bells[0].startswith("Weekly Agent 2 report ready: work model 90%"))

    def test_accuracy_drop_warning_and_failed_report(self):
        with mock.patch.object(weekly, "_run_one", side_effect=fake_report(90.0)):
            weekly.run_weekly(log=self.log, now=NOW)

        def worse(key, tmp, log):
            if key == "gaps":
                raise RuntimeError("boom")
            return fake_report(85.0)(key, tmp, log)

        with mock.patch.object(weekly, "_run_one", side_effect=worse):
            out = weekly.run_weekly(log=self.log, now=NOW + timedelta(days=7))
        self.assertIn("gaps", out["errors"])
        latest = self.c1["intel_reports"].find_one(sort=[("at", -1)])
        self.assertFalse(latest["ok"])
        self.assertIn("unknown_skills", latest["reports"])  # the other reports still ran
        warn = [d for d in self.c1["notifications"].find({"level": "warning"})]
        self.assertTrue(any("accuracy dropped" in d["title"] and "work_model 90% → 85%" in d["message"] for d in warn))

    def test_one_run_at_a_time(self):
        weekly._lock.acquire()
        try:
            self.assertIsNone(weekly.run_weekly(log=self.log))
        finally:
            weekly._lock.release()

    def test_due(self):
        self.assertTrue(weekly.due(now=NOW))  # nothing saved yet
        with mock.patch.object(weekly, "_run_one", side_effect=fake_report()):
            weekly.run_weekly(log=self.log, now=NOW)  # Monday 30 Nov 12:00 UTC
        self.assertFalse(weekly.due(now=NOW + timedelta(days=1)))
        self.assertTrue(weekly.due(now=NOW + timedelta(days=6, hours=6)))  # Sunday 6 Dec 18:00 UTC = 23:30 India

    def test_coverage_numbers(self):
        from app.intel.rules import RULES_VERSION

        self.c1["jobs"].insert_many([{"_id": i, "source": "x", "source_job_id": str(i)} for i in (1, 2, 3, 4)])
        self.c1["job_intel"].insert_many([
            {"_id": 1, "rules_version": RULES_VERSION, "role_family": "sap", "is_tech": True},
            {"_id": 2, "rules_version": "rules-1", "role_family": None, "is_tech": False, "has_restriction": True}])
        c = weekly.coverage()
        self.assertEqual((c["jobs"], c["with_intel"], c["with_intel_pct"], c["older_rules"], c["tech"]), (4, 2, 50.0, 1, 1))
        self.assertEqual(c["filled_pct"]["role_family"], 50.0)

    def test_routes(self):
        from app.routes import intel_reports as r

        with mock.patch.object(weekly, "_run_one", side_effect=fake_report()):
            weekly.run_weekly(log=self.log, now=NOW)
        listed = r.list_reports()
        self.assertEqual(len(listed["items"]), 1)
        rid = listed["items"][0]["id"]
        self.assertEqual(r.get_report(rid)["headline"]["work_model"], 90.0)
        resp = r.report_csv(rid, "unknown_skills")
        self.assertEqual(resp.headers["content-type"].split(";")[0], "text/csv")
        from fastapi import HTTPException

        with self.assertRaises(HTTPException):
            r.report_csv(rid, "nope")
        with self.assertRaises(HTTPException):
            r.get_report(999)
