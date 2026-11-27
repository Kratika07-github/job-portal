"""
Vendor contacts: Ziventra's sheet of people at vendor / target companies, shown on the vendor's jobs ("Contact vendor")
and on the Targets page.

    python -m app.targets.contacts import ~/Downloads/vendor-contacts.xlsx --dry-run   # report only, writes nothing
    python -m app.targets.contacts import ~/Downloads/vendor-contacts.xlsx             # add / update contacts

The sheet stays on the laptop (it holds personal data); only the database gets the rows. Running the import again
with a newer sheet adds new people and updates changed ones (matched on LinkedIn URL, else e-mail, else vendor + name).

Expected columns (the "Contacts" sheet if the file has one, else the first sheet; first row): vendor, name, title, role, tech, location, priority, email, email_status,
personal_email, work_email, phone, company_phone, linkedin_url. Extra columns are ignored.

How a person is reached, in this order (Kratika, 26 Nov): work email, personal email, LinkedIn; phones shown when
present. Best contact for a job: work email > personal > LinkedIn only, then role (Recruiter / HR first), then a
tech match with the job, then a location match, then priority P1.

Reading the .xlsx needs no extra package (zip + XML from the standard library). Pure parts (reading, rows, ranking)
have no database code and are tested in tests/test_vendor_contacts.py.
"""

from __future__ import annotations

import csv
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from app.ats.slugs import normalize_name

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}$")

ROLE_ORDER = {"recruiter / hr": 0, "vendor management": 1, "account / bd": 2, "delivery": 3, "leadership": 4, "other": 5}
CHANNEL_ORDER = {"work_email": 0, "personal_email": 1, "linkedin": 2, None: 3}

# contact "tech" -> Agent 2 role families and title words that count as a match
TECH_MATCH = {
    "sap": ({"sap"}, ("sap", "abap", "s/4", "s4hana", "fico", "successfactors", "ariba")),
    "salesforce": ({"salesforce"}, ("salesforce", "sfdc", "apex", "lwc")),
    "servicenow": ({"servicenow"}, ("servicenow", "itsm", "itom")),
    "oracle": ({"enterprise_apps"}, ("oracle", "fusion", "ebs", "peoplesoft", "netsuite")),
    "workday": ({"enterprise_apps"}, ("workday",)),
    "cloud": ({"devops_cloud"}, ("cloud", "devops", "aws", "azure", "gcp", "sre", "kubernetes")),
    "devops": ({"devops_cloud"}, ("devops", "sre", "platform")),
    "ai": ({"data_science_ai"}, (" ai ", "ml", "machine learning", "llm", "data scien")),
    "data": ({"data_engineering", "data_science_ai"}, ("data", "etl", "analytics", "bi ")),
    "java": ({"software_engineering"}, ("java", "spring")),
    ".net": ({"software_engineering"}, (".net", "c#", "dotnet")),
    "healthcare": (set(), ("epic", "cerner", "health", "clinical", "hl7")),
    "security": ({"security"}, ("security", "cyber", "soc ", "iam")),
    "qa": ({"qa_testing"}, ("qa", "test", "quality")),
    "government": (set(), ("clearance", "federal", "government", "public sector")),
}
COUNTRY_WORDS = {
    "united states": ("united states", "usa", "u.s.", " us", ", us"),
    "india": ("india", "bengaluru", "bangalore", "hyderabad", "pune", "chennai", "noida", "gurgaon", "mumbai"),
    "canada": ("canada", "toronto", "ontario", "vancouver"),
    "united kingdom": ("united kingdom", " uk", "london", "england"),
}


# ---------------------------------------------------------------- reading the sheet

