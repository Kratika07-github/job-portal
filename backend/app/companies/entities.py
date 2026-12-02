"""
Company entity resolution (System 1 plan 1.3, "entity resolution: company aliases, subsidiaries ... to canonical
entities"; 2 Dec). One company written different ways must count as one company: its openings, Agent 4 opportunity,
R score, Trigger E, requirements, sales steps and eligibility memory. Two different companies must never be merged
by a guess ("Apex Systems", a staffing firm, is not "Apex Solutions").

    company_key(name) -> the entity key every Agent 4 / sales collection stores as company_key

Three levels:

  1. Always, no evidence needed: only the writing differs. On top of normalize_company() (case, punctuation, Inc /
     Ltd / Limited / Corp / LLC / Group / Holdings / Technologies), accents are folded (Nestlé = Nestle), "and" / "&"
     and a leading "the" are dropped, and trailing legal or domain endings (LLP, Pvt, Pte, AG, SA, NV, BV, ...,
     ".com", ".io") are removed. "Amazon.com" = "Amazon", "Deloitte LLP" = "Deloitte", "Johnson & Johnson" =
     "Johnson and Johnson".
  2. Automatic with evidence: the names differ only by trailing descriptor words (Solutions, Services, Consulting,
     Digital, Global, Systems, ...: "Wipro Digital" vs "Wipro") AND both have jobs on the same company website domain
     or the same ATS board. Stored as an alias with how = "auto:domain" / "auto:board" and the evidence.
  3. A person decides: same core name without evidence, an acronym ("TCS" / "Tata Consultancy Services"), or one
     name starting the other ("Accenture" / "Accenture Federal Services"). These are suggestions on the admin page
     "Companies": Same company (alias, how = "admin") or Different (remembered, never suggested again).

    company_aliases           _id = a key, to = the key it belongs to, how, evidence, by_user, at
    company_alias_rejects     _id = "a|b" (sorted): a person said these are different companies
    company_merge_suggestions one per pair, rebuilt by scan(): keys, names, why, jobs per side

A merge moves the history too (app/companies/rekey.py): ledger rows (with their cluster keys, so an opening is never
counted as new again), company rows, snapshots, signals, opportunities, requirements, sales steps and memory answers.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.intel.dedup import normalize_company

ALIASES = "company_aliases"
REJECTS = "company_alias_rejects"
SUGGESTIONS = "company_merge_suggestions"

# level 1: endings that are only the legal form or a web address (normalize_company already drops inc / llc / ltd /
# corp / corporation / co / company / limited / plc / gmbh / group / holdings / technologies / technology)
LEGAL_ENDINGS = {"llp", "lp", "pvt", "private", "pte", "ag", "se", "sa", "nv", "bv", "srl", "spa", "sas", "sarl", "kk",
                 "oy", "oyj", "ab", "pty", "pllc", "lllp", "incorporated", "na", "com", "io", "net", "org"}
# level 2: descriptor words that often trail a company's name ("Wipro Digital"): merged only with evidence
DESCRIPTORS = {"solutions", "solution", "services", "service", "consulting", "consultants", "consultancy", "systems",
               "digital", "global", "international", "worldwide", "enterprises", "enterprise", "labs", "software",
               "partners", "usa", "us", "uk", "india", "americas", "north", "america", "emea", "apac"}
STOP = {"of", "for", "de", "la", "le", "du", "der", "und", "y"}
MIN_CORE = 3  # a core shorter than this is not used (too many companies would share it)
SHARED_EVIDENCE_MAX = 3  # a domain or board seen for more companies than this is a platform, not evidence

# hosts that are job boards / ATS / platforms: never evidence that two names are one company
PLATFORM_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "workday.com", "smartrecruiters.com",
                  "workable.com", "icims.com", "jobvite.com", "taleo.net", "successfactors", "oraclecloud.com",
                  "eightfold.ai", "phenompeople.com", "recruitee.com", "personio", "teamtailor.com", "breezy.hr",
                  "bamboohr.com", "rippling.com", "dayforcehcm.com", "paylocity.com", "linkedin.com", "indeed.com",
                  "remoteok.com", "himalayas.app", "jobicy.com", "weworkremotely.com", "workingnomads.com",
                  "ycombinator.com", "google.com", "forms.gle", "gem.com", "jobs.ashbyhq.com", "ultipro.com",
                  "adp.com", "applytojob.com", "jazzhr.com", "zohorecruit", "freshteam.com", "bit.ly",
                  "glassdoor.com", "ziprecruiter.com", "dice.com", "monster.com", "careerbuilder.com", "lnkd.in",
                  "mailto", "radancy", "jibe", "avature.net", "cybercoders.com", "haley")

_cache = {"at": 0.0, "aliases": {}}
CACHE_SECONDS = 60


# ---------------------------------------------------------------- level 1 and the core (pure)

def fold(name: str | None) -> str:
    """Accents to plain letters (Nestlé -> Nestle); "&" kept for normalize_company to drop."""
    return unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii")


def base_key(key: str) -> str:
    """Level 1 on a normalize_company() key: drop "and", a leading "the" and trailing legal / domain endings."""
    toks = [t for t in (key or "").split() if t != "and"]
    if len(toks) > 1 and toks[0] == "the":
        toks = toks[1:]
    # "S.A." / "N.A." / "L.L.C." arrive as single letters: join the trailing run into one word ("sa")
    run = 0
    while run < len(toks) - 1 and len(toks[-1 - run]) == 1:
        run += 1
    if run == len(toks) - 1 and toks and len(toks[0]) == 1:
        run = len(toks)  # a name of letters only: "S.L.B." -> "slb"
    if run >= 2:
        toks = toks[:-run] + ["".join(toks[-run:])]
    lead = 0
    while lead < len(toks) and len(toks[lead]) == 1:
        lead += 1
    if lead >= 2:  # "J.P. Morgan" -> "jp morgan"
        toks = ["".join(toks[:lead])] + toks[lead:]
    while len(toks) > 1 and toks[-1] in LEGAL_ENDINGS:
        toks = toks[:-1]
    return " ".join(toks)


def raw_key(name: str | None) -> str:
    """normalize_company on the folded name, then level 1."""
    return base_key(normalize_company(fold(name)))


def core_key(key: str) -> str | None:
    """The key without trailing descriptor words (level 2), or None when that leaves too little to compare."""
    toks = key.split()
    stripped = list(toks)
    while len(stripped) > 1 and stripped[-1] in DESCRIPTORS:
        stripped = stripped[:-1]
    if stripped == toks:
        return key
    if stripped[-1] in STOP or len(" ".join(stripped)) < MIN_CORE:
        return None
    return " ".join(stripped)


def acronym(key: str) -> str | None:
    """First letters of a 3+ word name: "tata consultancy services" -> "tcs", "amazon web services" -> "aws"."""
    toks = [t for t in key.split() if t not in STOP]
    return "".join(t[0] for t in toks) if len(toks) >= 3 else None


def domain_of(url: str | None) -> str | None:
    """The company's own web domain from a job / apply link, or None for job boards, ATS and platforms."""
    if not url or not isinstance(url, str) or url.strip().lower().startswith("mailto:"):
        return None
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    if not host or any(p in host for p in PLATFORM_HOSTS):
        return None
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "ac", "gov") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])  # wipro.co.in, bbc.co.uk
    return ".".join(parts[-2:]) if len(parts) >= 2 else None


