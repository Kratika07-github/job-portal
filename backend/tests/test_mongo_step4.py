"""Step 4 on MongoDB: sign-in / sessions / reset, admin users, events, sources + health, ATS pages, targets,
contacts. mongomock, no network.   python -m pytest -q tests/test_mongo_step4.py"""

import unittest
from datetime import datetime, timedelta, timezone

from tests.test_mongo_radar import NOW, MongoTestCase, job

try:
    import mongomock
except ImportError:
    mongomock = None


def _cookie(response) -> str:
    raw = response.headers["set-cookie"]
    return raw.split("jp_session=", 1)[1].split(";", 1)[0]


@unittest.skipIf(mongomock is None, "pip install mongomock")
class AuthTests(MongoTestCase):
    def test_signup_login_me_logout(self):
        from fastapi import HTTPException, Response

        from app import auth

        r = Response()
        out = auth.signup(auth.SignupIn(email=" Asha@Example.com ", password="long-password", name="Asha"), r)
        self.assertEqual((out.email, out.name, out.is_admin), ("asha@example.com", "Asha", False))
        token = _cookie(r)
        user = auth.require_user(jp_session=token)
        self.assertEqual(user.email, "asha@example.com")
        stored = self.c1["users"].find_one({"email": "asha@example.com"})
        self.assertNotIn("long-password", str(stored))  # only the scrypt hash
        self.assertEqual(self.c1["user_sessions"].count_documents({}), 1)
        self.assertNotEqual(self.c1["user_sessions"].find_one()["token_hash"], token)  # only its SHA-256

        with self.assertRaises(HTTPException) as dup:
            auth.signup(auth.SignupIn(email="asha@example.com", password="other-password"), Response())
        self.assertEqual(dup.exception.status_code, 409)
        with self.assertRaises(HTTPException) as bad:
            auth.login(auth.LoginIn(email="asha@example.com", password="wrong-password"), Response())
        self.assertEqual(bad.exception.status_code, 401)

        r2 = Response()
        auth.login(auth.LoginIn(email="ASHA@example.com", password="long-password"), r2)
        auth.logout(Response(), jp_session=_cookie(r2))
        with self.assertRaises(HTTPException):
            auth.require_user(jp_session=_cookie(r2))
        self.assertEqual(auth.require_user(jp_session=token).email, "asha@example.com")  # other browser still in

    def test_expired_session_and_admin_check(self):
        from fastapi import HTTPException, Response

        from app import auth

        r = Response()
        auth.signup(auth.SignupIn(email="a@b.co", password="long-password"), r)
        token = _cookie(r)
        with self.assertRaises(HTTPException) as no_admin:
            auth.require_admin(auth.require_user(jp_session=token))
        self.assertEqual(no_admin.exception.status_code, 403)
        self.c1["user_sessions"].update_many({}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}})
        with self.assertRaises(HTTPException):
            auth.require_user(jp_session=token)

    def test_reset_password_once(self):
        from fastapi import BackgroundTasks, HTTPException, Response

        from app import auth

        r = Response()
        auth.signup(auth.SignupIn(email="a@b.co", password="old-password"), r)
        uid = self.c1["users"].find_one()["_id"]
        auth.forgot_password(auth.ForgotIn(email="a@b.co"), BackgroundTasks())
        self.assertEqual(self.c1["password_resets"].count_documents({"used_at": None}), 1)
        now = datetime.now(timezone.utc)
        self.c1["password_resets"].insert_one({"_id": 99, "id": 99, "token_hash": auth._token_hash("tok"), "user_id": uid,
                                               "created_at": now, "expires_at": now + timedelta(minutes=30), "used_at": None})
        auth.reset_password(auth.ResetIn(token="tok", password="new-password"))
        with self.assertRaises(HTTPException):
            auth.reset_password(auth.ResetIn(token="tok", password="another-pass"))  # used once only
        with self.assertRaises(HTTPException):
            auth.require_user(jp_session=_cookie(r))  # every browser signed out
        auth.login(auth.LoginIn(email="a@b.co", password="new-password"), Response())

    def test_admin_users_list(self):
        from fastapi import Response

        from app import auth
        from app.routes.admin import list_users

        auth.signup(auth.SignupIn(email="a@b.co", password="long-password"), Response())
        users = list_users()
        self.assertEqual([u.email for u in users], ["a@b.co"])
        self.assertFalse(hasattr(users[0], "password_hash"))


