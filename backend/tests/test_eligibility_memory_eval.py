"""Agent 3 eligibility memory (app/eligibility/memory.py) and evaluation set (app/eligibility/evalset.py).
python -m pytest -q tests/test_eligibility_memory_eval.py"""

import gzip
import json
import os
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone

from app.eligibility import evalset, memory, record
from app.eligibility.assess import assess
from app.eligibility.settings import DEFAULT
from tests.test_eligibility_store import ELIGIBLE_INTEL, HAS_MONGOMOCK, MongoTestCase

AT = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
YES = {"answer": "yes", "note": "call with their vendor desk", "at": AT}
NO = {"answer": "no", "note": None, "at": AT}
# remote + contract, countries not stated -> Likely
LIKELY_INTEL = {"work_model": {"value": "remote", "source": "rule", "evidence": "Remote"},
                "engagement": {"value": "contract", "source": "rule", "evidence": "6 month contract"}}
US_ONLY_INTEL = {**ELIGIBLE_INTEL, "eligible_countries": [{"value": "only:US", "source": "rule", "evidence": "US only"}]}


def label(intel, mem=None, location="Remote"):
    return assess({"title": "SAP Consultant", "description": "", "location_raw": location}, intel=intel, memory=mem)


class Apply(unittest.TestCase):
    def test_yes_lifts_open_labels_to_eligible(self):
        self.assertEqual(label(LIKELY_INTEL)["classification"], "Likely")
        r = label(LIKELY_INTEL, YES)
        self.assertEqual(r["classification"], "Eligible")
        self.assertIn("company memory", r["reasons"][0])
        self.assertIn("2026-12-01", r["reasons"][0])
        self.assertEqual(r["memory"]["answer"], "yes")
        self.assertIsNone(r["next_question"])

    def test_yes_never_beats_a_written_restriction(self):
        r = label(US_ONLY_INTEL, YES)
        self.assertEqual(r["classification"], "Restricted")
        self.assertTrue(any("but the post has a written restriction" in x for x in r["reasons"]))

    def test_no_restricts_unless_the_job_is_in_india(self):
        r = label(ELIGIBLE_INTEL, NO)
        self.assertEqual(r["classification"], "Restricted")
        self.assertIn("no delivery from India", r["reasons"][0])
        india = assess({"title": "Dev", "description": "", "location_raw": "Pune, India", "country": "India"},
                       intel={}, memory=NO)
        self.assertNotEqual(india["classification"], "Restricted")

    def test_no_answer_changes_nothing(self):
        self.assertEqual(label(LIKELY_INTEL, None)["classification"], "Likely")
        self.assertEqual(label(LIKELY_INTEL, {"answer": None})["classification"], "Likely")
        self.assertIsNone(label(LIKELY_INTEL)["memory"])

    def test_hash_unchanged_without_an_answer(self):
        base = record.assessment_hash("h", "rules-24", DEFAULT)
        self.assertEqual(base, record.assessment_hash("h", "rules-24", DEFAULT, memory.fingerprint(None)))
        self.assertNotEqual(base, record.assessment_hash("h", "rules-24", DEFAULT, memory.fingerprint(YES)))
        self.assertNotEqual(memory.fingerprint(YES), memory.fingerprint(NO))


