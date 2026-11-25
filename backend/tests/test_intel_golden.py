"""
Agent 2 golden-dataset tests (no database; files only in a temp folder):

    cd backend
    python -m unittest tests.test_intel_golden -v
"""

import os
import tempfile
import unittest

from app.intel import dedup
from app.intel.golden import COLUMNS, choose_sample, evaluate, read_csv, to_csv_row, write_csv


def make_rows():
    rows = []
    jid = 0
    for i in range(60):  # tech, one per company
        jid += 1
        rows.append({"id": jid, "company": f"Tech Co {i}", "title": "Senior Python Developer"})
    for i in range(30):  # non-tech
        jid += 1
        rows.append({"id": jid, "company": f"Clinic {i}", "title": "Registered Nurse"})
    for g in range(5):  # duplicate groups: the same opening posted 3 times in one city (reposts, aggregators)
        for title in ("Java Developer", "Java Dev", "Java Developer - Austin, TX"):
            jid += 1
            rows.append({"id": jid, "company": f"Dup Co {g}", "title": title, "location_raw": "Austin, TX"})
    return rows


class SampleTests(unittest.TestCase):
    def test_mix_and_groups(self):
        rows = make_rows()
        keys = dedup.cluster([dedup.Item(r["id"], r["company"], r["title"], location_raw=r.get("location_raw")) for r in rows])
        chosen = choose_sample(rows, keys, n_tech=20, n_other=10, n_dup_groups=3, seed=1)
        reasons = [reason for _, reason in chosen]
        self.assertEqual(reasons.count("tech"), 20)
        self.assertEqual(reasons.count("non-tech / unknown"), 10)
        self.assertEqual(reasons.count("duplicate group"), 9)  # 3 groups x 3 postings, all members kept
        self.assertEqual(len({r["id"] for r, _ in chosen}), len(chosen))

    def test_same_seed_same_sample(self):
        rows = make_rows()
        keys = dedup.cluster([dedup.Item(r["id"], r["company"], r["title"], location_raw=r.get("location_raw")) for r in rows])
        a = [r["id"] for r, _ in choose_sample(rows, keys, 10, 5, 2, seed=3)]
        b = [r["id"] for r, _ in choose_sample(rows, keys, 10, 5, 2, seed=3)]
        self.assertEqual(a, b)


class CsvTests(unittest.TestCase):
    def test_row_has_predictions_and_empty_gold(self):
        row = {"id": 5, "source": "greenhouse", "company": "Acme", "title": "Java Developer",
               "description": "<p>Remote (US only). Must be a US citizen. W2 only.</p>"}
        r = to_csv_row(row, "tech", "acme|java developer")
        self.assertEqual(set(r), set(COLUMNS))
        self.assertEqual(r["pred_role_family"], "software_engineering")
        self.assertIn("us_citizenship", r["pred_restrictions"])
        self.assertIn("w2_only", r["pred_restrictions"])
        self.assertEqual(r["gold_role_family"], "")

    def test_roundtrip(self):
        row = {"id": 1, "source": "lever", "company": "Acme", "title": "QA Engineer", "description": "Contract role, hybrid."}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "g.csv")
            write_csv(path, [to_csv_row(row, "tech", "acme|qa engineer")])
            back = read_csv(path)
        self.assertEqual(back[0]["pred_engagement"], "contract")
        self.assertEqual(back[0]["pred_work_model"], "hybrid")


class EvalTests(unittest.TestCase):
    def rows(self):
        base = {"pred_role_family": "software_engineering", "pred_is_tech": "yes", "pred_engagement": "contract",
                "pred_work_model": "remote", "pred_restrictions": "none", "company": "Acme"}
        r1 = {**base, "job_id": "1", "title": "Java Dev", "pred_cluster_key": "acme|java developer",
              "gold_role_family": "software_engineering", "gold_is_tech": "yes", "gold_engagement": "contract",
              "gold_work_model": "remote", "gold_restrictions": "none", "gold_group": "A"}
        r2 = {**base, "job_id": "2", "title": "Java Developer", "pred_cluster_key": "acme|java developer",
              "pred_restrictions": "w2_only", "gold_role_family": "software_engineering", "gold_is_tech": "yes",
              "gold_engagement": "permanent", "gold_work_model": "", "gold_restrictions": "w2_only;no_c2c", "gold_group": "A"}
        r3 = {**base, "job_id": "3", "title": "QA Engineer", "pred_cluster_key": "acme|qa engineer",
              "gold_role_family": "qa_testing", "gold_is_tech": "yes", "gold_engagement": "contract",
              "gold_work_model": "remote", "gold_restrictions": "none", "gold_group": ""}
        return [r1, r2, r3]

    def test_field_accuracy_skips_empty_gold(self):
        rep = evaluate(self.rows())
        self.assertAlmostEqual(rep["fields"]["role_family"]["accuracy"], 2 / 3)
        self.assertAlmostEqual(rep["fields"]["engagement"]["accuracy"], 2 / 3)
        self.assertEqual(rep["fields"]["work_model"]["n"], 2)  # row 2 left empty
        self.assertAlmostEqual(rep["fields"]["restrictions (exact set)"]["accuracy"], 2 / 3)
        self.assertEqual(rep["restriction_keys"]["w2_only"]["tp"], 1)
        self.assertEqual(rep["restriction_keys"]["no_c2c"]["fn"], 1)

    def test_dedup_pairs(self):
        rep = evaluate(self.rows())
        d = rep["dedup"]
        self.assertEqual((d["tp"], d["fp"], d["fn"], d["tn"]), (1, 0, 0, 2))
        self.assertEqual(d["accuracy"], 1.0)


class GapsTests(unittest.TestCase):
    def test_hint_vs_silent(self):
        from app.intel.reports import analyse
        jobs = [
            {"id": 1, "title": "Senior Java Developer", "description": "Build APIs.", "location_raw": "Austin, TX"},  # silent on work model
            {"id": 2, "title": "Java Developer", "description": "Flexible location; occasional travel.",
             "location_raw": "Austin, TX"},  # hint word, rule may miss
            {"id": 3, "title": "Java Developer", "description": "Fully remote.", "employment_type": "FULL_TIME"},
        ]
        summary, examples = analyse(jobs, per_field=10)
        wm = summary["work_model"]
        self.assertEqual((wm["empty"], wm["hint"], wm["silent"]), (2, 1, 1))
        self.assertTrue(any(e["field"] == "work_model" and e["kind"] == "hint in the data" for e in examples))
        self.assertGreater(summary["_speed_ms_per_job"], 0)


if __name__ == "__main__":
    unittest.main()
