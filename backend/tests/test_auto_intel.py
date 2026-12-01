"""K1 auto-run after a fetch: which jobs, order of the agents, never breaking the fetch.

    python -m unittest tests.test_auto_intel -v

The pending-jobs test uses mongomock (skipped where it is missing).
"""

import importlib.util
import types
import unittest
from unittest import mock



class FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _settings(**kw):
    base = {"auto_intel_enabled": True, "auto_intel_max_jobs": 5000}
    base.update(kw)
    return types.SimpleNamespace(**base)


class AfterFetch(unittest.TestCase):
    def run_it(self, ids, intel=None, offshore=None, stale=(), left=1, **kw):
        from app.ingest import auto_intel

        logs = []
        calls = []
        intel = intel or (lambda db, ids, log: calls.append(("intel", list(ids))) or {"new": len(ids)})
        offshore = offshore or (lambda db, ids, log: calls.append(("offshore", list(ids))) or {"new": len(ids)})
        # stale_ids / stale_left read MongoDB: always replaced here, so these tests never touch a real database
        self.stale = mock.Mock(side_effect=lambda limit, skip=(): list(stale)[:limit])
        self.done = mock.Mock()
        with mock.patch.object(auto_intel, "pending_ids", return_value=ids), \
                mock.patch.object(auto_intel, "stale_ids", self.stale), \
                mock.patch.object(auto_intel, "stale_left", return_value=left), \
                mock.patch.object(auto_intel, "_all_on_new_rules", self.done), \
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

    def test_older_rules_after_new_jobs(self):
        out, calls, _ = self.run_it([5, 3], stale=[9, 8])
        self.assertEqual(calls, [("intel", [5, 3, 9, 8]), ("offshore", [5, 3, 9, 8])])
        self.assertEqual((out["jobs"], out["older_rules"], out["older_rules_left"]), (4, 2, 1))
        self.assertEqual(self.stale.call_args.kwargs["skip"], [5, 3])
        self.done.assert_not_called()

    def test_older_rules_only_in_the_room_left(self):
        self.run_it([5, 3], stale=[9, 8, 7], auto_intel_max_jobs=3, auto_intel_refresh_per_run=2000)
        self.assertEqual(self.stale.call_args.args[0], 1)  # 3 per run, 2 taken by new / changed jobs
        self.run_it([5, 3], stale=[9], auto_intel_max_jobs=2)
        self.stale.assert_not_called()  # no room left

    def test_older_rules_switched_off(self):
        out, calls, _ = self.run_it([5], stale=[9], auto_intel_refresh_per_run=0)
        self.stale.assert_not_called()
        self.assertEqual(calls[0], ("intel", [5]))
        self.assertNotIn("older_rules", out)

    def test_bell_when_the_last_older_rules_job_is_done(self):
        self.run_it([], stale=[9], left=0)
        self.done.assert_called_once()

    def test_agent3_failure_never_raises(self):
        def boom(db, ids, log):
            raise RuntimeError("table missing")
        out, calls, logs = self.run_it([1], offshore=boom)
        self.assertEqual(calls, [("intel", [1])])
        self.assertIn("error", out)
        self.assertTrue(any("Agent 3 failed" in m for m in logs))


try:
    import mongomock  # noqa: F401
    from tests.test_mongo_radar import MongoTestCase
    HAS_MONGOMOCK = True
except ImportError:
    MongoTestCase, HAS_MONGOMOCK = unittest.TestCase, False


@unittest.skipUnless(HAS_MONGOMOCK, "pip install mongomock")
class PendingIds(MongoTestCase):
    def setUp(self):
        super().setUp()
        from app.mongo import codec

        for i in range(1, 6):
            self.c1["jobs"].insert_one({"_id": i, "id": i, "source": "greenhouse", "source_job_id": f"g-{i}",
                                        "title": "Java Developer", "company": "Acme"})
            self.c2["job_texts"].insert_one({"_id": i, "z": codec.pack_text("Java and Spring.")})

    def test_stale_ids_newest_first_skip_and_count(self):
        from app.ingest.auto_intel import stale_ids, stale_left
        from app.intel.rules import RULES_VERSION
        from app.intel.store import process_ids

        process_ids(None, [1, 2, 3, 4], log=lambda m: None)
        self.c1["job_intel"].update_many({"_id": {"$in": [1, 3, 4]}}, {"$set": {"rules_version": "rules-1"}})
        self.assertEqual(stale_ids(10), [4, 3, 1])
        self.assertEqual(stale_ids(2, skip=[4]), [3, 1])
        self.assertEqual(stale_ids(0), [])
        self.assertEqual(stale_left(), 3)
        process_ids(None, [1, 3, 4], log=lambda m: None)  # rebuilt with the current rules
        self.assertEqual(stale_left(), 0)
        self.assertEqual({d["rules_version"] for d in self.c1["job_intel"].find()}, {RULES_VERSION})

    def test_all_on_new_rules_bell_once(self):
        from app.ingest.auto_intel import _all_on_new_rules

        _all_on_new_rules(lambda m: None)
        _all_on_new_rules(lambda m: None)
        self.assertEqual(self.c1["notifications"].count_documents({"kind": "agent2.rules"}), 1)

    def test_jobs_without_intel_newest_first_and_capped(self):
        from app.ingest.auto_intel import pending_ids
        from app.intel.store import process_ids

        process_ids(None, [1, 2], log=lambda m: None)
        self.assertEqual(pending_ids(None, 0), [5, 4, 3])
        self.assertEqual(pending_ids(None, 2), [5, 4])


if __name__ == "__main__":
    unittest.main()
