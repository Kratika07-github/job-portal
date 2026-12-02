"""
Agent 4 news trigger, first source: SEC EDGAR 8-K filings (and 6-K of foreign companies, 2 Dec) (READ ONLY, manual CLI test; not in the scheduler).

US public companies file an 8-K within 4 business days of a major event. The items it lists tell us what happened:

    1.01  Entry into a Material Definitive Agreement          -> material_agreement
    2.01  Completion of Acquisition or Disposition of Assets  -> acquisition
    5.02  Departure / election of directors or officers       -> leadership_change
    (other items are listed but get no signal type)

How it reads (only public files under /Archives, which robots.txt allows; /cgi-bin is disallowed and not used):
  1. the daily form index of each day:  https://www.sec.gov/Archives/edgar/daily-index/YYYY/QTRn/form.YYYYMMDD.idx
  2. keeps 8-K and 8-K/A rows whose company matches a company Agent 4 tracks (normalize_company, exact match)
  3. for each match, reads only the SEC header of the filing (streamed, stops at </SEC-HEADER>) for its items

SEC fair access policy (https://www.sec.gov/os/accessing-edgar-data): a User-Agent with a name and an email, and at
most 10 requests a second. This client waits at least MIN_INTERVAL between requests (~8 a second) and refuses to run
without a User-Agent that contains an email. Nothing is written to any database.

    set SEC_USER_AGENT=Ziventra Varsha varsha@example.com        (PowerShell: $env:SEC_USER_AGENT="...")
    python -m app.demand.edgar --days 3                           # companies from Agent 4 (Mongo, read only)
    python -m app.demand.edgar --date 2026-11-25 --company "Accenture" --company "Salesforce"   # no database
    python -m app.demand.edgar --days 5 --all-items --json edgar.json

Daily (after approval): `run_daily(log)` reads the last 3 indexes and saves; it does nothing while the flag is off
and never raises, so it can be called after demand_daily once Kratika wires it.

Saving (Kratika, 1 Dec: build it now, keep it OFF until sir approves news signals; not in the scheduler):
    EDGAR_STORE_ENABLED=true python -m app.demand.edgar --days 3 --store
Press releases (2 Dec): for 8-Ks with item 1.01, 2.01, 7.01 or 8.01 (and no 2.02 earnings), the same request keeps
reading the filing to its first EX-99 exhibit (the press release; at most FILING_MAX_BYTES, no extra request) and
`release.classify` reads its headline: contract award, expansion, acquisition, migration, product launch, funding,
partnership, leadership change, or nothing (earnings, dividends, offerings and the like are never news for sales). The
release's kind replaces the vaguer 1.01 / 2.01 kind; a release about one skill area (SAP, Salesforce, cloud...) is
saved for that area. The headline is kept and shown on the card.

6-K (2 Dec): foreign private issuers (Wipro, Infosys, WNS...) file 6-K instead of 8-K. It has no items, so only its
press release counts: the first EX-99, else the 6-K document itself; the same classify() decides, and most 6-Ks
(results, shareholding, notices to the stock exchange) are nothing.

Each company x signal type x skill area x filing day is one demand_signals row (role_family None = company-wide: it corroborates
every trigger of that company). Its accession numbers are added with $addToSet, so running the same days again
changes nothing (idempotent by accession). Only filings with a signal type are saved.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable

from app.companies.entities import company_key as company_key_of
from app.demand import release

normalize_company = company_key_of  # the name callers and tests know: the entity key (2 Dec)

BASE = "https://www.sec.gov/Archives/"
FORMS = ("8-K", "8-K/A", "6-K")  # 6-K: foreign companies (Wipro, Infosys...): no items, only the press release
STORE_FLAG = "EDGAR_STORE_ENABLED"  # default off: nothing is saved unless this is "true"
SIGNAL_SOURCE = "sec_edgar"
MIN_INTERVAL = 0.125  # seconds between requests: 8 a second, under the SEC limit of 10
HEADER_MAX_BYTES = 64_000
FILING_MAX_BYTES = 1_500_000  # how far into a filing we look for the press release (it is the 2nd document, usually)
RELEASE_BYTES = 40_000  # enough of the release for the headline and the first paragraphs
RELEASE_ITEMS = {"1.01", "2.01", "7.01", "8.01"}
RETRY_WAIT = 5.0  # seconds before the one retry after a 5xx / network error (SEC answered 503 on 1 Dec)  # the SEC header is a few KB; never read the whole filing
TIMEOUT = 30

ITEM_TYPES: dict[str, str] = {
    "1.01": "material_agreement",
    "2.01": "acquisition",
    "5.02": "leadership_change",
}
# 8-K headers name items by their title, not their number
ITEM_TITLES: dict[str, str] = {
    "entry into a material definitive agreement": "1.01",
    "termination of a material definitive agreement": "1.02",
    "bankruptcy or receivership": "1.03",
    "completion of acquisition or disposition of assets": "2.01",
    "results of operations and financial condition": "2.02",
    "creation of a direct financial obligation": "2.03",
    "costs associated with exit or disposal activities": "2.05",
    "material impairments": "2.06",
    "changes in control of registrant": "5.01",
    "departure of directors or certain officers": "5.02",
    "amendments to articles of incorporation or bylaws": "5.03",
    "submission of matters to a vote of security holders": "5.07",
    "regulation fd disclosure": "7.01",
    "other events": "8.01",
    "financial statements and exhibits": "9.01",
}

_ROW = re.compile(r"^(?P<form>\S+(?: \S+)?)\s{2,}(?P<company>.+?)\s{2,}(?P<cik>\d+)\s+(?P<filed>\d{8})\s+(?P<path>edgar/\S+)\s*$")


@dataclass
class Filing:
    form: str
    company: str
    cik: str
    filed: str  # YYYY-MM-DD
    path: str  # edgar/data/<cik>/<accession>.txt
    company_key: str = ""
    items: list[str] = field(default_factory=list)  # "2.01", ...
    signal_types: list[str] = field(default_factory=list)
    headline: str | None = None  # the press release's (EX-99), when read
    release_kind: str | None = None
    family: str | None = None  # skill area the release is about, else None (company-wide)

    def signals(self) -> list[tuple[str, str | None]]:
        """(signal type, skill area) to save. A 1.01 agreement filed with 2.03 (a direct financial obligation) is a
        loan or credit facility, not a business deal: no signal; nor when its press release was read and is about
        nothing for sales (a buyback, a refinancing). The release's kind replaces 1.01 / 2.01 (more specific); 5.02
        stays."""
        types = list(self.signal_types)
        if "material_agreement" in types and ("2.03" in self.items or (self.headline and not self.release_kind)):
            types.remove("material_agreement")
        kinds = [(t, None) for t in types]
        if self.release_kind:
            kinds = [(t, None) for t in types
                     if t not in ("material_agreement", "acquisition") and t != self.release_kind]
            kinds.append((self.release_kind, self.family))
        return kinds

    @property
    def accession(self) -> str | None:
        """SEC accession number from the path (edgar/data/<cik>/<accession>.txt)."""
        m = re.search(r"(\d{10}-\d{2}-\d{6})\.txt$", self.path)
        return m.group(1) if m else None

    @property
    def url(self) -> str:
        """The filing's index page (for people), built from the .txt path."""
        m = re.match(r"edgar/data/(\d+)/(\d{10}-\d{2}-\d{6})\.txt$", self.path)
        if not m:
            return BASE + self.path
        acc = m.group(2)
        return f"{BASE}edgar/data/{m.group(1)}/{acc.replace('-', '')}/{acc}-index.htm"


