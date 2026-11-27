"""
Agent 3: Offshore Feasibility (step 1: rules, no LLM, no database).

    from app.eligibility.assess import assess
    result = assess(job_dict)                 # runs Agent 2's extract() itself
    result = assess(job_dict, intel=data)     # or reuse job_intel.data when it exists

job_dict keys (all optional): title, company, description, location_raw, countries_allowed, country, workplace_type,
job_type, employment_type, seniority, salary_min, salary_max, currency, salary_period, tags, posted_at.

Five dimensions, each {"status", "evidence": [quotes], "notes": [...]}:
  geography   can a team in India do it?            confirmed_yes / confirmed_no / unknown / conflicting_evidence
  engagement  can Ziventra be the vendor?           confirmed_yes / confirmed_no / unknown / conflicting_evidence
  legal       citizenship, clearance, export, data  confirmed_no / review / unknown (absence is never a yes)
  delivery    travel, timezone overlap              notes only (status "noted" or "unknown")
  commercial  rate / salary                         notes only (status "noted" or "unknown")

A job located in India (onsite, hybrid or remote) is a geography yes: Ziventra delivers from India.
The source's country field is a remote permission only when the job is remote; otherwise it is the job's place.

Geography and engagement are never merged: "remote, US only" is a geography no even if C2C is fine.

classification:
  Restricted   any confirmed_no in geography / engagement / legal
  Review       conflicting evidence, or regulated data (HIPAA, FedRAMP, data residency ...)
  Eligible     geography confirmed_yes AND engagement confirmed_yes
  Unconfirmed  everything else (next_question says what to ask the company)
"""

from __future__ import annotations

from datetime import datetime

from app.eligibility import rules as R
from app.eligibility.settings import DEFAULT, Business

ASSESS_VERSION = "3.1.2"

YES, NO, UNKNOWN, CONFLICT, REVIEW, NOTED = (
    "confirmed_yes", "confirmed_no", "unknown", "conflicting_evidence", "review", "noted")

JOB_KEYS = ("title", "company", "description", "location_raw", "countries_allowed", "workplace_type", "job_type",
            "employment_type", "seniority", "salary_min", "salary_max", "currency", "salary_period", "tags", "posted_at")

# rough rates for notes only (not for decisions)
TO_USD = {"USD": 1.0, "CAD": 0.73, "GBP": 1.27, "EUR": 1.08, "AUD": 0.66, "INR": 0.012,
          "NZD": 0.60, "SGD": 0.74, "HKD": 0.13, "BRL": 0.18}  # NZD..BRL: rules-21 currencies (27 Nov)
REVIEW_LABEL = {"hipaa_phi": "HIPAA / PHI", "fedramp_gov": "government / FedRAMP", "data_residency": "data residency"}
HOURS = {"hour": 1, "day": 8, "week": 40, "month": 173, "year": 2080}


def _dim(yes: list[str], no: list[str], notes: list[str] | None = None) -> dict:
    if yes and no:
        status = CONFLICT
    elif no:
        status = NO
    elif yes:
        status = YES
    else:
        status = UNKNOWN
    return {"status": status, "yes": yes, "no": no, "notes": notes or []}


def _ev(item: dict | None) -> str:
    if not item:
        return ""
    return str(item.get("evidence") or item.get("value") or "")


def _is_delivery_place(value: str, biz: Business) -> bool:
    v = value.lower().strip()
    return any(v == c or v.startswith(c + " ") for c in biz.delivery_countries) or bool(R.INDIA_TEXT.search(v))


# ---------------------------------------------------------------- dimensions

def located_in_india(job: dict) -> str | None:
    """The job's own place is India (country field, source country, or location text), else None."""
    for key in ("country", "countries_allowed", "location_raw"):
        v = job.get(key)
        if v and R.INDIA_PLACE.search(str(v)):
            return f"{key}: {v}"
    return None


