"""
Read-only reports that show where the rules leave fields empty, and why (files only; nothing is written to the database).

    python -m app.intel.cli gaps --sample 2000 --out gaps.csv

For a random sample of jobs the current rules are run in memory. For each field (role_family, work_model, engagement,
seniority) the report prints how often it stays empty, and splits the empty ones into
  - "hint in the data": a telling word appears somewhere (title, location, employment type, tags or JD), so a rule
    may be missing: look at these examples first
  - "JD silent": no such word anywhere, so unknown is the right answer
The CSV lists examples of both kinds per field, with the structured fields and the text around the hint word.
It also prints the extraction speed (ms per job) on these real JDs.
"""

from __future__ import annotations

import csv
import re
import time
from collections import Counter

from app.intel.clean import clean_text
from app.intel.rules import JobInput, extract

FIELDS = ("role_family", "work_model", "engagement", "seniority")
HINTS = {  # words that really carry the answer (not "internal", "international", "regular basis", "lead the team")
    "work_model": re.compile(r"\b(?:remote|hybrid|on[- ]?site|in[- ]office|telework\w*|telecommut\w*|wfh|work from home|"
                             r"in[- ]person|flexible location|office[- ]based|days? (?:a|per) week)\b", re.I),
    "engagement": re.compile(r"\b(?:full[-_ ]?time|part[-_ ]?time|contract(?:or)?(?! (?:management|negotiation|administration|review|law))|"
                             r"contract[- ]to[- ]hire|temporary|temp|permanent (?:role|position|job|employee|contract)|internship|intern|"
                             r"freelance\w*|w-?2|c2c|1099|fixed[- ]term|seasonal|direct hire)\b", re.I),
    "seniority": re.compile(r"\b(?:junior|jr\.|entry[- ]level|mid[- ]level|new grads?|graduate (?:program|scheme)|trainee|"
                            r"early careers?|senior(?! (?:leadership|leaders|management|managers|executives|stakeholders|team members|"
                            r"technicians|services|living|care|citizens))|\d+\+?\s*(?:-\s*\d+\s*)?years? (?:of )?(?:\w+ ){0,3}experience)\b", re.I),
    "role_family": re.compile(r"\b(?:engineer|developer|software|data|cloud|devops|analyst|architect|administrator|"
                              r"consultant|programmer|technical|it|sap|salesforce|servicenow)\b", re.I),
}
COLUMNS = ["field", "kind", "job_id", "source", "title", "company", "location_raw", "employment_type", "tags",
           "hint_words", "context"]


def _context(text: str, m: re.Match | None, width: int = 120) -> str:
    if m is None:
        return text[:240].replace("\n", " | ")
    a, b = max(0, m.start() - width), min(len(text), m.end() + width)
    return ("…" if a else "") + text[a:b].replace("\n", " | ") + ("…" if b < len(text) else "")


def analyse(jobs: list[dict], per_field: int = 40) -> tuple[dict, list[dict]]:
    """jobs: dicts with the JobInput fields + id. Returns (summary, example rows). Pure: no database."""
    summary = {f: {"total": len(jobs), "empty": 0, "hint": 0, "silent": 0} for f in FIELDS}
    examples: list[dict] = []
    shown = Counter()
    unknown_titles = Counter()
    started = time.perf_counter()
    for job in jobs:
        obj = extract(JobInput(**{k: job.get(k) for k in JobInput.__dataclass_fields__}))
        text = clean_text(job.get("description"))
        haystack = "\n".join(str(job.get(k) or "") for k in ("title", "location_raw", "employment_type", "tags")) + "\n" + text
        for f in FIELDS:
            if obj[f]["value"] is not None:
                continue
            summary[f]["empty"] += 1
            if f == "role_family":
                unknown_titles[job.get("title") or ""] += 1
            hits = [m for m in HINTS[f].finditer(haystack)]
            kind = "hint in the data" if hits else "JD silent"
            summary[f]["hint" if hits else "silent"] += 1
            if shown[(f, kind)] < per_field // 2 or (kind == "hint in the data" and shown[(f, kind)] < per_field):
                shown[(f, kind)] += 1
                examples.append({
                    "field": f, "kind": kind, "job_id": job.get("id"), "source": job.get("source"),
                    "title": job.get("title"), "company": job.get("company"), "location_raw": job.get("location_raw"),
                    "employment_type": job.get("employment_type"), "tags": job.get("tags"),
                    "hint_words": ", ".join(sorted({m.group(0).lower() for m in hits})[:8]),
                    "context": _context(haystack, hits[0] if hits else None),
                })
    elapsed = time.perf_counter() - started
    summary["_speed_ms_per_job"] = round(1000 * elapsed / max(1, len(jobs)), 1)
    summary["_top_unknown_titles"] = unknown_titles.most_common(30)
    return summary, examples


