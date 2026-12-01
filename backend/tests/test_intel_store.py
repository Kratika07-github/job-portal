"""
Agent 2 integration tests: the real tables, the store, dedup, lifecycle, Agent 1 events, the read API and Agent 3.

    python -m unittest tests.test_intel_store -v

Pipeline tests (Agent 2 -> Agent 3) need nothing. The database tests use mongomock (MongoDB in memory: jobs,
job_texts, job_intel, job_events) and are skipped where it is missing; the API tests also need FastAPI (and httpx
for the HTTP client test). Nothing touches the shared database.
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone

from app.eligibility.assess import assess
from app.intel.rules import RULES_VERSION, JobInput, extract

HAS_FASTAPI = importlib.util.find_spec("fastapi") is not None
HAS_HTTPX = HAS_FASTAPI and importlib.util.find_spec("httpx") is not None

ELIGIBLE_JD = "Remote, candidates in India welcome. 6 month contract, C2C ok. Java, Spring Boot and SQL required."
RESTRICTED_JD = "Remote (US only). Must be a US citizen. W2 only. Full-time. Java and Spring required."
SILENT_JD = "Great team. Java and Spring required."


class Agent2ToAgent3(unittest.TestCase):
    """Agent 3 reads only Agent 2's output: the three main outcomes must come through."""

    def classify(self, jd):
        intel = extract(JobInput(title="Java Developer", description=jd))
        return assess({"title": "Java Developer", "description": jd}, intel=intel)["classification"]

    def test_eligible(self):
        self.assertEqual(self.classify(ELIGIBLE_JD), "Eligible")

    def test_restricted(self):
        self.assertEqual(self.classify(RESTRICTED_JD), "Restricted")

    def test_silent_post_stays_unconfirmed(self):
        self.assertEqual(self.classify(SILENT_JD), "Unconfirmed")

    def test_privacy_boilerplate_does_not_change_the_outcome(self):
        jd = SILENT_JD + "\nWe may use your personal information to evaluate your application for employment or an " \
                         "independent contractor role, as applicable. We are an equal opportunity employer."
        self.assertEqual(self.classify(jd), "Unconfirmed")


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:  # the pipeline tests above still run
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "pip install mongomock")
class StoreBase(MongoTestCase):
    """job_intel on MongoDB (mongomock): jobs in cluster 1, descriptions in job_texts (cluster 2)."""

    def setUp(self):
        super().setUp()
        self.db = None
        self.log = []  # log lines (a list here; MongoTestCase.log is a method)

    def add_job(self, id, title="Java Developer", description=ELIGIBLE_JD, company="Acme", source="greenhouse", **kw):
        from app.mongo import codec

        now = datetime.now(timezone.utc)
        doc = {"_id": id, "id": id, "source": source, "source_job_id": f"{source}-{id}", "title": title,
               "company": company, "first_seen_at": now, "last_seen_at": now, "posted_at": now}
        doc.update(kw)
        self.c1["jobs"].insert_one(doc)
        if description is not None:
            self.c2["job_texts"].insert_one({"_id": id, "z": codec.pack_text(description)})

    def set_description(self, id, text):
        from app.mongo import codec

        self.c2["job_texts"].replace_one({"_id": id}, {"_id": id, "z": codec.pack_text(text)}, upsert=True)

    def intel(self, job_id):
        from app.mongo.web import intel_doc

        return intel_doc(self.c1["job_intel"].find_one({"_id": job_id}))

    def count(self):
        return self.c1["job_intel"].count_documents({})

    def process_ids(self, ids):
        from app.intel.store import process_ids

        return process_ids(self.db, ids, log=self.log.append)


