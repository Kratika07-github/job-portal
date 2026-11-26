"""
Agent 3 step 3.3 tests: python -m unittest tests.test_eligibility_store -v
The record tests need nothing; the store tests use an in-memory SQLite database (skipped where SQLAlchemy is missing).
"""

import importlib.util
import unittest
from datetime import datetime, timezone

from app.eligibility import record
from app.eligibility.settings import DEFAULT, Business

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None

ELIGIBLE_INTEL = {"work_model": {"value": "remote", "source": "rule", "evidence": "Remote"}, "restrictions": {},
                  "contracting_open": {"c2c_accepted": {"value": True, "source": "rule", "evidence": "C2C ok"}},
                  "eligible_countries": [{"value": "india", "source": "rule", "evidence": "candidates in India"}],
                  "engagement": {"value": "contract", "source": "rule", "evidence": "6 month contract"}}
US_ONLY_INTEL = {**ELIGIBLE_INTEL, "eligible_countries": [{"value": "only:US", "source": "rule", "evidence": "US only"}]}


class Record(unittest.TestCase):
    def test_hash_changes_with_each_input(self):
        base = record.assessment_hash("h1", "rules-10", DEFAULT)
        self.assertEqual(base, record.assessment_hash("h1", "rules-10", DEFAULT))
        self.assertNotEqual(base, record.assessment_hash("h2", "rules-10", DEFAULT))
        self.assertNotEqual(base, record.assessment_hash("h1", "rules-11", DEFAULT))
        self.assertNotEqual(base, record.assessment_hash("h1", "rules-10", Business(travel_ok=True)))

    def test_settings_fingerprint_is_stable(self):
        a = Business(accepted_engagements=frozenset({"contract", "freelance", "contract_to_hire"}))
        b = Business(accepted_engagements=frozenset({"freelance", "contract_to_hire", "contract"}))
        self.assertEqual(record.settings_fingerprint(a), record.settings_fingerprint(b))

    def test_row_values(self):
        from app.eligibility.assess import assess

        r = assess({"title": "Dev", "description": ""}, intel=ELIGIBLE_INTEL)
        v = record.row_values(r)
        self.assertEqual(v["classification"], "Eligible")
        self.assertEqual(v["geography_status"], "confirmed_yes")
        self.assertEqual(v["engagement_status"], "confirmed_yes")
        self.assertIsNone(v["next_question"])

    def test_event_shape(self):
        r = {"classification": "Restricted", "reasons": ["geography: only US"] * 9, "next_question": None,
             "assess_version": "3.1.2", "india_based": False}
        e = record.event(7, "greenhouse", "abc", "Acme", "Dev", r, "Unconfirmed", "f" * 64)
        self.assertEqual(e["event_type"], "offshore.assessed")
        self.assertEqual(e["payload"]["previous"], "Unconfirmed")
        self.assertEqual(len(e["payload"]["reasons"]), 5)
        self.assertEqual(e["idempotency_key"], "offshore.assessed:7:" + "f" * 16)
        self.assertTrue(e["producer_version"].startswith("offshore_feasibility/"))


@unittest.skipUnless(HAS_SQLALCHEMY, "SQLAlchemy not installed")
class Store(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.db import Base
        from app.eligibility.store import JobAssessment
        from app.intel.store import JobIntel
        from app.models import Job, JobEvent

        self.Job, self.JobIntel, self.JobAssessment, self.JobEvent = Job, JobIntel, JobAssessment, JobEvent
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine, tables=[Job.__table__, JobIntel.__table__, JobAssessment.__table__,
                                                      JobEvent.__table__])
        self.db = Session(self.engine)
        now = datetime.now(timezone.utc)
        self.db.add(Job(id=1, source="greenhouse", source_job_id="g1", title="Java Developer", company="Acme",
                        description="Remote, candidates in India. 6 month contract, C2C ok."))
        self.db.add(Job(id=2, source="lever", source_job_id="l2", title="Nurse", company="Clinic", description="On-site."))
        self.db.add(JobIntel(job_id=1, rules_version="rules-10", input_hash="h1", lifecycle_state="normalized",
                             has_restriction=False, data=dict(ELIGIBLE_INTEL), processed_at=now))
        self.db.commit()  # job 2 has no job_intel

    def tearDown(self):
        self.db.close()

    def events(self):
        from sqlalchemy import select

        return list(self.db.scalars(select(self.JobEvent).where(self.JobEvent.event_type == "offshore.assessed")))

    def test_store_skip_change_and_lifecycle(self):
        from app.eligibility.store import assess_ids, stats

        c = assess_ids(self.db, [1, 2], log=lambda *a: None)
        self.assertEqual((c["new"], c["no_intel"], c["events"], c["marked_classified"]), (1, 1, 1, 1))
        saved = self.db.get(self.JobAssessment, 1)
        self.assertEqual(saved.classification, "Eligible")
        self.assertEqual(self.db.get(self.JobIntel, 1).lifecycle_state, "classified")
        self.assertEqual(len(self.events()), 1)

        c = assess_ids(self.db, [1], log=lambda *a: None)  # nothing changed
        self.assertEqual((c["unchanged"], c["new"], c["updated"]), (1, 0, 0))

        c = assess_ids(self.db, [1], refresh=True, log=lambda *a: None)  # refresh, same answer: no new event
        self.assertEqual((c["updated"], c["classification_changed"]), (1, 0))
        self.assertEqual(len(self.events()), 1)

        intel = self.db.get(self.JobIntel, 1)  # Agent 2 rebuilt the job: now US only
        intel.input_hash, intel.data, intel.lifecycle_state = "h2", dict(US_ONLY_INTEL), "updated"
        self.db.commit()
        c = assess_ids(self.db, [1], log=lambda *a: None)
        self.assertEqual((c["updated"], c["classification_changed"]), (1, 1))
        self.db.expire_all()
        self.assertEqual(self.db.get(self.JobAssessment, 1).classification, "Restricted")
        self.assertEqual(self.events()[-1].payload["previous"], "Eligible")
        self.assertEqual(stats(self.db)["classification"], {"Restricted": 1})

    def test_dry_run_writes_nothing(self):
        from app.eligibility.store import assess_ids

        c = assess_ids(self.db, [1], dry_run=True, log=lambda *a: None)
        self.assertEqual(c["new"], 1)
        self.assertIsNone(self.db.get(self.JobAssessment, 1))
        self.assertEqual(self.events(), [])
        self.assertEqual(self.db.get(self.JobIntel, 1).lifecycle_state, "normalized")

    def test_run_newest_with_intel(self):
        from app.eligibility.store import run

        c = run(self.db, limit=10, log=lambda *a: None)
        self.assertEqual((c["seen"], c["new"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
