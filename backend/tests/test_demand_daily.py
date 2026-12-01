"""Agent 4 wiring after a fetch: once a day, never breaking the fetch. python -m unittest tests.test_demand_daily -v"""

import importlib.util
import types
import unittest
from unittest import mock

HAS_DEMAND = importlib.util.find_spec("app.demand") is not None


@unittest.skipUnless(HAS_DEMAND, "Agent 4 code not installed")
class DemandDaily(unittest.TestCase):
    def call(self, done_today=False, run=None, enabled=True):
        from app.ingest import demand_daily

        logs = []
        run = run or mock.Mock(return_value={"record": {"openings": 5}, "signals": 2, "triggers_new": 1,
                                             "prioritized": 0})
        done = mock.Mock(return_value={"_id": "today"} if done_today else None)
        with mock.patch("app.demand.store.run_daily", run), mock.patch("app.demand.store.recorded_on", done):
            out = demand_daily.after_fetch(logs.append, settings=types.SimpleNamespace(demand_daily_enabled=enabled))
        return out, run, logs

    def test_switched_off(self):
        out, run, _ = self.call(enabled=False)
        self.assertIn("skipped", out)
        run.assert_not_called()

    def test_first_run_of_the_day_works(self):
        out, run, logs = self.call()
        run.assert_called_once()
        self.assertTrue(any("daily run: 5 openings" in m for m in logs))

    def test_later_runs_skip_quietly(self):
        out, run, logs = self.call(done_today=True)
        run.assert_not_called()
        self.assertEqual(logs, [])

    def test_failure_never_raises(self):
        out, run, logs = self.call(run=mock.Mock(side_effect=RuntimeError("atlas down")))
        self.assertIn("error", out)
        self.assertTrue(any("daily run failed" in m for m in logs))


if __name__ == "__main__":
    unittest.main()
