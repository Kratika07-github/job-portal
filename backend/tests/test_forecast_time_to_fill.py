"""Agent 5 time-to-fill (app/forecast/time_to_fill.py): pure statistics + the read on mongomock.
python -m pytest -q tests/test_forecast_time_to_fill.py"""

import unittest
from datetime import timedelta

from app.forecast import time_to_fill as ttf
from tests.test_mongo_radar import NOW, MongoTestCase


def rows(family, days, tech=True):
    return [{"role_family": family, "is_tech": tech, "open_days": d} for d in days]


class Sample(unittest.TestCase):
    def test_default_minimum_is_30(self):
        self.assertEqual(ttf.MIN_SAMPLE, 30)
        out = ttf.summarize(rows("sap", range(1, 30)))
        self.assertFalse(out["families"][0]["enough"])  # 29 closings
        self.assertIn("Workday", out["sources_note"])

    def test_counts_companies(self):
        data = [{"role_family": "sap", "is_tech": True, "open_days": 3, "company": c, "board": "b"}
                for c in ("Acme Inc.", "Acme", "Beta GmbH", None)]
        out = ttf.summarize(data, min_sample=1)
        self.assertEqual(out["families"][0]["companies"], 3)  # Acme twice (normalized) + Beta + board "b"
        self.assertEqual(out["all_tech"]["companies"], 3)


class Percentile(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(ttf.percentile([5, 1, 3, 2, 4], 50), 3)
        self.assertEqual(ttf.percentile([1, 2, 3, 4], 75), 3)
        self.assertEqual(ttf.percentile([7], 25), 7)
        self.assertIsNone(ttf.percentile([], 50))


class Summarize(unittest.TestCase):
    def test_per_family_with_enough_closings(self):
        out = ttf.summarize(rows("sap", range(1, 21)), min_sample=20)  # 1..20 days
        (sap,) = out["families"]
        self.assertEqual((sap["role_family"], sap["closed"], sap["enough"]), ("sap", 20, True))
        self.assertEqual((sap["median_days"], sap["p75_days"], sap["reach_out_days"]), (10.0, 15.0, 5))
        self.assertIsNone(out["note"])

    def test_too_few_closings_say_how_many(self):
        out = ttf.summarize(rows("salesforce", [3, 4, 5]), min_sample=20)
        (sf,) = out["families"]
        self.assertFalse(sf["enough"])
        self.assertIsNone(sf["median_days"])
        self.assertEqual(sf["note"], "Not enough closings yet (3 of 20)")
        self.assertEqual(out["note"], "Not enough closings yet (3 of 20)")

    def test_non_tech_unknown_and_excluded_families_left_out(self):
        data = (rows("sap", [2] * 5) + rows("non_tech", [9] * 5, tech=False) + rows(None, [9] * 5)
                + rows("tech_other", [9] * 5) + [{"role_family": "sap", "is_tech": True, "open_days": None}])
        out = ttf.summarize(data, min_sample=1)
        self.assertEqual([f["role_family"] for f in out["families"]], ["sap"])
        self.assertEqual(out["all_tech"]["closed"], 5)

    def test_sorted_by_most_closings(self):
        out = ttf.summarize(rows("sap", [1] * 2) + rows("security", [1] * 5), min_sample=1)
        self.assertEqual([f["role_family"] for f in out["families"]], ["security", "sap"])


class ReadsTheJobIndex(MongoTestCase):
    def test_closed_tech_rows_of_the_last_90_days(self):
        col = self.c2["job_index"]
        base = {"source": "greenhouse", "board": "acme", "is_tech": True, "role_family": "sap", "status": "closed"}
        col.insert_many([{**base, "_id": "a", "closed_at": NOW - timedelta(days=1), "open_days": 4.0},
                         {**base, "_id": "b", "closed_at": NOW - timedelta(days=100), "open_days": 40.0},  # too old
                         {**base, "_id": "c", "closed_at": NOW, "open_days": 6.0, "is_tech": False},
                         {**base, "_id": "d", "closed_at": None, "open_days": None, "status": "open"}])
        out = ttf.time_to_fill(now=NOW, min_sample=1)
        (sap,) = out["families"]
        self.assertEqual((sap["closed"], sap["median_days"]), (1, 4.0))


if __name__ == "__main__":
    unittest.main()
