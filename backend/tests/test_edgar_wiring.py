"""EDGAR daily wiring (service._edgar_daily): nothing while the flag is off; once a UTC day after Agent 4's record.
No network, no database."""

import unittest
from types import SimpleNamespace
from unittest import mock


class EdgarDaily(unittest.TestCase):
    def setUp(self):
        from app.ingest import service

        self.service = service
        p = mock.patch.dict(service._edgar_state, {"day": None})
        p.start()
        self.addCleanup(p.stop)

    def call(self, enabled=True, recorded=True):
        from app.demand import edgar

        with mock.patch.object(edgar, "store_enabled", return_value=enabled), \
             mock.patch.object(edgar, "run_daily", return_value={"filings": 0}) as run, \
             mock.patch("app.demand.store.recorded_on", return_value={"day": 1} if recorded else None):
            self.service._edgar_daily(lambda *_: None)
            return run.call_count

    def test_off_does_nothing(self):
        self.assertEqual(self.call(enabled=False), 0)

    def test_waits_for_agent4_record(self):
        self.assertEqual(self.call(recorded=False), 0)

    def test_once_a_day(self):
        self.assertEqual(self.call(), 1)
        self.assertEqual(self.call(), 0)  # same day, same process

    def test_flag_from_settings(self):
        from app.demand import edgar

        with mock.patch.dict("os.environ", {}, clear=False):
            import os

            os.environ.pop(edgar.STORE_FLAG, None)
            os.environ.pop("SEC_USER_AGENT", None)
            with mock.patch("app.config.get_settings",
                            return_value=SimpleNamespace(edgar_store_enabled=True, sec_user_agent="Ziventra X x@y.com")):
                self.assertTrue(edgar.store_enabled())
                self.assertEqual(edgar.user_agent(), "Ziventra X x@y.com")
            with mock.patch("app.config.get_settings",
                            return_value=SimpleNamespace(edgar_store_enabled=False, sec_user_agent=None)):
                self.assertFalse(edgar.store_enabled())


if __name__ == "__main__":
    unittest.main()