# ---------------------------------------------------------------- aliases

def _mdb():
    from app.mongo.client import main_db

    return main_db()


def aliases(refresh: bool = False) -> dict[str, str]:
    """key -> the key it belongs to (cached CACHE_SECONDS; refreshed at once after a change)."""
    now = time.monotonic()
    if refresh or now - _cache["at"] > CACHE_SECONDS:
        try:
            _cache["aliases"] = {d["_id"]: d["to"] for d in _mdb()[ALIASES].find({}, {"to": 1})}
        except Exception:  # no database (pure tests): no aliases
            _cache["aliases"] = {}
        _cache["at"] = now
    return _cache["aliases"]


def resolve(key: str, table: dict[str, str] | None = None) -> str:
    """Follow aliases a -> b -> c (loops stop)."""
    table = aliases() if table is None else table
    seen = set()
    while key in table and key not in seen:
        seen.add(key)
        key = table[key]
    return key


def company_key(name: str | None) -> str:
    """The entity key for a company name ("" when there is none)."""
    key = raw_key(name)
    return resolve(key) if key else ""


def key_from_key(old_key: str | None) -> str:
    """The entity key for a stored company_key (data written before 2 Dec, or before a merge)."""
    key = base_key(old_key or "")
    return resolve(key) if key else ""


