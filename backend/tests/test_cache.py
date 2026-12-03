"""The heavy pages' cache (app/cache.py) and its clearing after saves (app/main.py middleware)."""

import unittest

from app import cache


class CacheTests(unittest.TestCase):
    def setUp(self):
        cache.clear()

    def test_kept_until_ttl(self):
        t = [0.0]
        calls = []
        f = lambda: calls.append(1) or len(calls)  # noqa: E731
        self.assertEqual(cache.get_or_set("k", f, ttl=300, now=lambda: t[0]), 1)
        t[0] = 299
        self.assertEqual(cache.get_or_set("k", f, ttl=300, now=lambda: t[0]), 1)
        t[0] = 301
        self.assertEqual(cache.get_or_set("k", f, ttl=300, now=lambda: t[0]), 2)

    def test_clear_and_keys_apart(self):
        self.assertEqual(cache.get_or_set(("a", 30), lambda: "a30"), "a30")
        self.assertEqual(cache.get_or_set(("a", 90), lambda: "a90"), "a90")
        self.assertEqual(cache.get_or_set(("a", 30), lambda: "new"), "a30")
        cache.clear()
        self.assertEqual(cache.get_or_set(("a", 30), lambda: "new"), "new")

    def test_a_save_during_compute_is_not_cached(self):
        def compute():
            cache.clear()  # someone saved meanwhile: this answer may be old
            return "old"

        self.assertEqual(cache.get_or_set("k", compute), "old")
        self.assertEqual(cache.get_or_set("k", lambda: "fresh"), "fresh")

    def test_post_clears_get_does_not(self):
        from fastapi.testclient import TestClient

        from app.main import app

        cache.get_or_set("k", lambda: "kept")
        client = TestClient(app, raise_server_exceptions=False)
        client.get("/health")
        self.assertEqual(cache.get_or_set("k", lambda: "x"), "kept")
        r = client.post("/v1/auth/logout")  # any successful change (no cookie: nothing to look up)
        self.assertLess(r.status_code, 400, r.text)
        self.assertEqual(cache.get_or_set("k", lambda: "x"), "x")


if __name__ == "__main__":
    unittest.main()
