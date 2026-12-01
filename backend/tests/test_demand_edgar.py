"""
Agent 4 SEC EDGAR reader (read only): index and header parsing, item mapping, matching, request spacing. No network.

    python -m unittest tests.test_demand_edgar -v
"""

import unittest
from datetime import date

from app.demand import edgar

INDEX = """Description:           Daily Index of EDGAR Dissemination Feed by Form Type
Last Data Received:    November 25, 2026
Comments:              webmaster@sec.gov

Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
10-Q        SOME OTHER CO                                                 1111111     20261125    edgar/data/1111111/0001111111-26-000001.txt
8-K         ACCENTURE PLC                                                 1467373     20261125    edgar/data/1467373/0001467373-26-000123.txt
8-K/A       Salesforce, Inc.                                              1108524     20261125    edgar/data/1108524/0001108524-26-000045.txt
8-K         UNTRACKED HOLDINGS INC                                        2222222     20261125    edgar/data/2222222/0002222222-26-000009.txt
SC 13D      ACCENTURE PLC                                                 1467373     20261125    edgar/data/1467373/0001467373-26-000124.txt
"""

HEADER_ACN = """<SEC-HEADER>0001467373-26-000123.hdr.sgml : 20261125
ACCESSION NUMBER:\t\t0001467373-26-000123
CONFORMED SUBMISSION TYPE:\t8-K
ITEM INFORMATION:\t\tCompletion of Acquisition or Disposition of Assets
ITEM INFORMATION:\t\tFinancial Statements and Exhibits
FILED AS OF DATE:\t\t20261125
"""
HEADER_CRM = """<SEC-HEADER>
CONFORMED SUBMISSION TYPE:\t8-K/A
ITEM INFORMATION:\t\tDeparture of Directors or Certain Officers; Election of Directors; Appointment of Certain Officers: Compensatory Arrangements of Certain Officers
ITEM INFORMATION:\t\tRegulation FD Disclosure
"""
HEADER_EARNINGS = """<SEC-HEADER>
ITEM INFORMATION:\t\tResults of Operations and Financial Condition
"""


class FakeResponse:
    def __init__(self, status=200, text="", chunks=()):
        self.status_code, self.text, self._chunks, self.closed = status, text, list(chunks), False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=8192):
        yield from self._chunks

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, routes):
        self.routes, self.headers, self.calls = routes, {}, []

    def get(self, url, timeout=None, stream=False):
        self.calls.append(url)
        return self.routes.get(url, FakeResponse(404))


def header_response(text, tail=b"\n<DOCUMENT>\n" + b"x" * 500_000):
    body = (text + "</SEC-HEADER>\n").encode() + tail
    return FakeResponse(chunks=[body[i:i + 8192] for i in range(0, len(body), 8192)])


class Parsing(unittest.TestCase):
    def test_index_keeps_only_8k_rows(self):
        rows = edgar.parse_index(INDEX)
        self.assertEqual([(r.form, r.company) for r in rows],
                         [("8-K", "ACCENTURE PLC"), ("8-K/A", "Salesforce, Inc."), ("8-K", "UNTRACKED HOLDINGS INC")])
        self.assertEqual(rows[0].cik, "1467373")
        self.assertEqual(rows[0].filed, "2026-11-25")
        self.assertEqual(rows[0].path, "edgar/data/1467373/0001467373-26-000123.txt")

    def test_index_ignores_text_before_the_dashes(self):
        self.assertEqual(edgar.parse_index("8-K   X CORP   1   20261125   edgar/data/1/x.txt\n"), [])

    def test_items_from_titles(self):
        self.assertEqual(edgar.parse_items(HEADER_ACN), ["2.01", "9.01"])
        self.assertEqual(edgar.parse_items(HEADER_CRM), ["5.02", "7.01"])

    def test_signal_types(self):
        self.assertEqual(edgar.signal_types(["2.01", "9.01"]), ["acquisition"])
        self.assertEqual(edgar.signal_types(["1.01", "5.02"]), ["material_agreement", "leadership_change"])
        self.assertEqual(edgar.signal_types(["2.02"]), [])

    def test_index_url_by_quarter(self):
        self.assertEqual(edgar.index_url(date(2026, 11, 25)),
                         "https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/form.20261125.idx")
        self.assertTrue(edgar.index_url(date(2026, 3, 31)).endswith("/2026/QTR1/form.20260331.idx"))

    def test_filing_page_url(self):
        f = edgar.parse_index(INDEX)[0]
        self.assertEqual(f.url, "https://www.sec.gov/Archives/edgar/data/1467373/000146737326000123/"
                                "0001467373-26-000123-index.htm")


