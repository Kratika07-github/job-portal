"""
Audit log (plan section 8, 2 Dec): record / diff / query, and that the changing routes write it.

    python -m unittest tests.test_audit -v
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone

from app import audit

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)

try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


class Pure(unittest.TestCase):
    def test_diff_only_changed_fields(self):
        self.assertEqual(audit.diff({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4}), {"b": [2, 3], "c": [None, 4]})
        self.assertEqual(audit.diff({"a": 1}, {"a": 2, "z": 9}, ["a"]), {"a": [1, 2]})

    def test_long_values_are_cut(self):
        out = audit._short({"note": "x" * 1000, "when": NOW, "list": list(range(100))})
        self.assertEqual(len(out["note"]), audit.VALUE_MAX + 1)
        self.assertEqual((out["when"], len(out["list"])), (NOW.isoformat(), 30))


@unittest.skipUnless(HAS_MONGOMOCK and importlib.util.find_spec("fastapi"), "mongomock / FastAPI not installed")
class Store(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo.docs import Doc

        self.admin = Doc({"_id": 2, "id": 2, "email": "admin@qa.example.test", "name": "QA Admin", "is_admin": True})
        self.member = Doc({"_id": 1, "id": 1, "email": "member@qa.example.test", "is_admin": False})
        self.c1["users"].insert_many([{"_id": 1, "email": "member@qa.example.test"},
                                      {"_id": 2, "email": "admin@qa.example.test", "name": "QA Admin"}])

    def actions(self):
        return [r["action"] for r in self.c1["audit_log"].find().sort("_id", 1)]

    def test_record_query_and_history_collection(self):
        from app.mongo import router

        self.assertTrue(router.is_history("audit_log"))
        for i in range(3):
            audit.record("requirement.status", self.admin, "requirement", 7, changes={"status": ["a", "b"]},
                         now=NOW + timedelta(minutes=i))
        audit.record("user.login_failed", None, "user", None, email="who@qa.example.test", now=NOW)
        out = audit.query(page_size=2)
        self.assertEqual((out["total"], out["pages"], len(out["items"])), (4, 2, 2))
        self.assertEqual(out["items"][0]["at"], (NOW + timedelta(minutes=2)).isoformat())  # newest first
        self.assertEqual(out["actions"], ["requirement.status", "user.login_failed"])
        self.assertEqual(audit.query(action="requirement")["total"], 3)  # prefix
        self.assertEqual(audit.query(entity_type="requirement", entity_id="7")["total"], 3)
        failed = audit.query(action="user.login_failed")["items"][0]
        self.assertEqual((failed["user_id"], failed["user_email"]), (None, "who@qa.example.test"))

    def test_record_never_raises(self):
        from unittest import mock

        with mock.patch("app.mongo.router.collection_for_write", side_effect=RuntimeError("db down")):
            self.assertFalse(audit.record("x.y", self.admin, log=lambda *_: None))

    def test_requirement_and_opportunity_routes_write_it(self):
        from app.routes import opportunities as opp
        from app.routes import requirements as req

        self.c1["demand_triggers"].insert_one({"_id": 7, "company_key": "acme", "company": "Acme",
                                               "role_family": "sap", "status": "prioritized"})
        r = req.add_requirement(req.RequirementIn(title="SAP FICO", trigger_id=7, buyer_name="PM"), self.member)
        req.edit_requirement(r["id"], req.RequirementFacts(positions=3, india_delivery="yes", vendor_accepted="yes"),
                             self.member)
        req.change_requirement_status(r["id"], req.StatusIn(status="confirmed"), self.admin)
        opp.change_status(7, opp.StatusChange(status="buyer_qualification", note="called"), self.member)
        opp.add_opportunity_outcome(7, opp.OutcomeIn(stage="contacted"), self.member)
        self.assertEqual(self.actions(), ["requirement.created", "requirement.edited", "requirement.status",
                                          "opportunity.status", "sales_step.added"])
        edited = self.c1["audit_log"].find_one({"action": "requirement.edited"})
        self.assertEqual(edited["changes"]["positions"], [None, 3])
        self.assertEqual(sorted(edited["changes"]), ["india_delivery", "positions", "vendor_accepted"])
        status = self.c1["audit_log"].find_one({"action": "requirement.status"})
        self.assertEqual((status["changes"]["status"], status["user_id"]), (["pending_review", "confirmed"], 2))
        opp_row = self.c1["audit_log"].find_one({"action": "opportunity.status"})
        self.assertEqual((opp_row["entity_id"], opp_row["note"]), ("7", "called"))

    def test_sign_in_actions(self):
        from fastapi import HTTPException, Response

        from app import auth

        self.c1["users"].delete_many({})  # signup numbers users from 1
        auth.signup(auth.SignupIn(email="new@qa.example.test", password="pass12345", name="New"), Response())
        with self.assertRaises(HTTPException):
            auth.login(auth.LoginIn(email="new@qa.example.test", password="wrong-pass"), Response())
        auth.login(auth.LoginIn(email="new@qa.example.test", password="pass12345"), Response())
        self.assertEqual(self.actions(), ["user.signup", "user.login_failed", "user.login"])
        failed = self.c1["audit_log"].find_one({"action": "user.login_failed"})
        self.assertEqual(failed["user_email"], "new@qa.example.test")
        self.assertNotIn("password", str(failed))

    def test_source_update_and_admin_route(self):
        from app.routes import admin, sources

        self.c1["sources"].insert_one({"_id": 1, "id": 1, "name": "lever", "display_name": "Lever", "enabled": True,
                                       "priority": "normal", "access_status": "approved",
                                       "base_url": "https://api.lever.co", "access_method": "public_api",
                                       "status": "ok", "failure_count": 0})
        sources.update_source("lever", sources.SourceUpdate(access_status="paused"), self.admin)
        sources.update_source("lever", sources.SourceUpdate(), self.admin)  # no change: not logged
        out = admin.audit_log(action="source", entity_type=None, entity_id=None, user_id=None, page=1, page_size=50)
        self.assertEqual(out["total"], 1)
        row = out["items"][0]
        self.assertEqual((row["changes"], row["user_name"]), ({"access_status": ["approved", "paused"]}, "QA Admin"))



@unittest.skipUnless(HAS_MONGOMOCK, "mongomock not installed")
class AutomaticFetch(MongoTestCase):
    def test_scheduler_round_is_logged(self):
        from unittest import mock

        from app import scheduler

        results = [{"source": "lever", "status": "ok", "jobs_new": 3}, {"source": "teamtailor", "status": "failed", "jobs_new": 0}]
        with mock.patch("app.ingest.service.is_sync_running", return_value=False), \
                mock.patch("app.scheduler.due_sources", return_value=["lever", "teamtailor"]), \
                mock.patch("app.ingest.service.run_sync", return_value=results):
            scheduler.run_due({"lever": 1, "teamtailor": 1}, log=lambda *_: None)
        e = audit.query(action="fetch")["items"][0]
        self.assertEqual((e["action"], e["user_email"], e["entity_id"]), ("fetch.auto", "System (automatic)", "lever,teamtailor"))
        self.assertEqual(e["note"], "2 sources, 3 new jobs; failed: teamtailor")

if __name__ == "__main__":
    unittest.main()
