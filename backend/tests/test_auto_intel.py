"""K1 auto-run after a fetch: which jobs, order of the agents, never breaking the fetch.

    python -m unittest tests.test_auto_intel -v

Needs SQLAlchemy (skipped where it is missing). The database test uses an in-memory SQLite database.
"""

import importlib.util
import types
import unittest
from unittest import mock

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None


class FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _settings(**kw):
    base = {"auto_intel_enabled": True, "auto_intel_max_jobs": 5000}
    base.update(kw)
    return types.SimpleNamespace(**base)


@unittest.skipUnless(HAS_SQLALCHEMY, "SQLAlchemy not installed")
class AfterFetch(unittest.TestCase):
    def run_it(self, ids, intel=None, offshore=None, **kw):
        from app.ingest import auto_intel

        logs = []
        calls = []
        intel = intel or (lambda db, ids, log: calls.append(("intel", list(ids))) or {"new": len(ids)})
        offshore = offshore or (lambda db, ids, log: calls.append(("offshore", list(ids))) or {"new": len(ids)})
        with mock.patch.object(auto_intel, "pending_ids", return_value=ids), \
                mock.patch("app.intel.store.process_ids", side_effect=intel), \
                mock.patch("app.eligibility.store.assess_ids", side_effect=offshore):
            out = auto_intel.after_fetch(logs.append, session_factory=FakeSession, settings=_settings(**kw))
        return out, calls, logs

    def test_switched_off(self):
        out, calls, _ = self.run_it([1, 2], auto_intel_enabled=False)
        self.assertIn("skipped", out)
        self.assertEqual(calls, [])

    def test_nothing_pending(self):
        out, calls, logs = self.run_it([])
        self.assertEqual(out["jobs"], 0)
        self.assertEqual(calls, [])
        self.assertTrue(any("nothing new" in m for m in logs))

    def test_agent2_then_agent3_on_the_same_jobs(self):
        out, calls, _ = self.run_it([5, 3])
        self.assertEqual(calls, [("intel", [5, 3]), ("offshore", [5, 3])])
        self.assertEqual(out["jobs"], 2)
        self.assertIn("seconds", out)

    def test_agent2_failure_never_raises_and_skips_agent3(self):
        def boom(db, ids, log):
            raise RuntimeError("db down")
        out, calls, logs = self.run_it([1], intel=boom)
        self.assertIn("error", out)
        self.assertEqual(calls, [])
        self.assertTrue(any("Agent 2 failed" in m for m in logs))

    def test_agent3_failure_never_raises(self):
        def boom(db, ids, log):
            raise RuntimeError("table missing")
        out, calls, logs = self.run_it([1], offshore=boom)
        self.assertEqual(calls, [("intel", [1])])
        self.assertIn("error", out)
        self.assertTrue(any("Agent 3 failed" in m for m in logs))


@unittest.skipUnless(HAS_SQLALCHEMY, "SQLAlchemy not installed")
class PendingIds(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import StaticPool

        from app.db import Base
        from app.intel.store import JobIntel
        from app.models import Job, JobEvent

        self.Job = Job
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine, tables=[Job.__table__, JobIntel.__table__, JobEvent.__table__])
        self.db = Session(self.engine)
        for i in range(1, 6):
            self.db.add(Job(id=i, source="greenhouse", source_job_id=f"g-{i}", title="Java Developer", company="Acme",
                            description="Java and Spring."))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_jobs_without_intel_newest_first_and_capped(self):
        from app.ingest.auto_intel import pending_ids
        from app.intel.store import process_ids

        process_ids(self.db, [1, 2], log=lambda m: None)
        self.assertEqual(pending_ids(self.db, 0), [5, 4, 3])
        self.assertEqual(pending_ids(self.db, 2), [5, 4])


if __name__ == "__main__":
    unittest.main()