class UserAgent(unittest.TestCase):
    def test_refuses_without_email(self):
        for bad in (None, "", "Ziventra", "varsha@example.com"):
            with self.assertRaises(edgar.EdgarError):
                edgar.check_user_agent(bad)

    def test_accepts_name_and_email(self):
        self.assertEqual(edgar.check_user_agent(" Ziventra Varsha varsha@example.com "),
                         "Ziventra Varsha varsha@example.com")


class Scan(unittest.TestCase):
    DAY = date(2026, 11, 25)

    def client(self, routes, sleeps=None):
        t = [0.0]
        return edgar.Client("Ziventra Test test@example.com", session=FakeSession(routes),
                            sleep=lambda s: (sleeps.append(s) if sleeps is not None else None, t.__setitem__(0, t[0] + s)),
                            clock=lambda: t[0])

    def routes(self):
        base = edgar.BASE
        return {
            edgar.index_url(self.DAY): FakeResponse(text=INDEX),
            base + "edgar/data/1467373/0001467373-26-000123.txt": header_response(HEADER_ACN),
            base + "edgar/data/1108524/0001108524-26-000045.txt": header_response(HEADER_CRM),
        }

    def test_matches_tracked_companies_only(self):
        c = self.client(self.routes())
        found = edgar.scan(c, [self.DAY], {"accenture": "Accenture", "salesforce": "Salesforce"}, log=lambda _: None)
        self.assertEqual([(f.company_key, f.signal_types) for f in found],
                         [("accenture", ["acquisition"]), ("salesforce", ["leadership_change"])])
        # untracked company's filing never fetched; SC 13D never fetched
        self.assertFalse(any("2222222" in u for u in c.session.calls))
        self.assertEqual(c.requests, 3)

    def test_without_signal_type_dropped_unless_all_items(self):
        routes = self.routes()
        routes[edgar.BASE + "edgar/data/1467373/0001467373-26-000123.txt"] = header_response(HEADER_EARNINGS)
        found = edgar.scan(self.client(routes), [self.DAY], {"accenture": "Accenture"}, log=lambda _: None)
        self.assertEqual(found, [])
        routes[edgar.BASE + "edgar/data/1467373/0001467373-26-000123.txt"] = header_response(HEADER_EARNINGS)
        found = edgar.scan(self.client(routes), [self.DAY], {"accenture": "Accenture"}, all_items=True,
                           log=lambda _: None)
        self.assertEqual(found[0].items, ["2.02"])

    def test_missing_index_day_is_skipped(self):
        logs = []
        found = edgar.scan(self.client({}), [date(2026, 11, 28)], {"accenture": "A"}, log=logs.append)
        self.assertEqual(found, [])
        self.assertIn("no index", logs[0])

    def test_header_read_stops_early(self):
        resp = header_response(HEADER_ACN)
        total = len(resp._chunks)
        c = self.client({"u": resp})
        text = c.get_header("u")
        self.assertIn("Completion of Acquisition", text)
        self.assertTrue(resp.closed)
        self.assertGreater(total, 10)  # a big filing; only the first chunk was needed

    def test_requests_are_spaced(self):
        sleeps = []
        c = self.client(self.routes(), sleeps)
        edgar.scan(c, [self.DAY], {"accenture": "A", "salesforce": "S"}, log=lambda _: None)
        self.assertEqual(len(sleeps), 2)  # 3 requests, a wait before the 2nd and 3rd
        self.assertTrue(all(abs(s - edgar.MIN_INTERVAL) < 1e-9 for s in sleeps))

    def test_429_stops(self):
        c = self.client({edgar.index_url(self.DAY): FakeResponse(429)})
        with self.assertRaises(edgar.EdgarError):
            edgar.scan(c, [self.DAY], {"accenture": "A"}, log=lambda _: None)


class Cli(unittest.TestCase):
    def test_no_user_agent_exit_2(self):
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = edgar.main(["--date", "2026-11-25", "--company", "Accenture", "--user-agent", ""])
        self.assertEqual(code, 2)
        self.assertIn("User-Agent", err.getvalue())


if __name__ == "__main__":
    unittest.main()
