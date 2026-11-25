"""
Golden dataset for Agent 2: a CSV the sales expert fills in, and an accuracy report from the filled CSV.
Files only: export reads jobs (read-only) and writes a CSV; eval reads the CSV. Nothing is written to the database.

    python -m app.intel.cli golden-export --out golden.csv            # ~150 jobs: tech, non-tech, duplicate groups
    python -m app.intel.cli golden-eval golden_filled.csv             # accuracy per field + dedup, target >= 95%

How the expert fills it (one row per job; leave a gold_ cell empty when unsure, that row is then skipped for that field):
    gold_role_family   one of ROLE_FAMILIES below (or "non_tech")
    gold_is_tech       yes / no
    gold_engagement    permanent / contract / contract_to_hire / freelance / part_time / internship / unknown
    gold_work_model    remote / hybrid / onsite / unknown
    gold_restrictions  keys separated by ";" (e.g. "us_citizenship;no_c2c"), or "none" when the JD has none
    gold_group         the same short label (A, B, ...) on rows that are the same real opening; empty = its own opening
The pred_ columns show what the rules said; copy them into gold_ when they are right.
"""

from __future__ import annotations

import csv
import random
from collections import defaultdict
from itertools import combinations

from app.intel import dedup
from app.intel.clean import clean_text
from app.intel.rules import RESTRICTIONS, TECH_FAMILIES, JobInput, extract, role_family

ROLE_FAMILIES = sorted(TECH_FAMILIES | {"business_analysis", "project_delivery", "product_design", "non_tech"})
ENGAGEMENTS = ["permanent", "contract", "contract_to_hire", "freelance", "part_time", "internship", "unknown"]
WORK_MODELS = ["remote", "hybrid", "onsite", "unknown"]
TARGET = 0.95

COLUMNS = [
    "job_id", "source", "company", "title", "jd_excerpt", "sample_reason",
    "pred_role_family", "pred_is_tech", "pred_engagement", "pred_work_model", "pred_restrictions", "pred_cluster_key",
    "gold_role_family", "gold_is_tech", "gold_engagement", "gold_work_model", "gold_restrictions", "gold_group", "notes",
]


# ---------------------------------------------------------------- sampling (pure)

def choose_sample(rows: list[dict], keys: dict[int, str | None], n_tech: int = 100, n_other: int = 25,
                  n_dup_groups: int = 10, seed: int = 7) -> list[tuple[dict, str]]:
    """
    rows: {"id", "company", "title", ...}. keys: dedup cluster_key per id (over all rows).
    Returns [(row, reason)]: n_dup_groups groups of 2-4 postings that the rules think are one opening (all members),
    then n_tech tech titles and n_other non-tech / unknown titles, one per company where possible.
    """
    rnd = random.Random(seed)
    by_id = {r["id"]: r for r in rows}
    picked: dict[int, str] = {}

    groups: dict[str, list[int]] = defaultdict(list)
    for jid, key in keys.items():
        if key is not None and jid in by_id:
            groups[key].append(jid)
    multi = [ids for ids in groups.values() if 2 <= len(ids) <= 4]
    rnd.shuffle(multi)
    for ids in multi[:n_dup_groups]:
        for jid in ids:
            picked[jid] = "duplicate group"

    pool = [r for r in rows if r["id"] not in picked]
    rnd.shuffle(pool)
    tech, other, seen_companies = [], [], set()
    for r in pool:  # first pass: one job per company, for variety
        comp = dedup.normalize_company(r.get("company"))
        if comp in seen_companies:
            continue
        fam, _ = role_family(r.get("title") or "", [])
        if fam in TECH_FAMILIES and len(tech) < n_tech:
            tech.append(r)
            seen_companies.add(comp)
        elif fam not in TECH_FAMILIES and len(other) < n_other:
            other.append(r)
            seen_companies.add(comp)
    for r in pool:  # second pass: fill up if there were too few companies
        if len(tech) >= n_tech and len(other) >= n_other:
            break
        if r in tech or r in other:
            continue
        fam, _ = role_family(r.get("title") or "", [])
        if fam in TECH_FAMILIES and len(tech) < n_tech:
            tech.append(r)
        elif fam not in TECH_FAMILIES and len(other) < n_other:
            other.append(r)
    for r in tech:
        picked[r["id"]] = "tech"
    for r in other:
        picked[r["id"]] = "non-tech / unknown"
    return [(by_id[jid], reason) for jid, reason in picked.items()]


def excerpt(description: str | None, obj: dict, limit: int = 700) -> str:
    """Start of the cleaned JD plus every line the rules quoted as a restriction, so the expert sees the evidence."""
    text = clean_text(description)
    out = text[:limit].replace("\n", " | ")
    quotes = [v["evidence"] for v in obj.get("restrictions", {}).values() if v.get("evidence")]
    extra = [q for q in dict.fromkeys(quotes) if q and q not in out]
    if extra:
        out += " || RESTRICTION LINES: " + " | ".join(extra)
    return out


