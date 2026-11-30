"""
Archive old jobs to Amazon S3 before the cleanup deletes them from MongoDB.

  s3://<AWS_S3_BUCKET_NAME>/jobs/2026-11-29/part-2026-12-03-081502.jsonl.gz

- Folder = the job's posting day (posted_at, UTC); a job without a posting date uses the day we first saw it.
  The jobs of one day are deleted over several cleanup runs, so a folder can hold a few files; the file name is the
  archive time, so a file is never overwritten.
- One line per job (JSON): {"job": ..., "description": ..., "intel": ..., "assessment": ..., "archived_at": ...}.
  Intel and assessment are unpacked (readable JSON), not the compressed MongoDB form.
- A job is deleted only after its day's file is uploaded and S3 reports the same size. If an upload fails, those
  jobs stay in MongoDB and the next cleanup tries again (Sources page health shows the failure).
- Every run is logged in `archive_runs` (history collection, a few hundred bytes per run).
"""

from __future__ import annotations

import gzip
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

CHUNK = 2000  # jobs read from MongoDB at a time


def _s():
    from app.config import get_settings

    return get_settings()


def configured() -> str | None:
    """None when S3 can be used, else what is missing (names only, never values)."""
    s = _s()
    missing = [name for name, value in (("AWS_REGION", s.aws_region), ("AWS_ACCESS_KEY_ID", s.aws_access_key_id),
                                        ("AWS_SECRET_ACCESS_KEY", s.aws_secret_access_key),
                                        ("AWS_S3_BUCKET_NAME", s.aws_s3_bucket_name)) if not value]
    return ", ".join(missing) + " not set in .env" if missing else None


_client_cache = None


def client():
    """boto3 S3 client from the settings (keys never printed)."""
    global _client_cache
    if _client_cache is None:
        import boto3
        from botocore.config import Config

        s = _s()
        _client_cache = boto3.client(
            "s3", region_name=s.aws_region, aws_access_key_id=s.aws_access_key_id,
            aws_secret_access_key=s.aws_secret_access_key,
            config=Config(retries={"max_attempts": 5, "mode": "standard"}, connect_timeout=20, read_timeout=120))
    return _client_cache


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def day_of(job: dict) -> str:
    """Folder day: posting day, else first-seen day (UTC)."""
    at = _aware(job.get("posted_at")) or _aware(job.get("first_seen_at"))
    return at.astimezone(timezone.utc).strftime("%Y-%m-%d") if isinstance(at, datetime) else "unknown-date"


def _plain(v):
    """Values JSON can hold: dates as ISO text, bytes dropped (only the packed fields are bytes)."""
    if isinstance(v, datetime):
        return _aware(v).isoformat()
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items() if not isinstance(x, (bytes, bytearray))}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def _unpacked(doc: dict | None) -> dict | None:
    """job_intel / job_assessments document with data_z unpacked into data."""
    from app.mongo import codec

    if doc is None:
        return None
    out = {k: v for k, v in doc.items() if k not in ("_id", "data_z")}
    if doc.get("data_z") is not None:
        out["data"] = codec.unpack_json(doc["data_z"])
    return _plain(out)


def records(ids: list[int], now: datetime):
    """(day, job id, record) for these job ids, read in chunks: job + description + intel + assessment."""
    from app.mongo import jobsread
    from app.mongo.client import main_db

    db = main_db()
    for i in range(0, len(ids), CHUNK):
        chunk = ids[i:i + CHUNK]
        jobs = {d["_id"]: d for d in db["jobs"].find({"_id": {"$in": chunk}})}
        texts = jobsread.descriptions(chunk)
        intel = {d["_id"]: d for d in db["job_intel"].find({"_id": {"$in": chunk}})}
        assessed = {d["_id"]: d for d in db["job_assessments"].find({"_id": {"$in": chunk}})}
        for jid in chunk:
            job = jobs.get(jid)
            if job is None:  # deleted meanwhile
                continue
            yield day_of(job), jid, {
                "job": _plain({"id": jid, **{k: v for k, v in job.items() if k != "_id"}}),
                "description": texts.get(jid),
                "intel": _unpacked(intel.get(jid)),
                "assessment": _unpacked(assessed.get(jid)),
                "archived_at": now.isoformat(),
            }


def _log_run(entry: dict) -> None:
    from app.mongo import ids, router
    from app.mongo.client import main_db

    rid = ids.next_id(main_db(), "archive_runs")
    router.collection_for_write("archive_runs").insert_one({"_id": rid, "id": rid, **entry})