def geography(intel: dict, job: dict, text: str, biz: Business) -> dict:
    yes, no, notes = [], [], []
    wm = (intel.get("work_model") or {}).get("value")
    india_place = located_in_india(job)
    if india_place:
        # Ziventra is in India: an India-based job (onsite / hybrid / remote) is deliverable
        yes.append(f"job located in India ({wm or 'work model not stated'}): {india_place}")
    elif wm in ("onsite", "hybrid"):
        no.append(f"work model {wm}: {_ev(intel['work_model'])}")
    rest = intel.get("restrictions") or {}
    for key in ("work_authorization", "local_only", "onsite_required"):
        if key in rest and not (india_place and key in ("local_only", "onsite_required")):
            no.append(f"{key}: {_ev(rest[key])}")

    weak_yes = []
    for c in intel.get("eligible_countries") or []:
        val, src, ev = str(c.get("value") or ""), c.get("source"), _ev(c)
        if src == "api":
            # most connectors put the job's own country here; it is a remote permission only for remote jobs
            if india_place:
                continue
            if wm != "remote":
                notes.append(f"job located in: {val}")
            elif R.INDIA_TEXT.search(val) or R.WORLD_TEXT.search(val):
                yes.append(f"remote, countries allowed: {val}")
            else:
                no.append(f"remote, countries allowed: {val}")
        elif val.startswith("only:"):
            place = val[5:]
            (yes if _is_delivery_place(place, biz) else no).append(f"only {place}: {ev}")
        elif val == "india":
            (yes if R.STRONG_INDIA.search(ev) else weak_yes).append(f"india: {ev}")
        elif val == "anywhere":
            if R.LIMITED_ANYWHERE.search(ev):
                notes.append("remote only in countries where the company has a presence: " + ev)
            else:
                (yes if R.STRONG_ANYWHERE.search(ev) else weak_yes).append(f"anywhere: {ev}")
    # a bare "worldwide" / "Asia" is usually about the company ("a worldwide leader", "offices across Asia-Pacific"):
    # never a yes on its own
    for w in weak_yes:
        notes.append("ignored (about the company, not the job): " + w)

    if not yes and not no:
        q = R.find(R.STRONG_ANYWHERE, text)
        if q and not R.LIMITED_ANYWHERE.search(q):
            yes.append("anywhere: " + q)
    if wm == "remote" and not yes and not no:
        notes.append("remote, but the countries allowed are not stated")
    if "no_sponsorship" in rest:
        notes.append("no visa sponsorship (does not matter for an offshore team): " + _ev(rest["no_sponsorship"]))
    d = _dim(yes, no, notes)
    d["india_based"] = bool(india_place)
    return d


def engagement(intel: dict, text: str, biz: Business) -> dict:
    yes, no, notes = [], [], []
    rest = intel.get("restrictions") or {}
    for key in ("w2_only", "no_c2c", "no_agencies"):
        if key in rest:
            no.append(f"{key}: {_ev(rest[key])}")
    openness = intel.get("contracting_open") or {}
    for key in ("c2c_accepted", "vendors_welcome"):
        if key in openness:
            yes.append(f"{key}: {_ev(openness[key])}")
    q = R.find(R.CONTRACTORS_OK, text)
    if q:
        yes.append("contractors welcome: " + q)

    eng = (intel.get("engagement") or {}).get("value")
    if eng and R.BOILERPLATE.search(_ev(intel.get("engagement"))):
        notes.append(f"ignored engagement '{eng}' from privacy / application text: {_ev(intel['engagement'])}")
        eng = None
    if eng in biz.rejected_engagements:
        no.append(f"engagement {eng}: {_ev(intel['engagement'])}")
    elif eng in biz.accepted_engagements:
        if no:  # "contract, W2 only": the explicit no decides, the type is not a counter-signal
            notes.append(f"engagement {eng}, but see the restriction")
        else:
            yes.append(f"engagement {eng}: {_ev(intel['engagement'])}")
    elif eng:
        notes.append(f"engagement {eng}: {_ev(intel['engagement'])}")
    d = _dim(yes, no, notes)
    d["type"] = eng
    return d


def legal(intel: dict, text: str, biz: Business) -> dict:
    no, review, notes = [], [], []
    rest = intel.get("restrictions") or {}
    for key in ("us_citizenship", "green_card_or_citizen", "security_clearance"):
        if key in rest:
            no.append(f"{key}: {_ev(rest[key])}")
    q = R.find(R.EXPORT_CONTROL, text)
    if q:
        no.append("export control: " + q)
    for key, pat in R.REGULATED.items():
        q = R.find(pat, text)
        if q:
            review.append(f"{key}: {q}")
    if no:
        status = NO
    elif review:
        status = REVIEW
    else:
        status = UNKNOWN
        notes.append("no legal restriction found in the text (not a confirmation)")
    return {"status": status, "yes": [], "no": no, "review": review, "notes": notes}


def delivery(text: str, biz: Business) -> dict:
    notes = []
    q = R.find(R.TRAVEL, text)
    if q:
        notes.append(("travel required (not accepted now): " if not biz.travel_ok else "travel: ") + q)
    q = R.find(R.TIMEZONE, text)
    if q:
        notes.append(f"timezone / overlap (we give up to {biz.max_overlap_hours}h): " + q)
    return {"status": NOTED if notes else UNKNOWN, "notes": notes}


