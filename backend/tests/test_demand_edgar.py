"""
Agent 4 SEC EDGAR reader (read only): index and header parsing, item mapping, matching, request spacing. No network.

    python -m unittest tests.test_demand_edgar -v
"""

import unittest
from datetime import date, datetime, timezone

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

    def test_503_is_retried_once_then_the_day_is_skipped(self):
        """1 Dec: SEC answered 503 for one day's index and the whole run crashed."""
        busy = edgar.index_url(date(2026, 11, 28))
        routes = {**self.routes(), busy: FakeResponse(503)}
        logs, sleeps = [], []
        c = self.client(routes, sleeps)
        found = edgar.scan(c, [date(2026, 11, 28), self.DAY], {"accenture": "Accenture"}, log=logs.append)
        self.assertEqual([f.company_key for f in found], ["accenture"])  # the next day still read
        self.assertEqual(c.session.calls.count(busy), 2)  # tried twice
        self.assertIn(edgar.RETRY_WAIT, sleeps)
        self.assertIn("skipped, SEC busy (HTTP 503)", logs[0])

    def test_503_once_then_ok(self):
        class Flaky(FakeSession):
            def get(self, url, timeout=None, stream=False):
                self.calls.append(url)
                if self.calls.count(url) == 1:
                    return FakeResponse(503)
                return self.routes.get(url, FakeResponse(404))

        t = [0.0]
        c = edgar.Client("Ziventra Test test@example.com", session=Flaky(self.routes()),
                         sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        found = edgar.scan(c, [self.DAY], {"accenture": "Accenture"}, log=lambda _: None)
        self.assertEqual([f.signal_types for f in found], [["acquisition"]])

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


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "mongomock not installed")
class Store(MongoTestCase):
    """Saving filings (Kratika, 1 Dec): behind EDGAR_STORE_ENABLED (default off), idempotent by accession number."""

    def filing(self, acc="0001467373-26-000123", items=("2.01",), filed="2026-11-25", company="ACCENTURE PLC"):
        f = edgar.Filing(form="8-K", company=company, cik="1467373", filed=filed,
                         path=f"edgar/data/1467373/{acc}.txt", company_key=edgar.normalize_company(company),
                         items=list(items))
        f.signal_types = edgar.signal_types(f.items)
        return f

    def run_store(self, filings):
        from unittest import mock

        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: "true"}):
            return edgar.store(filings, today=date(2026, 11, 26), log=lambda *_: None)

    def rows(self):
        return list(self.c1["demand_signals"].find().sort("_id", 1))

    def test_off_by_default(self):
        from unittest import mock

        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: ""}):
            with self.assertRaises(edgar.EdgarError):
                edgar.store([self.filing()], log=lambda *_: None)
        self.assertEqual(self.rows(), [])

    def test_cli_store_refuses_while_off(self):
        import contextlib
        import io
        from unittest import mock

        err = io.StringIO()
        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: "false"}), contextlib.redirect_stderr(err):
            code = edgar.main(["--date", "2026-11-25", "--company", "Accenture", "--store",
                               "--user-agent", "Ziventra Test test@example.com"])
        self.assertEqual(code, 2)
        self.assertIn(edgar.STORE_FLAG, err.getvalue())

    def test_saved_once_per_accession(self):
        self.assertEqual(self.run_store([self.filing()]), {"new": 1, "updated": 0, "unchanged": 0})
        self.assertEqual(self.run_store([self.filing()]), {"new": 0, "updated": 0, "unchanged": 1})
        (row,) = self.rows()
        self.assertEqual((row["signal_type"], row["company_key"], row["role_family"], row["source"]),
                         ("acquisition", "accenture", None, "sec_edgar"))
        self.assertEqual(row["evidence"]["accessions"], ["0001467373-26-000123"])
        self.assertTrue(row["evidence"]["urls"][0].endswith("0001467373-26-000123-index.htm"))

    def test_second_filing_same_day_joins_the_row(self):
        self.run_store([self.filing()])
        out = self.run_store([self.filing(acc="0001467373-26-000124")])
        self.assertEqual(out, {"new": 0, "updated": 1, "unchanged": 0})
        (row,) = self.rows()
        self.assertEqual(sorted(row["evidence"]["accessions"]), ["0001467373-26-000123", "0001467373-26-000124"])

    def test_one_row_per_signal_type_and_no_row_without_one(self):
        self.run_store([self.filing(items=("1.01", "5.02", "9.01")), self.filing(acc="0001467373-26-000200",
                                                                                 items=("2.02",))])
        self.assertEqual(sorted(r["signal_type"] for r in self.rows()), ["leadership_change", "material_agreement"])

    def test_daily_run_off_does_nothing(self):
        from unittest import mock

        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: ""}):
            self.assertEqual(edgar.run_daily(log=lambda *_: None), {"skipped": f"{edgar.STORE_FLAG} is off"})
        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: "true", "SEC_USER_AGENT": "nobody"}):
            self.assertIn("SEC_USER_AGENT", edgar.run_daily(log=lambda *_: None)["skipped"])
        self.assertEqual(self.rows(), [])

    def test_daily_run_saves_and_never_raises(self):
        from unittest import mock

        self.c1["demand_companies"].insert_one({"_id": "accenture", "company": "Accenture"})
        day = date(2026, 11, 25)
        routes = {edgar.index_url(day): FakeResponse(text=INDEX),
                  edgar.BASE + "edgar/data/1467373/0001467373-26-000123.txt": header_response(HEADER_ACN)}
        client = edgar.Client("Ziventra Test test@example.com", session=FakeSession(routes), sleep=lambda s: None)
        with mock.patch.dict("os.environ", {edgar.STORE_FLAG: "true"}):
            out = edgar.run_daily(log=lambda *_: None, today=date(2026, 11, 26), client=client)
            self.assertEqual((out["filings"], out["new"]), (1, 1))
            boom = edgar.Client("Ziventra Test test@example.com", session=FakeSession({}), sleep=lambda s: None)
            with mock.patch.object(edgar, "scan", side_effect=RuntimeError("network down")):
                self.assertIn("network down", edgar.run_daily(log=lambda *_: None, client=boom)["error"])

    def test_news_shows_on_every_trigger_of_the_company(self):
        from app.routes import opportunities as api

        today = datetime.now(timezone.utc).date()
        f = self.filing(filed=today.isoformat())
        self.run_store([f])
        self.c1["demand_triggers"].insert_one({"_id": 1, "id": 1, "company_key": "accenture", "company": "Accenture",
                                               "role_family": "salesforce", "status": "detected", "metrics": {}})
        detail = api.get_opportunity(1)
        news = [s for s in detail["signals"] if s["source"] == "sec_edgar"]
        self.assertEqual([s["type"] for s in news], ["acquisition"])
        self.assertEqual(news[0]["evidence"]["accessions"], ["0001467373-26-000123"])
