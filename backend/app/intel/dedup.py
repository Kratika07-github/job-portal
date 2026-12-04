"""
Vacancy clustering (Agent 2): one real opening is often posted many times (several cities, aggregators, reposts).
Plan order: requisition ID -> normalized title -> fuzzy title. Embeddings come later.

    normalize_title("Sr. Java Dev - Austin, TX (Remote)")  -> "senior java developer"
    cluster(items) -> {job_id: cluster_key}      items: Item(job_id, company, title, requisition_id, positions)
    opening_counts(items, keys) -> per cluster: posting_count, resource_opening_count (None = unknown)

Two postings join one cluster only inside the same company, and only with the same seniority words
("Senior Java Developer" and "Java Developer" stay apart). Skills guard (job_intel.mandatory_skills):
  - a generic title that names no stack ("Senior Technical Lead", "Consultant", "Developer L4") joins only postings
    whose mandatory skills overlap (Jaccard >= 0.5); without skills it stays its own opening
  - any title: two postings whose mandatory skills point at different platforms (SAP vs Java) never join
Location (plan: company + title + location), applied after the requisition ID:
  - same requisition ID -> one opening, whatever the locations (one requisition posted in several cities)
  - same source, no shared requisition ID -> never one opening (Kratika, 26 Nov: separate postings on one source are
    separate openings; only cross-source copies with the same company + title + place are one opening)
  - different requisition IDs -> never one opening (26 Nov, eval-auto: same title + same place with different IDs is
    almost always extra headcount, not a repost)
  - same location, or both remote (same country or no country) -> one opening (reposts, aggregator copies)
  - different cities -> separate openings (14 clinics = 14 openings), unless the JD says it is open in several
    locations AND the two JD texts are near-identical (SimHash within NEAR_DUP_BITS)
  - location unknown on one side, or only a country vs a city -> one opening only when the JD texts are near-identical
Location comes from jobs.location_raw, a location part of the title ("Java Developer - Austin, TX") and jobs.country.
cluster_key = company|title|location (generic titles also carry their skills), at most 300 characters.
Company: postings are compared inside one company entity (Item.group, app/companies/entities.py: "Amazon.com" =
"Amazon", "Deloitte LLP" = "Deloitte", and names a person joined on the Companies page); the key uses the name
most of its postings use.
Standard library only (difflib), no new package.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

FUZZY_MIN = 0.88  # token-sorted similarity needed to join two different titles
JACCARD_MIN = 0.5  # cheap pre-check before the similarity

ABBREV = {
    "sr": "senior", "snr": "senior", "jr": "junior", "dev": "developer", "devs": "developer", "eng": "engineer",
    "engr": "engineer", "mgr": "manager", "admin": "administrator", "sw": "software", "swe": "software engineer",
    "sde": "software development engineer", "arch": "architect", "assoc": "associate", "spec": "specialist",
    "consult": "consultant", "tech": "technical", "fe": "frontend", "be": "backend", "ml": "machine learning",
    "1": "i", "2": "ii", "3": "iii", "4": "iv",
}
PHRASES = [(re.compile(p, re.I), r) for p, r in (
    (r"\bfront[\s-]?end\b", "frontend"), (r"\bback[\s-]?end\b", "backend"), (r"\bfull[\s-]?stack\b", "fullstack"),
    (r"\bdev[\s-]?ops\b", "devops"), (r"\bnode\.?js\b", "node"), (r"\breact\.?js\b", "react"), (r"\.net\b", " dotnet"),
    (r"\bc#", "csharp"), (r"\bc\+\+", "cplusplus"), (r"&", " and "),
)]
FILLER = {"the", "a", "an", "of", "for", "with", "to", "in", "at", "position", "role", "opening", "job", "urgent",
          "immediate", "immediately", "hiring", "needed", "opportunity", "remote", "hybrid", "onsite", "on", "site",
          "contract", "contractor", "fulltime", "full", "time", "parttime", "part", "w2", "c2c", "1099", "temp", "perm",
          "permanent", "only", "us", "usa", "new"}
SENIORITY = {"intern", "junior", "associate", "senior", "lead", "principal", "staff", "manager", "director", "head",
             "vp", "chief", "i", "ii", "iii", "iv", "v", "entry", "mid"}
US_STATES = {"al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il", "in", "ia", "ks", "ky", "la",
             "me", "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok",
             "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc"}
LOCATION_WORDS = re.compile(r"\b(?:remote|hybrid|on[- ]?site|usa|united states|canada|uk|united kingdom|india|europe|emea|"
                            r"apac|latam|anywhere|worldwide|nationwide|multiple locations)\b", re.I)


GENERIC_WORDS = {"technical", "technology", "tech", "lead", "consultant", "developer", "engineer", "associate", "analyst",
                 "specialist", "manager", "architect", "professional", "expert", "member", "team", "it", "software",
                 "programmer", "administrator", "support", "solution", "solutions", "l1", "l2", "l3", "l4", "l5",
                 "level", "grade", "band", "development", "sde", "swe", "mts", "consulting", "services"}
SKILL_JACCARD_MIN = 0.5
NEAR_DUP_BITS = 6  # SimHash bits that may differ for "near-identical" JD texts (64-bit hash)
KEY_MAX = 300


@dataclass
class Item:
    job_id: int
    company: str | None
    title: str | None
    requisition_id: str | None = None
    positions: int | None = None  # explicit headcount from the JD, None = not said
    skills: tuple[str, ...] = ()  # mandatory skill ids from job_intel (empty = not known)
    location_raw: str | None = None
    country: str | None = None  # jobs.country ("United States", "Multiple", ...)
    text_simhash: str | None = None  # job_intel.data["text_simhash"]
    multi_location: bool = False  # the JD / location says it is open in several places
    loc: str | None = None  # filled by cluster(): normalized location key
    source: str | None = None  # jobs.source: two postings on the same source never join without a shared requisition ID
    group: str | None = None  # company entity key (app/companies/entities.py): "Amazon.com" and "Amazon", or two
    # names a person said are one company, are compared as one company. None: by normalize_company() only


def _norm_country(country: str | None) -> str:
    c = (country or "").strip().lower()
    return "" if c in ("", "multiple", "unknown", "none", "remote", "anywhere", "worldwide") else re.sub(r"[^a-z]+", " ", c).strip()


def location_key(location_raw: str | None, title: str | None, country: str | None) -> str | None:
    """
    "remote:<country or any>", "<city>|<country or region>", "country:<country>", or None when nothing is known.
    "Multiple locations" (or jobs.country = Multiple) gives None: the multi_location flag handles it.
    """
    raw = (location_raw or "").strip()
    if not raw and title:  # "Java Developer - Austin, TX"
        parts = re.split(r"\s+[-|–—]\s+", title)
        raw = next((p for p in parts[1:] if _is_location(p)), "")
    ctry = _norm_country(country)
    low = raw.lower()
    title_remote = not (location_raw or "").strip() and re.search(r"\(remote\)|\bremote\b", (title or "").lower())
    if re.search(r"\b(?:remote|anywhere|wfh|work from home|virtual|home[- ]based)\b", low) or title_remote:
        return f"remote:{ctry or 'any'}"
    if not raw or re.search(r"\b(?:multiple|various|several) locations?\b", low) or (country or "").strip().lower() == "multiple":
        return f"country:{ctry}" if ctry and not raw else None
    first = re.split(r"[;|/]|\bor\b", raw)[0]
    pieces = [p.strip() for p in first.split(",") if p.strip()]
    if not pieces:  # only separators ("/", ", ,", "or Remote" cut away): no city to read
        return f"country:{ctry}" if ctry else None
    city = re.sub(r"\(.*?\)", "", pieces[0]).lower()
    city = " ".join(re.sub(r"[^a-z0-9 ]+", " ", city).split())
    if not city or city == ctry or city in US_STATES or LOCATION_WORDS.fullmatch(city):
        return f"country:{ctry}" if ctry else None
    region = ctry or (" ".join(re.sub(r"[^a-z ]+", " ", pieces[1].lower()).split()) if len(pieces) > 1 else "")
    return f"{city}|{region}"


def _bands(simhash: str | None) -> list[tuple[int, int]]:
    """64 bits in NEAR_DUP_BITS + 1 bands: two hashes at most NEAR_DUP_BITS apart share at least one whole band."""
    if not simhash:
        return []
    try:
        v = int(simhash, 16)
    except ValueError:
        return []
    n = NEAR_DUP_BITS + 1
    width = -(-64 // n)
    return [(i, (v >> (i * width)) & ((1 << width) - 1)) for i in range(n)]


def _near_dup(a: "Item", b: "Item") -> bool:
    if not a.text_simhash or not b.text_simhash:
        return False
    try:
        return bin(int(a.text_simhash, 16) ^ int(b.text_simhash, 16)).count("1") <= NEAR_DUP_BITS
    except ValueError:
        return False


def same_place(a: "Item", b: "Item") -> bool:
    """May two postings with the same (or similar) title be one opening, judging by where they are?"""
    la, lb = a.loc, b.loc
    if la and lb:
        if la == lb:
            return True
        if la.startswith("remote:") and lb.startswith("remote:"):
            ca, cb = la[7:], lb[7:]
            return ca == cb or "any" in (ca, cb)
        if la.startswith("country:") or lb.startswith("country:"):
            return _near_dup(a, b)  # a country only, against a city: the text must match
        return (a.multi_location or b.multi_location) and _near_dup(a, b)  # different cities
    return _near_dup(a, b)  # unknown on one side


def _key(company: str, name: str, loc: str | None) -> str:
    key = f"{company}|{name}|{loc or 'location unknown'}"
    if len(key) <= KEY_MAX:
        return key
    import hashlib
    return key[:KEY_MAX - 9] + "~" + hashlib.blake2b(key.encode(), digest_size=4).hexdigest()


def is_generic(norm_title: str) -> bool:
    """A normalized title made only of role / level words ("senior technical lead", "developer l4")."""
    words = set(norm_title.split()) - SENIORITY
    return not words or words <= GENERIC_WORDS


def _platforms(skills) -> set[str]:
    from app.intel.ontology import BY_ID
    return {BY_ID[s].platform for s in skills if s in BY_ID}


def compatible(a: tuple[str, ...], b: tuple[str, ...], generic: bool) -> bool:
    """May two postings (same company, same or similar title) be one opening, judging by their mandatory skills?"""
    sa, sb = set(a), set(b)
    if generic:
        return bool(sa and sb) and len(sa & sb) / len(sa | sb) >= SKILL_JACCARD_MIN
    if sa and sb and not (_platforms(sa) & _platforms(sb)):
        return False
    return True


def _is_location(segment: str) -> bool:
    s = segment.strip().lower()
    if not s:
        return True
    if LOCATION_WORDS.fullmatch(s) or (LOCATION_WORDS.search(s) and len(s.split()) <= 4):
        return True
    m = re.fullmatch(r"[a-z .'-]+,\s*([a-z]{2})", s)  # "Austin, TX"
    return bool(m and m.group(1) in US_STATES)


def normalize_title(title: str | None) -> str:
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", title or "")          # (Remote), [Contract]
    parts = re.split(r"\s+[-|–—/]\s+|\s*\|\s*", t)               # "Java Developer - Austin, TX"
    t = " ".join([parts[0]] + [p for p in parts[1:] if not _is_location(p)])
    for pat, rep in PHRASES:
        t = pat.sub(rep, t)
    tokens = re.sub(r"[^a-z0-9+#]+", " ", t.lower()).split()
    out: list[str] = []
    for tok in tokens:
        out.extend(ABBREV.get(tok, tok).split())
    return " ".join(tok for tok in out if tok not in FILLER)


def normalize_company(company: str | None) -> str:
    s = (company or "").lower()
    s = re.sub(r"\b(?:inc|llc|ltd|corp|corporation|co|company|limited|plc|gmbh|group|holdings|technologies|technology)\b\.?", " ", s)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _similar(a: str, b: str) -> bool:
    ta, tb = set(a.split()), set(b.split())
    if (ta & SENIORITY) != (tb & SENIORITY):
        return False
    if not ta or not tb or len(ta & tb) / len(ta | tb) < JACCARD_MIN:
        return False
    return SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio() >= FUZZY_MIN


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict = {}
        self.reqs: dict = {}  # root -> requisition IDs in the group
        self.sources: dict = {}  # root -> sources of the group's postings

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra
            if rb in self.reqs:
                self.reqs.setdefault(ra, set()).update(self.reqs.pop(rb))
            if rb in self.sources:
                self.sources.setdefault(ra, set()).update(self.sources.pop(rb))

    def can_join(self, a, b) -> bool:
        """Two groups that both carry requisition IDs, and share none, are different openings."""
        ra, rb = self.reqs.get(self.find(a)), self.reqs.get(self.find(b))
        if ra and rb and ra.isdisjoint(rb):
            return False
        # Kratika, 26 Nov: without a shared requisition ID, two postings on the same source are two openings; only copies
        # of one posting on different sources (company + title + place) are one opening.
        sa, sb = self.sources.get(self.find(a)), self.sources.get(self.find(b))
        return not (sa and sb and not sa.isdisjoint(sb))


def cluster(items: list[Item]) -> dict[int, str | None]:
    """{job_id: cluster_key}; None when company or title is missing (such a posting is never merged)."""
    out: dict[int, str | None] = {}
    by_company: dict[str, list[tuple[Item, str]]] = defaultdict(list)
    for it in items:
        c, t = normalize_company(it.company), normalize_title(it.title)
        if not c or not t:
            out[it.job_id] = None
            continue
        it.loc = location_key(it.location_raw, it.title, it.country)
        by_company[it.group or c].append((it, t))

    for _group, rows in by_company.items():
        # the key keeps the company name most postings use, so keys do not change for a company written one way
        company = sorted(Counter(normalize_company(it.company) for it, _ in rows).items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        uf = _UnionFind()
        # 1. same requisition ID = same opening, whatever the title says
        by_req: dict[str, int] = {}
        for it, _ in rows:
            uf.find(it.job_id)
            if it.source:
                uf.sources.setdefault(uf.find(it.job_id), set()).add(it.source.lower())
            if it.requisition_id:
                rid = it.requisition_id.upper()
                uf.reqs.setdefault(uf.find(it.job_id), set()).add(rid)
                if rid in by_req:
                    uf.union(by_req[rid], it.job_id)
                else:
                    by_req[rid] = it.job_id
        # 2. same normalized title, split by skills where the title alone is not enough
        subs: dict[str, list[Item]] = defaultdict(list)  # title -> representatives (one per sub-group)
        by_loc: dict[tuple[str, str | None], list[Item]] = defaultdict(list)  # (title, location) -> representatives
        remote_reps: dict[str, list[Item]] = defaultdict(list)  # title -> remote representatives
        by_band: dict[tuple, list[Item]] = defaultdict(list)  # (title, band, bits) -> representatives with that SimHash band
        for it, t in rows:
            generic = is_generic(t)
            # same place first; other places only where the place rules can still say yes:
            # both remote, or a near-identical JD text (which shares at least one SimHash band, see _bands)
            candidates = list(by_loc[(t, it.loc)])
            if (it.loc or "").startswith("remote:"):
                candidates += [r for r in remote_reps[t] if r.loc != it.loc]
            for band in _bands(it.text_simhash):
                candidates += [r for r in by_band[(t,) + band] if r.loc != it.loc]
            seen_ids: set[int] = set()
            for rep_it in candidates:
                if rep_it.job_id in seen_ids:
                    continue
                seen_ids.add(rep_it.job_id)
                if compatible(rep_it.skills, it.skills, generic) and same_place(rep_it, it) and uf.can_join(rep_it.job_id, it.job_id):
                    uf.union(rep_it.job_id, it.job_id)
                    break
            else:
                subs[t].append(it)
                by_loc[(t, it.loc)].append(it)
                if (it.loc or "").startswith("remote:"):
                    remote_reps[t].append(it)
                for band in _bands(it.text_simhash):
                    by_band[(t,) + band].append(it)
        # 3. fuzzy between different titles that share a not-too-common word (skills guard applies too)
        titles = list(subs)
        df = Counter(tok for t in titles for tok in set(t.split()))
        common = {tok for tok, n in df.items() if n > 20 and n > len(titles) / 2}
        index: dict[str, list[int]] = defaultdict(list)
        for i, t in enumerate(titles):
            for tok in set(t.split()) - common - SENIORITY:
                index[tok].append(i)
        tried: set[tuple[int, int]] = set()
        for ids in index.values():
            for x in range(len(ids)):
                for y in range(x + 1, len(ids)):
                    pair = (ids[x], ids[y])
                    if pair in tried:
                        continue
                    tried.add(pair)
                    t1, t2 = titles[pair[0]], titles[pair[1]]
                    if not _similar(t1, t2):
                        continue
                    generic = is_generic(t1) or is_generic(t2)
                    for i1 in subs[t1]:
                        for i2 in subs[t2]:
                            if compatible(i1.skills, i2.skills, generic) and same_place(i1, i2) and uf.can_join(i1.job_id, i2.job_id):
                                uf.union(i1.job_id, i2.job_id)
        # name each cluster after its most common title (shortest on a tie); a generic title, or a title shared by
        # several clusters, also gets its main skills ("senior technical lead [java,spring]"), or #first job id
        members: dict[int, list[tuple[Item, str]]] = defaultdict(list)
        for it, t in rows:
            members[uf.find(it.job_id)].append((it, t))
        names = {root: sorted(Counter(t for _, t in ms).items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))[0][0]
                 for root, ms in members.items()}
        locs = {}
        for root, ms in members.items():  # the cluster's place: its one location, or "multi" when it spans several
            found = {it.loc for it, _ in ms if it.loc}
            locs[root] = found.pop() if len(found) == 1 else ("multi" if found else None)
        name_count = Counter((names[r], locs[r]) for r in members)

        def top3(ms) -> list[str]:  # one tie-break everywhere (most postings, then alphabetical)
            skill_count = Counter(sk for it, _ in ms for sk in it.skills)
            return [sk for sk, _ in sorted(skill_count.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]

        keys: dict[int, str] = {}
        for root, ms in members.items():
            name = names[root]
            if is_generic(name) or name_count[(name, locs[root])] > 1:
                top = top3(ms)
                if top and name_count[(name, locs[root])] > 1:
                    same = [r for r in members if (names[r], locs[r]) == (name, locs[root])]
                    clash = [tuple(sorted(top3(members[r]))) for r in same].count(tuple(sorted(top))) > 1
                else:
                    clash = False
                name = (f"{name} [{','.join(sorted(top))}]" if top else name)
                if not top or clash:
                    name += f" #{min(it.job_id for it, _ in ms)}"
            keys[root] = _key(company, name, locs[root])
        # safety: two groups must never share a key (a shared key would merge them in job_intel)
        seen: dict[str, int] = {}
        for root in sorted(keys, key=lambda r: min(it.job_id for it, _ in members[r])):
            if keys[root] in seen:
                keys[root] = _key(company, f"{keys[root].split('|')[1]} #{min(it.job_id for it, _ in members[root])}", locs[root])
            seen[keys[root]] = root
        for it, _ in rows:
            out[it.job_id] = keys[uf.find(it.job_id)]
    return out


def opening_counts(items: list[Item], keys: dict[int, str | None]) -> dict[str, dict]:
    """
    Per cluster: posting_count (listings seen) and resource_opening_count (positions the JD states).
    resource_opening_count is None when no posting in the cluster states a headcount: unknown, not 1.
    planning_estimate (1 per cluster) is kept apart, as the plan asks.
    """
    out: dict[str, dict] = {}
    for it in items:
        key = keys.get(it.job_id)
        if key is None:
            continue
        c = out.setdefault(key, {"posting_count": 0, "resource_opening_count": None, "planning_estimate": 1, "job_ids": [],
                                 "locations": set()})
        c["posting_count"] += 1
        if it.loc:
            c["locations"].add(it.loc)
        c["job_ids"].append(it.job_id)
        if it.positions:
            c["resource_opening_count"] = max(c["resource_opening_count"] or 0, it.positions)
    for c in out.values():
        c["location_count"] = len(c.pop("locations"))
    return out
