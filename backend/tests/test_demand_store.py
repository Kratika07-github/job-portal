"""
Agent 4 (Project Trigger Detective) store tests on mongomock (MongoDB in memory: jobs, job_intel, job_assessments,
target_companies + the demand collections). Skipped where mongomock is missing. Nothing touches the shared database.

    python -m unittest tests.test_demand_store -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone


DAY1 = date(2026, 12, 1)
DAY2 = DAY1 + timedelta(days=1)
DAY3 = DAY1 + timedelta(days=2)


def settings_mod():
    from app.demand import settings

    return settings


def at(day: date, hour: int = 9) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "pip install mongomock")
class DemandStoreBase(MongoTestCase):
    """Agent 4 on MongoDB (mongomock): jobs, job_intel, job_assessments, target_companies + the demand collections."""

    def setUp(self):
        super().setUp()
        from app.demand import store
        from app.intel.rules import RULES_VERSION

        self.store, self.RULES, self.db = store, RULES_VERSION, None
        self.logs = []

    def add_job(self, job_id, cluster="acme|salesforce developer|remote", company="Acme Inc.", family="salesforce",
                is_tech=True, rules=None, posted=DAY1, seen=DAY1, cls=None, source="greenhouse", intel=True):
        self.c1["jobs"].insert_one({"_id": job_id, "id": job_id, "source": source, "source_job_id": f"q{job_id}",
                                    "title": "Salesforce Developer", "company": company,
                                    "posted_at": at(posted) if posted else None, "first_seen_at": at(seen),
                                    "last_seen_at": at(seen)})
        if intel:
            self.c1["job_intel"].insert_one({"_id": job_id, "job_id": job_id, "rules_version": rules or self.RULES,
                                             "input_hash": "h", "lifecycle_state": "normalized", "role_family": family,
                                             "is_tech": is_tech, "has_restriction": False, "cluster_key": cluster,
                                             "processed_at": at(seen)})
        if cls:
            self.c1["job_assessments"].insert_one({"_id": job_id, "job_id": job_id, "classification": cls,
                                                   "india_based": False, "assess_version": "t", "input_hash": "h",
                                                   "assessed_at": at(seen), "changed_at": at(seen)})

    def delete_job(self, job_id):
        """The 4-day cleanup: the job with its intel and assessment."""
        for name in ("jobs", "job_intel", "job_assessments"):
            self.c1[name].delete_one({"_id": job_id})

    def record(self, day, force=False):
        return self.store.record_openings(self.db, today=day, force=force, log=self.logs.append)

    def ledger(self):
        return {r["cluster_key"]: self.store._doc(r, "opening_ledger") for r in self.c1["opening_ledger"].find()}

    def snapshots(self):
        rows = [self.store._doc(r, "demand_snapshots") for r in self.c1["demand_snapshots"].find()]
        return {(r.day, r.company_key, r.role_family): r for r in rows}

    def company(self, key):
        return self.store._doc(self.c1["demand_companies"].find_one({"_id": key}), "demand_companies")

    def add_target(self, name, company_type):
        from app.mongo import ids
        from app.targets.lists import name_key

        tid = ids.next_id(self.c1, "target_companies")
        self.c1["target_companies"].insert_one({"_id": tid, "id": tid, "name_key": name_key(name), "name": name,
                                                "company_type": company_type})
        return tid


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
        self.delete_job(1)  # the 4-day cleanup; job_intel goes with it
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
        self.delete_job(1)
        self.add_job(5, posted=DAY3, seen=DAY3)  # same opening posted again two days later
        counts = self.record(DAY3)
        self.assertEqual((counts["openings_new"], counts["openings_seen_again"]), (0, 1))
        self.assertEqual(self.snapshots()[(DAY3, "acme", "salesforce")].new_openings, 0)

    def test_a_new_cluster_key_keeps_the_same_ledger_row(self):
        self.add_job(1)
        self.record(DAY1)
        # Agent 2 groups better and renames the opening: still the same opening, not a new one
        self.c1["job_intel"].update_one({"_id": 1}, {"$set": {"cluster_key": "acme|salesforce developer|remote:us"}})
        counts = self.record(DAY2)
        self.assertEqual((counts["openings_new"], counts["openings_seen_again"]), (0, 1))
        rows = self.ledger()
        self.assertEqual(list(rows), ["acme|salesforce developer|remote:us"])
        row = rows["acme|salesforce developer|remote:us"]
        self.assertEqual((row.first_seen_on, row.last_seen_on), (DAY1, DAY2))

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
        self.add_target("Brightline Staffing", "Staffing Prime")
        self.add_target("Acme Corporation", "End Client / Product")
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
        for i, (key, last) in enumerate((("old|x|remote", old), ("kept|x|remote", kept)), start=1):
            self.c1["opening_ledger"].insert_one({"_id": 900 + i, "id": 900 + i, "cluster_key": key,
                                                  "company_key": key.split("|")[0], "company": key, "role_family": "sap",
                                                  "first_seen_on": store.D(last), "last_seen_on": store.D(last),
                                                  "posting_count": 1})
        very_old = DAY1 - timedelta(days=settings.SNAPSHOT_KEEP_DAYS + 1)
        self.c1["demand_snapshots"].insert_one({"_id": store._snapshot_id(very_old, "old", "sap"), "day": store.D(very_old),
                                                "company_key": "old", "role_family": "sap", "new_openings": 1,
                                                "open_openings": 1, "postings": 1})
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

    def setUp(self):
        super().setUp()
        # every day of T's baseline window was recorded (the hourly fetch ran): a full 56-day baseline
        self.add_runs(T - timedelta(days=settings_mod().RECENT_DAYS + settings_mod().BASELINE_DAYS - 1),
                      T - timedelta(days=settings_mod().RECENT_DAYS))

    def add_runs(self, first, last):
        day = first
        while day <= last:
            self.c1["demand_runs"].insert_one({"_id": self.store.D(day), "day": self.store.D(day), "recorded_at": at(day),
                                               "coverage_pct": 100.0, "counts": {}})
            day += timedelta(days=1)

    def add_company(self, key, start, staffing=False, target=None, name=None):
        target_id = self.add_target(target, "Staffing Prime" if staffing else "End Client / Product") if target else None
        self.c1["demand_companies"].insert_one({"_id": key, "company_key": key, "company": name or key.title(),
                                                "history_start": self.store.D(start), "target_id": target_id,
                                                "company_type": "Staffing Prime" if staffing else None,
                                                "is_staffing": staffing})

    def add_snap(self, day, key, family, new, **classes):
        row = {"day": self.store.D(day), "company_key": key, "role_family": family, "new_openings": new,
               "open_openings": new, "postings": new, "eligible": 0, "unconfirmed": 0, "review": 0, "restricted": 0}
        row.update(classes)
        self.c1["demand_snapshots"].insert_one({"_id": self.store._snapshot_id(day, key, family), **row})

    def add_openings(self, key, family, first, n, sources="greenhouse"):
        from app.mongo import ids

        for i in range(n):
            oid = ids.next_id(self.c1, "opening_ledger")
            self.c1["opening_ledger"].insert_one({"_id": oid, "id": oid, "cluster_key": f"{key}|{family} {first} {i}|remote",
                                                  "company_key": key, "company": key, "role_family": family,
                                                  "first_seen_on": self.store.D(first), "last_seen_on": self.store.D(first),
                                                  "posting_count": 1, "sources": sources, "job_ids": [i + 1]})

    def design_example(self, key="acme", start=T - timedelta(days=80), staffing=False, target=None):
        self.add_company(key, start, staffing=staffing, target=target)
        self.add_snap(T - timedelta(days=30), key, "salesforce", 2)
        self.add_snap(T - timedelta(days=20), key, "salesforce", 2)
        self.add_snap(T - timedelta(days=1), key, "salesforce", 9, eligible=2, unconfirmed=5, restricted=2)
        self.add_openings(key, "salesforce", T - timedelta(days=1), 9)

    def score(self, day=T):
        return self.store.score_day(self.db, day, log=self.logs.append)

    def triggers(self):
        from app.mongo.docs import Doc

        rows = []
        for t in self.c1["demand_triggers"].find().sort("_id", 1):
            d = Doc(t)
            d["id"] = t["_id"]
            rows.append(d)
        return rows

    def events(self, kind="opportunity.prioritized"):
        """job_events of one kind (since 2 Dec Agent 4 also writes opportunity.hypothesized and signal.detected)."""
        from app.mongo.docs import Doc

        return [Doc(e) for e in self.c1["job_events"].find({"event_type": kind}).sort("_id", 1)]

    def history(self):
        return [(h["from_status"], h["to_status"]) for h in self.store.trigger_history(self.triggers()[0].id)]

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
        signals = self.c1["demand_signals"].count_documents({})
        self.assertEqual((len(self.triggers()), len(self.events()), signals, len(self.history())), (1, 1, 1, 2))

    def test_a_persons_status_is_never_moved(self):
        self.design_example()
        self.score()
        (t,) = self.triggers()
        self.c1["demand_triggers"].update_one({"_id": t.id}, {"$set": {"status": "buyer_qualification"}})
        self.add_snap(T + timedelta(days=1), "acme", "salesforce", 3)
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
        self.score()
        (t,) = self.triggers()
        self.assertTrue(t.metrics["low_history"])
        self.assertEqual(t.h, 10.0)  # volume only
        self.assertEqual(t.status, "detected")  # 0.25 x 10 + 0.15 x 40 + 0.10 x 100 = 18.5

    def test_mostly_restricted_is_excluded_not_prioritized(self):
        self.add_company("usonly", T - timedelta(days=60))
        self.add_snap(T, "usonly", "security", 4, restricted=4)
        self.add_openings("usonly", "security", T, 4)
        self.score()
        (t,) = self.triggers()
        self.assertEqual((t.status, t.excluded_reason), ("detected", "4 of 4 recent openings Restricted"))
        self.assertEqual(self.store.queue(self.db), [])
        self.assertEqual(len(self.store.queue(self.db, include_excluded=True)), 1)

    def test_tuning_report_reads_the_tables(self):
        from app.demand import tuning

        self.design_example()
        self.score()
        self.add_runs(T - timedelta(days=13), T)  # the recent days were recorded too
        doc = tuning.build(T)
        self.assertEqual(doc["status"], "ready")  # 80 recorded days in this harness
        self.assertGreaterEqual(doc["spread"]["signals"], 1)
        self.assertEqual(doc["feedback"]["judged"], 0)
        self.assertFalse(doc["suggestion"]["ready"])

    def test_location_limited_is_not_excluded(self):
        # demand-2: "ask, don't reject" jobs keep the company in the queue (F 25 each, not 0)
        self.add_company("usco", T - timedelta(days=60))
        self.add_snap(T, "usco", "security", 4, location_limited=4)
        self.add_openings("usco", "security", T, 4)
        self.score()
        (t,) = self.triggers()
        self.assertIsNone(t.excluded_reason)
        self.assertEqual(t.f, 25.0)
        self.assertEqual(t.metrics["classes"]["Location limited"], 4)
        self.assertEqual(len(self.store.queue(self.db)), 1)

    def test_aggregators_and_tech_other_make_no_trigger(self):
        for key, family in (("jobgether", "software_engineering"), ("wipro", "tech_other")):
            self.add_company(key, T - timedelta(days=60))
            self.add_snap(T, key, family, 30)
            self.add_openings(key, family, T, 30)
        self.assertEqual(self.score()["signals"], 0)
        self.assertEqual(self.triggers(), [])

    def test_daily_run_scores_after_the_hourly_fetch_recorded(self):
        self.design_example()
        self.c1["demand_runs"].insert_one({"_id": self.store.D(T), "day": self.store.D(T), "recorded_at": at(T),
                                           "coverage_pct": 100.0, "counts": {}})  # an earlier fetch recorded today
        out = self.store.run_daily(self.db, today=T, log=self.logs.append)
        self.assertEqual(out["record"]["reason"], "already_recorded")
        self.assertEqual((out["signals"], out["prioritized"]), (1, 1))

    def test_under_minimum_no_trigger(self):
        self.add_company("small", T - timedelta(days=60))
        self.add_snap(T, "small", "sap", 2)
        self.assertEqual(self.score()["signals"], 0)
        self.assertEqual(self.triggers(), [])

    def test_signal_goes_quiet(self):
        self.design_example()
        self.score()
        self.score(T + timedelta(days=20))  # no new openings since
        (t,) = self.triggers()
        self.assertFalse(t.signal_active)
        self.assertEqual(t.status, "prioritized")  # status and history stay

    def test_young_history_uses_only_its_own_baseline_days(self):
        """History of 40 days: the baseline covers 26 recorded days, not 56 (else the old rate looks 2x too low)."""
        from app.demand import score

        self.design_example(start=T - timedelta(days=39))
        self.score()
        (t,) = self.triggers()
        self.assertEqual(t.metrics["baseline_days"], 26)
        self.assertEqual(t.metrics["velocity"], round(score.velocity(9, 4, 26), 2))  # 3.4, not 5.71
        self.assertFalse(t.metrics["low_history"])

    def test_days_without_a_record_are_not_a_baseline(self):
        """The fetch stopped (28-30 Nov 2026): too few recorded baseline days -> volume only, no fake acceleration."""
        self.c1["demand_runs"].delete_many({})
        self.add_runs(T - timedelta(days=20), T - timedelta(days=14))  # 7 recorded days < MIN_BASELINE_DAYS
        self.design_example()
        self.score()
        (t,) = self.triggers()
        self.assertEqual(t.metrics["baseline_days"], 7)
        self.assertTrue(t.metrics["low_history"])

    def test_dry_run_writes_nothing(self):
        self.design_example()
        out = self.store.run_daily(self.db, today=T, dry_run=True, log=self.logs.append)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["queue"][0]["score"], 36.2)
        self.assertEqual((self.triggers(), self.events()), ([], []))


if __name__ == "__main__":
    unittest.main()
