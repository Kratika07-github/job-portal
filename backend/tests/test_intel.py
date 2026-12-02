"""
Agent 2 rule tests (no database, standard library only):

    cd backend
    python -m unittest tests.test_intel -v
"""

import unittest

from app.intel import ontology
from app.intel.clean import clean_text, split_sections
from app.intel.rules import TECH_FAMILIES, JobInput, extract


def run(title="", jd="", **kw):
    return extract(JobInput(title=title, description=jd, **kw))


def skill_ids(obj, level):
    return [s["id"] for s in obj["skills"][level]]


class CleanTests(unittest.TestCase):
    def test_html_and_boilerplate_removed(self):
        text = clean_text("<p>Build APIs in <b>Python</b>.</p><p>Acme is an equal opportunity employer.</p>"
                          "<h3>Benefits</h3><ul><li>401k</li><li>Free lunch</li></ul><h3>Requirements</h3><ul><li>SQL</li></ul>")
        self.assertIn("Build APIs in Python.", text)
        self.assertNotIn("equal opportunity", text)
        self.assertNotIn("401k", text)
        self.assertIn("- SQL", text)

    def test_sections(self):
        heads = [h for h, _ in split_sections("Intro\nRequirements:\n- Java\nNice to have\n- Kotlin")]
        self.assertEqual(heads, ["", "Requirements", "Nice to have"])

    def test_empty(self):
        self.assertEqual(clean_text(None), "")


class OntologyTests(unittest.TestCase):
    def test_context_words_need_their_platform(self):
        self.assertNotIn("sn_discovery", ontology.find_skills("Product discovery workshops with customers"))
        self.assertIn("sn_discovery", ontology.find_skills("ServiceNow Discovery and Service Mapping"))
        self.assertNotIn("sf_apex", ontology.find_skills("Reach the apex of your career"))

    def test_react_english_vs_technology(self):
        self.assertNotIn("react", ontology.find_skills("React to incidents quickly"))
        self.assertIn("react", ontology.find_skills("Front end in React and TypeScript"))

    def test_symbols(self):
        found = ontology.find_skills("C#, .NET Core, CI/CD, S/4HANA, Node.js")
        for sid in ("csharp", "dotnet", "ci_cd", "sap_s4hana", "nodejs"):
            self.assertIn(sid, found)

    def test_itom_required_itsm_only_is_missing(self):
        res = ontology.compare_skills(["sn_discovery"], {"sn_itsm": True})
        self.assertEqual(res["sn_discovery"]["level"], "missing_mandatory")
        self.assertTrue(res["sn_discovery"]["platform_overlap"])

    def test_match_levels(self):
        res = ontology.compare_skills(["sf_revenue_cloud", "sn_cmdb", "python", "sf_lwc"],
                                      {"sf_cpq": True, "sn_csdm": True, "python": False, "sf_aura": True})
        self.assertEqual(res["sf_revenue_cloud"]["level"], "equivalent")
        self.assertEqual(res["sn_cmdb"]["level"], "adjacent")
        self.assertEqual(res["python"]["level"], "unverified")
        self.assertEqual(res["sf_lwc"]["level"], "adjacent")


class OntologyIntegrityTests(unittest.TestCase):
    def test_ids_unique_and_references_exist(self):
        ids = [sk.id for sk in ontology.SKILLS]
        self.assertEqual(len(ids), len(set(ids)))
        for sk in ontology.SKILLS:
            for ref in sk.equivalent + sk.adjacent + sk.needs_context:
                self.assertIn(ref, ontology.BY_ID, f"{sk.id} -> {ref}")
            if sk.spec:
                self.assertIn(f"{sk.platform}:{sk.spec}", ontology.SPECIALIZATIONS, sk.id)

    def test_specializations_point_at_real_skills_and_certs(self):
        for key, spec in ontology.SPECIALIZATIONS.items():
            for sid in spec["core"] + spec["related"]:
                self.assertIn(sid, ontology.BY_ID, f"{key}: {sid}")
            for cid in spec["certs"]:
                self.assertIn(cid, ontology.CERTIFICATIONS, f"{key}: {cid}")

    def test_v2_skills_found(self):
        found = ontology.find_skills("SAP S/4HANA with SAP MDG, SAP WM, Power Pages, Copilot Studio, Logic Apps, "
                                     "Microsoft Fabric, Apache Iceberg, ArgoCD, Helm charts on Kubernetes, Grafana, Redux, Flutter")
        for sid in ("sap_mdg", "sap_wm", "power_pages", "copilot_studio", "logic_apps", "ms_fabric", "lakehouse_formats",
                    "argocd", "helm", "observability", "redux", "flutter"):
            self.assertIn(sid, found)

    def test_v2_english_words_not_skills(self):
        found = ontology.find_skills("At the helm of a team; we concur; tip of the iceberg; meat packer; EMR charting for nurses")
        for sid in ("helm", "sap_concur", "lakehouse_formats", "emr"):
            self.assertNotIn(sid, found)

    def test_v2_certifications(self):
        found = ontology.find_certifications("MB-310 and PL-200 preferred; CKAD; SnowPro Core; AWS Certified DevOps Engineer")
        for cid in ("mb_310", "pl_200", "ckad", "snowpro", "aws_devops_pro"):
            self.assertIn(cid, found)


class LifecycleTests(unittest.TestCase):
    def test_transitions(self):
        from app.intel.lifecycle import next_state
        self.assertEqual(next_state(None, "extracted"), "normalized")
        self.assertEqual(next_state("normalized", "classified"), "classified")
        self.assertEqual(next_state("classified", "seen_again"), "active")
        self.assertEqual(next_state("active", "rebuilt"), "updated")  # JD changed: needs a new classification
        self.assertEqual(next_state("updated", "classified"), "classified")
        self.assertIsNone(next_state("normalized", "seen_again"))  # not classified yet: stays normalized

    def test_history_kept_and_capped(self):
        from datetime import datetime, timezone

        from app.intel.lifecycle import HISTORY_MAX, last_time, record
        data = {"x": 1}
        t = datetime(2026, 11, 25, tzinfo=timezone.utc)
        for i in range(HISTORY_MAX + 5):
            data = record(data, "updated", f"r{i}", t)
        data = record(data, "classified", "agent03", t)
        self.assertEqual(len(data["lifecycle"]), HISTORY_MAX)
        self.assertEqual(data["lifecycle"][-1]["state"], "classified")
        self.assertEqual(last_time(data, "classified"), t)
        self.assertEqual(data["x"], 1)


