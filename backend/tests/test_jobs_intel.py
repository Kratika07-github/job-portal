"""K3: Agent 2 labels and insights for the Jobs page (pure helpers). python -m unittest tests.test_jobs_intel -v"""

import types
import unittest

from app.jobs_intel import insights_from, labelled, rate_text, split, tags_from

DATA = {
    "seniority": {"value": "senior", "evidence": "Senior ServiceNow ITOM Developer"},
    "work_model": {"value": "remote", "evidence": "Remote (US only)."},
    "engagement": {"value": "contract", "evidence": "6 month contract, C2C ok."},
    "experience_years": {"value": {"min": 7, "max": None}, "evidence": "7+ years"},
    "duration": {"value": {"value": 6, "unit": "month"}, "evidence": "6 month contract"},
    "skills": {"mandatory": [{"id": "sn_itom", "label": "ServiceNow ITOM"}],
               "preferred": [{"id": "sn_discovery", "label": "ServiceNow Discovery"}]},
    "certifications": [{"id": "x", "label": "ServiceNow CIS-Discovery", "level": "preferred"}],
    "restrictions": {"work_authorization": {"value": True, "evidence": "Must be authorized to work in the US."},
                     "w2_only": {"value": False, "evidence": "ignored"}},
    "contracting_open": {"c2c_accepted": {"value": True, "evidence": "C2C ok."}},
    "commercial": {"value": {"min": 70.0, "max": 80.0, "currency": "USD", "period": "hour"}, "evidence": "$70-$80/hr"},
    "eligible_countries": [{"value": "only:US", "evidence": "(US only)"}],
}


def rec(**kw):
    base = dict(job_id=1, role_family="servicenow", is_tech=True, seniority="senior", work_model="remote",
                engagement="contract", positions_explicit=3, has_restriction=True, cluster_key="acme|sn",
                rules_version="rules-22", data=DATA)
    base.update(kw)
    return types.SimpleNamespace(**base)


class Rate(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(rate_text(DATA["commercial"]), "$70–80/hr")
        self.assertEqual(rate_text({"value": {"min": 2500000, "max": 2800000, "currency": "INR", "period": "year"}}),
                         "₹25–28L/yr")
        self.assertEqual(rate_text({"value": {"min": 120000, "max": 150000, "currency": "CAD", "period": "year"}}),
                         "C$120–150k/yr")
        self.assertEqual(rate_text({"value": {"min": 55500, "max": None, "currency": "EUR", "period": "year"}}),
                         "€55.5k/yr")
        self.assertEqual(rate_text({"value": {"min": 40, "max": 40, "currency": "CHF", "period": "hour"}}), "CHF 40/hr")

    def test_no_rate(self):
        self.assertIsNone(rate_text(None))
        self.assertIsNone(rate_text({"value": None}))


class Labels(unittest.TestCase):
    def test_false_values_dropped_and_labels_used(self):
        rows = labelled(DATA["restrictions"], {"work_authorization": "Work authorization required"})
        self.assertEqual([r["label"] for r in rows], ["Work authorization required"])
        self.assertEqual(rows[0]["evidence"], "Must be authorized to work in the US.")

    def test_unknown_key_gets_a_readable_label(self):
        self.assertEqual(labelled({"new_rule": {"value": True}}, {})[0]["label"], "New rule")

    def test_split(self):
        self.assertEqual(split(" sap, salesforce ,,"), ["sap", "salesforce"])


class Cards(unittest.TestCase):
    def test_tags(self):
        t = tags_from(rec(), duplicates=2)
        self.assertEqual((t["role_family"], t["rate"], t["duplicates"], t["restricted"]), ("servicenow", "$70–80/hr", 2, True))

    def test_insights(self):
        dup = [{"id": 9, "source": "lever", "title": "x", "company": "Acme", "url": "https://x"}]
        i = insights_from(rec(), dup)
        self.assertEqual(i["experience_min"], 7)
        self.assertEqual(i["duration"], "6 months")
        self.assertEqual(i["skills_mandatory"], ["ServiceNow ITOM"])
        self.assertEqual(i["skills_preferred"], ["ServiceNow Discovery"])
        self.assertEqual(i["certifications"], ["ServiceNow CIS-Discovery"])
        self.assertEqual([r["label"] for r in i["open_to"]], ["C2C accepted"])
        self.assertEqual(i["countries"], ["only US"])
        self.assertEqual(i["work_model_evidence"], "Remote (US only).")
        self.assertEqual(i["duplicates"], dup)

    def test_empty_data_is_safe(self):
        i = insights_from(rec(data={}), [])
        self.assertEqual((i["rate"], i["skills_mandatory"], i["restrictions"]), (None, [], []))


if __name__ == "__main__":
    unittest.main()
