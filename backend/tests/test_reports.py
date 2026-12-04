"""Reports page (app/reports.py): the pure sections, a daily and a weekly report on mongomock, saving and when it is due.
python -m pytest -q tests/test_reports.py"""

import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from app import reports
from tests.test_mongo_radar import MongoTestCase

TODAY = date(2026, 12, 4)  # a Friday


def D(day):
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def row(company, family, cls=None, country="United States", engagement="contract", key=None):
    return {"company": company, "company_key": key or company.lower(), "role_family": family, "offshore_class": cls,
            "country": country, "engagement": engagement, "posting_count": 2}


class Periods(unittest.TestCase):
    def test_daily_is_yesterday_vs_the_same_weekday(self):
        p = reports.period("daily", TODAY)
        self.assertEqual((p["start"], p["end"]), (date(2026, 12, 3), date(2026, 12, 3)))
        self.assertEqual((p["prev_start"], p["prev_end"]), (date(2026, 11, 26), date(2026, 11, 26)))

    def test_weekly_is_friday_to_thursday(self):
        p = reports.period("weekly", TODAY)
        self.assertEqual((p["start"], p["end"]), (date(2026, 11, 27), date(2026, 12, 3)))
        self.assertEqual((p["prev_start"], p["prev_end"]), (date(2026, 11, 20), date(2026, 11, 26)))

    def test_last_slot(self):
        now = datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc)  # 09:30 IST Friday
        self.assertEqual(reports.last_slot(now, "09:00"), datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc))
        early = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)  # 08:30 IST: yesterday's slot
        self.assertEqual(reports.last_slot(early, "09:00"), datetime(2026, 12, 3, 3, 30, tzinfo=timezone.utc))
        self.assertEqual(reports.last_slot(now, "fri 18:00"), datetime(2026, 11, 27, 12, 30, tzinfo=timezone.utc))
        later = datetime(2026, 12, 4, 13, 0, tzinfo=timezone.utc)  # Friday 18:30 IST
        self.assertEqual(reports.last_slot(later, "fri 18:00"), datetime(2026, 12, 4, 12, 30, tzinfo=timezone.utc))


class Sections(unittest.TestCase):
    def test_market_rising_falling_new_companies(self):
        rows = ([row("Acme", "salesforce", "Eligible")] * 12 + [row("Beta", "java", "Restricted")] * 3
                + [row("NewCo", "data", "Likely", engagement=None)] * 2)
        prev = [row("Acme", "salesforce")] * 4 + [row("Beta", "java")] * 15
        m = reports.market(rows, prev, known_before={"acme", "beta"}, kind="weekly")
        self.assertEqual((m["openings"], m["openings_before"]), (17, 19))
        self.assertEqual(m["fits"], 14)
        self.assertEqual(m["rising"][0]["role_family"], "salesforce")
        self.assertEqual(m["falling"][0]["role_family"], "java")
        self.assertEqual(m["new_companies"], 1)
        self.assertEqual(m["new_company_names"], ["NewCo"])
        self.assertTrue(next(c for c in m["companies"] if c["company"] == "NewCo")["new"])
        self.assertEqual(m["engagement"], {"contract": 15})
        self.assertEqual(m["postings"], 34)

    def test_small_numbers_are_not_called_rising(self):
        m = reports.market([row("A", "qa")] * 3, [row("A", "qa")], set(), kind="weekly")
        self.assertEqual(m["rising"], [])

    def test_offshore_blockers_questions_and_who_to_ask(self):
        rows = [row("Acme", "java", "Unconfirmed")] * 4 + [row("Beta", "java", "Review")] + [row("C", "qa", "Eligible")]
        assessed = [{"classification": "Restricted", "geography_status": "confirmed_no"},
                    {"classification": "Restricted", "geography_status": "confirmed_no"},
                    {"classification": "Location limited", "legal_status": "confirmed_no"},
                    {"classification": "Unconfirmed", "next_question": "Can the team work from India?"},
                    {"classification": "Review", "next_question": "Can the team work from India?"}]
        o = reports.offshore(rows, [], assessed)
        self.assertEqual(o["unclear"], 5)
        self.assertEqual(o["blockers"][0], {"reason": "Only some countries allowed (not India)", "jobs": 2})
        self.assertEqual(o["questions"], [{"question": "Can the team work from India?", "jobs": 2}])
        self.assertEqual(o["ask_companies"][0], {"company": "Acme", "unclear_openings": 4})

    def test_reply_rate_by_score_band(self):
        t0 = D(date(2026, 11, 1))
        steps = []
        for i in range(6):  # six prioritized tracks, three replied
            steps.append({"_id": 2 * i, "trigger_id": i, "company_key": f"c{i}", "stage": "contacted",
                          "happened_on": t0, "signal": {"score": 40}})
            if i < 3:
                steps.append({"_id": 2 * i + 1, "trigger_id": i, "company_key": f"c{i}", "stage": "reply",
                              "happened_on": t0 + timedelta(days=2)})
        steps.append({"_id": 99, "trigger_id": 50, "company_key": "x", "stage": "contacted", "happened_on": t0,
                      "signal": {"score": 5}})
        out = {b["band"]: b for b in reports.attribution(steps)}
        top = out["30+ (prioritized)"]
        self.assertEqual((top["contacted"], top["replied"], top["reply_rate_pct"]), (6, 3, 50.0))
        self.assertIsNone(out["under 20"]["reply_rate_pct"])  # 1 is too few for a rate

    def test_daily_bell_only_when_it_stands_out(self):
        quiet = {"market": {"openings": 100, "openings_before": 95, "change_pct": 5.3}, "attention": []}
        self.assertFalse(reports.stands_out(quiet))
        self.assertTrue(reports.stands_out({**quiet, "market": {"openings": 40, "openings_before": 100,
                                                                "change_pct": -60.0}}))
        self.assertTrue(reports.stands_out({**quiet, "attention": ["Lever: failing"]}))


