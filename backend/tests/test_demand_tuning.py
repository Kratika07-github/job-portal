"""
Agent 4 demand-2 F points (Agent 3 3.2 labels) and the PR 4 tuning report (pure parts, no database).

    python -m unittest tests.test_demand_tuning -v
"""

import unittest
from datetime import date, timedelta

from app.demand import ledger, score, settings, tuning

T = date(2027, 2, 1)


class FPoints(unittest.TestCase):
    def test_new_labels(self):
        self.assertEqual(score.f_score(2, {"Likely": 2}), 70.0)
        self.assertEqual(score.f_score(4, {"Location limited": 4}), 25.0)
        self.assertEqual(score.f_score(4, {"Restricted": 4}), 0.0)
        self.assertEqual(score.f_score(2, {"Eligible": 1, "Likely": 1}), 85.0)

    def test_only_written_restriction_excludes(self):
        self.assertIsNone(score.excluded_reason(10, 0))  # 10 Location limited: Restricted count is 0
        self.assertIsNotNone(score.excluded_reason(10, 9))

    def test_snapshot_columns(self):
        rows = [{"company_key": "acme", "role_family": "security", "first_seen_on": T, "last_seen_on": T,
                 "posting_count": 1, "offshore_class": c} for c in ("Likely", "Location limited", "Restricted", "Eligible")]
        (row,) = ledger.snapshot_rows(rows, [T], {})
        self.assertEqual((row["likely"], row["location_limited"], row["restricted"], row["eligible"], row["unconfirmed"]),
                         (1, 1, 1, 1, 0))

    def test_why_names_new_labels(self):
        line = score.why("security", 5, 1, {"velocity": 3.0}, {"Likely": 3, "Location limited": 2}, "own")
        self.assertIn("3 Likely", line)
        self.assertIn("2 Location limited", line)


def rows_for(days_back_new: dict, key="acme", family="security", label="Eligible"):
    return {(key, family): {T - timedelta(days=d): (n, {label: n}) for d, n in days_back_new.items()}}


class Replay(unittest.TestCase):
    def setUp(self):
        self.runs = [T - timedelta(days=d) for d in range(80)][::-1]
        self.starts = {"acme": T - timedelta(days=79)}

    def test_burst_fires_and_scores_like_agent4(self):
        new = rows_for({1: 9, 20: 2, 30: 2})  # the design example: 9 recent vs 4 baseline
        (r,) = tuning.replay(new, self.runs, self.starts, {"acme": 100.0}, [T])
        self.assertEqual((r["recent"], r["baseline"], r["low_history"]), (9, 4, False))
        self.assertTrue(tuning.fires(r, 3, 2.0))
        self.assertFalse(tuning.fires(r, 10, 2.0))  # MIN_RECENT 10: not enough
        self.assertEqual(r["f"], 100.0)

    def test_steady_hiring_only_fires_with_a_low_v(self):
        new = rows_for({1: 3, 2: 3, 20: 6, 30: 6, 40: 6, 50: 6})  # 6 in 14 days vs 24 in 56: V ~1.0
        (r,) = tuning.replay(new, self.runs, self.starts, {}, [T])
        self.assertFalse(tuning.fires(r, 3, 1.5))

    def test_aggregators_skipped(self):
        new = rows_for({1: 30}, key=next(iter(score._EXCLUDED_KEYS)))
        self.assertEqual(tuning.replay(new, self.runs, self.starts, {}, [T]), [])

    def test_what_if_has_every_option_and_marks_now(self):
        new = {**rows_for({1: 9, 20: 2, 30: 2}), **rows_for({1: 4, 3: 1}, key="beta", label="Location limited")}
        rows = tuning.replay(new, self.runs, {**self.starts, "beta": T - timedelta(days=79)}, {}, [T])
        w = tuning.what_if(rows, 1)
        self.assertEqual([o["value"] for o in w["acceleration_v"]], list(tuning.OPTIONS["acceleration_v"]))
        self.assertEqual(sum(o["is_now"] for o in w["prioritized_score"]), 1)
        self.assertGreaterEqual(w["min_recent"][0]["signals_per_day"], w["min_recent"][-1]["signals_per_day"])


class Feedback(unittest.TestCase):
    def test_judge(self):
        self.assertEqual(tuning.judge({"status": "confirmed"}, [], []), "good")
        self.assertEqual(tuning.judge({"status": "prioritized"}, ["contacted", "reply"], []), "good")
        self.assertEqual(tuning.judge({"status": "rejected"}, [], []), "bad")
        self.assertEqual(tuning.judge({"status": "prioritized"}, ["contacted", "lost"], ["no_offshore"]), "bad")
        self.assertIsNone(tuning.judge({"status": "prioritized"}, ["contacted", "lost"], ["no_reply"]))
        self.assertIsNone(tuning.judge({"status": "detected"}, [], []))

    def test_no_suggestion_without_feedback(self):
        fb = tuning.feedback([{"verdict": "good", "score": 40, "velocity": 3}] * 3)
        s = tuning.suggest(fb)
        self.assertFalse(s["ready"])
        self.assertIn("3 of 20", s["note"])

    def test_suggests_a_higher_bar_when_low_scores_go_nowhere(self):
        judged = ([{"verdict": "good", "score": 38, "velocity": 3.5}] * 10 +
                  [{"verdict": "bad", "score": 31, "velocity": 2.2}] * 10)
        s = tuning.suggest(tuning.feedback(judged))
        self.assertTrue(s["ready"])
        self.assertEqual(s["changes"]["prioritized_score"]["suggested"], 35.0)
        self.assertEqual(s["changes"]["acceleration_v"]["suggested"], 2.5)

    def test_keeps_settings_when_they_fit(self):
        judged = [{"verdict": "good", "score": 30, "velocity": 2.0}] * 20
        s = tuning.suggest(tuning.feedback(judged))
        self.assertEqual(s["changes"], {})


class State(unittest.TestCase):
    def test_collecting_then_ready(self):
        self.assertEqual(tuning.state(5)[0], "collecting")
        self.assertIn("5 of 28", tuning.state(5)[1])
        self.assertEqual(tuning.state(28)[0], "ready")

    def test_build_from_collecting_has_no_numbers(self):
        data = {"run_days": [T], "days": [T], "new_rows": {}, "starts": {}, "cred": {}, "judged": []}
        doc = tuning.build_from(data, T)
        self.assertEqual(doc["status"], "collecting")
        self.assertNotIn("what_if", doc)

    def test_build_from_ready(self):
        runs = [T - timedelta(days=d) for d in range(40)][::-1]
        data = {"run_days": runs, "days": runs[-28:], "new_rows": rows_for({1: 9, 20: 2}), "starts": {"acme": runs[0]},
                "cred": {}, "judged": []}
        doc = tuning.build_from(data, T)
        self.assertEqual(doc["status"], "ready")
        self.assertIn("what_if", doc)
        self.assertFalse(doc["suggestion"]["ready"])
        self.assertEqual(doc["settings_now"]["prioritized_score"], settings.PRIORITIZED_SCORE)


if __name__ == "__main__":
    unittest.main()
