"""
Agent 2 unit tests: the output contract (no database).

    python -m unittest tests.test_intel_contract -v

What is checked, for a set of realistic and odd job posts:
  - every output has the same keys, and the keys Agent 3 reads never change name
  - values only come from the allowed lists (role families, work models, engagements, restriction keys ...)
  - every value has a source; every "rule" value has a quote, and the quote is really in the title / JD / location
  - unknown stays empty: a post that says nothing gives no work model, engagement or restriction
  - the same input always gives the same output, odd input never raises, and one job takes a few milliseconds
  - lifecycle transitions and dedup keys (length, uniqueness, same result twice)
"""

import random
import time
import unittest

from app.intel import dedup, lifecycle
from app.intel.clean import clean_text
from app.intel.rules import OPENNESS, RESTRICTIONS, RULES_VERSION, TECH_FAMILIES, JobInput, extract

# ---------------------------------------------------------------- the contract

TOP_KEYS = {"rules_version", "description_chars", "skills", "certifications", "role_family", "is_tech", "platforms",
            "specializations", "seniority", "experience_years", "seniority_from_years", "skill_experience", "work_model",
            "eligible_countries", "engagement", "restrictions", "contracting_open", "commercial", "duration", "start",
            "published_at", "requisition_id", "multi_location", "text_simhash", "positions_explicit", "positions_hint"}
AGENT3_KEYS = {"restrictions", "contracting_open", "eligible_countries", "engagement", "work_model", "commercial"}
RESTRICTION_KEYS = {"us_citizenship", "green_card_or_citizen", "work_authorization", "no_sponsorship", "security_clearance",
                    "w2_only", "no_c2c", "no_agencies", "local_only", "onsite_required"}
OPENNESS_KEYS = {"c2c_accepted", "vendors_welcome", "india_mentioned"}
ROLE_FAMILIES = TECH_FAMILIES | {"business_analysis", "project_delivery", "product_design", "non_tech", "other_engineering"}
WORK_MODELS = {"remote", "hybrid", "onsite"}
ENGAGEMENTS = {"permanent", "contract", "contract_to_hire", "freelance", "part_time", "internship"}
SENIORITIES = {"intern", "junior", "mid", "senior", "lead", "principal", "manager", "director", "executive"}
SOURCES = {"api", "rule", "derived", None}
VALUE_FIELDS = ("role_family", "seniority", "experience_years", "seniority_from_years", "work_model", "engagement",
                "commercial", "duration", "start", "published_at", "requisition_id", "multi_location", "positions_explicit")

# Realistic posts (shortened) plus odd ones. Each is (JobInput, expected values that must hold).
POSTS = [
    (JobInput(title="Senior ServiceNow Developer", company="Acme",
              description="Remote (US). 6 month contract, C2C ok. Must be a US citizen. 5+ years ServiceNow ITSM, CMDB. "
                          "Job ID: R-123."),
     {"role_family": "servicenow", "work_model": "remote", "engagement": "contract", "restriction": "us_citizenship"}),
    (JobInput(title="Java Developer", company="Globex", location_raw="Austin, TX (Hybrid)",
              description="Hybrid, 3 days a week in the Austin office. Full-time, permanent. Java, Spring Boot, SQL."),
     {"role_family": "software_engineering", "work_model": "hybrid", "engagement": "permanent"}),
    (JobInput(title="Registered Nurse", company="Clinic", description="Full-time. Day shift, on-site. Active RN license."),
     {"is_tech": False, "work_model": "onsite", "engagement": "permanent"}),
    (JobInput(title="Data Engineer", company="Initech",
              description="This is a fully remote role, anywhere in the world, including India. Spark, Databricks, Python."),
     {"role_family": "data_engineering", "work_model": "remote", "country": "anywhere"}),
    (JobInput(title="SAP FICO Consultant", company="Umbrella",
              description="12 month contract. Hybrid work schedule. SAP S/4HANA, SAP FICO. Vendors welcome."),
     {"role_family": "sap", "engagement": "contract", "work_model": "hybrid"}),
    (JobInput(title="Summer Internship - Finance", company="Bank", description="Fixed-term summer experience."),
     {"engagement": "internship"}),
    (JobInput(title="Account Executive", company="SaaSCo",
              description="Sell our platform. Salesforce experience required. We are an equal opportunity employer."),
     {"is_tech": False}),
    (JobInput(title="Security Engineer", company="Shield",
              description="Active Secret clearance required. Must be a U.S. person (ITAR). On-site in Arlington."),
     {"role_family": "security", "restriction": "security_clearance"}),
    (JobInput(title="Software Engineer", company="Reddit",
              description="Build ads in Go.\nReddit may use your personal information to evaluate your application for "
                          "employment or an independent contractor role, as applicable."),
     {"engagement": None, "work_model": None}),
]
ODD_INPUTS = [
    JobInput(title="", description=None),
    JobInput(title="X", description=""),
    JobInput(title=None, description="<p>Remote</p><script>alert(1)</script>&nbsp;&amp;"),
    JobInput(title="Dev 🚀", description="Ünïcödé — “quotes” • bullets ​ and tabs\t\t"),
    JobInput(title="A" * 500, description="word " * 40000),
    JobInput(title="Dev", description="Remote " * 5000 + "Contract " * 5000),
    JobInput(title="Dev", description="\n\n\n" + "." * 10000),
    JobInput(title="Dev", description="Job ID: " + "9" * 300, tags="a," * 500, location_raw="Remote, " * 200),
]


