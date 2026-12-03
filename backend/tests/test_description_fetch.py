"""Descriptions for sources whose list has none (3 Dec: HCLTech / Wipro on SuccessFactors had no description at all,
Breezy boards lost the ones past MAX_DETAILS). python -m pytest -q tests/test_description_fetch.py"""

import unittest
from datetime import datetime, timezone
from unittest import mock

from app.ats import breezy, successfactors as sf


def _api_job(i):
    return {"_kind": "api", "id": str(i), "unifiedStandardTitle": f"Dev {i}", "unifiedUrlTitle": f"Dev-{i}",
            "unifiedStandardStart": datetime.now(timezone.utc).strftime("%m/%d/%y")}


class SuccessFactorsApi(unittest.TestCase):
    def test_new_api_jobs_get_their_page_description(self):
        pages = []

        def page(session, url):
            pages.append(url)
            return {"description": f"About {url}", "posted": "2001-01-01T00:00:00+00:00"}

        with mock.patch.object(sf, "list_page", side_effect=[([_api_job(1), _api_job(2)], 2), ([], 2)]), \
                mock.patch.object(sf, "job_page", side_effect=page), mock.patch.object(sf.time, "sleep"):
            jobs, total, seen = sf.fetch_site(None, "careers.example.com", max_age_days=2, known_ids={"2"})
        self.assertEqual([j["id"] for j in jobs], ["1"])
        self.assertEqual(seen, ["2"])
        self.assertEqual(pages, ["https://careers.example.com/job/Dev-1/1-en_US"])  # stored jobs: no request
        row = sf.norm_successfactors(jobs[0], "Example")
        self.assertEqual(row["description"], "About https://careers.example.com/job/Dev-1/1-en_US")
        self.assertIsNotNone(row["posted_at"])
        self.assertNotEqual(row["posted_at"].year, 2001)  # the list's date stays

    def test_page_without_description_keeps_the_job(self):
        with mock.patch.object(sf, "list_page", side_effect=[([_api_job(1)], 1)]), \
                mock.patch.object(sf, "job_page", return_value={}), mock.patch.object(sf.time, "sleep"):
            jobs, _, _ = sf.fetch_site(None, "careers.example.com", max_age_days=2)
        self.assertEqual(len(jobs), 1)
        self.assertIsNone(sf.norm_successfactors(jobs[0], "Example")["description"])


class BreezyCap(unittest.TestCase):
    def test_jobs_past_the_page_cap_wait_for_the_next_run(self):
        now = datetime.now(timezone.utc).isoformat()
        feed = [{"id": str(i), "name": f"Job {i}", "published_date": now, "url": f"https://x.breezy.hr/p/{i}"}
                for i in range(breezy.MAX_DETAILS + 5)]
        with mock.patch.object(breezy, "feed", return_value=feed), \
                mock.patch.object(breezy, "_rules", return_value=mock.Mock(crawl_delay=0)), \
                mock.patch.object(breezy, "_detail", return_value={"description": "text"}) as detail, \
                mock.patch.object(breezy.time, "sleep"):
            new, total, _ = breezy.fetch_company(None, "x", max_age_days=2)
        self.assertEqual(total, breezy.MAX_DETAILS + 5)
        self.assertEqual(len(new), breezy.MAX_DETAILS)  # the other 5 are not stored yet: next run, with a page
        self.assertTrue(all(j.get("_detail") for j in new))
        self.assertEqual(detail.call_count, breezy.MAX_DETAILS)


if __name__ == "__main__":
    unittest.main()