class ExtractTests(unittest.TestCase):
    def test_nothing_invented_for_empty_job(self):
        obj = run("", "")
        for key in ("role_family", "seniority", "work_model", "engagement", "experience_years", "commercial",
                    "duration", "positions_explicit"):
            self.assertIsNone(obj[key]["value"], key)
        self.assertEqual(obj["restrictions"], {})
        self.assertIsNone(obj["is_tech"])

    def test_mandatory_vs_preferred(self):
        obj = run("Data Engineer", "Requirements:\n- 5+ years of experience with Spark and SQL\nNice to have\n- dbt\n- Airflow is a plus")
        self.assertIn("spark", skill_ids(obj, "mandatory"))
        self.assertIn("sql", skill_ids(obj, "mandatory"))
        self.assertIn("dbt", skill_ids(obj, "preferred"))
        self.assertIn("airflow", skill_ids(obj, "preferred"))
        self.assertEqual(obj["role_family"]["value"], "data_engineering")

    def test_total_and_skill_years(self):
        obj = run("Developer", "Requirements:\n- 8+ years of IT experience, 3+ years of Salesforce Apex")
        self.assertEqual(obj["experience_years"]["value"]["min"], 8)
        self.assertEqual(obj["skill_experience"]["sf_apex"]["min"], 3)

    def test_years_right_before_a_skill(self):
        obj = run("Salesforce Developer", "Requirements:\n- 5 years Apex and LWC")
        self.assertEqual(obj["skill_experience"]["sf_apex"]["min"], 5)
        self.assertIsNone(obj["experience_years"]["value"])  # not a total

    def test_years_cover_every_skill_in_the_clause(self):
        obj = run("ServiceNow Developer", "Requirements:\n- 7+ years of IT experience, 4+ years of ServiceNow Discovery and Service Mapping")
        self.assertEqual(obj["experience_years"]["value"]["min"], 7)
        for sid in ("sn_discovery", "sn_service_mapping"):
            self.assertEqual(obj["skill_experience"][sid]["min"], 4, sid)

    def test_years_stop_at_sentence_end(self):
        obj = run("Developer", "Requirements:\n- 3 years of Java experience. Kubernetes is used by the team")
        self.assertEqual(obj["skill_experience"]["java"]["min"], 3)
        self.assertNotIn("kubernetes", obj["skill_experience"])

    def test_certification_level_from_section(self):
        obj = run("Salesforce Developer", "Requirements:\n- Apex\nPreferred:\n- Platform Developer II")
        self.assertEqual(obj["certifications"][0]["level"], "preferred")
        obj = run("ServiceNow Admin", "Requirements:\n- ServiceNow CSA certification")
        self.assertEqual(obj["certifications"][0]["level"], "mandatory")

    def test_us_only_restrictions(self):
        obj = run("Java Developer", "Remote (US only). Must be a US citizen with active Secret clearance. W2 only, no C2C. No agencies.")
        r = obj["restrictions"]
        for key in ("us_citizenship", "security_clearance", "w2_only", "no_c2c", "no_agencies"):
            self.assertIn(key, r)
            self.assertTrue(r[key]["evidence"])
        self.assertIn("only:US", [c["value"] for c in obj["eligible_countries"]])

    def test_no_restriction_is_unknown_not_false(self):
        obj = run("Python Developer", "Build services in Python.")
        self.assertEqual(obj["restrictions"], {})  # absence is not recorded as "no restriction"

    def test_india_and_anywhere(self):
        obj = run("Salesforce Developer", "Remote anywhere, including India. Independent contractors welcome.")
        values = [c["value"] for c in obj["eligible_countries"]]
        self.assertIn("anywhere", values)
        self.assertIn("india", values)
        self.assertEqual(obj["engagement"]["value"], "freelance")

    def test_api_fields_win_over_rules(self):
        obj = run("Engineer", "This is a contract role, fully remote.", workplace_type="hybrid", job_type="full_time")
        self.assertEqual(obj["work_model"], {"value": "hybrid", "source": "api", "evidence": "hybrid"})
        self.assertEqual(obj["engagement"]["value"], "permanent")
        self.assertEqual(obj["engagement"]["source"], "api")

    def test_work_model_from_location_tags_and_board(self):
        self.assertEqual(run("Engineer", "", location_raw="Bangalore (Hybrid)")["work_model"]["value"], "hybrid")
        wm = run("Engineer", "", location_raw="Remote - US")["work_model"]
        self.assertEqual((wm["value"], wm["source"], wm["evidence"]), ("remote", "api", "Remote - US"))
        self.assertEqual(run("Engineer", "", tags="On-site, Full-time")["work_model"]["value"], "onsite")
        self.assertEqual(run("Engineer", "Build APIs.", source="remoteok")["work_model"]["value"], "remote")
        self.assertIsNone(run("Engineer", "Build APIs.", location_raw="Austin, TX")["work_model"]["value"])  # silent: unknown

    def test_hybrid_cloud_is_not_hybrid_work(self):
        self.assertIsNone(run("Cloud Engineer", "Design hybrid cloud solutions on AWS and Azure.")["work_model"]["value"])
        self.assertEqual(run("Engineer", "You will be 3 days a week in the office.")["work_model"]["value"], "hybrid")
        self.assertEqual(run("Engineer", "We are happy for you to work remotely.")["work_model"]["value"], "remote")

    def test_engagement_from_employment_type_and_tags(self):
        for et, want in (("FULL_TIME", "permanent"), ("Regular", "permanent"), ("Temporary", "contract"),
                         ("Contractor", "contract"), ("Part-Time", "part_time"), ("Internship", "internship")):
            eng = run("Engineer", "", employment_type=et)["engagement"]
            self.assertEqual((eng["value"], eng["source"]), (want, "api"), et)
        self.assertEqual(run("Engineer", "", tags="contract, remote")["engagement"]["value"], "contract")
        self.assertEqual(run("Engineer", "Duration: 6 months")["engagement"]["value"], "contract")

    def test_seniority_more_sources(self):
        self.assertEqual(run("Software Engineer 2")["seniority"]["value"], "mid")
        self.assertEqual(run("Data Analyst 3")["seniority"]["value"], "senior")
        self.assertEqual(run("Engineer", "", tags="Senior, Remote")["seniority"]["value"], "senior")
        self.assertEqual(run("Engineer", "This is a mid-level position on the payments team.")["seniority"]["value"], "mid")
        self.assertEqual(run("Engineer", "Open to new grads.")["seniority"]["value"], "junior")
        self.assertIsNone(run("Engineer", "You will present to senior-level executives.")["seniority"]["value"])

    def test_contract_to_hire_and_duration(self):
        obj = run("QA Engineer", "12 month contract-to-hire. Duration: 12 months")
        self.assertEqual(obj["engagement"]["value"], "contract_to_hire")
        self.assertEqual(obj["duration"]["value"], {"value": 12, "unit": "month"})
        self.assertEqual(obj["role_family"]["value"], "qa_testing")

    def test_rate(self):
        obj = run("Developer", "Pay: $65 - $75 per hour on C2C")
        self.assertEqual(obj["commercial"]["value"], {"min": 65.0, "max": 75.0, "currency": "USD", "period": "hour"})
        self.assertIn("c2c_accepted", obj["contracting_open"])

    def test_positions_explicit_vs_unknown(self):
        self.assertEqual(run("Dev", "We are hiring 4 Java developers.")["positions_explicit"]["value"], 4)
        obj = run("Dev", "Multiple openings available.")
        self.assertIsNone(obj["positions_explicit"]["value"])
        self.assertEqual(obj["positions_hint"]["value"], "multiple")

    def test_non_tech(self):
        obj = run("Registered Nurse", "Full-time, on-site.")
        self.assertEqual(obj["role_family"]["value"], "non_tech")
        self.assertFalse(obj["is_tech"])

    def test_non_tech_wins_over_tech_words(self):
        for title in ("Cloud Sales Manager", "Technical Recruiter", "Account Executive, Data Platform"):
            self.assertEqual(run(title)["role_family"]["value"], "non_tech", title)
        self.assertEqual(run("Salesforce Developer")["role_family"]["value"], "salesforce")

    def test_role_family_table(self):
        from app.intel.rules import role_family
        cases = {
            "Senior Technical Lead": "tech_other", "Member of Technical Staff": "tech_other",
            "Mechanical Engineer": "other_engineering", "Device Driver Engineer": "software_engineering",
            "Marketing Cloud Developer": "salesforce", "Delivery Manager": "project_delivery",
            "Desktop Support Technician": "it_support_infra", "HVAC Technician": "non_tech",
            "Network Engineer": "it_support_infra", "IT Recruiter": "non_tech", "Workday HCM Analyst": "enterprise_apps",
            "Guidewire Developer": "enterprise_apps", "Applied Scientist": "data_science_ai",
            "Scientist, Chemistry": None, "Senior Consultant": None, "Operations Manager": "non_tech",
        }
        for title, fam in cases.items():
            self.assertEqual(role_family(title, [], [])[0], fam, title)

    def test_titles_from_real_unknown_list(self):
        from app.intel.rules import role_family
        cases = {  # from unknown_titles.csv (25 Nov), HCLTech / Wipro / Citi / EY / Bjak ...
            "Track Lead - Network LAN/WAN": "it_support_infra", "Tower Lead - Oracle Administration,PostgreSQL,MYSQL, MS SQL": "it_support_infra",
            "Development Lead - Advanced RPA": "software_engineering", "Zscaler - L4": "security",
            "MOVEit Automation & Transfer Specialist": "it_support_infra", "ADMINISTRATOR L2": "it_support_infra",
            "Applications Development - Vice President": "software_engineering", "Chief Technology Officer": "tech_other",
            "Head of Firmware": "software_engineering", "IT Compliance Manager - Privacy": "security",
            "Data Center Technician - Kenilworth, NJ": "it_support_infra", "Commerce digital Consultant Shopify": "enterprise_apps",
            "Chief of Staff": "non_tech", "Business Unit Head - Stock Trading App": "non_tech", "KYC Operations Analyst 2": "non_tech",
            "Senior Consultant - Business Consulting Risk - FS - CNS - RISK - PROCESS & CONTROLS - Mumbai": "non_tech",
            "Diploma Child Care Educator | BFS Kiama Downs Early Learning": "non_tech", "Analyst (Non-Voice)": "non_tech",
            "Dispatcher": "non_tech", "Senior Relationship Manager (VP) - Corporate Banking": "non_tech",
            "SAP Finance Consultant": "sap", "Oracle Account Executive": "non_tech", "Technical Support Specialist": "tech_other",
            "Consultant": None, "Research Scientist": None,
        }
        for title, fam in cases.items():
            self.assertEqual(role_family(title, [], [])[0], fam, title)

    def test_product_titles_with_ai_domain(self):
        from app.intel.rules import role_family
        for title in ("Product Manager AI Stockbroking", "Product Owner Technical AI Finance", "Product Lead AI Neobank"):
            self.assertEqual(role_family(title, [], [])[0], "product_design", title)
        self.assertEqual(role_family("Product Engineer", [], [])[0], "software_engineering")
        self.assertEqual(role_family("Salesforce Product Owner", [], [])[0], "salesforce")
        self.assertEqual(role_family("AI Engineer", [], [])[0], "data_science_ai")

    def test_role_names_are_not_seniority(self):
        from app.intel.rules import seniority_from_title
        for title in ("Product Manager", "Project Manager", "Product Lead", "Tech Lead", "Technical Lead"):
            self.assertIsNone(seniority_from_title(title), title)
        self.assertEqual(seniority_from_title("Senior Product Manager"), "senior")
        self.assertEqual(seniority_from_title("Engineering Manager"), "manager")
        self.assertEqual(seniority_from_title("Manager, Data Platform"), "manager")
        self.assertEqual(seniority_from_title("Team Lead - Support"), None)
        self.assertEqual(seniority_from_title("Lead Data Engineer"), "lead")

    def test_more_non_tech_from_gaps(self):
        from app.intel.rules import role_family
        for title in ("Independent Optometrist", "Fulfillment Associate", "Performance Marketer", "Bar staff", "Meat Cutter"):
            self.assertEqual(role_family(title, [], [])[0], "non_tech", title)
        self.assertEqual(role_family("SME - Wireless Networking", [], [])[0], "it_support_infra")
        self.assertEqual(role_family("SeniorEngineer - Microsoft Windows/Servers", [], [])[0], "it_support_infra")

    def test_seniority_from_gaps_csv(self):
        self.assertEqual(run("Dojo Champion", "Position: Junior Dojo Champion | Department: Digital DevOps")["seniority"]["value"], "junior")
        self.assertEqual(run("R&D Assistant", "Entry Level: 0-2 years lab experience")["seniority"]["value"], "junior")
        self.assertEqual(run("Software Engineer", "", employment_type="Early Career")["seniority"]["value"], "junior")
        self.assertEqual(run("Data Engineer Trainee")["seniority"]["value"], "junior")
        self.assertEqual(run("Werkstudent (m/w/d) IT")["seniority"]["value"], "intern")
        self.assertIsNone(run("Spotter", "Mentor and provide guidance to junior spotters.")["seniority"]["value"])

    def test_seniority_from_years_is_separate(self):
        obj = run("Full Stack Engineer", "What we're looking for:\n- 3+ years of full stack software engineering experience.")
        self.assertIsNone(obj["seniority"]["value"])  # never guessed into seniority
        self.assertEqual((obj["seniority_from_years"]["value"], obj["seniority_from_years"]["source"]), ("mid", "derived"))
        self.assertEqual(run("Engineer", "Requirements:\n- 8+ years of experience")["seniority_from_years"]["value"], "senior")
        self.assertIsNone(run("Engineer", "Build APIs.")["seniority_from_years"]["value"])

    def test_engagement_from_gaps_csv(self):
        # Kratika, 26 Nov: "seasonal" gives no engagement from the JD
        self.assertIsNone(run("Seasonal: General Merchandise, Inbound (Stocking)")["engagement"]["value"])
        self.assertEqual(run("Stage - Solution Engineer - 6 mois (Janvier 2027)")["engagement"]["value"], "internship")
        self.assertEqual(run("Werkstudent - Legal (M/W/D)")["engagement"]["value"], "internship")
        # contract as a business noun is not an engagement
        self.assertIsNone(run("Analyst", "5+ years of experience in contract administration and contract negotiation.")["engagement"]["value"])

    def test_titles_from_gaps_csv(self):
        from app.intel.rules import role_family
        cases = {"Warehouse Administrator": "non_tech", "Control-M Specialist": "it_support_infra",
                 "Track Manager (Support & Operations)": "it_support_infra", "Lead Service Integrator": "it_support_infra",
                 "Technical Writer": "tech_other", "Business Systems Consultant I/II/III": "business_analysis",
                 "Werkstudent (m/w/d) IT, Digitalisierung & KI": "tech_other", "MEP VDC Production Modeler": "other_engineering",
                 "Assistant Restaurant Manager": "non_tech", "Global Supply Chain Director": "non_tech",
                 "Credit and AR Analyst": "non_tech", "Vietnamese Interpreters": "non_tech", "Systems Administrator": "it_support_infra",
                 "Supply Chain Systems Analyst": "business_analysis", "Senior Analyst": None}
        for title, fam in cases.items():
            self.assertEqual(role_family(title, [], [])[0], fam, title)

    def test_generic_tech_title_takes_skills(self):
        obj = run("Senior Technical Lead", "Requirements:\n- Java, Spring Boot and microservices")
        self.assertEqual(obj["role_family"]["value"], "software_engineering")
        obj = run("Senior Technical Lead", "Requirements:\n- SAP ABAP on S/4HANA")
        self.assertEqual(obj["role_family"]["value"], "sap")
        obj = run("Developer", "Requirements:\n- Salesforce Apex and LWC")
        self.assertEqual(obj["role_family"]["value"], "salesforce")
        self.assertIn("skills:", obj["role_family"]["evidence"])

    def test_any_title_with_platform_skills(self):
        obj = run("Senior Consultant", "Requirements:\n- ServiceNow ITSM implementation")
        self.assertEqual(obj["role_family"]["value"], "servicenow")
        self.assertTrue(obj["is_tech"])

    def test_generic_title_uses_skills(self):
        obj = run("Senior Consultant", "Requirements:\n- SAP S/4HANA FICO configuration\n- SAP BTP")
        self.assertEqual(obj["role_family"]["value"], "sap")
        self.assertEqual(obj["seniority"]["value"], "senior")

    def test_every_filled_rule_field_has_evidence(self):
        obj = run("Senior ServiceNow Developer", "6 month contract. $70/hr. Hiring 2 developers. Remote.\nRequirements:\n- 5 years ITSM")
        for key in ("role_family", "seniority", "engagement", "commercial", "duration", "positions_explicit", "work_model", "experience_years"):
            f = obj[key]
            if f["value"] is not None and f["source"] == "rule":
                self.assertTrue(f["evidence"], key)