def _cell_text(c, shared: list[str]) -> str:
    t = c.get("t")
    if t == "inlineStr":
        return "".join(x.text or "" for x in c.iter("{%s}t" % _NS["m"]))
    v = c.find("m:v", _NS)
    if v is None or v.text is None:
        return ""
    if t == "s":
        return shared[int(v.text)]
    return v.text


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "A")
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(path: str | Path, prefer: str = "contacts") -> list[dict]:
    """The sheet named `prefer` (any case; else the first sheet) as dicts keyed by its first row (lower-cased)."""
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _NS["m"])))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        sheets = wb.findall("m:sheets/m:sheet", _NS)
        first = next((sh for sh in sheets if (sh.get("name") or "").strip().lower() == prefer), sheets[0])
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == first.get(_REL))
        sheet_path = "xl/" + target.lstrip("/").removeprefix("xl/")
        sheet = ET.fromstring(z.read(sheet_path))
    rows: list[list[str]] = []
    for r in sheet.iter("{%s}row" % _NS["m"]):
        vals: dict[int, str] = {}
        for c in r.findall("m:c", _NS):
            vals[_col_index(c.get("r", ""))] = _cell_text(c, shared).strip()
        rows.append([vals.get(i, "") for i in range(max(vals) + 1)] if vals else [])
    if not rows:
        return []
    header = [h.strip().lower() for h in rows[0]]
    return [{header[i]: (row[i] if i < len(row) else "") for i in range(len(header)) if header[i]}
            for row in rows[1:] if any(x for x in row)]


def read_sheet(path: str | Path) -> list[dict]:
    p = Path(path).expanduser()
    if p.suffix.lower() == ".csv":
        with p.open(newline="", encoding="utf-8-sig") as f:
            return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]
    return read_xlsx(p)


# ---------------------------------------------------------------- one row -> one contact

def _email(v: str | None) -> str | None:
    v = (v or "").strip().lower()
    return v if EMAIL.match(v) else None


def _clean(v, limit: int | None = None) -> str | None:
    v = str(v).strip() if v is not None else ""
    if not v or v.lower() in ("none", "nan", "null", "-"):
        return None
    return v[:limit] if limit else v


def contact_from_row(row: dict, source_file: str | None = None) -> dict | None:
    """A sheet row as vendor_contacts values, or None without a vendor or any way to reach the person."""
    vendor = _clean(row.get("vendor") or row.get("company"))
    if not vendor:
        return None
    status = (row.get("email_status") or "").lower()
    email = _email(row.get("email"))
    work = _email(row.get("work_email")) or (email if email and "work" in status else None)
    personal = _email(row.get("personal_email")) or (email if email and "personal" in status else None)
    if email and not work and not personal:  # an address without a status: treat as work
        work = email
    if personal and personal == work:
        personal = None
    linkedin = _clean(row.get("linkedin_url") or row.get("linkedin"))
    if linkedin and not linkedin.lower().startswith("http"):
        linkedin = "https://" + linkedin.lstrip("/")
    phone, company_phone = _clean(row.get("phone"), 60), _clean(row.get("company_phone"), 60)
    name = _clean(row.get("name"))
    if not (work or personal or linkedin or phone or company_phone):
        return None
    vendor_key = normalize_name(vendor)[:200]
    key = (linkedin or "").lower().rstrip("/") or work or personal or f"{vendor_key}|{(name or '').lower()}"
    return {
        "contact_key": key[:300], "vendor": vendor, "vendor_key": vendor_key, "name": name, "title": _clean(row.get("title")),
        "role": _clean(row.get("role"), 60), "tech": _clean(row.get("tech"), 100), "location": _clean(row.get("location")),
        "priority": _clean(row.get("priority"), 5), "work_email": work, "personal_email": personal, "phone": phone,
        "company_phone": company_phone, "linkedin_url": linkedin, "source_file": source_file,
    }


def channel(c: dict) -> str | None:
    """How this person is reached first: work_email, personal_email or linkedin (None = phone only)."""
    if c.get("work_email"):
        return "work_email"
    if c.get("personal_email"):
        return "personal_email"
    if c.get("linkedin_url"):
        return "linkedin"
    return None


