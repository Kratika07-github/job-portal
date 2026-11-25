"""
Agent 2 dedup tests (no database):

    cd backend
    python -m unittest tests.test_intel_dedup -v
"""

import unittest

from app.intel.dedup import KEY_MAX, Item, cluster, location_key, normalize_title, opening_counts
from app.intel.rules import JobInput, extract


def keys_for(*titles, company="Acme Inc", reqs=None, location="Austin, TX", country="United States"):
    items = [Item(i, company, t, (reqs or {}).get(i), location_raw=location, country=country) for i, t in enumerate(titles)]
    return items, cluster(items)


class NormalizeTests(unittest.TestCase):
    def test_abbreviations_location_and_mode(self):
        self.assertEqual(normalize_title("Sr. Java Dev - Austin, TX (Remote)"), "senior java developer")
        self.assertEqual(normalize_title("Senior Java Developer | Remote"), "senior java developer")
        self.assertEqual(normalize_title("Front-End Engineer II [Contract]"), "frontend engineer ii")
        self.assertEqual(normalize_title("Software Engineer 2"), "software engineer ii")

    def test_keeps_non_location_suffix(self):
        self.assertEqual(normalize_title("Software Engineer - Payments"), "software engineer payments")


class ClusterTests(unittest.TestCase):
    def test_same_opening_different_writing(self):
        _, keys = keys_for("Sr. Java Dev", "Senior Java Developer", "Senior Java Developer (Remote) - Austin, TX")
        self.assertEqual(len(set(keys.values())), 1)

    def test_fuzzy_small_differences(self):
        _, keys = keys_for("Senior Salesforce Developer (Apex/LWC)", "Senior Salesforce Developers", "Senior Salesforce Developer")
        self.assertEqual(len(set(keys.values())), 1)

    def test_seniority_kept_apart(self):
        _, keys = keys_for("Senior Java Developer", "Java Developer", "Junior Java Developer", "Lead Java Developer")
        self.assertEqual(len(set(keys.values())), 4)

    def test_different_roles_kept_apart(self):
        _, keys = keys_for("Java Developer", "Python Developer", "Data Engineer", "QA Engineer")
        self.assertEqual(len(set(keys.values())), 4)

    def test_different_companies_never_merge(self):
        items = [Item(1, "Acme", "Java Developer"), Item(2, "Globex", "Java Developer")]
        keys = cluster(items)
        self.assertNotEqual(keys[1], keys[2])

    def test_company_suffixes(self):
        items = [Item(1, "Acme Inc.", "Java Developer", location_raw="Austin, TX"), Item(2, "ACME, LLC", "Java Developer", location_raw="Austin, TX")]
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])

    def test_requisition_id_wins(self):
        _, keys = keys_for("ServiceNow Developer", "Platform Engineer, ServiceNow", reqs={0: "R-12345", 1: "r-12345"})
        self.assertEqual(keys[0], keys[1])

    def test_missing_company_or_title_not_merged(self):
        keys = cluster([Item(1, None, "Java Developer"), Item(2, "Acme", None)])
        self.assertIsNone(keys[1])
        self.assertIsNone(keys[2])


class SkillGuardTests(unittest.TestCase):
    def test_generic_title_split_by_skills(self):
        noida = {"location_raw": "Noida, UP", "country": "India"}
        items = [Item(1, "HCLTech", "Senior Technical Lead", skills=("java", "spring", "microservices"), **noida),
                 Item(2, "HCLTech", "Senior Technical Lead", skills=("java", "spring"), **noida),
                 Item(3, "HCLTech", "Senior Technical Lead", skills=("sap_abap", "sap_s4hana"), **noida),
                 Item(4, "HCLTech", "Senior Technical Lead", skills=("aws", "terraform", "kubernetes"), **noida),
                 Item(5, "HCLTech", "Senior Technical Lead", **noida)]  # no skills known
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])  # same stack
        self.assertEqual(len({keys[1], keys[3], keys[4], keys[5]}), 4)
        self.assertIn("[", keys[1])  # generic title: key carries the skills
        self.assertIn("#5", keys[5])  # no skills: its own opening

    def test_generic_without_skills_never_merges(self):
        keys = cluster([Item(1, "HCLTech", "Technical Lead"), Item(2, "HCLTech", "Technical Lead")])
        self.assertNotEqual(keys[1], keys[2])

    def test_specific_title_split_when_platforms_differ(self):
        here = {"location_raw": "Austin, TX"}
        items = [Item(1, "Acme", "Integration Developer", skills=("mulesoft", "salesforce"), **here),
                 Item(2, "Acme", "Integration Developer", skills=("sap_cpi", "sap_btp"), **here),
                 Item(3, "Acme", "Integration Developer", skills=("mulesoft",), **here),
                 Item(4, "Acme", "Integration Developer", **here)]  # unknown skills still join the title group
        keys = cluster(items)
        self.assertEqual(keys[1], keys[3])
        self.assertNotEqual(keys[1], keys[2])
        self.assertIn(keys[4], (keys[1], keys[2]))

    def test_requisition_still_wins_for_generic(self):
        keys = cluster([Item(1, "HCLTech", "Technical Lead", requisition_id="R-1"),
                        Item(2, "HCLTech", "Technical Lead", requisition_id="R-1")])
        self.assertEqual(keys[1], keys[2])


