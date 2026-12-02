"""
USAspending.gov contract awards (Agent 4 news source 2, 2 Dec): parsing a real response shape, matching, saving,
and P from a contract award. No network (a fake session answers).

    python -m unittest tests.test_usaspending -v
"""

import unittest
from datetime import date, datetime, timezone
from unittest import mock

from app.demand import usaspending as us

TODAY = date(2026, 12, 2)


def row(name, amount, start, desc="IT SUPPORT SERVICES", gid="CONT_AWD_X", award="A1"):
    # the shape USAspending answered with on 2 Dec 2026 (spending_by_award)
    return {"internal_id": 1, "Award ID": award, "Recipient Name": name, "Recipient UEI": "C47BNA8GM833",
            "Award Amount": amount, "Start Date": start, "End Date": "2027-05-16", "Awarding Agency": "Department of X",
            "Description": desc, "NAICS": {"code": "541512", "description": "COMPUTER SYSTEMS DESIGN SERVICES"},
            "PSC": {"code": "DA01", "description": "IT AND TELECOM"}, "generated_internal_id": gid,
            "Last Modified Date": "2026-11-30 06:05:11"}


class Pure(unittest.TestCase):
    def test_body_sorts_new_first(self):
        b = us.body(date(2026, 11, 25), TODAY, 2)
        self.assertEqual((b["sort"], b["order"], b["page"]), ("Start Date", "desc", 2))
        self.assertEqual(b["filters"]["naics_codes"]["require"][0], "541511")
        self.assertEqual(b["filters"]["award_amounts"], [{"lower_bound": us.MIN_AMOUNT}])

    def test_parse_keeps_new_and_big_awards_only(self):
        res = [row("ACCENTURE FEDERAL SERVICES LLC", 259955070.51, "2026-11-28", "VA SERVICENOW ITSM SUPPORT",
                   gid="CONT_AWD_36C10B26F0033_3600"),
               row("SMALL CO", 50_000, "2026-11-29"),
               row("BOOZ ALLEN HAMILTON INC", 714873470.23, "2024-05-01")]  # a modification of an old award
        awards, older = us.parse(res, date(2026, 11, 25))
        self.assertTrue(older)
        self.assertEqual([a["recipient"] for a in awards], ["ACCENTURE FEDERAL SERVICES LLC"])
        a = awards[0]
        self.assertEqual((a["start"], a["family"], a["amount"]), (date(2026, 11, 28), "servicenow", 259955070.51))
        self.assertEqual(a["url"], "https://www.usaspending.gov/award/CONT_AWD_36C10B26F0033_3600")

    def test_family_only_when_clear(self):
        self.assertEqual(us.family_of("SAP S/4HANA MIGRATION"), "sap")
        self.assertEqual(us.family_of("CLOUD HOSTING SERVICES"), "devops_cloud")
        self.assertIsNone(us.family_of("SALESFORCE AND SERVICENOW SUPPORT"))  # two areas: company-wide
        self.assertIsNone(us.family_of("DATA CENTER SUPPORT SERVICES (DCSS)"))

    def test_match_by_entity_key(self):
        awards, _ = us.parse([row("ACCENTURE FEDERAL SERVICES LLC", 2e6, "2026-11-30"),
                              row("Unknown Corp", 2e6, "2026-11-30")], date(2026, 11, 25))
        out = us.match(awards, {"accenture federal services"})
        self.assertEqual([a["company_key"] for a in out], ["accenture federal services"])

    def test_fetch_pages_until_older_and_stops_on_429(self):
        class Resp:
            def __init__(self, code, data=None):
                self.status_code, self._d, self.text = code, data, ""

            def json(self):
                return self._d

        pages = [Resp(200, {"results": [row("A Co", 2e6, "2026-12-01")], "page_metadata": {"hasNext": True}}),
                 Resp(200, {"results": [row("B Co", 2e6, "2026-11-26"), row("C Co", 2e6, "2026-11-01")],
                            "page_metadata": {"hasNext": True}}),
                 Resp(200, {"results": [row("never asked", 2e6, "2026-11-30")]})]
        session = mock.Mock()
        session.post.side_effect = pages
        out = us.fetch(date(2026, 11, 25), TODAY, session=session, log=lambda *_: None, sleep=lambda *_: None)
        self.assertEqual([a["recipient"] for a in out], ["A Co", "B Co"])
        self.assertEqual(session.post.call_count, 2)
        session = mock.Mock()
        session.post.return_value = Resp(429)
        self.assertEqual(us.fetch(date(2026, 11, 25), TODAY, session=session, log=lambda *_: None), [])


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "mongomock not installed")
class Store(MongoTestCase):
    def test_store_is_idempotent_and_off_by_default(self):
        awards, _ = us.parse([row("ACCENTURE FEDERAL SERVICES LLC", 3e6, "2026-11-28", "SERVICENOW", award="A1"),
                              row("ACCENTURE FEDERAL SERVICES LLC", 5e6, "2026-11-28", "SERVICENOW", award="A2")],
                             date(2026, 11, 25))
        matched = us.match(awards, {"accenture federal services"})
        with self.assertRaises(us.UsaSpendingError):
            us.store(matched, TODAY)
        with mock.patch("app.demand.usaspending.enabled", return_value=True):
            self.assertEqual(us.store(matched, TODAY, log=lambda *_: None), {"new": 1, "updated": 1, "unchanged": 0})
            self.assertEqual(us.store(matched, TODAY, log=lambda *_: None), {"new": 0, "updated": 0, "unchanged": 2})
        [sig] = list(self.c1["demand_signals"].find())
        self.assertEqual((sig["signal_type"], sig["role_family"], sig["source"], sig["metrics"]["amount"]),
                         ("contract_award", "servicenow", "usaspending", 8e6))
        self.assertEqual(sorted(sig["evidence"]["award_ids"]), ["A1", "A2"])
        from app.demand import project

        p = project.p_score([sig], "servicenow", TODAY)
        self.assertEqual(p["p"], 90.0)  # a contract naming the area: full strength
        self.assertIn("US federal contract", project.describe(p))

    def test_daily_does_nothing_while_off(self):
        self.assertIsNone(us.run_daily(log=lambda *_: None, today=TODAY))


if __name__ == "__main__":
    unittest.main()