class Kratika26NovFixes(unittest.TestCase):
    """26 Nov (rules-19): last eval-auto leftovers after update 16."""

    def wm(self, text):
        return extract(JobInput(title="Engineer", company="X", description=text))["work_model"]["value"]

    def eng(self, text):
        return extract(JobInput(title="Manager", company="X", description=text))["engagement"]["value"]

    def test_remote_and_hybrid_is_remote(self):
        self.assertEqual(self.wm("Remote & Hybrid work available."), "remote")
        self.assertEqual(self.wm("Hybrid & remote options for this role."), "remote")

    def test_experience_working_remotely_is_not_the_work_model(self):
        self.assertIsNone(self.wm("1+ years of experience working remotely as part of a distributed software engineering team"))
        self.assertEqual(self.wm("This role is fully remote."), "remote")

    def test_contract_staff_and_engagement_management_are_not_contract(self):
        self.assertIsNone(self.eng("Augmenting product or project teams with contract staff when required."))
        self.assertIsNone(self.eng("A background in consulting engagement management or management consulting."))
        self.assertEqual(self.eng("This is a 6 month contract role."), "contract")
        self.assertEqual(self.eng("Contract employee position through our client."), "contract")


if __name__ == "__main__":
    unittest.main()



class Update9And10Tests(unittest.TestCase):  # module-level functions are not run by unittest

    def test_workday_oracle_ontology(self):
        from app.intel import ontology as o

        wd = o.find_skills("Workday HCM consultant: EIB, Workday Studio, calculated fields, Workday Payroll")
        assert {"workday", "wd_hcm", "wd_integrations", "wd_reporting", "wd_payroll"} <= set(wd)
        ora = o.find_skills("Oracle Fusion Financials with OTBI and BI Publisher reports")
        assert {"oracle_fusion", "oracle_fusion_fin", "oracle_reports"} <= set(ora)
        # generic HR words alone are not Workday
        assert o.find_skills("We handle absence management and time tracking for staff") == {}
        # plain Oracle Database stays SQL, not an Oracle application
        assert set(o.find_skills("Oracle Database and PL/SQL")) == {"sql"}
        assert {"wd_certified", "oracle_exam"} <= set(o.find_certifications("Workday certified; Oracle 1Z0-1054"))
        from app.intel.rules import role_family

        fam, _ = role_family("Consultant", ["workday", "wd_hcm"], ["workday", "wd_hcm"])
        assert fam == "enterprise_apps"


    def test_ontology_references_and_review_export(self):
        from app.intel import ontology as o

        for s in o.SKILLS:
            for ref in s.equivalent + s.adjacent + s.needs_context:
                assert ref in o.BY_ID, (s.id, ref)
        for key, spec in o.SPECIALIZATIONS.items():
            assert all(i in o.BY_ID for i in spec["core"] + spec["related"]), key
            assert all(c in o.CERTIFICATIONS for c in spec["certs"]), key
        rows = o.review_rows()
        assert {r["platform"] for r in rows} == set(o.REVIEW_PLATFORMS)
        assert all(set(r) == set(o.REVIEW_COLUMNS) for r in rows)
        assert any(r["id"] == "wd_hcm" and r["role_in_spec"] == "core" for r in rows)


    def test_engagement_ignores_privacy_boilerplate(self):
        reddit = ("Build ad systems in Go.\nReddit may use your personal information to evaluate your application for employment "
                  "or an independent contractor role, as applicable.")
        assert extract(JobInput(title="Software Engineer, Ads", description=reddit))["engagement"]["value"] is None
        real = "This is an independent contractor role for 6 months. We process personal information per our privacy notice."
        assert extract(JobInput(title="Developer", description=real))["engagement"]["value"] == "freelance"
        both = "Full-time position. We evaluate your application for employment or contractor role, as applicable."
        assert extract(JobInput(title="Developer", description=both))["engagement"]["value"] == "permanent"
        eeo = "Duration: 6 months. See our applicant privacy notice for details."
        assert extract(JobInput(title="Developer", description=eeo))["engagement"]["value"] == "contract"


    def test_autoeval_truths_and_checks(self):
        from app.intel import autoeval as a

        assert a.work_model_truth("On-site") == "onsite" and a.work_model_truth(None) is None
        assert a.engagement_truth("contract", None) == "contract"
        assert a.engagement_truth(None, "FULL_TIME") == "permanent"
        assert a.is_tech_truth("Engineering, Platform") is True
        assert a.is_tech_truth("Retail Stores") is False
        assert a.is_tech_truth("Mechanical Engineering") is False
        assert a.is_tech_truth("Sales Engineering") is None  # both kinds: skipped
        line = "Sell software. U.S. citizenship is required. Equal opportunity employer, we do not sponsor visas as applicable."
        assert not a.from_boilerplate("restrictions.us_citizenship", line)
        assert not a.from_boilerplate("restrictions.no_sponsorship", line)  # "do not sponsor" is a real requirement
        pds = ("...arrest and conviction records in accordance with federal, state, and local laws and/or security clearance "
               "requirements, including, as applicable:")
        assert a.from_boilerplate("restrictions.security_clearance", pds)

        jobs = [
            {"id": 1, "title": "Senior Java Developer", "company": "Acme", "description": "This is a fully remote role. Java, Spring.",
             "workplace_type": "remote", "job_type": "full_time", "tags": "Engineering"},
            {"id": 2, "title": "Store Associate", "company": "Acme", "description": "This role is hybrid.", "workplace_type": "onsite",
             "tags": "Retail Stores"},
        ]
        s, rows = a.evaluate_fields(jobs)
        assert s["work_model"]["jd_gave_a_value"] == 2 and s["work_model"]["correct"] == 1
        assert s["is_tech"]["correct"] == 2
        assert [r["job_id"] for r in rows] == [2]


    def test_autoeval_dedup_pairs(self):
        from app.intel import autoeval as a

        def job(i, title, req, loc):
            return {"id": i, "title": title, "company": "Acme", "description": f"Job ID: {req}. {title} role.", "location_raw": loc}

        jobs = [job(10, "Java Developer", "R-1001", "Austin, TX"), job(11, "Java Developer", "R-1001", "Austin, TX"),
                job(12, "Java Developer", "R-1001", "Dallas, TX"), job(13, "Python Developer", "R-3003", "Austin, TX")]
        s, rows = a.evaluate_dedup(jobs)
        assert s["jobs_with_requisition_id"] == 4
        assert s["same_requisition_pairs"] == 3 and s["missed_pairs_in_different_places"] == 2
        assert s["recall_pct"] == 33.3 and s["precision_pct"] == 100.0

    def test_contract_word_is_not_the_job_type(self):
        cases = {"Contract type: Permanent. Full time.": "permanent", "Permanent contract, 37.5 hours.": "permanent",
                 "Type of contract: Full-time": "permanent", "We are a government contractor.": None,
                 "Part-time, 20 hours a week. Contract type: part time": "part_time",
                 "Seasonal associate for the holidays, part-time.": "part_time", "Seasonal associate for the holidays.": None,
                 "This is a 6 month contract role.": "contract", "W2 contract, full-time hours": "contract",
                 "As a federal contractor we comply with laws. This is a full-time role.": "permanent"}
        for text, want in cases.items():
            self.assertEqual(extract(JobInput(title="Associate", description=text))["engagement"]["value"], want, text)

    def test_different_requisition_ids_never_join(self):
        from app.intel import dedup
        from app.intel import autoeval as a

        items = [dedup.Item(1, "Acme", "Cashier", "R1", location_raw="Austin, TX"),
                 dedup.Item(2, "Acme", "Cashier", "R2", location_raw="Austin, TX"),
                 dedup.Item(3, "Acme", "Cashier", "R1", location_raw="Dallas, TX")]
        keys = dedup.cluster(items)
        self.assertEqual(keys[1], keys[3])
        self.assertNotEqual(keys[1], keys[2])

        def job(i, req, loc):
            return {"id": i, "title": "Cashier", "company": "Acme", "description": f"Job ID: {req}. Cashier role.", "location_raw": loc}

        s, rows = a.evaluate_dedup([job(1, "R-11", "Austin, TX"), job(2, "R-22", "Austin, TX"), job(3, "R-33", "Austin, TX")])
        self.assertEqual(s["precision_pct"], 0.0)  # IDs hidden: same title + place looks like one opening
        self.assertEqual(s["postings_in_mixed_groups"], 3)
        self.assertIsNone(s["with_ids_precision_pct"])  # IDs visible: nothing merged, nothing wrong

    def test_engagement_from_first_eval_auto_run(self):
        cases = {"Stay current with present, future, seasonal and special ads.": None,
                 "Ride Along with a Driver as a Seasonal Driver Helper": None,
                 "handle review of agreements, contract records and obligations": None,
                 "Lead commercial negotiations and contract discussions.": None,
                 "how the technical scope of the contract aligns with the program": None,
                 "collaborate with other government and contractor engineers": None,
                 "Unterstütze uns intern und in spannenden Kundenprojekten": None,
                 "5+ years of non-internship professional experience": None,
                 "recomendar programas de aprendizagem adequados.": None,
                 "Full-Time and part-time are available.": "permanent",
                 "Employment Type: Contract": "contract", "We are hiring on a contract basis.": "contract",
                 "12-month contract with possible extension": "contract", "Hybrid role in our Pune office. Contract.": "contract",
                 "6 months of project experience required.": None, "This is a 6 month project.": "contract"}
        for text, want in cases.items():
            self.assertEqual(extract(JobInput(title="Associate", description=text))["engagement"]["value"], want, text)
        self.assertEqual(extract(JobInput(title="Inspector - Contract", description="Great job."))["engagement"]["value"], "contract")
        self.assertIsNone(extract(JobInput(title="Contract Manager", description="Great job."))["engagement"]["value"])

    def test_restrictions_skip_legal_boilerplate(self):
        def r(text):
            return extract(JobInput(title="X", description=text))["restrictions"]
        self.assertNotIn("security_clearance", r("arrest and conviction records in accordance with laws and/or security "
                                                 "clearance requirements, including, as applicable:"))
        self.assertNotIn("work_authorization", r("We provide your Form I-9 information to confirm that you are authorized to "
                                                 "work in the U.S. If E-Verify cannot confirm it, we are required to tell you."))
        self.assertNotIn("work_authorization", r("Each individual has the right to work in a professional atmosphere that "
                                                 "promotes equal employment opportunities."))
        self.assertIn("no_sponsorship", r("A background screening is a condition of employment and Holder does not sponsor "
                                          "applicants for immigration status."))
        self.assertIn("green_card_or_citizen", r("Due to export regulations, candidate must be a U.S. person, a U.S. permanent "
                                                 "resident, or have protected status."))
        self.assertIsNone(extract(JobInput(title="Driver", description="Must be at least 18 years old and pass a background "
                                                                         "check."))["experience_years"]["value"])

    def test_role_family_from_first_eval_auto_run(self):
        from app.intel.rules import role_family
        cases = [("Project Engineer", [], "other_engineering"), ("Engineering Technician", [], "other_engineering"),
                 ("Architectural Designer", [], "other_engineering"), ("Experienced Procurement Engineer", [], "other_engineering"),
                 ("Remote Mechanical Project Engineer", [], "other_engineering"),
                 ("Contract Engineering Recruiter", [], "non_tech"), ("End User Compute Support Specialist", [], "it_support_infra"),
                 ("Operations Specialist", ["sap_mm", "sap_ewm"], "sap"), ("Operations Specialist", ["sap"], "non_tech"),
                 ("Strategic Account Executive", ["salesforce"], "non_tech"),
                 ("Customer Success Manager", ["sap", "sap_successfactors"], "non_tech"),
                 ("Quality Assurance Engineer", [], "qa_testing"), ("IT Project Engineer", [], "software_engineering")]
        for title, skills, want in cases:
            self.assertEqual(role_family(title, skills, skills)[0], want, title)
        self.assertIn(role_family("IT Operations Specialist", ["iam", "sn_itsm"], ["iam", "sn_itsm"])[0], TECH_FAMILIES)

    def test_work_model_from_first_eval_auto_run(self):
        cases = {"using metrics in waterfall, agile, and hybrid program executions.": None,
                 "threats across hybrid multi-cloud environments": None, "a data center and hybrid-cloud strategy": None,
                 "We offer flexible working hours with hybrid working models.": None,
                 "This position is 100% onsite and cannot accommodate telecommute work.": "onsite",
                 "This role is based in our Hong Kong office (no remote work).": "onsite",
                 "Free team lunch on in-office days": "hybrid", "In office two days a week in NYC.": "hybrid",
                 "On-site presence and requirements may change depending on our client's needs": None,
                 "All interviews are conducted either in person or virtually.": None,
                 "This is an onsite role.": "onsite", "Hybrid, three days per week in the Berlin office.": "hybrid",
                 "This is a fully remote role.": "remote", "You will work on-site at our Dallas plant.": "onsite"}
        for text, want in cases.items():
            self.assertEqual(extract(JobInput(title="X", description=text))["work_model"]["value"], want, text)

    def test_second_eval_auto_run(self):
        from app.intel import dedup
        from app.intel.rules import role_family

        # two groups never share a cluster key (Ericsson: same title + place, different IDs, skill tie in another order)
        items = [dedup.Item(1, "Ericsson", "Intern-Software Developer", "794960", location_raw="Beijing, China",
                            skills=("llm", "linux", "deep_learning", "python")),
                 dedup.Item(2, "Ericsson", "Intern-Software Developer", "794961", location_raw="Beijing, China",
                            skills=("python", "deep_learning", "linux", "llm"))]
        keys = dedup.cluster(items)
        self.assertNotEqual(keys[1], keys[2])

        def wm(text):
            return extract(JobInput(title="X", description=text))["work_model"]["value"]
        self.assertIsNone(wm("We feature a fleet of Hybrid, Electric and Road bikes"))
        self.assertIsNone(wm("Experience with RAG, embeddings, vector or hybrid retrieval."))
        self.assertIsNone(wm("receive messages during in-person or remote (e.g., telephone) interactions."))
        self.assertIsNone(wm("While many positions offer remote or hybrid work options, these arrangements are subject to change."))
        self.assertEqual(wm("Coinbase is remote-first. Expect to get together quarterly for in-person working sessions."), "remote")
        self.assertIsNone(extract(JobInput(title="LPN", description=(
            "rates of pay or other forms of compensation and selection for training, including apprenticeship, at all "
            "levels of employment.")))["engagement"]["value"])
        self.assertIn(role_family("Senior SDE, Amazon Tax", ["java", "aws"], ["java", "aws"])[0], TECH_FAMILIES)
        self.assertEqual(role_family("HCM Cloud Functional Consultant", ["oracle_fusion", "oracle_fusion_hcm"],
                                     ["oracle_fusion", "oracle_fusion_hcm"])[0], "enterprise_apps")
        for title, skills in [("Sourcing Specialist", ["sap", "sap_ariba"]), ("Customer Solutions Associate", ["salesforce", "sf_apex"]),
                              ("Assistant Manager, Metadata Servicing", ["sharepoint", "m365"])]:
            self.assertNotIn(role_family(title, skills, skills)[0], TECH_FAMILIES, title)
        self.assertIsNone(role_family("Project Associate", ["sql", "tableau"], ["sql", "tableau"])[0])
        self.assertEqual(role_family("Senior Supplier Quality Engineer", [], [])[0], "other_engineering")


    def test_third_eval_auto_run(self):
        from app.intel.rules import role_family

        def eng(text):
            return extract(JobInput(title="X", description=text))["engagement"]["value"]

        def wm(text):
            return extract(JobInput(title="X", description=text))["work_model"]["value"]
        for text in ["As an SPP Contract Specialist, you will help move business forward",
                     "Acts as the primary contract resource for internal teams",
                     "Part-time employee coverage is effective the first of the month.",
                     "Full and part-time employees have access to the same benefits when eligible.",
                     "Benefits available for this temporary role may include the following:",
                     "Fresh graduates with relevant internship or project experience are welcome to apply."]:
            self.assertIsNone(eng(text), text)
        self.assertEqual(eng("This part-time role is a great fit."), "part_time")
        self.assertEqual(eng("This is a temporary role for 3 months."), "contract")
        self.assertEqual(wm("This is a 100% remote position, with an opportunity to work a hybrid schedule near Chicago."), "remote")
        self.assertEqual(wm("Work is expected to be remote; however, the company reserves the right to require onsite work."), "remote")
        for text in ["Flexible Work Arrangements – Hybrid or remote options, flexible hours.", "across hybrid and multi-cloud environments.",
                     "Experience managing vendors across in-house, hybrid, and outsourced delivery models",
                     "For Hybrid Roles: If this role is Hybrid, there will be an expectation"]:
            self.assertIsNone(wm(text), text)
        self.assertIn(role_family("Software Dev Engineer I, Amazon University Talent Acquisition", ["java"], ["java"])[0], TECH_FAMILIES)
        self.assertEqual(role_family("Salesforce Marketing Cloud Consultant", ["salesforce"], ["salesforce"])[0], "salesforce")
        self.assertEqual(role_family("SAP_BTP_RAP_ABAP_Cloud Assistant Manager", ["sap_abap", "sap_btp"], ["sap_abap", "sap_btp"])[0], "sap")
        self.assertEqual(role_family("Payroll Manager", ["sap", "sap_successfactors"], ["sap", "sap_successfactors"])[0], "non_tech")

    def test_kratika_review_of_update_12(self):
        from app.intel import ontology
        from app.intel.rules import role_family

        def eng(text):
            return extract(JobInput(title="X", description=text))["engagement"]["value"]

        def wm(text):
            return extract(JobInput(title="X", description=text))["work_model"]["value"]
        for text in ["Only open to applicants who can be engaged on a W-2 basis. 1099 contractors and Corp-to-Corp "
                     "arrangements will not be considered for this position.",
                     "Provide feedback to junior designers and freelancers as needed",
                     "interview and recommend new hires and independent contractors",
                     "Support annual 1099 preparation and filing activities",
                     "Salaries for part-time roles will be prorated", "Whether you need a part-time position or a place to grow",
                     "Seasonal Support Driver"]:
            self.assertIsNone(eng(text), text)
        self.assertEqual(eng("This is a 1099 independent contractor role."), "freelance")
        self.assertEqual(eng("Independent Contractor | Part-Time | USD 700 Monthly"), "freelance")
        # regression found by Kratika
        self.assertEqual(wm("Full-time. Must hold an active RN license. Day shift, on-site."), "onsite")
        self.assertIsNone(wm("demonstrations for customers, primarily remotely and occasionally on-site."))
        # Kratika's decision: "Remote or Hybrid" = remote
        self.assertEqual(wm("Location: United States or Canada (Remote/Hybrid)"), "remote")
        self.assertEqual(wm("This role may be remote or hybrid."), "remote")
        self.assertEqual(wm("Hybrid work schedule (Monday & Friday remote; Tuesday-Thursday in-office)"), "hybrid")
        # software titles keep software; .NET is software, not Dynamics; AI as a domain word is not an AI job
        for title, skills, want in [("Senior Software Engineer", ["python", "java", "aws", "docker", "kubernetes"], "software_engineering"),
                                    ("Director, Software Engineering", ["aws", "azure", "gcp"], "software_engineering"),
                                    (".Net Software Developer", ["dotnet"], "software_engineering"),
                                    ("Developer", ["dotnet", "csharp", "sql"], "software_engineering"),
                                    ("Lead Data Engineer - Python, AWS, Snowflake, AI", ["spark", "snowflake"], "data_engineering"),
                                    ("Mobile Engineer - AI Finance Agent", ["kotlin", "ios"], "software_engineering"),
                                    ("AI Engineer", [], "data_science_ai"),
                                    ("Software Developer", ["salesforce", "sf_apex", "sf_lwc"], "salesforce")]:
            self.assertEqual(role_family(title, skills, skills)[0], want, title)
        # defense "SAP" = Special Access Program
        self.assertNotIn("sap", ontology.find_skills("Must hold an active TS/SCI clearance with SAP access."))
        self.assertIn("sap", ontology.find_skills("SAP S/4HANA and SAP FICO experience."))

    def test_dedup_by_source(self):
        from app.intel import dedup
        I = dedup.Item
        keys = dedup.cluster([I(1, "Acme", "Cashier", None, location_raw="Austin, TX", source="greenhouse"),
                              I(2, "Acme", "Cashier", None, location_raw="Austin, TX", source="greenhouse"),
                              I(3, "Acme", "Cashier", None, location_raw="Austin, TX", source="linkedin"),
                              I(4, "Acme", "Cashier", "R9", location_raw="Austin, TX", source="greenhouse"),
                              I(5, "Acme", "Cashier", "R9", location_raw="Dallas, TX", source="greenhouse")])
        self.assertNotEqual(keys[1], keys[2])  # same source: two openings
        self.assertEqual(keys[1], keys[3])  # copy on another source: one opening
        self.assertEqual(keys[4], keys[5])  # same requisition ID: one opening
        self.assertEqual(len(set(keys.values())), 3)

    def test_kratika_review_of_update_14(self):
        from app.intel import ontology
        from app.intel.rules import role_family

        def o(title="X", d="", **kw):
            return extract(JobInput(title=title, description=d, **kw))
        self.assertEqual(o(d="Independent contractors worldwide welcome.")["engagement"]["value"], "freelance")
        for text in ["You will work on hybrid and electric vehicles.", "Lead hybrid renewable energy projects.",
                     "This is a hybrid IC/management role.", "deploy customer-hosted or hybrid components",
                     "Familiarity with remote and hybrid workforce models",
                     "advise on employment matters such as remote work, leave and benefits"]:
            self.assertIsNone(o(d=text)["work_model"]["value"], text)
        self.assertEqual(o(d="100 % Remote, kein Hybrid-Kompromiss")["work_model"]["value"], "remote")
        for text in ["Completed apprenticeship or equivalent training/qualification",
                     "developing clinical apprenticeship opportunities across the trust",
                     "You bring a background as a freelancer or agency designer.",
                     "Benefits\navailable for this temporary role may include the following:",
                     "Avantages : mutuelle, contrat permanent, prime annuelle"]:
            self.assertIsNone(o(d=text)["engagement"]["value"], text)
        self.assertEqual(o("Summer Internship - Finance", "This is a full-time role.")["engagement"]["value"], "internship")
        self.assertEqual(o("Co-op, Human Resources", "Full-time schedule.")["engagement"]["value"], "internship")
        self.assertEqual(o("PT Air Ramp Supervisor", "Great job.")["engagement"]["value"], "part_time")
        self.assertIsNone(o("Physical Therapist (PT)", "Great job.")["engagement"]["value"])
        self.assertEqual(o("Senior SDE, Amazon Tax", "Must have AWS, Docker and Kubernetes.")["role_family"]["value"],
                         "software_engineering")
        self.assertEqual(o("Mobile UI Designer", "Figma.")["role_family"]["value"], "product_design")
        self.assertEqual(o("Components Engineer", "Design components.",
                           tags="Manufacturing, Mechanical, & Electrical, components")["role_family"]["value"], "other_engineering")
        self.assertEqual(o("Embedded Software Engineer", "C++.", tags="Manufacturing, Mechanical")["role_family"]["value"],
                         "software_engineering")
        self.assertEqual(role_family("Senior Tax Administrator", ["salesforce"], ["salesforce"])[0], "non_tech")
        self.assertEqual(role_family("Systems Administrator", [], [])[0], "it_support_infra")
        self.assertNotIn("sap", ontology.find_skills("Must pass DOT drug test. SAP (Substance Abuse Professional) process."))
        self.assertEqual(o("Privacy Counsel", "Advise on privacy laws in APAC region.")["eligible_countries"], [])
        self.assertEqual([c["value"] for c in o(d="Remote anywhere, including India.")["eligible_countries"]], ["anywhere", "india"])
        # Agent 3 needs "anywhere" even when it is limited to the company's countries (it adds its own note)
        self.assertIn("anywhere", [c["value"] for c in o(d="Work from anywhere in the countries where we have a legal presence.")["eligible_countries"]])

    def test_kratika_review_of_update_15(self):
        from app.intel.rules import role_family

        def o(d, title="X"):
            return extract(JobInput(title=title, description=d))
        self.assertIsNone(o("[Not open to C2C or 1099]")["engagement"]["value"])
        self.assertIsNone(o("Grow long-term contract value with key accounts")["engagement"]["value"])
        self.assertIsNone(o("Hybrid work arrangements are not available.")["work_model"]["value"])
        self.assertEqual(o("A remote working environment is not an option.")["work_model"]["value"], "onsite")
        for text in ["Migrate a hybrid monolith/microservices architecture", "greenfield or hybrid transformation programs",
                     "Scrum, Kanban, or a hybrid", "Experience across on-prem, hybrid, and public cloud", "hybrid and cloud deployments",
                     "regardless of whether the role is designated as on-site, hybrid or remote."]:
            self.assertIsNone(o(text)["work_model"]["value"], text)
        for text in ["Hybrid (3 days in office)", "This is a hybrid position based in London.", "Location: London - Hybrid",
                     "London (hybrid)", "Workplace: Hybrid", "Contract role, hybrid.", "You will work in a hybrid setting.",
                     "This role is hybrid.", "Hybrid\nBangalore", "Free team lunch on in-office days"]:
            self.assertEqual(o(text)["work_model"]["value"], "hybrid", text)
        for title, want in [("Content Strategist / UGC Engineer", "non_tech"), ("Healthcare Support/Security Oversight", "non_tech"),
                            ("IT Systems Support Specialist", "it_support_infra"),
                            ("Information System Security Officer", "security"), ("Unarmed Security Officer", "non_tech"),
                            ("Growth & Demand Generation Manager", "non_tech")]:
            self.assertEqual(role_family(title, ["salesforce"], ["salesforce"])[0], want, title)
        for title, want in [("Senior DevOps Engineer (Data Platforms)", "devops_cloud"),
                            ("Java, Angular & GCP Tech Lead", "software_engineering"),
                            ("Solution Architect (.NET / Azure)", "software_engineering"), ("Cloud Engineer (AWS)", "devops_cloud")]:
            self.assertEqual(o("Azure, AWS, GCP.", title)["role_family"]["value"], want, title)