def _value_dicts(obj):
    for f in VALUE_FIELDS:
        yield f, obj[f]
    for k, v in obj["restrictions"].items():
        yield f"restrictions.{k}", v
    for k, v in obj["contracting_open"].items():
        yield f"contracting_open.{k}", v
    for i, v in enumerate(obj["eligible_countries"]):
        yield f"eligible_countries[{i}]", v


class OutputContract(unittest.TestCase):
    def setUp(self):
        self.outputs = [(inp, extract(inp)) for inp, _ in POSTS] + [(inp, extract(inp)) for inp in ODD_INPUTS]

    def test_same_keys_every_time(self):
        for inp, obj in self.outputs:
            self.assertEqual(set(obj), TOP_KEYS, inp.title)
            self.assertTrue(AGENT3_KEYS <= set(obj))
            self.assertEqual(obj["rules_version"], RULES_VERSION)

    def test_stable_key_lists_match_the_rules(self):
        # renaming a restriction / openness key would silently break Agent 3
        self.assertEqual(set(RESTRICTIONS), RESTRICTION_KEYS)
        self.assertEqual(set(OPENNESS), OPENNESS_KEYS)

    def test_values_come_from_the_allowed_lists(self):
        for inp, obj in self.outputs:
            self.assertIn(obj["role_family"]["value"], ROLE_FAMILIES | {None}, inp.title)
            self.assertIn(obj["work_model"]["value"], WORK_MODELS | {None}, inp.title)
            self.assertIn(obj["engagement"]["value"], ENGAGEMENTS | {None}, inp.title)
            self.assertIn(obj["seniority"]["value"], SENIORITIES | {None}, inp.title)
            self.assertTrue(set(obj["restrictions"]) <= RESTRICTION_KEYS, inp.title)
            self.assertTrue(set(obj["contracting_open"]) <= OPENNESS_KEYS, inp.title)
            fam = obj["role_family"]["value"]
            self.assertEqual(obj["is_tech"], None if fam is None else fam in TECH_FAMILIES, inp.title)
            for c in obj["eligible_countries"]:
                v = c["value"]
                self.assertTrue(v in ("anywhere", "india") or v.startswith("only:") or c["source"] == "api", v)

    def test_every_value_has_a_source_and_rule_values_a_real_quote(self):
        for inp, obj in self.outputs:
            text = "\n".join(x or "" for x in (inp.title, clean_text(inp.description), inp.location_raw, inp.tags,
                                               inp.employment_type, inp.job_type, inp.workplace_type)).lower()
            for name, v in _value_dicts(obj):
                self.assertIn(v.get("source"), SOURCES, f"{inp.title}: {name}")
                if v.get("value") is None:
                    continue
                self.assertIsNotNone(v.get("source"), f"{inp.title}: {name} has a value but no source")
                if v["source"] == "rule":
                    q = (v.get("evidence") or "").strip("…").strip().lower()
                    self.assertTrue(q, f"{inp.title}: {name} has no quote")
                    for part in q.split(" | "):
                        part = part.strip().strip("…").strip()
                        if part and not part.startswith(("skills:", "department:")):
                            self.assertIn(part, text, f"{inp.title}: {name} quote not in the post: {part[:80]}")

    def test_expected_values_of_the_realistic_posts(self):
        for inp, want in POSTS:
            obj = extract(inp)
            if "role_family" in want:
                self.assertEqual(obj["role_family"]["value"], want["role_family"], inp.title)
            if "is_tech" in want:
                self.assertEqual(obj["is_tech"], want["is_tech"], inp.title)
            if "work_model" in want:
                self.assertEqual(obj["work_model"]["value"], want["work_model"], inp.title)
            if "engagement" in want:
                self.assertEqual(obj["engagement"]["value"], want["engagement"], inp.title)
            if "restriction" in want:
                self.assertIn(want["restriction"], obj["restrictions"], inp.title)
            if "country" in want:
                self.assertIn(want["country"], [c["value"] for c in obj["eligible_countries"]], inp.title)

    def test_unknown_stays_empty(self):
        obj = extract(JobInput(title="Analyst", company="Acme", description="Join our friendly team and grow with us."))
        for f in ("work_model", "engagement", "commercial", "experience_years", "requisition_id"):
            self.assertIsNone(obj[f]["value"], f)
        self.assertEqual(obj["restrictions"], {})
        self.assertEqual(obj["contracting_open"], {})
        self.assertEqual(obj["eligible_countries"], [])

    def test_source_fields_win_over_the_text(self):
        obj = extract(JobInput(title="Developer", description="This is a fully remote role. 6 month contract.",
                               workplace_type="onsite", job_type="full_time"))
        self.assertEqual(obj["work_model"]["source"], "api")
        self.assertEqual(obj["work_model"]["value"], "onsite")
        self.assertEqual(obj["engagement"]["source"], "api")


