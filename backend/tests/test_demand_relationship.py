"""
Agent 4 relationship strength (R) and Trigger E, "past client hiring again" (2 Dec): pure scoring and the daily
scoring on mongomock.

    python -m unittest tests.test_demand_relationship -v
"""

import unittest
from unittest import mock
from datetime import date, datetime, timedelta, timezone

from app.demand import relationship as rel
from app.demand import score
from tests import test_demand_store as base

TODAY = date(2026, 12, 20)


def item(kind, days_ago=None, family=None, by_user=None):
    return {"kind": kind, "on": TODAY - timedelta(days=days_ago) if days_ago is not None else None,
            "role_family": family, "by_user": by_user}


class Score(unittest.TestCase):
    def test_nothing_is_zero_never_a_guess(self):
        self.assertEqual(rel.score([], TODAY)["r"], 0.0)
        self.assertIsNone(rel.score([], TODAY)["level"])

    def test_strongest_item_counts(self):
        out = rel.score([item("contact"), item("contacted", 10), item("reply", 5), item("placed", 30)], TODAY)
        self.assertEqual((out["r"], out["level"]), (100.0, "placed"))
        self.assertEqual(rel.score([item("contact")], TODAY)["r"], 15.0)
        self.assertEqual(rel.score([item("requirement", 3)], TODAY)["r"], 75.0)

    def test_older_items_weigh_less_contacts_do_not_age(self):
        self.assertEqual(rel.score([item("placed", 200)], TODAY)["r"], 75.0)  # 180-365 days: x0.75
        self.assertEqual(rel.score([item("placed", 500)], TODAY)["r"], 50.0)  # older: x0.5
        self.assertEqual(rel.score([item("meeting", 500), item("reply", 10)], TODAY)["level"], "reply")  # 27.5 < 40

    def test_a_no_to_offshore_caps_it(self):
        out = rel.score([item("placed", 30)], TODAY, said_no_on=TODAY - timedelta(days=5))
        self.assertEqual((out["r"], out["capped"]), (15.0, True))
        self.assertIn("said no to offshore", rel.describe(out))

    def test_describe(self):
        self.assertIsNone(rel.describe(rel.score([], TODAY)))
        self.assertEqual(rel.describe(rel.score([item("requirement", 0)], TODAY)),
                         f"Relationship: buyer-confirmed requirement ({TODAY.isoformat()})")

    def test_recurrence_needs_past_demand_in_the_same_skill_area(self):
        items = [item("contacted", 5, "salesforce"), item("placed", 40, "servicenow"), item("requirement", 400, "sap"),
                 item("submitted", 20, None)]
        self.assertEqual([i["kind"] for i in rel.recurrence(items, "servicenow", TODAY)], ["submitted", "placed"])
        self.assertEqual([i["kind"] for i in rel.recurrence(items, "salesforce", TODAY)], ["submitted"])  # no area
        self.assertEqual(rel.recurrence([item("requirement", 400, "sap")], "sap", TODAY), [])  # over a year
        self.assertEqual(rel.recurrence([item("meeting", 5, "sap")], "sap", TODAY), [])  # a meeting is not demand

    def test_score_total_and_texts(self):
        self.assertEqual(score.total(0, 0, 0, r=100), 20.0)
        line = score.why("servicenow", 1, 0, {"low_history": True}, {}, "own",
                         recurrence=[{"kind": "placed", "on": "2026-11-01"}], relationship={"r": 100})
        self.assertTrue(line.startswith("Past client: placement on 2026-11-01; now 1 new ServiceNow opening in 14"))
        self.assertIn("Account owner", score.next_action("Acme", "servicenow", "own", recurring=True))