def print_summary(summary: dict, out=print) -> None:
    out(f"{'field':<13} {'empty':>14} {'hint in data':>14} {'JD silent':>11}")
    for f in FIELDS:
        s = summary[f]
        pct = lambda n: f"{n} ({n / s['total']:.0%})" if s["total"] else "0"
        out(f"{f:<13} {pct(s['empty']):>14} {pct(s['hint']):>14} {pct(s['silent']):>11}")
    out(f"\nextraction speed on these jobs: {summary['_speed_ms_per_job']} ms per job (rules only, no database time)")
    if summary["_top_unknown_titles"]:
        out("\nmost common titles with unknown role_family in the sample:")
        for t, n in summary["_top_unknown_titles"]:
            out(f"  {n:>4}  {t}")


def gaps(db, out: str, sample: int = 2000, per_field: int = 40, log=print) -> dict:
    """Random sample of jobs (read only) -> summary printed + examples CSV."""
    from sqlalchemy import func, select

    from app.models import Job

    fields = [Job.id] + [getattr(Job, f) for f in JobInput.__dataclass_fields__]
    jobs = [dict(r._mapping) for r in db.execute(select(*fields).order_by(func.random()).limit(sample))]
    summary, examples = analyse(jobs, per_field)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(examples)
    print_summary(summary, log)
    log(f"\n{len(examples)} examples written to {out}")
    return summary


# ---------------------------------------------------------------- unknown skills (read only)
#
#     python -m app.intel.cli unknown-skills --sample 3000 --out unknown_skills.csv
#
# Words that appear in many tech JDs and rarely in non-tech JDs, but are not in the ontology: candidates for new
# skills / products. A person checks the list and adds the real ones to ontology.py (no other code changes).

TERM = re.compile(r"(?<![\w@/.])[A-Za-z][A-Za-z0-9]*(?:[+#]{1,2}|(?:[./-][A-Za-z0-9]+)+)?(?![\w@])")
GENERIC = frozenset("""
engineer engineers engineering developer developers development software technical technology technologies tech code
coding programming program programs application applications app apps platform platforms framework frameworks tool tools
system systems systemsengineering architecture architect architects design designs designing scalable scalability debugging
debug testing tests test api apis backend frontend fullstack full-stack stack devices device data database databases cloud
infrastructure services service microservice integration integrations solution solutions product products feature features
deploy deployment deployments production performance reliability security secure network networks networking server servers
technical-ish implement implementation implementing build building built maintain maintaining automation automated
pipeline pipelines library libraries open-source opensource source repository repositories version versions release releases
users user requirements specification specifications documentation docs modules module components component interfaces
interface web mobile ios android it ai ml llm llms saas b2b etc e.g i.e eg ie us usa remote hybrid onsite
""".split())


def _known_words() -> set[str]:
    """Every word of every ontology synonym and certification phrase (lower case)."""
    from app.intel import ontology as o

    words: set[str] = set()
    phrases = [p for s in o.SKILLS for p in s.synonyms] + [p for (_, _, ps) in o.CERTIFICATIONS.values() for p in ps]
    for p in phrases:
        p = p.lstrip("=").lower()
        words.add(p)
        words.update(w for w in re.split(r"[\s/,()]+", p) if w)
    return words


