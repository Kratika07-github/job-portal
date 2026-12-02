"""
Press releases in SEC 8-K filings (EX-99, 2 Dec): what a release is about (pure), reading it in the same request,
and saving its kind, skill area and headline. No network.

    python -m unittest tests.test_edgar_release -v
"""

import unittest
from datetime import date

from app.demand import edgar, release
from tests.test_demand_edgar import FakeResponse, FakeSession

EX99 = """<html><body>
<p align="center"><img src="logo.jpg"></p>
<p><b>Exhibit 99.1</b></p>
<p><b>FOR IMMEDIATE RELEASE</b></p>
<p style="text-align:center"><b>Acme Federal Wins $40 Million Contract to Modernize&nbsp;Army ServiceNow Platform</b></p>
<p><i>Five-year award expands Acme's federal practice</i></p>
<p>RESTON, Va., Dec. 1, 2026 -- (BUSINESS WIRE) -- Acme Federal today announced it was awarded a contract by the
U.S. Army to modernize its IT service management platform on ServiceNow.</p>
<p>Media contact: press@acme.com</p>
</body></html>"""


def kind(headline, body="Some text follows here about the company and the news of today."):
    return release.classify(f"<p>{headline}</p><p>NEW YORK, Dec. 1, 2026 -- {body}</p>")


class Classify(unittest.TestCase):
    def test_real_shaped_exhibit(self):
        out = release.classify(EX99)
        self.assertEqual(out["headline"], "Acme Federal Wins $40 Million Contract to Modernize Army ServiceNow Platform")
        self.assertEqual((out["kind"], out["family"]), ("contract_award", "servicenow"))

    def test_kinds_from_headlines(self):
        cases = {
            "Globex Selected by State of Ohio for Medicaid System Task Order": "contract_award",
            "Inside information: IQM Quantum Computers Plc has received a new order for an IQM Radiance": "contract_award",
            "Initech to Acquire DataCo for $1.2 Billion": "acquisition",
            "Umbrella Completes Migration of Core Banking to the Cloud": "migration",
            "Hooli Opens New Delivery Center in Hyderabad, to Hire 2,000": "expansion",
            "Pied Piper Raises $80 Million in Series C Funding": "funding",
            "Stark Industries and Wayne Corp Announce Strategic Alliance": "material_agreement",
            "Vandelay Launches AI Agent Platform for Retail": "product_launch",
            "Cyberdyne Appoints Jane Doe as Chief Technology Officer": "leadership_change",
        }
        for head, want in cases.items():
            self.assertEqual(kind(head)["kind"], want, head)

    def test_two_line_headline_is_joined(self):
        out = release.classify("<p>Exhibit 99.1</p><p>Blackbaud Announces Repurchase of 8 Million Shares Directly from"
                               "</p><p>Its Founder</p><p>CHARLESTON, S.C., Dec. 1, 2026 -- text</p>")
        self.assertEqual(out["headline"], "Blackbaud Announces Repurchase of 8 Million Shares Directly from Its Founder")
        self.assertIsNone(out["kind"])

    def test_headline_start_on_its_own_line(self):
        for first, rest, want in (("CrowdStrike to", "Acquire Zscaler, Bringing Network Security to Falcon",
                                   "CrowdStrike to Acquire Zscaler, Bringing Network Security to Falcon"),
                                  ("Research Solutions", "to Join KnowledgeWorks Global in All-Cash Acquisition",
                                   "Research Solutions to Join KnowledgeWorks Global in All-Cash Acquisition"),
                                  ("NEWS", "Acme Opens New Delivery Center in Pune", "Acme Opens New Delivery Center in Pune")):
            out = release.classify(f"<p>{first}</p><p>{rest}</p><p>AUSTIN, Texas, Dec. 1, 2026 -- text</p>")
            self.assertEqual(out["headline"], want)

    def test_never_news_for_sales(self):
        for head in ("Welgemda Receives Traditional Approval as the First Treatment for LGMD2I",
                     "Vaxcyte Announces Positive Topline Results from Phase 2 Study", "Legence Announces Amendment and Upsizing of Revolving Credit Facility to $550 Million",
                     "Blackbaud Announces Repurchase of 8 Million Shares", "Acme Reports Third Quarter 2026 Financial Results", "Acme Declares Quarterly Dividend",
                     "Acme Announces Pricing of $500 Million Senior Notes Offering",
                     "Acme to Host Investor Day and Launch New Strategy", "Acme Raises Full-Year Guidance",
                     "Acme Awarded Best Place to Work"):
            self.assertIsNone(kind(head)["kind"], head)

    def test_first_sentence_only_when_headline_is_silent(self):
        out = kind("Acme Corporation Provides Business Update",
                   "Acme today announced it has been awarded a five-year contract by the Department of Energy. "
                   "Acme earlier reported earnings.")
        self.assertEqual(out["kind"], "contract_award")

    def test_family_only_when_one_is_named(self):
        self.assertEqual(kind("Acme Launches SAP S/4HANA Migration Service")["family"], "sap")
        self.assertIsNone(kind("Acme Launches Salesforce and ServiceNow Practice")["family"])
        self.assertIsNone(kind("Acme Opens New Office in Austin")["family"])


