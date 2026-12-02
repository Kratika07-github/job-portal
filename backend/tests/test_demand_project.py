"""
Agent 4 project evidence (P) and corroboration (2 Dec): the scoring (pure) and the daily scoring on mongomock with
SEC EDGAR rows in demand_signals.

    python -m unittest tests.test_demand_project -v
"""

import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from app.demand import project
from tests import test_demand_store as base

TODAY = date(2026, 12, 20)


def news(kind, days_ago, family=None, source="sec_edgar"):
    d = TODAY - timedelta(days=days_ago)
    return {"signal_type": kind, "role_family": family, "source": source,
            "observed_on": datetime(d.year, d.month, d.day, tzinfo=timezone.utc),
            "evidence": {"urls": [f"https://www.sec.gov/Archives/{kind}.txt"]}}


class Score(unittest.TestCase):
    def test_no_news_is_zero(self):
        self.assertEqual(project.p_score([], "sap", TODAY)["p"], 0.0)
        self.assertEqual(project.p_score([{"signal_type": "hiring_velocity", "observed_on": None}], "sap", TODAY)["p"], 0.0)

    def test_strength_age_and_company_wide_factor(self):
        self.assertEqual(project.p_score([news("material_agreement", 5)], "sap", TODAY)["p"], 60.0)  # 80 x 0.75
        self.assertEqual(project.p_score([news("material_agreement", 45)], "sap", TODAY)["p"], 45.0)  # x 0.75 age
        self.assertEqual(project.p_score([news("material_agreement", 100)], "sap", TODAY)["p"], 0.0)  # too old
        self.assertEqual(project.p_score([news("migration", 5, family="sap")], "sap", TODAY)["p"], 80.0)  # names the area
        self.assertEqual(project.p_score([news("migration", 5, family="salesforce")], "sap", TODAY)["p"], 0.0)

    def test_several_pieces_combine_but_stay_under_100(self):
        out = project.p_score([news("material_agreement", 5), news("acquisition", 10), news("leadership_change", 20)],
                              "sap", TODAY)
        self.assertEqual(out["p"], round(100 * (1 - 0.4 * 0.55 * 0.7), 1))  # 60, 45, 30 points
        self.assertEqual([s["type"] for s in out["signals"]], ["material_agreement", "acquisition", "leadership_change"])
        many = project.p_score([news("contract_award", i) for i in range(10)], "sap", TODAY)
        self.assertEqual(many["p"], round(100 * (1 - 0.325 * 0.325), 1))  # only two of one kind count
        self.assertEqual(len(many["signals"]), 2)

    def test_corroboration_needs_hiring_and_news(self):
        self.assertTrue(project.corroborated(["hiring_velocity"], 30.0))
        self.assertTrue(project.corroborated(["demand_recurrence"], 5.0))
        self.assertFalse(project.corroborated(["hiring_velocity"], 0.0))
        self.assertFalse(project.corroborated([], 50.0))
        self.assertEqual(project.describe(project.p_score([news("material_agreement", 2)], "sap", TODAY)),
                         f"news: major agreement signed (SEC 8-K, {(TODAY - timedelta(days=2)).isoformat()})")


class Triggers(base.Triggers):
    def add_news(self, key, kind, days_ago):
        from app.mongo import ids

        sid = ids.next_id(self.c1, "demand_signals")
        d = base.T - timedelta(days=days_ago)
        self.c1["demand_signals"].insert_one({
            "_id": sid, "id": sid, "signal_type": kind, "company_key": key, "role_family": None, "source": "sec_edgar",
            "observed_on": self.store.D(d), "evidence": {"urls": ["https://www.sec.gov/Archives/x.txt"]}})

    def test_news_adds_p_and_corroborates_a_hiring_trigger(self):
        self.design_example()
        with mock.patch("app.demand.settings.PRIORITIZED_SCORE", 99.0):  # keep it below prioritized to see the step
            self.score()
            self.assertEqual(self.triggers()[0]["status"], "detected")
            before = self.triggers()[0]["score"]
            self.add_news("acme", "material_agreement", 3)
            self.score()
        t = self.triggers()[0]
        self.assertEqual((t["p"], t["status"], t["corroborated"]), (60.0, "corroborated", True))
        self.assertAlmostEqual(t["score"], before + 18.0, places=1)  # 0.30 x 60
        self.assertIn("news: major agreement signed (SEC 8-K", t["why"])
        self.assertEqual(self.store.trigger_history(t["_id"])[-1]["to_status"], "corroborated")
        [ev] = self.events("signal.correlated")
        self.assertEqual(ev["payload"]["project"][0]["type"], "material_agreement")
        self.score()  # again: no second event, status kept
        self.assertEqual(len(self.events("signal.correlated")), 1)

    def test_corroborated_trigger_can_still_be_prioritized(self):
        self.design_example()
        self.add_news("acme", "material_agreement", 3)
        self.score()
        t = self.triggers()[0]
        self.assertEqual((t["status"], t["corroborated"]), ("prioritized", True))
        self.assertEqual(len(self.events("signal.correlated")), 1)

    def test_news_alone_makes_no_trigger(self):
        self.add_company("lonely", base.T - timedelta(days=80))
        self.add_news("lonely", "material_agreement", 3)
        self.score()
        self.assertEqual(self.triggers(), [])

    def test_score_max_follows_news_switch(self):
        from app.routes import opportunities as api

        with mock.patch("app.demand.edgar.store_enabled", return_value=True):
            self.assertEqual(api._score_max(), 100.0)
        with mock.patch("app.demand.edgar.store_enabled", return_value=False):
            self.assertEqual(api._score_max(), 70.0)


for _name in [n for n in dir(base.Triggers) if n.startswith("test_")]:
    setattr(Triggers, _name, None)  # only the tests above


if __name__ == "__main__":
    unittest.main()