class RateRules20(unittest.TestCase):
    """rules-20 (Kratika, 26 Nov): rate ranges without a second currency sign or with a unit after each amount."""

    def rate(self, text):
        return extract(JobInput(title="Developer", description=text))["commercial"]["value"]

    def test_kratika_cases(self):
        for text in ["$60-70/hr", "USD 60-70 per hour", "$60/hr - $70/hr"]:
            r = self.rate(text)
            self.assertEqual((r["min"], r["max"], r["currency"], r["period"]), (60.0, 70.0, "USD", "hour"), text)

    def test_single_rate_unchanged(self):
        r = self.rate("$60/hr")
        self.assertEqual((r["min"], r["max"], r["period"]), (60.0, None, "hour"))
        self.assertEqual(self.rate("Rate: $65/hour")["min"], 65.0)
        self.assertEqual(self.rate("$25 an hour")["period"], "hour")
        r = self.rate("$75/hr W2 or $85/hr C2C")  # two separate rates, not a range
        self.assertEqual((r["min"], r["max"]), (75.0, None))

    def test_ranges_unchanged(self):
        for text, want in [("$60 - $70 per hour", (60.0, 70.0, "hour")), ("$60–$70/hr", (60.0, 70.0, "hour")),
                           ("Pay: $18.50-$22.75/hr", (18.5, 22.75, "hour")),
                           ("$120,000 - $150,000 per year", (120000.0, 150000.0, "year")),
                           ("$120k - $150k", (120000.0, 150000.0, "year")), ("€60k-€80k a year", (60000.0, 80000.0, "year")),
                           ("£500 per day", (500.0, None, "day"))]:
            r = self.rate(text)
            self.assertEqual((r["min"], r["max"], r["period"]), want, text)

    def test_k_on_the_second_amount_and_no_fake_ranges(self):
        r = self.rate("$60-80k")
        self.assertEqual((r["min"], r["max"], r["period"]), (60000.0, 80000.0, "year"))
        self.assertEqual(self.rate("$100k - 120k annually")["max"], 120000.0)
        self.assertIsNone(self.rate("Salary: $120,000 - 2026 budget")["max"])  # a year number is not the top of a range
        self.assertIsNone(self.rate("$50 - 100 employees"))
        self.assertIsNone(self.rate("We raised $20M in 2024"))

    def test_hours_are_not_the_top_of_a_range(self):
        """Kratika, 27 Nov: a second number without currency after "$25/hr", or followed by hours / days / ..., is not a rate."""
        self.assertIsNone(self.rate("$25 - 40 hours per week"))  # no unit on $25 and 40 is hours: no rate, not 25-40
        self.assertIsNone(self.rate("$500 - 6 months"))
        for text in ["$25/hr - 40 hours per week", "$25 per hour - 40 hrs/week",
                     "$25/hr - 40/week", "$30/hr, 6 months contract", "$40 per hour - 12 months"]:
            r = self.rate(text)
            self.assertEqual((r["min"], r["max"]), (float(text[1:3]), None), text)
            self.assertEqual(r["period"], "hour", text)

    def test_perks_are_not_the_rate(self):
        """27 Nov, job 312247 (VEG): "$2,500/year travel stipend" was taken as the pay rate."""
        veg = ("- Competitive compensation, including base (Pay Range: $18.50-$44) and 401K match\n"
               "Full-time credentialed VEGgies receive a $2,500/year travel stipend. "
               "Full-time uncredentialed VEGgies receive a $1,000/year travel stipend.")
        # rules-24: the labelled range with no unit is hourly now ($18.50-44/hr, as the other VEG posts say); the
        # $2,500 / $1,000 travel stipends are still never the rate
        r = self.rate(veg)
        self.assertEqual((r["min"], r["max"], r["period"]), (18.5, 44.0, "hour"))
        for text in ["$1,000/year relocation allowance", "Bonus: $10,000 per year", "Sign-on bonus of $5,000/year"]:
            self.assertIsNone(self.rate(text), text)
        for text, want in [("Sign-on bonus of $5,000/year. Pay $40/hr", (40.0, None, "hour")),
                           ("$60/hr plus annual bonus", (60.0, None, "hour")), ("$60/hr, bonus eligible", (60.0, None, "hour")),
                           ("$120,000 - $150,000 per year + bonus", (120000.0, 150000.0, "year")),
                           ("- Annual base salary range: $70,000.00 - $80,000.00\n- Bonus eligible", (70000.0, 80000.0, "year")),
                           ("Summary Pay Range: $122,400- $165,600\nRelocation assistance available",
                            (122400.0, 165600.0, "year")),
                           ("Competitive compensation ($25/hr-$44/hr), including base and 401K match. "
                            "$2,500/year travel stipend.", (25.0, 44.0, "hour"))]:
            r = self.rate(text)
            self.assertEqual((r["min"], r["max"], r["period"]), want, text)

    def test_kratika_17c_review(self):
        """Kratika, 27 Nov (17d): a unit on both amounts keeps the range; hourly / daily perks only for pay-like words."""
        for text, want in [("$25/hr-44/hr", (25.0, 44.0, "hour")), ("$18.50/hr - 44/hr", (18.5, 44.0, "hour")),
                           ("$45/hr relocation assistance available", (45.0, None, "hour")),
                           ("$70/hr DOE referral bonus program", (70.0, None, "hour")),
                           ("$600/day, sign-on bonus available", (600.0, None, "day"))]:
            r = self.rate(text)
            self.assertEqual((r["min"], r["max"], r["period"]), want, text)
        for text in ["$500/day per diem", "$30/hr travel stipend", "$25/hr tuition reimbursement",
                     "$5,000/year sign-on bonus", "$10,000 per year relocation bonus", "$5,000 sign-on bonus"]:
            self.assertIsNone(self.rate(text), text)
        r = self.rate("$25/hr - 40/week")  # different units: not a range
        self.assertEqual((r["min"], r["max"], r["period"]), (25.0, None, "hour"))

    def test_ranges_without_second_currency_still_ranges(self):
        for text, want in [("$30 - 35 an hour", (30.0, 35.0)), ("$18.50 - 44 per hour", (18.5, 44.0)),
                           ("$60-70/hr", (60.0, 70.0)), ("$60/hr - $70/hr", (60.0, 70.0))]:
            r = self.rate(text)
            self.assertEqual((r["min"], r["max"], r["period"]), want + ("hour",), text)