class EdgarError(RuntimeError):
    pass


class EdgarBusy(EdgarError):
    """SEC answered 5xx (or the network failed) twice: skip this day / filing, the next run picks it up."""


def check_user_agent(user_agent: str | None) -> str:
    ua = (user_agent or "").strip()
    if not re.search(r"\S+@\S+\.\S+", ua) or len(ua.split()) < 2:
        raise EdgarError("SEC needs a User-Agent with a name and an email, e.g. "
                         "SEC_USER_AGENT=\"Ziventra Varsha varsha@example.com\"")
    return ua


def index_url(day: date) -> str:
    q = (day.month - 1) // 3 + 1
    return f"{BASE}edgar/daily-index/{day.year}/QTR{q}/form.{day:%Y%m%d}.idx"


def parse_index(text: str, forms: Iterable[str] = FORMS) -> list[Filing]:
    """Rows of a daily form index (fixed-width text after a line of dashes) whose form is one of `forms`."""
    wanted = set(forms)
    out: list[Filing] = []
    started = False
    for line in text.splitlines():
        if not started:
            started = line.startswith("---")
            continue
        m = _ROW.match(line.rstrip())
        if not m or m.group("form") not in wanted:
            continue
        f = m.group("filed")
        out.append(Filing(form=m.group("form"), company=m.group("company").strip(), cik=m.group("cik"),
                          filed=f"{f[:4]}-{f[4:6]}-{f[6:]}", path=m.group("path")))
    return out


