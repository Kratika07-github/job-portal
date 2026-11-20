"""
Read company board lists (seed lists) from data/seeds/.

Supported files:
  <provider>_companies.json   a JSON list of board slugs, e.g. ["stripe", "figma"]   (Riley-Dorrington list)
                              provider = greenhouse | lever | ashby; other ATS files are ignored
  datakit_boards.json         a JSON list of {"company", "ats", "slug", "board_ok", ...}  (datakit457 list)

No database or network code here, so it can be tested on its own.
"""

from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from app.ats.providers import PROVIDERS

_SLUG_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")


@dataclass
class SeedBoard:
    provider: str
    slug: str
    company: str | None  # company name when the list has one
    list_name: str  # which seed list it came from


def slug_key(provider: str, slug: str) -> tuple[str, str]:
    """Greenhouse and Ashby slugs are case-insensitive; Lever slugs are case-sensitive."""
    return (provider, slug if provider == "lever" else slug.lower())


def company_from_slug(slug: str) -> str:
    words = [w for w in re.split(r"[-_.]+", slug) if w]
    return " ".join(w[:1].upper() + w[1:] for w in words) or slug


def _clean_slug(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().strip("/")
    return value if _SLUG_OK.match(value) else None


def read_seed_dir(folder: Path, log=print) -> list[SeedBoard]:
    """All boards from the seed files, de-duplicated. Lists with company names win over slug-only lists."""
    if not folder.is_dir():
        raise FileNotFoundError(f"Seed folder not found: {folder}")

    found: dict[tuple[str, str], SeedBoard] = {}
    files = sorted(folder.glob("*.json"))
    # datakit first: it carries company names, so it wins when both lists have a board
    files.sort(key=lambda f: 0 if f.name.startswith("datakit") else 1)

    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log(f"  skipped {path.name}: {exc}")
            continue
        if not isinstance(data, list):
            log(f"  skipped {path.name}: not a JSON list")
            continue

        added = 0
        if path.name.startswith("datakit"):
            for item in data:
                if not isinstance(item, dict) or item.get("board_ok") is False:
                    continue
                provider = str(item.get("ats") or "").strip().lower()
                slug = _clean_slug(item.get("slug"))
                if provider not in PROVIDERS or not slug:
                    continue
                key = slug_key(provider, slug)
                if key not in found:
                    company = str(item.get("company") or "").strip() or None
                    found[key] = SeedBoard(provider, key[1], company, "datakit")
                    added += 1
        else:
            provider = path.name.split("_", 1)[0].lower()
            if provider not in PROVIDERS or not path.name.endswith("_companies.json"):
                log(f"  ignored {path.name} (not a Greenhouse/Lever/Ashby list)")
                continue
            for item in data:
                slug = _clean_slug(item if isinstance(item, str) else (item or {}).get("slug") if isinstance(item, dict) else None)
                if not slug:
                    continue
                key = slug_key(provider, slug)
                if key not in found:
                    found[key] = SeedBoard(provider, key[1], None, "riley")
                    added += 1
        log(f"  {path.name}: {added} new boards")
    return list(found.values())


def interleave(boards: list[SeedBoard]) -> list[SeedBoard]:
    """Mix providers (gh, lever, ashby, gh, ...) so parallel requests are spread over the three APIs."""
    queues = {p: deque(b for b in boards if b.provider == p) for p in PROVIDERS}
    out: list[SeedBoard] = []
    while any(queues.values()):
        for p in PROVIDERS:
            if queues[p]:
                out.append(queues[p].popleft())
    return out
