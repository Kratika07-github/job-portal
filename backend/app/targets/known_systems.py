"""
Targets whose careers site runs on a job system we already read (Phenom, Eightfold, SuccessFactors, Workday),
found by the sitemap test (their job page addresses have that system's shape), but not matched to a board yet.

For each one it tries the system's own job list, checks robots.txt for the addresses that list uses, and says
whether a board for it is already in ats_boards (and if it is switched off, why).

  python -m app.targets.known_systems            # check only, nothing is saved
  python -m app.targets.known_systems --add      # add (or switch on) the boards that answer and are allowed

The first candidate that answers is taken for each company, except for the companies in ADD_ALL: every
candidate that answers is added (one company with several job sites, e.g. KPMG US and KPMG Global Services).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

# company -> [(provider, slug, a list address to check against robots.txt)]
CANDIDATES: dict[str, list[tuple[str, str]]] = {
    "GE HealthCare": [("phenom", "careers.gehealthcare.com")],
    "RTX": [("phenom", "careers.rtx.com")],
    "NTT DATA": [("phenom", "careers.nttdata.com")],
    "John Deere": [("eightfold", "johndeere|johndeere.com"), ("eightfold", "deere|johndeere.com"),
                   ("eightfold", "careers.deere.com|johndeere.com")],
    "Lumen": [("eightfold", "lumen|lumen.com"), ("eightfold", "careers.lumen.com|lumen.com")],
    "SAP": [("successfactors", "jobs.sap.com")],
    "Walmart": [("workday", "walmart|wd5|WalmartExternal")],
    # Oracle site seen on the careers page (the Eightfold guesses never answered)
    "American Express": [("oracle", "egug.fa.us2.oraclecloud.com|CX_1")],
    "Hugging Face": [("workable_board", "huggingface")],
    "Dayforce": [("dayforce", "mydayforce|alljobs")],
    "Aquent": [("dayforce", "aquent|CANDIDATEPORTAL")],
    "Oracle": [("oracle", "eeho.fa.us2.oraclecloud.com|CX_45001")],
    # jobs.nokia.com is a custom name; the job list answers on the Oracle host behind it
    "Nokia": [("oracle", "fa-evmr-saasfaprod1.fa.ocs.oraclecloud.com|CX_1")],
    # the job search www.cybercoders.com itself loads (app/ats/cybercoders.py)
    "CyberCoders": [("cybercoders", "cybercoders")],
    # the job list on www.healthcaresupport.com/jobs (app/ats/healthcaresupport.py)
    "HealthCare Support": [("healthcaresupport", "healthcaresupport")],
    # Adecco Group brand site: the job search www.pdstech.com/job-search loads (app/ats/adeccogroup.py)
    "PDS Tech Commercial": [("adeccogroup", "www.pdstech.com|pds|US|en-US")],
    # Akkodis US on the same Adecco Group job search (brand "modis", site "akkodis")
    "Akkodis": [("adeccogroup", "www.akkodis.com|modis|US|en|akkodis")],
    # the job search www.judge.com/jobs/ loads (app/ats/judge.py): United States and Canada
    "The Judge Group": [("judge", "www.judge.com|USA,CAN")],
    # Avionte job board behind jobs.eastridge.com (app/ats/avionte.py)
    "Eastridge": [("avionte", "tpFc-ORp_DE|DYOWkAweRec")],
    # Group 6 (large employers), seen on their careers pages on 23 Nov 2026
    "Kroger": [("oracle", "eluq.fa.us2.oraclecloud.com|CX_2001")],
    "UPS": [("phenom", "www.jobs-ups.com")],
    # jobs.merck.com is closed outside the US; MSD (Merck outside the US/Canada) lists every job on Workday
    "Merck": [("workday", "msd|wd5|SearchJobs"), ("phenom", "jobs.msd.com")],
    "Netflix": [("eightfold", "explore.jobs.netflix.net|netflix.com")],
    "Charles Schwab": [("radancy", "www.schwabjobs.com")],
    "Charter Communications": [("radancy", "jobs.spectrum.com")],
    "DoorDash": [("greenhouse", "doordashusa")],
    # the job search www.amazon.jobs itself loads, every country (app/ats/amazon.py)
    "Amazon": [("amazon", "amazon")],
    # Gem job board (jobs.gem.com/groq; Groq left Greenhouse) read through Gem's Job Board API (app/ats/gem.py)
    "Groq": [("gem", "groq")],
    # SmartRecruiters careers pages (careers.smartrecruiters.com/Perficient2 lists Perficient jobs)
    "Perficient": [("smartrecruiters", "Perficient"), ("smartrecruiters", "Perficient2")],
    # KPMG US (kpmguscareers.com, app/ats/kpmg.py) and KPMG Global Services in India (Oracle).
    # KPMG in India's own portal (kpmgindia.talentrecruit.com) answers 403: not read.
    "KPMG": [("kpmg", "www.kpmguscareers.com"), ("oracle", "ejgk.fa.em2.oraclecloud.com|CX_3R")],
    # career.globant.com job pages have the SuccessFactors career-site shape (/job/<title>/<id>)
    "Globant": [("successfactors", "career.globant.com")],
    # jobs.hexaware.com loads its jobs from this Oracle site
    "Hexaware": [("oracle", "fa-etqo-saasfaprod1.fa.ocs.oraclecloud.com|CX_1")],
    # the IT and BPS lists on careers.techmahindra.com (app/ats/techmahindra.py)
    "Tech Mahindra": [("techmahindra", "careers.techmahindra.com")],
    # staffing firms with SmartRecruiters careers pages (checked through the careers page, not the API)
    # the 10 newest jobs on collabera.com/job-search/ (the old SmartRecruiters board Collabera2 is dead) (app/ats/collabera.py)
    "Collabera": [("collabera", "www.collabera.com")],
    "Eliassen Group": [("smartrecruiters", "EliassenGroup1")],
    "Epitec": [("smartrecruiters", "EpitecInc")],
    "Pyramid Consulting": [("smartrecruiters", "PyramidConsulting1")],
    "US Tech Solutions": [("smartrecruiters", "USTechSolutions2")],
    # LanceSoft's Latin America board on Workable (a small board)
    "LanceSoft": [("workable_board", "lancesoftlatam")],
    # the paged job table on www.gdkn.com/Career (app/ats/gdkn.py)
    "GDKN": [("gdkn", "www.gdkn.com")],
    # Haley Marketing job board (jobs.akraya.com), read from its RSS feed (app/ats/haley.py)
    "Akraya": [("haley", "jobs.akraya.com")],
    # jobs.apple.com search pages, newest first, every country (no location filter) (app/ats/apple.py)
    "Apple": [("apple", "en-us|")],
    # Paylocity's own job board on its Paylocity Recruiting site (app/ats/paylocity.py)
    "Paylocity": [("paylocity", "2000recruiting.paylocity.com|e2bcef5a-b6e5-4c5a-8fdd-c4da179dd98c")],
    # the job list on atlassian.com/company/careers/all-jobs (job pages are disallowed and never opened) (app/ats/atlassian.py)
    "Atlassian": [("atlassian", "www.atlassian.com")],
    # Confluent moved its job board to Ashby (jobs.ashbyhq.com/confluent)
    "Confluent": [("ashby", "confluent")],
    # a SmartRecruiters careers page named Apex Systems (check its jobs before adding)
    "Apex Systems": [("smartrecruiters", "ApexSystems3")],
}
ADD_ALL = {"KPMG"}  # add every candidate that answers, not only the first


def list_address(provider: str, slug: str) -> str:
    """The address the connector reads its job list from (what robots.txt must allow)."""
    from app.ats import dayforce, eightfold, phenom, successfactors, workable_board, workday

    if provider == "dayforce":
        return dayforce.search_url(slug)
    if provider == "cybercoders":
        from app.ats import cybercoders

        return cybercoders.search_url(slug)
    if provider == "healthcaresupport":
        from app.ats import healthcaresupport

        return healthcaresupport.page_url(slug, 1)
    if provider == "adeccogroup":
        from app.ats import adeccogroup

        return adeccogroup.list_url(slug)
    if provider == "judge":
        from app.ats import judge

        return judge.search_url(slug)
    if provider == "avionte":
        from app.ats import avionte

        return avionte.board_url(slug)
    if provider == "amazon":
        from app.ats import amazon

        return amazon.search_url(slug)
    if provider == "collabera":
        from app.ats import collabera

        return collabera.list_url(slug)
    if provider == "atlassian":
        from app.ats import atlassian

        return atlassian.list_url(slug)
    if provider == "paylocity":
        from app.ats import paylocity

        return paylocity.list_url(slug)
    if provider == "apple":
        from app.ats import apple

        return apple.search_url(slug)
    if provider == "haley":
        from app.ats import haley

        return haley.feed_url(slug)
    if provider == "personio":
        from app.ats import personio

        return personio.feed_url(slug)
    if provider == "teamtailor":
        from app.ats import teamtailor

        return teamtailor.feed_url(slug)
    if provider == "breezy":
        from app.ats import breezy

        return breezy.feed_url(slug)
    if provider == "bamboohr":
        from app.ats import bamboohr

        return bamboohr.list_url(slug)
    if provider == "rippling":
        from app.ats import rippling

        return rippling.list_url(slug)
    if provider == "gem":
        from app.ats import gem

        return gem.feed_url(slug)
    if provider == "smartrecruiters":
        from app.ats import smartrecruiters

        return f"{smartrecruiters.CAREERS}/{slug}"
    if provider == "kpmg":
        from app.ats import kpmg

        return kpmg.list_url(slug, 2)
    if provider == "techmahindra":
        from app.ats import techmahindra

        return techmahindra.list_url(slug)
    if provider == "gdkn":
        from app.ats import gdkn

        return gdkn.list_url(slug)
    if provider == "oracle":
        from app.ats import oracle

        return oracle.list_url(slug)
    if provider == "workable_board":
        return workable_board.feed_url(slug)
    if provider == "phenom":
        return f"https://{phenom.host_of(slug)}/widgets"
    if provider == "eightfold":
        return eightfold.list_url(slug)
    if provider == "successfactors":
        return f"https://{successfactors.host_of(slug)}/search/?q=&sortColumn=referencedate&sortDirection=desc"
    if provider == "workday":
        return f"{workday.api_url(slug)}/jobs"
    if provider == "radancy":
        from app.ats import radancy

        return f"https://{radancy.host_of(slug)}/sitemap.xml"
    if provider in ("greenhouse", "lever", "ashby"):
        from app.ats.providers import JOBS_URL

        return JOBS_URL[provider].format(slug=slug)
    raise ValueError(provider)


def total(session, provider: str, slug: str) -> int | None:
    from app.ats import dayforce, eightfold, phenom, successfactors, workable_board, workday

    from app.ats import oracle

    from app.ats import adeccogroup, amazon, apple, atlassian, avionte, collabera, cybercoders, gdkn, gem, haley, paylocity, healthcaresupport, judge, kpmg, personio, teamtailor, techmahindra, breezy, bamboohr, rippling

    if provider in ("greenhouse", "lever", "ashby"):
        from app.ats.providers import probe

        try:
            result = probe(session, provider, slug, with_name=False)
        except Exception:
            return None
        return result.job_count if result.found else None
    if provider == "smartrecruiters":
        from app.ats import smartrecruiters

        try:
            result = smartrecruiters.probe_company(session, slug)
        except Exception:
            return None
        return result[0] if result else None
    from app.ats import radancy

    mod = {"amazon": amazon, "apple": apple, "atlassian": atlassian, "collabera": collabera, "paylocity": paylocity, "gdkn": gdkn, "gem": gem, "haley": haley, "personio": personio, "teamtailor": teamtailor, "breezy": breezy, "bamboohr": bamboohr, "rippling": rippling, "kpmg": kpmg, "techmahindra": techmahindra, "radancy": radancy, "adeccogroup": adeccogroup, "avionte": avionte, "judge": judge, "cybercoders": cybercoders, "healthcaresupport": healthcaresupport, "oracle": oracle, "dayforce": dayforce, "phenom": phenom, "eightfold": eightfold, "successfactors": successfactors, "workday": workday,
           "workable_board": workable_board}[provider]
    try:
        return mod.site_total(session, slug)
    except Exception:
        return None


def allowed(session, url: str) -> bool:
    from urllib.parse import urlparse

    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, urlparse(url).netloc)
    return rules.state != "no answer" and rules.allows(url)


def main() -> int:
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import AtsBoard, TargetCompany
    from app.targets.match import refresh_targets

    parser = argparse.ArgumentParser(description="Try targets on job systems we already read (Phenom, Eightfold, ...)")
    parser.add_argument("--add", action="store_true", help="add or switch on the boards that work (default: check only)")
    parser.add_argument("--name", help="only this company")
    args = parser.parse_args()
    session = make_session(get_settings().user_agent)
    now = datetime.now(timezone.utc)
    added = 0
    with SessionLocal() as db:
        targets = {t.name.lower(): t for t in db.scalars(select(TargetCompany)).all()}
        for company, options in CANDIDATES.items():
            if args.name and args.name.lower() not in company.lower():
                continue
            target = targets.get(company.lower())
            print(f"\n{company}  (target match now: {target.ats_match if target else 'not a target'})")
            chosen = None
            working = []
            for provider, slug in options:
                existing = db.scalars(select(AtsBoard).where(AtsBoard.provider == provider, AtsBoard.slug == slug)).first()
                note = (f"board exists: {existing.status}, {'on' if existing.enabled else 'OFF'}"
                        + (f" ({existing.verify_reason})" if existing.verify_reason else "")) if existing else "no board yet"
                url = list_address(provider, slug)
                ok = allowed(session, url)
                n = total(session, provider, slug) if ok else None
                state = "robots.txt says no" if not ok else ("no answer" if n is None else f"{n} open jobs")
                print(f"   {provider:<15} {slug:<40} {state:<20} {note}")
                if ok and n:
                    working.append((provider, slug, n, existing))
                    if chosen is None:
                        chosen = working[-1]
            if not chosen:
                print("   -> not on these systems; stays for the sitemap connector")
                continue
            for provider, slug, n, existing in (working if company in ADD_ALL else [chosen]):
                if not args.add:
                    print(f"   -> would use {provider} {slug}")
                    continue
                name = target.name if target else company
                if existing:
                    existing.enabled, existing.status, existing.company_name = True, "verified", name
                    existing.verify_reason = "careers site found by the sitemap test (allowed by robots.txt)"
                    existing.open_jobs, existing.last_checked_at = n, now
                else:
                    db.add(AtsBoard(provider=provider, slug=slug, company_name=name, board_name=None, status="verified",
                                    verify_reason="careers site found by the sitemap test (allowed by robots.txt)",
                                    discovered_via="sitemap_probe", enabled=True, open_jobs=n, last_checked_at=now))
                added += 1
                print(f"   -> added: {provider} {slug}")
        if args.add:
            db.commit()
            refresh_targets(db)
    print(f"\n{'Added / switched on' if args.add else 'Check only. Would add'}: {added if args.add else 'see the -> lines'}"
          + ("" if args.add else "   (run again with --add to save)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
