"""
Recompute salary fields for jobs already in the database, from their stored raw JSON.
No API calls.

  python -m app.ingest.backfill                    # update salary_min/max, currency, salary_period
  python -m app.ingest.backfill --show-salary-keys # list salary/period-like field names per source
"""

import sys
from collections import Counter

from sqlalchemy import select

from app.db import SessionLocal
from app.ingest.connectors import CONNECTORS
from app.models import Job

SALARY_FIELDS = ("salary_min", "salary_max", "currency", "salary_period")
HINTS = ("salary", "period", "pay", "compens", "wage", "rate")


def show_salary_keys() -> None:
    with SessionLocal() as db:
        counts: dict[str, Counter] = {}
        for source, raw in db.execute(select(Job.source, Job.raw)).all():
            if isinstance(raw, dict):
                c = counts.setdefault(source, Counter())
                c.update(k for k in raw if any(h in k.lower() for h in HINTS))
        for source, c in counts.items():
            print(f"{source}: " + (", ".join(f"{k} ({n})" for k, n in c.most_common()) or "no salary-like fields"))


def backfill() -> None:
    changed = 0
    with SessionLocal() as db:
        jobs = db.scalars(select(Job)).all()
        for job in jobs:
            if job.source not in CONNECTORS or not isinstance(job.raw, dict):
                continue
            normalise = CONNECTORS[job.source][1]
            row = normalise(job.raw)
            for f in SALARY_FIELDS:
                if getattr(job, f) != row.get(f):
                    setattr(job, f, row.get(f))
                    changed += 1
        db.commit()
        print(f"Checked {len(jobs)} jobs, updated {changed} salary values.")
        periods = Counter((j.source, j.salary_period) for j in jobs if j.salary_min or j.salary_max)
        print("Jobs with salary, by source and period:")
        for (source, period), n in sorted(periods.items(), key=lambda x: (x[0][0], str(x[0][1]))):
            print(f"  {source:<10} {period or 'not given':<10} {n}")


if __name__ == "__main__":
    if "--show-salary-keys" in sys.argv:
        show_salary_keys()
    else:
        backfill()
