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
        from app.models import Job, JobEvent, TargetCompany, User

        self.store, self.Job, self.JobIntel, self.JobAssessment = store, Job, JobIntel, JobAssessment
        self.TargetCompany, self.RULES, self.JobEvent = TargetCompany, RULES_VERSION, JobEvent
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite needs this for ON DELETE CASCADE / SET NULL
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        tables = [Job, JobIntel, JobAssessment, TargetCompany, User, JobEvent] + store.TABLES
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



T = date(2026, 12, 20)


class Triggers(DemandStoreBase):
    """PR 2: velocity signals and triggers from snapshots + ledger rows written directly."""

    def add_company(self, key, start, staffing=False, target=None, name=None):
        target_id = None
        if target:
            from app.targets.lists import name_key
            t = self.TargetCompany(name_key=name_key(target), name=target, company_type="Staffing Prime" if staffing
                                   else "End Client / Product")
            self.db.add(t)
            self.db.flush()
            target_id = t.id
        self.db.add(self.store.DemandCompany(company_key=key, company=name or key.title(), history_start=start,
                                             target_id=target_id, company_type="Staffing Prime" if staffing else None,
                                             is_staffing=staffing))

    def add_snap(self, day, key, family, new, **classes):
        self.db.add(self.store.DemandSnapshot(day=day, company_key=key, role_family=family, new_openings=new,
                                              open_openings=new, postings=new, **classes))

    def add_openings(self, key, family, first, n, sources="greenhouse"):
        for i in range(n):
            self.db.add(self.store.OpeningLedger(cluster_key=f"{key}|{family} {first} {i}|remote", company_key=key,
                                                 company=key, role_family=family, first_seen_on=first,
                                                 last_seen_on=first, posting_count=1, sources=sources, job_ids=[i + 1]))

    def design_example(self, key="acme", start=T - timedelta(days=39), staffing=False, target=None):
        self.add_company(key, start, staffing=staffing, target=target)
        self.add_snap(T - timedelta(days=30), key, "salesforce", 2)
        self.add_snap(T - timedelta(days=20), key, "salesforce", 2)
        self.add_snap(T - timedelta(days=1), key, "salesforce", 9, eligible=2, unconfirmed=5, restricted=2)
        self.add_openings(key, "salesforce", T - timedelta(days=1), 9)
        self.db.commit()

    def score(self, day=T):
        counts = self.store.score_day(self.db, day, log=self.logs.append)
        self.db.commit()
        return counts

    def triggers(self):
        from sqlalchemy import select
        return list(self.db.scalars(select(self.store.DemandTrigger)))

    def events(self):
        from sqlalchemy import select
        return list(self.db.scalars(select(self.JobEvent)))

    def history(self):
        from sqlalchemy import select
        return [(h.from_status, h.to_status) for h in self.db.scalars(
            select(self.store.DemandTriggerHistory).order_by(self.store.DemandTriggerHistory.id))]

    def test_design_example_is_prioritized_with_one_event(self):
        self.design_example()
        counts = self.score()
        (t,) = self.triggers()
        self.assertEqual((counts["signals"], counts["triggers_new"], counts["prioritized"]), (1, 1, 1))
        self.assertEqual((t.h, t.f, t.c, t.p, t.r, t.score), (78.0, 44.4, 100.0, 0.0, 0.0, 36.2))
        self.assertEqual((t.status, t.demand_kind, t.f_provisional, t.signal_active), ("prioritized", "own", True, True))
        self.assertIn("9 new Salesforce openings in 14 days vs 4", t.why)
        self.assertEqual([p["project"] for p in t.skills], ["Salesforce Revenue Cloud rollout"])
        self.assertEqual(self.history(), [(None, "detected"), ("detected", "prioritized")])
        (e,) = self.events()
        self.assertEqual((e.event_type, e.source, e.payload["trigger_id"]), ("opportunity.prioritized", "agent4", t.id))

    def test_same_day_again_changes_nothing(self):
        self.design_example()
        self.score()
        self.score()
        from sqlalchemy import func, select
        signals = self.db.scalar(select(func.count()).select_from(self.store.DemandSignal))
        self.assertEqual((len(self.triggers()), len(self.events()), signals, len(self.history())), (1, 1, 1, 2))

    def test_a_persons_status_is_never_moved(self):
        self.design_example()
        self.score()
        (t,) = self.triggers()
        t.status = "buyer_qualification"
        self.add_snap(T + timedelta(days=1), "acme", "salesforce", 3)
        self.db.commit()
        self.score(T + timedelta(days=1))
        (t,) = self.triggers()
        self.assertEqual(t.status, "buyer_qualification")
        self.assertEqual(len(self.events()), 1)

    def test_staffing_firm_is_client_demand_with_target(self):
        self.design_example(key="brightline", staffing=True, target="Brightline")
        self.score()
        (t,) = self.triggers()
        self.assertEqual(t.demand_kind, "client_demand")
        self.assertIsNotNone(t.target_id)
        self.assertIn("which client", t.next_action)

    def test_low_history_burst(self):
        self.add_company("newco", T - timedelta(days=4))
        self.add_snap(T, "newco", "sap", 5)
        self.add_openings("newco", "sap", T, 5)
        self.db.commit()
        self.score()
        (t,) = self.triggers()
        self.assertTrue(t.metrics["low_history"])
        self.assertEqual(t.h, 10.0)  # volume only
        self.assertEqual(t.status, "detected")  # 0.25 x 10 + 0.15 x 40 + 0.10 x 100 = 18.5

    def test_mostly_restricted_is_excluded_not_prioritized(self):
        self.add_company("usonly", T - timedelta(days=60))
        self.add_snap(T, "usonly", "security", 4, restricted=4)
        self.add_openings("usonly", "security", T, 4)
        self.db.commit()
        self.score()
        (t,) = self.triggers()
        self.assertEqual((t.status, t.excluded_reason), ("detected", "4 of 4 recent openings Restricted"))
        self.assertEqual(self.store.queue(self.db), [])
        self.assertEqual(len(self.store.queue(self.db, include_excluded=True)), 1)

    def test_aggregators_and_tech_other_make_no_trigger(self):
        for key, family in (("jobgether", "software_engineering"), ("wipro", "tech_other")):
            self.add_company(key, T - timedelta(days=60))
            self.add_snap(T, key, family, 30)
            self.add_openings(key, family, T, 30)
        self.db.commit()
        self.assertEqual(self.score()["signals"], 0)
        self.assertEqual(self.triggers(), [])

    def test_daily_run_scores_after_the_hourly_fetch_recorded(self):
        self.design_example()
        self.db.add(self.store.DemandRun(day=T, coverage_pct=100.0, counts={}))  # an earlier fetch recorded today
        self.db.commit()
        out = self.store.run_daily(self.db, today=T, log=self.logs.append)
        self.assertEqual(out["record"]["reason"], "already_recorded")
        self.assertEqual((out["signals"], out["prioritized"]), (1, 1))

    def test_under_minimum_no_trigger(self):
        self.add_company("small", T - timedelta(days=60))
        self.add_snap(T, "small", "sap", 2)
        self.db.commit()
        self.assertEqual(self.score()["signals"], 0)
        self.assertEqual(self.triggers(), [])

    def test_signal_goes_quiet(self):
        self.design_example()
        self.score()
        self.score(T + timedelta(days=20))  # no new openings since
        (t,) = self.triggers()
        self.assertFalse(t.signal_active)
        self.assertEqual(t.status, "prioritized")  # status and history stay

    def test_dry_run_writes_nothing(self):
        self.design_example()
        out = self.store.run_daily(self.db, today=T, dry_run=True, log=self.logs.append)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["queue"][0]["score"], 36.2)
        self.assertEqual((self.triggers(), self.events()), ([], []))


if __name__ == "__main__":
    unittest.main()
