"""
Agent 4 API (PR 3): the route functions on an in-memory SQLite database with the real models. Skipped where
SQLAlchemy or FastAPI is missing. Sign-in (401) and request validation (422) are FastAPI's: checked on the test DB
with demand_pg_check.py, not here.

    python -m unittest tests.test_demand_api -v
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone

HAS_DEPS = importlib.util.find_spec("sqlalchemy") is not None and importlib.util.find_spec("fastapi") is not None
TODAY = datetime.now(timezone.utc).date()


@unittest.skipUnless(HAS_DEPS, "SQLAlchemy / FastAPI not installed")
class DemandApi(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import StaticPool

        from app.db import Base
        from app.demand import store
        from app.eligibility.store import JobAssessment
        from app.intel.store import JobIntel
        from app.models import Job, JobEvent, TargetCompany, User
        from app.routes import opportunities as api

        self.store, self.api, self.Job, self.User = store, api, Job, User
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(self.engine, "connect")
        def _fk_on(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        tables = [Job, JobIntel, JobAssessment, TargetCompany, User, JobEvent] + store.TABLES
        Base.metadata.create_all(self.engine, tables=[t.__table__ for t in tables])
        self.db = Session(self.engine)
        self.member = User(email="member@qa.example.test", password_hash="x", is_admin=False)
        self.admin = User(email="admin@qa.example.test", password_hash="x", is_admin=True)
        self.db.add_all([self.member, self.admin])
        self.seed("acme", "Acme", "salesforce", recent=9, restricted=2)  # the design example: score 36.2
        self.seed("usonly", "US Only Co", "security", recent=4, restricted=4)  # excluded
        self.seed("smallco", "Small Co", "sap", recent=5, baseline=20)  # fires? V < 2 -> no trigger
        self.store.score_day(self.db, TODAY, log=lambda *_: None)
        self.db.commit()
        self.acme = self.trigger("acme")

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def seed(self, key, name, family, recent, restricted=0, baseline=4):
        s = self.store
        self.db.add(s.DemandCompany(company_key=key, company=name, history_start=TODAY - timedelta(days=39)))
        self.db.add(s.DemandSnapshot(day=TODAY - timedelta(days=30), company_key=key, role_family=family,
                                     new_openings=baseline, open_openings=baseline, postings=baseline))
        eligible = 2 if recent - restricted >= 2 else 0
        self.db.add(s.DemandSnapshot(day=TODAY - timedelta(days=1), company_key=key, role_family=family,
                                     new_openings=recent, open_openings=recent, postings=recent, eligible=eligible,
                                     unconfirmed=recent - restricted - eligible, restricted=restricted))
        for i in range(recent):
            job_id = abs(hash((key, i))) % 10_000_000 + 1
            self.db.add(self.Job(id=job_id, source="greenhouse", source_job_id=f"{key}{i}", title=f"{name} role {i}",
                                 company=name, job_url=f"https://example.test/{key}/{i}"))
            self.db.add(s.OpeningLedger(cluster_key=f"{key}|{family} {i}|remote", company_key=key, company=name,
                                        role_family=family, first_seen_on=TODAY - timedelta(days=1),
                                        last_seen_on=TODAY - timedelta(days=1), posting_count=1, sources="greenhouse",
                                        job_ids=[job_id]))
        self.db.flush()

    def trigger(self, key):
        from sqlalchemy import select
        return self.db.scalar(select(self.store.DemandTrigger).where(self.store.DemandTrigger.company_key == key))

    def listing(self, **kw):
        args = dict(status=None, role_family=None, company=None, min_score=0.0, include_excluded=False, page=1,
                    page_size=25, db=self.db)
        args.update(kw)
        return self.api.list_opportunities(**args)

    def move(self, status, user, trigger=None):
        return self.api.change_status((trigger or self.acme).id, self.api.StatusChange(status=status, note="qa"),
                                      user=user, db=self.db)

    def test_queue_default_is_open_and_not_excluded(self):
        out = self.listing()
        self.assertEqual([i["company"] for i in out["items"]], ["Acme"])
        self.assertEqual((out["total"], out["items"][0]["score"], out["items"][0]["status"]), (1, 36.2, "prioritized"))
        self.assertEqual(out["items"][0]["score_max_now"], 50.0)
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
        self.db.add(s.DemandCompany(company_key="newco", company="NewCo", history_start=TODAY - timedelta(days=3)))
        self.db.add(s.DemandSnapshot(day=TODAY, company_key="newco", role_family="sap", new_openings=6,
                                     open_openings=6, postings=6))
        self.db.commit()
        self.store.score_day(self.db, TODAY, log=lambda *_: None)
        self.db.commit()
        item = self.listing(company="NewCo")["items"][0]
        self.assertEqual(item["signal_kind"], "volume")
        self.assertIn("not acceleration", item["signal_note"])
        self.assertIn("not acceleration", item["why"])

    def test_detail_and_404(self):
        from fastapi import HTTPException
        d = self.api.get_opportunity(self.acme.id, db=self.db)
        self.assertEqual([h["to"] for h in d["status_history"]], ["detected", "prioritized"])
        self.assertEqual(d["signals"][0]["type"], "hiring_velocity")
        self.assertEqual(d["skills"][0]["project"], "Salesforce Revenue Cloud rollout")
        self.assertEqual(d["history_start"], (TODAY - timedelta(days=39)).isoformat())
        with self.assertRaises(HTTPException) as ctx:
            self.api.get_opportunity(999999, db=self.db)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_evidence_links_live_jobs(self):
        ev = self.api.opportunity_evidence(self.acme.id, db=self.db)
        self.assertEqual(len(ev["openings"]), 9)
        first = ev["openings"][0]
        self.assertTrue(first["jobs"][0]["url"].startswith("https://example.test/acme/"))
        self.assertEqual(first["sources"], ["greenhouse"])

    def test_member_can_qualify_but_not_confirm(self):
        from fastapi import HTTPException
        out = self.move("buyer_qualification", self.member)
        self.assertEqual(out["status"], "buyer_qualification")
        with self.assertRaises(HTTPException) as ctx:
            self.move("confirmed", self.member)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self.move("confirmed", self.admin)["status"], "confirmed")
        hist = self.api.get_opportunity(self.acme.id, db=self.db)["status_history"]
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
        self.store.score_day(self.db, TODAY, log=lambda *_: None)
        self.db.commit()
        self.assertEqual(self.trigger("acme").status, "buyer_qualification")

    def test_velocity_series_fills_zero_days(self):
        out = self.api.demand_velocity(company_key="acme", role_family="salesforce", days=35, db=self.db)
        self.assertEqual(len(out["series"]), 35)
        by_day = {d["day"]: d["new_openings"] for d in out["series"]}
        self.assertEqual(by_day[(TODAY - timedelta(days=1)).isoformat()], 9)
        self.assertEqual(by_day[(TODAY - timedelta(days=30)).isoformat()], 4)
        self.assertEqual(sum(by_day.values()), 13)

    def test_stats(self):
        s = self.api.demand_stats(db=self.db)
        self.assertEqual((s["triggers_by_status"]["prioritized"], s["triggers_by_status"]["detected"]), (1, 1))
        self.assertEqual(s["triggers_excluded"], 1)
        self.assertEqual(s["last_signal_day"], TODAY.isoformat())


if __name__ == "__main__":
    unittest.main()