@unittest.skipIf(mongomock is None, "pip install mongomock")
class PagesTests(MongoTestCase):
    def source(self, name, **kw):
        doc = {"_id": kw.pop("id", 1), "name": name, "display_name": name.title(), "base_url": "https://x",
               "access_method": "api", "enabled": True, "status": "ok", "last_sync_at": None, "last_job_count": 0,
               "last_error": None, "failure_count": 0, "priority": "normal", "access_status": "approved"}
        doc.update(kw)
        doc["id"] = doc["_id"]
        self.c1["sources"].insert_one(doc)

    def test_events_route(self):
        from app.mongo import radar
        from app.routes.events import list_events

        radar.upsert_jobs("lever", [job("acme:1"), job("acme:2", company="Beta")], NOW)
        out = list_events(type=None, source=None, company=None, since_hours=24, after_id=None, limit=100)
        self.assertEqual(out["counts"]["job.discovered"], 2)
        self.assertEqual(len(out["events"]), 2)
        first = min(e["id"] for e in out["events"])
        later = list_events(type=None, source=None, company="beta", since_hours=24, after_id=first, limit=100)
        self.assertEqual([e["company"] for e in later["events"]], ["Beta"])

    def test_sources_list_update_and_health(self):
        from fastapi import HTTPException

        from app.ingest.health import check
        from app.routes.sources import SourceUpdate, list_sources, update_source

        self.source("lever", id=1, failure_count=3, status="failed", last_error="boom")
        self.source("remoteok", id=2)
        self.c1["sync_runs"].insert_one({"_id": 1, "source": "remoteok", "status": "ok", "jobs_new": 7,
                                         "started_at": NOW - timedelta(hours=1), "finished_at": NOW - timedelta(hours=1)})
        out = list_sources()
        self.assertEqual([s.name for s in out.sources], ["lever", "remoteok"])
        self.assertEqual(out.sources[1].last_new_jobs, 7)
        self.assertEqual(update_source("lever", SourceUpdate(access_status="paused")).access_status, "paused")
        with self.assertRaises(HTTPException):
            update_source("nope", SourceUpdate(priority="high"))
        problems = check(None, {"remoteok": 1}, now=NOW)
        self.assertEqual([(p["source"], p["kind"]) for p in problems], [("lever", "paused")])

    def test_ats_pages(self):
        from app.routes.ats import ats_summary, list_boards

        self.c1["ats_boards"].insert_many([
            {"_id": 1, "id": 1, "provider": "lever", "slug": "a", "company_name": "A", "status": "verified",
             "enabled": True, "open_jobs": 5, "discovered_via": "seed:x", "discovered_at": NOW},
            {"_id": 2, "id": 2, "provider": "lever", "slug": "b", "company_name": "B", "status": "verified",
             "enabled": True, "open_jobs": None, "discovered_via": "our_jobs", "discovered_at": NOW},
            {"_id": 3, "id": 3, "provider": "ashby", "slug": "c", "company_name": "C", "status": "not_found",
             "enabled": False, "open_jobs": 9, "discovered_via": "our_jobs", "discovered_at": NOW}])
        s = ats_summary()
        self.assertEqual((s.live_open_jobs, s.seed_boards_checked), (5, 1))
        self.assertEqual(s.boards_by_provider, {"lever": 2, "ashby": 1})
        self.assertEqual(s.live_by_provider, {"lever": 2})
        self.assertEqual([b.slug for b in list_boards(provider=None, status=None, limit=100)], ["c", "a", "b"])

    def test_targets_and_contacts(self):
        from app.ats.slugs import normalize_name
        from app.mongo import radar
        from app.routes.contacts import job_vendor_contacts, target_contacts
        from app.routes.targets import list_targets, targets_summary

        self.c1["target_companies"].insert_many([
            {"_id": 1, "id": 1, "name": "Acme", "name_key": normalize_name("Acme"), "company_type": "Staffing Prime",
             "priority": "P2", "ats_match": "confirmed", "jobs_7d": 3, "jobs_total": 5, "jobs_2d": 1},
            {"_id": 2, "id": 2, "name": "Zeta", "name_key": normalize_name("Zeta"), "company_type": "End Client",
             "priority": "P1", "ats_match": "none", "jobs_7d": 0, "jobs_total": 0, "jobs_2d": 0}])
        self.c1["vendor_contacts"].insert_many([
            {"_id": 1, "id": 1, "contact_key": "k1", "vendor": "Acme", "vendor_key": normalize_name("Acme"),
             "target_id": 1, "name": "R One", "work_email": "r1@acme.com"},
            {"_id": 2, "id": 2, "contact_key": "k2", "vendor": "Zeta", "vendor_key": normalize_name("Zeta"),
             "target_id": None, "name": "Z Two", "linkedin_url": "https://linkedin.com/in/z"}])
        s = targets_summary()
        self.assertEqual((s.total, s.hiring_7d, s.jobs_7d), (2, 1, 3))
        self.assertEqual(s.by_match, {"confirmed": 1, "none": 1})
        targets = list_targets(q=None, company_type=None, priority=None, match=None, hiring=False, sort="jobs")
        self.assertEqual([(t.name, t.contacts) for t in targets], [("Acme", 1), ("Zeta", 1)])
        by_priority = list_targets(q=None, company_type=None, priority=None, match=None, hiring=False, sort="priority")
        self.assertEqual([t.name for t in by_priority], ["Zeta", "Acme"])
        self.assertEqual([t.name for t in list_targets(q="ze", company_type=None, priority=None, match="none",
                                                      hiring=False, sort="name")], ["Zeta"])

        radar.upsert_jobs("lever", [job("acme:1", company="Acme")], NOW)
        jid = self.c1["jobs"].find_one()["_id"]
        found = job_vendor_contacts(jid)
        self.assertEqual([(c.name, c.staffing) for c in found], [("R One", True)])
        self.assertEqual([c.name for c in target_contacts(2)], ["Z Two"])

    def test_refresh_targets_runs_on_mongo(self):
        from app.ats.slugs import normalize_name
        from app.mongo import radar
        from app.targets.match import refresh_targets

        self.c1["target_companies"].insert_one({"_id": 1, "id": 1, "name": "Acme", "name_key": normalize_name("Acme"),
                                                "website": "https://acme.com", "ats_match": "none", "jobs_7d": 0,
                                                "jobs_total": 0, "jobs_2d": 0})
        self.c1["ats_boards"].insert_one({"_id": 1, "id": 1, "provider": "lever", "slug": "acme", "company_name": "Acme",
                                          "board_name": "Acme", "status": "verified", "enabled": True, "open_jobs": 1,
                                          "discovered_via": "our_jobs"})
        radar.upsert_jobs("lever", [job("acme:1", company="Acme", posted_at=datetime.now(timezone.utc))], NOW)
        counts = refresh_targets(None, log=lambda *_: None)
        t = self.c1["target_companies"].find_one({"_id": 1})
        self.assertIsNotNone(t["matched_at"])
        self.assertEqual(sum(v for k, v in counts.items() if k != "with_jobs_7d"), 1)
        if t.get("ats_provider") == "lever":
            self.assertEqual(t["jobs_total"], 1)


if __name__ == "__main__":
    unittest.main()
