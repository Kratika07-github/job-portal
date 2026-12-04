"""
Quality gates (plan section 10, 2 Dec): the automatic checks (pure) and the saved report on mongomock.

    python -m unittest tests.test_quality -v
"""

import importlib.util
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import quality as q
from app.intel.rules import JobInput, extract

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


def intel():
    return extract(JobInput(title="Senior ServiceNow Developer (Remote, US only)", company="Acme",
                            description="ITOM Discovery. 6 month contract, $70/hr. Must be a US citizen.",
                            location_raw="Remote - US"))


class Checks(unittest.TestCase):
    def test_real_agent2_output_is_valid_and_traced(self):
        o = intel()
        self.assertEqual((q.intel_problems(o), q.evidence_problems(o)), ([], []))

    def test_shape_problems_are_named(self):
        o = intel()
        o["engagement"] = "contract"  # not a fact
        o["seniority"] = {"value": "senior", "source": None, "evidence": None}  # a value with no source
        o["work_model"] = {"value": "remote", "source": "guess", "evidence": "x"}
        probs = q.intel_problems(o)
        self.assertIn("engagement: not a fact", probs)
        self.assertIn("seniority: value and source disagree", probs)
        self.assertIn("work_model: unknown source 'guess'", probs)

    def test_a_fact_without_its_line_fails_evidence(self):
        o = intel()
        o["commercial"]["evidence"] = ""
        o["restrictions"]["us_citizenship"]["evidence"] = None
        self.assertEqual(q.evidence_problems(o), ["commercial", "restriction us_citizenship"])

    def test_a_job_site_field_is_its_own_evidence(self):
        o = intel()
        o["commercial"] = {"value": {"min": 50000, "max": 70000, "currency": "USD", "period": "year"}, "source": "api",
                           "evidence": None}
        self.assertEqual(q.evidence_problems(o), [])

    def test_agent3_labels_need_their_reason(self):
        ok = {"classification": "Restricted", "reasons": ["US citizenship required"],
              "dimensions": {"geography": {"status": "confirmed_no", "no": ["US only"]},
                             "engagement": {"status": "unknown"}, "legal": {"status": "confirmed_no", "no": ["citizen"]}}}
        self.assertEqual(q.assessment_problems(ok), ([], []))
        bad = {**ok, "reasons": [], "dimensions": {**ok["dimensions"], "legal": {"status": "maybe"}}}
        shape, ev = q.assessment_problems(bad)
        self.assertEqual((shape, ev[:1]), (["legal: unknown status"], ["Restricted without a reason"]))

    def test_outbound_scan_flags_anything_new(self):
        out = q.scan_outbound(Path(q.__file__).resolve().parent)
        self.assertEqual(out["unknown"], [])  # the real code: only the allowed places
        self.assertIn("mailer.py", [f["file"] for f in out["files"]])
        with tempfile.TemporaryDirectory() as d:
            Path(d, "ats").mkdir()
            Path(d, "ats", "workday.py").write_text("resp = session.post(url)\n")
            Path(d, "newthing.py").write_text("import requests\nrequests.post('https://x.test', json={})\n")
            out = q.scan_outbound(Path(d))
        self.assertEqual([(u["file"], u["line"]) for u in out["unknown"]], [("newthing.py", 2)])

    def test_recovery(self):
        def run(src, status, hours_ago):
            return {"source": src, "status": status, "started_at": NOW - timedelta(hours=hours_ago)}

        runs = [run("lever", "failed", 50), run("lever", "ok", 48),  # recovered in 2 h
                run("workday", "failed", 72), run("workday", "failed", 40),  # never recovered
                run("oracle", "failed", 3),  # too recent to judge
                run("paused", "failed", 80)]
        out = q.recovery(runs, NOW, paused={"paused"})
        self.assertEqual((out["failed_runs"], out["recovered"], out["rate"]), (3, 1, 33.33))
        self.assertEqual(out["not_recovered_sources"], ["workday"])


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Report(MongoTestCase):
    def test_run_saves_a_report_and_routes(self):
        from app.mongo import codec
        from app.mongo.docs import Doc
        from app.routes import admin

        good, bad = intel(), intel()
        bad["commercial"]["evidence"] = ""
        for i, data in enumerate((good, bad)):
            self.c1["job_intel"].insert_one({"_id": i, "data_z": codec.pack_json(data), "processed_at": NOW})
        now = datetime.now(timezone.utc)  # the admin route measures "now" too
        self.c1["sync_runs"].insert_many([
            {"_id": 1, "source": "lever", "status": "failed", "started_at": now - timedelta(hours=30)},
            {"_id": 2, "source": "lever", "status": "ok", "started_at": now - timedelta(hours=29)}])
        rep = q.run(now, log=lambda *_: None)
        gates = {g["key"]: g for g in rep["gates"]}
        self.assertEqual((gates["structured_output"]["value"], gates["structured_output"]["status"]), (100.0, "pass"))
        self.assertEqual((gates["evidence"]["value"], gates["evidence"]["status"]), (50.0, "fail"))
        self.assertEqual(gates["evidence"]["detail"]["examples"][0], {"job_id": 1, "missing": ["commercial"]})
        self.assertEqual((gates["external_actions"]["value"], gates["external_actions"]["status"]), (0, "pass"))
        self.assertEqual(gates["connector_recovery"]["value"], 100.0)
        self.assertEqual(gates["duplicates"]["status"], "needs_labels")
        self.assertEqual((rep["failed"], rep["needs_labels"]), (1, 3))
        self.assertEqual(q.latest()["_id"], rep["id"])
        self.assertIsNone(q.weekly_if_due(log=lambda *_: None))  # this week's report exists
        user = Doc({"_id": 2, "id": 2, "email": "admin@qa.example.test", "is_admin": True})
        out = admin.quality_run(user)
        self.assertEqual(out["report"]["failed"], 1)
        self.assertEqual(admin.quality_report()["report"]["id"], out["report"]["id"])
        self.assertTrue(self.c1["audit_log"].find_one({"action": "quality.run"}))


if __name__ == "__main__":
    unittest.main()