class Built(MongoTestCase):
    def setUp(self):
        super().setUp()
        for p in (mock.patch("app.reports._source_problems", return_value=[]),
                  mock.patch("app.mongo.guard.status", return_value={"top": 50.0})):
            p.start()
            self.addCleanup(p.stop)
        led = self.c1["opening_ledger"]
        n = 0
        for day, rows in ((date(2026, 12, 3), [row("Acme", "salesforce", "Eligible")] * 6),
                          (date(2026, 11, 26), [row("Acme", "salesforce", "Eligible")] * 2),
                          (date(2026, 11, 28), [row("NewCo", "data", "Unconfirmed")] * 3)):
            for r in rows:
                n += 1
                led.insert_one({"_id": n, "cluster_key": f"k{n}", "first_seen_on": D(day), **r})
        self.c1["demand_triggers"].insert_one({"_id": 1, "company": "Acme", "company_key": "acme",
                                               "role_family": "salesforce", "score": 45.0, "status": "prioritized",
                                               "excluded_reason": None, "first_detected_at": D(date(2026, 12, 3))})
        self.c2["opportunity_outcomes"].insert_one({"_id": 1, "trigger_id": 1, "company_key": "acme", "stage": "contacted",
                                                   "happened_on": D(date(2026, 12, 3)), "signal": {"score": 45.0}})

    def test_daily_report(self):
        rep = reports.build("daily", TODAY, now=datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc))
        self.assertEqual(rep["_id"], "daily:2026-12-03")
        self.assertEqual((rep["market"]["openings"], rep["market"]["openings_before"]), (6, 2))
        self.assertEqual(rep["market"]["change_pct"], 200.0)
        self.assertEqual(rep["sales"]["new_opportunities"], 1)
        self.assertEqual(rep["sales"]["top_new"][0]["company"], "Acme")
        self.assertEqual(rep["sales"]["steps"], [{"stage": "contacted", "count": 1, "before": 0}])
        self.assertNotIn("quality", rep)
        self.assertTrue(rep["highlights"][0].startswith("6 new unique openings (+200%"))

    def test_weekly_report_has_every_section(self):
        self.c1["jobs"].insert_many([{"_id": i, "source": "breezy", "source_job_id": f"b{i}"} for i in range(1, 61)])
        rep = reports.build("weekly", TODAY, now=datetime(2026, 12, 4, 13, 0, tzinfo=timezone.utc))
        self.assertEqual(rep["market"]["openings"], 9)  # 27 Nov - 3 Dec
        self.assertEqual(rep["offshore"]["ask_companies"], [{"company": "NewCo", "unclear_openings": 3}])
        self.assertIn("reply_by_score", rep["sales"])
        self.assertIn("stuck", rep["sales"])
        self.assertIn("status", rep["forecast"])
        self.assertEqual(rep["quality"]["descriptions"]["missing"], 60)
        self.assertEqual(rep["quality"]["descriptions"]["sources"][0]["source"], "breezy")

    def test_a_failing_section_does_not_stop_the_report(self):
        with mock.patch("app.reports._sales", side_effect=RuntimeError("boom")):
            rep = reports.build("daily", TODAY)
        self.assertIn("boom", rep["sales"]["error"])
        self.assertEqual(rep["market"]["openings"], 6)

    def test_run_saves_replaces_and_keeps_the_last_ones(self):
        with mock.patch.object(reports, "KEEP", {"daily": 2, "weekly": 12}):
            for day in (date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 4)):
                reports.run("daily", day, log=self.log)
        ids = [h["id"] for h in reports.history("daily")]
        self.assertEqual(ids, ["daily:2026-12-03", "daily:2026-12-02"])
        self.assertEqual(reports.public(reports.latest("daily"))["id"], "daily:2026-12-03")
        bells = [n["title"] for n in self.c1["notifications"].find({"kind": "reports"})]
        self.assertEqual(bells, [])  # quiet days: no daily bell

    def test_weekly_bell_and_due(self):
        now = datetime(2026, 12, 4, 13, 0, tzinfo=timezone.utc)  # Friday 18:30 IST
        self.assertTrue(reports.due("weekly", now, at="fri 18:00"))
        reports.run("weekly", TODAY, log=self.log)
        self.assertEqual([n["title"] for n in self.c1["notifications"].find({"kind": "reports"})], ["Weekly report ready"])
        self.assertFalse(reports.due("weekly", datetime.now(timezone.utc) + timedelta(minutes=1), at="fri 18:00"))

    def test_api(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.auth import require_admin
        from app.routes import admin

        app = FastAPI()
        app.include_router(admin.router)
        app.dependency_overrides[require_admin] = lambda: {"_id": 1, "id": 1, "is_admin": True, "email": "a@x"}
        client = TestClient(app)
        self.assertEqual(client.get("/v1/admin/reports?kind=daily").json()["report"], None)
        r = client.post("/v1/admin/reports/run", json={"kind": "daily"})
        self.assertEqual(r.status_code, 200)
        body = client.get("/v1/admin/reports?kind=daily").json()
        self.assertEqual(body["report"]["market"]["openings"], body["report"]["market"]["openings"])
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(client.get("/v1/admin/reports?kind=monthly").status_code, 422)


if __name__ == "__main__":
    unittest.main()