class Store(StoreBase):
    def test_first_build_fills_columns_and_data(self):
        self.add_job(1)
        counts = self.process_ids([1])
        self.assertEqual((counts["seen"], counts["new"], counts["updated"]), (1, 1, 0))
        rec = self.intel(1)
        self.assertEqual(rec.rules_version, RULES_VERSION)
        self.assertEqual(rec.lifecycle_state, "normalized")
        self.assertEqual(rec.role_family, "software_engineering")
        self.assertTrue(rec.is_tech)
        self.assertEqual(rec.work_model, "remote")
        self.assertEqual(rec.engagement, "contract")
        self.assertFalse(rec.has_restriction)
        self.assertIn("java", rec.mandatory_skills)
        self.assertIsNotNone(rec.cluster_key)
        for key in ("restrictions", "contracting_open", "eligible_countries", "engagement", "work_model", "commercial"):
            self.assertIn(key, rec.data)  # the keys Agent 3 reads
        self.assertEqual(rec.data["lifecycle"][-1]["state"], "normalized")
        stored = self.c1["job_intel"].find_one({"_id": 1})
        self.assertNotIn("data", stored)  # packed: data_z + the plain fields dedup reads
        self.assertIn("data_z", stored)
        self.assertIn("text_simhash", stored)

    def test_restriction_column(self):
        self.add_job(1, description=RESTRICTED_JD)
        self.process_ids([1])
        rec = self.intel(1)
        self.assertTrue(rec.has_restriction)
        self.assertIn("us_citizenship", rec.data["restrictions"])

    def test_second_run_is_unchanged(self):
        self.add_job(1)
        self.process_ids([1])
        first = self.intel(1).processed_at
        counts = self.process_ids([1])
        self.assertEqual((counts["new"], counts["updated"], counts["unchanged"]), (0, 0, 1))
        self.assertEqual(self.count(), 1)
        self.assertGreaterEqual(self.intel(1).processed_at, first)  # the caller's change is marked as handled

    def test_changed_text_rebuilds_and_goes_back_to_updated(self):
        self.add_job(1)
        self.process_ids([1])
        self.set_description(1, RESTRICTED_JD)
        counts = self.process_ids([1])
        self.assertEqual(counts["updated"], 1)
        rec = self.intel(1)
        self.assertEqual(rec.lifecycle_state, "updated")
        self.assertTrue(rec.has_restriction)
        self.assertEqual(rec.work_model, "remote")
        self.assertEqual([h["state"] for h in rec.data["lifecycle"]], ["normalized", "updated"])  # history kept

    def test_new_rules_version_rebuilds(self):
        self.add_job(1)
        self.process_ids([1])
        self.c1["job_intel"].update_one({"_id": 1}, {"$set": {"rules_version": "rules-0"}})
        self.assertEqual(self.process_ids([1])["updated"], 1)
        self.assertEqual(self.intel(1).rules_version, RULES_VERSION)

    def test_unknown_and_empty_ids(self):
        self.assertEqual(self.process_ids([])["seen"], 0)
        self.assertEqual(self.process_ids([999, None])["seen"], 0)
        self.assertEqual(self.count(), 0)

    def test_intel_copied_from_postgres_is_read(self):
        from app.mongo import codec

        self.add_job(1)
        obj = extract(JobInput(title="Java Developer", description=ELIGIBLE_JD))
        self.c1["job_intel"].insert_one({"_id": 1, "job_id": 1, "rules_version": RULES_VERSION, "lifecycle_state": "normalized",
                                         "input_hash": "old", "data_z": codec.pack_json(obj), "cluster_key": "acme|java"})
        self.assertEqual(self.intel(1).data["work_model"]["value"], "remote")
        self.assertEqual(self.process_ids([1])["updated"], 1)  # different input hash: rebuilt

    def test_job_without_description(self):
        self.add_job(1, title="Nurse", description=None)
        self.process_ids([1])
        rec = self.intel(1)
        self.assertIsNotNone(rec)
        self.assertIsNone(rec.work_model)

    def test_deleting_a_job_deletes_its_intel(self):
        from app.mongo import radar

        self.add_job(1, posted_at=datetime.now(timezone.utc) - timedelta(days=30))
        self.process_ids([1])
        radar.delete_old_jobs(4, datetime.now(timezone.utc))
        self.assertEqual(self.count(), 0)

    def test_many_jobs_in_batches(self):
        for i in range(1, 451):
            self.add_job(i, source="lever", title=f"Java Developer {i % 7}", company=f"Company {i % 13}")
        counts = self.process_ids(list(range(1, 451)))
        self.assertEqual(counts["new"], 450)
        self.assertEqual(self.count(), 450)


