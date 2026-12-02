"""Agent 5 v1 forecast (app/forecast/forecast.py): method, backtest, the live gate, weekly save + bell.
python -m pytest -q tests/test_forecast_v1.py"""

import unittest
from datetime import date, timedelta
from unittest import mock

from app.forecast import forecast as fc
from app.forecast import trends
from tests.test_forecast_trends import LAST, TODAY, runs_for, snaps
from tests.test_mongo_radar import MongoTestCase


def history(weeks: int, per_week=10, family="salesforce", skip=()):
    """trends.weekly_trends output with `weeks` complete weeks of `per_week` openings (HISTORY_WEEKS window)."""
    return trends.weekly_trends(snaps({w: per_week for w in range(weeks)}, family), runs_for(weeks, skip=skip),
                                TODAY, fc.HISTORY_WEEKS)


class Method(unittest.TestCase):
    def test_needs_eight_complete_weeks(self):
        self.assertIsNone(fc.predict([10] * 7))
        self.assertIsNone(fc.predict([10] * 7 + [None]))
        p = fc.predict([10] * 8)
        self.assertEqual((p["total"], p["low"], p["high"], p["weekly"]), (40.0, 40.0, 40.0, 10.0))

    def test_growth_is_damped_and_capped(self):
        p = fc.predict([5, 5, 5, 5, 10, 10, 10, 10])  # doubled: ratio 41/21 capped to 1.5, halved -> 1.25
        self.assertEqual((p["last4"], p["prev4"], p["trend"], p["total"]), (40, 20, 1.25, 50.0))
        self.assertLess(p["low"], 50.0)
        self.assertGreater(p["high"], 50.0)

    def test_backtest_points_and_score(self):
        pts = fc.backtest([10] * 12)  # one point: 8 before, 4 after
        self.assertEqual(len(pts), 1)
        self.assertEqual((pts[0]["actual"], pts[0]["forecast"], pts[0]["plain"], pts[0]["inside"]), (40, 40.0, 40, True))
        self.assertEqual(fc.backtest([10] * 11 + [None]), [])  # an incomplete week after the cut
        s = fc.score(pts)
        self.assertEqual((s["points"], s["mae_forecast"], s["mae_plain"], s["inside_pct"]), (1, 0.0, 0, 100.0))


class Gate(unittest.TestCase):
    def test_states(self):
        good = {"points": 12, "mae_forecast": 3.0, "mae_plain": 4.0}
        self.assertEqual(fc.state(5, good)[0], "collecting")
        self.assertIn("5 of 12", fc.state(5, good)[1])
        self.assertEqual(fc.state(12, {**good, "points": 3})[0], "held_back")
        self.assertEqual(fc.state(12, {**good, "mae_forecast": 5.0})[0], "held_back")
        self.assertEqual(fc.state(12, good), ("live", None))

    def test_build_collecting_with_little_history(self):
        doc = fc.build_from(history(5), TODAY)
        self.assertEqual((doc["status"], doc["ready_weeks"], doc["families"]), ("collecting", 5, []))

    def test_build_live_with_enough_history(self):
        doc = fc.build_from(history(22), TODAY)
        self.assertEqual(doc["status"], "live")
        self.assertGreaterEqual(doc["backtest"]["points"], fc.MIN_BACKTEST_POINTS)
        (f,) = doc["families"]
        self.assertEqual((f["role_family"], f["total"]), ("salesforce", 40.0))
        week = trends.week_start(TODAY)
        self.assertEqual(doc["covers"], [(week + timedelta(days=7 * i)).isoformat() for i in range(4)])

    def test_an_incomplete_last_week_stops_the_run(self):
        gap = {LAST + timedelta(days=i) for i in range(3)}  # the last full week has only 4 recorded days
        doc = fc.build_from(history(22, skip=gap), TODAY)
        self.assertEqual((doc["status"], doc["ready_weeks"]), ("collecting", 0))

    def test_public_hides_numbers_until_live(self):
        held = {"status": "held_back", "note": "x", "week": "2027-02-01", "families": [{"total": 1}]}
        self.assertEqual(fc.public(held)["families"], [])
        self.assertEqual(fc.public(None)["status"], "collecting")


class WeeklyRun(MongoTestCase):
    def run_week(self, weeks, today=TODAY):
        with mock.patch.object(fc, "_read_trends", return_value=history(weeks)):
            return fc.run_weekly(today, log=self.log)

    def test_saved_once_a_week_and_bell_when_it_goes_live(self):
        first = self.run_week(5)
        self.assertEqual(first["status"], "collecting")
        self.assertEqual(self.c1["notifications"].count_documents({"kind": "agent5.forecast"}), 0)
        again = self.run_week(22)  # same week: nothing new
        self.assertEqual(again["status"], "collecting")
        self.assertEqual(self.c1["forecasts"].count_documents({}), 1)
        nxt = self.run_week(22, today=TODAY + timedelta(days=7))
        self.assertEqual(nxt["status"], "live")
        self.assertEqual(self.c1["forecasts"].count_documents({}), 2)
        self.assertEqual(self.c1["notifications"].count_documents({"kind": "agent5.forecast"}), 1)
        self.assertEqual(fc.latest()["week"], nxt["week"])

    def test_run_if_due_respects_the_switch(self):
        from types import SimpleNamespace

        with mock.patch("app.config.get_settings", return_value=SimpleNamespace(forecast_enabled=False)):
            self.assertFalse(fc.run_if_due(log=self.log))
        self.assertEqual(self.c1["forecasts"].count_documents({}), 0)


if __name__ == "__main__":
    unittest.main()
