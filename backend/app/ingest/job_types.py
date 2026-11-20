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


def backfill(db, batch: int = 2000, log=print) -> int:
    """Fill jobs.job_type for every stored job (also after the rules change)."""
    from sqlalchemy import select, update

    from app.models import Job

    done = 0
    last_id = 0
    while True:
        rows = db.execute(select(Job.id, Job.employment_type, Job.title, Job.description)
                          .where(Job.id > last_id).order_by(Job.id).limit(batch)).all()
        if not rows:
            break
        for jid, emp, title, desc in rows:
            db.execute(update(Job).where(Job.id == jid).values(job_type=classify(emp, title, desc)))
        db.commit()
        done += len(rows)
        last_id = rows[-1][0]
        log(f"  {done} jobs done")
    return done


def main() -> int:
    import argparse
    from collections import Counter

    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import Job

    parser = argparse.ArgumentParser(description="Job type per job (Full-time / Contract / ...).")
    parser.add_argument("--backfill", action="store_true", help="fill job_type for all stored jobs")
    args = parser.parse_args()
    with SessionLocal() as db:
        if args.backfill:
            n = backfill(db)
            print(f"Job type filled for {n} jobs.")
        counts = Counter(dict(db.execute(select(Job.job_type, func.count()).group_by(Job.job_type)).all()))
        for key, n in counts.most_common():
            print(f"  {LABELS.get(key, 'Not specified') if key else 'Not specified':<18} {n:>8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
