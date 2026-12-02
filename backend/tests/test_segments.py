"""
Demand Opportunity Matrix (plan 5.1, 2 Dec): client types, grouping (pure) and the matrix on mongomock.

    python -m unittest tests.test_segments -v
"""

import unittest
from datetime import date, datetime, timedelta, timezone

from app.demand import ledger
from app.demand import segments as seg
from tests.test_mongo_radar import MongoTestCase

TODAY = date(2026, 12, 20)


class Pure(unittest.TestCase):
    def test_client_type_from_the_target_lists(self):
        self.assertEqual([seg.client_type(t) for t in ("End Client / Product", "Staffing Prime", "Specialist Recruiting",
                                                        "Systems Integrator", "MSP / VMS", None)],
                         ["end_client", "staffing", "staffing", "si", "msp", "not_listed"])

    def test_group_openings(self):
        rows = [{"company_key": "a", "role_family": "sap", "offshore_class": "Eligible"},
                {"company_key": "a", "role_family": "sap", "offshore_class": "Restricted"},
                {"company_key": "b", "role_family": "sap", "offshore_class": "Likely"},
                {"company_key": "c", "role_family": None, "offshore_class": None}]
        out = seg.group_openings(rows, ("role_family",))
        self.assertEqual(out[("sap",)], {"openings": 3, "offshore_fits": 2, "eligible": 1, "accounts": 2,
                                         "accounts_with_fits": 2, "fit_rate": 66.7})
        self.assertEqual(out[("unknown",)]["openings"], 1)

    def test_group_sales_counts_companies_once_and_rates_need_five(self):
        steps = [{"company_key": f"c{i}", "stage": "contacted", "role_family": "sap"} for i in range(6)]
        steps += [{"company_key": "c0", "stage": "contacted", "role_family": "sap"},  # again: still one company
                  {"company_key": "c1", "stage": "reply", "role_family": "sap"},
                  {"company_key": "c2", "stage": "offer", "role_family": "sap"}]
        reqs = [{"company_key": "c2", "role_family": "sap"}]
        s = seg.group_sales(steps, reqs, ("role_family",))[("sap",)]
        self.assertEqual((s["contacted"], s["replied"], s["requirements"], s["offers"]), (6, 2, 1, 1))
        self.assertEqual((s["response_rate"], s["offer_rate"]), (33.3, None))  # 1 requirement: too few for a rate

    def test_engagement_on_the_ledger(self):
        def p(jid, eng):
            return ledger.Posting(job_id=jid, company="Acme", source="greenhouse", posted_at=None, first_seen_at=None,
                                  cluster_key="k", role_family="sap", engagement=eng)

        o = ledger.group_openings([p(1, "contract"), p(2, "contract"), p(3, "permanent"), p(4, None)], TODAY)["k"]
        self.assertEqual(o.engagement, "contract")
        self.assertEqual(ledger.merge({**ledger.merge(None, o, TODAY)}, ledger.group_openings([p(5, None)], TODAY)["k"],
                                      TODAY)["engagement"], "contract")  # a later unknown keeps the known one


class Matrix(MongoTestCase):
    def D(self, d):
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        self.c1["demand_companies"].insert_many([{"_id": "prime", "company_type": "Staffing Prime"},
                                                 {"_id": "client", "company_type": "End Client / Product"}])
        rows = [("prime", "sap", "Eligible", "India", "contract"), ("prime", "sap", "Likely", "India", "contract"),
                ("client", "sap", "Restricted", "United States", "permanent"),
                ("other", "data_engineering", None, None, None)]
        for i, (k, fam, cls, country, eng) in enumerate(rows):
            self.c1["opening_ledger"].insert_one({"_id": i, "cluster_key": f"k{i}", "company_key": k, "role_family": fam,
                                                  "offshore_class": cls,
                                                  "country": country, "engagement": eng,
                                                  "first_seen_on": self.D(TODAY - timedelta(days=3))})
        self.c1["opening_ledger"].insert_one({"_id": 9, "cluster_key": "k9", "company_key": "prime", "role_family": "sap",
                                              "first_seen_on": self.D(TODAY - timedelta(days=200))})  # too old
        self.c1["opportunity_outcomes"].insert_many([
            {"_id": 1, "company_key": "prime", "stage": "contacted", "role_family": "sap",
             "happened_on": self.D(TODAY - timedelta(days=5))},
            {"_id": 2, "company_key": "prime", "stage": "offer", "role_family": "sap",
             "happened_on": self.D(TODAY - timedelta(days=1))}])
        self.c1["requirements"].insert_one({"_id": 1, "company_key": "prime", "role_family": "sap", "status": "sourcing",
                                            "confirmed_at": self.D(TODAY - timedelta(days=4))})

    def test_default_skill_area_by_client_type_with_sales(self):
        out = seg.matrix(90, ("role_family", "client_type"), TODAY)
        self.assertTrue(out["sales_by_ok"])
        top = out["rows"][0]
        self.assertEqual(top["segment"], {"role_family": "sap", "client_type": "staffing"})  # offers first
        self.assertEqual((top["openings"], top["offshore_fits"], top["requirements"], top["offers"], top["contacted"]),
                         (2, 2, 1, 1, 1))
        segs = {(r["segment"]["role_family"], r["segment"]["client_type"]): r for r in out["rows"]}
        self.assertEqual(segs[("sap", "end_client")]["fit_rate"], 0.0)
        self.assertEqual(segs[("data_engineering", "not_listed")]["openings"], 1)
        self.assertEqual(out["totals"]["openings"], 4)
        self.assertEqual(out["notes"]["client_type_known_pct"], 75.0)

    def test_country_or_engagement_leave_sales_out(self):
        out = seg.matrix(90, ("country", "engagement"), TODAY)
        self.assertFalse(out["sales_by_ok"])
        self.assertNotIn("offers", out["rows"][0])
        segs = {tuple(r["segment"].values()): r for r in out["rows"]}
        self.assertEqual(segs[("India", "contract")]["offshore_fits"], 2)
        self.assertEqual(segs[("unknown", "unknown")]["openings"], 1)

    def test_route_checks_dimensions(self):
        from fastapi import HTTPException

        from app.routes import command_center as api

        self.assertEqual(api.segments(days=90, by="role_family")["by"], ["role_family"])
        for bad in ("salary", "role_family,country,client_type,engagement", ""):
            with self.assertRaises(HTTPException):
                api.segments(days=90, by=bad)


if __name__ == "__main__":
    unittest.main()
