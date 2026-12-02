"""
Agent 5 offers forecast and pipeline gap (2 Dec): the arithmetic (pure) and the month view on mongomock.

    python -m unittest tests.test_forecast_offers -v
"""

import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone

from app.forecast import offers

TODAY = date(2026, 12, 20)


def step(stage, day, req=None, company="acme"):
    return {"stage": stage, "on": day, "requirement_id": req, "company_key": company}


class Arithmetic(unittest.TestCase):
    def test_stage_from_linked_steps(self):
        self.assertEqual(offers.stage_of([]), "confirmed")
        self.assertEqual(offers.stage_of(["submitted"]), "submitted")
        self.assertEqual(offers.stage_of(["submitted", "interview", "lost"]), "interview")

    def test_probabilities_start_at_the_prior_and_move_with_results(self):
        p = offers.probabilities([])
        self.assertEqual({s: v["p"] for s, v in p.items()}, offers.PRIOR)
        resolved = [{"stage_reached": "interview", "offered": True}] * 10 + [{"stage_reached": "confirmed", "offered": False}] * 10
        p = offers.probabilities(resolved)
        self.assertEqual(p["interview"]["p"], round((10 + 10 * 0.5) / 20, 3))  # 0.75: 10 of 10 offered, smoothed
        self.assertEqual(p["confirmed"]["resolved"], 20)  # an interview also reached "confirmed"
        self.assertEqual(p["confirmed"]["p"], round((10 + 10 * 0.2) / 30, 3))

    def test_expected_and_range(self):
        self.assertEqual(offers.expected([]), (0.0, 0.0, 0.0))
        mean, low, high = offers.expected([{"p": 0.5, "q": 2}, {"p": 0.2, "q": 1}])
        self.assertEqual(mean, 1.2)
        self.assertTrue(low < mean < high)

    def test_offers_are_offer_steps_or_placements_without_an_offer_before(self):
        d = TODAY
        steps = [step("offer", d - timedelta(days=5), req=1), step("placed", d - timedelta(days=1), req=1),  # 1 offer
                 step("placed", d - timedelta(days=2), req=2),  # placed with no offer step: counts
                 step("placed", d - timedelta(days=3), company="beta"), step("offer", d - timedelta(days=9), company="beta"),
                 step("offer", d - timedelta(days=40), req=3),  # last month
                 step("interview", d, req=4)]
        # req 1: its offer (the placement after it is the same offer); req 2: a placement with no offer step; beta: its
        # offer (the placement after it is the same); req 3's offer was last month
        self.assertEqual(offers.count_offers(steps, d.replace(day=1), d), 3)


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class MonthView(MongoTestCase):
    def D(self, day):
        return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)

    def req(self, rid, status="sourcing", positions=2, family="sap", confirmed_days_ago=3, company="Acme"):
        at = self.D(TODAY - timedelta(days=confirmed_days_ago))
        self.c1["requirements"].insert_one({"_id": rid, "company_key": company.lower(), "company": company,
                                            "title": f"role {rid}", "role_family": family, "status": status,
                                            "positions": positions, "confirmed_at": at, "status_changed_at": at})

    def outcome(self, oid, stage, days_ago, rid=None, company="acme"):
        self.c1["opportunity_outcomes"].insert_one({"_id": oid, "company_key": company, "stage": stage,
                                                    "happened_on": self.D(TODAY - timedelta(days=days_ago)),
                                                    "requirement_id": rid})

    def test_gap_pipeline_and_recommendations(self):
        self.req(1, positions=3)                      # confirmed, no profiles: p 0.2 x 3
        self.req(2, positions=None)                   # no number: planning estimate 1
        self.req(3, positions=2)
        self.outcome(1, "submitted", 2, rid=3)
        self.outcome(2, "interview", 1, rid=3)
        self.outcome(3, "offer", 1, rid=3)            # one offer made: 1 of 2 positions left, at interview
        self.req(4, status="pending_review", positions=5)
        self.c1["requirements"].update_one({"_id": 4}, {"$set": {"confirmed_at": None}})
        self.req(5, status="cancelled", positions=4)  # resolved, no offer
        self.c1["demand_triggers"].insert_one({"_id": 9, "company": "Oldco", "status": "prioritized", "score": 40,
                                               "excluded_reason": None, "signal_types": ["demand_recurrence"],
                                               "outcome_stage": None, "role_family": "sap"})
        out = offers.month_view(TODAY, target=50)
        self.assertEqual(out["achieved"], 1)
        items = {i["requirement_id"]: i for i in out["pipeline"]}
        self.assertEqual(sorted(items), [1, 2, 3])
        self.assertEqual((items[2]["q"], items[2]["positions_estimated"]), (1, True))
        self.assertEqual((items[3]["q"], items[3]["stage"], items[3]["offers_made"]), (1, "interview", 1))
        p = out["probabilities"]
        self.assertEqual(p["confirmed"]["resolved"], 2)  # #3 (offer) and #5 (cancelled)
        expect = round(p["confirmed"]["p"] * 3 + p["confirmed"]["p"] * 1 + p["interview"]["p"] * 1, 1)
        self.assertEqual(out["expected_from_pipeline"], expect)
        self.assertEqual(out["gap"], round(50 - (1 + expect), 1))
        self.assertEqual(out["openings_needed"], -(-out["gap"] // p["confirmed"]["p"]))
        self.assertEqual(out["calibration"]["state"], "assumptions")
        kinds = [r["kind"] for r in out["recommendations"]]
        self.assertEqual(kinds[:3], ["past_clients", "contact_prioritized", "review"])
        self.assertNotIn("candidate_supply", kinds)  # confirmed 3 days ago: not yet

    def test_stale_and_candidate_supply(self):
        self.req(1, confirmed_days_ago=60)
        out = offers.month_view(TODAY, target=10)
        [item] = out["pipeline"]
        self.assertTrue(item["stale"])
        self.assertEqual(item["p"], round(offers.PRIOR["confirmed"] * offers.STALE_FACTOR, 3))
        kinds = [r["kind"] for r in out["recommendations"]]
        self.assertIn("candidate_supply", kinds)
        self.assertIn("requalify", kinds)

    def test_no_gap_when_target_met(self):
        for i in range(3):
            self.outcome(i + 1, "offer", 1, company=f"c{i}")
        out = offers.month_view(TODAY, target=3)
        self.assertEqual((out["achieved"], out["gap"], out["openings_needed"]), (3, 0.0, 0))

    def test_routes(self):
        from app.routes import forecast_offers as api

        self.req(1)
        self.assertIn("gap", api.pipeline_gap())
        self.assertEqual(len(api.forecast_offers()["items"]), 1)

    def test_offer_is_a_sales_step(self):
        from app.demand import outcomes

        self.assertEqual(outcomes.validate({"stage": "offer"}, TODAY)["stage"], "offer")
        self.assertEqual(outcomes.furthest(["contacted", "interview", "offer"]), "offer")
        self.assertEqual(outcomes.furthest(["contacted", "offer", "placed"]), "placed")


if __name__ == "__main__":
    unittest.main()
