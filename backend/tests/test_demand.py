"""
Agent 4 (Project Trigger Detective) unit tests: the opening ledger logic, no database.

    python -m unittest tests.test_demand -v
"""

import unittest
from datetime import date, datetime, timedelta, timezone

from app.demand import ledger, settings
from app.demand.ledger import Opening, Posting

TODAY = date(2026, 12, 1)


def at(day: date, hour: int = 9) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)


def posting(job_id, cluster="acme|salesforce developer|remote", company="Acme Inc.", family="salesforce",
            source="greenhouse", posted=TODAY, seen=TODAY, cls=None, assessed=None, positions=None, url=None,
            title=None):
    return Posting(job_id=job_id, company=company, source=source, posted_at=at(posted) if posted else None,
                   first_seen_at=at(seen), cluster_key=cluster, role_family=family, positions_explicit=positions,
                   offshore_class=cls, assessed_at=assessed, url=url, title=title)


class GroupOpenings(unittest.TestCase):
    def test_one_cluster_is_one_opening(self):
        out = ledger.group_openings([posting(1), posting(2, source="lever"), posting(3, source="greenhouse")], TODAY)
        self.assertEqual(list(out), ["acme|salesforce developer|remote"])
        o = out["acme|salesforce developer|remote"]
        self.assertEqual((o.posting_count, o.sources, o.job_ids), (3, ["greenhouse", "lever"], [1, 2, 3]))
        self.assertEqual(o.company_key, "acme")

    def test_skips_postings_without_key_family_or_company(self):
        out = ledger.group_openings([posting(1, cluster=None), posting(2, family=None), posting(3, company="  ")], TODAY)
        self.assertEqual(out, {})

    def test_first_seen_is_the_posting_day_inside_the_window(self):
        o = ledger.group_openings([posting(1, posted=TODAY - timedelta(days=2))], TODAY)["acme|salesforce developer|remote"]
        self.assertEqual(o.first_seen_on, TODAY - timedelta(days=2))
        old = ledger.group_openings([posting(1, posted=TODAY - timedelta(days=30))], TODAY)
        self.assertEqual(old["acme|salesforce developer|remote"].first_seen_on, ledger.window_start(TODAY))
        future = ledger.group_openings([posting(1, posted=TODAY + timedelta(days=3))], TODAY)
        self.assertEqual(future["acme|salesforce developer|remote"].first_seen_on, TODAY)

    def test_no_posting_date_uses_first_fetch_day(self):
        o = ledger.group_openings([posting(1, posted=None, seen=TODAY - timedelta(days=1))], TODAY)
        self.assertEqual(o["acme|salesforce developer|remote"].first_seen_on, TODAY - timedelta(days=1))

    def test_fetched_on_is_the_first_fetch_day(self):
        o = ledger.group_openings([posting(1, seen=TODAY - timedelta(days=3)), posting(2, seen=TODAY)], TODAY)
        self.assertEqual(o["acme|salesforce developer|remote"].fetched_on, TODAY - timedelta(days=3))

    def test_offshore_class_is_the_latest_assessment(self):
        o = ledger.group_openings([posting(1, cls="Restricted", assessed=at(TODAY, 8)),
                                   posting(2, cls="Eligible", assessed=at(TODAY, 10)), posting(3)], TODAY)
        self.assertEqual(o["acme|salesforce developer|remote"].offshore_class, "Eligible")

    def test_naive_and_aware_datetimes_mix(self):
        naive = Posting(job_id=1, company="Acme", source="x", posted_at=datetime(2026, 11, 30, 23), cluster_key="k",
                        first_seen_at=datetime(2026, 11, 30, 23), role_family="salesforce", offshore_class="Review",
                        assessed_at=datetime(2026, 11, 30, 23))
        o = ledger.group_openings([naive, posting(2, cluster="k", company="Acme", cls="Eligible", assessed=at(TODAY))], TODAY)
        self.assertEqual((o["k"].first_seen_on, o["k"].offshore_class), (date(2026, 11, 30), "Eligible"))

    def test_positions_explicit_is_the_highest_stated(self):
        o = ledger.group_openings([posting(1, positions=3), posting(2, positions=5), posting(3)], TODAY)
        self.assertEqual(o["acme|salesforce developer|remote"].positions_explicit, 5)

    def test_job_ids_are_capped(self):
        o = ledger.group_openings([posting(i) for i in range(1, settings.JOB_IDS_KEPT + 6)], TODAY)
        self.assertEqual(len(o["acme|salesforce developer|remote"].job_ids), settings.JOB_IDS_KEPT)