class Process(StoreBase):
    """process(): the batch run (`python -m app.intel.cli run`)."""

    def test_builds_only_missing_rows(self):
        from app.intel.store import process

        self.add_job(1)
        self.add_job(2, title="Registered Nurse", description="Full-time. Day shift, on-site.", company="Clinic")
        self.assertEqual(process(self.db, log=self.log.append)["new"], 2)
        self.assertEqual(process(self.db, log=self.log.append)["seen"], 0)

    def test_dry_run_writes_nothing(self):
        from app.intel.store import process

        self.add_job(1)
        counts = process(self.db, dry_run=True, log=self.log.append)
        self.assertEqual(counts["new"], 1)
        self.assertEqual(self.count(), 0)

    def test_refresh_rebuilds_old_rules_only(self):
        from app.intel.store import process

        self.add_job(1)
        self.add_job(2, description=SILENT_JD)
        process(self.db, log=self.log.append)
        self.c1["job_intel"].update_one({"_id": 1}, {"$set": {"rules_version": "rules-0"}})
        counts = process(self.db, refresh=True, log=self.log.append)
        self.assertEqual((counts["updated"], counts["unchanged"]), (1, 1))

    def test_job_changed_event_from_agent1(self):
        from app.intel.store import changed_by_events, process

        self.add_job(1)
        process(self.db, log=self.log.append)
        later = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.set_description(1, RESTRICTED_JD)
        self.c1["job_events"].insert_one({"_id": 1, "event_type": "job.changed", "source": "greenhouse",
                                          "source_job_id": "greenhouse-1", "job_id": 1, "company": "Acme", "payload": {},
                                          "idempotency_key": "job.changed:1:test", "producer_version": "test",
                                          "created_at": later})
        self.assertEqual(changed_by_events(self.db), {1})
        counts = process(self.db, log=self.log.append)
        self.assertEqual((counts["from_events"], counts["updated"]), (1, 1))
        self.assertTrue(self.intel(1).has_restriction)


class Dedup(StoreBase):
    """Openings through process_ids (Kratika's rules: requisition ID, then source)."""

    def keys(self):
        return {r["_id"]: r.get("cluster_key") for r in self.c1["job_intel"].find()}

    def test_copy_on_another_source_is_one_opening(self):
        self.add_job(1, source="greenhouse", location_raw="Austin, TX")
        self.add_job(2, source="linkedin", location_raw="Austin, TX")
        self.process_ids([1, 2])
        k = self.keys()
        self.assertEqual(k[1], k[2])

    def test_same_source_without_id_is_two_openings(self):
        self.add_job(1, source="greenhouse", location_raw="Austin, TX")
        self.add_job(2, source="greenhouse", location_raw="Austin, TX")
        self.process_ids([1, 2])
        k = self.keys()
        self.assertNotEqual(k[1], k[2])

    def test_requisition_ids_decide(self):
        same = ELIGIBLE_JD + " Job ID: R-100."
        self.add_job(1, description=same, source="greenhouse", location_raw="Austin, TX")
        self.add_job(2, description=same, source="greenhouse", location_raw="Dallas, TX")
        self.add_job(3, description=ELIGIBLE_JD + " Job ID: R-200.", source="linkedin", location_raw="Austin, TX")
        self.process_ids([1, 2, 3])
        k = self.keys()
        self.assertEqual(k[1], k[2])  # same ID, two cities: one opening
        self.assertNotEqual(k[1], k[3])  # different ID: never one opening

    def test_other_companies_untouched(self):
        self.add_job(1, company="Acme")
        self.add_job(2, company="Globex")
        self.process_ids([1, 2])
        before = self.keys()[2]
        self.add_job(3, company="Acme", source="lever")
        self.process_ids([3])
        self.assertEqual(self.keys()[2], before)

    def test_recluster_counts(self):
        from app.intel.store import recluster

        self.add_job(1, source="greenhouse", location_raw="Austin, TX")
        self.add_job(2, source="linkedin", location_raw="Austin, TX")
        self.add_job(3, title="Data Engineer", source="lever", location_raw="Austin, TX")
        self.process_ids([1, 2, 3])
        summary = recluster(self.db, log=self.log.append)
        self.assertEqual((summary["postings"], summary["unique_openings"]), (3, 2))
        self.assertEqual(summary["keys_changed"], 0)  # already up to date