def merge(from_key: str, to_key: str, how: str, user_id: int | None = None, evidence: dict | None = None) -> dict:
    """Record that from_key is the same company as to_key. Refuses loops and pairs a person said are different
    (unless a person merges them now: how == "admin" clears that)."""
    from_key, to_key = base_key(from_key), base_key(to_key)
    table = aliases(refresh=True)
    target = resolve(to_key, table)
    if not from_key or not target or resolve(from_key, table) == target:
        return {"merged": False, "reason": "already the same company"}
    pair = "|".join(sorted((from_key, to_key)))
    if how != "admin" and _mdb()[REJECTS].find_one({"_id": pair}):
        return {"merged": False, "reason": "a person said these are different companies"}
    if target == from_key:  # merging into something that points back here
        return {"merged": False, "reason": "would make a loop"}
    now = datetime.now(timezone.utc)
    _mdb()[ALIASES].update_one({"_id": from_key}, {"$set": {"to": target, "how": how, "evidence": evidence or {},
                                                             "by_user": user_id, "at": now}}, upsert=True)
    # anything that pointed at from_key now points at the target directly
    _mdb()[ALIASES].update_many({"to": from_key}, {"$set": {"to": target}})
    if how == "admin":
        _mdb()[REJECTS].delete_one({"_id": pair})
    _mdb()[SUGGESTIONS].delete_many({"$or": [{"a": from_key}, {"b": from_key}]})
    aliases(refresh=True)
    return {"merged": True, "from": from_key, "to": target}


def separate(key: str, other: str | None, user_id: int | None = None) -> dict:
    """A person says key is not the same company as other (or as whatever it was merged into): the alias goes and
    the pair is never merged again automatically. History already merged stays merged (it cannot be split by name)."""
    key = base_key(key)
    doc = _mdb()[ALIASES].find_one({"_id": key})
    other = base_key(other) if other else (doc or {}).get("to")
    if doc:
        _mdb()[ALIASES].delete_one({"_id": key})
    if other:
        pair = "|".join(sorted((key, other)))
        _mdb()[REJECTS].update_one({"_id": pair}, {"$set": {"by_user": user_id, "at": datetime.now(timezone.utc)}},
                                   upsert=True)
        _mdb()[SUGGESTIONS].delete_many({"_id": pair})
    aliases(refresh=True)
    return {"separated": bool(doc or other), "key": key, "other": other}


# ---------------------------------------------------------------- evidence and suggestions

