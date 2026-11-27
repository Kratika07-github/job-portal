"""Agent 4 wiring after a fetch: once a day, never breaking the fetch. python -m unittest tests.test_demand_daily -v"""

import importlib.util
import types
import unittest
from unittest import mock

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None
HAS_DEMAND = importlib.util.find_spec("app.demand") is not None


class FakeDB:
    def __init__(self, done_today=False, has_table=True):
        self.done_today, self.has_table = done_today, has_table

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, model, key):
        return object() if self.done_today else None

    def get_bind(self):
        return self


@unittest.skipUnless(HAS_SQLALCHEMY and HAS_DEMAND, "SQLAlchemy / Agent 4 code not installed")
class DemandDaily(unittest.TestCase):
    def call(self, db, run=None, enabled=True):
        from app.ingest import demand_daily

        logs = []
        run = run or mock.Mock(return_value={"record": {"openings": 5}, "signals": 2, "triggers_new": 1,
                                             "prioritized": 0})
        insp = mock.Mock(return_value=types.SimpleNamespace(has_table=lambda name: db.has_table))
        with mock.patch("app.demand.store.run_daily", run), mock.patch("sqlalchemy.inspect", insp):
            out = demand_daily.after_fetch(logs.append, session_factory=lambda: db,
                                           settings=types.SimpleNamespace(demand_daily_enabled=enabled))
        return out, run, logs

    def test_switched_off(self):
        out, run, _ = self.call(FakeDB(), enabled=False)
        self.assertIn("skipped", out)
        run.assert_not_called()

    def test_first_run_of_the_day_works(self):
        out, run, logs = self.call(FakeDB())
        run.assert_called_once()
        self.assertTrue(any("daily run: 5 openings" in m for m in logs))

    def test_later_runs_skip_quietly(self):
        out, run, logs = self.call(FakeDB(done_today=True))
        run.assert_not_called()
        self.assertEqual(logs, [])

    def test_no_tables_yet(self):
        out, run, _ = self.call(FakeDB(has_table=False))
        run.assert_not_called()
        self.assertIn("0052", out["skipped"])

    def test_failure_never_raises(self):
        out, _, logs = self.call(FakeDB(), run=mock.Mock(side_effect=RuntimeError("db down")))
        self.assertIn("error", out)
        self.assertTrue(any("failed" in m for m in logs))


if __name__ == "__main__":
    unittest.main()
