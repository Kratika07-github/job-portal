"""
Company entity resolution (plan 1.3, 2 Dec): names that are one company become one key; different companies never
merge on a guess; a merge moves every stored record without losing or double counting anything.

    python -m unittest tests.test_companies -v
"""

import importlib.util
import unittest
from collections import Counter
from datetime import date, datetime, timezone

from app.companies import entities as e

try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


def C(jobs, doms=(), boards=()):
    return {"names": Counter(), "jobs": jobs, "domains": set(doms), "boards": set(boards)}


class Level1(unittest.TestCase):
    """Only the writing differs: always the same key."""

    def test_same_company_written_differently(self):
        same = [("Wipro Ltd", "WIPRO Limited", "Wipro Technologies", "Wipro, Inc."),
                ("Amazon.com, Inc.", "Amazon"), ("Deloitte LLP", "Deloitte"), ("Nestlé S.A.", "Nestle"),
                ("Johnson & Johnson", "Johnson and Johnson"), ("The Hartford", "Hartford"),
                ("J.P. Morgan", "JP Morgan"), ("U.S. Bank", "US Bank"), ("JPMorgan Chase Bank, N.A.", "JPMorgan Chase Bank"),
                ("Infosys Pvt Ltd", "Infosys"), ("SAP SE", "SAP"), ("Siemens AG", "Siemens")]
        for names in same:
            self.assertEqual(len({e.raw_key(n) for n in names}), 1, names)

    def test_different_companies_stay_different(self):
        for a, b in (("Tech Mahindra", "Mahindra"), ("Bank of America", "Bank of the West"),
                     ("Apex Systems", "Apex Solutions"), ("General Motors", "General Mills"),
                     ("Delta Air Lines", "Delta Dental"), ("Tata Consultancy Services", "Tata Steel")):
            self.assertNotEqual(e.raw_key(a), e.raw_key(b), (a, b))

    def test_core_and_acronym(self):
        self.assertEqual(e.core_key(e.raw_key("Wipro Digital")), "wipro")
        self.assertEqual(e.core_key(e.raw_key("Cognizant Technology Solutions")), "cognizant")
        self.assertIsNone(e.core_key("bank of america"))  # never "bank of"
        self.assertEqual(e.acronym("tata consultancy services"), "tcs")
        self.assertEqual(e.acronym("international business machines"), "ibm")
        self.assertIsNone(e.acronym("wipro"))

    def test_domain_of(self):
        self.assertEqual(e.domain_of("https://careers.wipro.com/job/1"), "wipro.com")
        self.assertEqual(e.domain_of("https://jobs.tcs.co.in/x"), "tcs.co.in")
        for platform in ("https://boards.greenhouse.io/wipro/jobs/1", "https://wipro.wd5.myworkdayjobs.com/x",
                         "https://www.linkedin.com/jobs/1", None, "mailto:hr@x.com"):
            self.assertIsNone(e.domain_of(platform), platform)


