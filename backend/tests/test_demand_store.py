"""
Agent 4 (Project Trigger Detective) store tests: record_openings on the real models in an in-memory SQLite
database (jobs, job_intel, job_assessments, target_companies, users + the six demand tables). Skipped where
SQLAlchemy is missing. Nothing touches the shared database.

    python -m unittest tests.test_demand_store -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None

DAY1 = date(2026, 12, 1)
DAY2 = DAY1 + timedelta(days=1)
DAY3 = DAY1 + timedelta(days=2)


def at(day: date, hour: int = 9) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)


@unittest.skipUnless(HAS_SQLALCHEMY, "SQLAlchemy not installed")
class DemandStoreBase(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import StaticPool

        from app.db import Base
        from app.demand import store
        from app.eligibility.store import JobAssessment
        from app.intel.rules import RULES_VERSION
        from app.intel.store import JobIntel
        from app.models import Job, TargetCompany, User

        self.store, self.Job, self.JobIntel, self.JobAssessment = store, Job, JobIntel, JobAssessment
        self.TargetCompany, self.RULES = TargetCompany, RULES_VERSION
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite needs this for ON DELETE CASCADE / SET NULL
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        tables = [Job, JobIntel, JobAssessment, TargetCompany, User] + store.TABLES
        Base.metadata.create_all(self.engine, tables=[t.__table__ for t in tables])
        self.db = Session(self.engine)
        self.logs = []

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def add_job(self, job_id, cluster="acme|salesforce developer|remote", company="Acme Inc.", family="salesforce",
                is_tech=True, rules=None, posted=DAY1, seen=DAY1, cls=None, source="greenhouse", intel=True):
        self.db.add(self.Job(id=job_id, source=source, source_job_id=f"q{job_id}", title="Salesforce Developer",
                             company=company, posted_at=at(posted) if posted else None, first_seen_at=at(seen),
                             last_seen_at=at(seen)))
        self.db.flush()
        if intel:
            self.db.add(self.JobIntel(job_id=job_id, rules_version=rules or self.RULES, input_hash="h",
                                      lifecycle_state="normalized", role_family=family, is_tech=is_tech,
                                      has_restriction=False, cluster_key=cluster, data={}, processed_at=at(seen)))
        if cls:
            self.db.add(self.JobAssessment(job_id=job_id, classification=cls, india_based=False, assess_version="t",
                                           input_hash="h", data={}, assessed_at=at(seen), changed_at=at(seen)))
        self.db.commit()

    def record(self, day, force=False):
        return self.store.record_openings(self.db, today=day, force=force, log=self.logs.append)

    def ledger(self):
        from sqlalchemy import select
        return {r.cluster_key: r for r in self.db.scalars(select(self.store.OpeningLedger))}

    def snapshots(self):
        from sqlalchemy import select
        return {(r.day, r.company_key, r.role_family): r for r in self.db.scalars(select(self.store.DemandSnapshot))}

    def company(self, key):
        return self.db.get(self.store.DemandCompany, key)


class Coverage(DemandStoreBase):
    def test_low_coverage_writes_nothing(self):
        self.add_job(1)
        self.add_job(2, cluster="acme|sap consultant|remote", intel=False)  # Agent 2 has not run on it: 50%
        counts = self.record(DAY1)
        self.assertEqual((counts["skipped"], counts["reason"]), (True, "low_coverage"))
        self.assertEqual(counts["coverage_pct"], 50.0)
        self.assertEqual(self.ledger(), {})
        self.assertIn("nothing written", self.logs[-1])

    def test_force_records_and_stores_the_coverage(self):
        self.add_job(1)
        self.add_job(2, cluster="acme|sap consultant|remote", intel=False)
        counts = self.record(DAY1, force=True)
        self.assertFalse(counts["skipped"])
        self.assertEqual(self.snapshots()[(DAY1, "acme", "salesforce")].coverage_pct, 50.0)

    def test_old_rules_do_not_count_as_covered(self):
        self.add_job(1, rules="rules-1")
        self.assertTrue(self.record(DAY1)["skipped"])


class Ledger(DemandStoreBase):
    def test_same_day_twice_gives_the_same_rows(self):
        self.add_job(1)
        self.add_job(2, cluster="acme|sap consultant|remote", family="sap")
        first = self.record(DAY1)
        rows1 = {k: (r.new_openings, r.open_openings, r.postings) for k, r in self.snapshots().items()}
        second = self.record(DAY1, force=True)  # a forced re-run on the same day
        rows2 = {k: (r.new_openings, r.open_openings, r.postings) for k, r in self.snapshots().items()}
        self.assertEqual((first["openings_new"], second["openings_new"], second["openings_seen_again"]), (2, 0, 2))
        self.assertEqual(rows1, rows2)
        self.assertEqual(len(self.ledger()), 2)

    def test_second_call_on_the_same_day_skips(self):
        self.add_job(1)
        self.record(DAY1)
        self.add_job(2, cluster="acme|sap consultant|remote", family="sap")  # a later hourly fetch brings a new job
        again = self.record(DAY1)
        self.assertEqual((again["skipped"], again["reason"]), (True, "already_recorded"))
        self.assertEqual(list(self.ledger()), ["acme|salesforce developer|remote"])  # recorded tomorrow instead
        self.assertEqual(self.record(DAY2)["openings_new"], 1)
        self.assertEqual(self.store.stats(self.db)["last_recorded_day"], DAY2.isoformat())

    def test_two_boards_one_opening(self):
        self.add_job(1, source="greenhouse")
        self.add_job(2, source="lever")  # same JD on another board: same cluster_key
        self.record(DAY1)
        row = self.ledger()["acme|salesforce developer|remote"]
        self.assertEqual((row.posting_count, row.sources), (2, "greenhouse,lever"))
        snap = self.snapshots()[(DAY1, "acme", "salesforce")]
        self.assertEqual((snap.new_openings, snap.open_openings, snap.postings), (1, 1, 2))

    def test_seen_again_next_day_is_not_new(self):
        self.add_job(1)
        self.record(DAY1)
        self.record(DAY2)
        snaps = self.snapshots()
        self.assertEqual((snaps[(DAY1, "acme", "salesforce")].new_openings,
                          snaps[(DAY2, "acme", "salesforce")].new_openings,
                          snaps[(DAY2, "acme", "salesforce")].open_openings), (1, 0, 1))
        self.assertEqual(self.ledger()["acme|salesforce developer|remote"].last_seen_on, DAY2)

    def test_opening_outlives_its_deleted_job(self):
        self.add_job(1)
        self.record(DAY1)
        self.db.delete(self.db.get(self.Job, 1))  # the 4-day cleanup; job_intel goes with it (cascade)
        self.db.commit()
        self.add_job(2, cluster="beta|qa engineer|remote", company="Beta LLC", family="qa_testing", posted=DAY2, seen=DAY2)
        self.record(DAY2)
        row = self.ledger()["acme|salesforce developer|remote"]
        self.assertEqual((row.first_seen_on, row.last_seen_on), (DAY1, DAY1))
        snaps = self.snapshots()
        self.assertEqual(snaps[(DAY1, "acme", "salesforce")].new_openings, 1)  # rebuilt from the ledger, not jobs
        self.assertNotIn((DAY2, "acme", "salesforce"), snaps)  # not open any more: no zero row

    def test_repost_with_a_new_job_id_is_not_new(self):
        self.add_job(1)
        self.record(DAY1)
        self.db.delete(self.db.get(self.Job, 1))
        self.db.commit()
        self.add_job(5, posted=DAY3, seen=DAY3)  # same opening posted again two days later
        counts = self.record(DAY3)
        self.assertEqual((counts["openings_new"], counts["openings_seen_again"]), (0, 1))
        self.assertEqual(self.snapshots()[(DAY3, "acme", "salesforce")].new_openings, 0)

    def test_only_tech_jobs_on_current_rules_with_a_cluster(self):
        self.add_job(1)
        self.add_job(2, cluster="acme|sales manager|remote", family="non_tech", is_tech=False)
        self.add_job(3, cluster="acme|java developer|remote", family="software_engineering", rules="rules-1")
        self.add_job(4, cluster=None, family="software_engineering")
        self.record(DAY1, force=True)
        self.assertEqual(list(self.ledger()), ["acme|salesforce developer|remote"])

    def test_agent3_class_is_counted_on_new_openings(self):
        self.add_job(1, cls="Restricted")
        self.add_job(2, cluster="acme|salesforce admin|remote", cls="Eligible")
        self.add_job(3, cluster="acme|salesforce architect|remote")
        self.record(DAY1)
        snap = self.snapshots()[(DAY1, "acme", "salesforce")]
        self.assertEqual((snap.new_openings, snap.eligible, snap.restricted, snap.unconfirmed), (3, 1, 1, 0))


class Companies(DemandStoreBase):
    def test_history_starts_at_first_fetch_never_before_recording(self):
        self.add_job(1, seen=DAY1 - timedelta(days=3), posted=DAY1 - timedelta(days=3))  # fetched before recording began
        self.record(DAY1)
        self.assertEqual(self.company("acme").history_start, DAY1)
        self.add_job(2, cluster="beta|devops engineer|remote", company="Beta LLC", family="devops_cloud",
                     seen=DAY3, posted=DAY3)
        self.record(DAY3)
        self.assertEqual(self.company("beta").history_start, DAY3)  # its first board fetch, after recording began
        self.assertEqual(self.company("acme").history_start, DAY1)  # unchanged

    def test_target_match_and_staffing(self):
        from app.targets.lists import name_key

        self.db.add(self.TargetCompany(name_key=name_key("Brightline Staffing"), name="Brightline Staffing",
                                       company_type="Staffing Prime"))
        self.db.add(self.TargetCompany(name_key=name_key("Acme Corporation"), name="Acme Corporation",
                                       company_type="End Client / Product"))
        self.db.commit()
        self.add_job(1, company="ACME Corp.")
        self.add_job(2, cluster="brightline|salesforce developer|remote", company="Brightline Staffing")
        self.add_job(3, cluster="nobody|salesforce developer|remote", company="Nobody Ltd")
        self.record(DAY1)
        acme, bright, nobody = self.company("acme"), self.company("brightline staffing"), self.company("nobody")
        self.assertIsNotNone(acme.target_id)
        self.assertFalse(acme.is_staffing)
        self.assertTrue(bright.is_staffing)
        self.assertEqual(bright.company_type, "Staffing Prime")
        self.assertIsNone(nobody.target_id)


class Snapshots(DemandStoreBase):
    def test_past_days_keep_their_own_coverage(self):
        self.add_job(1)
        self.record(DAY1)  # 100%
        self.add_job(2, cluster="acme|sap consultant|remote", family="sap", posted=DAY2, seen=DAY2)
        self.add_job(3, cluster="acme|crm admin|remote", posted=DAY2, seen=DAY2, intel=False)  # 66.7%
        self.record(DAY2, force=True)
        snaps = self.snapshots()
        self.assertEqual(snaps[(DAY1, "acme", "salesforce")].coverage_pct, 100.0)
        self.assertEqual(snaps[(DAY2, "acme", "sap")].coverage_pct, 66.7)


class Retention(DemandStoreBase):
    def test_old_rows_are_deleted(self):
        from app.demand import settings
        store = self.store
        old = DAY1 - timedelta(days=settings.LEDGER_KEEP_DAYS + 1)
        kept = DAY1 - timedelta(days=settings.LEDGER_KEEP_DAYS - 1)
        for key, last in (("old|x|remote", old), ("kept|x|remote", kept)):
            self.db.add(store.OpeningLedger(cluster_key=key, company_key=key.split("|")[0], company=key,
                                            role_family="sap", first_seen_on=last, last_seen_on=last, posting_count=1))
        very_old = DAY1 - timedelta(days=settings.SNAPSHOT_KEEP_DAYS + 1)
        self.db.add(store.DemandSnapshot(day=very_old, company_key="old", role_family="sap", new_openings=1,
                                         open_openings=1, postings=1))
        self.db.commit()
        self.add_job(1)
        counts = self.record(DAY1)
        self.assertEqual(set(self.ledger()), {"kept|x|remote", "acme|salesforce developer|remote"})
        self.assertEqual((counts["deleted"]["ledger"], counts["deleted"]["snapshots"]), (1, 1))


class Stats(DemandStoreBase):
    def test_stats(self):
        self.add_job(1)
        self.record(DAY1)
        s = self.store.stats(self.db)
        self.assertEqual((s["ledger_openings"], s["companies"], s["coverage_pct"]), (1, 1, 100.0))
        self.assertEqual(s["snapshot_last_day"], DAY1.isoformat())


if __name__ == "__main__":
    unittest.main()
