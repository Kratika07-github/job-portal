"""
Automatic accuracy check (Agent 2), instead of a hand-labelled golden set. Reads jobs, writes only a CSV file.

    python -m app.intel.cli eval-auto --sample 3000 --out eval.csv

1. ATS fields as the right answer: where the source filled workplace_type / job_type / employment_type / a department
   (in tags), the extraction is run again WITHOUT those fields (JD text + title only) and compared with them.
     work_model  <- workplace_type          (hidden: workplace_type, location_raw, tags, source)
     engagement  <- job_type / employment_type  (hidden: job_type, employment_type, tags)
     is_tech     <- department in tags ("Engineering" = tech, "Sales" = not tech; unclear departments are skipped)
   Reported: how often the JD alone gives a value (coverage) and how often that value is right (accuracy).
2. Dedup: postings of one company with the same requisition ID (read from the JD) are one opening. The requisition ID
   is hidden, dedup runs, and pairs are counted: recall = same-ID pairs put together, precision = pairs put together
   that really share the ID. Whole companies are loaded (a random sample would split the groups).
3. Evidence: every rule value's quote must be in the title + cleaned JD, and must not come from a privacy / EEO /
   application sentence.
4. Title vs skills: the title says one family, the mandatory skills another.

Everything below `evaluate_*` is pure (no database), so it is unit-tested; `run()` only loads rows.
"""

from __future__ import annotations

import csv
import random
import re
import time
from collections import Counter, defaultdict
from dataclasses import replace

from app.intel import dedup
from app.intel.clean import clean_text
from app.intel import rules
from app.intel.rules import (API_ENGAGEMENT, BOILERPLATE_SENTENCE, EMPLOYMENT_FIELD, TECH_FAMILIES, JobInput, _sentence,
                             _skills_family, extract, role_family)

TARGET = 0.95
MAX_EXAMPLES = 40  # wrong cases written to the CSV per check
CSV_COLUMNS = ("check", "field", "job_id", "company", "title", "truth", "predicted", "detail")

WORK_MODEL_TRUTH = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite", "on_site": "onsite",
                    "office": "onsite", "in_office": "onsite", "in-office": "onsite"}
CONTRACT_LIKE = {"contract", "freelance", "contract_to_hire"}

# Department words (the source's own department / team / function in tags). Both or neither -> skipped.
TECH_DEPT = re.compile(r"\b(?:engineering|software|technology|information technology|\bit\b|data|analytics|devops|"
                       r"infrastructure|security|cyber|platform|cloud|r&d|research (?:and|&) development|machine learning|"
                       r"\bai\b|developer|qa|quality assurance|tech)\b", re.I)
NON_TECH_DEPT = re.compile(r"\b(?:sales|marketing|finance|accounting|legal|human resources|\bhr\b|people|talent|recruit\w*|"
                           r"customer (?:success|service|support|care)|retail|stores?|warehouse|nursing|clinical|health ?care|"
                           r"medical|hospitality|restaurant|food|manufacturing|production|logistics|supply chain|facilities|"
                           r"administration|administrative|executive|communications|business development|procurement|"
                           r"purchasing|merchandis\w*|field operations|store operations|drivers?|maintenance|construction)\b", re.I)
MECH_ENGINEERING = re.compile(r"\b(?:mechanical|electrical|civil|chemical|hardware|manufacturing|process|structural)\s+engineering\b", re.I)


# ---------------------------------------------------------------- truths from the source's fields

def work_model_truth(workplace_type: str | None) -> str | None:
    return WORK_MODEL_TRUTH.get((workplace_type or "").strip().lower())


def engagement_truth(job_type: str | None, employment_type: str | None) -> str | None:
    if job_type in API_ENGAGEMENT:
        return API_ENGAGEMENT[job_type]
    if employment_type:
        norm = employment_type.replace("_", " ").replace("-", " ")
        for name, pat in EMPLOYMENT_FIELD:
            if pat.search(norm):
                return name
    return None