def is_staffing(company_type: str | None) -> bool:
    """Staffing firm (button says "Contact vendor") or anyone else (end client, integrator, MSP: "Contact recruiter")."""
    return bool(re.search(r"staff|recruit", company_type or "", re.I))


# ---------------------------------------------------------------- best contact for a job

def tech_match(contact_tech: str | None, role_family: str | None, title: str | None) -> bool:
    if not contact_tech:
        return False
    tech = contact_tech.lower()
    text = f" {(title or '').lower()} "
    for word, (families, title_words) in TECH_MATCH.items():
        if word in tech and ((role_family and role_family in families) or any(w in text for w in title_words)):
            return True
    return False


def location_match(contact_location: str | None, job_country: str | None) -> bool:
    if not contact_location or not job_country:
        return False
    loc = f" {contact_location.lower()}"
    words = COUNTRY_WORDS.get(job_country.lower(), (job_country.lower(),))
    return any(w in loc for w in words)


def rank(contacts: list[dict], role_family: str | None = None, title: str | None = None,
         country: str | None = None) -> list[dict]:
    """Best first: reach (work > personal > LinkedIn), role, tech match, location match, priority, name."""
    def key(c: dict):
        return (CHANNEL_ORDER[channel(c)], ROLE_ORDER.get((c.get("role") or "other").lower(), 6),
                not tech_match(c.get("tech"), role_family, title), not location_match(c.get("location"), country),
                0 if (c.get("priority") or "").upper() == "P1" else 1, (c.get("name") or "").lower())
    out = sorted(contacts, key=key)
    for c in out:
        c["channel"] = channel(c)
        c["tech_match"] = tech_match(c.get("tech"), role_family, title)
    return out


# ---------------------------------------------------------------- database

def vendor_keys_for_company(db, company: str | None) -> tuple[set[str], set[int]]:
    """normalised vendor names and target ids that a job's company stands for (target name or its board company)."""
    from sqlalchemy import select

    from app.models import TargetCompany, VendorContact

    key = normalize_name(company or "")[:200]
    if not key:
        return set(), set()
    ids = set()
    with_contacts = select(VendorContact.target_id).where(VendorContact.target_id.is_not(None)).distinct()
    for tid, name_key, board in db.execute(select(TargetCompany.id, TargetCompany.name_key, TargetCompany.board_company)
                                           .where(TargetCompany.id.in_(with_contacts))):
        if key == name_key or (board and key == normalize_name(board)):
            ids.add(tid)
    return {key}, ids


def companies_matching(companies, keys: set[str]) -> list[str]:
    """Job company names (as stored) whose normalised name is one of the vendor keys."""
    return sorted({c for c in companies if c and normalize_name(c) in keys})


_VENDOR_CACHE: dict = {"at": 0.0, "keys": set(), "companies": []}
VENDOR_CACHE_SECONDS = 600


def vendor_companies(db, max_age: float = VENDOR_CACHE_SECONDS) -> tuple[set[str], list[str]]:
    """(normalised vendor names, job company names that belong to a vendor with contacts), cached 10 minutes.

    A vendor counts by its own name, its target's name or the target's board company. Used by the Jobs page
    "Vendor contact" filter and tag; a new import shows up within 10 minutes.
    """
    import time

    from sqlalchemy import select

    from app.models import Job, TargetCompany, VendorContact

    now = time.monotonic()
    if _VENDOR_CACHE["at"] and now - _VENDOR_CACHE["at"] < max_age:
        return _VENDOR_CACHE["keys"], _VENDOR_CACHE["companies"]
    keys = {k for k in db.scalars(select(VendorContact.vendor_key).distinct()) if k}
    with_contacts = select(VendorContact.target_id).where(VendorContact.target_id.is_not(None)).distinct()
    for name_key, board in db.execute(select(TargetCompany.name_key, TargetCompany.board_company)
                                      .where(TargetCompany.id.in_(with_contacts))):
        keys.add(name_key)
        if board:
            keys.add(normalize_name(board))
    keys.discard("")
    companies = companies_matching(db.scalars(select(Job.company).distinct()), keys) if keys else []
    _VENDOR_CACHE.update(at=now, keys=keys, companies=companies)
    return keys, companies


