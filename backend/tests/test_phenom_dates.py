from datetime import datetime, timezone
import unittest

from app.ats import phenom

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)


class PhenomPostedAt(unittest.TestCase):
    def test_past_posted_date(self):
        self.assertEqual(phenom.posted_at({"postedDate": "2026-11-23"}, NOW), datetime(2026, 11, 23, tzinfo=timezone.utc))

    def test_future_posted_date_falls_back_to_created(self):
        job = {"postedDate": "2026-12-01", "dateCreated": "2026-11-23T10:00:00.000+0000"}
        self.assertEqual(phenom.posted_at(job, NOW), datetime(2026, 11, 23, 10, tzinfo=timezone.utc))

    def test_only_future_date_becomes_now(self):
        self.assertEqual(phenom.posted_at({"postedDate": "2026-12-01"}, NOW), NOW)

    def test_no_date(self):
        self.assertIsNone(phenom.posted_at({}, NOW))


if __name__ == "__main__":
    unittest.main()