def unknown_skill_terms(tech_texts: list, other_texts: list, known: set[str] | None = None,
                        min_docs: int = 5, min_ratio: float = 5.0, top: int = 100, min_companies: int = 4) -> list[dict]:
    """
    Pure: terms frequent in tech JDs, rare elsewhere, not in `known`.
    Texts are strings or (company, text) pairs. With companies, a term must appear at several companies
    (min_companies): one company's template ("Miratech ... famous, unstoppable") repeated in 100 JDs is not a skill.
    Each row: term, tech_docs, companies, other_docs, ratio.
    """
    known = _known_words() if known is None else known

    def doc_freq(texts):
        df, shown, companies = Counter(), {}, {}
        for item in texts:
            company, t = item if isinstance(item, tuple) else (None, item)
            seen = set()
            for m in TERM.finditer(t or ""):
                raw = m.group(0).rstrip(".-/")
                term = raw.lower()
                if len(term) < 2 or term in seen or term.isdigit():
                    continue
                seen.add(term)
                shown.setdefault(term, raw)
                if company:
                    companies.setdefault(term, set()).add(company.lower())
            df.update(seen)
        return df, shown, companies

    tech_df, shown, tech_companies = doc_freq(tech_texts)
    other_df, _, _ = doc_freq(other_texts)
    with_companies = bool(tech_companies)
    nt, no = max(1, len(tech_texts)), max(1, len(other_texts))
    out = []
    for term, n in tech_df.items():
        if n < min_docs or term in known or term in GENERIC:
            continue
        n_companies = len(tech_companies.get(term, ())) if with_companies else None
        if with_companies and n_companies < min_companies:
            continue
        ratio = (n / nt) / ((other_df.get(term, 0) + 0.5) / no)
        if ratio < min_ratio:
            continue
        out.append({"term": shown.get(term, term), "tech_docs": n, "companies": n_companies,
                    "tech_share": round(n / nt, 4), "other_docs": other_df.get(term, 0), "ratio": round(ratio, 1)})
    spread = lambda r: r["companies"] if r["companies"] is not None else r["tech_docs"]  # noqa: E731
    out.sort(key=lambda r: (-spread(r) * min(r["ratio"], 50), r["term"].lower()))
    return out[:top]


def unknown_skills(db, out: str, sample: int = 3000, top: int = 150, log=print) -> int:
    """Newest `sample` tech and non-tech JDs (job_intel.is_tech) -> candidate terms to a CSV. Read only."""
    from sqlalchemy import select

    from app.intel.clean import clean_text
    from app.intel.store import JobIntel
    from app.models import Job

    def texts(is_tech: bool) -> list[tuple]:
        q = (select(Job.company, Job.description).join(JobIntel, JobIntel.job_id == Job.id)
             .where(JobIntel.is_tech.is_(is_tech)).order_by(Job.id.desc()).limit(sample))
        return [(c or "", clean_text(d)) for c, d in db.execute(q)]

    tech, other = texts(True), texts(False)
    rows = unknown_skill_terms(tech, other, top=top)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["term", "companies", "tech_docs", "tech_share", "other_docs", "ratio",
                                          "add_to_ontology"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "add_to_ontology": ""})
    log(f"[unknown-skills] {len(tech)} tech and {len(other)} non-tech JDs read; {len(rows)} candidate terms not in the "
        f"ontology written to {out}")
    for r in rows[:30]:
        log(f"  {r['companies']:>4} companies {r['tech_docs']:>5} JDs  {r['term']}  (non-tech {r['other_docs']})")
    return len(rows)


# ---------------------------------------------------------------- unparsed money (read only)
#
#     python -m app.intel.cli unparsed-money --sample 5000 --out unparsed_money.csv
#
# JD lines that look like pay ($ 45, 12 LPA, CAD 80,000, salary: ...) in jobs where neither the source nor the rules
# gave a rate. Grouped by "shape" (digits -> 9) so one new format shows up once with a count and an example.