def opening(**kw):
    base = dict(cluster_key="k", company_key="acme", company="Acme", role_family="salesforce",
                first_seen_on=TODAY, fetched_on=TODAY, job_ids=[1], sources=["greenhouse"], posting_count=1)
    base.update(kw)
    return Opening(**base)


class OriginalLink(unittest.TestCase):
    """The page links to the original posting once the cleanup has removed the job (Kratika, 1 Dec)."""

    def test_oldest_posting_with_a_link_wins(self):
        (o,) = ledger.group_openings([posting(5, url=None, title=" "), posting(3, url="https://b.test/3", title="SF Dev"),
                                      posting(9, url="https://c.test/9", title="Other")], TODAY).values()
        self.assertEqual((o.url, o.title), ("https://b.test/3", "SF Dev"))

    def test_no_link_is_none(self):
        (o,) = ledger.group_openings([posting(1)], TODAY).values()
        self.assertEqual((o.url, o.title), (None, None))

    def test_merge_keeps_the_first_link(self):
        new = ledger.merge(None, opening(url="https://a.test/1", title="A"), TODAY)
        self.assertEqual((new["url"], new["title"]), ("https://a.test/1", "A"))
        known = {"first_seen_on": TODAY, "last_seen_on": TODAY, "posting_count": 1, "positions_explicit": None,
                 "sources": None, "offshore_class": None, "url": "https://a.test/1", "title": "A"}
        again = ledger.merge(known, opening(url="https://b.test/2", title="B"), TODAY)
        self.assertEqual((again["url"], again["title"]), ("https://a.test/1", "A"))
        old_row = {**known, "url": None, "title": None}  # recorded before 1 Dec: filled on the next sighting
        self.assertEqual(ledger.merge(old_row, opening(url="https://b.test/2"), TODAY)["url"], "https://b.test/2")


class Merge(unittest.TestCase):
    def test_new_opening(self):
        v = ledger.merge(None, opening(first_seen_on=TODAY - timedelta(days=1)), TODAY)
        self.assertEqual((v["first_seen_on"], v["last_seen_on"]), (TODAY - timedelta(days=1), TODAY))

    def test_seen_again_keeps_first_seen_and_merges(self):
        known = {"first_seen_on": TODAY - timedelta(days=20), "last_seen_on": TODAY - timedelta(days=1),
                 "posting_count": 4, "positions_explicit": 2, "sources": "lever", "offshore_class": "Unconfirmed"}
        v = ledger.merge(known, opening(posting_count=2, sources=["greenhouse"], positions_explicit=None), TODAY)
        self.assertEqual(v["first_seen_on"], TODAY - timedelta(days=20))  # a repost is not a new opening
        self.assertEqual(v["last_seen_on"], TODAY)
        self.assertEqual(v["posting_count"], 4)
        self.assertEqual(v["positions_explicit"], 2)
        self.assertEqual(v["sources"], "greenhouse,lever")
        self.assertEqual(v["offshore_class"], "Unconfirmed")  # kept while Agent 3 has nothing newer

    def test_running_an_old_day_never_moves_last_seen_back(self):
        known = {"first_seen_on": TODAY - timedelta(days=5), "last_seen_on": TODAY, "posting_count": 1,
                 "positions_explicit": None, "sources": None, "offshore_class": None}
        self.assertEqual(ledger.merge(known, opening(), TODAY - timedelta(days=2))["last_seen_on"], TODAY)


def item(first, last, family="salesforce", company="acme", postings=1, cls=None):
    return {"company_key": company, "role_family": family, "first_seen_on": first, "last_seen_on": last,
            "posting_count": postings, "offshore_class": cls}


