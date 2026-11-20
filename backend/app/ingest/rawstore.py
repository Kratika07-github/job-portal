"""
Raw API responses on disk: gzip-compressed, and only the last few days are kept.

  write_raw(folder, when, data)  -> path of the new .json.gz file
  cleanup_raw(folder, keep_days) -> deletes old files, compresses old plain .json files
"""

from __future__ import annotations

import gzip
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any


def write_raw(folder: Path, when: datetime, data: Any) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{when.strftime('%Y-%m-%d_%H%M%S')}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, default=str)
    return path


def read_raw(path: Path) -> Any:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(path.read_text(encoding="utf-8"))


def cleanup_raw(folder: Path, keep_days: int) -> tuple[int, int]:
    """Delete raw files older than keep_days; gzip any plain .json kept. Returns (deleted, compressed)."""
    if not folder.is_dir():
        return 0, 0
    cutoff = time.time() - keep_days * 86400 if keep_days > 0 else None
    deleted = compressed = 0
    for path in sorted(folder.iterdir()):
        if not path.is_file() or not (path.name.endswith(".json") or path.name.endswith(".json.gz")):
            continue
        if cutoff is not None and path.stat().st_mtime < cutoff:
            path.unlink()
            deleted += 1
            continue
        if path.suffix == ".json":
            target = path.with_name(path.name + ".gz")
            with path.open("rb") as src, gzip.open(target, "wb") as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
            mtime = path.stat().st_mtime
            path.unlink()
            os.utime(target, (mtime, mtime))  # keep the original age for the retention rule
            compressed += 1
    return deleted, compressed
