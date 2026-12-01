"""
One job type per job, for the Jobs page filter: full_time | contract | contract_to_hire | part_time | internship,
or None (not specified). Sources write employment type in many ways ("FULL_TIME", "Permanent", "Temporary",
"Contract W2", nothing at all), so the type is read from the source's field first and, when that says nothing,
from the title and a few clear phrases in the description (W2 / C2C / 1099, "contract to hire", "duration: 6 months").

  python -m app.ingest.job_types --backfill        # fill jobs.job_type for jobs stored before it existed
"""

from __future__ import annotations

import re

LABELS = {
    "full_time": "Full-time",
    "contract": "Contract",
    "contract_to_hire": "Contract-to-hire",
    "part_time": "Part-time",
    "internship": "Internship",
}

_C2H = re.compile(r"(contract[\s-]*(to|2)[\s-]*(hire|perm)|\bc2h\b|\bcth\b|temp[\s-]*to[\s-]*(perm|hire)|right[\s-]*to[\s-]*hire)", re.I)
_INTERN = re.compile(r"(\bintern(ship)?s?\b|\bco-?op\b|\bwerkstudent|\bpraktikum|\bstagiaire\b|\bapprentice(ship)?\b|\btrainee\b)", re.I)
_PART = re.compile(r"\bpart[\s-]*time\b", re.I)
_CONTRACT_FIELD = re.compile(r"(contract|temporary|\btemp\b|freelance|fixed[\s-]*term|seasonal|consultant|\b1099\b|\bc2c\b|\bw-?2\b)", re.I)
_FULL_FIELD = re.compile(r"(full[\s_-]*time|permanent|\bperm\b|regular|\bfte\b|direct[\s-]*hire)", re.I)
_NOT_A_CONTRACT_JOB = r"(?!\s+(manager|management|specialist|administrator|analyst|negotiat|attorney|lawyer|counsel|compliance|officer|lead))"
_CONTRACT_TITLE = re.compile(r"(\bcontract" + _NOT_A_CONTRACT_JOB + r"\b|\bcontractor\b|\b(w-?2|c2c|1099)\b|\b\d{1,2}\+?\s*(months?|mos)\b)", re.I)
_CONTRACT_TEXT = re.compile(r"(\b(w-?2|c2c|corp[\s-]*to[\s-]*corp|1099)\b|\bcontract\s+(role|position|assignment|opportunity|duration|length|term)\b|"
                            r"\bduration\s*[:\-]?\s*\d{1,2}\+?\s*(months?|mos)\b|\b\d{1,2}\+?\s*(months?|mos)\s+contract\b|"
                            r"\blong[\s-]*term\s+contract\b)", re.I)
_FULL_TEXT = re.compile(r"(\bfull[\s-]*time\b|\bpermanent\s+(role|position)\b|\bdirect[\s-]*hire\b)", re.I)


def classify(employment_type: str | None, title: str | None, description: str | None) -> str | None:
    """The job type, or None when nothing says it."""
    field = (employment_type or "").replace("_", " ")
    title = title or ""
    text = (description or "")[:6000]  # the facts are near the top; long texts mention "contract" in other senses

    if _INTERN.search(field) or _INTERN.search(title):
        return "internship"
    if _C2H.search(field) or _C2H.search(title) or _C2H.search(text):
        return "contract_to_hire"
    if field:
        if _PART.search(field):
            return "part_time"
        if _CONTRACT_FIELD.search(field):
            return "contract"
        if _FULL_FIELD.search(field):
            return "full_time"
    if _PART.search(title):
        return "part_time"
    if _CONTRACT_TITLE.search(title) or _CONTRACT_TEXT.search(text):
        return "contract"
    if _FULL_TEXT.search(text):
        return "full_time"
    return None


def _each_job(fields: tuple, with_text: bool, batch: int):
    """Yield lists of job documents (id order), with `description` filled from job_texts when asked."""
    from app.mongo import jobsread
    from app.mongo.registry import mdb

    col = mdb()["jobs"]
    last_id = None
    while True:
        flt = {"_id": {"$gt": last_id}} if last_id is not None else {}
        rows = list(col.find(flt, {f: 1 for f in fields}).sort("_id", 1).limit(batch))
        if not rows:
            return
        if with_text:
            texts = jobsread.descriptions([r["_id"] for r in rows])
            for r in rows:
                r["description"] = texts.get(r["_id"])
        last_id = rows[-1]["_id"]
        yield rows


def _write(changes: dict) -> None:
    from pymongo import UpdateOne

    from app.mongo.registry import mdb

    if changes:
        mdb()["jobs"].bulk_write([UpdateOne({"_id": i}, {"$set": v}) for i, v in changes.items()], ordered=False)


def backfill(db=None, batch: int = 2000, log=print) -> int:
    """Fill jobs.job_type for every stored job (also after the rules change). Writes only changed values."""
    done = 0
    for rows in _each_job(("employment_type", "title", "job_type"), True, batch):
        changes = {}
        for r in rows:
            value = classify(r.get("employment_type"), r.get("title"), r.get("description"))
            if value != r.get("job_type"):
                changes[r["_id"]] = {"job_type": value}
        _write(changes)
        done += len(rows)
        log(f"  {done} jobs done")
    return done


def main() -> int:
    import argparse

    from app.mongo.registry import mdb

    parser = argparse.ArgumentParser(description="Job type per job (Full-time / Contract / ...).")
    parser.add_argument("--backfill", action="store_true", help="fill job_type for all stored jobs")
    args = parser.parse_args()
    if args.backfill:
        n = backfill()
        print(f"Job type filled for {n} jobs.")
    counts = {r["_id"]: r["n"] for r in mdb()["jobs"].aggregate([{"$group": {"_id": "$job_type", "n": {"$sum": 1}}}])}
    for key, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {LABELS.get(key, 'Not specified') if key else 'Not specified':<18} {n:>8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