class CurrencyRules21(unittest.TestCase):
    """rules-21 (Kratika, 27 Nov): INR / LPA / lakh / crore, and the currency of a bare "$" from the job country.
    Cases are real lines from production JDs (currency_check, 27 Nov)."""

    def rate(self, text, country=None):
        c = extract(JobInput(title="Developer", description=text, country=country))["commercial"]["value"]
        return None if c is None else (c["min"], c["max"], c["currency"], c["period"])

    def test_rupees(self):
        for text, want in [("Salary: ₹450,000 – ₹1,250,000 / year", (450000.0, 1250000.0, "INR", "year")),
                           ("Pay Range*: ₹1,875,000 – ₹2,625,000 INR Annually", (1875000.0, 2625000.0, "INR", "year")),
                           ("full time contract, ₹1500000-2600000 INR/annually", (1500000.0, 2600000.0, "INR", "year")),
                           ("Salary: ₹12,50,000 per annum", (1250000.0, None, "INR", "year")),
                           ("Monthly Compensation: INR 35,000–45,000 per month (INR 4.2–5.4 LPA)",
                            (35000.0, 45000.0, "INR", "month"))]:
            self.assertEqual(self.rate(text, "India"), want, text)

    def test_lpa_and_lakh(self):
        for text, want in [("Salary Budget:₹25–28 LPA", (2500000.0, 2800000.0)), ("Salary: 7.80 LPA to 9 LPA", (780000.0, 900000.0)),
                           ("Salary: Upto 6-7.8 LPA", (600000.0, 780000.0)), ("Salary: Upto 12 LPA", (1200000.0, None)),
                           ("The compensation range for this position is $40-56 LPA.", (4000000.0, 5600000.0)),
                           ("CTC: 15 lakhs per annum", (1500000.0, None))]:
            self.assertEqual(self.rate(text, "India"), want + ("INR", "year"), text)

    def test_indian_numbers_that_are_not_pay(self):
        for text in ["- Coverage Amount: ₹6 lakhs annually.", "- Health Insurance of up to 7 lacs for self, spouse",
                     "A record of carrying a quarterly quota of ₹50 lakh or more", "Rexel in India, is a fully owned INR 800 cr + subsidiary",
                     "targeting USD 2–3 million (approximately INR 20–25 crore)", "INR 2.7 Cr of saving",
                     "Familiarity with UART/RS232/RS422", "#LI-RS1", "We raised $1500000 in seed funding",
                     "closing fiscal 2026 with $1,000,000 revenue"]:
            self.assertIsNone(self.rate(text, "India"), text)

    def test_dollar_by_country_and_prefix(self):
        for text, country, want in [("Salary: $46,000 - $54,000", "Canada", "CAD"), ("Guaranteed salary of $89,600 incl. super", "Australia", "AUD"),
                                    ("Salary: NZD $160,000–$210,000 base", "New Zealand", "NZD"),
                                    ("Annual base salary of CAD $80,000 - $100,000", "United States", "CAD"),
                                    ("Pay: C$45/hr", None, "CAD"), ("A$120,000 per year", None, "AUD"), ("S$6,000 per month", None, "SGD"),
                                    ("US$50/hr", "Canada", "USD"), ("$60-70/hr", "United States", "USD"), ("$60-70/hr", None, "USD"),
                                    ("$60-70/hr", "India", "USD"), ("$60-70/hr", "Mexico", "USD"), ("£55,000 per year", "Canada", "GBP")]:
            self.assertEqual(self.rate(text, country)[2], want, (text, country))

    def test_production_review_27_nov(self):
        """rules21_check on production: Sonio 418665, Schneider 410713."""
        sonio = ("Salary: $180,000k - $230,000k + 50% in comission (% of global ARR, uncapped)\n"
                 "Health Insurance (Medical plan, vision, dental) - up to $30,000 per year + FSA & HSA\n"
                 "Life Insurance - covering 2 times your salary, up to $200k")
        self.assertEqual(self.rate(sonio, "United States"), (180000.0, 230000.0, "USD", "year"))
        for text in ["Health Insurance (Medical plan, vision, dental) - up to $30,000 per year + FSA & HSA",
                     "Life Insurance - covering 2 times your salary, up to $200k"]:
            self.assertIsNone(self.rate(text, "United States"), text)
        self.assertEqual(self.rate("Hourly rate: CAD22/hour", "United States"), (22.0, None, "CAD", "hour"))
        self.assertEqual(self.rate("Salary $120k, plus health insurance"), (120000.0, None, "USD", "year"))
        self.assertIsNone(self.rate("Arcade22/hour"))  # a code inside a word is not a currency
        schneider = ("Schneider Electric is a \u20ac40 billion global revenue company. As an impact maker you will grow. "
                     "For this Slovakia based position, the expected pay range is from EUR 34.000 per year.")
        self.assertEqual(self.rate(schneider, "Canada"), (34000.0, None, "EUR", "year"))  # far "revenue" does not count
        self.assertEqual(self.rate("Salary: \u20ac45.000 - \u20ac55.000 per year"), (45000.0, 55000.0, "EUR", "year"))
        self.assertEqual(self.rate("$18.50/hr"), (18.5, None, "USD", "hour"))  # decimals stay decimals

    def test_store_passes_country(self):
        from types import SimpleNamespace
        try:
            from app.intel.store import input_hash, to_input
        except ImportError:  # no SQLAlchemy here
            self.skipTest("SQLAlchemy not installed")
        fields = dict(title="Dev", company="X", description="Salary: $46,000 - $54,000", location_raw=None, countries_allowed=None,
                      workplace_type=None, job_type=None, employment_type=None, seniority=None, salary_min=None,
                      salary_max=None, currency=None, salary_period=None, tags=None, posted_at=None, source="greenhouse")
        ca, us = SimpleNamespace(country="Canada", **fields), SimpleNamespace(country="United States", **fields)
        self.assertEqual(to_input(ca).country, "Canada")
        self.assertNotEqual(input_hash(ca), input_hash(us))  # a new country rebuilds the object (currency may change)