class Lifecycle(StoreBase):
    def test_agent3_marks_classified(self):
        from app.intel import lifecycle

        self.add_job(1)
        self.process_ids([1])
        self.assertEqual(lifecycle.mark_classified(self.db, [1, 999]), 1)
        rec = self.intel(1)
        self.assertEqual(rec.lifecycle_state, "classified")
        self.assertEqual(rec.data["lifecycle"][-1]["state"], "classified")

    def test_changed_text_after_classification_needs_a_new_classification(self):
        from app.intel import lifecycle

        self.add_job(1)
        self.process_ids([1])
        lifecycle.mark_classified(self.db, [1])
        self.set_description(1, RESTRICTED_JD)
        self.process_ids([1])
        self.assertEqual(self.intel(1).lifecycle_state, "updated")

    def test_seen_again_after_classification_becomes_active(self):
        from app.intel import lifecycle

        self.add_job(1)
        self.process_ids([1])
        lifecycle.mark_classified(self.db, [1])
        self.c1["jobs"].update_one({"_id": 1}, {"$set": {"last_seen_at": datetime.now(timezone.utc) + timedelta(hours=1)}})
        self.assertEqual(lifecycle.refresh_active(self.db, log=self.log.append), 1)
        self.assertEqual(self.intel(1).lifecycle_state, "active")


@unittest.skipUnless(HAS_FASTAPI, "FastAPI not installed")
class ReadApi(StoreBase):
    """The route functions of app/routes/intel.py."""

    def test_stats(self):
        from app.routes.intel import intel_stats

        self.add_job(1)
        self.add_job(2, title="Registered Nurse", description="Full-time. Day shift, on-site.", company="Clinic")
        self.add_job(3, description=None, company="Initech")
        self.process_ids([1, 2])
        s = intel_stats()
        self.assertEqual((s["total_jobs"], s["with_intel"], s["on_current_rules"]), (3, 2, 2))
        self.assertEqual(s["coverage_pct"], 66.7)
        self.assertEqual(s["rules_version"], RULES_VERSION)
        by_tech = {r["value"]: r["count"] for r in s["by"]["is_tech"]}
        self.assertEqual((by_tech.get(True), by_tech.get(False)), (1, 1))
        self.assertIsNotNone(s["last_processed_at"])

    def test_one_job_and_404(self):
        from fastapi import HTTPException

        from app.routes.intel import intel_job

        self.add_job(1)
        self.process_ids([1])
        j = intel_job(1)
        self.assertEqual((j["job_id"], j["work_model"], j["engagement"]), (1, "remote", "contract"))
        self.assertIn("restrictions", j["data"])
        self.assertEqual(j["other_postings_same_opening"], 0)
        with self.assertRaises(HTTPException) as e:
            intel_job(999)
        self.assertEqual(e.exception.status_code, 404)


@unittest.skipUnless(HAS_HTTPX, "FastAPI test client (httpx) not installed")
class ReadApiHttp(StoreBase):
    """Over HTTP with FastAPI's test client: only the intel router, on mongomock."""

    def test_endpoints(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.routes import intel

        self.add_job(1)
        self.process_ids([1])
        app = FastAPI()
        app.include_router(intel.router)
        client = TestClient(app)
        r = client.get("/v1/intel/stats")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["with_intel"], 1)
        r = client.get("/v1/intel/jobs/1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["role_family"], "software_engineering")
        self.assertEqual(client.get("/v1/intel/jobs/999").status_code, 404)
        self.assertEqual(client.get("/v1/intel/jobs/abc").status_code, 422)


if __name__ == "__main__":
    unittest.main()
