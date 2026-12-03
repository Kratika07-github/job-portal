"""
Agent 3 eligibility memory with scopes and expiry (2 Dec, plan 3.4): pure picking rules, and on mongomock the job
page route, the requirement link and the daily expiry check.

    python -m unittest tests.test_eligibility_memory_scopes -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone

from app.eligibility import memory
from tests.test_eligibility_memory_eval import LIKELY_INTEL, label
from tests.test_eligibility_store import HAS_MONGOMOCK, MongoTestCase

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def ans(answer, scope="company", days_ago=0, expires_in=100, family=None, jobs=(), req=None, aid=None):
    at = NOW - timedelta(days=days_ago)
    return {"id": aid or f"{scope}{answer}{days_ago}", "answer": answer, "scope": scope, "role_family": family,
            "job_ids": list(jobs), "requirement_id": req, "source": "manual", "note": None, "by_user": 1, "at": at,
            "expires_on": NOW + timedelta(days=expires_in)}


class Pick(unittest.TestCase):
    def test_most_specific_valid_answer_wins(self):
        doc = {"answers": [ans("no", "company"), ans("yes", "skill_area", family="servicenow"),
                           ans("yes", "jobs", jobs=[7], req=3)]}
        self.assertEqual(memory.pick(doc, 7, "servicenow", TODAY)[0]["scope"], "jobs")
        self.assertEqual(memory.pick(doc, 8, "servicenow", TODAY)[0]["scope"], "skill_area")
        self.assertEqual(memory.pick(doc, 8, "sap", TODAY)[0]["answer"], "no")  # company-wide
        self.assertEqual(memory.pick({"answers": [ans("yes", "jobs", jobs=[7])]}, 8, "sap", TODAY), (None, None))

    def test_newest_wins_within_a_scope(self):
        doc = {"answers": [ans("no", days_ago=30), ans("yes", days_ago=1)]}
        self.assertEqual(memory.pick(doc, 1, None, TODAY)[0]["answer"], "yes")

    def test_expired_answers_do_not_apply_but_are_shown(self):
        doc = {"answers": [ans("yes", "skill_area", family="sap", expires_in=-1), ans("no", "company")]}
        best, stale = memory.pick(doc, 1, "sap", TODAY)
        self.assertEqual((best["answer"], stale["scope"]), ("no", "skill_area"))  # falls back to company
        best, stale = memory.pick({"answers": [ans("yes", expires_in=-1)]}, 1, None, TODAY)
        self.assertEqual((best, stale["answer"]), (None, "yes"))
        self.assertTrue(memory.is_active(ans("yes", expires_in=0), TODAY))  # the last day still counts

    def test_pre_2_dec_documents_are_one_company_answer_that_expires(self):
        old = {"answer": "yes", "note": "desk", "at": NOW - timedelta(days=10), "by_user": 7}
        [a] = memory.answers_of(old)
        self.assertEqual((a["scope"], a["answer"], a["note"]), ("company", "yes", "desk"))
        self.assertEqual(a["expires_on"], old["at"] + timedelta(days=180))
        self.assertEqual(memory.answers_of({"answer": None}), [])
        too_old = {"answer": "yes", "at": NOW - timedelta(days=200)}
        self.assertEqual(memory.pick(too_old, 1, None, TODAY)[0], None)

    def test_reasons_name_the_scope(self):
        r = label(LIKELY_INTEL, ans("yes", "skill_area", family="sap"))
        self.assertEqual(r["classification"], "Eligible")
        self.assertIn("India is OK for SAP roles", r["reasons"][0].replace("delivery from India is OK", "India is OK"))
        self.assertEqual(r["memory"]["scope"], "skill_area")
        r = label(LIKELY_INTEL, ans("yes", "jobs", jobs=[1], req=12))
        self.assertIn("for requirement 12", r["reasons"][0])

    def test_fingerprint_changes_with_scope_and_expiry(self):
        a = ans("yes")
        self.assertNotEqual(memory.fingerprint(a), memory.fingerprint({**a, "expires_on": NOW}))
        self.assertNotEqual(memory.fingerprint(a), memory.fingerprint({**a, "scope": "skill_area"}))
        self.assertEqual(memory.fingerprint(None), "")

    def test_said_no_only_counts_a_valid_company_wide_no(self):
        self.assertEqual(memory.said_no({"answers": [ans("no", days_ago=3)]}, TODAY), TODAY - timedelta(days=3))
        self.assertIsNone(memory.said_no({"answers": [ans("no", "skill_area", family="sap")]}, TODAY))
        self.assertIsNone(memory.said_no({"answers": [ans("no", expires_in=-5)]}, TODAY))


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Store(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo import codec

        now = datetime.now(timezone.utc)
        for i, fam in ((1, "sap"), (2, "sap"), (3, "servicenow")):
            self.c1["jobs"].insert_one({"_id": i, "id": i, "source": "greenhouse", "source_job_id": f"g{i}",
                                        "title": "Consultant", "company": "Acme Inc.", "location_raw": "Remote",
                                        "last_seen_at": now})
            self.c2["job_texts"].insert_one({"_id": i, "z": codec.pack_text("Remote. 6 month contract.")})
            self.c1["job_intel"].insert_one({"_id": i, "job_id": i, "rules_version": "rules-24", "input_hash": f"h{i}",
                                             "role_family": fam, "lifecycle_state": "normalized",
                                             "has_restriction": False, "data_z": codec.pack_json(LIKELY_INTEL),
                                             "processed_at": now})
        from app.eligibility.store import assess_ids

        assess_ids(None, [1, 2, 3], log=lambda *a: None)
        from app.mongo.docs import Doc

        self.user = Doc({"_id": 5, "id": 5, "is_admin": True})

    def labels(self):
        from app.mongo import router  # written to the last cluster (3 Dec), older copies in cluster 1
        return {d["_id"]: d["classification"] for c in reversed(router.collections_for_read("job_assessments"))
                for d in c.find()}

    def answer(self, job_id, value, scope):
        from app.routes import jobs as api

        return api.set_company_eligibility(job_id, api.CompanyAnswer(answer=value, scope=scope), self.user)

    def test_skill_area_answer_changes_only_that_area(self):
        out = self.answer(1, "yes", "skill_area")
        self.assertEqual(self.labels(), {1: "Eligible", 2: "Eligible", 3: "Likely"})
        self.assertEqual((out["changed"], out["company_memory"]["scope"]), (2, "skill_area"))
        self.answer(3, "no", "company")
        self.assertEqual(self.labels(), {1: "Eligible", 2: "Eligible", 3: "Restricted"})  # sap: more specific yes
        self.answer(1, None, "skill_area")  # forget the sap answer: company "no" for all
        self.assertEqual(set(self.labels().values()), {"Restricted"})

    def test_job_only_answer_and_the_job_page(self):
        from app.mongo import web

        self.answer(2, "yes", "job")
        self.assertEqual(self.labels(), {1: "Likely", 2: "Eligible", 3: "Likely"})
        pub = memory.public(memory.get("Acme Inc."), 1, "sap")
        self.assertEqual((pub["answer"], pub["applies"], len(pub["answers"])), (None, False, 1))
        pub = memory.public(memory.get("Acme Inc."), 2, "sap")
        self.assertEqual((pub["answer"], pub["scope"], pub["applies"]), ("yes", "jobs", True))
        self.assertIsNotNone(web.eligibility_detail(2))

    def test_skill_area_needs_one(self):
        from fastapi import HTTPException

        self.c1["job_intel"].update_one({"_id": 1}, {"$set": {"role_family": None}})
        with self.assertRaises(HTTPException) as ctx:
            self.answer(1, "yes", "skill_area")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_daily_check_reassesses_expired_answers_and_reminds(self):
        memory.set_answer("Acme Inc.", "yes", None, 5, now=datetime.now(timezone.utc) - timedelta(days=181))
        self.assertEqual(set(self.labels().values()), {"Likely"})  # set without a re-assess: still the rules
        memory._expiry_state["day"] = None
        out = memory.expiry_daily(log=lambda *_: None)
        self.assertEqual(out["expired_companies"], 1)
        self.assertEqual(set(self.labels().values()), {"Likely"})  # expired: rules only
        self.assertIsNone(memory.expiry_daily(log=lambda *_: None))  # once a day

        memory._expiry_state["day"] = None
        memory.set_answer("Acme Inc.", "no", None, 5, now=datetime.now(timezone.utc) - timedelta(days=360))
        out = memory.expiry_daily(log=lambda *_: None)
        self.assertEqual(out["reminders"], 1)
        bell = self.c1["notifications"].find_one({"kind": "eligibility.expiring"})
        self.assertIn("Ask Acme Inc. again: no India delivery", bell["title"])

    def test_confirmed_requirement_remembers_its_jobs_only_and_cancel_forgets(self):
        from app.routes import requirements as rapi

        r = rapi.add_requirement(rapi.RequirementIn(title="SAP FICO", company="Acme Inc.", buyer_name="PM",
                                                    india_delivery="yes", vendor_accepted="yes", job_ids=[1]),
                                 self.user)
        rapi.change_requirement_status(r["id"], rapi.StatusIn(status="confirmed"), self.user)
        self.assertEqual(self.labels(), {1: "Eligible", 2: "Likely", 3: "Likely"})  # not the whole company
        [a] = memory.answers_of(memory.get("Acme Inc."))
        self.assertEqual((a["scope"], a["requirement_id"], a["source"], a["job_ids"]),
                         ("jobs", r["id"], "requirement", [1]))
        rapi.change_requirement_status(r["id"], rapi.StatusIn(status="cancelled", note="test entry"), self.user)
        self.assertEqual(memory.answers_of(memory.get("Acme Inc.")), [])
        self.assertEqual(self.labels()[1], "Likely")


if __name__ == "__main__":
    unittest.main()
