"""Job index (app/ingest/job_index.py): open / closed dates per job for time-to-fill, on mongomock.
pip install mongomock   then   python -m pytest -q tests/test_job_index.py"""

import unittest
from datetime import timedelta

from tests.test_mongo_radar import NOW, MongoTestCase, job


class FeedListingTests(unittest.TestCase):
    def test_keep_recent_remembers_every_listed_id(self):
        from app.ats import feed_boards

        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        jobs = [{"id": "1", "posted": now}, {"id": "2", "posted": now - timedelta(days=40)}, {"id": None}, "junk"]
        new, seen = feed_boards.keep_recent(jobs, lambda j: j.get("id"), lambda j: j.get("posted"), 2, {"1"}, None)
        self.assertEqual((new, seen), ([], ["1"]))
        self.assertEqual(feed_boards.LISTED.ids, {"1", "2"})  # the old job too: it is still on the board


class JobIndexTests(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo import radar

        radar.upsert_jobs("greenhouse", [job("acme:1"), job("acme:2"), job("beta:9", company="Beta")], NOW)
        radar.upsert_jobs("workday", [job("wd:1")], NOW)  # not a full-list source: never indexed

    def rows(self):
        return {r["_id"]: r for r in self.c2["job_index"].find()}

    def test_backfill_indexes_full_list_sources_once_in_the_last_cluster(self):
        from app.ingest import job_index

        self.assertEqual(job_index.backfill(NOW, log=self.log), 3)
        self.assertEqual(job_index.backfill(NOW, log=self.log), 0)
        rows = self.rows()
        self.assertEqual(set(rows), {"greenhouse:acme:1", "greenhouse:acme:2", "greenhouse:beta:9"})
        r = rows["greenhouse:acme:1"]
        jid = self.c1["jobs"].find_one({"source_job_id": "acme:1"})["_id"]
        self.assertEqual((r["board"], r["sid"], r["job_id"], r["status"]), ("acme", "acme:1", jid, "open"))
        self.assertEqual((r["first_seen_at"], r["posted_at"], r["last_listed_at"]), (NOW, NOW - timedelta(days=1), NOW))
        self.assertEqual(self.c1["job_index"].count_documents({}), 0)

    def test_a_job_missing_from_its_board_is_closed_with_an_event(self):
        from app.ingest import job_index

        job_index.backfill(NOW, log=self.log)
        later = NOW + timedelta(days=1)
        out = job_index.update_listings("greenhouse", {"acme": {"1"}}, [], later, run_id=5, log=self.log)
        self.assertEqual((out["closed"], out["boards_skipped"]), (1, 0))
        rows = self.rows()
        gone, kept, other = rows["greenhouse:acme:2"], rows["greenhouse:acme:1"], rows["greenhouse:beta:9"]
        self.assertEqual((gone["status"], gone["closed_at"], gone["open_days"]), ("closed", later, 2.0))
        self.assertEqual((kept["status"], kept["last_listed_at"]), ("open", later))
        self.assertEqual((other["status"], other["last_listed_at"]), ("open", NOW))  # board not fetched: untouched
        ev = list(self.c1["job_events"].find({"event_type": "job.expired"}))
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["source_job_id"], ev[0]["run_id"], ev[0]["payload"]["open_days"]), ("acme:2", 5, 2.0))
        # the next run does not close it again
        out = job_index.update_listings("greenhouse", {"acme": {"1"}}, [], later + timedelta(hours=1), log=self.log)
        self.assertEqual(out["closed"], 0)
        self.assertEqual(self.c1["job_events"].count_documents({"event_type": "job.expired"}), 1)

    def test_unchanged_board_keeps_every_job_open(self):
        from app.ingest import job_index

        job_index.backfill(NOW, log=self.log)
        later = NOW + timedelta(hours=2)
        job_index.update_listings("greenhouse", {}, ["acme"], later, log=self.log)
        rows = self.rows()
        self.assertEqual({rows[k]["last_listed_at"] for k in ("greenhouse:acme:1", "greenhouse:acme:2")}, {later})
        self.assertEqual(self.c2["job_index"].count_documents({"status": "closed"}), 0)

    def test_empty_answer_or_sudden_drop_closes_nothing(self):
        from app.mongo import radar
        from app.ingest import job_index

        radar.upsert_jobs("greenhouse", [job(f"big:{i}") for i in range(6)], NOW)
        job_index.backfill(NOW, log=self.log)
        later = NOW + timedelta(days=1)
        out = job_index.update_listings("greenhouse", {"big": {"0"}, "acme": set()}, [], later, log=self.log)
        self.assertEqual((out["closed"], out["boards_skipped"]), (0, 2))  # 5 of 6 gone at once; empty answer
        self.assertEqual(self.c2["job_index"].count_documents({"status": "closed"}), 0)
        self.assertTrue(any("nothing closed" in m for m in self.logs))

    def test_after_fetch_adds_new_jobs_then_reads_the_listing(self):
        from app.mongo import radar
        from app.ingest import job_index

        radar.upsert_jobs("lever", [job("gamma:a"), job("gamma:b")], NOW)
        out = job_index.after_fetch("lever", ["gamma:a", "gamma:b"], {"gamma": {"a", "b"}}, [], NOW, log=self.log)
        self.assertEqual((out["added"], out["closed"]), (2, 0))
        self.assertIsNone(job_index.after_fetch("workday", ["wd:1"], {}, [], NOW, log=self.log))

    def test_fill_tech_and_prune(self):
        from app.ingest import job_index

        job_index.backfill(NOW, log=self.log)
        jid = self.c1["jobs"].find_one({"source_job_id": "acme:1"})["_id"]
        self.c1["job_intel"].insert_one({"_id": jid, "job_id": jid, "is_tech": True, "role_family": "sap"})
        self.assertEqual(job_index.fill_tech(now=NOW), 1)
        self.assertTrue(self.rows()["greenhouse:acme:1"]["is_tech"])
        self.assertEqual(self.rows()["greenhouse:acme:1"]["role_family"], "sap")  # Agent 5: time-to-fill per skill area
        self.assertIsNone(self.rows()["greenhouse:acme:2"]["is_tech"])  # no intel yet
        self.c2["job_index"].update_one({"_id": "greenhouse:beta:9"},
                                        {"$set": {"last_listed_at": NOW - timedelta(days=91)}})
        self.assertEqual(job_index.prune(90, NOW), 1)
        self.assertEqual(len(self.rows()), 2)

    def test_closed_between_and_stats(self):
        from app.ingest import job_index

        job_index.backfill(NOW, log=self.log)
        later = NOW + timedelta(days=3)
        job_index.update_listings("greenhouse", {"acme": {"1"}}, [], later, log=self.log)
        rows = job_index.closed_between(NOW, later + timedelta(seconds=1))
        self.assertEqual([r["sid"] for r in rows], ["acme:2"])
        st = job_index.stats()
        self.assertEqual((st["rows"], st["closed"], st["median_open_days"]), (3, 1, 4.0))


if __name__ == "__main__":
    unittest.main()
