"""
Confirmed Requirements (System 1 plan, object 3; 2 Dec): validation (pure) and the store + API on mongomock.

    python -m unittest tests.test_requirements -v
"""

import importlib.util
import unittest
from datetime import date

from app.demand import requirements as req

TODAY = date(2026, 12, 2)
BASE = {"title": "ServiceNow ITOM developer", "buyer_name": "Delivery lead"}


class Validate(unittest.TestCase):
    def ok(self, **kw):
        return req.validate({**BASE, **kw}, TODAY)

    def bad(self, msg, partial=False, **kw):
        with self.assertRaises(req.RequirementError) as ctx:
            req.validate(kw if partial else {**BASE, **kw}, TODAY, partial=partial)
        self.assertIn(msg, str(ctx.exception))

    def test_minimal_requirement_keeps_unknowns_unknown(self):
        out = self.ok()
        self.assertEqual(out["title"], "ServiceNow ITOM developer")
        self.assertIsNone(out["positions"])  # not given: never 1
        self.assertEqual((out["india_delivery"], out["vendor_accepted"]), ("unknown", "unknown"))
        self.assertIsNone(out["engagement_model"])
        self.assertEqual(out["buyer_said_on"], TODAY)

    def test_who_confirmed_is_required(self):
        with self.assertRaises(req.RequirementError) as ctx:
            req.validate({"title": "SAP ABAP"}, TODAY)
        self.assertIn("who confirmed it", str(ctx.exception))
        self.assertEqual(req.validate({"title": "SAP ABAP", "buyer_contact_id": 9}, TODAY)["buyer_contact_id"], 9)

    def test_title_and_text_lengths(self):
        self.bad("title is required", title="  ")
        self.bad("title must be", title="x")
        self.bad("note must be", note="x" * 2001)
        self.assertEqual(self.ok(title="  SAP   FICO  ")["title"], "SAP FICO")

    def test_positions_and_duration_are_whole_numbers(self):
        self.assertEqual(self.ok(positions=4)["positions"], 4)
        for bad in (0, 501, "3", 2.5, True):
            self.bad("positions must be", positions=bad)
        self.bad("duration_months must be", duration_months=61)

    def test_answers_and_choices(self):
        self.bad("india_delivery must be", india_delivery="maybe")
        self.bad("engagement_model must be", engagement_model="freelance-ish")
        self.bad("role_family must be", role_family="plumbing")
        self.bad("confirmed_via must be", confirmed_via="fax")
        out = self.ok(india_delivery="yes", vendor_accepted="no", engagement_model="offshore_subcontract",
                      role_family="servicenow", confirmed_via="meeting")
        self.assertEqual((out["india_delivery"], out["vendor_accepted"]), ("yes", "no"))

    def test_skills_are_ontology_ids(self):
        out = self.ok(skills_mandatory=["sn_discovery", "sn_cmdb", "sn_discovery"],
                      skills_preferred=["sn_cmdb", "sn_service_mapping"], other_skills=[" Jira ", "", "Jira"])
        self.assertEqual(out["skills_mandatory"], ["sn_discovery", "sn_cmdb"])
        self.assertEqual(out["skills_preferred"], ["sn_service_mapping"])  # mandatory wins
        self.assertEqual(out["other_skills"], ["Jira"])
        self.bad("not in the ontology", skills_mandatory=["servicenow wizardry"])

    def test_dates_and_rate(self):
        self.bad("cannot be in the future", buyer_said_on="2026-12-03")
        self.assertEqual(self.ok(start_date="2027-01-15")["start_date"], date(2027, 1, 15))  # a start may be ahead
        self.bad("must be a date", start_date="next month")
        self.assertEqual(self.ok(rate={"amount": "40", "currency": "usd", "unit": "hour"})["rate"],
                         {"amount": 40.0, "currency": "USD", "unit": "hour"})
        self.bad("rate:", rate={"amount": 40, "currency": "US", "unit": "hour"})

    def test_partial_validation_checks_only_given_fields(self):
        self.assertEqual(req.validate({"positions": 2}, TODAY, partial=True), {"positions": 2})
        self.bad("positions must be", partial=True, positions=0)

    def test_confirm_needs_two_yes_answers(self):
        doc = {"buyer_name": "x", "india_delivery": "yes", "vendor_accepted": "yes"}
        self.assertIsNone(req.can_confirm(doc))
        self.assertIn("India delivery", req.can_confirm({**doc, "india_delivery": "unknown"}))
        self.assertIn("vendor", req.can_confirm({**doc, "vendor_accepted": "unknown"}))
        self.assertIn("reject it", req.can_confirm({**doc, "vendor_accepted": "no"}))
        self.assertIn("Who confirmed", req.can_confirm({**doc, "buyer_name": None}))

    def test_steps_per_role(self):
        self.assertEqual(req.allowed_steps("pending_review", False), [])
        self.assertEqual(req.allowed_steps("pending_review", True), ["confirmed", "rejected"])
        self.assertEqual(req.allowed_steps("sourcing", False), ["filled", "on_hold", "submitted"])
        self.assertIn("cancelled", req.allowed_steps("sourcing", True))
        self.assertEqual(req.allowed_steps("filled", True), [])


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
        from app.routes import opportunities as opp_api
        from app.routes import requirements as api

        self.api, self.opp_api = api, opp_api
        self.member = Doc({"_id": 1, "id": 1, "email": "member@qa.example.test", "is_admin": False})
        self.admin = Doc({"_id": 2, "id": 2, "email": "admin@qa.example.test", "is_admin": True})
        self.c1["demand_triggers"].insert_one({"_id": 7, "id": 7, "company_key": "acme", "company": "Acme",
                                               "role_family": "servicenow", "status": "buyer_qualification",
                                               "score": 36.2, "h": 78.0, "f": 44.4, "c": 100.0, "p": 0.0, "r": 0.0,
                                               "demand_kind": "own"})
        self.c1["jobs"].insert_one({"_id": 501, "id": 501, "company": "Beta Systems Inc.", "title": "SAP FICO"})
        self.c1["vendor_contacts"].insert_one({"_id": 9, "id": 9, "vendor": "Acme", "name": "QA Person",
                                               "title": "Delivery Manager"})

    def add(self, user=None, **kw):
        body = {"title": "ServiceNow ITOM developer", "trigger_id": 7, "buyer_contact_id": 9, **kw}
        return self.api.add_requirement(self.api.RequirementIn(**body), user or self.member)

    def status(self, rid, to, user=None, note=None):
        return self.api.change_requirement_status(rid, self.api.StatusIn(status=to, note=note), user or self.admin)

    def http_error(self, fn, *args, **kw):
        from fastapi import HTTPException

        with self.assertRaises(HTTPException) as ctx:
            fn(*args, **kw)
        return ctx.exception

    def test_create_from_an_opportunity_waits_for_review_and_rings_the_bell(self):
        r = self.add(positions=3, skills_mandatory=["sn_discovery"])
        self.assertEqual((r["status"], r["company_key"], r["company"], r["role_family"]),
                         ("pending_review", "acme", "Acme", "servicenow"))
        self.assertEqual(r["signal"]["score"], 36.2)  # the signal as it was
        self.assertFalse(r["counts_as_confirmed"])
        self.assertIn("India delivery", r["confirm_blocker"])
        bell = self.c1["notifications"].find_one({"kind": "requirement"})
        self.assertIn("Acme", bell["title"])
        self.assertIn("3 positions", bell["message"])
        self.assertEqual(self.c1["demand_triggers"].find_one({"_id": 7})["status"], "buyer_qualification")

    def test_company_from_jobs_or_name_and_rules_answer_422(self):
        r = self.api.add_requirement(self.api.RequirementIn(title="SAP FICO consultant", job_ids=[501],
                                                            buyer_name="PM"), self.member)
        self.assertEqual((r["company_key"], r["trigger_id"], r["signal"]), ("beta systems", None, None))
        r2 = self.api.add_requirement(self.api.RequirementIn(title="Data engineer", company="Gamma LLC",
                                                             buyer_name="CTO"), self.member)
        self.assertEqual(r2["company_key"], "gamma")
        for kw in (dict(buyer_contact_id=None), dict(buyer_contact_id=404), dict(trigger_id=99),
                   dict(company="Other Corp"), dict(skills_mandatory=["nope"])):
            self.assertEqual(self.http_error(self.add, **kw).status_code, 422, kw)
        e = self.http_error(self.api.add_requirement, self.api.RequirementIn(title="QA lead", buyer_name="x"),
                            self.member)
        self.assertEqual(e.status_code, 422)
        self.assertEqual(self.c1["requirements"].count_documents({}), 2)

    def test_only_admins_confirm_and_only_with_two_yes_answers(self):
        rid = self.add()["id"]
        self.assertEqual(self.http_error(self.status, rid, "confirmed", self.member).status_code, 403)
        e = self.http_error(self.status, rid, "confirmed")
        self.assertEqual(e.status_code, 409)
        self.assertIn("India delivery", e.detail)
        self.api.edit_requirement(rid, self.api.RequirementFacts(india_delivery="yes", vendor_accepted="yes",
                                                                 positions=2), self.member)
        out = self.status(rid, "confirmed", note="call on 2 Dec")
        self.assertEqual((out["status"], out["confirmed_by"]), ("confirmed", 2))
        self.assertTrue(out["counts_as_confirmed"])
        self.assertEqual(out["suggest_trigger_status"], "confirmed")  # offered, never set
        self.assertEqual(self.c1["demand_triggers"].find_one({"_id": 7})["status"], "buyer_qualification")

    def test_confirm_writes_one_event(self):
        rid = self.add(india_delivery="yes", vendor_accepted="yes", positions=2,
                       skills_mandatory=["sn_discovery"])["id"]
        self.assertEqual(self.c1["job_events"].count_documents({}), 0)  # nothing before the confirm
        self.status(rid, "confirmed")
        ev = self.c1["job_events"].find_one({"event_type": "requirement.confirmed"})
        self.assertEqual(ev["idempotency_key"], f"requirement.confirmed:{rid}")
        self.assertEqual((ev["schema_version"], ev["producer_version"]), ("1.0", "requirements/1.0"))
        self.assertEqual((ev["payload"]["positions"], ev["payload"]["skills_mandatory"]), (2, ["sn_discovery"]))
        from app.demand import requirements
        from app.mongo import radar

        radar.write_events([requirements._event(self.c1["requirements"].find_one({"_id": rid}))])  # replay
        self.assertEqual(self.c1["job_events"].count_documents({"event_type": "requirement.confirmed"}), 1)

    def test_status_steps_reasons_and_final(self):
        rid = self.add(india_delivery="yes", vendor_accepted="yes")["id"]
        self.assertEqual(self.http_error(self.status, rid, "sourcing").status_code, 409)  # not confirmed yet
        self.status(rid, "confirmed")
        self.status(rid, "sourcing", self.member)
        self.status(rid, "submitted", self.member)
        self.assertEqual(self.http_error(self.status, rid, "cancelled", self.member).status_code, 403)
        self.assertEqual(self.http_error(self.status, rid, "cancelled").status_code, 422)  # say why
        self.status(rid, "filled", self.member)
        self.assertEqual(self.http_error(self.status, rid, "sourcing").status_code, 409)  # final
        d = self.api.get_requirement(rid, self.member)
        self.assertEqual([h["to"] for h in d["history"] if h["action"] == "status"],
                         ["confirmed", "sourcing", "submitted", "filled"])
        self.assertEqual(d["allowed_steps"], [])
        self.assertTrue(d["counts_as_confirmed"])  # filled after a confirm still counts
        self.assertEqual(d["buyer_contact"]["name"], "QA Person")

    def test_a_cancelled_requirement_leaves_the_counts(self):
        rid = self.add(india_delivery="yes", vendor_accepted="yes", positions=2)["id"]
        self.status(rid, "confirmed")
        self.assertEqual(self.api.requirements_summary()["confirmed_this_month"], 1)
        self.status(rid, "cancelled", note="test entry")
        s = self.api.requirements_summary()
        self.assertEqual((s["confirmed_this_month"], s["buyer_confirmed"]["requirements"]), (0, 0))

    def test_reject_needs_a_reason_and_is_final(self):
        rid = self.add(vendor_accepted="no")["id"]
        self.assertIn("reject it", self.http_error(self.status, rid, "confirmed").detail)
        self.status(rid, "rejected", note="buyer uses W2 only")
        self.assertEqual(self.http_error(self.api.edit_requirement, rid, self.api.RequirementFacts(positions=2),
                                         self.admin).status_code, 409)

    def test_edits_pending_by_anyone_confirmed_by_admins_only(self):
        rid = self.add(india_delivery="yes", vendor_accepted="yes")["id"]
        out = self.api.edit_requirement(rid, self.api.RequirementFacts(positions=5, note="two more"), self.member)
        self.assertEqual(out["positions"], 5)
        self.status(rid, "confirmed")
        self.assertEqual(self.http_error(self.api.edit_requirement, rid, self.api.RequirementFacts(positions=6),
                                         self.member).status_code, 403)
        e = self.http_error(self.api.edit_requirement, rid, self.api.RequirementFacts(india_delivery="unknown"),
                            self.admin)
        self.assertEqual(e.status_code, 422)  # a confirmed requirement must stay confirmable
        self.api.edit_requirement(rid, self.api.RequirementFacts(positions=6), self.admin)
        hist = self.api.get_requirement(rid, self.admin)["history"]
        self.assertEqual([h.get("fields") for h in hist if h["action"] == "edited"], [["note", "positions"],
                                                                                     ["positions"]])

    def test_summary_counts_known_and_unknown_positions(self):
        a = self.add(india_delivery="yes", vendor_accepted="yes", positions=3)["id"]
        b = self.add(india_delivery="yes", vendor_accepted="yes")["id"]  # positions not given
        self.add()  # still pending
        self.status(a, "confirmed")
        self.status(b, "confirmed")
        s = self.api.requirements_summary()
        self.assertEqual(s["buyer_confirmed"], {"requirements": 2, "positions_known": 3, "positions_unknown": 1})
        self.assertEqual(s["pending_review"], 1)
        self.assertEqual(s["by_role_family"]["servicenow"], {"requirements": 2, "positions_known": 3})
        self.assertEqual(s["confirmed_this_month"], 2)
        lst = self.api.list_requirements(status="open", role_family=None, company=None, trigger_id=None, page=1,
                                         page_size=25)
        self.assertEqual((lst["total"], lst["items"][0]["status"]), (3, "pending_review"))  # pending first
        self.assertEqual(self.api.list_requirements(status="active", role_family=None, company="acm", trigger_id=7,
                                                    page=1, page_size=25)["total"], 2)

    def test_sales_steps_name_a_requirement(self):
        rid = self.add(india_delivery="yes", vendor_accepted="yes")["id"]
        step = self.opp_api.add_opportunity_outcome(7, self.opp_api.OutcomeIn(stage="submitted", candidates=2,
                                                                               requirement_id=rid), self.member)
        self.assertEqual(step["requirement_id"], rid)
        self.assertEqual([o["stage"] for o in self.api.get_requirement(rid, self.member)["outcomes"]], ["submitted"])
        other = self.api.add_requirement(self.api.RequirementIn(title="Data engineer", company="Gamma",
                                                                buyer_name="CTO"), self.member)["id"]
        from fastapi import HTTPException

        with self.assertRaises(HTTPException) as ctx:  # another company's requirement
            self.opp_api.add_opportunity_outcome(7, self.opp_api.OutcomeIn(stage="submitted", requirement_id=other),
                                                 self.member)
        self.assertEqual(ctx.exception.status_code, 422)
        out = self.opp_api.add_company_outcome(self.opp_api.CompanyOutcomeIn(stage="interview", requirement_id=other),
                                               self.member)
        self.assertEqual((out["company_key"], out["trigger_id"]), ("gamma", None))  # company from the requirement

    def test_skill_options_are_the_ontology(self):
        opts = {o["id"]: o for o in self.api.skill_options()}
        self.assertEqual(opts["sn_discovery"]["platform"], "servicenow")
        self.assertIn("discovery", opts["sn_discovery"]["synonyms"])  # the picker also matches what JDs say

    def test_no_delete_route_and_live_collection(self):
        from app.mongo import router

        self.assertFalse(router.is_history("requirements"))
        methods = {m for r in self.api.router.routes for m in getattr(r, "methods", [])}
        self.assertNotIn("DELETE", methods)


if __name__ == "__main__":
    unittest.main()
