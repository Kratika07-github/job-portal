"""Agent 3 (Offshore Feasibility) tests. No database: python -m unittest tests.test_eligibility -v"""

import unittest

from app.eligibility.assess import assess
from app.eligibility.settings import Business


def run(description, title="Software Engineer", **job):
    return assess({"title": title, "company": "Acme", "description": description, **job})


class Classification(unittest.TestCase):
    def check(self, r, label, **dims):
        self.assertEqual(r["classification"], label, r["reasons"])
        for name, status in dims.items():
            self.assertEqual(r["dimensions"][name]["status"], status, (name, r["dimensions"][name]))

    # --- the six examples from the plan
    def test_plan_1_remote_india_c2c(self):
        self.check(run("Remote, open to candidates in India. 6 month contract, C2C ok."), "Eligible",
                   geography="confirmed_yes", engagement="confirmed_yes")

    def test_plan_2_us_only_c2c(self):
        r = run("Remote (US only). Contract, C2C accepted.")
        self.check(r, "Restricted", geography="confirmed_no", engagement="confirmed_yes")

    def test_plan_3_worldwide_w2_only(self):
        self.check(run("Remote worldwide. W2 only, no C2C."), "Restricted", geography="confirmed_yes", engagement="confirmed_no")

    def test_plan_4_citizenship(self):
        self.check(run("Remote contract, C2C ok. Must be a US citizen."), "Restricted", legal="confirmed_no")

    def test_plan_5_nothing_said(self):
        r = run("We are building great products. Python, AWS.")
        self.check(r, "Unconfirmed", geography="unknown", engagement="unknown")
        self.assertEqual(r["next_question"], "Is this role open to a remote team based in India?")

    def test_plan_6_hipaa(self):
        r = run("Remote anywhere. Contractors welcome. You will work with PHI under HIPAA.")
        self.check(r, "Review", legal="review")
        self.assertIn("HIPAA", r["next_question"])

    # --- geography
    def test_onsite_is_no(self):
        self.check(run("This role is on-site in Austin, TX. Contract."), "Restricted", geography="confirmed_no")

    def test_hybrid_is_no(self):
        self.check(run("Hybrid, 3 days a week in office. Contract."), "Restricted", geography="confirmed_no")

    def test_api_workplace_onsite(self):
        r = run("Contract, C2C ok.", workplace_type="onsite")  # 3.2: only the ATS field says onsite = soft no
        self.check(r, "Location limited", geography="unknown")
        self.assertIn("onsite", r["dimensions"]["geography"]["soft_no"][0])
        self.assertIn("would a team working from India be considered", r["next_question"])

    def test_work_authorization(self):
        self.check(run("Remote. You must be authorized to work in the US."), "Restricted", geography="confirmed_no")

    def test_local_only(self):
        self.check(run("Remote contract. Locals only."), "Restricted", geography="confirmed_no")

    def test_api_country_list_us(self):
        r = run("Remote contract, C2C ok.", countries_allowed="USA Only")  # "Only" is written in the field itself
        self.check(r, "Restricted", geography="confirmed_no")

    def test_api_country_list_worldwide(self):
        r = run("Remote contract, C2C ok.", countries_allowed="Worldwide")
        self.check(r, "Eligible", geography="confirmed_yes")

    def test_only_india_is_yes(self):
        r = run("Remote, India only. Freelance.")
        self.assertEqual(r["dimensions"]["geography"]["status"], "confirmed_yes")

    def test_weak_worldwide_ignored_when_no(self):
        r = run("We are a worldwide leader in payments. Remote (US only). Contract.")
        self.assertEqual(r["dimensions"]["geography"]["status"], "confirmed_no")
        self.assertEqual(r["classification"], "Restricted")

    def test_strong_yes_and_no_conflict(self):
        r = run("Work from anywhere. Candidates must be located in the United States. Contract, C2C ok.")
        self.check(r, "Review", geography="conflicting_evidence")

    def test_remote_unstated_countries_note(self):
        r = run("Fully remote role. Contract, C2C ok.")
        g = r["dimensions"]["geography"]
        self.assertEqual(g["status"], "unknown")
        self.assertTrue(any("countries allowed" in n for n in g["notes"]))
        self.assertEqual(r["classification"], "Likely")  # 3.2: remote + contract / C2C, countries not stated

    def test_no_sponsorship_alone_is_note(self):
        r = run("Remote anywhere. Contractors welcome. We do not offer visa sponsorship.")
        self.assertEqual(r["classification"], "Eligible")
        self.assertTrue(any("sponsorship" in n for n in r["dimensions"]["geography"]["notes"]))

    # --- jobs located in India (Ziventra delivers from India)
    def test_india_hybrid_contract_is_eligible(self):
        r = run("Hybrid role in our Pune office. Contract.", countries_allowed="India", workplace_type="hybrid")
        self.check(r, "Eligible", geography="confirmed_yes")
        self.assertTrue(r["india_based"])

    def test_india_onsite_permanent_is_eligible(self):  # 3.2 (Kratika, 30 Nov): India jobs are Ziventra's to fill
        r = run("Full time.", location_raw="Bengaluru, Karnataka", workplace_type="onsite", job_type="full_time")
        self.check(r, "Eligible", geography="confirmed_yes")
        self.assertIn("located in India; engagement permanent", r["reasons"][0])

    def test_india_country_field(self):
        r = run("On-site. Contract.", country="India")
        self.check(r, "Eligible", geography="confirmed_yes")

    def test_india_job_but_us_work_authorization_conflicts(self):
        r = run("Contract. Must be authorized to work in the US.", countries_allowed="India")
        self.assertEqual(r["dimensions"]["geography"]["status"], "conflicting_evidence")

    def test_location_country_is_not_a_remote_rule(self):
        r = run("Contract, C2C ok.", countries_allowed="United States")
        g = r["dimensions"]["geography"]
        self.assertEqual(g["status"], "unknown")
        self.assertTrue(any("located in" in n for n in g["notes"]))
        self.assertFalse(r["india_based"])

    def test_remote_us_country_list_is_no(self):
        r = run("Contract, C2C ok.", countries_allowed="United States", workplace_type="remote")
        self.check(r, "Location limited", geography="unknown")  # 3.2: the source field alone is a soft no

    # --- 26 Nov real cases (Reddit 352196, Airwallex 351631, Verkada 353012)
    def test_anywhere_limited_to_company_countries(self):
        r = run("Don't live near one of our offices? You can apply to work remotely in any country in which we have a "
                "physical presence. Contract, C2C ok.")
        g = r["dimensions"]["geography"]
        self.assertEqual(g["status"], "unknown")
        self.assertTrue(any("presence" in n for n in g["notes"]))
        self.assertEqual(r["classification"], "Unconfirmed")

    def test_engagement_from_privacy_text_ignored(self):
        intel = {"work_model": {"value": "remote"}, "restrictions": {}, "contracting_open": {},
                 "eligible_countries": [{"value": "india", "source": "rule", "evidence": "candidates in India"}],
                 "engagement": {"value": "freelance", "evidence": "evaluate your application for employment or an "
                                "independent contractor role, as applicable. We will not sell your personal information"}}
        r = assess({"title": "Dev", "description": ""}, intel=intel)
        self.assertEqual(r["dimensions"]["engagement"]["status"], "unknown")
        self.assertEqual(r["classification"], "Likely")  # 3.2: open to India, engagement not stated

    def test_asia_in_company_blurb_is_not_india(self):
        r = run("Our financial infrastructure spans North America, Europe and Asia-Pacific. Full time.", workplace_type="onsite")
        self.check(r, "Location limited", geography="unknown")  # Asia-Pacific is not India; onsite only from the field

    def test_asia_timezone_is_not_india(self):
        r = run("Collaborate across teams in the US (PST) and SE Asia time zones. On-site press checks. "
                "You must be independently authorized to work in the U.S.")
        self.check(r, "Restricted", geography="confirmed_no")

    def test_weak_worldwide_alone_is_not_yes(self):
        r = run("We are a worldwide leader in payments. Contract, C2C ok.")
        self.assertEqual(r["dimensions"]["geography"]["status"], "unknown")

    def test_apac_hiring_is_yes(self):
        r = run("We are hiring remote engineers across APAC. Contract.")
        self.assertEqual(r["dimensions"]["geography"]["status"], "confirmed_yes")

    # --- engagement
    def test_no_agencies(self):
        self.check(run("Remote worldwide. No agencies please."), "Restricted", engagement="confirmed_no")

    def test_vendors_welcome(self):
        r = run("Remote, APAC. Implementation partners welcome.")
        self.check(r, "Eligible", engagement="confirmed_yes")

    def test_permanent_asks_for_contract(self):
        r = run("Remote anywhere in the world. Full-time permanent position.")
        self.check(r, "Unconfirmed", geography="confirmed_yes", engagement="unknown")
        self.assertIn("direct-hire", r["next_question"])

    def test_internship_is_no(self):
        r = run("Remote worldwide internship.", title="Software Intern", job_type="internship")
        self.assertEqual(r["dimensions"]["engagement"]["status"], "confirmed_no")

    def test_contract_type_does_not_cancel_w2(self):
        r = run("Remote worldwide. 12 month contract, W2 only.")
        self.assertEqual(r["dimensions"]["engagement"]["status"], "confirmed_no")

    def test_c2c_and_no_c2c_conflict(self):
        r = run("Remote anywhere. C2C accepted for senior roles. No agencies.")
        self.check(r, "Review", engagement="conflicting_evidence")

    def test_settings_accept_permanent(self):
        biz = Business(accepted_engagements=frozenset({"contract", "permanent"}))
        r = assess({"title": "Dev", "description": "Remote anywhere in the world. Full-time permanent."}, business=biz)
        self.assertEqual(r["classification"], "Eligible")

    # --- legal
    def test_clearance(self):
        self.check(run("Remote contract, C2C ok. Active Secret clearance required."), "Restricted", legal="confirmed_no")

    def test_green_card(self):
        self.check(run("Remote. Contract. USC/GC only."), "Restricted", legal="confirmed_no")

    def test_itar(self):
        self.check(run("Remote worldwide, contractors welcome. Position subject to ITAR."), "Restricted", legal="confirmed_no")

    def test_fedramp_review(self):
        self.check(run("Remote anywhere. Contractors welcome. FedRAMP environment."), "Review", legal="review")

    def test_data_residency_review(self):
        self.check(run("Remote worldwide, C2C ok. Data must remain in the US."), "Review", legal="review")

    def test_legal_absence_is_unknown(self):
        r = run("Remote, India ok. Contract.")
        self.assertEqual(r["dimensions"]["legal"]["status"], "unknown")

    def test_restricted_beats_review(self):
        r = run("Remote. US citizens only. HIPAA.")
        self.assertEqual(r["classification"], "Restricted")
        self.assertIsNone(r["next_question"])

    # --- delivery / commercial (notes only)
    def test_travel_and_timezone_notes(self):
        r = run("Remote anywhere, contractors welcome. 25% travel. Must overlap 4 hours with EST time zone.")
        self.assertEqual(r["classification"], "Eligible")
        notes = " ".join(r["dimensions"]["delivery"]["notes"])
        self.assertIn("travel", notes)
        self.assertIn("timezone", notes)

    def test_rate_hourly(self):
        r = run("Remote anywhere. C2C ok. $70-$80/hr.")
        self.assertEqual(r["dimensions"]["commercial"]["hourly_usd"], 70.0)

    def test_rate_from_api_yearly(self):
        r = run("Remote.", salary_min=104000, salary_max=120000, currency="USD", salary_period="year")
        self.assertEqual(r["dimensions"]["commercial"]["hourly_usd"], 50.0)

    def test_min_rate_note(self):
        biz = Business(min_hourly_usd=40)
        r = assess({"title": "Dev", "description": "Remote anywhere. C2C ok. $25/hr."}, business=biz)
        self.assertTrue(any("below" in n for n in r["dimensions"]["commercial"]["notes"]))
        self.assertEqual(r["classification"], "Eligible")  # notes only for now

    # --- inputs
    def test_reuses_given_intel(self):
        intel = {"work_model": {"value": "remote"}, "eligible_countries": [{"value": "india", "source": "rule", "evidence": "India ok"}],
                 "engagement": {"value": "contract", "evidence": "contract"}, "restrictions": {}, "contracting_open": {}}
        r = assess({"title": "Dev", "description": ""}, intel=intel)
        self.assertEqual(r["classification"], "Eligible")

    def test_empty_job(self):
        r = assess({})
        self.assertEqual(r["classification"], "Unconfirmed")

    def test_html_description(self):
        r = run("<p>Remote <b>worldwide</b> &mdash; contractors welcome.</p>")
        self.assertEqual(r["classification"], "Eligible")

    def test_string_posted_at(self):
        r = run("Remote anywhere. C2C ok.", posted_at="2026-11-20T10:00:00")
        self.assertEqual(r["classification"], "Eligible")