class BugFixes27Nov(unittest.TestCase):
    """rules-22: the 2 cases left from rules-21 (Kratika, 27 Nov)."""

    def rate(self, text, country=None):
        c = extract(JobInput(title="Developer", description=text, country=country))["commercial"]["value"]
        return None if c is None else (c["min"], c["max"], c["currency"], c["period"])

    def test_code_after_amount(self):
        self.assertEqual(self.rate("Salary:2,000,000 - 2,500,000 INR/year (DOE)", "India"), (2000000.0, 2500000.0, "INR", "year"))
        self.assertEqual(self.rate("Rate: 150 USD per hour"), (150.0, None, "USD", "hour"))
        self.assertEqual(self.rate("Pay Range*: \u20b91,875,000 \u2013 \u20b92,625,000 INR Annually", "India"),
                         (1875000.0, 2625000.0, "INR", "year"))  # sign before still read by the main rule
        for text in ["We have 800 INR crore revenue", "approximately INR 20\u201325 crore", "2026 USD funding round",
                     "Version 3 EUR"]:
            self.assertIsNone(self.rate(text), text)

    def test_bonus_a_few_words_before(self):
        self.assertIsNone(self.rate("Competitive salary plus bonus opportunities of up to $12,000 annually", "Australia"))
        self.assertIsNone(self.rate("Annual performance bonus potential up to $15,000 per year"))
        for text, want in [("Bonus eligible, Salary: $120,000 per year", (120000.0, None, "USD", "year")),
                           ("Sign-on bonus of $5,000/year. Pay $40/hr", (40.0, None, "USD", "hour")),
                           ("$60/hr plus annual bonus", (60.0, None, "USD", "hour"))]:
            self.assertEqual(self.rate(text), want, text)