def _trigger(quote: str) -> str:
    """The word of the quote that gave the engagement value ("seasonal", "contract role", "part-time")."""
    for _, pat in rules.ENGAGEMENT:
        m = pat.search(quote)
        if m:
            return re.sub(r"\s+", " ", m.group(0).strip().lower())[:30]
    m = rules.DURATION.search(quote)
    return "duration: " + m.group(0).lower()[:20] if m else "title / other"


def is_tech_truth(tags: str | None) -> bool | None:
    """True / False from a clear department word; None when there is none, or both kinds."""
    if not tags:
        return None
    # Some sources put the department first and then the job's skills ("Manufacturing, Mechanical, & Electrical, cad ..."),
    # others put keyword lists ("SQL-Server-Engineer; Database-Engineer"): only a real first department segment counts.
    first = re.split(r"[;,]", tags)[0].strip()
    if re.search(r"\w+-\w+-?\w*", first) and " " not in first:
        return None
    if tags.count(",") >= 4:  # department + skill list: the department is the first part (up to the "&" group)
        parts = [x.strip() for x in tags.split(",")]
        first = ", ".join(parts[:3]) if len(parts) > 2 and parts[2].startswith("&") else parts[0]
    t = MECH_ENGINEERING.sub("manufacturing", first)  # "Mechanical Engineering" is not IT
    tech, non = bool(TECH_DEPT.search(t)), bool(NON_TECH_DEPT.search(t))
    return tech if tech != non else None


# ---------------------------------------------------------------- 1. fields against the ATS

def _row(check, field, job, truth, pred, detail="") -> dict:
    return {"check": check, "field": field, "job_id": job.get("id"), "company": job.get("company"), "title": job.get("title"),
            "truth": truth, "predicted": pred, "detail": (detail or "")[:300]}


def evaluate_fields(jobs: list[dict], cache: dict | None = None) -> tuple[dict, list[dict]]:
    """jobs: dicts with the JobInput fields + id. Returns (summary per field, wrong-case rows)."""
    stats = {f: Counter() for f in ("work_model", "engagement", "is_tech")}
    confusion = {f: Counter() for f in stats}
    wrong: dict[str, list[dict]] = defaultdict(list)
    words: Counter = Counter()
    for job in jobs:
        truths = {"work_model": work_model_truth(job.get("workplace_type")),
                  "engagement": engagement_truth(job.get("job_type"), job.get("employment_type")),
                  "is_tech": is_tech_truth(job.get("tags"))}
        if not any(v is not None for v in truths.values()):
            continue
        hidden = None
        if truths["work_model"] is not None or truths["engagement"] is not None:
            # one run with every source field of both checks hidden: work_model never reads job_type / employment_type,
            # engagement never reads workplace_type / location
            base = JobInput(**{k: job.get(k) for k in JobInput.__dataclass_fields__})
            hidden = extract(replace(base, workplace_type=None, location_raw=None, tags=None, source=None, job_type=None,
                                     employment_type=None))
        for field, truth in truths.items():
            if truth is None:
                continue
            if field == "is_tech":  # title + skills only, so the normal run is the JD-only answer
                obj = _full(job, cache)
                pred, ev = obj["is_tech"], f"role_family={obj['role_family']['value']} | department: {job.get('tags')}"
            else:
                pred, ev = hidden[field]["value"], hidden[field]["evidence"]
            s = stats[field]
            s["with_truth"] += 1
            if pred is None:
                continue
            s["predicted"] += 1
            confusion[field][(str(truth), str(pred))] += 1
            if pred == truth:
                s["correct"] += 1
            elif field == "engagement" and pred in CONTRACT_LIKE and truth in CONTRACT_LIKE:
                s["close"] += 1  # contract vs freelance vs contract-to-hire
            if pred != truth and field == "engagement" and ev:
                words[_trigger(ev)] += 1
            if pred != truth and len(wrong[field]) < MAX_EXAMPLES:
                wrong[field].append(_row("ats_field", field, job, truth, pred, ev))
    summary = {}
    for field, s in stats.items():
        summary[field] = {
            "jobs_with_ats_value": s["with_truth"],
            "jd_gave_a_value": s["predicted"],
            "coverage_pct": _pct(s["predicted"], s["with_truth"]),
            "correct": s["correct"],
            "accuracy_pct": _pct(s["correct"], s["predicted"]),
            "confusion_top": [f"{t} -> {p}: {n}" for (t, p), n in confusion[field].most_common(8) if t != p],
        }
        if field == "engagement":
            summary[field]["accuracy_contract_types_merged_pct"] = _pct(s["correct"] + s["close"], s["predicted"])
            summary[field]["wrong_because_of"] = [f"{w}: {n}" for w, n in words.most_common(8)]
    return summary, [r for rows in wrong.values() for r in rows]