def plan_merges(companies: dict[str, dict], rejects: set[str]) -> tuple[list[dict], list[dict]]:
    """companies: key -> {"names": Counter, "jobs": n, "domains": set, "boards": set} (keys already at level 1).
    Returns (auto merges with evidence, suggestions for a person). Pure."""
    dom_users, board_users = defaultdict(set), defaultdict(set)
    for k, c in companies.items():
        for d in c["domains"]:
            dom_users[d].add(k)
        for b in c["boards"]:
            board_users[b].add(k)

    def evidence(a: str, b: str) -> dict:
        ca, cb = companies[a], companies[b]
        doms = sorted(d for d in ca["domains"] & cb["domains"] if len(dom_users[d]) <= SHARED_EVIDENCE_MAX)
        boards = sorted(x for x in ca["boards"] & cb["boards"] if len(board_users[x]) <= SHARED_EVIDENCE_MAX)
        return {"domains": doms[:3], "boards": boards[:3]}

    def main_of(keys):  # the name the group is kept under: most jobs, then the shortest
        return sorted(keys, key=lambda k: (-companies[k]["jobs"], len(k), k))[0]

    auto, suggest, seen = [], [], set()

    def pair_id(a, b):
        return "|".join(sorted((a, b)))

    groups = defaultdict(list)
    for k in companies:
        core = core_key(k)
        if core:
            groups[core].append(k)
    for core, keys in groups.items():
        if len(keys) < 2:
            continue
        keep = main_of(keys)
        for k in keys:
            if k == keep or pair_id(k, keep) in rejects:
                continue
            ev = evidence(k, keep)
            seen.add(pair_id(k, keep))
            if ev["domains"] or ev["boards"]:
                auto.append({"from": k, "to": keep, "how": "auto:domain" if ev["domains"] else "auto:board",
                             "evidence": ev})
            else:
                suggest.append({"a": k, "b": keep, "why": "same name apart from a descriptor word"})

    for b in companies:  # "accenture federal services" starts with "accenture" (1-2 more words)
        tb = b.split()
        for cut in (1, 2):
            a = " ".join(tb[:-cut]) if len(tb) > cut else ""
            if len(a) >= 4 and a in companies and a.split()[-1] not in STOP:
                pid = pair_id(a, b)
                if pid not in seen and pid not in rejects:
                    seen.add(pid)
                    suggest.append({"a": b, "b": a, "why": "one name starts the other", "evidence": evidence(a, b)})

    short = {k: k for k in companies if len(k.split()) == 1 and 2 <= len(k) <= 5}
    for k in companies:
        acr = acronym(k)
        if acr and acr in short and pair_id(acr, k) not in seen and pair_id(acr, k) not in rejects:
            seen.add(pair_id(acr, k))
            suggest.append({"a": acr, "b": k, "why": "acronym", "evidence": evidence(acr, k)})
    return auto, suggest


def gather(log=print) -> dict[str, dict]:
    """Every company of the live jobs at level 1: names, job count, own web domains, ATS boards."""
    out: dict[str, dict] = {}
    for j in _mdb()["jobs"].find({}, {"company": 1, "source": 1, "board_slug": 1, "job_url": 1, "apply_url": 1}):
        name = j.get("company")
        key = raw_key(name)
        if not key:
            continue
        c = out.setdefault(key, {"names": Counter(), "jobs": 0, "domains": set(), "boards": set()})
        c["names"][name.strip()] += 1
        c["jobs"] += 1
        for url in (j.get("job_url"), j.get("apply_url")):
            d = domain_of(url)
            if d:
                c["domains"].add(d)
        if j.get("board_slug"):
            c["boards"].add(f"{j.get('source')}:{j['board_slug']}")
    for t in _mdb()["target_companies"].find({}, {"name": 1, "website": 1}):  # the target lists' websites count too
        key = raw_key(t.get("name"))
        d = domain_of(t.get("website"))
        if key in out and d:
            out[key]["domains"].add(d)
    return out


def scan(log=print) -> dict:
    """Find automatic merges (with evidence) and suggestions; apply the automatic ones. Rebuilds the suggestions."""
    companies = gather(log)
    table = aliases(refresh=True)
    # keys already merged: compare their entities, not their old names
    rejects = {d["_id"] for d in _mdb()[REJECTS].find({}, {"_id": 1})}
    auto, suggest = plan_merges(companies, rejects)
    merged = 0
    for m in auto:
        if resolve(m["from"], table) != resolve(m["to"], table):
            if merge(m["from"], m["to"], m["how"], None, m["evidence"]).get("merged"):
                merged += 1
    table = aliases(refresh=True)
    col = _mdb()[SUGGESTIONS]
    col.delete_many({})
    docs = []
    for s in suggest:
        a, b = s["a"], s["b"]
        if resolve(a, table) == resolve(b, table):
            continue
        name = lambda k: companies[k]["names"].most_common(1)[0][0] if k in companies else k  # noqa: E731
        docs.append({"_id": "|".join(sorted((a, b))), "a": a, "b": b, "a_name": name(a), "b_name": name(b),
                     "a_jobs": companies.get(a, {}).get("jobs", 0), "b_jobs": companies.get(b, {}).get("jobs", 0),
                     "why": s["why"], "evidence": s.get("evidence") or {}, "at": datetime.now(timezone.utc)})
    if docs:
        col.insert_many(docs)
    out = {"companies": len(companies), "auto_merged": merged, "suggestions": len(docs)}
    log(f"[companies] {out}")
    return out
