"""
Job lifecycle expired / archived and the plan's event contracts (2 Dec): job index closing -> Agent 2 "expired",
seen again -> "active", cleanup -> job index archived_at; schema_version + correlation_id on every event;
Agent 4 opportunity.hypothesized / signal.detected; Agent 5 forecast.updated.

    python -m unittest tests.test_lifecycle_events -v
"""

import unittest
from datetime import date, timedelta

from tests import test_demand_store as demand
from tests.test_mongo_radar import NOW, MongoTestCase, job


class Lifecycle(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.intel.rules import RULES_VERSION
        from app.mongo import codec, radar

        radar.upsert_jobs("greenhouse", [job("acme:1"), job("acme:2")], NOW)
        self.ids = {d["source_job_id"]: d["_id"] for d in self.c1["jobs"].find()}
        for sid, jid in self.ids.items():
            self.c1["job_intel"].insert_one({"_id": jid, "job_id": jid, "rules_version": RULES_VERSION, "input_hash": "h",
                                             "lifecycle_state": "classified", "processed_at": NOW,
                                             "data_z": codec.pack_json({"lifecycle": [
                                                 {"state": "classified", "at": NOW.isoformat(), "reason": "agent03"}]})})

    def state(self, sid):
        return self.c1["job_intel"].find_one({"_id": self.ids[sid]})["lifecycle_state"]

    def test_closed_by_the_board_is_expired_then_active_when_seen_again(self):
        from app.ingest import job_index
        from app.intel import lifecycle

        job_index.backfill(NOW, log=self.log)
        later = NOW + timedelta(days=1)
        out = job_index.update_listings("greenhouse", {"acme": {"1"}}, [], later, log=self.log)
        self.assertEqual(out["expired_state"], 1)
        self.assertEqual((self.state("acme:2"), self.state("acme:1")), ("expired", "classified"))
        from datetime import datetime, timezone

        seen = datetime.now(timezone.utc) + timedelta(hours=1)  # "expired" is stamped with the real clock
        self.c1["jobs"].update_one({"_id": self.ids["acme:2"]}, {"$set": {"last_seen_at": seen}})
        self.assertEqual(lifecycle.refresh_active(None, log=self.log), 1)
        self.assertEqual(self.state("acme:2"), "active")

    def test_cleanup_marks_the_job_index_archived(self):
        from app.ingest import job_index
        from app.mongo import radar

        job_index.backfill(NOW, log=self.log)
        radar.delete_jobs([self.ids["acme:1"]])
        rows = {r["sid"]: r for r in self.c2["job_index"].find()}
        self.assertIsNotNone(rows["acme:1"]["archived_at"])
        self.assertIsNone(rows["acme:2"]["archived_at"])
        self.assertIsNone(self.c1["job_intel"].find_one({"_id": self.ids["acme:1"]}))  # gone with the job

    def test_every_event_has_schema_version_and_correlation_id(self):
        from app.mongo import radar

        radar.write_events([{"event_type": "job.discovered", "source": "x", "source_job_id": "1", "run_id": 7,
                             "idempotency_key": "k1"},
                            {"event_type": "requirement.confirmed", "source": "sales", "source_job_id": None,
                             "run_id": None, "schema_version": "2.0", "correlation_id": "requirement:3",
                             "idempotency_key": "k2"}])
        a, b = list(self.c1["job_events"].find({"idempotency_key": {"$in": ["k1", "k2"]}}).sort("_id", 1))
        self.assertEqual((a["schema_version"], a["correlation_id"]), ("1.0", "run:7"))
        self.assertEqual((b["schema_version"], b["correlation_id"]), ("2.0", "requirement:3"))


class Agent4Events(demand.Triggers):
    def test_new_trigger_and_new_signal_kind_write_events_once(self):
        from datetime import datetime, timezone

        self.design_example()
        self.score()
        hyp = self.events("opportunity.hypothesized")
        det = self.events("signal.detected")
        self.assertEqual((len(hyp), len(det)), (1, 1))
        self.assertEqual((det[0]["payload"]["signal_type"], det[0]["correlation_id"]), ("hiring_velocity",
                                                                                        f"trigger:{hyp[0]['payload']['trigger_id']}"))
        self.assertEqual(det[0]["schema_version"], "1.0")
        self.score()  # same day again: nothing new
        self.assertEqual(len(self.events("signal.detected")), 1)
        # a past placement: the trigger gains demand_recurrence -> one more signal.detected
        self.c1["opportunity_outcomes"].insert_one({"_id": 1, "company_key": "acme", "stage": "placed",
                                                    "role_family": "salesforce",
                                                    "happened_on": datetime(2026, 12, 1, tzinfo=timezone.utc)})
        self.score()
        kinds = [e["payload"]["signal_type"] for e in self.events("signal.detected")]
        self.assertEqual(kinds, ["hiring_velocity", "demand_recurrence"])
        self.assertEqual(len(self.events("opportunity.hypothesized")), 1)


for _name in [n for n in dir(demand.Triggers) if n.startswith("test_")]:
    setattr(Agent4Events, _name, None)  # only the test above


class ForecastEvent(MongoTestCase):
    def test_weekly_forecast_writes_forecast_updated_once(self):
        from unittest import mock

        from app.forecast import forecast

        doc = {"week": "2026-11-30", "status": "collecting", "ready_weeks": 3, "needed_weeks": 12,
               "backtest": {"points": 0}, "families": [], "note": None}
        with mock.patch("app.forecast.forecast.build", return_value=dict(doc)):
            forecast.run_weekly(date(2026, 12, 2), log=self.log)
            forecast.run_weekly(date(2026, 12, 3), log=self.log)  # same week: saved once
        ev = list(self.c1["job_events"].find({"event_type": "forecast.updated"}))
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["payload"]["status"], ev[0]["payload"]["next_4_weeks"]), ("collecting", None))


if __name__ == "__main__":
    unittest.main()