class RulesUpdate30Nov(unittest.TestCase):
    """rules-23 (30 Nov, from the unknown-skills and unparsed-money reports)."""

    def rate(self, text):
        c = extract(JobInput(title="Developer", description=text))["commercial"]
        v = c and c.get("value")
        return v and (v["min"], v["max"], v["currency"], v["period"])

    def test_hourly_daily_weekly_monthly_words(self):
        for text, want in [("$45 USD hourly", (45.0, None, "USD", "hour")),
                           ("Pay: $45-55 USD hourly", (45.0, 55.0, "USD", "hour")),
                           ("45 USD hourly", (45.0, None, "USD", "hour")),
                           ("$600 daily", (600.0, None, "USD", "day")),
                           ("$1,200 weekly", (1200.0, None, "USD", "week")),
                           ("$8,000 monthly", (8000.0, None, "USD", "month")),
                           ("$95,000 yearly", (95000.0, None, "USD", "year"))]:
            self.assertEqual(self.rate(text), want, text)

    def test_gross_before_the_unit(self):
        for text, want in [("$4,500 gross per month", (4500.0, None, "USD", "month")),
                           ("$25 - $30 gross per hour", (25.0, 30.0, "USD", "hour")),
                           ("$60,000 gross per annum", (60000.0, None, "USD", "year")),
                           ("$25 pre-tax per hour", (25.0, None, "USD", "hour")),
                           ("4,000 EUR gross per month", (4000.0, None, "EUR", "month"))]:
            self.assertEqual(self.rate(text), want, text)

    def test_perks_with_the_new_words_stay_perks(self):
        for text in ["$50 monthly stipend", "$100 daily per diem", "$500 monthly allowance"]:
            self.assertIsNone(self.rate(text), text)

    def test_new_skills(self):
        found = ontology.find_skills("Git, NoSQL, PowerShell, IaC, RBAC, SLOs, cloud-native apps")
        for sid in ("git", "nosql", "powershell", "iac", "rbac", "sre", "cloud_native"):
            self.assertIn(sid, found, sid)
        self.assertNotIn("terraform", found)  # "IaC" alone is not Terraform any more
        self.assertIn("iac", ontology.find_skills("infrastructure-as-code with Pulumi"))
        self.assertIn("terraform", ontology.find_skills("IaC with Terraform"))