class Plan(unittest.TestCase):
    """Level 2 (evidence) and level 3 (a person)."""

    def test_descriptor_variant_merges_only_with_evidence(self):
        companies = {"wipro": C(40, ["wipro.com"]), "wipro digital": C(5, ["wipro.com"]),
                     "apex systems": C(50, ["apexsystems.com"]), "apex solutions": C(3, ["apexsol.com"])}
        auto, suggest = e.plan_merges(companies, set())
        self.assertEqual([(m["from"], m["to"], m["how"]) for m in auto], [("wipro digital", "wipro", "auto:domain")])
        self.assertEqual(auto[0]["evidence"]["domains"], ["wipro.com"])
        self.assertIn(("apex solutions", "apex systems"), [(s["a"], s["b"]) for s in suggest])  # a person decides

    def test_same_ats_board_is_evidence_but_a_shared_platform_is_not(self):
        companies = {"globex": C(9, boards=["greenhouse:globex"]), "globex services": C(2, boards=["greenhouse:globex"])}
        auto, _ = e.plan_merges(companies, set())
        self.assertEqual(auto[0]["how"], "auto:board")
        crowd = {f"co{i} services": C(1, ["jobsplatform.com"]) for i in range(5)}  # a domain many names share
        crowd.update({"co1": C(3, ["jobsplatform.com"])})
        auto, suggest = e.plan_merges(crowd, set())
        self.assertEqual(auto, [])
        self.assertTrue(any(s["a"] == "co1 services" for s in suggest))

    def test_prefix_acronym_and_rejected_pairs(self):
        companies = {"accenture": C(60), "accenture federal": C(9), "tcs": C(10), "tata consultancy services": C(30)}
        _, suggest = e.plan_merges(companies, set())
        whys = {(s["a"], s["b"]): s["why"] for s in suggest}
        self.assertEqual(whys[("accenture federal", "accenture")], "one name starts the other")
        self.assertEqual(whys[("tcs", "tata consultancy services")], "acronym")
        _, suggest = e.plan_merges(companies, {"tata consultancy services|tcs"})
        self.assertNotIn(("tcs", "tata consultancy services"), [(s["a"], s["b"]) for s in suggest])


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Store(MongoTestCase):
    def setUp(self):
        super().setUp()
        e.aliases(refresh=True)
        self.addCleanup(lambda: e.aliases(refresh=True))
        from app.mongo.docs import Doc

        self.admin = Doc({"_id": 2, "id": 2, "email": "admin@qa.example.test", "is_admin": True})

    def D(self, d):
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)

    def test_merge_resolve_loops_and_separate(self):
        self.assertTrue(e.merge("wipro digital", "wipro", "admin", 2)["merged"])
        self.assertEqual(e.company_key("Wipro Digital"), "wipro")
        self.assertEqual(e.company_key("WIPRO DIGITAL LLP"), "wipro")
        self.assertFalse(e.merge("wipro", "wipro digital", "admin")["merged"])  # already one company: no loop
        e.merge("wipro", "wipro group india", "admin")  # chains: everything points at the final key
        self.assertEqual(e.company_key("Wipro Digital"), "wipro group india")
        out = e.separate("wipro digital", None, 2)
        self.assertTrue(out["separated"])
        self.assertEqual(e.company_key("Wipro Digital"), "wipro digital")
        self.assertFalse(e.merge("wipro digital", "wipro group india", "auto:domain")["merged"])  # a person said no
        self.assertTrue(e.merge("wipro digital", "wipro group india", "admin")["merged"])  # a person may change it

    def test_rekey_moves_every_record_without_double_counting(self):
        from app.companies import rekey

        mdb = self.c1
        d1, d2 = date(2026, 11, 20), date(2026, 11, 25)
        # the same opening under two names, and one opening only under the old name
        mdb["opening_ledger"].insert_many([
            {"_id": 1, "cluster_key": "wipro|sap fico|remote", "company_key": "wipro", "first_seen_on": self.D(d2),
             "last_seen_on": self.D(d2), "posting_count": 1, "sources": "lever", "job_ids": [1], "country": None},
            {"_id": 2, "cluster_key": "wipro digital|sap fico|remote", "company_key": "wipro digital",
             "first_seen_on": self.D(d1), "last_seen_on": self.D(d1), "posting_count": 2, "sources": "greenhouse",
             "job_ids": [2], "country": "India"},
            {"_id": 3, "cluster_key": "wipro digital|abap|remote", "company_key": "wipro digital",
             "first_seen_on": self.D(d1), "last_seen_on": self.D(d1), "posting_count": 1, "sources": "greenhouse",
             "job_ids": [3]}])
        mdb["demand_companies"].insert_many([
            {"_id": "wipro", "company_key": "wipro", "company": "Wipro", "history_start": self.D(d2), "target_id": None},
            {"_id": "wipro digital", "company_key": "wipro digital", "company": "Wipro Digital",
             "history_start": self.D(d1), "target_id": 9}])
        mdb["demand_snapshots"].insert_many([
            {"_id": {"day": self.D(d1), "company_key": "wipro", "role_family": "sap"}, "day": self.D(d1),
             "company_key": "wipro", "role_family": "sap", "new_openings": 2, "open_openings": 2, "postings": 2},
            {"_id": {"day": self.D(d1), "company_key": "wipro digital", "role_family": "sap"}, "day": self.D(d1),
             "company_key": "wipro digital", "role_family": "sap", "new_openings": 1, "open_openings": 3, "postings": 4}])
        mdb["demand_triggers"].insert_many([
            {"_id": 10, "company_key": "wipro", "role_family": "sap", "status": "prioritized", "score": 40,
             "status_changed_by": None, "signal_types": ["hiring_velocity"]},
            {"_id": 11, "company_key": "wipro digital", "role_family": "sap", "status": "buyer_qualification",
             "score": 20, "status_changed_by": 1, "signal_types": ["demand_recurrence"]}])
        mdb["requirements"].insert_one({"_id": 1, "company_key": "wipro digital", "trigger_id": 10})
        mdb["opportunity_outcomes"].insert_one({"_id": 1, "company_key": "wipro digital", "trigger_id": 10,
                                                "stage": "contacted", "happened_on": self.D(d1)})
        mdb["company_eligibility"].insert_many([
            {"_id": "wipro", "company": "Wipro", "answer": "no", "at": self.D(d1)},
            {"_id": "wipro digital", "company": "Wipro Digital", "answers": [
                {"id": "a1", "answer": "yes", "scope": "skill_area", "role_family": "sap", "at": self.D(d2),
                 "expires_on": self.D(date(2027, 5, 1))}]}])

        e.merge("wipro digital", "wipro", "admin", 2)
        self.assertEqual(rekey.rekey(dry_run=True)["mapping"], {"wipro digital": "wipro"})
        out = rekey.rekey(log=lambda *_: None)
        self.assertEqual((out["ledger_joined"], out["ledger_moved"], out["triggers_joined"]), (1, 1, 1))

        rows = {r["cluster_key"]: r for r in mdb["opening_ledger"].find()}
        self.assertEqual(sorted(rows), ["wipro|abap|remote", "wipro|sap fico|remote"])
        fico = rows["wipro|sap fico|remote"]
        self.assertEqual(fico["first_seen_on"].date(), d1)  # the earliest: never a "new" opening again
        self.assertEqual((fico["sources"], fico["country"], fico["posting_count"]), ("greenhouse,lever", "India", 2))
        comp = mdb["demand_companies"].find_one({"_id": "wipro"})
        self.assertEqual((comp["history_start"].date(), comp["target_id"]), (d1, 9))
        self.assertIsNone(mdb["demand_companies"].find_one({"_id": "wipro digital"}))
        snap = mdb["demand_snapshots"].find_one({"company_key": "wipro"})
        self.assertEqual((snap["new_openings"], snap["open_openings"], snap["postings"]), (3, 5, 6))
        self.assertEqual(mdb["demand_snapshots"].count_documents({}), 1)
        [trig] = list(mdb["demand_triggers"].find())
        self.assertEqual((trig["_id"], trig["status"]), (11, "buyer_qualification"))  # a person's step wins
        self.assertEqual(trig["signal_types"], ["demand_recurrence", "hiring_velocity"])
        self.assertEqual(mdb["requirements"].find_one()["trigger_id"], 11)
        self.assertEqual((mdb["opportunity_outcomes"].find_one()["trigger_id"],
                          mdb["opportunity_outcomes"].find_one()["company_key"]), (11, "wipro"))
        mem = mdb["company_eligibility"].find_one({"_id": "wipro"})
        self.assertEqual(sorted(a["answer"] for a in mem["answers"]), ["no", "yes"])  # both kept, scopes intact
        self.assertIsNone(mdb["company_eligibility"].find_one({"_id": "wipro digital"}))
        self.assertEqual(rekey.rekey(log=lambda *_: None)["keys"], 0)  # a second run finds nothing

    def test_preview_counts_without_changing_anything(self):
        from app.companies import rekey
        from app.routes import companies as api

        self.c1["opening_ledger"].insert_many([
            {"_id": 1, "cluster_key": "wipro|sap|remote", "company_key": "wipro"},
            {"_id": 2, "cluster_key": "wipro digital|sap|remote", "company_key": "wipro digital"},
            {"_id": 3, "cluster_key": "wipro digital|abap|remote", "company_key": "wipro digital"}])
        self.c1["demand_triggers"].insert_many([
            {"_id": 10, "company_key": "wipro", "role_family": "sap", "status": "prioritized"},
            {"_id": 11, "company_key": "wipro digital", "role_family": "sap", "status": "buyer_qualification"}])
        self.c1["requirements"].insert_one({"_id": 1, "company_key": "wipro digital"})
        self.c1["demand_companies"].insert_one({"_id": "wipro digital", "company": "Wipro Digital"})
        p = api.preview(from_key="wipro digital", to_key="wipro")
        self.assertEqual((p["from"]["name"], p["from"]["openings"], p["from"]["opportunities"], p["from"]["requirements"]),
                         ("Wipro Digital", 2, 1, 1))
        self.assertEqual((p["same_openings"], p["joined_opportunities"], p["already_same"]),
                         (1, [{"role_family": "sap", "status": "buyer_qualification"}], False))
        self.assertEqual(rekey.plan(), {})  # nothing merged by a preview
        self.assertEqual(self.c1["opening_ledger"].count_documents({"company_key": "wipro digital"}), 2)

    def test_level1_keys_written_before_are_moved_too(self):
        from app.companies import rekey

        self.c1["requirements"].insert_one({"_id": 1, "company_key": "deloitte llp"})
        self.assertEqual(rekey.plan(), {"deloitte llp": "deloitte"})
        rekey.rekey(log=lambda *_: None)
        self.assertEqual(self.c1["requirements"].find_one()["company_key"], "deloitte")

    def test_scan_from_jobs_and_routes(self):
        from app.routes import companies as api

        self.c1["jobs"].insert_many([
            {"_id": 1, "source_job_id": "s1", "company": "Wipro", "source": "greenhouse", "board_slug": "wipro",
             "apply_url": "https://careers.wipro.com/1"},
            {"_id": 2, "source_job_id": "s2", "company": "Wipro Digital", "source": "lever", "board_slug": "wiprodigital",
             "apply_url": "https://careers.wipro.com/2"},
            {"_id": 3, "source_job_id": "s3", "company": "Apex Systems", "source": "greenhouse", "board_slug": "apex"},
            {"_id": 4, "source_job_id": "s4", "company": "Apex Solutions", "source": "lever", "board_slug": "apexsol"}])
        self.c1["demand_companies"].insert_one({"_id": "wipro digital", "company": "Wipro Digital"})
        out = api.scan(self.admin)
        self.assertEqual(out["scan"]["auto_merged"], 1)
        self.assertEqual(e.company_key("Wipro Digital"), "wipro")
        self.assertEqual(self.c1["demand_companies"].find_one({"_id": "wipro"})["company"], "Wipro Digital")
        sug = api.suggestions(limit=100)
        self.assertEqual([(s["a"], s["b"]) for s in sug], [("apex solutions", "apex systems")])
        api.separate(api.SeparateIn(key="apex solutions", other="apex systems"), self.admin)
        self.assertEqual(api.suggestions(limit=100), [])
        api.scan(self.admin)
        self.assertEqual(api.suggestions(limit=100), [])  # never suggested again
        al = api.aliases()
        self.assertEqual((al[0]["key"], al[0]["how"], al[0]["evidence"]["domains"]), ("wipro digital", "auto:domain",
                                                                                     ["wipro.com"]))
        from fastapi import HTTPException

        with self.assertRaises(HTTPException):
            api.merge(api.MergeIn(from_key="wipro digital", to_key="wipro"), self.admin)  # already one
        actions = [r["action"] for r in self.c1["audit_log"].find().sort("_id", 1)]
        self.assertEqual(actions, ["company.scan", "company.separated", "company.scan"])

    def test_new_records_use_the_entity_key(self):
        from app.demand import requirements
        from app.eligibility import memory

        e.merge("acme digital", "acme", "admin")
        self.assertEqual(memory.key_of("ACME Digital LLC"), "acme")
        r = requirements.create({"title": "SAP FICO", "company": "Acme Digital, Inc.", "buyer_name": "PM"}, self.admin,
                                today=date(2026, 12, 2))
        self.assertEqual(r["company_key"], "acme")


if __name__ == "__main__":
    unittest.main()