def filing_bytes(items, exhibit=EX99, padding=0):
    head = "<SEC-HEADER>\n" + "".join(f"ITEM INFORMATION:\t\t{t}\n" for t in items) + "</SEC-HEADER>\n"
    body = (head + "<DOCUMENT>\n<TYPE>8-K\n<TEXT>\n" + "main document " * 2000 + "</TEXT>\n</DOCUMENT>\n"
            + "<DOCUMENT>\n<TYPE>EX-99.1\n<SEQUENCE>2\n<TEXT>\n" + exhibit + "\n</TEXT>\n</DOCUMENT>\n").encode()
    body += b"<DOCUMENT>\n<TYPE>GRAPHIC\n" + b"x" * padding
    return FakeResponse(chunks=[body[i:i + 8192] for i in range(0, len(body), 8192)])


SIX_K_COVER = """<html><body><p>SECURITIES AND EXCHANGE COMMISSION</p><p>Washington, D.C. 20549</p><p>FORM 6-K</p>
<p>REPORT OF FOREIGN PRIVATE ISSUER</p><p>Pursuant to Rule 13a-16 or 15d-16 of the Securities Exchange Act of 1934</p>
<p>For the month of December 2026</p><p>Commission File Number 001-16139</p><p>WIPRO LIMITED</p>
<p>(Exact name of Registrant as specified in its charter)</p>
<p>Indicate by check mark whether the registrant files annual reports under cover of Form 20-F or Form 40-F.</p>
<p>Form 20-F &#9746; Form 40-F &#9744;</p></body></html>"""
WIPRO_RELEASE = """<p>Wipro Selected by European Bank for Multi-Year Cloud Transformation Engagement</p>
<p>Bengaluru, India \u2013 December 1, 2026: Wipro Limited today announced it has been selected by a leading
European bank to transform its core platforms on Microsoft Azure.</p>"""


def six_k_bytes(cover, exhibit=None):
    head = "<SEC-HEADER>\nCONFORMED SUBMISSION TYPE:\t6-K\n</SEC-HEADER>\n"
    body = head + "<DOCUMENT>\n<TYPE>6-K\n<TEXT>\n" + cover + "\n</TEXT>\n</DOCUMENT>\n"
    if exhibit:
        body += "<DOCUMENT>\n<TYPE>EX-99.1\n<TEXT>\n" + exhibit + "\n</TEXT>\n</DOCUMENT>\n"
    body = body.encode()
    return FakeResponse(chunks=[body[i:i + 8192] for i in range(0, len(body), 8192)])


class SixK(unittest.TestCase):
    INDEX = """Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
6-K         WIPRO LTD                                                     1123799     20261201    edgar/data/1123799/0001123799-26-000077.txt
6-K         INFOSYS LTD                                                   1067491     20261201    edgar/data/1067491/0001067491-26-000088.txt
"""

    def scan(self, wipro, infosys):
        day = date(2026, 12, 1)
        routes = {edgar.index_url(day): FakeResponse(text=self.INDEX),
                  edgar.BASE + "edgar/data/1123799/0001123799-26-000077.txt": wipro,
                  edgar.BASE + "edgar/data/1067491/0001067491-26-000088.txt": infosys}
        c = edgar.Client("Ziventra Test test@example.com", session=FakeSession(routes), sleep=lambda s: None)
        return edgar.scan(c, [day], {"wipro": "Wipro", "infosys": "Infosys"}, log=lambda _: None)

    def test_release_in_exhibit_or_in_the_6k_itself(self):
        found = self.scan(six_k_bytes(SIX_K_COVER, WIPRO_RELEASE),
                          six_k_bytes("<p>Infosys Expands Delivery Center in Mysuru to Hire 3,000</p>"
                                      "<p>Bengaluru, India \u2013 December 1, 2026: text</p>"))
        by = {f.company_key: f for f in found}
        self.assertEqual(by["wipro"].signals(), [("contract_award", "devops_cloud")])
        self.assertEqual(by["wipro"].headline, "Wipro Selected by European Bank for Multi-Year Cloud Transformation Engagement")
        self.assertEqual(by["infosys"].signals(), [("expansion", None)])

    def test_cover_then_news_in_the_6k_itself(self):
        cover = SIX_K_COVER.replace("<p>Indicate", "<p>Sea Containers, 18 Upper Ground</p><p>London SE1 9GL</p>"
                                    "<p>(Address of principal executive office)</p><p>Indicate").replace(
            "</body></html>", "<p>\u200bIndicate by check mark if the registrant is submitting the Form 6-K in paper as "
                              "permitted by Regulation S-T Rule 101(b)(1): ___</p>")
        out = release.classify(cover + "<p>WPP Wins Global Media Account of Acme Brands</p><p>LONDON, Dec. 1, 2026 -- text</p>")
        self.assertEqual((out["headline"], out["kind"]), ("WPP Wins Global Media Account of Acme Brands", None))

    def test_cover_only_or_results_is_nothing(self):
        found = self.scan(six_k_bytes(SIX_K_COVER),
                          six_k_bytes(SIX_K_COVER, "<p>Infosys Limited Results for the Third Quarter of Fiscal 2027</p>"))
        self.assertEqual([f.signals() for f in found], [[]] * len(found))


