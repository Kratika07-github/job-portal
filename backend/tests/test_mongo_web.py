"""Jobs page + dashboard on MongoDB (app/mongo/web.py, routes/jobs.py, routes/stats.py), on mongomock.
pip install mongomock   then   python -m pytest -q tests/test_mongo_web.py"""

import unittest
from datetime import timedelta
from unittest import mock

from tests.test_mongo_radar import NOW, MongoTestCase, job

try:
    import mongomock
except ImportError:
    mongomock = None

from app.mongo import codec


@unittest.skipIf(mongomock is None, "pip install mongomock")
class WebTestCase(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo import radar, web

        web._VENDOR_CACHE.update(at=0.0, keys=set(), companies=[])
        now = mock.patch("app.mongo.web.datetime")
        dt = now.start()
        self.addCleanup(now.stop)
        dt.now.return_value = NOW
        radar.upsert_jobs("lever", [
            job("acme:1", title="ServiceNow Developer", tags="servicenow, itsm", posted_at=NOW - timedelta(hours=1),
                apply_url="mailto:jobs@acme.com"),
            job("acme:2", title="SAP FICO Consultant", location_raw="Remote - US", posted_at=NOW - timedelta(days=3),
                salary_min=70.0, salary_max=80.0, currency="USD", salary_period="hour", employment_type=None),
            job("beta:1", title="Store Manager", company="Beta Retail", location_raw="Berlin, Germany",
                posted_at=None, workplace_type=None, desc="<p>Lead the store</p>"),
        ], NOW)
        self.ids = {d["source_job_id"]: d["_id"] for d in self.c1["jobs"].find()}
        i1, i2, i3 = self.ids["acme:1"], self.ids["acme:2"], self.ids["beta:1"]
        data = {"commercial": {"value": {"min": 70, "max": 80, "currency": "USD", "period": "hour"},
                               "evidence": "$70-80/hr"},
                "skills": {"mandatory": [{"id": "sap_fico", "label": "SAP FICO"}]}}
        self.c1["job_intel"].insert_many([
            {"_id": i1, "job_id": i1, "is_tech": True, "role_family": "servicenow", "seniority": "mid",
             "work_model": "remote", "engagement": "contract", "cluster_key": "k1", "has_restriction": False,
             "rules_version": "rules-22", "data_z": codec.pack_json({})},
            {"_id": i2, "job_id": i2, "is_tech": True, "role_family": "sap", "seniority": "senior",
             "work_model": "remote", "engagement": "contract", "cluster_key": "k1", "has_restriction": True,
             "rules_version": "rules-22", "positions_explicit": 2, "data_z": codec.pack_json(data)},
            {"_id": i3, "job_id": i3, "is_tech": False, "role_family": "non_tech", "seniority": "lead",
             "work_model": "onsite", "engagement": "permanent", "cluster_key": "k3", "has_restriction": False,
             "rules_version": "rules-22", "data_z": codec.pack_json({})},
        ])

    def list(self, **kw):
        from app.routes.jobs import list_jobs

        params = dict(q=None, source=None, location=None, country=None, has_salary=False, job_type=None,
                      posted_within_days=None, remote=False, apply_email=False, vendor=False, tech=False,
                      role_family=None, work_model=None, engagement=None, seniority=None, unique=False,
                      eligibility=None, page=1, page_size=25)
        params.update(kw)
        return list_jobs(**params)

    def titles(self, **kw):
        return [i.title for i in self.list(**kw).items]


class JobsListTests(WebTestCase):
    def test_newest_first_and_missing_date_last(self):
        self.assertEqual(self.titles(), ["ServiceNow Developer", "SAP FICO Consultant", "Store Manager"])
        out = self.list(page_size=2, page=2)
        self.assertEqual((out.total, out.pages, [i.title for i in out.items]), (3, 2, ["Store Manager"]))

    def test_search_with_or_without_spaces(self):
        self.assertEqual(self.titles(q="service now"), ["ServiceNow Developer"])
        self.assertEqual(self.titles(q="Service-Now"), ["ServiceNow Developer"])
        self.assertEqual(self.titles(q="beta retail"), ["Store Manager"])  # company
        self.assertEqual(self.titles(q="ITSM"), ["ServiceNow Developer"])  # tags
        self.assertEqual(self.titles(q="a.b(c"), [])  # regex characters are plain text

    def test_simple_filters(self):
        self.assertEqual(self.titles(location="germany"), ["Store Manager"])
        self.assertEqual(self.titles(remote=True), ["ServiceNow Developer", "SAP FICO Consultant"])
        self.assertEqual(self.titles(has_salary=True), ["SAP FICO Consultant"])
        self.assertEqual(self.titles(posted_within_days=1), ["ServiceNow Developer"])
        self.assertEqual(self.titles(apply_email=True), ["ServiceNow Developer"])
        self.assertEqual(self.titles(source="greenhouse"), [])
        germany = self.c1["jobs"].find_one({"source_job_id": "beta:1"})["country"]
        self.assertEqual(self.titles(country=germany), ["Store Manager"])

    def test_job_type_including_none(self):
        types = {d["title"]: d.get("job_type") for d in self.c1["jobs"].find()}
        kinds = {t for t in types.values() if t}
        if kinds:
            first = sorted(kinds)[0]
            want = [t for t in self.titles() if types[t] == first]
            self.assertEqual(self.titles(job_type=first), want)
        none = [t for t in self.titles() if types[t] is None]
        self.assertEqual(self.titles(job_type="none"), none)

    def test_agent2_filters_and_unique(self):
        self.assertEqual(self.titles(tech=True), ["ServiceNow Developer", "SAP FICO Consultant"])
        self.assertEqual(self.titles(role_family="sap,non_tech"), ["SAP FICO Consultant", "Store Manager"])
        self.assertEqual(self.titles(seniority="lead"), ["Store Manager"])
        self.assertEqual(self.titles(work_model="remote", engagement="contract"), ["ServiceNow Developer", "SAP FICO Consultant"])
        # acme:1 and acme:2 are one opening (k1): dedup marks one as the main posting, the other is hidden
        from app.intel.store import mark_main_postings

        mark_main_postings({self.ids["acme:1"]: "k1", self.ids["acme:2"]: "k1", self.ids["beta:1"]: "k3"})
        main = self.c1["jobs"].find_one({"_id": self.ids["acme:1"]}).get("dup_of") or self.ids["acme:1"]
        out = self.list(unique=True)
        self.assertEqual(sorted(i.id for i in out.items), sorted([main, self.ids["beta:1"]]))
        self.assertEqual(len(self.list().items), 3)  # without "unique" every posting is listed
        from app.mongo import web

        self.assertEqual(web.intel_facets()["tech"], 1)  # the copy is not counted (2 tech postings, one opening)

    def test_card_tags(self):
        items = {i.title: i for i in self.list().items}
        sap = items["SAP FICO Consultant"].intel
        self.assertEqual((sap.role_family, sap.seniority, sap.rate, sap.duplicates, sap.restricted),
                         ("sap", "senior", "$70–80/hr", 1, True))
        self.assertTrue(items["ServiceNow Developer"].has_apply_email)
        self.assertFalse(items["Store Manager"].has_apply_email)

    def test_vendor_filter(self):
        from app.ats.slugs import normalize_name

        self.c1["vendor_contacts"].insert_one({"_id": 1, "contact_key": "x", "vendor_key": normalize_name("Beta Retail"),
                                               "target_id": None})
        out = self.list(vendor=True)
        self.assertEqual([i.title for i in out.items], ["Store Manager"])
        self.assertTrue(out.items[0].has_vendor_contact)


class JobDetailAndFacetsTests(WebTestCase):
    def test_detail_has_description_insights_and_other_postings(self):
        from app.routes.jobs import get_job

        out = get_job(self.ids["acme:2"])
        self.assertEqual(out.description, "<p>Python and SQL</p>")
        self.assertEqual(out.insights.rate, "$70–80/hr")
        self.assertEqual(out.insights.skills_mandatory, ["SAP FICO"])
        self.assertEqual(out.insights.positions, 2)
        self.assertEqual([d.id for d in out.insights.duplicates], [self.ids["acme:1"]])
        self.assertEqual(out.source_job_id, "acme:2")

    def test_detail_404(self):
        from fastapi import HTTPException

        from app.routes.jobs import get_job

        with self.assertRaises(HTTPException):
            get_job(999999)

    def test_job_without_intel_still_opens(self):
        from app.routes.jobs import get_job

        self.c1["job_intel"].delete_many({})
        out = get_job(self.ids["beta:1"])
        self.assertIsNone(out.insights)
        self.assertEqual(out.description, "<p>Lead the store</p>")

    def test_facets_countries_types(self):
        from app.routes.jobs import intel_facets, job_countries, job_types

        f = intel_facets()
        self.assertEqual(f["tech"], 2)
        self.assertEqual({r["name"] for r in f["role_family"]}, {"sap", "servicenow"})  # tech only
        self.assertEqual({r["name"]: r["count"] for r in f["work_model"]}, {"remote": 2, "onsite": 1})
        self.assertEqual(sum(c.count for c in job_countries()), 3)
        types = {t.name: t.count for t in job_types()}
        self.assertEqual(types["remote"], 2)
        self.assertEqual(sum(v for k, v in types.items() if k != "remote"), 3)


class EligibilityTests(WebTestCase):
    def setUp(self):
        super().setUp()
        result = {"classification": "Restricted", "india_based": False, "assess_version": "3.2-draft",
                  "reasons": ["legal: us_citizenship: You must be a US citizen."], "next_question": None,
                  "dimensions": {"geography": {"status": "unknown", "yes": [], "no": [],
                                               "notes": ["remote, but the countries allowed are not stated"]},
                                 "engagement": {"status": "confirmed_yes", "yes": ["engagement contract: Contract."],
                                                "no": [], "notes": []},
                                 "legal": {"status": "confirmed_no", "yes": [], "no": ["us_citizenship: US citizen"],
                                           "review": [], "notes": []},
                                 "delivery": {"status": "noted", "notes": ["travel 25%"]},
                                 "commercial": {"status": "noted", "notes": ["$75/hr"]}}}
        self.c1["job_assessments"].insert_many([
            {"_id": self.ids["acme:1"], "classification": "Eligible", "india_based": True, "next_question": None,
             "assess_version": "3.2-draft", "data_z": codec.pack_json({"classification": "Eligible"})},
            {"_id": self.ids["acme:2"], "classification": "Restricted", "india_based": False, "next_question": None,
             "assess_version": "3.2-draft", "assessed_at": NOW, "data_z": codec.pack_json(result)},
        ])

    def test_filter_and_card_label(self):
        self.assertEqual(self.titles(eligibility="Eligible"), ["ServiceNow Developer"])
        self.assertEqual(self.titles(eligibility="Eligible,Restricted"), ["ServiceNow Developer", "SAP FICO Consultant"])
        self.assertEqual(self.titles(eligibility="Likely"), [])
        self.assertEqual(len(self.titles(eligibility="nonsense")), 3)  # unknown label = filter off
        labels = {i.title: i.eligibility for i in self.list().items}
        self.assertEqual(labels, {"ServiceNow Developer": "Eligible", "SAP FICO Consultant": "Restricted",
                                  "Store Manager": None})

    def test_facets(self):
        from app.routes.jobs import intel_facets

        self.assertEqual(intel_facets()["eligibility"], [{"name": "Eligible", "count": 1}, {"name": "Restricted", "count": 1}])

    def test_detail(self):
        from app.routes.jobs import get_job

        out = get_job(self.ids["acme:2"])
        e = out.eligibility_detail
        self.assertEqual((out.eligibility, e.label, e.version), ("Restricted", "Restricted", "3.2-draft"))
        self.assertEqual(e.reasons, ["legal: us_citizenship: You must be a US citizen."])
        checks = {c.name: c for c in e.checks}
        self.assertEqual(list(checks), ["geography", "engagement", "legal"])
        self.assertEqual((checks["legal"].status, checks["legal"].lines), ("confirmed_no", ["us_citizenship: US citizen"]))
        self.assertEqual(checks["geography"].notes, ["remote, but the countries allowed are not stated"])
        self.assertEqual(e.notes, ["travel 25%", "$75/hr"])
        self.assertIsNone(get_job(self.ids["beta:1"]).eligibility_detail)  # not assessed yet


class StatsTests(WebTestCase):
    def test_dashboard_numbers(self):
        from app.mongo import radar
        from app.routes.stats import get_stats

        self.c1["sources"].insert_many([{"_id": 1, "id": 1, "name": "lever", "display_name": "Lever", "enabled": True,
                                         "last_sync_at": NOW},
                                        {"_id": 2, "id": 2, "name": "greenhouse", "display_name": "Greenhouse",
                                         "enabled": False}])
        radar.upsert_jobs("greenhouse", [job("x:1", title="Store Manager", company="Beta Retail")], NOW)
        s = get_stats()
        self.assertEqual((s.total_jobs, s.active_sources, s.cross_source_duplicates), (4, 1, 0))  # nothing marked yet
        self.assertEqual(s.unique_companies, 2)
        self.assertEqual({b.source: b.count for b in s.by_source}, {"lever": 3, "greenhouse": 1})
        lever = next(c for c in s.completeness if c.source == "lever")
        self.assertEqual(lever.display_name, "Lever")
        self.assertEqual(lever.fields["salary"], 33)
        self.assertEqual(lever.fields["description"], 100)
        self.assertEqual(lever.fields["posted"], 67)
        self.assertEqual(s.top_companies[0].name, "Acme")
        self.assertEqual(s.last_sync_at, NOW)
        # the Greenhouse "Store Manager" is a copy of the Lever one: counted once
        copy = self.c1["jobs"].find_one({"source": "greenhouse"})["_id"]
        main = self.c1["jobs"].find_one({"source": "lever", "title": "Store Manager"})["_id"]
        self.c1["jobs"].update_one({"_id": copy}, {"$set": {"dup_of": main}})
        s = get_stats()
        self.assertEqual((s.total_jobs, s.cross_source_duplicates), (3, 1))
        self.assertEqual({b.source: b.count for b in s.by_source}, {"lever": 3})


if __name__ == "__main__":
    unittest.main()
