"""
E-mail addresses a job post gives for applying ("send your resume / CV to jobs@acme.com"), shown as "Apply by email"
buttons next to Apply. Stored in jobs.apply_emails on every fetch (service._upsert_jobs) for the Jobs page filter;
jobs stored before that are filled once with:

    python -m app.ingest.apply_email backfill --dry-run
    python -m app.ingest.apply_email backfill

Kept: addresses next to apply words (apply, resume, CV, send, submit, email us ...), or the source's own mailto: apply
link. Skipped: noreply / privacy / accommodation / EEO / fraud / spam addresses, image file names, example domains,
and addresses in sentences about accommodation, privacy, fraud or scam warnings ("we will only contact you from ...").
The extraction has no database code, so it is tested on its own (tests/test_apply_email.py).
"""

from __future__ import annotations

import re

MAX_EMAILS = 10

EMAIL = re.compile(r"(?<![\w.%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24})(?![\w-])")
SKIP_LOCAL = re.compile(
    r"^(?:no-?reply|do-?not-?reply|donotreply|privacy|gdpr|dpo|data-?protection|accommodations?|accessibility|ada|"
    r"eeo|eoe|fraud|abuse|security|unsubscribe|webmaster|postmaster|legal|compliance|ethics|whistle\w*|disability|"
    r"reasonable[._-]?accommodations?|accommodation[._-]?requests?|talent[._-]?accommodations?|example|test|"
    r"your[._-]?(?:name|email)|report[._-]?(?:a[._-]?)?(?:spam|scam|fraud|abuse)|spam|scam|phishing)$", re.I)
SKIP_DOMAIN = re.compile(r"(?:^|\.)(?:example\.(?:com|org|net)|email\.com|domain\.com|company\.com|sentry\.io|"
                         r"wixpress\.com)$", re.I)
FILE_TLD = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|bmp|ico|pdf|docx?)$", re.I)
APPLY_WORDS = re.compile(
    r"\b(?:apply|applying|application|applications|resume|résumé|resumé|cv|c\.v\.|curriculum|send|submit|forward|"
    r"e-?mail (?:us|me|your)|email to|write to|reach out|interested|portfolio|cover letter|bewerb\w*|"
    r"candidatura|postul\w*)\b", re.I)
# the address is not for applications even when "apply" / "applicants" is near
NOT_APPLY = re.compile(
    r"accommodat|disabilit|privacy|personal (?:data|information)|fraud|scam|spam|phishing|impersonat|"
    r"never (?:ask|request|charge)|only (?:contact|reach out|communicate|email)|official (?:e-?mail|domain|channel)|"
    r"legitimate|verify (?:the|that|any)|equal (?:employment )?opportunit|\beeo\b|reasonable adjust|unsubscribe",
    re.I)


def _ok(addr: str) -> bool:
    local, _, domain = addr.partition("@")
    return not (SKIP_LOCAL.match(local) or SKIP_DOMAIN.search(domain) or FILE_TLD.search(addr))


def apply_emails(description: str | None, apply_url: str | None = None) -> list[str]:
    """Apply addresses from a job post: lower-case, unique, in order of appearance (at most MAX_EMAILS)."""
    out: list[str] = []
    if apply_url and apply_url.strip().lower().startswith("mailto:"):
        addr = apply_url.strip()[7:].split("?")[0].strip().lower()
        if EMAIL.fullmatch(addr) and _ok(addr):
            out.append(addr)
    text = description or ""
    for m in EMAIL.finditer(text):
        addr = m.group(1).strip(".").lower()
        if addr in out or not _ok(addr):
            continue
        window = text[max(0, m.start() - 160): m.end() + 60]
        if APPLY_WORDS.search(window) and not NOT_APPLY.search(window):
            out.append(addr)
        if len(out) >= MAX_EMAILS:
            break
    return out


def apply_emails_text(description: str | None, apply_url: str | None = None) -> str | None:
    """The stored form (jobs.apply_emails): "a@x.com, b@y.com", or None when the post gives none."""
    found = apply_emails(description, apply_url)
    return ", ".join(found)[:2000] if found else None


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


def backfill(dry_run: bool = False, batch: int = 1000, log=print) -> dict:
    """Fill / correct jobs.apply_emails for every stored job. Writes only rows whose value changes."""
    import time

    started = time.perf_counter()
    counts = {"jobs": 0, "with_email": 0, "changed": 0}
    for rows in _each_job(("apply_url", "apply_emails"), True, batch):
        changes = {}
        for r in rows:
            value = apply_emails_text(r.get("description"), r.get("apply_url"))
            counts["jobs"] += 1
            counts["with_email"] += value is not None
            if value != r.get("apply_emails"):
                changes[r["_id"]] = {"apply_emails": value}
        counts["changed"] += len(changes)
        if not dry_run:
            _write(changes)
        if counts["jobs"] % 10000 < batch:
            log(f"[apply-email] {counts['jobs']} jobs, {counts['with_email']} with an apply email, "
                f"{counts['changed']} to update" + (" (dry run)" if dry_run else ""))
    counts["seconds"] = round(time.perf_counter() - started, 1)
    log(f"[apply-email] done: {counts}" + (" (dry run, nothing written)" if dry_run else ""))
    return counts


if __name__ == "__main__":
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="python -m app.ingest.apply_email")
    sub = ap.add_subparsers(dest="cmd", required=True)
    bf = sub.add_parser("backfill", help="fill jobs.apply_emails for jobs stored before the column existed")
    bf.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    backfill(dry_run=args.dry_run)
    sys.exit(0)
