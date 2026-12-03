"""Admin notifications (app/notify.py, routes/notifications.py, sign-in hooks) on mongomock.
python -m pytest -q tests/test_notify.py"""

from datetime import timedelta
from unittest import mock

from app.mongo.docs import Doc
from tests.test_mongo_radar import NOW, MongoTestCase


class NotifyTests(MongoTestCase):
    def admin(self, uid=1, **kw):
        doc = {"_id": uid, "id": uid, "email": f"a{uid}@x.com", "name": f"A{uid}", "is_admin": True, **kw}
        self.c1["users"].insert_one(doc)
        return Doc(doc, self.c1["users"])

    def test_notify_dedupe_read_and_mute(self):
        from app import notify

        a, b = self.admin(1), self.admin(2)
        self.assertTrue(notify.notify("storage", "Cluster 1 is 80% full", key="s:1:80", dedupe_hours=24, now=NOW))
        self.assertFalse(notify.notify("storage", "again", key="s:1:80", dedupe_hours=24, now=NOW + timedelta(hours=1)))
        self.assertTrue(notify.notify("storage", "a week later", key="s:1:80", dedupe_hours=24, now=NOW + timedelta(days=2)))
        notify.notify("user.login", "B signed in", now=NOW)
        self.assertEqual(notify.unread_count(a), 3)
        items = notify.latest(a)
        self.assertEqual([i["title"] for i in items][0], "a week later")  # newest first
        self.assertEqual(notify.mark_read(a, items[0]["id"]), 1)
        self.assertEqual(notify.unread_count(a), 2)
        self.assertEqual(notify.unread_count(b), 3)  # read state is per admin
        self.assertEqual(notify.mark_read(a), 2)
        self.assertEqual(notify.unread_count(a), 0)
        self.assertEqual(notify.set_muted(b, ["user.login", "nonsense"]), ["user.login"])
        b = Doc(self.c1["users"].find_one({"_id": 2}), self.c1["users"])
        self.assertEqual(notify.unread_count(b), 2)
        self.assertNotIn("user.login", [i["kind"] for i in notify.latest(b)])

    def test_prune_after_30_days(self):
        from app import notify

        notify.notify("user.login", "old", now=NOW - timedelta(days=31))
        notify.notify("user.login", "new", now=NOW)
        self.assertEqual(notify.prune(NOW), 1)
        self.assertEqual([d["title"] for d in self.c1["notifications"].find()], ["new"])

    def test_after_fetch_business_and_storage(self):
        from app import notify

        started = NOW - timedelta(minutes=5)
        self.c1["jobs"].insert_many([{"_id": i, "source": "x", "source_job_id": str(i), "title": f"SAP {i}",
                                      "company": "Acme"} for i in (1, 2)])
        self.c1["job_assessments"].insert_many([
            {"_id": 1, "classification": "Eligible", "changed_at": NOW},
            {"_id": 2, "classification": "Eligible", "changed_at": NOW - timedelta(days=1)},  # before this fetch
        ])
        self.c1["demand_triggers"].insert_one({"_id": 7, "status": "prioritized", "status_changed_at": NOW,
                                               "company": "Wipro", "role_family": "sap", "score": 72.4})
        self.c1["target_companies"].insert_many([
            {"_id": 1, "name": "Alpha", "name_key": "alpha", "jobs_7d": 4},
            {"_id": 2, "name": "Beta", "name_key": "beta", "jobs_7d": 3}])
        before = {1: 0, 2: 3}  # Alpha had no jobs before this fetch
        use = {id(self.c1): 86.0, id(self.c2): 40.0}
        with mock.patch("app.mongo.router.usage_pct", side_effect=lambda db: use[id(db)]), \
                mock.patch("app.ingest.health.check", return_value=[]):
            notify.after_fetch(started, before, log=self.log)
        got = {d["kind"]: d for d in self.c1["notifications"].find()}
        self.assertEqual(got["offshore.eligible"]["title"], "1 new Eligible job (offshore)")
        self.assertEqual(got["offshore.eligible"]["link"], "/jobs/1")
        self.assertIn("Wipro · sap (score 72)", got["opportunity"]["message"])
        self.assertIn("Alpha (4 jobs)", got["target.hiring"]["message"])
        self.assertNotIn("Beta", got["target.hiring"]["message"])
        self.assertEqual(got["storage"]["title"], "MongoDB cluster 1 is 86% full")  # the storage guard's bell
        self.assertIn("storage guard", got["storage"]["message"])

    def test_health_problems_once_a_day(self):
        from app import notify

        problems = [{"source": "lever", "display_name": "Lever", "level": "critical", "kind": "failing",
                     "message": "3 failed runs"},
                    {"source": "x", "display_name": "X", "level": "warning", "kind": "quiet", "message": "0 new"},
                    {"source": "s3_archive", "display_name": "S3 jobs archive", "level": "warning", "kind": "archive",
                     "message": "failed 2 times"}]
        with mock.patch("app.ingest.health.check", return_value=problems):
            notify._health(NOW, self.log)
            notify._health(NOW + timedelta(hours=2), self.log)  # same problems: not repeated
        kinds = sorted(d["kind"] for d in self.c1["notifications"].find())
        self.assertEqual(kinds, ["archive", "source"])  # "quiet" stays on the Sources page only

    def test_routes_admin_only_state(self):
        from app.routes import notifications as r

        a = self.admin(1)
        from app import notify

        notify.notify("user.login", "X signed in", now=NOW)
        out = r.list_notifications(limit=30, user=a)
        self.assertEqual(out["unread"], 1)
        self.assertIn("user.login", out["kinds"])
        r.read_one(out["items"][0]["id"], user=a)
        self.assertEqual(r.unread(user=a)["unread"], 0)
        self.assertEqual(r.muted(r.MutedIn(kinds=["storage"]), user=a)["muted"], ["storage"])

    def test_sign_in_hooks(self):
        from fastapi import HTTPException, Response

        from app import auth

        auth.create_user("bob@x.com", "Bob", auth.hash_password("secret-pass-1"), is_admin=False)
        auth.login(auth.LoginIn(email="bob@x.com", password="secret-pass-1"), Response())
        for _ in range(auth.MAX_FAILS):
            with self.assertRaises(HTTPException):
                auth.login(auth.LoginIn(email="bob@x.com", password="wrong"), Response())
        kinds = [d["kind"] for d in self.c1["notifications"].find().sort("_id", 1)]
        self.assertEqual(kinds, ["user.login", "user.blocked"])
        with auth._fails_lock:
            auth._fails.pop("bob@x.com", None)