def parse_items(header: str) -> list[str]:
    """Item numbers from the SEC header's ITEM INFORMATION lines (titles mapped to numbers; unknown titles kept)."""
    items: list[str] = []
    for m in re.finditer(r"^ITEM INFORMATION:\s*(.+?)\s*$", header, re.M):
        title = m.group(1).strip().lower()
        num = next((n for t, n in ITEM_TITLES.items() if title.startswith(t)), title)
        if num not in items:
            items.append(num)
    return items


def signal_types(items: Iterable[str]) -> list[str]:
    return [ITEM_TYPES[i] for i in items if i in ITEM_TYPES]


def wants_release(items: Iterable[str]) -> bool:
    items = set(items)
    return bool(items & RELEASE_ITEMS) and "2.02" not in items  # an earnings 8-K's release is the earnings


_EX99 = re.compile(rb"<TYPE>EX-99[^\n<]*")


def release_from(raw: bytes, main_ok: bool = False) -> str | None:
    """The first EX-99 document's text (still HTML or plain) from the bytes of a filing, else None. main_ok (6-K):
    with no EX-99, the filing's own document (some foreign companies put the release there)."""
    m = _EX99.search(raw)
    if not m:
        if not main_ok:
            return None
        m = re.search(rb"<TYPE>6-K[^\n<]*", raw)
        if not m:
            return None
    start = raw.find(b"<TEXT>", m.end())
    if start < 0:
        return None
    end = raw.find(b"</TEXT>", start)
    chunk = raw[start + 6:end if end > 0 else start + 6 + RELEASE_BYTES]
    return chunk[:RELEASE_BYTES].decode("utf-8", errors="replace")