def commercial(intel: dict, biz: Business) -> dict:
    c = intel.get("commercial") or {}
    v = c.get("value")
    if not v or v.get("min") is None:
        return {"status": UNKNOWN, "notes": [], "hourly_usd": None}
    rate = TO_USD.get((v.get("currency") or "USD").upper())
    hours = HOURS.get(v.get("period") or "")
    hourly = round(v["min"] * rate / hours, 1) if rate and hours else None
    notes = [f"{v.get('min')}-{v.get('max')} {v.get('currency')}/{v.get('period')}" + (f" (~${hourly}/h)" if hourly else "")]
    if hourly and biz.min_hourly_usd and hourly < biz.min_hourly_usd:
        notes.append(f"below the minimum rate ${biz.min_hourly_usd}/h")
    return {"status": NOTED, "notes": notes, "hourly_usd": hourly}


# ---------------------------------------------------------------- the decision

def _question(dims: dict, intel: dict) -> str | None:
    g, e, lg = dims["geography"], dims["engagement"], dims["legal"]
    if lg["status"] == REVIEW:
        key = lg["review"][0].split(":")[0]
        return f"Can this work be delivered by an offshore team given the {REVIEW_LABEL.get(key, key)} requirement?"
    if g["status"] == CONFLICT:
        return "The posting says both yes and no on location: is a remote team in India acceptable?"
    if e["status"] == CONFLICT:
        return "The posting is unclear on vendors: would you engage a vendor on a contract / C2C basis?"
    if g["status"] == UNKNOWN:
        return "Is this role open to a remote team based in India?"
    if e["status"] == UNKNOWN:
        eng = (intel.get("engagement") or {}).get("value")
        if eng == "permanent":
            return "This is a direct-hire role: would you consider a contract / vendor team instead?"
        return "Would you work with a vendor (contract or C2C) for this role?"
    return None


def classify(dims: dict) -> tuple[str, list[str]]:
    reasons = []
    for name in ("geography", "engagement", "legal"):
        if dims[name]["status"] == NO:
            reasons += [f"{name}: {x}" for x in dims[name]["no"]]
    if reasons:
        return "Restricted", reasons
    for name in ("geography", "engagement"):
        if dims[name]["status"] == CONFLICT:
            reasons.append(f"{name}: conflicting evidence")
    if dims["legal"]["status"] == REVIEW:
        reasons += [f"legal: {x}" for x in dims["legal"]["review"]]
    if reasons:
        return "Review", reasons
    if dims["geography"]["status"] == YES and dims["engagement"]["status"] == YES:
        return "Eligible", ["geography and engagement confirmed"]
    reasons = []
    if dims["geography"]["status"] != YES:
        reasons.append("geography: not stated")
    if dims["engagement"]["status"] != YES:
        eng = dims["engagement"].get("type")
        reasons.append("engagement: permanent / direct hire" if eng == "permanent" else
                       f"engagement: {eng}, vendors not mentioned" if eng else "engagement: not stated")
    return "Unconfirmed", reasons


def _intel_for(job: dict) -> dict:
    from app.intel.rules import JobInput, extract

    kwargs = {k: job.get(k) for k in JOB_KEYS}
    if isinstance(kwargs.get("posted_at"), str):
        try:
            kwargs["posted_at"] = datetime.fromisoformat(kwargs["posted_at"])
        except ValueError:
            kwargs["posted_at"] = None
    return extract(JobInput(**kwargs))


def assess(job: dict, intel: dict | None = None, business: Business | None = None) -> dict:
    from app.intel.clean import clean_text

    biz = business or DEFAULT
    intel = intel if intel is not None else _intel_for(job)
    text = (job.get("title") or "") + "\n" + clean_text(job.get("description")) + "\n" + (job.get("location_raw") or "")
    dims = {
        "geography": geography(intel, job, text, biz),
        "engagement": engagement(intel, text, biz),
        "legal": legal(intel, text, biz),
        "delivery": delivery(text, biz),
        "commercial": commercial(intel, biz),
    }
    label, reasons = classify(dims)
    return {
        "assess_version": ASSESS_VERSION,
        "classification": label,
        "india_based": dims["geography"]["india_based"],
        "reasons": reasons,
        "next_question": None if label in ("Eligible", "Restricted") else _question(dims, intel),
        "dimensions": dims,
    }