def import_contacts(path: str | Path, dry_run: bool = False, log=print) -> dict:
    """Add / update contacts from the sheet; prints a per-vendor report (matched target, jobs, ways to reach)."""
    from datetime import datetime, timezone

    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import Job, TargetCompany, VendorContact
    from app.targets.lists import name_key

    p = Path(path).expanduser()
    rows = read_sheet(p)
    contacts, skipped = {}, 0
    for row in rows:
        c = contact_from_row(row, source_file=p.name)
        if c is None:
            skipped += 1
            continue
        contacts[c["contact_key"]] = c  # a later row with the same person wins
    by_vendor: dict[str, list[dict]] = {}
    for c in contacts.values():
        by_vendor.setdefault(c["vendor"], []).append(c)

    now = datetime.now(timezone.utc)
    counts = {"rows": len(rows), "contacts": len(contacts), "skipped_rows": skipped, "vendors": len(by_vendor),
              "vendors_matched": 0, "new": 0, "updated": 0}
    with SessionLocal() as db:
        targets = {t.name_key: t for t in db.scalars(select(TargetCompany))}
        jobs_by_key: dict[str, int] = {}
        for company, n in db.execute(select(Job.company, func.count()).group_by(Job.company)):
            k = normalize_name(company)
            if k:
                jobs_by_key[k] = jobs_by_key.get(k, 0) + n
        log(f"{'vendor':<32} {'target':<8} {'jobs':>6} {'7d':>5} {'contacts':>8} {'work':>5} {'pers':>5} {'li':>5} {'phone':>5}")
        for vendor, items in sorted(by_vendor.items(), key=lambda kv: kv[0].lower()):
            t = targets.get(name_key(vendor))
            names = {normalize_name(vendor)} | ({normalize_name(t.board_company)} if t and t.board_company else set())
            jobs = sum(jobs_by_key.get(n, 0) for n in names if n)
            jobs7 = 0
            if t:
                counts["vendors_matched"] += 1
                jobs7 = t.jobs_7d or 0
            work = sum(1 for c in items if c["work_email"])
            pers = sum(1 for c in items if not c["work_email"] and c["personal_email"])
            li = sum(1 for c in items if channel(c) == "linkedin")
            ph = sum(1 for c in items if c["phone"] or c["company_phone"])
            log(f"{vendor[:32]:<32} {('yes' if t else 'NO'):<8} {jobs:>6} {jobs7:>5} {len(items):>8} {work:>5} {pers:>5} {li:>5} {ph:>5}")
            for c in items:
                c["target_id"] = t.id if t else None

        existing = {v.contact_key: v for v in db.scalars(select(VendorContact))}
        for key, c in contacts.items():
            old = existing.get(key)
            if old is None:
                counts["new"] += 1
                if not dry_run:
                    db.add(VendorContact(imported_at=now, **c))
            else:
                changed = any(getattr(old, k) != v for k, v in c.items() if k != "source_file")
                if changed:
                    counts["updated"] += 1
                    if not dry_run:
                        for k, v in c.items():
                            setattr(old, k, v)
                        old.imported_at = now
        if dry_run:
            db.rollback()
        else:
            db.commit()
    log(f"\n{counts}" + ("  (dry run, nothing written)" if dry_run else ""))
    log("job counts: jobs whose company name is the vendor's (or its matched board's); 7d = target list count")
    return counts


if __name__ == "__main__":
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="python -m app.targets.contacts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    im = sub.add_parser("import", help="add / update contacts from an .xlsx or .csv sheet")
    im.add_argument("path")
    im.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    args = ap.parse_args()
    import_contacts(args.path, dry_run=args.dry_run)
    sys.exit(0)
