"""
Read Ziventra's target-company lists from data/targets/.

  *.json  a JSON list of {"name", "ext_id", "company_type", "industry", "priority", "website", ...}
  *.xlsx  a workbook with a "Companies" sheet, in either format (needs: pip install openpyxl):
          - Ziventra US Company Intelligence ("ID", "Company", "Website", "Career URL", ...)
          - the Ziventra target master export ("company", "domain", "website", "careers_page", "type", ...);
            a file with "master" in its name is read first, so its websites win

Companies named in several lists are merged into one (matched on their normalised name).
No database code here, so it can be tested on its own.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.ats.slugs import normalize_name

FIELDS = ("ext_id", "name", "company_type", "industry", "priority", "website", "career_url",
          "tech_domains", "groups", "expertise")
_XLSX_COLUMNS = {
    "ID": "ext_id", "Company": "name", "Company Type": "company_type", "Industry": "industry",
    "Priority": "priority", "Website": "website", "Career URL": "career_url",
    "Technology Domains": "tech_domains", "Famous Groups": "groups",
}


def name_key(name: str) -> str:
    return normalize_name(name)[:200]


def _clean(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# the target master export (lower-case headers)
_MASTER_COLUMNS = {
    "sheet_id": "ext_id", "company": "name", "industry": "industry", "priority": "priority", "website": "website",
    "careers_page": "career_url", "tech": "tech_domains", "famous_groups": "groups", "expertise": "expertise",
}
_MASTER_TYPES = {"end client": "End Client / Product", "staffing vendor": "Staffing Prime",
                 "systems integrator": "Systems Integrator", "msp / vms": "MSP / VMS"}


def _master_row(header: list[str], row) -> dict:
    raw = dict(zip(header, row))
    item = {field: raw.get(col) for col, field in _MASTER_COLUMNS.items()}
    if not _clean(item.get("website")) and _clean(raw.get("domain")):
        item["website"] = f"https://{_clean(raw['domain'])}"
    kind = _clean(raw.get("company_type")) or _MASTER_TYPES.get((_clean(raw.get("type")) or "").lower(), _clean(raw.get("type")))
    item["company_type"] = kind
    return item


def _read_xlsx(path: Path, log) -> list[dict]:
    try:
        import openpyxl
    except ImportError:
        log(f"  skipped {path.name}: install openpyxl to read Excel files (pip install openpyxl)")
        return []
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if "Companies" not in wb.sheetnames:
        log(f"  skipped {path.name}: no 'Companies' sheet")
        return []
    rows = wb["Companies"].iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows, [])]
    master = "company" in header and "website" in header  # the lower-case master export
    out = []
    for row in rows:
        item = _master_row(header, row) if master else {_XLSX_COLUMNS[h]: v for h, v in zip(header, row) if h in _XLSX_COLUMNS}
        if _clean(item.get("name")):
            item["list_name"] = path.stem
            out.append(item)
    return out


def _file_order(path: Path) -> tuple[int, str]:
    # The target master goes first, then the company-intelligence list: they have websites and career URLs.
    name = path.name.lower()
    return (0 if "master" in name else 1 if "intelligence" in name else 2, path.name)


def read_targets_dir(folder: Path, log=print) -> list[dict]:
    if not folder.is_dir():
        raise FileNotFoundError(f"Target folder not found: {folder}")
    merged: dict[str, dict] = {}
    for path in sorted([*folder.glob("*.json"), *folder.glob("*.xlsx")], key=_file_order):
        if path.suffix == ".xlsx":
            items = _read_xlsx(path, log)
        else:
            try:
                items = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log(f"  skipped {path.name}: {exc}")
                continue
            if not isinstance(items, list):
                log(f"  skipped {path.name}: not a JSON list")
                continue
        added = 0
        for item in items:
            if not isinstance(item, dict) or not _clean(item.get("name")):
                continue
            key = name_key(str(item["name"]))
            if not key:
                continue
            list_name = _clean(item.get("list_name")) or path.stem
            if key not in merged:
                merged[key] = {"name_key": key, **{f: _clean(item.get(f)) for f in FIELDS}, "lists": list_name}
                added += 1
                continue
            row = merged[key]
            for f in FIELDS:  # fill gaps only; the first list wins
                if not row.get(f) and _clean(item.get(f)):
                    row[f] = _clean(item.get(f))
            if list_name not in (row["lists"] or "").split(", "):
                row["lists"] = f"{row['lists']}, {list_name}"
        log(f"  {path.name}: {len(items)} companies, {added} new")
    return list(merged.values())
