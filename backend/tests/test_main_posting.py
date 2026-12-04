"""One opening posted many times: the main posting (app/intel/store.py) and company entities in dedup.
python -m pytest -q tests/test_main_posting.py"""

import unittest
from datetime import datetime, timezone

from app.intel import dedup
from app.intel.store import best_posting, mark_main_postings
from tests.test_mongo_radar import MongoTestCase

T = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Best(unittest.TestCase):
    def test_description_then_own_site_then_pay_then_length(self):
        own = {"_id": 1, "source": "greenhouse", "company": "Acme"}
        board = {"_id": 2, "source": "remoteok", "company": "Acme"}
        aggregator = {"_id": 3, "source": "lever", "company": "Jobgether"}
        self.assertEqual(best_posting([own, board, aggregator], {1: 900, 2: 900, 3: 5000}), 1)  # own site wins
        self.assertEqual(best_posting([own, board], {1: 40, 2: 900}), 2)  # a real description beats an empty one
        paid = {**board, "_id": 4, "salary_min": 90000}
        self.assertEqual(best_posting([{**own, "_id": 5}, {**own, "_id": 6, "salary_max": 1}], {5: 900, 6: 300}), 6)
        self.assertEqual(best_posting([{**own, "_id": 7}, {**own, "_id": 8}], {7: 300, 8: 900}), 8)  # longer text
        self.assertEqual(best_posting([{**own, "_id": 9, "posted_at": T}, {**own, "_id": 10}], {}), 9)  # newer
        self.assertEqual(best_posting([paid], {}), 4)


class Entities(unittest.TestCase):
    def test_one_company_written_two_ways_is_one_opening(self):
        a = dedup.Item(1, "Amazon.com", "Java Developer", location_raw="Seattle, WA", source="amazon", group="amazon")
        b = dedup.Item(2, "Amazon", "Java Developer", location_raw="Seattle, WA", source="greenhouse", group="amazon")
        keys = dedup.cluster([a, b])
        self.assertEqual(keys[1], keys[2])
        self.assertTrue(keys[1].startswith("amazon"))
        apart = dedup.cluster([dedup.Item(1, "Amazon.com", "Java Developer", location_raw="Seattle, WA", source="amazon"),
                               dedup.Item(2, "Amazon", "Java Developer", location_raw="Seattle, WA", source="greenhouse")])
        self.assertNotEqual(apart[1], apart[2])  # without the entity: two companies


class Places(unittest.TestCase):
    def test_a_location_of_only_separators_does_not_crash(self):
        for raw in ("/", ", ,", " | ", "or"):
            self.assertIn(dedup.location_key(raw, "Java Developer", "United States"), ("country:united states", None))
        self.assertIsNone(dedup.location_key("/", "Java Developer", None))


class Marking(MongoTestCase):
    def test_marks_copies_and_moves_when_the_main_one_goes(self):
        from app.mongo import radar

        jobs = self.c1["jobs"]
        for i, src in ((1, "remoteok"), (2, "greenhouse"), (3, "lever")):
            jobs.insert_one({"_id": i, "source": src, "source_job_id": f"s{i}", "company": "Acme"})
        self.c2["job_texts"].insert_many([{"_id": 1, "z": b"x" * 900}, {"_id": 2, "z": b"x" * 600}])
        self.assertEqual(mark_main_postings({1: "k", 2: "k", 3: "solo"}), 1)
        self.assertEqual({d["_id"]: d.get("dup_of") for d in jobs.find()}, {1: 2, 2: None, 3: None})
        self.assertEqual(mark_main_postings({1: "k", 2: "k", 3: "solo"}), 0)  # nothing changed: nothing written
        radar.delete_jobs([2])
        self.assertIsNone(jobs.find_one({"_id": 1}).get("dup_of"))  # shown again until the next dedup
        jobs.insert_one({"_id": 4, "source": "greenhouse", "source_job_id": "s4", "company": "Acme", "dup_of": 1})
        mark_main_postings({4: "k4"})
        self.assertIsNone(jobs.find_one({"_id": 4}).get("dup_of"))  # no longer a copy


if __name__ == "__main__":
    unittest.main()
