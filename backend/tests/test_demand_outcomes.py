"""
Sales outcomes (design doc 1 Dec + Kratika's notes): validation (pure) and the store + API on mongomock.

    python -m unittest tests.test_demand_outcomes -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone

from app.demand import outcomes

TODAY = date(2026, 12, 1)


class Validate(unittest.TestCase):
    def ok(self, **kw):
        return outcomes.validate(kw, TODAY)

    def bad(self, msg, **kw):
        with self.assertRaises(outcomes.OutcomeError) as ctx:
            outcomes.validate(kw, TODAY)
        self.assertIn(msg, str(ctx.exception))

    def test_minimal_step_defaults_to_today(self):
        self.assertEqual(self.ok(stage="contacted"), {"stage": "contacted", "happened_on": TODAY})

    def test_stage_and_dates(self):
        self.bad("stage must be one of", stage="hired")
        self.bad("cannot be in the future", stage="reply", happened_on="2026-12-02")
        self.bad("must be a date", stage="reply", happened_on="yesterday")
        self.assertEqual(self.ok(stage="reply", happened_on="2026-11-20")["happened_on"], date(2026, 11, 20))

    def test_lost_needs_a_reason_and_only_lost_has_one(self):
        self.bad("needs lost_reason", stage="lost")
        self.assertEqual(self.ok(stage="lost", lost_reason="no_candidate")["lost_reason"], "no_candidate")  # Kratika c
        self.bad("only for a lost step", stage="reply", lost_reason="rate")

    def test_candidates_are_a_count(self):
        self.assertEqual(self.ok(stage="submitted", candidates=3)["candidates"], 3)
        for bad in (-1, 1001, "3", True, ["Asha", "Ravi"]):
            self.bad("count of profiles", stage="submitted", candidates=bad)

    def test_rate(self):
        r = self.ok(stage="placed", rate={"amount": "45", "currency": "usd", "unit": "hour"})["rate"]
        self.assertEqual(r, {"amount": 45.0, "currency": "USD", "unit": "hour"})
        self.bad("rate:", stage="placed", rate={"amount": 45, "currency": "US", "unit": "hour"})
        self.bad("rate:", stage="placed", rate={"amount": 0, "currency": "USD", "unit": "hour"})
        self.bad("rate needs", stage="placed", rate={"currency": "USD", "unit": "hour"})

    def test_channel_note_jobs_contact(self):
        self.bad("channel must be", stage="contacted", channel="fax")
        self.bad("at most", stage="contacted", note="x" * 2001)
        self.assertEqual(self.ok(stage="submitted", job_ids=[5, 3, 5])["job_ids"], [3, 5])
        self.bad("job_ids must be", stage="submitted", job_ids=["5"])
        self.bad("contact_id must be", stage="contacted", contact_id=0)

    def test_furthest_stage_of_the_current_track(self):
        f = outcomes.furthest
        self.assertIsNone(f([]))
        self.assertEqual(f(["contacted", "reply", "submitted"]), "submitted")
        self.assertEqual(f(["contacted", "submitted", "reply"]), "submitted")  # skipped steps, later entry
        self.assertEqual(f(["contacted", "lost", "reply"]), "lost")  # closed: only a new contact reopens
        self.assertEqual(f(["contacted", "placed", "contacted", "reply"]), "reply")  # a second role

    def test_the_step_that_sets_the_stage(self):
        i = outcomes.furthest_index
        self.assertIsNone(i([]))
        self.assertEqual(i(["contacted", "submitted", "reply"]), 1)  # the submitted step, not the reply entered later
        self.assertEqual(i(["contacted", "reply", "reply"]), 1)  # the first reply reached it
        self.assertEqual(i(["contacted", "lost", "reply"]), 1)
        self.assertEqual(i(["contacted", "placed", "contacted", "reply"]), 3)

    def test_csv_cells_never_start_a_formula(self):
        for raw, safe in (("=HYPERLINK(1)", "'=HYPERLINK(1)"), ("+91 98", "'+91 98"), ("-x", "'-x"), ("@sum", "'@sum"),
                          ("Acme", "Acme"), (45.0, 45.0), (None, None)):
            self.assertEqual(outcomes.csv_safe(raw), safe)


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False
HAS_FASTAPI = importlib.util.find_spec("fastapi") is not None


@unittest.skipUnless(HAS_MONGOMOCK and HAS_FASTAPI, "mongomock / FastAPI not installed")
class StoreAndApi(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo.docs import Doc
        from app.routes import opportunities as api

        self.api = api
        self.member = Doc({"_id": 1, "id": 1, "email": "member@qa.example.test", "is_admin": False})
        self.admin = Doc({"_id": 2, "id": 2, "email": "admin@qa.example.test", "is_admin": True})
        self.c1["demand_triggers"].insert_one({"_id": 7, "id": 7, "company_key": "acme", "company": "Acme",
                                               "role_family": "salesforce", "status": "prioritized", "score": 36.2,
                                               "h": 78.0, "f": 44.4, "c": 100.0, "p": 0.0, "r": 0.0,
                                               "demand_kind": "own", "excluded_reason": None,
                                               "metrics": {"velocity": 5.71, "low_history": False}})
        self.c1["jobs"].insert_one({"_id": 501, "id": 501, "company": "Beta Systems Inc.", "title": "SAP FICO"})
        self.c1["vendor_contacts"].insert_one({"_id": 9, "id": 9, "vendor": "Acme", "name": "QA Person"})

    def add(self, trigger=7, user=None, **kw):
        body = self.api.OutcomeIn(**kw)
        return self.api.add_opportunity_outcome(trigger, body, user or self.member)

    def trigger(self):
        return self.c1["demand_triggers"].find_one({"_id": 7})

    def test_first_contact_suggests_but_never_moves_the_status(self):
        out = self.add(stage="contacted", channel="email", contact_id=9)
        self.assertEqual(out["suggest_status"], "buyer_qualification")
        t = self.trigger()
        self.assertEqual((t["status"], t["outcome_stage"]), ("prioritized", "contacted"))  # Kratika e
        self.assertEqual(out["signal"]["score"], 36.2)  # Kratika d: the signal as it was
        self.assertEqual(out["signal"]["velocity"], 5.71)
        self.assertEqual((out["company_key"], out["by_user"], out["contact_id"]), ("acme", 1, 9))

    def test_track_summary_and_listing_filter(self):
        self.add(stage="contacted", happened_on="2026-11-20")
        self.add(stage="submitted", candidates=2, happened_on="2026-11-25")
        self.assertIsNone(self.add(stage="reply", happened_on="2026-11-22")["suggest_status"])
        t = self.trigger()
        self.assertEqual(t["outcome_stage"], "submitted")
        steps = self.api.opportunity_outcomes(7)["items"]
        self.assertEqual([s["stage"] for s in steps], ["contacted", "reply", "submitted"])  # by date
        self.assertEqual([s["happened_on"] for s in steps], ["2026-11-20", "2026-11-22", "2026-11-25"])
        args = dict(status=None, role_family=None, company=None, min_score=0.0, include_excluded=False, page=1,
                    page_size=25)
        self.assertEqual(self.api.list_opportunities(**args, sales_stage="in_progress")["total"], 1)
        self.assertEqual(self.api.list_opportunities(**args, sales_stage="none")["total"], 0)
        self.assertEqual(self.api.list_opportunities(**args, sales_stage=None)["items"][0]["outcome_stage"],
                         "submitted")

    def test_outcome_without_a_trigger_from_job_ids(self):  # Kratika a
        body = self.api.CompanyOutcomeIn(stage="contacted", job_ids=[501], channel="email")
        out = self.api.add_company_outcome(body, self.member)
        self.assertEqual((out["company_key"], out["trigger_id"], out["signal"]), ("beta systems", None, None))
        self.assertEqual(len(self.api.company_outcomes("Beta Systems")["items"]), 1)

    def test_rules_answer_422(self):
        from fastapi import HTTPException

        for kw in (dict(stage="lost"), dict(stage="reply", happened_on="2099-01-01"),
                   dict(stage="contacted", contact_id=404)):
            with self.assertRaises(HTTPException) as ctx:
                self.add(**kw)
            self.assertEqual(ctx.exception.status_code, 422, kw)
        with self.assertRaises(HTTPException) as ctx:
            self.api.add_company_outcome(self.api.CompanyOutcomeIn(stage="contacted"), self.member)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(self.c1["opportunity_outcomes"].count_documents({}), 0)

    def test_outcome_at_is_the_date_of_the_step_that_sets_the_stage(self):
        self.add(stage="contacted", happened_on="2026-11-20")
        self.add(stage="submitted", happened_on="2026-11-25")
        self.add(stage="reply", happened_on="2026-11-22")  # entered later, earlier date and a smaller stage
        t = self.trigger()
        self.assertEqual(t["outcome_stage"], "submitted")
        self.assertEqual(t["outcome_at"].date(), date(2026, 11, 25))
        self.add(stage="meeting", happened_on="2026-11-21")  # a smaller stage, back-dated: nothing moves
        self.assertEqual(self.trigger()["outcome_at"].date(), date(2026, 11, 25))

    def test_export_neutralises_formulas(self):
        self.add(stage="contacted", note="=HYPERLINK(\"http://x.test\")")
        text = self.api.outcomes_export(self.admin).body.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", text)

    def test_lost_then_new_contact_reopens(self):
        self.add(stage="contacted", happened_on="2026-11-01")
        self.add(stage="lost", lost_reason="no_candidate", happened_on="2026-11-05")
        self.assertEqual(self.trigger()["outcome_stage"], "lost")
        self.add(stage="contacted", happened_on="2026-11-28")
        self.assertEqual(self.trigger()["outcome_stage"], "contacted")

    def test_summary_and_export(self):
        self.add(stage="contacted", happened_on="2026-11-01")
        self.add(stage="placed", rate={"amount": 45, "currency": "USD", "unit": "hour"}, happened_on="2026-11-30")
        s = self.api.outcomes_summary()
        self.assertEqual((s["by_stage"]["contacted"], s["by_stage"]["placed"]), (1, 1))
        self.assertEqual(s["by_role_family"]["salesforce"], {"contacted": 1, "placed": 1})
        self.assertEqual(list(s["by_month"]), ["2026-11"])
        resp = self.api.outcomes_export(self.admin)
        text = resp.body.decode("utf-8-sig")
        self.assertTrue(text.startswith("id,happened_on,stage,company_key"))
        self.assertIn("placed", text)
        self.assertIn("45.0,USD,hour", text)

    def test_contact_picker_lists_the_companys_people(self):
        self.c1["vendor_contacts"].update_one({"_id": 9}, {"$set": {"vendor_key": "acme", "work_email": "qa@acme.test",
                                                                    "role": "recruiter"}})
        people = self.api.opportunity_contacts(7)
        self.assertEqual([p.id for p in people], [9])
        self.assertEqual(people[0].channel, "work_email")

    def test_history_collection_and_no_edit_routes(self):
        from app.mongo import router

        self.assertTrue(router.is_history("opportunity_outcomes"))  # Kratika b
        paths = {(r.path, m) for r in self.api.router.routes for m in getattr(r, "methods", [])}
        self.assertFalse({p for p, m in paths if "outcomes" in p and m in ("PUT", "PATCH", "DELETE")})


if __name__ == "__main__":
    unittest.main()
