"""Read-only Agent 2 reports: unknown skills and unparsed money (pure parts, no database).

    python -m unittest tests.test_intel_reports -v
"""

import unittest

from app.intel.reports import is_big_money, money_shape, money_snippets, unknown_skill_terms


class UnknownSkills(unittest.TestCase):
    def test_new_tool_found_known_and_common_words_skipped(self):
        tech = [f"We use Dagster and Python. Strong communication skills. Job {i}." for i in range(10)]
        other = [f"Strong communication skills for our store team. Job {i}." for i in range(10)]
        rows = unknown_skill_terms(tech, other, known={"python"}, min_docs=5)
        terms = [r["term"] for r in rows]
        self.assertIn("Dagster", terms)
        self.assertNotIn("Python", terms)          # in the ontology
        self.assertNotIn("communication", terms)  # as common outside tech
        self.assertNotIn("Job", terms)

    def test_rare_terms_and_generic_words_skipped(self):
        tech = ["Kubeflow once. scalable microservices backend"] + ["scalable backend developer"] * 9
        rows = unknown_skill_terms(tech, ["cashier"] * 10, known=set(), min_docs=5)
        terms = {r["term"].lower() for r in rows}
        self.assertNotIn("kubeflow", terms)  # 1 JD only
        self.assertNotIn("scalable", terms)  # generic
        self.assertNotIn("backend", terms)

    def test_dotted_and_plus_names_kept_whole(self):
        tech = ["Next.js, C++ and S/4HANA work"] * 6
        terms = {r["term"] for r in unknown_skill_terms(tech, ["shop"] * 6, known=set(), min_docs=5)}
        self.assertIn("Next.js", terms)
        self.assertIn("C++", terms)

    def test_one_company_template_is_not_a_skill(self):
        tech = [("Miratech", "We are famous and unstoppable. Kotlin.")] * 30 + \
               [(f"Co{i}", "Kotlin and Dagster") for i in range(5)] * 3
        other = [("Shop", "cashier and store team")] * 10
        rows = unknown_skill_terms(tech, other, known=set(), min_docs=5, min_companies=4)
        terms = {r["term"] for r in rows}
        self.assertIn("Dagster", terms)
        self.assertNotIn("famous", terms)       # 30 JDs but one company
        self.assertNotIn("unstoppable", terms)
        self.assertEqual(next(r for r in rows if r["term"] == "Kotlin")["companies"], 6)

    def test_real_ontology_loads(self):
        rows = unknown_skill_terms(["Salesforce Apex"] * 6, ["shop"] * 6, min_docs=5)
        self.assertNotIn("salesforce", {r["term"].lower() for r in rows})


class UnparsedMoney(unittest.TestCase):
    def test_snippets_one_per_line(self):
        text = "Pay: 12 LPA - 15 LPA\nBenefits\nUp to ₹ 9,00,000 per annum and ₹ 1,000 bonus"
        snips = money_snippets(text)
        self.assertEqual(len(snips), 2)
        self.assertIn("LPA", snips[0])

    def test_shapes_group_numbers(self):
        self.assertEqual(money_shape("₹ 9,00,000"), money_shape("₹ 12,50,000"))
        self.assertEqual(money_shape("CAD 80,000"), money_shape("CAD 95,500"))
        self.assertNotEqual(money_shape("12 LPA"), money_shape("$12/hr"))

    def test_shape_keeps_the_unit(self):
        self.assertEqual(money_shape("$45", "/hr on W2"), money_shape("$60", "/hr on W2"))
        self.assertNotEqual(money_shape("$45", " per hour"), money_shape("$45", " annually"))

    def test_funding_is_not_pay(self):
        self.assertTrue(is_big_money("M in Series B funding"))
        self.assertTrue(is_big_money(" billion in revenue"))
        self.assertFalse(is_big_money("/hr"))
        self.assertFalse(is_big_money(" per month"))

    def test_no_money_no_snippet(self):
        self.assertEqual(money_snippets("5 years of Java. Team of 12 engineers."), [])


if __name__ == "__main__":
    unittest.main()
