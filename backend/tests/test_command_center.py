"""
Global Demand Command Center (plan section 9, 2 Dec): country on the opening ledger, the overview's numbers and
filters, and the new /v1/opportunities filters.

    python -m unittest tests.test_command_center -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone

from app.demand import command_center as cc
from app.demand import ledger
from tests import test_demand_store as base

TODAY = date(2026, 12, 20)


def row(fam="salesforce", cls=None, country=None, postings=1, sources="greenhouse"):
    return {"role_family": fam, "offshore_class": cls, "country": country, "posting_count": postings, "sources": sources}


class Summarize(unittest.TestCase):
    def test_funnel_and_splits(self):
        rows = [row(cls="Eligible", country="India", postings=3), row(cls="Likely", country="United States"),
                row(cls="Restricted", country="United States", postings=2), row("sap", None, None)]
        out = cc.summarize(rows)
        self.assertEqual((out["market_signals"], out["unique_openings"], out["offshore_fits"], out["offshore_eligible"]),
                         (7, 4, 2, 1))
        self.assertEqual((out["fit_rate_pct"], out["country_known_pct"]), (50.0, 75.0))
        self.assertEqual(out["by_role_family"][0], {"role_family": "salesforce", "openings": 3, "offshore_fits": 2,
                                                    "eligible": 1})
        self.assertEqual([c["country"] for c in out["by_country"]], ["United States", "India", "unknown"])  # unknown last
        self.assertEqual(out["offshore_classes"]["unassessed"], 1)

    def test_empty(self):
        out = cc.summarize([])
        self.assertEqual((out["unique_openings"], out["fit_rate_pct"], out["by_role_family"]), (0, None, []))

    def test_ledger_filter(self):
        f = cc.ledger_filter(TODAY, "sap", "unknown", "lever", "fits")
        self.assertEqual((f["role_family"], f["country"], f["offshore_class"]), ("sap", None, {"$in": ["Eligible", "Likely"]}))
        self.assertEqual(f["sources"]["$regex"], "(^|,)lever(,|$)")
        self.assertEqual(cc.ledger_filter(TODAY, offshore="unassessed")["offshore_class"], None)


class LedgerCountry(unittest.TestCase):
    def posting(self, jid, country):
        return ledger.Posting(job_id=jid, company="Acme", source="greenhouse", posted_at=None, first_seen_at=None,
                              cluster_key="acme|sf|remote", role_family="salesforce", country=country)

    def test_most_common_country_and_kept_once_known(self):
        o = ledger.group_openings([self.posting(1, "India"), self.posting(2, " India "), self.posting(3, "Canada"),
                                   self.posting(4, None)], TODAY)["acme|sf|remote"]
        self.assertEqual(o.country, "India")
        self.assertIsNone(ledger.group_openings([self.posting(1, None)], TODAY)["acme|sf|remote"].country)
        first = ledger.merge(None, o, TODAY)
        self.assertEqual(first["country"], "India")
        later = ledger.group_openings([self.posting(5, "Canada")], TODAY)["acme|sf|remote"]
        self.assertEqual(ledger.merge(first, later, TODAY)["country"], "India")  # the first country stays
        self.assertEqual(ledger.merge({**first, "country": None}, later, TODAY)["country"], "Canada")  # old rows fill


@unittest.skipUnless(base.HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Api(base.Triggers):
    def ledger_row(self, i, fam, cls, country, days_ago=1, key="acme", sources="greenhouse"):
        day = base.T - timedelta(days=days_ago)
        self.c1["opening_ledger"].insert_one({
            "_id": 1000 + i, "cluster_key": f"x{i}", "company_key": key, "company": key, "role_family": fam,
            "first_seen_on": self.store.D(day), "last_seen_on": self.store.D(day), "posting_count": 2,
            "sources": sources, "offshore_class": cls, "country": country, "job_ids": []})

    def test_overview_numbers_filters_and_queue(self):
        from unittest import mock

        from app.routes import command_center as api

        self.design_example()  # 9 salesforce openings at acme, no country (written before 2 Dec)
        self.score()
        self.ledger_row(1, "sap", "Eligible", "India")
        self.ledger_row(2, "sap", "Restricted", "United States", sources="lever,remoteok")
        self.ledger_row(3, "sap", "Likely", "India", days_ago=60)  # outside 30 days
        self.c1["requirements"].insert_one({"_id": 1, "company_key": "acme", "role_family": "sap", "status": "sourcing",
                                            "positions": 4})
        self.c1["requirements"].insert_one({"_id": 2, "company_key": "acme", "role_family": "sap", "status": "cancelled",
                                            "positions": 9})
        with mock.patch("app.demand.command_center.datetime") as dt:
            dt.now.return_value = datetime(base.T.year, base.T.month, base.T.day, tzinfo=timezone.utc)
            dt.side_effect = lambda *a, **k: datetime(*a, **k)
            out = api.overview(days=30, role_family=None, country=None, source=None, offshore=None)
            sap = api.overview(days=30, role_family="sap", country="India", source=None, offshore="fits")
            lever = api.overview(days=30, role_family=None, country=None, source="lever", offshore=None)
        self.assertEqual((out["unique_openings"], out["offshore_fits"]), (11, 1))
        self.assertEqual(out["buyer_confirmed"], {"requirements": 1, "positions_known": 4, "positions_unknown": 0})
        fams = {f["role_family"]: f for f in out["by_role_family"]}
        self.assertEqual((fams["sap"]["openings"], fams["sap"]["confirmed_positions"]), (2, 4))
        self.assertEqual(out["queue"][0]["company"], "Acme")  # shaped like /v1/opportunities items
        self.assertIn("score_max_now", out["queue"][0])
        self.assertEqual(out["opportunities"]["open"], 1)
        self.assertEqual(sorted(out["facets"]["countries"]), ["India", "United States"])
        self.assertEqual(sorted(out["facets"]["sources"]), ["greenhouse", "lever", "remoteok"])
        self.assertEqual((sap["unique_openings"], sap["offshore_fits"], sap["opportunities"]["open"]), (1, 1, 0))
        self.assertEqual(lever["unique_openings"], 1)

    def test_opportunity_filters(self):
        from app.routes import opportunities as api

        self.design_example()  # acme: 9 salesforce openings, 2 Eligible
        self.design_example(key="staffco", staffing=True, target="Staffco")
        self.score()
        self.c1["demand_triggers"].update_one({"company_key": "acme"}, {"$set": {"metrics.account_owner": 3}})
        self.c1["users"].insert_one({"_id": 3, "name": "Asha", "email": "asha@qa.example.test"})
        self.ledger_row(1, "salesforce", "Eligible", "India", key="staffco")
        args = dict(status=None, role_family=None, company=None, min_score=0.0, include_excluded=False,
                    sales_stage=None, page=1, page_size=25)

        def companies(**kw):
            return sorted(i["company_key"] for i in api.list_opportunities(**args, **kw)["items"])

        self.assertEqual(companies(), ["acme", "staffco"])
        self.assertEqual(companies(client_type="client_demand"), ["staffco"])
        self.assertEqual(companies(trigger="demand_recurrence"), [])
        self.assertEqual(companies(source="greenhouse"), ["acme", "staffco"])
        self.assertEqual(companies(source="lever"), [])
        self.assertEqual(companies(offshore="eligible"), ["acme", "staffco"])
        self.assertEqual(companies(min_openings=10), [])
        self.assertEqual(companies(owner=3), ["acme"])
        self.assertEqual(companies(country="India"), ["staffco"])
        self.assertEqual(companies(fresh_days=90), ["acme", "staffco"])
        self.assertEqual(api.opportunity_owners(), [{"id": 3, "name": "Asha", "opportunities": 1}])


for _name in [n for n in dir(base.Triggers) if n.startswith("test_")]:
    setattr(Api, _name, None)  # only the tests above, not base.Triggers' again


if __name__ == "__main__":
    unittest.main()