def archive_and_delete(keep_days: int, now: datetime | None = None, log=print, dry_run: bool = False) -> dict:
    """Upload jobs older than keep_days to S3 (one file per posting day), then delete the uploaded ones."""
    from app.mongo import radar
    from app.mongo.client import main_db

    now = now or datetime.now(timezone.utc)
    counts = {"old": 0, "archived": 0, "deleted": 0, "files": 0, "bytes": 0, "failed_days": 0}
    if keep_days <= 0:
        return counts
    cutoff = now - timedelta(days=keep_days)
    old = [d["_id"] for d in main_db()["jobs"].find(radar._too_old(cutoff), {"_id": 1})]
    counts["old"] = len(old)
    if not old:
        return counts
    problem = configured()
    if problem:
        log(f"[archive] {problem}: {len(old)} old jobs NOT deleted (set the AWS values, or JOBS_ARCHIVE=off)")
        if not dry_run:
            _log_run({"at": now, "ok": False, "jobs": 0, "files": [], "error": problem})
        return counts

    s = _s()
    stamp = now.strftime("%Y-%m-%d-%H%M%S")
    with tempfile.TemporaryDirectory(prefix="jobs-archive-") as tmp:
        files: dict[str, tuple] = {}  # day -> (gzip handle, path, [ids])
        try:
            for day, jid, rec in records(old, now):
                if day not in files:
                    path = os.path.join(tmp, f"{day}.jsonl.gz")
                    files[day] = (gzip.open(path, "wt", encoding="utf-8"), path, [])
                fh, _, day_ids = files[day]
                fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                day_ids.append(jid)
        finally:
            for fh, _, _ in files.values():
                fh.close()

        if dry_run:
            for day in sorted(files):
                _, path, day_ids = files[day]
                log(f"[archive] dry run: {day}: {len(day_ids)} jobs, {os.path.getsize(path) / 1024:.0f} KB gzip")
            counts.update(archived=sum(len(f[2]) for f in files.values()), files=len(files),
                          bytes=sum(os.path.getsize(f[1]) for f in files.values()))
            return counts

        done_ids, keys, errors = [], [], []
        for day in sorted(files):
            _, path, day_ids = files[day]
            key = f"{s.archive_prefix.strip('/')}/{day}/part-{stamp}.jsonl.gz"
            size = os.path.getsize(path)
            try:
                client().upload_file(path, s.aws_s3_bucket_name, key, ExtraArgs={
                    "ContentType": "application/gzip", "Metadata": {"jobs": str(len(day_ids))}})
                remote = client().head_object(Bucket=s.aws_s3_bucket_name, Key=key)["ContentLength"]
                if remote != size:
                    raise RuntimeError(f"size check failed ({remote} != {size} bytes)")
            except Exception as exc:  # this day's jobs stay in MongoDB; next cleanup tries again
                counts["failed_days"] += 1
                errors.append(f"{day}: {type(exc).__name__}: {str(exc)[:200]}")
                continue
            done_ids += day_ids
            keys.append(key)
            counts["files"] += 1
            counts["bytes"] += size
        counts["archived"] = len(done_ids)

    if done_ids:
        counts["deleted"] = radar.delete_jobs(done_ids)
    _log_run({"at": now, "ok": not errors, "jobs": counts["archived"], "deleted": counts["deleted"],
              "files": keys, "bytes": counts["bytes"], "error": "; ".join(errors)[:1000] or None})
    log(f"[archive] {counts['archived']} jobs -> S3 in {counts['files']} file(s) "
        f"({counts['bytes'] / 1024:.0f} KB), {counts['deleted']} deleted from MongoDB"
        + (f"; {counts['failed_days']} day(s) failed, kept for the next run: {errors[0]}" if errors else ""))
    return counts


def last_runs(n: int = 5) -> list[dict]:
    from app.mongo import router

    rows = []
    for col in router.collections_for_read("archive_runs"):
        rows += list(col.find().sort("at", -1).limit(n))
    return sorted(rows, key=lambda r: _aware(r["at"]), reverse=True)[:n]


def health() -> dict | None:
    """A problem for the Sources page health list, or None when the archive is fine (or switched off)."""
    if _s().jobs_archive != "s3":
        return None
    problem = configured()
    if problem:
        return {"level": "critical", "message": f"{problem}: old jobs are not deleted until S3 works", "since": None}
    runs = last_runs(20)
    failing = []
    for r in runs:  # newest first: failures since the last good run
        if r.get("ok"):
            break
        failing.append(r)
    if failing:
        return {"level": "warning", "since": _aware(failing[-1]["at"]),
                "message": f"S3 archive failed {len(failing)} time(s) in a row (old jobs kept in MongoDB): "
                           f"{failing[0].get('error') or 'unknown error'}"}
    return None