MONEY = re.compile(
    r"(?:[$£€₹]|\b(?:USD|US\$|CAD|C\$|AUD|A\$|GBP|EUR|INR|NZD|SGD|HKD|CHF|Rs\.?)\s?)\s?\d[\d,.\s]{0,12}\d?(?:\s?[kKmM]\b)?"
    r"|\b\d[\d,.]*\s?(?:LPA|lpa|lakhs?|lacs?|crores?|USD|CAD|AUD|GBP|EUR|INR|k\b)"
    r"|\b(?:salary|compensation|pay(?: range| rate)?|hourly rate|ctc|base pay|rate)\s*[:\-–]\s*[^\n]{0,15}\d",
    re.I)


BIG_MONEY = re.compile(r"^\s*(?:[mb]n?\b|million|billion|bn\b|mm\b|crores?\b|cr\b)", re.I)  # funding / revenue
UNIT_AFTER = re.compile(r"^[\s,.]*((?:[-–to]+\s*[$£€₹]?\s*\d[\d,.]*\s*[kK]?\s*)?(?:/|per\s+|an?\s+|p/?)?\s*[A-Za-z.]{0,10}"
                        r"(?:\s+[A-Za-z.]{1,10})?)")


def money_shape(snippet: str, after: str = "") -> str:
    """The amount plus the next one or two words ('$9 per hour', '$9 - $9 annually'), digits -> 9."""
    tail = UNIT_AFTER.match(after or "")
    s = (snippet + (" " + tail.group(1) if tail else "")).lower()
    s = re.sub(r"\d+", "9", s)
    s = re.sub(r"9(?:[.,\s]9)+", "9", s)
    return re.sub(r"\s+", " ", s).strip()


def is_big_money(after: str) -> bool:
    """'$5M in funding', '$2 billion revenue': not pay."""
    return bool(BIG_MONEY.match(after or ""))


def money_snippets(text: str, width: int = 50) -> list[str]:
    """Pure: the text around each money-like match (one per line of the JD)."""
    out, lines_seen = [], set()
    for m in MONEY.finditer(text or ""):
        line_start = text.rfind("\n", 0, m.start()) + 1
        if line_start in lines_seen:
            continue
        lines_seen.add(line_start)
        a, b = max(0, m.start() - width), min(len(text), m.end() + width)
        out.append(text[a:b].replace("\n", " ").strip())
    return out


def unparsed_money(db, out: str, sample: int = 5000, top: int = 200, log=print) -> int:
    """Newest `sample` jobs with no rate from the source or the rules, whose JD has money-like text -> CSV by shape."""
    from sqlalchemy import select

    from app.intel.clean import clean_text
    from app.intel.store import JobIntel
    from app.models import Job

    q = (select(Job.id, Job.source, Job.title, Job.description, JobIntel.data)
         .join(JobIntel, JobIntel.job_id == Job.id)
         .where(Job.salary_min.is_(None)).order_by(Job.id.desc()).limit(sample))
    shapes: dict[str, dict] = {}
    jobs = with_money = 0
    for job_id, source, title, description, data in db.execute(q):
        jobs += 1
        commercial = ((data or {}).get("commercial") or {}).get("value")
        if commercial and commercial.get("min") is not None:
            continue  # the rules found a rate
        snippets = money_snippets(clean_text(description))
        if not snippets:
            continue
        with_money += 1
        for snip in snippets:
            m = MONEY.search(snip)
            after = snip[m.end():] if m else ""
            if m and (is_big_money(after) or re.search(r"[mb]$", m.group(0).strip(), re.I)):
                continue  # millions / billions: funding, revenue, deal sizes
            key = money_shape(m.group(0) if m else snip, after)
            row = shapes.setdefault(key, {"shape": key, "jobs": 0, "example_job_id": job_id, "source": source,
                                          "title": title, "example": snip})
            row["jobs"] += 1
    rows = sorted(shapes.values(), key=lambda r: -r["jobs"])[:top]
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["shape", "jobs", "example_job_id", "source", "title", "example", "is_pay"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "is_pay": ""})
    log(f"[unparsed-money] {jobs} jobs without a source salary; {with_money} have money-like text but no rate; "
        f"{len(shapes)} shapes, top {len(rows)} written to {out}")
    for r in rows[:25]:
        log(f"  {r['jobs']:>4}  {r['shape'][:60]:<60}  e.g. job {r['example_job_id']}")
    return len(rows)