class EvalScore(unittest.TestCase):
    def test_labels_and_short_forms(self):
        self.assertEqual(evalset.normalise_label("ll"), "Location limited")
        self.assertEqual(evalset.normalise_label(" eligible "), "Eligible")
        self.assertIsNone(evalset.normalise_label(""))
        with self.assertRaises(ValueError):
            evalset.normalise_label("maybe")

    def test_score(self):
        out = evalset.score([("Eligible", "Eligible"), ("Eligible", "Likely"), ("Restricted", "Restricted"),
                             ("Likely", "Unconfirmed")])
        self.assertEqual((out["checked"], out["accuracy_pct"]), (4, 50.0))
        self.assertEqual(out["per_label"]["Eligible"], {"given": 2, "right": 1, "precision_pct": 50.0})
        self.assertEqual(out["sales_decision_pct"], 75.0)  # Likely -> Unconfirmed is the only wrong act / skip
        self.assertEqual(out["mistakes"][0]["count"], 1)

    def test_score_file_and_rerun_from_saved_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "e.csv")
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write("job_id,label,correct_label,note,title\n1,Likely,E,,SAP\n2,Eligible,x,,Nurse\n3,Review,,,skipped\n")
            with gzip.open(evalset.jobs_file(path), "wt", encoding="utf-8") as f:
                f.write(json.dumps({"job_id": 1, "job": {"title": "SAP", "location_raw": "Remote"}, "intel": ELIGIBLE_INTEL}) + "\n")
                f.write(json.dumps({"job_id": 2, "job": {"title": "Nurse", "location_raw": "Remote"}, "intel": US_ONLY_INTEL}) + "\n")
            given = evalset.score_file(path)
            self.assertEqual((given["checked"], given["accuracy_pct"]), (2, 0.0))
            rerun = evalset.score_file(path, rerun=True)  # the current rules on the saved jobs: both right
            self.assertEqual((rerun["checked"], rerun["accuracy_pct"]), (2, 100.0))


@unittest.skipUnless(HAS_MONGOMOCK, "pip install mongomock")
class MemoryStore(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo import codec

        now = datetime.now(timezone.utc)
        self.c1["jobs"].insert_many([
            {"_id": 1, "id": 1, "source": "greenhouse", "source_job_id": "g1", "title": "SAP Consultant",
             "company": "Acme Inc.", "location_raw": "Remote", "last_seen_at": now},
            {"_id": 2, "id": 2, "source": "lever", "source_job_id": "l2", "title": "SAP Lead", "company": "ACME",
             "location_raw": "Remote", "last_seen_at": now}])
        for i in (1, 2):
            self.c2["job_texts"].insert_one({"_id": i, "z": codec.pack_text("Remote. 6 month contract.")})
            self.c1["job_intel"].insert_one({"_id": i, "job_id": i, "rules_version": "rules-24", "input_hash": f"h{i}",
                                             "lifecycle_state": "normalized", "has_restriction": False,
                                             "data_z": codec.pack_json(LIKELY_INTEL), "processed_at": now})

    def labels(self):
        from app.mongo import router  # written to the last cluster (3 Dec), older copies in cluster 1
        return {d["_id"]: d["classification"] for c in reversed(router.collections_for_read("job_assessments"))
                for d in c.find()}

    def test_answer_reassesses_every_spelling_of_the_company(self):
        from app.eligibility.store import assess_ids

        assess_ids(None, [1, 2], log=lambda *a: None)
        self.assertEqual(self.labels(), {1: "Likely", 2: "Likely"})
        doc = memory.set_answer("Acme Inc.", "yes", "  vendor desk  ", 7, now=AT)
        [a] = memory.answers_of(doc)
        self.assertEqual((doc["_id"], a["answer"], a["note"], a["scope"], len(doc["history"])),
                         ("acme", "yes", "vendor desk", "company", 1))
        self.assertEqual(sorted(memory.jobs_of("Acme Inc.")), [1, 2])  # "ACME" too
        with mock.patch("app.eligibility.memory._today", return_value=AT.date()):
            c = assess_ids(None, memory.jobs_of("Acme Inc."), log=lambda *a: None)  # the hash changed
        self.assertEqual(c["classification_changed"], 2)
        self.assertEqual(self.labels(), {1: "Eligible", 2: "Eligible"})
        memory.set_answer("ACME", None, None, 7)  # forget
        assess_ids(None, [1, 2], log=lambda *a: None)
        self.assertEqual(self.labels(), {1: "Likely", 2: "Likely"})
        self.assertEqual(len(self.c1["company_eligibility"].find_one({"_id": "acme"})["history"]), 2)


if __name__ == "__main__":
    unittest.main()