SIM_A = "a1b2c3d4e5f60718"
SIM_B = "a1b2c3d4e5f60719"  # 1 bit apart: near-identical JD text
SIM_X = "5e4d3c2b1a0f9e8d"  # unrelated text


class LocationTests(unittest.TestCase):
    def test_location_key(self):
        self.assertEqual(location_key("Austin, TX", None, "United States"), "austin|united states")
        self.assertEqual(location_key("Remote - US", None, "United States"), "remote:united states")
        self.assertEqual(location_key(None, "Java Developer - Dallas, TX", None), "dallas|tx")
        self.assertEqual(location_key("United States", None, "United States"), "country:united states")
        self.assertIsNone(location_key("Multiple Locations", None, "Multiple"))
        self.assertIsNone(location_key(None, "Java Developer", None))

    def test_fourteen_clinics_are_fourteen_openings(self):
        cities = ["Austin, TX", "Dallas, TX", "Houston, TX", "Denver, CO", "Phoenix, AZ", "Miami, FL", "Atlanta, GA",
                  "Seattle, WA", "Boston, MA", "Chicago, IL", "Portland, OR", "Nashville, TN", "Tampa, FL", "Reno, NV"]
        items = [Item(i, "Veterinary Emergency Group", "Veterinary Technician", location_raw=c, text_simhash=SIM_A)
                 for i, c in enumerate(cities)]  # same template JD everywhere
        self.assertEqual(len(set(cluster(items).values())), 14)

    def test_same_city_reposts_merge(self):
        items = [Item(1, "VEG", "Veterinary Technician", location_raw="Austin, TX"),
                 Item(2, "VEG", "Veterinary Technician - Austin, TX")]
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])
        self.assertTrue(keys[1].endswith("|austin|tx"))

    def test_requisition_spans_cities(self):
        items = [Item(1, "Acme", "Java Developer", requisition_id="R-77", location_raw="Austin, TX"),
                 Item(2, "Acme", "Java Developer", requisition_id="R-77", location_raw="Dallas, TX")]
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])
        self.assertTrue(keys[1].endswith("|multi"))
        self.assertEqual(opening_counts(items, keys)[keys[1]]["location_count"], 2)

    def test_both_remote_merge(self):
        items = [Item(1, "Acme", "Java Developer", location_raw="Remote - US", country="United States"),
                 Item(2, "Acme", "Java Developer", location_raw="Remote", country=None)]
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])

    def test_multi_location_with_same_text_merges(self):
        base = {"text_simhash": SIM_A, "multi_location": True}
        items = [Item(1, "Acme", "Java Developer", location_raw="Austin, TX", **base),
                 Item(2, "Acme", "Java Developer", location_raw="Dallas, TX", text_simhash=SIM_B, multi_location=True),
                 Item(3, "Acme", "Java Developer", location_raw="Denver, CO", text_simhash=SIM_X, multi_location=True)]
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])  # says multiple locations + near-identical text
        self.assertNotEqual(keys[1], keys[3])  # different text

    def test_unknown_location_needs_same_text(self):
        items = [Item(1, "Acme", "Java Developer", location_raw="Austin, TX", text_simhash=SIM_A),
                 Item(2, "Acme", "Java Developer", text_simhash=SIM_B),
                 Item(3, "Acme", "Java Developer", text_simhash=SIM_X)]
        keys = cluster(items)
        self.assertEqual(keys[1], keys[2])
        self.assertNotEqual(keys[1], keys[3])

    def test_key_never_longer_than_300(self):
        long_title = "Senior Principal " + "Very Long Specialised Title Words " * 20
        items = [Item(1, "A" * 200, long_title, location_raw="Some Very Long City Name, " + "X" * 100)]
        key = cluster(items)[1]
        self.assertLessEqual(len(key), KEY_MAX)


class CountTests(unittest.TestCase):
    def test_posting_vs_opening_count(self):
        items = [Item(1, "Acme", "Java Developer", positions=3, location_raw="Austin, TX"), Item(2, "Acme", "Java Developer - Austin, TX"),
                 Item(3, "Acme", "Data Engineer", location_raw="Austin, TX")]
        counts = opening_counts(items, cluster(items))
        java = next(c for k, c in counts.items() if "|java developer|" in k)
        data = next(c for k, c in counts.items() if "|data engineer|" in k)
        self.assertEqual(java["posting_count"], 2)
        self.assertEqual(java["resource_opening_count"], 3)
        self.assertEqual(data["posting_count"], 1)
        self.assertIsNone(data["resource_opening_count"])  # unknown, not 1
        self.assertEqual(data["planning_estimate"], 1)


class RequisitionTests(unittest.TestCase):
    def test_requisition_found(self):
        obj = extract(JobInput(title="Developer", description="Job ID: R-0045123\nBuild things."))
        self.assertEqual(obj["requisition_id"]["value"], "R-0045123")

    def test_no_digits_no_requisition(self):
        obj = extract(JobInput(title="Developer", description="Job code: senior"))
        self.assertIsNone(obj["requisition_id"]["value"])


if __name__ == "__main__":
    unittest.main()