class SnapshotRows(unittest.TestCase):
    def days(self):
        lo = ledger.window_start(TODAY)
        return [lo + timedelta(days=i) for i in range(settings.SNAPSHOT_REBUILD_DAYS)]

    def test_new_and_open_counts(self):
        d0 = TODAY - timedelta(days=2)
        rows = ledger.snapshot_rows([item(d0, TODAY, postings=3, cls="Eligible")], self.days(), {TODAY: 98.5})
        by_day = {r["day"]: r for r in rows}
        self.assertNotIn(TODAY - timedelta(days=3), by_day)  # zero rows are not written
        self.assertEqual((by_day[d0]["new_openings"], by_day[d0]["open_openings"], by_day[d0]["eligible"]), (1, 1, 1))
        self.assertEqual((by_day[TODAY]["new_openings"], by_day[TODAY]["open_openings"]), (0, 1))
        self.assertEqual(by_day[TODAY]["postings"], 3)
        self.assertEqual((by_day[TODAY]["coverage_pct"], by_day[d0]["coverage_pct"]), (98.5, None))

    def test_gone_opening_is_not_open_after_its_last_day(self):
        d0 = TODAY - timedelta(days=3)
        rows = ledger.snapshot_rows([item(d0, d0)], self.days(), {})
        self.assertEqual([r["day"] for r in rows], [d0])

    def test_groups_by_company_and_family(self):
        rows = ledger.snapshot_rows([item(TODAY, TODAY), item(TODAY, TODAY), item(TODAY, TODAY, family="sap"),
                                     item(TODAY, TODAY, company="beta", cls="Restricted")], self.days(), {})
        got = {(r["company_key"], r["role_family"]): (r["new_openings"], r["restricted"]) for r in rows}
        self.assertEqual(got, {("acme", "salesforce"): (2, 0), ("acme", "sap"): (1, 0), ("beta", "salesforce"): (1, 1)})

    def test_classes_count_only_new_openings(self):
        rows = ledger.snapshot_rows([item(TODAY - timedelta(days=1), TODAY, cls="Restricted")], self.days(), {})
        today = [r for r in rows if r["day"] == TODAY][0]
        self.assertEqual((today["new_openings"], today["restricted"]), (0, 0))

    def test_objects_work_like_dicts(self):
        class Row:
            def __init__(self, **kw):
                self.__dict__.update(kw)
        rows = ledger.snapshot_rows([Row(**item(TODAY, TODAY))], self.days(), {})
        self.assertEqual(rows[0]["new_openings"], 1)


class Helpers(unittest.TestCase):
    def test_coverage(self):
        self.assertEqual(ledger.coverage_pct(0, 0), 0.0)
        self.assertEqual(ledger.coverage_pct(300, 100), 33.3)
        self.assertEqual(ledger.coverage_pct(1000, 1000), 100.0)

    def test_staffing(self):
        for kind, want in [("Staffing Prime", True), ("Recruitment agency", True), ("End Client / Product", False),
                           ("Systems Integrator", False), (None, False)]:
            self.assertEqual(ledger.is_staffing(kind), want, kind)

    def test_target_match_by_name_or_board_company(self):
        index = ledger.target_index([(7, "Acme Corporation", None, "End Client / Product"),
                                     (9, "Brightline Staffing", "Brightline Staffing Group LLC", "Staffing Prime")])
        self.assertEqual(ledger.match_target("ACME Corp.", index), (7, "End Client / Product"))
        self.assertEqual(ledger.match_target("Brightline Staffing Group LLC", index), (9, "Staffing Prime"))
        self.assertEqual(ledger.match_target("Unknown Co", index), (None, None))
        self.assertEqual(ledger.match_target(None, index), (None, None))

    def test_settings_match_the_decisions(self):
        self.assertEqual(settings.LEDGER_KEEP_DAYS, 90)  # velocity needs 14 + 56 = 70 days
        self.assertGreaterEqual(settings.LEDGER_KEEP_DAYS, 70)
        self.assertEqual(settings.SNAPSHOT_KEEP_DAYS, 400)


if __name__ == "__main__":
    unittest.main()