class RulesUpdate1Dec(unittest.TestCase):
    """1 Dec (rules-24): Kratika's list after rules-23."""

    def wm(self, text, title="Engineer"):
        return extract(JobInput(title=title, company="X", description=text))["work_model"]["value"]

    def eng(self, text, title="Consultant"):
        return extract(JobInput(title=title, company="X", description=text))["engagement"]["value"]

    def test_onsite_in_a_place(self):
        for text in ["Onsite in Austin, TX.", "Location: On-site in San Jose, CA", "This job is onsite at our Dallas office.",
                     "Work will be on-site at the main hospital.", "On site in New York City 5 days a week"]:
            self.assertEqual(self.wm(text), "onsite", text)

    def test_onsite_in_a_place_not_for_visits_or_lowercase_words(self):
        for text in ["You may occasionally be onsite at our Austin office.", "Interviews onsite in Austin, TX.",
                     "Training onsite in Chicago during week one.", "Support onsite in case of escalations."]:
            self.assertIsNone(self.wm(text), text)
        self.assertEqual(self.wm("Hybrid - 3 days onsite in Austin, TX."), "hybrid")  # hybrid still wins

    def test_german_praktika_in_requirements_is_not_internship(self):
        for text in ["Erste Erfahrungen durch Praktika im Consulting-Umfeld sind wünschenswert.",
                     "Du hast idealerweise Praktika oder eine Werkstudententätigkeit im IT-Bereich absolviert.",
                     "Abgeschlossenes Studium; Erfahrungen aus Praktika von Vorteil."]:
            self.assertIsNone(self.eng(text), text)

    def test_ey_consultant_351802(self):
        """Kratika's example: a requirement line, not an internship."""
        self.assertIsNone(self.eng("Erste relevante Praxiserfahrung in Form von Praktika für Consultants beziehungsweise "
                                   "2–5 Jahre relevante Berufserfahrung für Senior Consultants",
                                   title="(Senior) Consultant EY-Parthenon | Portfolio Strategy (w/m/d)"))

    def test_hospital_manager_353095_onsite_comes_from_not_remote(self):
        """Kratika's example: onsite is right, from "this is not a remote position"; "on the floor" alone gives nothing."""
        line = "When on the floor, you're consistently available, accessible, and approachable; this is not a remote position"
        self.assertEqual(self.wm(line, title="Hospital Manager - Calabasas, CA"), "onsite")
        self.assertIsNone(self.wm("When on the floor, you're consistently available, accessible, and approachable."))

    def test_real_praktikum_stays_internship(self):
        self.assertEqual(self.eng("Wir bieten ein Praktikum für 6 Monate ab März."), "internship")
        self.assertEqual(self.eng("Als Praktikant (m/w/d) unterstützt du unser Team."), "internship")
        self.assertEqual(self.eng("Details below.", title="Praktikum Consulting (m/w/d)"), "internship")


class Rules24Money(unittest.TestCase):
    """1 Dec (rules-24, unparsed-money report on live data)."""

    def rate(self, text):
        from app.intel.rules import commercial_from_text

        r = commercial_from_text(text)
        return None if r is None else (r["min"], r["max"], r["currency"], r["period"])

    def test_unit_glued_to_the_next_word(self):
        self.assertEqual(self.rate("Pay Structure: $30.00 per hourWeekly Bonus: Additional $100 bonus"),
                         (30.0, None, "USD", "hour"))
        self.assertEqual(self.rate("Average Weekly Pay: $1,200 – $1,500 per weekPay Structure: Paid on all miles"),
                         (1200.0, 1500.0, "USD", "week"))
        self.assertIsNone(self.rate("$30 per hours of training"))  # lower case after the unit: still a word

    def test_labelled_amount_without_a_unit_is_hourly(self):
        for text, want in [("Pay Rate: $16.50", (16.5, None, "USD", "hour")),
                           ("Compensation: $35 - $50\nWork Requirements: US Citizen", (35.0, 50.0, "USD", "hour")),
                           ("Pay Range: $42.5 What's the Job?", (42.5, None, "USD", "hour")),
                           ("Estimated Min Rate: $50.00 |  Estimated Max Rate: $65.00", (50.0, None, "USD", "hour"))]:
            self.assertEqual(self.rate(text), want, text)

    def test_no_guess_without_a_label_or_outside_the_band(self):
        for text in ["We have $45 in snacks budget", "Salary: $1200", "Compensation: $250 referral bonus for every hire",
                     "Rate: $9 cpm", "Pay: $45 per load", "Compensation: $35 - $50 per stop", "Pay: $5"]:
            self.assertIsNone(self.rate(text), text)
        self.assertEqual(self.rate("Salary: $85,000"), (85000.0, None, "USD", "year"))  # unchanged (rules-20)


class Rules24SalaryLabelAndItalian(unittest.TestCase):
    """1 Dec (Kratika): no hourly guess after "Salary:"; Italian RAL / annua lorda salaries."""

    def rate(self, text):
        from app.intel.rules import commercial_from_text

        r = commercial_from_text(text)
        return None if r is None else (r["min"], r["max"], r["currency"], r["period"])

    def test_salary_label_is_not_an_hourly_guess(self):
        for text in ["Salary: $120", "Salary Range: $35 - $50", "Salary: $16.50"]:
            self.assertIsNone(self.rate(text), text)
        self.assertEqual(self.rate("Pay Rate: $16.50"), (16.5, None, "USD", "hour"))  # other labels unchanged
        self.assertEqual(self.rate("Salary: $85,000"), (85000.0, None, "USD", "year"))

    def test_italian_ral(self):
        for text, want in [("RAL 35.000 €", (35000.0, None, "EUR", "year")),
                           ("RAL: 30.000-35.000 € a seconda dell'esperienza", (30000.0, 35000.0, "EUR", "year")),
                           ("Retribuzione annua lorda da € 30.000 a € 40.000", (30000.0, 40000.0, "EUR", "year")),
                           ("Offriamo tra 28.000 e 32.000 euro lordi annui", (28000.0, 32000.0, "EUR", "year")),
                           ("RAL 30-35k, contratto a tempo indeterminato", (30000.0, 35000.0, "EUR", "year")),
                           ("Inquadramento CCNL, RAL 45k + bonus", (45000.0, None, "EUR", "year"))]:
            self.assertEqual(self.rate(text), want, text)

    def test_not_italian_salary(self):
        for text in ["Paint the frame in RAL 9010 white", "RAL 35 years of history",
                     "Fatturato annuo lordo di 2.500.000 euro", "Retribuzione competitiva"]:
            self.assertIsNone(self.rate(text), text)


class Rules24PartTime(unittest.TestCase):
    """1 Dec (rules-24): part-time was the biggest engagement error in eval-auto on live data (60 of the wrong ones)."""

    def eng(self, text, title="Expert"):
        return extract(JobInput(title=title, company="X", description=text))["engagement"]["value"]

    def test_part_time_with_a_contract_word_is_a_contract(self):
        for text in ["Volt is looking for a Lead Generation Specialist (Outbound) part-time contractor to help.",
                     "Type:Contract / Part-time", "Type: Contract / Part-time",
                     "Engagement: Part-time, project-based expert evaluation work"]:
            self.assertEqual(self.eng(text), "contract", text)

    def test_only_the_same_sentence_counts(self):
        self.assertEqual(self.eng("Part-time role. Contract staff are not eligible for benefits."), "part_time")

    def test_part_time_as_an_option_is_no_value(self):
        for text in ["Perfect for those seeking part-time, flexible, or supplemental work",
                     "Consistent availability from Monday through Friday. Part-time shifts available.",
                     "We are open to conversations about part-time hours."]:
            self.assertIsNone(self.eng(text), text)

    def test_real_part_time_stays(self):
        self.assertEqual(self.eng("This is a part-time position, 20 hours per week."), "part_time")
        self.assertEqual(self.eng("Part-Time Team Members"), "part_time")