class Robustness(unittest.TestCase):
    def test_odd_input_never_raises(self):
        for inp in ODD_INPUTS:
            with self.subTest(title=(inp.title or "")[:20]):
                obj = extract(inp)
                self.assertIsInstance(obj, dict)

    def test_same_input_same_output(self):
        for inp, _ in POSTS:
            self.assertEqual(extract(inp), extract(inp), inp.title)

    def test_speed(self):
        # a normal post must stay a few milliseconds (12,000 jobs are refreshed in one run)
        inp = POSTS[0][0]
        jd = JobInput(title=inp.title, company=inp.company, description=inp.description * 15)  # ~1,500 words
        extract(jd)
        start = time.perf_counter()
        for _ in range(50):
            extract(jd)
        per_job_ms = (time.perf_counter() - start) / 50 * 1000
        self.assertLess(per_job_ms, 150, f"{per_job_ms:.1f} ms per job")


class Lifecycle(unittest.TestCase):
    def test_transitions(self):
        self.assertEqual(lifecycle.next_state(None, "extracted"), "normalized")
        for s in lifecycle.STATES:
            self.assertEqual(lifecycle.next_state(s, "rebuilt"), "updated")
            if s != "expired":  # a job no longer listed is not re-classified (2 Dec)
                self.assertEqual(lifecycle.next_state(s, "classified"), "classified")
        self.assertEqual(lifecycle.next_state("classified", "seen_again"), "active")
        self.assertIsNone(lifecycle.next_state("normalized", "seen_again"))  # never active before classified
        # expired (2 Dec): the board stopped listing it; seen again -> active
        for s in ("normalized", "updated", "classified", "active"):
            self.assertEqual(lifecycle.next_state(s, "expired"), "expired")
        self.assertIsNone(lifecycle.next_state("expired", "classified"))
        self.assertEqual(lifecycle.next_state("expired", "seen_again"), "active")

    def test_history_is_kept_short(self):
        data = {}
        for i in range(lifecycle.HISTORY_MAX + 10):
            data = lifecycle.record(data, "updated", f"change {i}")
        self.assertLessEqual(len(data["lifecycle"]), lifecycle.HISTORY_MAX)
        self.assertIsNotNone(lifecycle.last_time(data, "updated"))


class DedupKeys(unittest.TestCase):
    def _items(self, n, seed):
        rnd = random.Random(seed)
        titles = ["Java Developer", "Senior Java Developer", "Cashier", "Consultant", "Data Engineer", "A" * 400]
        return [dedup.Item(i, rnd.choice(["Acme", "Globex Corporation " * 20]), rnd.choice(titles),
                           rnd.choice([None, f"R{rnd.randint(1, 6)}"]), location_raw=rnd.choice(["Austin, TX", "Remote", None]),
                           skills=tuple(rnd.sample(["java", "sql", "python", "spring"], k=rnd.randint(0, 2))),
                           source=rnd.choice(["greenhouse", "lever", None]))
                for i in range(n)]

    def test_keys_short_unique_and_repeatable(self):
        for seed in range(40):
            items = self._items(30, seed)
            keys = dedup.cluster(items)
            again = dedup.cluster(self._items(30, seed))
            self.assertEqual(keys, again)
            for k in keys.values():
                self.assertTrue(k is None or len(k) <= 300, k)
            groups = {}
            for it in items:
                if keys[it.job_id]:
                    groups.setdefault(keys[it.job_id], []).append(it)
            for k, members in groups.items():
                reqs = {m.requisition_id for m in members if m.requisition_id}
                self.assertLessEqual(len(reqs), 1, f"different requisition IDs in one opening: {k}")
                # two postings of the same source are one opening only through a shared requisition ID
                for a in members:
                    for b in members:
                        if a.job_id < b.job_id and a.source and a.source == b.source:
                            self.assertTrue(a.requisition_id and a.requisition_id == b.requisition_id,
                                            f"two {a.source} postings joined without a shared ID: {k}")


if __name__ == "__main__":
    unittest.main()
