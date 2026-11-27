"""
Agent 2 integration tests: the real tables, the store, dedup, lifecycle, Agent 1 events, the read API and Agent 3.

    python -m unittest tests.test_intel_store -v

Pipeline tests (Agent 2 -> Agent 3) need nothing. The database tests use an in-memory SQLite database with the real
models (jobs, job_intel, job_events) and are skipped where SQLAlchemy is missing; the API tests also need FastAPI
(and httpx for the HTTP client test). Nothing touches the shared database.

SQLite returns dates without a time zone, Postgres with one: the classified -> active step (refresh_active) compares
the two, so it is only checked as a pure transition (tests.test_intel_contract.Lifecycle), not here.
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone

from app.eligibility.assess import assess
from app.intel.rules import RULES_VERSION, JobInput, extract

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None
HAS_FASTAPI = HAS_SQLALCHEMY and importlib.util.find_spec("fastapi") is not None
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


@unittest.skipUnless(HAS_SQLALCHEMY, "SQLAlchemy not installed")
class StoreBase(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import StaticPool

        from app.db import Base
        from app.intel.store import JobIntel
        from app.models import Job, JobEvent

        self.Job, self.JobIntel, self.JobEvent = Job, JobIntel, JobEvent
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite needs this for ON DELETE CASCADE
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine, tables=[Job.__table__, JobIntel.__table__, JobEvent.__table__])
        self.db = Session(self.engine)
        self.log = []

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def add_job(self, id, title="Java Developer", description=ELIGIBLE_JD, company="Acme", source="greenhouse", **kw):
        self.db.add(self.Job(id=id, source=source, source_job_id=f"{source}-{id}", title=title, company=company,
                             description=description, **kw))
        self.db.commit()

    def intel(self, job_id):
        self.db.expire_all()
        return self.db.get(self.JobIntel, job_id)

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
        self.assertEqual(self.db.query(self.JobIntel).count(), 1)
        self.assertGreaterEqual(self.intel(1).processed_at, first)  # the caller's change is marked as handled

    def test_changed_text_rebuilds_and_goes_back_to_updated(self):
        self.add_job(1)
        self.process_ids([1])
        job = self.db.get(self.Job, 1)
        job.description = RESTRICTED_JD
        self.db.commit()
        counts = self.process_ids([1])
        self.assertEqual(counts["updated"], 1)
        rec = self.intel(1)
        self.assertEqual(rec.lifecycle_state, "updated")
        self.assertTrue(rec.has_restriction)
        self.assertEqual(rec.work_model, "remote")

    def test_new_rules_version_rebuilds(self):
        self.add_job(1)
        self.process_ids([1])
        rec = self.intel(1)
        rec.rules_version = "rules-0"
        self.db.commit()
        self.assertEqual(self.process_ids([1])["updated"], 1)
        self.assertEqual(self.intel(1).rules_version, RULES_VERSION)

    def test_unknown_and_empty_ids(self):
        self.assertEqual(self.process_ids([])["seen"], 0)
        self.assertEqual(self.process_ids([999, None])["seen"], 0)
        self.assertEqual(self.db.query(self.JobIntel).count(), 0)

    def test_missing_table_is_reported_not_raised(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.db import Base
        from app.intel.store import process_ids

        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[self.Job.__table__])
        with Session(engine) as db:
            self.assertIn("skipped", process_ids(db, [1], log=lambda *_: None))
        engine.dispose()

    def test_job_without_description(self):
        self.add_job(1, title="Nurse", description=None)
        self.process_ids([1])
        rec = self.intel(1)
        self.assertIsNotNone(rec)
        self.assertIsNone(rec.work_model)

    def test_deleting_a_job_deletes_its_intel(self):
        self.add_job(1)
        self.process_ids([1])
        self.db.delete(self.db.get(self.Job, 1))
        self.db.commit()
        self.assertEqual(self.db.query(self.JobIntel).count(), 0)

    def test_many_jobs_in_batches(self):
        for i in range(1, 451):
            self.db.add(self.Job(id=i, source="lever", source_job_id=f"l{i}", title=f"Java Developer {i % 7}",
                                 company=f"Company {i % 13}", description=ELIGIBLE_JD))
        self.db.commit()
        counts = self.process_ids(list(range(1, 451)))
        self.assertEqual(counts["new"], 450)
        self.assertEqual(self.db.query(self.JobIntel).count(), 450)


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
        self.assertEqual(self.db.query(self.JobIntel).count(), 0)

    def test_refresh_rebuilds_old_rules_only(self):
        from app.intel.store import process

        self.add_job(1)
        self.add_job(2, description=SILENT_JD)
        process(self.db, log=self.log.append)
        self.intel(1).rules_version = "rules-0"
        self.db.commit()
        counts = process(self.db, refresh=True, log=self.log.append)
        self.assertEqual((counts["updated"], counts["unchanged"]), (1, 1))

    def test_job_changed_event_from_agent1(self):
        from app.intel.store import changed_by_events, process

        self.add_job(1)
        process(self.db, log=self.log.append)
        later = datetime.now(timezone.utc) + timedelta(minutes=5)
        job = self.db.get(self.Job, 1)
        job.description = RESTRICTED_JD
        self.db.add(self.JobEvent(event_type="job.changed", source="greenhouse", source_job_id="greenhouse-1", job_id=1,
                                  company="Acme", payload={}, idempotency_key="job.changed:1:test",
                                  producer_version="test", created_at=later))
        self.db.commit()
        self.assertEqual(changed_by_events(self.db), {1})
        counts = process(self.db, log=self.log.append)
        self.assertEqual((counts["from_events"], counts["updated"]), (1, 1))
        self.assertTrue(self.intel(1).has_restriction)


class Dedup(StoreBase):
    """Openings through process_ids (Kratika's rules: requisition ID, then source)."""

    def keys(self):
        self.db.expire_all()
        return {r.job_id: r.cluster_key for r in self.db.query(self.JobIntel)}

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
        job = self.db.get(self.Job, 1)
        job.description = RESTRICTED_JD
        self.db.commit()
        self.process_ids([1])
        self.assertEqual(self.intel(1).lifecycle_state, "updated")


@unittest.skipUnless(HAS_FASTAPI, "FastAPI not installed")
class ReadApi(StoreBase):
    """The route functions of app/routes/intel.py, called with the test session."""

    def test_stats(self):
        from app.routes.intel import intel_stats

        self.add_job(1)
        self.add_job(2, title="Registered Nurse", description="Full-time. Day shift, on-site.", company="Clinic")
        self.add_job(3, description=None, company="Initech")
        self.process_ids([1, 2])
        s = intel_stats(db=self.db)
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
        j = intel_job(1, db=self.db)
        self.assertEqual((j["job_id"], j["work_model"], j["engagement"]), (1, "remote", "contract"))
        self.assertIn("restrictions", j["data"])
        self.assertEqual(j["other_postings_same_opening"], 0)
        with self.assertRaises(HTTPException) as e:
            intel_job(999, db=self.db)
        self.assertEqual(e.exception.status_code, 404)


@unittest.skipUnless(HAS_HTTPX, "FastAPI test client (httpx) not installed")
class ReadApiHttp(StoreBase):
    """Over HTTP with FastAPI's test client: only the intel router, the test session instead of the shared database."""

    def test_endpoints(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.db import get_db
        from app.routes import intel

        self.add_job(1)
        self.process_ids([1])
        app = FastAPI()
        app.include_router(intel.router)
        app.dependency_overrides[get_db] = lambda: self.db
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