class Reading(unittest.TestCase):
    def client(self, resp):
        return edgar.Client("Ziventra Test test@example.com", session=FakeSession({"u": resp}), sleep=lambda s: None)

    def test_reads_release_in_the_same_request_and_stops(self):
        resp = filing_bytes(["Other Events", "Financial Statements and Exhibits"], padding=3_000_000)
        c = self.client(resp)
        header, text = c.get_filing("u", lambda h: edgar.wants_release(edgar.parse_items(h)))
        self.assertIn("Other Events", header)
        self.assertIn("Army ServiceNow", text)
        self.assertEqual(c.requests, 1)
        self.assertTrue(resp.closed)

    def test_no_release_for_earnings_or_leadership_only(self):
        self.assertFalse(edgar.wants_release(["2.02", "7.01", "9.01"]))
        self.assertFalse(edgar.wants_release(["5.02", "9.01"]))
        self.assertTrue(edgar.wants_release(["8.01", "9.01"]))
        header, text = self.client(filing_bytes(["Results of Operations and Financial Condition", "Other Events"])
                                   ).get_filing("u", lambda h: edgar.wants_release(edgar.parse_items(h)))
        self.assertIsNone(text)

    def test_release_kind_replaces_the_vague_item(self):
        f = edgar.Filing(form="8-K", company="ACME", cik="1", filed="2026-12-01", path="edgar/data/1/x.txt",
                         signal_types=["material_agreement", "leadership_change"], release_kind="contract_award",
                         family="servicenow")
        self.assertEqual(f.signals(), [("leadership_change", None), ("contract_award", "servicenow")])
        f.release_kind = None
        self.assertEqual(f.signals(), [("material_agreement", None), ("leadership_change", None)])


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "mongomock not installed")
class Saving(MongoTestCase):
    def run_store(self, filings):
        from unittest import mock

        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: "true"}):
            return edgar.store(filings, today=date(2026, 12, 2), log=lambda *_: None)

    def filing(self, items=("8.01",), acc="0000000001-26-000001", **release_fields):
        f = edgar.Filing(form="8-K", company="ACME FEDERAL INC", cik="1", filed="2026-12-01",
                         path=f"edgar/data/1/{acc}.txt", company_key="acme federal", items=list(items))
        f.signal_types = edgar.signal_types(f.items)
        for k, v in release_fields.items():
            setattr(f, k, v)
        return f

    def test_release_saved_for_its_skill_area_with_headline_and_p(self):
        from app.demand import project

        f = self.filing(headline="Acme Federal Wins $40M ServiceNow Contract", release_kind="contract_award",
                        family="servicenow")
        self.assertEqual(self.run_store([f])["new"], 1)
        self.assertEqual(self.run_store([f])["unchanged"], 1)
        [row] = list(self.c1["demand_signals"].find())
        self.assertEqual((row["signal_type"], row["role_family"], row["metrics"]["headlines"]),
                         ("contract_award", "servicenow", ["Acme Federal Wins $40M ServiceNow Contract"]))
        p = project.p_score([row], "servicenow", date(2026, 12, 2))
        self.assertEqual(p["p"], 90.0)
        self.assertIn('contract award: "Acme Federal Wins $40M ServiceNow Contract"', project.describe(p))

    def test_filing_saved_before_is_read_again(self):
        self.run_store([self.filing(items=("1.01",))])  # as on 1 Dec: material_agreement, no headline
        new = self.filing(items=("1.01",), headline="Acme Wins Navy Contract", release_kind="contract_award")
        self.assertEqual(self.run_store([new]), {"new": 1, "updated": 0, "unchanged": 0})
        [row] = list(self.c1["demand_signals"].find())  # the old reading is gone: one filing, one signal
        self.assertEqual((row["signal_type"], row["metrics"]["headlines"]), ("contract_award", ["Acme Wins Navy Contract"]))

    def test_credit_facility_or_buyback_taken_back(self):
        self.run_store([self.filing(items=("1.01", "2.03", "9.01"))])
        self.assertEqual(list(self.c1["demand_signals"].find()), [])  # a loan agreement: never saved
        self.run_store([self.filing(items=("1.01",), acc="0000000001-26-000002")])
        buyback = self.filing(items=("1.01",), acc="0000000001-26-000002",
                              headline="Acme Announces Repurchase of 8 Million Shares")
        self.run_store([buyback])
        self.assertEqual(list(self.c1["demand_signals"].find()), [])

if __name__ == "__main__":
    unittest.main()
