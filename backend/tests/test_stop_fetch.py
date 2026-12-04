"""Stop button: the running fetch ends after the source being fetched; the rest wait.
python -m pytest -q tests/test_stop_fetch.py"""

import unittest
from unittest import mock

from app.ingest import service


class Stop(unittest.TestCase):
    def test_nothing_running_nothing_to_stop(self):
        self.assertFalse(service.request_stop())
        self.assertFalse(service.is_stopping())

    def test_stop_after_the_current_source(self):
        done = []

        def one(name, opts, log):
            done.append(name)
            if name == "a":
                self.assertTrue(service.request_stop())
                self.assertTrue(service.is_stopping())
            return mock.Mock(status="ok", jobs_fetched=1, jobs_new=1, jobs_updated=0, error=None)

        with mock.patch("app.mongo.guard.fetch_paused", return_value=False), \
                mock.patch.object(service, "_sync_one", side_effect=one), \
                mock.patch.object(service, "CONNECTORS", {"a": 1, "b": 1, "c": 1}), \
                mock.patch("app.mongo.radar.source_access", return_value={}), \
                mock.patch("app.agent_runs.record"), mock.patch.object(service, "_after_steps"), \
                mock.patch("app.notify.targets_snapshot", return_value={}):
            out = service.run_sync(["a", "b", "c"], log=lambda *_: None)
        self.assertEqual(done, ["a"])
        self.assertEqual([r["source"] for r in out], ["a"])
        self.assertFalse(service.is_stopping())  # cleared for the next fetch


if __name__ == "__main__":
    unittest.main()
