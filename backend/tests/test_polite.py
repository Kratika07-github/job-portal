"""Polite fetching: robots.txt modes and Crawl-delay spacing (no network). python -m unittest tests.test_polite -v"""

import unittest
from unittest import mock

import requests

from app.ingest import polite
from app.ingest.robots import Rules, parse


class FakeCache:
    def __init__(self, rules):
        self.calls = 0
        self._rules = rules

    def rules(self, session, host):
        self.calls += 1
        return self._rules


def _session(mode, rules, max_delay=10.0):
    logs = []
    s = polite.PoliteSession("TestAgent/1", mode=mode, max_delay=max_delay, log=logs.append)
    s.robots = FakeCache(rules)
    return s, logs


class PoliteTests(unittest.TestCase):
    def setUp(self):
        polite._next_at.clear()
        polite._logged.clear()
        self.sent = []
        patcher = mock.patch.object(requests.Session, "request", autospec=True,
                                    side_effect=lambda self_, m, u, *a, **k: self.sent.append((m, u)) or "ok")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_allowed_url_is_fetched(self):
        s, logs = _session("log", parse("User-agent: *\nDisallow: /private"))
        self.assertEqual(s.get("https://a.example/jobs"), "ok")
        self.assertEqual(self.sent, [("GET", "https://a.example/jobs")])
        self.assertEqual(logs, [])

    def test_log_mode_fetches_and_logs_once(self):
        s, logs = _session("log", parse("User-agent: *\nDisallow: /"))
        s.get("https://b.example/x")
        s.get("https://b.example/y")
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(logs), 1)
        self.assertIn("ROBOTS_MODE=log", logs[0])

    def test_enforce_mode_does_not_send(self):
        s, logs = _session("enforce", parse("User-agent: *\nDisallow: /"))
        with self.assertRaises(polite.RobotsDisallowed):
            s.get("https://c.example/x")
        self.assertEqual(self.sent, [])
        self.assertIsInstance(polite.RobotsDisallowed("x"), requests.RequestException)  # caught like other failures

    def test_no_answer_never_blocks(self):
        s, _ = _session("enforce", Rules(state="no answer"))
        self.assertEqual(s.post("https://d.example/api", json={}), "ok")

    def test_off_mode_skips_robots(self):
        s, _ = _session("off", parse("User-agent: *\nDisallow: /\nCrawl-delay: 5"))
        s.get("https://e.example/x")
        self.assertEqual(s.robots.calls, 0)
        self.assertEqual(len(self.sent), 1)

    def test_robots_error_never_breaks_fetch(self):
        s, _ = _session("enforce", None)
        s.robots.rules = mock.Mock(side_effect=RuntimeError("boom"))
        self.assertEqual(s.get("https://f.example/x"), "ok")

    def test_crawl_delay_spacing_is_capped(self):
        waits = []
        with mock.patch.object(polite, "wait_turn", side_effect=lambda h, d: waits.append((h, d))):
            s, logs = _session("log", parse("User-agent: *\nCrawl-delay: 30"), max_delay=10)
            s.get("https://g.example/1")
        self.assertEqual(waits, [("g.example", 10.0)])
        self.assertTrue(any("Crawl-delay 30s" in m for m in logs))

    def test_wait_turn_spaces_requests_per_host(self):
        t = [100.0]
        slept = []
        clock = lambda: t[0]
        self.assertEqual(polite.wait_turn("h", 1.0, sleep=slept.append, clock=clock), 0.0)
        self.assertEqual(polite.wait_turn("h", 1.0, sleep=slept.append, clock=clock), 1.0)
        self.assertEqual(polite.wait_turn("h", 1.0, sleep=slept.append, clock=clock), 2.0)
        self.assertEqual(polite.wait_turn("other", 1.0, sleep=slept.append, clock=clock), 0.0)  # other host: no wait
        self.assertEqual(slept, [1.0, 2.0])
        self.assertEqual(polite.wait_turn("h", 0, sleep=slept.append, clock=clock), 0.0)  # no delay: never waits

    def test_headers_like_make_session(self):
        s, _ = _session("log", Rules())
        self.assertEqual(s.headers["User-Agent"], "TestAgent/1")
        self.assertEqual(s.headers["Accept"], "application/json")

    def test_unknown_mode_falls_back_to_log(self):
        s = polite.PoliteSession("x", mode="strict")
        self.assertEqual(s.mode, "log")


if __name__ == "__main__":
    unittest.main()
