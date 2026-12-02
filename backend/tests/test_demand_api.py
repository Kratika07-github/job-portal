"""
Agent 4 API (PR 3): the route functions on mongomock (MongoDB in memory). Skipped where FastAPI or mongomock is
missing. Sign-in (401) and request validation (422) are FastAPI's: checked on the test DB
with demand_pg_check.py, not here.

    python -m unittest tests.test_demand_api -v
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone

HAS_DEPS = importlib.util.find_spec("fastapi") is not None
TODAY = datetime.now(timezone.utc).date()


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_DEPS and HAS_MONGOMOCK, "FastAPI / mongomock not installed")
class DemandApi(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.demand import store
        from app.mongo.docs import Doc
        from app.routes import opportunities as api

        self.store, self.api = store, api
        self.member = Doc({"_id": 1, "id": 1, "email": "member@qa.example.test", "is_admin": False})
        self.admin = Doc({"_id": 2, "id": 2, "email": "admin@qa.example.test", "is_admin": True})
        self.seed("acme", "Acme", "salesforce", recent=9, restricted=2)  # the design example: score 36.2
        self.seed("usonly", "US Only Co", "security", recent=4, restricted=4)  # excluded
        self.seed("smallco", "Small Co", "sap", recent=5, baseline=20)  # fires? V < 2 -> no trigger
        for back in range(14, 70):  # every day of the 56-day baseline window was recorded
            day = self.store.D(TODAY - timedelta(days=back))
            self.c1["demand_runs"].insert_one({"_id": day, "day": day, "recorded_at": day, "coverage_pct": 100.0,
                                               "counts": {}})
        self.store.score_day(None, TODAY, log=lambda *_: None)
        self.acme = self.trigger("acme")

    def snap(self, day, key, family, new, **classes):
        row = {"day": self.store.D(day), "company_key": key, "role_family": family, "new_openings": new,
               "open_openings": new, "postings": new, "eligible": 0, "unconfirmed": 0, "review": 0, "restricted": 0}
        row.update(classes)
        self.c1["demand_snapshots"].insert_one({"_id": self.store._snapshot_id(day, key, family), **row})

    def seed(self, key, name, family, recent, restricted=0, baseline=4):
        from app.mongo import ids

        s = self.store
        self.c1["demand_companies"].insert_one({"_id": key, "company_key": key, "company": name,
                                                "history_start": s.D(TODAY - timedelta(days=80)), "target_id": None,
                                                "company_type": None, "is_staffing": False})
        self.snap(TODAY - timedelta(days=30), key, family, baseline)
        eligible = 2 if recent - restricted >= 2 else 0
        self.snap(TODAY - timedelta(days=1), key, family, recent, eligible=eligible,
                  unconfirmed=recent - restricted - eligible, restricted=restricted)
        for i in range(recent):
            job_id = abs(hash((key, i))) % 10_000_000 + 1
            self.c1["jobs"].insert_one({"_id": job_id, "id": job_id, "source": "greenhouse", "source_job_id": f"{key}{i}",
                                        "title": f"{name} role {i}", "company": name,
                                        "job_url": f"https://example.test/{key}/{i}"})
            oid = ids.next_id(self.c1, "opening_ledger")
            self.c1["opening_ledger"].insert_one({"_id": oid, "id": oid, "cluster_key": f"{key}|{family} {i}|remote",
                                                  "company_key": key, "company": name, "role_family": family,
                                                  "first_seen_on": s.D(TODAY - timedelta(days=1)),
                                                  "last_seen_on": s.D(TODAY - timedelta(days=1)), "posting_count": 1,
                                                  "sources": "greenhouse", "job_ids": [job_id]})

    def trigger(self, key):
        from app.mongo.docs import Doc

        t = self.c1["demand_triggers"].find_one({"company_key": key})
        if t is None:
            return None
        d = Doc(t)
        d["id"] = t["_id"]
        return d

    def listing(self, **kw):
        args = dict(status=None, role_family=None, company=None, min_score=0.0, include_excluded=False, sales_stage=None,
                    page=1, page_size=25)
        args.update(kw)
        return self.api.list_opportunities(**args)

    def move(self, status, user, trigger=None):
        return self.api.change_status((trigger or self.acme).id, self.api.StatusChange(status=status, note="qa"),
                                      user=user)

    def test_queue_default_is_open_and_not_excluded(self):
        out = self.listing()
        self.assertEqual([i["company"] for i in out["items"]], ["Acme"])
        self.assertEqual((out["total"], out["items"][0]["score"], out["items"][0]["status"]), (1, 36.2, "prioritized"))
        self.assertEqual(out["items"][0]["score_max_now"], 70.0)  # P = 0; R counts since demand-3
        self.assertEqual((out["items"][0]["signal_kind"], out["items"][0]["signal_note"]), ("acceleration", None))
        self.assertIsNone(self.trigger("smallco"))  # steady hiring (V under 2) makes no trigger

    def test_filters_and_paging(self):
        self.assertEqual(self.listing(include_excluded=True)["total"], 2)
        self.assertEqual(self.listing(company="acm")["total"], 1)
        self.assertEqual(self.listing(role_family="sap")["total"], 0)
        self.assertEqual(self.listing(min_score=40)["total"], 0)
        self.assertEqual(self.listing(status="detected", include_excluded=True)["items"][0]["company"], "US Only Co")
        out = self.listing(include_excluded=True, page_size=1, page=2)
        self.assertEqual((len(out["items"]), out["pages"]), (1, 2))

    def test_low_history_says_volume(self):
        s = self.store
        self.c1["demand_companies"].insert_one({"_id": "newco", "company_key": "newco", "company": "NewCo",
                                                "history_start": s.D(TODAY - timedelta(days=3)), "is_staffing": False})
        self.snap(TODAY, "newco", "sap", 6)
        self.store.score_day(None, TODAY, log=lambda *_: None)
        item = self.listing(company="NewCo")["items"][0]
        self.assertEqual(item["signal_kind"], "volume")
        self.assertIn("not acceleration", item["signal_note"])
        self.assertIn("not acceleration", item["why"])

    def test_detail_and_404(self):
        from fastapi import HTTPException
        d = self.api.get_opportunity(self.acme.id)
        self.assertEqual([h["to"] for h in d["status_history"]], ["detected", "prioritized"])
        self.assertEqual(d["signals"][0]["type"], "hiring_velocity")
        self.assertEqual(d["skills"][0]["project"], "Salesforce Revenue Cloud rollout")
        self.assertEqual(d["history_start"], (TODAY - timedelta(days=80)).isoformat())
        with self.assertRaises(HTTPException) as ctx:
            self.api.get_opportunity(999999)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_evidence_links_live_jobs(self):
        ev = self.api.opportunity_evidence(self.acme.id)
        self.assertEqual(len(ev["openings"]), 9)
        first = ev["openings"][0]
        self.assertTrue(first["jobs"][0]["url"].startswith("https://example.test/acme/"))
        self.assertEqual(first["sources"], ["greenhouse"])

    def test_evidence_keeps_the_original_link_after_cleanup(self):
        row = self.c1["opening_ledger"].find_one({"company_key": "acme"})
        self.c1["opening_ledger"].update_one({"_id": row["_id"]}, {"$set": {"url": "https://boards.test/acme/1",
                                                                          "title": "Salesforce Developer"}})
        self.c1["jobs"].delete_many({"_id": {"$in": row["job_ids"]}})  # the 4-day cleanup
        ev = self.api.opportunity_evidence(self.acme.id)
        gone = next(o for o in ev["openings"] if o["cluster_key"] == row["cluster_key"])
        self.assertEqual(gone["jobs"], [])
        self.assertEqual((gone["url"], gone["title"]), ("https://boards.test/acme/1", "Salesforce Developer"))

    def test_member_can_qualify_but_not_confirm(self):
        from fastapi import HTTPException
        out = self.move("buyer_qualification", self.member)
        self.assertEqual(out["status"], "buyer_qualification")
        with self.assertRaises(HTTPException) as ctx:
            self.move("confirmed", self.member)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self.move("confirmed", self.admin)["status"], "confirmed")
        hist = self.api.get_opportunity(self.acme.id)["status_history"]
        self.assertEqual([(h["to"], h["by_user"]) for h in hist][-2:],
                         [("buyer_qualification", self.member.id), ("confirmed", self.admin.id)])

    def test_steps_not_allowed(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            self.move("nurture", self.member)  # prioritized -> nurture is not a step
        self.assertEqual(ctx.exception.status_code, 409)
        self.move("rejected", self.member)
        with self.assertRaises(HTTPException) as ctx:
            self.move("buyer_qualification", self.admin)  # rejected is final
        self.assertEqual(ctx.exception.status_code, 409)

    def test_daily_run_keeps_a_persons_status(self):
        self.move("buyer_qualification", self.member)
        self.store.score_day(None, TODAY, log=lambda *_: None)
        self.assertEqual(self.trigger("acme").status, "buyer_qualification")

    def test_velocity_series_fills_zero_days(self):
        out = self.api.demand_velocity(company_key="acme", role_family="salesforce", days=35)
        self.assertEqual(len(out["series"]), 35)
        by_day = {d["day"]: d["new_openings"] for d in out["series"]}
        self.assertEqual(by_day[(TODAY - timedelta(days=1)).isoformat()], 9)
        self.assertEqual(by_day[(TODAY - timedelta(days=30)).isoformat()], 4)
        self.assertEqual(sum(by_day.values()), 13)

    def test_stats(self):
        s = self.api.demand_stats()
        self.assertEqual((s["triggers_by_status"]["prioritized"], s["triggers_by_status"]["detected"]), (1, 1))
        self.assertEqual(s["triggers_excluded"], 1)
        self.assertEqual(s["last_signal_day"], TODAY.isoformat())


if __name__ == "__main__":
    unittest.main()