def to_csv_row(row: dict, reason: str, key: str | None) -> dict:
    obj = extract(JobInput(**{k: row.get(k) for k in JobInput.__dataclass_fields__}))
    return {
        "job_id": row["id"], "source": row.get("source"), "company": row.get("company"), "title": row.get("title"),
        "jd_excerpt": excerpt(row.get("description"), obj), "sample_reason": reason,
        "pred_role_family": obj["role_family"]["value"] or "",
        "pred_is_tech": "" if obj["is_tech"] is None else ("yes" if obj["is_tech"] else "no"),
        "pred_engagement": obj["engagement"]["value"] or "unknown",
        "pred_work_model": obj["work_model"]["value"] or "unknown",
        "pred_restrictions": ";".join(sorted(obj["restrictions"])) or "none",
        "pred_cluster_key": key or "",
        "gold_role_family": "", "gold_is_tech": "", "gold_engagement": "", "gold_work_model": "",
        "gold_restrictions": "", "gold_group": "", "notes": "",
    }


def write_csv(path: str, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel opens it correctly
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in sorted(rows, key=lambda r: (r["sample_reason"] != "duplicate group", r["pred_cluster_key"], r["job_id"])):
            w.writerow(r)


def export(db, out: str, n_tech: int = 100, n_other: int = 25, n_dup_groups: int = 10, seed: int = 7, log=print) -> int:
    """Read jobs (read-only), choose the sample, write the CSV. Returns the number of rows written."""
    from sqlalchemy import select

    from app.models import Job

    from sqlalchemy import inspect

    base = [Job.id, Job.company, Job.title, Job.location_raw, Job.country]
    if inspect(db.get_bind()).has_table("job_intel"):  # skills, JD fingerprint, multi-location from job_intel where built
        from app.intel.store import JobIntel
        q = select(*base, JobIntel.mandatory_skills, JobIntel.data["text_simhash"].as_string(),
                   JobIntel.data["multi_location"]["value"].as_boolean()).outerjoin(JobIntel, JobIntel.job_id == Job.id)
    else:
        q = select(*base)
    light = []
    for r in db.execute(q):
        extra = list(r[5:]) + [None, None, None]
        light.append({"id": r[0], "company": r[1], "title": r[2], "location_raw": r[3], "country": r[4],
                      "skills": tuple(extra[0] or ()), "text_simhash": extra[1], "multi_location": bool(extra[2])})
    keys = dedup.cluster([dedup.Item(r["id"], r["company"], r["title"], skills=r["skills"], location_raw=r["location_raw"],
                                     country=r["country"], text_simhash=r["text_simhash"], multi_location=r["multi_location"])
                          for r in light])
    chosen = choose_sample(light, keys, n_tech, n_other, n_dup_groups, seed)
    ids = [r["id"] for r, _ in chosen]
    reasons = {r["id"]: reason for r, reason in chosen}
    fields = [Job.id, Job.source] + [getattr(Job, f) for f in JobInput.__dataclass_fields__]
    full = []
    for i in range(0, len(ids), 500):
        for rec in db.execute(select(*fields).where(Job.id.in_(ids[i:i + 500]))):
            full.append(dict(rec._mapping))
    rows = [to_csv_row(r, reasons[r["id"]], keys.get(r["id"])) for r in full]
    write_csv(out, rows)
    log(f"[golden] wrote {len(rows)} rows to {out}: "
        f"{sum(1 for r in rows if r['sample_reason'] == 'duplicate group')} in duplicate groups, "
        f"{sum(1 for r in rows if r['sample_reason'] == 'tech')} tech, "
        f"{sum(1 for r in rows if r['sample_reason'] == 'non-tech / unknown')} non-tech / unknown")
    return len(rows)


# ---------------------------------------------------------------- evaluation (pure, file only)

def _norm(v: str | None) -> str:
    return (v or "").strip().lower()


def _restrictions(v: str) -> set[str]:
    v = _norm(v)
    return set() if v in ("", "none", "-") else {x.strip() for x in v.replace(",", ";").split(";") if x.strip()}


def evaluate(rows: list[dict]) -> dict:
    """
    Accuracy per field over the rows whose gold cell is filled; restrictions also per key (precision / recall);
    dedup as pairwise accuracy over every pair of rows of the same company (same opening or not).
    """
    report: dict = {"fields": {}, "restriction_keys": {}, "dedup": {}, "mismatches": []}
    for field in ("role_family", "is_tech", "engagement", "work_model"):
        n = ok = 0
        for r in rows:
            gold = _norm(r.get(f"gold_{field}"))
            if not gold:
                continue
            pred = _norm(r.get(f"pred_{field}")) or ("unknown" if field in ("engagement", "work_model") else "")
            n += 1
            if pred == gold:
                ok += 1
            else:
                report["mismatches"].append({"job_id": r.get("job_id"), "field": field, "pred": pred, "gold": gold, "title": r.get("title")})
        report["fields"][field] = {"n": n, "correct": ok, "accuracy": ok / n if n else None}

    n = ok = 0
    per_key: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for r in rows:
        if not _norm(r.get("gold_restrictions")):
            continue
        gold, pred = _restrictions(r["gold_restrictions"]), _restrictions(r.get("pred_restrictions", ""))
        n += 1
        if gold == pred:
            ok += 1
        else:
            report["mismatches"].append({"job_id": r.get("job_id"), "field": "restrictions", "pred": ";".join(sorted(pred)) or "none",
                                         "gold": ";".join(sorted(gold)) or "none", "title": r.get("title")})
        for k in gold | pred:
            if k in gold and k in pred:
                per_key[k]["tp"] += 1
            elif k in pred:
                per_key[k]["fp"] += 1
            else:
                per_key[k]["fn"] += 1
    report["fields"]["restrictions (exact set)"] = {"n": n, "correct": ok, "accuracy": ok / n if n else None}
    for k, c in sorted(per_key.items()):
        p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else None
        rc = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else None
        report["restriction_keys"][k] = {**c, "precision": p, "recall": rc}

    # dedup: every pair inside one company; gold "same" = same non-empty gold_group
    by_company: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_company[dedup.normalize_company(r.get("company"))].append(r)
    tp = fp = fn = tn = 0
    for comp, rs in by_company.items():
        if not comp:
            continue
        for a, b in combinations(rs, 2):
            ga, gb = _norm(a.get("gold_group")), _norm(b.get("gold_group"))
            gold_same = bool(ga) and ga == gb
            pred_same = bool(a.get("pred_cluster_key")) and a.get("pred_cluster_key") == b.get("pred_cluster_key")
            if gold_same and pred_same:
                tp += 1
            elif pred_same:
                fp += 1
                report["mismatches"].append({"job_id": f"{a.get('job_id')}+{b.get('job_id')}", "field": "dedup",
                                             "pred": "same opening", "gold": "different", "title": f"{a.get('title')} / {b.get('title')}"})
            elif gold_same:
                fn += 1
                report["mismatches"].append({"job_id": f"{a.get('job_id')}+{b.get('job_id')}", "field": "dedup",
                                             "pred": "different", "gold": "same opening", "title": f"{a.get('title')} / {b.get('title')}"})
            else:
                tn += 1
    pairs = tp + fp + fn + tn
    report["dedup"] = {
        "pairs": pairs, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "accuracy": (tp + tn) / pairs if pairs else None,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }
    return report


def read_csv(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def print_report(report: dict, out=print) -> None:
    def pct(x):
        return "  n/a " if x is None else f"{x * 100:5.1f}%"

    def flag(x):
        return "" if x is None else ("  OK" if x >= TARGET else f"  below {TARGET:.0%}")

    out("Field accuracy (rows with a gold value):")
    for name, f in report["fields"].items():
        out(f"  {name:<26} {pct(f['accuracy'])}  ({f['correct']}/{f['n']}){flag(f['accuracy'])}")
    if report["restriction_keys"]:
        out("\nRestriction keys (Agent 03 reads these):")
        for k, c in report["restriction_keys"].items():
            out(f"  {k:<24} precision {pct(c['precision'])}  recall {pct(c['recall'])}  (tp {c['tp']}, fp {c['fp']}, fn {c['fn']})")
    d = report["dedup"]
    out(f"\nDedup (pairs within one company): accuracy {pct(d['accuracy'])}{flag(d['accuracy'])}  "
        f"precision {pct(d['precision'])}  recall {pct(d['recall'])}  "
        f"(same/same {d['tp']}, merged wrongly {d['fp']}, missed {d['fn']}, apart/apart {d['tn']})")
    out(f"\n{len(report['mismatches'])} mismatches")


def write_mismatches(path: str, report: dict) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["job_id", "field", "pred", "gold", "title"])
        w.writeheader()
        w.writerows(report["mismatches"])


# ---------------------------------------------------------------- unknown titles (read-only report)

def unknown_titles(db, out: str, limit: int = 300, log=print) -> int:
    """
    Titles whose job_intel.role_family is still unknown, most frequent first, with one example job and its top skills.
    Reads job_intel + jobs, writes only the CSV. Used to grow the role-family rules from real data.
    """
    from sqlalchemy import func, select

    from app.intel.store import JobIntel
    from app.models import Job

    q = (select(Job.title, func.count().label("n"), func.min(Job.id).label("example_job_id"),
                func.min(Job.company).label("example_company"))
         .join(JobIntel, JobIntel.job_id == Job.id)
         .where(JobIntel.role_family.is_(None))
         .group_by(Job.title).order_by(func.count().desc()).limit(limit))
    rows = [dict(r._mapping) for r in db.execute(q)]
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["title", "n", "example_job_id", "example_company", "suggested_family"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "suggested_family": ""})
    total = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.role_family.is_(None)))
    log(f"[golden] {total} jobs with unknown role_family; top {len(rows)} titles written to {out}")
    return len(rows)