# ---------------------------------------------------------------- 2. dedup against requisition IDs

def _norm_req(req: str | None) -> str | None:
    r = re.sub(r"[^A-Za-z0-9]", "", req or "").upper()
    return r or None


def _pair_scores(keys: dict, req: dict, by_company: dict) -> dict:
    """Pair counts over the jobs that have a requisition ID."""
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for jid, r in req.items():
        groups[(by_company[jid], r)].append(jid)
    same_pairs = same_merged = whole = multi = 0
    for ids in groups.values():
        if len(ids) < 2:
            continue
        multi += 1
        whole += bool(keys.get(ids[0])) and all(keys.get(j) == keys.get(ids[0]) for j in ids)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                same_pairs += 1
                same_merged += bool(keys.get(a)) and keys.get(a) == keys.get(b)
    clusters: dict[str, list[int]] = defaultdict(list)
    for jid in req:
        if keys.get(jid):
            clusters[keys[jid]].append(jid)
    merged = sum(len(ids) * (len(ids) - 1) // 2 for ids in clusters.values())
    multi_groups = [ids for ids in clusters.values() if len(ids) > 1]
    mixed = [ids for ids in multi_groups if len({req[j] for j in ids}) > 1]
    return {"groups": multi, "whole": whole, "same_pairs": same_pairs, "same_merged": same_merged, "merged": merged,
            "groups_put_together": len(multi_groups), "mixed_clusters": len(mixed),
            "postings_in_mixed": sum(len(ids) for ids in mixed), "biggest_mixed": max((len(ids) for ids in mixed), default=0),
            "mixed_ids": mixed}


def evaluate_dedup(jobs: list[dict], cache: dict | None = None) -> tuple[dict, list[dict]]:
    """jobs: whole companies, dicts with JobInput fields + id + country.
    Run twice: requisition IDs hidden (do the title / place rules alone find the same openings?) and visible (production)."""
    req, by_id, objs = {}, {}, {}
    for job in jobs:
        obj = _full(job, cache)
        objs[job["id"]] = obj
        r = _norm_req(obj["requisition_id"]["value"])
        if r:
            req[job["id"]] = r
        by_id[job["id"]] = job

    def items(with_ids: bool) -> list:
        return [dedup.Item(job_id=j["id"], company=j.get("company"), title=j.get("title"),
                           requisition_id=req.get(j["id"]) if with_ids else None,
                           positions=objs[j["id"]]["positions_explicit"]["value"],
                           skills=tuple(s["id"] for s in objs[j["id"]]["skills"]["mandatory"]),
                           location_raw=j.get("location_raw"), country=j.get("country"),
                           text_simhash=objs[j["id"]]["text_simhash"],
                           multi_location=bool(objs[j["id"]]["multi_location"]["value"]), source=j.get("source")) for j in jobs]

    hidden_items = items(False)
    keys = dedup.cluster(hidden_items)
    keys_ids = dedup.cluster(items(True))
    company = {jid: dedup.normalize_company(j.get("company")) for jid, j in by_id.items()}
    h, v = _pair_scores(keys, req, company), _pair_scores(keys_ids, req, company)
    item_by_id = {it.job_id: it for it in hidden_items}
    # Kratika's question: could the JD text (SimHash) tell a repost from extra headcount when there is no ID?
    diff_pairs = near = 0
    for ids in h["mixed_ids"]:
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if req[a] != req[b]:
                    diff_pairs += 1
                    near += dedup._near_dup(item_by_id[a], item_by_id[b])

    rows: list[dict] = []
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for jid, r in req.items():
        groups[(company[jid], r)].append(jid)
    missed_other_place = 0
    for (_, r), ids in groups.items():
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if not (keys.get(a) and keys.get(a) == keys.get(b)):
                    other_place = not dedup.same_place(item_by_id[a], item_by_id[b])
                    missed_other_place += other_place
                    if len(rows) < MAX_EXAMPLES:
                        ja, jb = by_id[a], by_id[b]
                        rows.append(_row("dedup", "missed_same_requisition", ja, r, keys.get(a),
                                         f"other job {b}: {jb.get('title')} | {jb.get('location_raw')} -> {keys.get(b)} | "
                                         f"this location: {ja.get('location_raw')}" + (" | different place" if other_place else "")))
    for ids in v["mixed_ids"]:  # should never happen: production keeps different IDs apart
        j = by_id[ids[0]]
        rows.append(_row("dedup", "ids_visible_still_mixed", j, ", ".join(sorted({req[x] for x in ids})[:8]), keys_ids.get(ids[0]),
                         f"{len(ids)} postings: " + " | ".join(f"{x}: {by_id[x].get('title')} @ {by_id[x].get('location_raw')}"
                                                                for x in ids[:6])))
    clusters: dict[str, list[int]] = defaultdict(list)
    for jid in req:
        if keys.get(jid):
            clusters[keys[jid]].append(jid)
    for key, ids in sorted(clusters.items(), key=lambda kv: -len(kv[1])):  # biggest mixed groups first
        reqs = sorted({req[j] for j in ids})
        if len(reqs) > 1 and len(rows) < MAX_EXAMPLES * 2:
            j = by_id[ids[0]]
            rows.append(_row("dedup", "ids_hidden_merged_different_requisitions", j, f"{len(reqs)} different IDs", key,
                             f"{len(ids)} postings, IDs {', '.join(reqs[:8])}{' ...' if len(reqs) > 8 else ''} | "
                             f"locations: {'; '.join(sorted({str(by_id[x].get('location_raw')) for x in ids})[:4])}"))
    summary = {
        "jobs_loaded": len(jobs),
        "companies": len(set(company.values())),
        "jobs_with_requisition_id": len(req),
        "requisition_groups_with_2_plus_postings": h["groups"],
        "groups_fully_together": h["whole"],
        "same_requisition_pairs": h["same_pairs"],
        "recall_pct": _pct(h["same_merged"], h["same_pairs"]),
        "missed_pairs_in_different_places": missed_other_place,
        "pairs_put_together": h["merged"],
        "pairs_put_together_with_different_requisition": h["merged"] - h["same_merged"],
        "precision_pct": _pct(h["same_merged"], h["merged"]),
        "groups_put_together": h["groups_put_together"],
        "group_precision_pct": _pct(h["groups_put_together"] - h["mixed_clusters"], h["groups_put_together"]),
        "different_id_pairs_with_near_identical_text_pct": _pct(near, diff_pairs),
        "with_ids_mixed_groups": v["mixed_clusters"],
        "mixed_groups": h["mixed_clusters"],
        "postings_in_mixed_groups": h["postings_in_mixed"],
        "biggest_mixed_group": h["biggest_mixed"],
        "with_ids_recall_pct": _pct(v["same_merged"], v["same_pairs"]),
        "with_ids_precision_pct": _pct(v["same_merged"], v["merged"]),
    }
    return summary, rows


# ---------------------------------------------------------------- 3. evidence, 4. title vs skills

def _evidence_items(obj: dict, path: str = ""):
    """(field path, quote) for every rule value with a quote."""
    if isinstance(obj, dict):
        if obj.get("source") == "rule" and isinstance(obj.get("evidence"), str):
            yield path, obj["evidence"]
        for k, v in obj.items():
            if k not in ("evidence", "value"):
                yield from _evidence_items(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for v in obj:
            yield from _evidence_items(v, path)


def _top(path: str) -> str:
    """'restrictions.no_sponsorship' stays; 'skills.mandatory' -> 'skills'."""
    return path if path.startswith(("restrictions", "contracting_open")) else path.split(".")[0]


def _patterns(field: str) -> list:
    """The rule patterns behind a field, to find the exact sentence inside a longer quote."""
    if field.startswith("restrictions."):
        return [rules.RESTRICTIONS.get(field.split(".", 1)[1])]
    if field.startswith("contracting_open."):
        return [rules.OPENNESS.get(field.split(".", 1)[1])]
    return {"engagement": [p for _, p in rules.ENGAGEMENT] + [rules.DURATION],
            "work_model": [rules.ONSITE_STRONG, rules.HYBRID, rules.REMOTE, rules.ONSITE],
            "commercial": [rules.RATE], "experience_years": [rules.YEARS],
            "duration": [rules.DURATION], "start": [rules.START],
            "seniority": [rules.SENIORITY_IN_JD], "requisition_id": [rules.REQUISITION]}.get(field, [])


def from_boilerplate(field: str, quote: str) -> bool:
    """True when the sentence that gave the value is privacy / EEO / application text (same test as production:
    a restriction sentence that still states a real requirement, "does not sponsor", "U.S. person", is kept)."""
    for pat in _patterns(field):
        m = pat.search(quote) if pat is not None else None
        if m:
            sent = _sentence(quote, m.start(), m.end())
            if field.startswith("restrictions.") and rules.RESTRICTION_KEEP.search(sent):
                return False
            return bool(BOILERPLATE_SENTENCE.search(sent))
    return bool(BOILERPLATE_SENTENCE.search(quote))


def evaluate_evidence(jobs: list[dict], cache: dict | None = None) -> tuple[dict, list[dict]]:
    stats: dict[str, Counter] = defaultdict(Counter)
    rows: list[dict] = []
    shown: Counter = Counter()
    for job in jobs:
        obj = _full(job, cache)
        haystack = ((job.get("title") or "") + "\n" + clean_text(job.get("description")) + "\n"
                    + (job.get("location_raw") or "")).lower()  # multi_location may quote the location field
        for path, quote in _evidence_items(obj):
            field = _top(path)
            if field in ("role_family",) or quote.strip() == (job.get("title") or "").strip():  # the title itself
                continue
            s = stats[field]
            s["values"] += 1
            q = quote.strip("…").strip().lower()
            parts = [p.strip() for p in q.split(" | ")]  # "title | skills: ..." style quotes
            if not all(p in haystack for p in parts if p and not p.startswith("skills:")):
                s["quote_not_in_jd"] += 1
                if shown[(field, "missing")] < 5:
                    shown[(field, "missing")] += 1
                    rows.append(_row("evidence", field, job, "quote in JD", "not found", quote))
            elif from_boilerplate(field, quote):
                s["from_boilerplate"] += 1
                if shown[(field, "boiler")] < 8:
                    shown[(field, "boiler")] += 1
                    rows.append(_row("evidence", field, job, "real sentence", "boilerplate", quote))
    summary = {f: {"values": s["values"], "quote_not_in_jd": s["quote_not_in_jd"], "from_boilerplate": s["from_boilerplate"],
                   "boilerplate_pct": _pct(s["from_boilerplate"], s["values"])}
               for f, s in sorted(stats.items(), key=lambda kv: -kv[1]["from_boilerplate"])}
    return summary, rows


def evaluate_title_vs_skills(jobs: list[dict], cache: dict | None = None) -> tuple[dict, list[dict]]:
    pairs: Counter = Counter()
    kinds: Counter = Counter()
    rows: list[dict] = []
    checked = 0
    for job in jobs:
        obj = _full(job, cache)
        mandatory = [s["id"] for s in obj["skills"]["mandatory"]]
        title_fam, _ = role_family(job.get("title") or "", [], [])
        skills_fam = _skills_family(mandatory)
        if not title_fam or not skills_fam:
            continue
        checked += 1
        if title_fam != skills_fam and title_fam != "tech_other":
            look = (title_fam not in TECH_FAMILIES and rules._strong_skills_family(mandatory)
                    and not rules.BUSINESS_FACING.search(job.get("title") or "") and obj["role_family"]["value"] not in TECH_FAMILIES)
            kind = "worth a look" if look else ("tech vs tech (title wins)" if title_fam in TECH_FAMILIES
                                                else "business title using a tool (title wins)")
            kinds[kind] += 1
            pairs[(title_fam, skills_fam)] += 1
            if len(rows) < MAX_EXAMPLES * 2:
                rows.append(_row("title_vs_skills", kind, job, title_fam, skills_fam,
                                 f"final role_family={obj['role_family']['value']} | mandatory: {', '.join(mandatory[:6])}"))
    rows.sort(key=lambda r: r["field"] != "worth a look")
    summary = {"jobs_with_both": checked, "disagree": sum(pairs.values()), "disagree_pct": _pct(sum(pairs.values()), checked),
               "kinds": dict(kinds),
               "top_pairs": [f"title {t} vs skills {s}: {n}" for (t, s), n in pairs.most_common(10)]}
    return summary, rows


def _full(job: dict, cache: dict | None) -> dict:
    if cache is not None and job.get("id") in cache:
        return cache[job["id"]]
    obj = extract(JobInput(**{k: job.get(k) for k in JobInput.__dataclass_fields__}))
    if cache is not None:
        cache[job.get("id")] = obj
    return obj


def _pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


# ---------------------------------------------------------------- database part (read only)

def _as_dict(row) -> dict:
    return dict(row._mapping)


def run(db, sample: int = 3000, out: str = "eval.csv", dedup_companies: int = 25, per_company: int = 400,
        seed: int = 7, log=print) -> dict:
    from app.mongo import jobsread
    from app.mongo.client import main_db

    keep = ("id", "title", "company", "description", "location_raw", "countries_allowed", "country", "workplace_type",
            "job_type", "employment_type", "seniority", "salary_min", "salary_max", "currency", "salary_period", "tags",
            "posted_at", "source")

    def as_dicts(rows):
        return [{k: r.get(k) for k in keep} for r in rows]

    t0 = time.perf_counter()
    ids = [d["_id"] for d in main_db()["jobs"].find({"desc_hash": {"$ne": None}}, {"_id": 1})]  # has a description
    rng = random.Random(seed)
    picked = rng.sample(ids, min(int(sample * 1.5), len(ids)))  # some are short: keep JDs over 200 characters
    jobs = [j for j in as_dicts(jobsread.by_ids(picked)) if len(j.get("description") or "") > 200][:sample]
    log(f"[eval] {len(jobs)} sampled jobs loaded ({time.perf_counter() - t0:.0f} s)")

    cache: dict = {}
    field_sum, field_rows = evaluate_fields(jobs, cache)
    ev_sum, ev_rows = evaluate_evidence(jobs, cache)
    tv_sum, tv_rows = evaluate_title_vs_skills(jobs, cache)
    log(f"[eval] fields / evidence / title-vs-skills done ({time.perf_counter() - t0:.0f} s)")

    # dedup: whole companies whose sampled jobs carry a requisition ID, most jobs first
    with_req = Counter()
    for job in jobs:
        obj = _full(job, cache)
        if obj["requisition_id"]["value"] and job.get("company"):
            with_req[job["company"]] += 1
    company_jobs: list[dict] = []
    for name, _ in with_req.most_common(dedup_companies):
        company_jobs += as_dicts(jobsread.find({"company": name}, sort=[("_id", -1)], limit=per_company))
    dd_sum, dd_rows = evaluate_dedup(company_jobs, cache) if company_jobs else ({"jobs_loaded": 0}, [])
    log(f"[eval] dedup done ({time.perf_counter() - t0:.0f} s)")

    with open(out, "w", newline="", encoding="utf-8-sig") as f:  # -sig: Excel shows the text right
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        w.writerows(field_rows + dd_rows + ev_rows + tv_rows)

    summary = {"sample": len(jobs), "seconds": round(time.perf_counter() - t0, 1), "fields_vs_ats": field_sum,
               "dedup_vs_requisition_id": dd_sum, "evidence": ev_sum, "title_vs_skills": tv_sum}
    report(summary, log)
    log(f"\nwrong cases + examples -> {out}")
    return summary


def report(s: dict, log=print) -> None:
    mark = lambda v: "" if v is None else ("  OK" if v >= TARGET * 100 else f"  below {TARGET:.0%}")  # noqa: E731
    log(f"\n=== Agent 2 automatic check: {s['sample']} jobs, {s['seconds']} s ===")
    log("\n1. Fields, JD text only vs the source's own field")
    for field, v in s["fields_vs_ats"].items():
        extra = f", contract types merged {v['accuracy_contract_types_merged_pct']}%" if "accuracy_contract_types_merged_pct" in v else ""
        log(f"  {field:<11} jobs with ATS value {v['jobs_with_ats_value']:>5} | JD gave a value {v['jd_gave_a_value']:>5} "
            f"({v['coverage_pct']}%) | accuracy {v['accuracy_pct']}%{extra}{mark(v['accuracy_pct'])}")
        for c in v["confusion_top"]:
            log(f"      {c}")
        if v.get("wrong_because_of"):
            log(f"      wrong because of: {'; '.join(v['wrong_because_of'])}")
    d = s["dedup_vs_requisition_id"]
    log("\n2. Dedup vs requisition ID (first: ID hidden = title / place rules alone)")
    if d.get("jobs_loaded"):
        log(f"  {d['companies']} companies, {d['jobs_loaded']} jobs, {d['jobs_with_requisition_id']} with a requisition ID, "
            f"{d['requisition_groups_with_2_plus_postings']} IDs posted 2+ times ({d['groups_fully_together']} fully together)")
        log(f"  recall    {d['recall_pct']}% of {d['same_requisition_pairs']} same-ID pairs together{mark(d['recall_pct'])}"
            f"  (missed in different places: {d['missed_pairs_in_different_places']})")
        log(f"  precision {d['precision_pct']}% of {d['pairs_put_together']} pairs put together"
            f" (different ID: {d['pairs_put_together_with_different_requisition']}){mark(d['precision_pct'])}")
        log(f"  by groups: {d['groups_put_together']} groups with 2+ ID postings, {d['mixed_groups']} mix different IDs "
            f"({d['postings_in_mixed_groups']} postings, biggest {d['biggest_mixed_group']}) -> group precision "
            f"{d['group_precision_pct']}%")
        log(f"  different-ID postings in one group with near-identical JD text: "
            f"{d['different_id_pairs_with_near_identical_text_pct']}% (high = the text cannot tell a repost from extra headcount)")
        log(f"  share of jobs with a requisition ID: {_pct(d['jobs_with_requisition_id'], d['jobs_loaded'])}% "
            f"(the rest is deduped by title + place only: the 'ID hidden' numbers above are the real accuracy for them)")
        log(f"  bug check, IDs visible (NOT an accuracy: production uses the same IDs, so 100% is expected): "
            f"groups still mixing IDs {d['with_ids_mixed_groups']}"
            f"{'  OK' if not d['with_ids_mixed_groups'] else '  BUG: see ids_visible_still_mixed in the CSV'}")
    else:
        log("  no company with requisition IDs in the sample")
    log("\n3. Evidence quotes (rule values)")
    for field, v in s["evidence"].items():
        if v["quote_not_in_jd"] or v["from_boilerplate"]:
            log(f"  {field:<34} {v['values']:>6} values | not in JD {v['quote_not_in_jd']:>4} | from boilerplate "
                f"{v['from_boilerplate']:>4} ({v['boilerplate_pct']}%)")
    log(f"  (fields not listed: every quote found, none from boilerplate)")
    t = s["title_vs_skills"]
    log(f"\n4. Title vs mandatory skills: {t['disagree']} of {t['jobs_with_both']} disagree ({t['disagree_pct']}%)")
    for k, n in sorted(t.get("kinds", {}).items(), key=lambda kv: -kv[1]):
        log(f"  {k}: {n}")
    for p in t["top_pairs"]:
        log(f"  {p}")
