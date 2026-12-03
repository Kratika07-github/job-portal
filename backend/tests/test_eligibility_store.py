"""
Agent 3 step 3.3 tests: python -m unittest tests.test_eligibility_store -v
The record tests need nothing; the store tests use mongomock (skipped where it is missing).
"""

import importlib.util
import unittest
from datetime import datetime, timezone

from app.eligibility import record
from app.eligibility.settings import DEFAULT, Business


ELIGIBLE_INTEL = {"work_model": {"value": "remote", "source": "rule", "evidence": "Remote"}, "restrictions": {},
                  "contracting_open": {"c2c_accepted": {"value": True, "source": "rule", "evidence": "C2C ok"}},
                  "eligible_countries": [{"value": "india", "source": "rule", "evidence": "candidates in India"}],
                  "engagement": {"value": "contract", "source": "rule", "evidence": "6 month contract"}}
US_ONLY_INTEL = {**ELIGIBLE_INTEL, "eligible_countries": [{"value": "only:US", "source": "rule", "evidence": "US only"}]}


class Record(unittest.TestCase):
    def test_hash_changes_with_each_input(self):
        base = record.assessment_hash("h1", "rules-10", DEFAULT)
        self.assertEqual(base, record.assessment_hash("h1", "rules-10", DEFAULT))
        self.assertNotEqual(base, record.assessment_hash("h2", "rules-10", DEFAULT))
        self.assertNotEqual(base, record.assessment_hash("h1", "rules-11", DEFAULT))
        self.assertNotEqual(base, record.assessment_hash("h1", "rules-10", Business(travel_ok=True)))

    def test_settings_fingerprint_is_stable(self):
        a = Business(accepted_engagements=frozenset({"contract", "freelance", "contract_to_hire"}))
        b = Business(accepted_engagements=frozenset({"freelance", "contract_to_hire", "contract"}))
        self.assertEqual(record.settings_fingerprint(a), record.settings_fingerprint(b))

    def test_row_values(self):
        from app.eligibility.assess import assess

        r = assess({"title": "Dev", "description": ""}, intel=ELIGIBLE_INTEL)
        v = record.row_values(r)
        self.assertEqual(v["classification"], "Eligible")
        self.assertEqual(v["geography_status"], "confirmed_yes")
        self.assertEqual(v["engagement_status"], "confirmed_yes")
        self.assertIsNone(v["next_question"])

    def test_event_shape(self):
        r = {"classification": "Restricted", "reasons": ["geography: only US"] * 9, "next_question": None,
             "assess_version": "3.1.2", "india_based": False}
        e = record.event(7, "greenhouse", "abc", "Acme", "Dev", r, "Unconfirmed", "f" * 64)
        self.assertEqual(e["event_type"], "offshore.assessed")
        self.assertEqual(e["payload"]["previous"], "Unconfirmed")
        self.assertEqual(set(e["payload"]), {"classification", "previous", "india_based", "assess_version"})
        self.assertEqual(e["idempotency_key"], "offshore.assessed:7:" + "f" * 16)
        self.assertTrue(e["producer_version"].startswith("offshore_feasibility/"))


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "pip install mongomock")
class Store(MongoTestCase):
    """job_assessments on MongoDB (mongomock)."""

    def setUp(self):
        super().setUp()
        from app.mongo import codec

        self.db = None
        now = datetime.now(timezone.utc)
        self.c1["jobs"].insert_many([
            {"_id": 1, "id": 1, "source": "greenhouse", "source_job_id": "g1", "title": "Java Developer", "company": "Acme",
             "last_seen_at": now},
            {"_id": 2, "id": 2, "source": "lever", "source_job_id": "l2", "title": "Nurse", "company": "Clinic",
             "last_seen_at": now}])
        self.c2["job_texts"].insert_many([
            {"_id": 1, "z": codec.pack_text("Remote, candidates in India. 6 month contract, C2C ok.")},
            {"_id": 2, "z": codec.pack_text("On-site.")}])
        self.set_intel("h1", ELIGIBLE_INTEL, "normalized")  # job 2 has no job_intel

    def set_intel(self, input_hash, data, state):
        from app.mongo import codec

        self.c1["job_intel"].replace_one({"_id": 1}, {
            "_id": 1, "job_id": 1, "rules_version": "rules-10", "input_hash": input_hash, "lifecycle_state": state,
            "has_restriction": False, "data_z": codec.pack_json(dict(data)), "processed_at": datetime.now(timezone.utc)},
            upsert=True)

    def events(self):
        return list(self.c1["job_events"].find({"event_type": "offshore.assessed"}).sort("_id", 1))

    def saved(self, job_id=1):
        from app.mongo import assessments  # last cluster (3 Dec), older copies in cluster 1

        return assessments.find_one(job_id)

    def test_compare_reads_only_and_writes_examples(self):
        import csv
        import os
        import tempfile
        from unittest import mock

        from app.eligibility import cli

        self.c1["job_assessments"].insert_one({"_id": 1, "job_id": 1, "classification": "Restricted"})  # an old label
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "compare.csv")
            with mock.patch("builtins.print"):
                self.assertEqual(cli.main(["compare", "--all", "--out", out]), 0)
            with open(out, encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
        self.assertEqual([(r["job_id"], r["old"], r["new"]) for r in rows], [("1", "Restricted", "Eligible")])
        self.assertEqual(self.saved()["classification"], "Restricted")  # nothing written

    def test_store_writes_the_last_cluster_and_drops_the_old_copy(self):
        from app.eligibility.store import assess_ids, stats

        self.c1["job_assessments"].insert_one({"_id": 1, "job_id": 1, "classification": "Restricted"})  # before 3 Dec
        assess_ids(self.db, [1], refresh=True, log=lambda *a: None)
        self.assertIsNone(self.c1["job_assessments"].find_one({"_id": 1}))  # one copy per job
        self.assertEqual(self.c2["job_assessments"].find_one({"_id": 1})["classification"], "Eligible")
        self.assertEqual(stats()["assessed"], 1)

    def test_store_skip_change_and_lifecycle(self):
        from app.eligibility.store import assess_ids, assessment_data, stats
        from app.mongo.web import intel_doc

        c = assess_ids(self.db, [1, 2], log=lambda *a: None)
        self.assertEqual((c["new"], c["no_intel"], c["events"], c["marked_classified"]), (1, 1, 1, 1))
        self.assertEqual(self.saved()["classification"], "Eligible")
        self.assertEqual(assessment_data(self.saved())["classification"], "Eligible")  # full result, packed
        self.assertEqual(intel_doc(self.c1["job_intel"].find_one({"_id": 1})).lifecycle_state, "classified")
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.events()[0]["job_id"], 1)
        self.assertTrue(self.events()[0]["producer_version"].startswith("offshore_feasibility/"))

        c = assess_ids(self.db, [1], log=lambda *a: None)  # nothing changed
        self.assertEqual((c["unchanged"], c["new"], c["updated"]), (1, 0, 0))

        c = assess_ids(self.db, [1], refresh=True, log=lambda *a: None)  # refresh, same answer: no new event
        self.assertEqual((c["updated"], c["classification_changed"]), (1, 0))
        self.assertEqual(len(self.events()), 1)

        self.set_intel("h2", US_ONLY_INTEL, "updated")  # Agent 2 rebuilt the job: now US only
        c = assess_ids(self.db, [1], log=lambda *a: None)
        self.assertEqual((c["updated"], c["classification_changed"]), (1, 1))
        self.assertEqual(self.saved()["classification"], "Restricted")
        self.assertEqual(self.events()[-1]["payload"]["previous"], "Eligible")
        self.assertEqual(stats(self.db)["classification"], {"Restricted": 1})

    def test_dry_run_writes_nothing(self):
        from app.eligibility.store import assess_ids

        c = assess_ids(self.db, [1], dry_run=True, log=lambda *a: None)
        self.assertEqual(c["new"], 1)
        self.assertIsNone(self.saved())
        self.assertEqual(self.events(), [])
        self.assertEqual(self.c1["job_intel"].find_one({"_id": 1})["lifecycle_state"], "normalized")

    def test_run_newest_with_intel(self):
        from app.eligibility.store import run

        c = run(self.db, limit=10, log=lambda *a: None)
        self.assertEqual((c["seen"], c["new"]), (1, 1))

    def test_rows_copied_from_postgres_are_read(self):
        from app.eligibility.store import assessment_data

        self.assertEqual(assessment_data({"data": {"classification": "Review"}})["classification"], "Review")
        self.assertIsNone(assessment_data(None))


if __name__ == "__main__":
    unittest.main()
