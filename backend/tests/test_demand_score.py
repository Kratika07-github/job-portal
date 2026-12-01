"""
Agent 4 velocity and score (pure) + the project-to-skills table.

    python -m unittest tests.test_demand_score -v
"""

import unittest

from app.demand import projects, score, settings


class Velocity(unittest.TestCase):
    def test_design_example(self):
        self.assertAlmostEqual(score.velocity(9, 4), 5.71, places=2)  # (9/14 + 0.05) / (4/56 + 0.05)

    def test_no_change_is_about_one(self):
        self.assertAlmostEqual(score.velocity(4, 16), 1.0, places=6)  # the same rate in both windows

    def test_smoothing_keeps_small_numbers_calm(self):
        self.assertLess(score.velocity(3, 0), 6.0)
        self.assertGreater(score.velocity(3, 0), score.velocity(3, 4))

    def test_fires(self):
        for recent, baseline, history, fires, low in [
            (2, 0, 60, False, False),   # under the minimum sample
            (3, 1, 60, True, False),    # V = 3.0
            (9, 4, 60, True, False),    # the design example
            (6, 20, 60, False, False),  # V under 2: steady hiring, not acceleration
            (4, 0, 10, False, True),    # low history: needs a burst of 5
            (5, 0, 10, True, True),
        ]:
            ev = score.evaluate(recent, baseline, history)
            self.assertEqual((ev["fires"], ev["low_history"]), (fires, low), (recent, baseline, history))

    def test_baseline_uses_the_days_it_covers(self):
        self.assertAlmostEqual(score.velocity(9, 4, 56), score.velocity(9, 4), places=9)
        self.assertAlmostEqual(score.velocity(4, 4, 14), 1.0, places=6)  # 2 weeks vs 2 weeks, same pace
        self.assertGreater(score.velocity(4, 4, 56), 2.0)  # the old bug: 2 weeks of baseline spread over 56 days
        self.assertEqual(score.velocity(9, 4, 500), score.velocity(9, 4, 56))  # capped at BASELINE_DAYS

    def test_short_baseline_is_low_history(self):
        self.assertTrue(score.evaluate(5, 0, 60, settings.MIN_BASELINE_DAYS - 1)["low_history"])
        self.assertFalse(score.evaluate(5, 0, 60, settings.MIN_BASELINE_DAYS)["low_history"])

    def test_history_boundary(self):
        self.assertTrue(score.evaluate(3, 0, settings.MIN_HISTORY_DAYS - 1)["low_history"])
        self.assertFalse(score.evaluate(3, 0, settings.MIN_HISTORY_DAYS)["low_history"])


class Score(unittest.TestCase):
    def test_design_example(self):
        """ABC Digital, salesforce: R 9, B 4; 2 Eligible, 5 Unconfirmed, 2 Restricted; own Greenhouse, newest 1 day."""
        h = score.h_score(score.velocity(9, 4), 9, low_history=False)
        f = score.f_score(9, {"Eligible": 2, "Unconfirmed": 5, "Restricted": 2})
        c = score.c_score(score.credibility({"greenhouse"}), score.freshness(1))
        self.assertEqual((h, f, c), (78.0, 44.4, 100.0))
        self.assertEqual(score.total(h, f, c), 36.2)
        self.assertGreaterEqual(score.total(h, f, c), settings.PRIORITIZED_SCORE)

    def test_v1_maximum_is_50(self):
        self.assertEqual(score.total(100, 100, 100), 50.0)  # P = R = 0

    def test_h(self):
        self.assertEqual(score.h_score(1.0, 0, False), 0.0)
        self.assertEqual(score.h_score(4.0, 20, False), 100.0)
        self.assertEqual(score.h_score(9.0, 9, True), 18.0)  # low history: volume only

    def test_f_unknown_is_never_yes(self):
        self.assertEqual(score.f_score(4, {}), 40.0)  # nothing classified yet = Unconfirmed level
        self.assertEqual(score.f_score(4, {"Eligible": 4}), 100.0)
        self.assertEqual(score.f_score(4, {"Restricted": 4}), 0.0)
        self.assertEqual(score.f_score(0, {}), 0.0)

    def test_c(self):
        self.assertEqual(score.credibility({"remoteok", "himalayas"}), settings.CREDIBILITY_BOARD)
        self.assertEqual(score.credibility({"remoteok", "lever"}), settings.CREDIBILITY_OWN)
        self.assertEqual(score.credibility(set()), settings.CREDIBILITY_BOARD)
        self.assertEqual([score.freshness(d) for d in (0, 2, 3, 7, 8, 14, 15)], [100, 100, 80, 80, 60, 60, 30])

    def test_excluded(self):
        self.assertEqual(score.excluded_reason(9, 9), "9 of 9 recent openings Restricted")
        self.assertIsNone(score.excluded_reason(9, 8))  # 89%
        self.assertIsNone(score.excluded_reason(0, 0))

    def test_why_and_next_action(self):
        m = {"velocity": 5.71, "low_history": False}
        line = score.why("salesforce", 9, 4, m, {"Eligible": 2, "Unconfirmed": 5}, "own")
        self.assertIn("9 new Salesforce openings in 14 days vs 4", line)
        self.assertIn("2 Eligible, 5 Unconfirmed", line)
        low = score.why("sap", 5, 0, {"velocity": 3.0, "low_history": True}, {}, "own")
        self.assertIn("Hiring volume, not acceleration", low)
        self.assertIn("first ~4 weeks", low)
        self.assertIn("demand of its clients", score.why("sap", 5, 0, m, {}, "client_demand"))
        self.assertIn("which client", score.next_action("Brightline", "sap", "client_demand"))
        self.assertIn("offshore subcontract", score.next_action("Acme", "sap", "own"))


class Excluded(unittest.TestCase):
    def test_aggregators_and_tech_other(self):
        self.assertTrue(score.excluded_from_triggers("jobgether", "software_engineering"))
        self.assertTrue(score.excluded_from_triggers("cfo insights", "data_science_ai"))
        self.assertTrue(score.excluded_from_triggers("hrtechx", "data_science_ai"))
        self.assertTrue(score.excluded_from_triggers("wipro", "tech_other"))
        self.assertFalse(score.excluded_from_triggers("wipro", "it_support_infra"))

    def test_names_match_after_normalizing(self):
        from app.intel.dedup import normalize_company
        self.assertTrue(score.excluded_from_triggers(normalize_company("Jobgether Inc."), "qa_testing"))


class ProjectTable(unittest.TestCase):
    def test_every_skill_is_in_the_ontology(self):
        from app.intel.ontology import BY_ID
        for p in projects.PROJECTS:
            for skill in p["skills"]:
                self.assertIn(skill, BY_ID, (p["project"], skill))

    def test_every_family_is_a_tech_family(self):
        from app.intel.rules import TECH_FAMILIES
        for p in projects.PROJECTS:
            for fam in p["families"]:
                self.assertIn(fam, TECH_FAMILIES, (p["project"], fam))
        for fam in projects.FAMILY_LABELS:
            self.assertIn(fam, TECH_FAMILIES, fam)

    def test_for_family(self):
        self.assertEqual([p["project"] for p in projects.for_family("sap")], ["SAP S/4HANA migration"])
        self.assertEqual(projects.for_family("devops_cloud"), [])
        self.assertEqual(projects.label("microsoft_dynamics_power"), "Dynamics / Power Platform")


if __name__ == "__main__":
    unittest.main()