class Client:
    """requests.Session with the SEC User-Agent and the request spacing. `session` and `sleep` are for tests."""

    def __init__(self, user_agent: str, session=None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        if session is None:
            import requests

            session = requests.Session()
        self.session = session
        self.session.headers.update({"User-Agent": check_user_agent(user_agent), "Accept-Encoding": "gzip, deflate"})
        self.sleep, self.clock = sleep, clock
        self._last = None
        self.requests = 0

    def _wait(self) -> None:
        if self._last is not None:
            gap = MIN_INTERVAL - (self.clock() - self._last)
            if gap > 0:
                self.sleep(gap)
        self._last = self.clock()
        self.requests += 1

    def _get(self, url: str, stream: bool = False):
        """One GET with the spacing; a 5xx or a network error is retried once after RETRY_WAIT, then EdgarBusy.
        429 stops the whole run (EdgarError): we were too fast, never retry that."""
        for attempt in (1, 2):
            self._wait()
            try:
                r = self.session.get(url, timeout=TIMEOUT, stream=stream)
            except Exception as exc:  # requests' connection / timeout errors
                err = f"{type(exc).__name__}"
            else:
                if r.status_code == 429:
                    r.close()
                    raise EdgarError("SEC answered 429 (too many requests): stop and try again later")
                if r.status_code < 500:
                    return r
                err = f"HTTP {r.status_code}"
                r.close()
            if attempt == 1:
                self.sleep(RETRY_WAIT)
        raise EdgarBusy(f"SEC busy ({err}) for {url}")

    def get_text(self, url: str) -> str | None:
        """Whole small file (an index). None on 403/404 (weekend, holiday, index not out yet)."""
        r = self._get(url)
        if r.status_code in (403, 404):
            return None
        r.raise_for_status()
        return r.text

    def get_header(self, url: str) -> str:
        """Only the SEC header of a filing: streamed, stops at </SEC-HEADER> or HEADER_MAX_BYTES."""
        return self.get_filing(url)[0]

    def get_filing(self, url: str, want_release: Callable[[str], bool] = lambda header: False,
                   main_ok: bool = False) -> tuple[str, str | None]:
        """(SEC header, first EX-99 text or None) in ONE streamed request. After the header, reading goes on only if
        want_release(header), and stops once the release is read, or at FILING_MAX_BYTES."""
        r = self._get(url, stream=True)
        try:
            r.raise_for_status()
            buf, header, release = b"", None, None
            for chunk in r.iter_content(chunk_size=8192):
                buf += chunk
                if header is None:
                    if b"</SEC-HEADER>" not in buf and len(buf) < HEADER_MAX_BYTES:
                        continue
                    header = buf.split(b"</SEC-HEADER>")[0].decode("latin-1", errors="replace")
                    if not want_release(header):
                        break
                m = _EX99.search(buf)
                if m and (buf.find(b"</TEXT>", m.end()) > 0 or len(buf) - m.end() >= RELEASE_BYTES + 2000):
                    break
                if len(buf) >= FILING_MAX_BYTES:
                    break
            if header is None:
                header = buf.split(b"</SEC-HEADER>")[0].decode("latin-1", errors="replace")
            elif want_release(header):
                release = release_from(buf, main_ok)
            return header, release
        finally:
            r.close()


def tracked_companies() -> dict[str, str]:
    """company_key -> name of every company Agent 4 tracks (Mongo demand_companies; read only)."""
    from app.mongo.client import main_db

    return {d["_id"]: d.get("company") or d["_id"]
            for d in main_db()["demand_companies"].find({}, {"_id": 1, "company": 1})}


def scan(client: Client, days: list[date], companies: dict[str, str], all_items: bool = False,
         log: Callable[[str], None] = print) -> list[Filing]:
    """8-K filings of tracked companies on these days, with their items. all_items=False keeps only filings with a
    signal type (acquisition, leadership change, material agreement)."""
    keys = {k for k in companies if k}
    out: list[Filing] = []
    for day in days:
        try:
            text = client.get_text(index_url(day))
        except EdgarBusy as exc:
            log(f"[edgar] {day}: skipped, {exc}; the next run reads it again")
            continue
        if text is None:
            log(f"[edgar] {day}: no index (weekend, holiday or not published yet)")
            continue
        rows = parse_index(text)
        matched = []
        for f in rows:
            f.company_key = company_key_of(f.company)
            if f.company_key in keys:
                matched.append(f)
        log(f"[edgar] {day}: {len(rows)} 8-K / 6-K filings, {len(matched)} from tracked companies")
        for f in matched:
            try:
                six_k = f.form.startswith("6-K")  # no items: the release is all there is
                header, text = client.get_filing(BASE + f.path,
                                                 lambda h: six_k or wants_release(parse_items(h)), main_ok=six_k)
            except EdgarBusy as exc:
                log(f"[edgar] {f.company}: filing skipped, {exc}")
                continue
            f.items = parse_items(header)
            f.signal_types = signal_types(f.items)
            if text:
                news = release.classify(text)
                f.headline, f.release_kind, f.family = news["headline"], news["kind"], news["family"]
            # filings with a signal item stay even with no signal now, so store() can drop what was saved before
            if all_items or f.signal_types or f.headline:
                out.append(f)
    return out


def store_enabled() -> bool:
    """EDGAR_STORE_ENABLED from the environment, or from backend/.env through the app settings (the server)."""
    if os.environ.get(STORE_FLAG, "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    try:
        from app.config import get_settings

        return bool(get_settings().edgar_store_enabled)
    except Exception:
        return False


def user_agent() -> str | None:
    """SEC_USER_AGENT from the environment, or from backend/.env through the app settings."""
    ua = os.environ.get("SEC_USER_AGENT")
    if ua:
        return ua
    try:
        from app.config import get_settings

        return get_settings().sec_user_agent
    except Exception:
        return None


def store(filings: list[Filing], today: date | None = None, log: Callable[[str], None] = print) -> dict:
    """Save filings with a signal type into demand_signals: one row per company x signal type x filing day, its
    accession numbers kept with $addToSet (same filing again = no change). Refuses while EDGAR_STORE_ENABLED is off."""
    if not store_enabled():
        raise EdgarError(f"saving is off: set {STORE_FLAG}=true (only after sir's approval of news signals)")
    from app.demand import score
    from app.demand.store import D, _mdb
    from app.mongo import ids

    today = today or datetime.now(timezone.utc).date()
    col = _mdb()["demand_signals"]
    counts = {"new": 0, "updated": 0, "unchanged": 0}
    removed = 0
    for f in filings:
        acc = f.accession
        if not f.company_key or not acc:
            continue
        filed = date.fromisoformat(f.filed)
        wanted = f.signals()
        # saved earlier under another reading (before 2 Dec: by item only): take this filing out of that row
        for old in list(col.find({"evidence.accessions": acc, "company_key": f.company_key, "source": SIGNAL_SOURCE},
                                 {"signal_type": 1, "role_family": 1, "evidence": 1})):
            if (old["signal_type"], old.get("role_family")) in wanted:
                continue
            if len((old.get("evidence") or {}).get("accessions") or []) <= 1:
                col.delete_one({"_id": old["_id"]})
            else:
                col.update_one({"_id": old["_id"]}, {"$pull": {"evidence.accessions": acc, "evidence.urls": f.url}})
            removed += 1
        for kind, family in wanted:
            key = {"signal_type": kind, "company_key": f.company_key, "role_family": family, "observed_on": D(filed)}
            row = col.find_one(key, {"evidence.accessions": 1})
            if row is None:
                sid = ids.next_id(_mdb(), "demand_signals")
                col.insert_one({"_id": sid, "id": sid, **key, "source": SIGNAL_SOURCE,
                                "metrics": {"company": f.company, "cik": f.cik, "forms": [f.form], "items": f.items,
                                            "headlines": [f.headline] if f.headline else []},
                                "evidence": {"accessions": [acc], "urls": [f.url]},
                                "credibility": 100.0, "freshness": score.freshness((today - filed).days),
                                "created_at": datetime.now(timezone.utc)})
                counts["new"] += 1
            elif acc in ((row.get("evidence") or {}).get("accessions") or []):
                counts["unchanged"] += 1
            else:
                add = {"evidence.accessions": acc, "evidence.urls": f.url, "metrics.forms": f.form,
                       "metrics.items": {"$each": f.items}}
                if f.headline:
                    add["metrics.headlines"] = f.headline
                col.update_one({"_id": row["_id"]}, {"$addToSet": add})
                counts["updated"] += 1
    log(f"[edgar] saved: {counts['new']} new signals, {counts['updated']} with another filing, "
        f"{counts['unchanged']} already saved" + (f", {removed} taken back (not news for sales)" if removed else ""))
    return counts


DAILY_DAYS = 3  # the daily run reads the last 3 indexes (a late index or a missed day is picked up; idempotent)


def run_daily(log: Callable[[str], None] = print, today: date | None = None, client=None) -> dict:
    """Ready for the scheduler once sir approves news signals (NOT wired yet; Kratika, 1 Dec). Reads the last
    DAILY_DAYS daily indexes for tracked companies and saves them. Never raises: it must not break a fetch run.
    Does nothing while EDGAR_STORE_ENABLED is off or SEC_USER_AGENT is missing."""
    if not store_enabled():
        return {"skipped": f"{STORE_FLAG} is off"}
    ua = user_agent()
    try:
        client = client or Client(ua)
    except EdgarError as exc:
        log(f"[edgar] daily run skipped: {exc}")
        return {"skipped": "SEC_USER_AGENT missing or without an email"}
    today = today or datetime.now(timezone.utc).date()
    days = [today - timedelta(days=i) for i in range(DAILY_DAYS, 0, -1)]
    try:
        found = scan(client, days, tracked_companies(), log=log)
        return {"filings": len(found), "requests": client.requests, **store(found, today=today, log=log)}
    except Exception as exc:  # never break the caller
        log(f"[edgar] daily run failed: {type(exc).__name__}: {exc}")
        return {"error": str(exc)}


def _days(args) -> list[date]:
    if args.date:
        return [date.fromisoformat(args.date)]
    end = datetime.now(timezone.utc).date() - timedelta(days=1)  # today's index is still being written
    return [end - timedelta(days=i) for i in range(args.days - 1, -1, -1)]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.demand.edgar",
                                description="Read-only test: SEC 8-K filings of companies Agent 4 tracks")
    p.add_argument("--days", type=int, default=3, help="last N days, up to yesterday (default 3, max 14)")
    p.add_argument("--date", help="one day, YYYY-MM-DD (instead of --days)")
    p.add_argument("--company", action="append", default=[],
                   help="company name to match (repeat); without it the list comes from Agent 4 (Mongo, read only)")
    p.add_argument("--user-agent", default=os.environ.get("SEC_USER_AGENT"), help="default: SEC_USER_AGENT")
    p.add_argument("--all-items", action="store_true", help="also show 8-Ks with no signal type (earnings, other)")
    p.add_argument("--json", help="also write the result to this file")
    p.add_argument("--store", action="store_true",
                   help=f"save the signals to demand_signals (needs {STORE_FLAG}=true; off until sir approves)")
    args = p.parse_args(argv)
    if not 1 <= args.days <= 14:
        p.error("--days must be 1 to 14")

    if args.store and not store_enabled():
        print(f"saving is off: set {STORE_FLAG}=true (only after sir's approval of news signals)", file=sys.stderr)
        return 2
    try:
        client = Client(args.user_agent)
    except EdgarError as exc:
        print(exc, file=sys.stderr)
        return 2
    companies = ({company_key_of(c): c for c in args.company} if args.company else tracked_companies())
    print(f"[edgar] {len(companies)} companies to match" + (", saving to demand_signals" if args.store
                                                              else ", read only, nothing is saved"))
    try:
        found = scan(client, _days(args), companies, all_items=args.all_items)
    except EdgarError as exc:
        print(exc, file=sys.stderr)
        return 1

    for f in found:
        kinds = ", ".join(k + (f" [{fam}]" if fam else "") for k, fam in f.signals()) or "-"
        print(f"{f.filed}  {f.form:<6} {f.company[:40]:<40} items {','.join(f.items) or '-':<18} {kinds}")
        if f.headline:
            print(f"            release: {f.headline[:150]}")
        print(f"            {f.url}")
    print(f"[edgar] {len(found)} filings, {client.requests} requests to sec.gov")
    if args.store:
        store(found)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump([{**asdict(f), "url": f.url} for f in found], fh, indent=2)
        print(f"[edgar] written {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
