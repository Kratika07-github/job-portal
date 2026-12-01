"""Fetch time limit per source (FETCH_MAX_MINUTES) and the after-steps safety net (MAINTENANCE_AFTER_MINUTES).
No database, no network."""

import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class MaxMinutes(unittest.TestCase):
    def test_parse(self):
        from app.ingest.service import max_minutes

        self.assertEqual(max_minutes("smartrecruiters=20, Phenom=30,bad,x=y,zero=0"),
                         {"smartrecruiters": 20.0, "phenom": 30.0})
        self.assertEqual(max_minutes(""), {})
        self.assertEqual(max_minutes(None), {})


def board(slug):
    return SimpleNamespace(slug=slug, company_name=slug.title(), etag=None, etag_at=None, last_synced_at=None,
                           url_pattern=None, seen_ids=None, status=None, enabled=True, open_jobs=None,
                           last_checked_at=None)


class TimeLimit(unittest.TestCase):
    def fetch(self, limit: str, boards: list):
        from app.ingest import service
        from app.ingest.connectors import FetchOptions

        asked = []

        def slow_board(session, provider, slug, etag=None):
            asked.append(slug)
            time.sleep(0.05)
            return SimpleNamespace(jobs=[{"id": 1}], etag=None, not_modified=False)

        opts = FetchOptions(ats_delay_seconds=0, ats_workers=1, fetch_max_minutes=limit)
        logs = []
        with mock.patch.object(service.radar, "due_boards", return_value=boards), \
             mock.patch.object(service, "polite_session", return_value=object()), \
             mock.patch.object(service, "fetch_board_conditional", side_effect=slow_board):
            jobs, too_old, seen, unchanged, all_boards = service._fetch_ats("greenhouse", opts, logs.append, None)
        return asked, jobs, logs

    def test_boards_after_the_limit_wait_for_the_next_run(self):
        boards = [board(f"b{i}") for i in range(5)]
        asked, jobs, logs = self.fetch("greenhouse=0.0005", boards)  # 0.03 s: the first board takes 0.05 s
        self.assertEqual(asked, ["b0"])
        self.assertEqual(len(jobs), 1)
        self.assertTrue(any("time limit" in m and "4 boards not asked" in m for m in logs), logs)
        self.assertIsNotNone(boards[0].last_synced_at)
        self.assertTrue(all(b.last_synced_at is None for b in boards[1:]))  # not marked fetched: first next run

    def test_no_limit_for_other_sources(self):
        asked, jobs, logs = self.fetch("smartrecruiters=0.0005", [board(f"b{i}") for i in range(3)])
        self.assertEqual(asked, ["b0", "b1", "b2"])
        self.assertFalse(any("time limit" in m for m in logs))


class Maintenance(unittest.TestCase):
    def setUp(self):
        from app.ingest import service

        self.service = service
        self.calls = []
        patches = [mock.patch.object(service, "_after_steps", side_effect=lambda s, t, log: self.calls.append((s, t))),
                   mock.patch.object(service, "get_settings",
                                     return_value=SimpleNamespace(maintenance_after_minutes=120)),
                   mock.patch.dict(service._post_state, {"at": NOW - timedelta(minutes=121)})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_runs_when_no_run_finished_its_after_steps(self):
        self.assertTrue(self.service.run_maintenance(log=lambda *_: None, now=NOW))
        self.assertEqual(self.calls, [(NOW - timedelta(minutes=121), {})])
        just_ran = self.service._post_state["at"]
        self.assertNotEqual(just_ran, NOW - timedelta(minutes=121))  # moved to when it finished
        self.assertFalse(self.service.run_maintenance(log=lambda *_: None, now=just_ran + timedelta(minutes=5)))

    def test_not_due_off_or_busy(self):
        self.assertFalse(self.service.run_maintenance(log=lambda *_: None, now=NOW - timedelta(minutes=5)))
        with mock.patch.object(self.service, "get_settings", return_value=SimpleNamespace(maintenance_after_minutes=0)):
            self.assertFalse(self.service.run_maintenance(log=lambda *_: None, now=NOW))
        with self.service._post_lock:  # a fetch is finishing its own after-steps
            self.assertFalse(self.service.run_maintenance(log=lambda *_: None, now=NOW))
        self.assertEqual(self.calls, [])

    def test_fetch_end_and_maintenance_never_overlap(self):
        order = []

        def steps(s, t, log):
            order.append("start")
            time.sleep(0.05)
            order.append("end")

        with mock.patch.object(self.service, "_after_steps", side_effect=steps):
            t = threading.Thread(target=self.service.run_maintenance, kwargs={"log": lambda *_: None, "now": NOW})
            t.start()
            time.sleep(0.01)
            with self.service._post_lock:  # what run_sync does at its end
                order.append("fetch end")
            t.join()
        self.assertEqual(order, ["start", "end", "fetch end"])


if __name__ == "__main__":
    unittest.main()