if __name__ == "__main__":
    unittest.main()


class Rules32Draft(unittest.TestCase):
    """3.2-draft (30 Nov, Kratika): reject only on a written restriction; soft no = "Location limited"; "Likely"."""

    check = Classification.check

    def label(self, description, **job):
        return run(description, **job)["classification"]

    def test_written_restrictions_still_restricted(self):
        for text in ["Remote. You must be a US citizen. Contract.", "Remote. W2 only.", "Contract. No C2C.",
                     "Remote. Must be authorized to work in the US.", "This role is on-site in our Austin office. Contract.",
                     "Internship program for students."]:
            self.assertEqual(self.label(text), "Restricted", text)

    def test_field_only_is_location_limited(self):
        self.assertEqual(self.label("Contract, C2C ok.", workplace_type="onsite"), "Location limited")
        self.assertEqual(self.label("Contract.", workplace_type="hybrid"), "Location limited")
        self.assertEqual(self.label("Contract, C2C ok.", countries_allowed="Germany", workplace_type="remote"),
                         "Location limited")

    def test_anywhere_text_vs_listing_is_review(self):
        # "work from anywhere" is often a perk: with a listing that points elsewhere, sales checks (Review)
        r = run("Remote, open to candidates anywhere in the world. Contract, C2C ok.",
                countries_allowed="United States", workplace_type="remote")
        self.check(r, "Review", geography="conflicting_evidence")
        r = run("Work from anywhere for 4 weeks a year. Contract.", workplace_type="onsite", location_raw="Limassol, Cyprus")
        self.assertEqual(r["classification"], "Review")

    def test_only_in_the_location_field_is_written(self):
        r = run("Remote. Contract, C2C ok.", location_raw="US Only", workplace_type="remote")
        self.check(r, "Restricted", geography="confirmed_no")

    def test_listing_outside_india_with_hipaa_is_location_limited(self):
        r = run("Remote contract. Comply with HIPAA regulations.", countries_allowed="United States", workplace_type="remote")
        self.assertEqual(r["classification"], "Location limited")
        self.assertTrue(any("hipaa" in x for x in r["reasons"]))

    def test_india_located_is_eligible_without_engagement(self):
        for desc in ("Senior Software Engineer. Great team.", "Full-time permanent role. Java."):
            r = run(desc, location_raw="Chennai, India", countries_allowed="India")
            self.assertEqual(r["classification"], "Eligible", desc)
            self.assertIn("located in India", r["reasons"][0])
        self.assertEqual(run("Internship in Pune.", location_raw="Pune, India")["classification"], "Restricted")
        self.assertEqual(run("No agencies please.", location_raw="Pune, India")["classification"], "Restricted")

    def test_likely(self):
        self.assertEqual(self.label("Fully remote. 6 month contract."), "Likely")
        self.assertEqual(self.label("Remote, open to candidates in India. Great team."), "Likely")
        self.assertEqual(self.label("Remote, open to candidates in India. Full-time permanent role."), "Unconfirmed")
        self.assertEqual(self.label("Fully remote. Great team."), "Unconfirmed")  # neither side confirmed

    def test_india_jobs_unchanged(self):
        self.assertEqual(self.label("Hybrid role in our Pune office. Contract.", countries_allowed="India",
                                    workplace_type="hybrid"), "Eligible")

    def test_labels_and_version(self):
        from app.eligibility.assess import ASSESS_VERSION, LABELS

        self.assertEqual(ASSESS_VERSION, "3.2-draft")
        self.assertEqual(LABELS[0], "Eligible")
        self.assertIn("Location limited", LABELS)