class Triggers(base.Triggers):
    """The daily scoring with our own records (base.Triggers' own tests are not repeated here)."""

    def outcome(self, key, stage, day, family="salesforce", reason=None, by_user=3):
        from app.mongo import ids

        oid = ids.next_id(self.c1, "opportunity_outcomes")
        self.c1["opportunity_outcomes"].insert_one({
            "_id": oid, "id": oid, "company_key": key, "stage": stage, "role_family": family, "by_user": by_user,
            "happened_on": datetime(day.year, day.month, day.day, tzinfo=timezone.utc), "lost_reason": reason})

    def requirement(self, key, day, family="salesforce", status="confirmed"):
        self.c1["requirements"].insert_one({"_id": 1, "company_key": key, "role_family": family, "created_by": 4,
                                            "status": status,
                                            "confirmed_at": datetime(day.year, day.month, day.day, tzinfo=timezone.utc)})

    def one_opening(self, key="oldco", family="salesforce"):
        self.add_company(key, base.T - timedelta(days=80))
        self.add_snap(base.T - timedelta(days=2), key, family, 1, eligible=1)
        self.add_openings(key, family, base.T - timedelta(days=2), 1)

    def test_r_raises_the_score_of_a_velocity_trigger(self):
        self.design_example()
        self.score()
        before = self.triggers()[0]["score"]
        self.outcome("acme", "meeting", base.T - timedelta(days=10))  # a relationship, not past demand
        self.score()
        t = self.triggers()[0]
        self.assertEqual((t["r"], t["signal_types"]), (55.0, ["hiring_velocity"]))
        self.assertAlmostEqual(t["score"], before + 11.0, places=1)
        self.assertEqual(t["metrics"]["relationship"]["level"], "meeting")
        self.assertEqual(t["metrics"]["account_owner"], 3)
        self.assertIn("relationship: meeting held", t["why"])

    def test_velocity_and_past_demand_together(self):
        self.design_example()
        self.outcome("acme", "placed", base.T - timedelta(days=10))
        self.score()
        t = self.triggers()[0]
        self.assertEqual((t["r"], t["signal_types"]), (100.0, ["hiring_velocity", "demand_recurrence"]))
        self.assertTrue(t["why"].startswith("Past client: placement"))

    def test_contact_in_the_sheet_counts_a_little(self):
        self.design_example()
        self.c1["vendor_contacts"].insert_one({"_id": 9, "vendor_key": "acme", "name": "QA", "contact_key": "q"})
        self.score()
        self.assertEqual(self.triggers()[0]["r"], 15.0)

    def test_past_client_with_one_new_opening_is_trigger_e_prioritized_with_a_bell(self):
        self.one_opening()
        self.score()
        self.assertEqual(self.triggers(), [])  # one opening, no past demand: nothing
        self.requirement("oldco", base.T - timedelta(days=60))
        with mock.patch.object(base.settings_mod(), "PRIORITIZED_SCORE", 99.0):
            self.score()
        [t] = self.triggers()
        self.assertEqual(t["signal_types"], ["demand_recurrence"])
        self.assertEqual(t["status"], "prioritized")  # whatever its score
        self.assertEqual([h["note"] for h in self.store.trigger_history(t["_id"])],
                         ["auto: past client hiring again (Trigger E)"] * 2)  # detected, then prioritized
        self.assertTrue(t["why"].startswith("Past client: buyer-confirmed requirement"))
        self.assertIn("Account owner", t["next_action"])
        bell = self.c1["notifications"].find_one({"kind": "opportunity.recurrence"})
        self.assertIn("Oldco", bell["title"])
        self.score()  # again: no second bell
        self.assertEqual(self.c1["notifications"].count_documents({"kind": "opportunity.recurrence"}), 1)
        self.assertEqual(self.c1["demand_signals"].count_documents({"signal_type": "demand_recurrence"}), 1)

    def test_a_cancelled_requirement_counts_for_nothing(self):
        self.one_opening()
        self.requirement("oldco", base.T - timedelta(days=60), status="cancelled")  # confirmed, then cancelled
        self.score()
        self.assertEqual(self.triggers(), [])  # no Trigger E
        self.design_example()
        self.c1["requirements"].update_one({"_id": 1}, {"$set": {"company_key": "acme"}})
        self.score()
        self.assertEqual(self.triggers()[0]["r"], 0.0)  # no R either

    def test_trigger_e_needs_the_same_skill_area(self):
        self.one_opening(family="salesforce")
        self.outcome("oldco", "placed", base.T - timedelta(days=20), family="sap")
        self.score()
        self.assertEqual(self.triggers(), [])

    def test_a_no_to_offshore_caps_r_on_trigger_e(self):
        self.one_opening()
        self.outcome("oldco", "submitted", base.T - timedelta(days=40))
        self.outcome("oldco", "lost", base.T - timedelta(days=30), reason="no_offshore")
        self.score()
        [t] = self.triggers()
        self.assertEqual(t["r"], 15.0)
        self.assertIn("said no to offshore", t["why"])

    def test_list_filter_past_clients(self):
        from app.routes import opportunities as api

        self.design_example()
        self.one_opening()
        self.requirement("oldco", base.T - timedelta(days=60))
        self.score()
        args = dict(status=None, role_family=None, company=None, min_score=0.0, include_excluded=False,
                    sales_stage=None, page=1, page_size=25)
        out = api.list_opportunities(**args, relationship="past_client")
        self.assertEqual([i["company"] for i in out["items"]], ["Oldco"])
        self.assertTrue(out["items"][0]["past_client"])
        self.assertEqual(out["items"][0]["recurrence"][0]["kind"], "requirement")
        self.assertEqual(api.list_opportunities(**args, relationship="any")["total"], 1)
        self.assertEqual(api.list_opportunities(**args)["total"], 2)


for _name in [n for n in dir(base.Triggers) if n.startswith("test_")]:
    setattr(Triggers, _name, None)  # run only the tests above, not base.Triggers' again


if __name__ == "__main__":
    unittest.main()
