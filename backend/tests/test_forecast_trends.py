"""
Agent 5 v0 weekly trends: week health, 4-week average, direction (pure), and the API on mongomock.

    python -m unittest tests.test_forecast_trends -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone

from app.forecast import trends

TODAY = date(2027, 2, 3)  # a Wednesday; the last full week starts Mon 25 Jan 2027
LAST = trends.week_start(TODAY) - timedelta(days=7)


def runs_for(weeks, cov=100.0, rules="rules-24", skip=()):
    out = []
    for w in range(weeks):
        start = LAST - timedelta(days=7 * w)
        for i in range(7):
            d = start + timedelta(days=i)
            if d not in skip:
                out.append({"day": d, "coverage_pct": cov, "rules_version": rules})
    return out


def snaps(per_week: dict[int, int], family="salesforce"):
    """{weeks back from LAST: new openings}, all on the week's Tuesday."""
    return [{"day": LAST - timedelta(days=7 * w) + timedelta(days=1), "role_family": family, "new_openings": n}
            for w, n in per_week.items()]


class WeekHealth(unittest.TestCase):
    def test_full_week_is_ok(self):
        runs = {r["day"]: r for r in runs_for(1)}
        self.assertTrue(trends.week_health(runs, LAST)["ok"])

    def test_missing_days_low_coverage_and_rules_change_are_marked(self):
        gap = {r["day"]: r for r in runs_for(1, skip={LAST, LAST + timedelta(days=1)})}
        self.assertEqual(trends.week_health(gap, LAST)["note"], "5 of 7 days recorded")
        low = {r["day"]: r for r in runs_for(1, cov=80.0)}
        self.assertIn("coverage down to 80%", trends.week_health(low, LAST)["note"])
        mixed = {r["day"]: r for r in runs_for(2, rules="rules-23")}
        for i in range(3, 7):
            mixed[LAST + timedelta(days=i)]["rules_version"] = "rules-24"
        h = trends.week_health(mixed, LAST)
        self.assertEqual((h["ok"], h["rules_changed"]), (False, True))
        self.assertTrue(trends.week_health(mixed, LAST - timedelta(days=7))["ok"])

    def test_week_start_is_monday(self):
        self.assertEqual(trends.week_start(date(2027, 2, 3)), date(2027, 2, 1))
        self.assertEqual(trends.week_start(date(2027, 2, 1)), date(2027, 2, 1))


class WeeklyTrends(unittest.TestCase):
    def test_not_enough_history(self):
        out = trends.weekly_trends(snaps({0: 5, 1: 4}), runs_for(2), TODAY, weeks=8)
        self.assertFalse(out["enough_history"])
        self.assertEqual(out["note"], "Not enough history yet (14 of 56 days)")
        (fam,) = out["families"]
        self.assertIsNone(fam["direction"])
        self.assertIsNone(fam["weeks"][-1]["avg4"])  # only 2 healthy weeks

    def test_direction_and_average_with_8_healthy_weeks(self):
        data = {w: (10 if w < 4 else 5) for w in range(8)}  # 4 weeks of 10 after 4 weeks of 5
        out = trends.weekly_trends(snaps(data), runs_for(8), TODAY, weeks=8)
        (fam,) = out["families"]
        self.assertEqual(fam["direction"], {"recent": 40, "before": 20, "change_pct": 100.0, "label": "up"})
        self.assertEqual(fam["weeks"][-1]["avg4"], 10.0)
        self.assertEqual(fam["label"], "Salesforce")
        self.assertTrue(out["enough_history"])
        self.assertIsNone(out["note"])

    def test_a_broken_week_is_never_read_as_a_drop(self):
        data = {w: 10 for w in range(8)}
        data[1] = 0  # the fetch was down that week
        runs = runs_for(8, skip={LAST - timedelta(days=7) + timedelta(days=i) for i in range(7)})
        (fam,) = trends.weekly_trends(snaps(data), runs, TODAY, weeks=8)["families"]
        week = fam["weeks"][-2]
        self.assertEqual((week["ok"], week["new_openings"], week["raw_new_openings"]), (False, None, 0))
        self.assertIsNone(fam["direction"])  # no direction across a broken week

    def test_flat_down_and_sorting(self):
        sf = snaps({w: (10 if w < 4 else 10) for w in range(8)})
        sap = snaps({w: (2 if w < 4 else 10) for w in range(8)}, family="sap")
        data = snaps({w: (20 if w < 4 else 10) for w in range(8)}, family="data_engineering")
        out = trends.weekly_trends(sf + sap + data, runs_for(8), TODAY, weeks=8)
        self.assertEqual([(f["role_family"], f["direction"]["label"]) for f in out["families"]],
                         [("data_engineering", "up"), ("salesforce", "flat"), ("sap", "down")])

    def test_running_week_and_tech_other_left_out(self):
        rows = snaps({0: 5}) + [{"day": TODAY, "role_family": "salesforce", "new_openings": 99},
                                {"day": LAST, "role_family": "tech_other", "new_openings": 50}]
        out = trends.weekly_trends(rows, runs_for(1), TODAY, weeks=8)
        (fam,) = out["families"]
        self.assertEqual(fam["weeks"][-1]["raw_new_openings"], 5)
        self.assertEqual(out["weeks"][-1]["week"], LAST.isoformat())

    def test_datetimes_from_mongo_are_read_as_days(self):
        rows = [{"day": datetime(2027, 1, 26, tzinfo=timezone.utc), "role_family": "sap", "new_openings": 3}]
        runs = [{**r, "day": datetime(r["day"].year, r["day"].month, r["day"].day, tzinfo=timezone.utc)} for r in runs_for(1)]
        (fam,) = trends.weekly_trends(rows, runs, TODAY, weeks=8)["families"]
        self.assertEqual(fam["weeks"][-1]["new_openings"], 3)


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Api(MongoTestCase):
    def test_trends_read_only(self):
        from app.demand.store import D
        from app.routes import outlook

        today = datetime.now(timezone.utc).date()
        last = trends.week_start(today) - timedelta(days=7)
        for i in range(7):
            d = D(last + timedelta(days=i))
            self.c1["demand_runs"].insert_one({"_id": d, "day": d, "coverage_pct": 100.0, "rules_version": "rules-24"})
        self.c1["demand_snapshots"].insert_one({"_id": {"day": D(last), "company_key": "acme", "role_family": "sap"},
                                                "day": D(last), "company_key": "acme", "role_family": "sap",
                                                "new_openings": 4})
        before = {c: self.c1[c].count_documents({}) for c in ("demand_runs", "demand_snapshots")}
        out = outlook.outlook_trends(weeks=8)
        (fam,) = out["families"]
        self.assertEqual((fam["role_family"], fam["weeks"][-1]["new_openings"]), ("sap", 4))
        self.assertEqual(out["note"], "Not enough history yet (7 of 56 days)")
        self.assertEqual({c: self.c1[c].count_documents({}) for c in before}, before)


if __name__ == "__main__":
    unittest.main()
