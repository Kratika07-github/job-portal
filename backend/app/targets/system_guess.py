"""
Targets still without jobs: try the job systems we already read at the addresses a company would use for them.
(This is how GE HealthCare, RTX, NTT DATA, John Deere and Lumen were found: their careers host was a Phenom or
Eightfold site that the careers-page detector had missed.)

By the company's own web domain (the careers host belongs to the company, so a hit is the company's board):
  careers.{domain}, jobs.{domain}, the careers page host  ->  Phenom (/widgets), Eightfold (/api/pcsx),
                                                             Jibe (/api/jobs), SuccessFactors (/search/)
By the company's name (a hit may be another company with the same name: printed for review):
  Workday tenant "{name}" with the usual site names (also for staffing firms, which the detector skipped),
  {name}.eightfold.ai, careers.smartrecruiters.com/{Name}

robots.txt is checked before each address (RFC 9309 rules); a disallowed address is not asked.

  python -m app.targets.system_guess                 # targets without a matched board (none / possible): check only
  python -m app.targets.system_guess --name Merck
  python -m app.targets.system_guess --add           # register what was found (own-host hit, else the first name hit)
  python -m app.targets.system_guess --add --domain-only   # register only hits on the company's own domain
"""

from __future__ import annotations

import argparse
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from urllib.parse import urlparse

COMPANY_DEADLINE = 120


def _host(url: str | None) -> str | None:
    if not url:
        return None
    p = urlparse(url if "://" in url else f"https://{url}")
    return (p.hostname or "").lower() or None


def _domain(website: str | None, career_url: str | None) -> str | None:
    """'https://www.merck.com/' -> 'merck.com' (the web domain, without www.)."""
    host = _host(website) or _host(career_url)
    if not host:
        return None
    parts = host.removeprefix("www.").split(".")
    keep = 3 if len(parts) >= 3 and parts[-2] in ("co", "com", "net", "org") and len(parts[-1]) == 2 else 2
    return ".".join(parts[-keep:])


def domain_hosts(website: str | None, career_url: str | None) -> list[str]:
    dom = _domain(website, career_url)
    out: list[str] = []
    for h in (_host(career_url), f"careers.{dom}" if dom else None, f"jobs.{dom}" if dom else None):
        if h and h not in out and not h.startswith("www.") and h != dom:
            out.append(h)
    return out


def _allowed(session, url: str) -> bool:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, urlparse(url).netloc.lower())
    return rules.state != "no answer" and rules.allows(url)


def try_domain(session, host: str, dom: str | None, deadline: float) -> list[tuple[str, str, int, str | None]]:
    """[(provider, slug, open jobs, name on the board)] answering on this careers host."""
    import socket

    from app.ats import eightfold, jibe, phenom, successfactors

    try:
        socket.getaddrinfo(host, 443)
    except OSError:
        return []  # no such host: skip its four checks
    found = []
    checks = [("phenom", host, f"https://{host}/widgets", phenom.site_total),
              ("jibe", host, jibe.list_url(host, 1), jibe.site_total),
              ("successfactors", host, f"https://{host}/search/?q=&sortColumn=referencedate&sortDirection=desc",
               successfactors.site_total)]
    if dom:
        ef = f"{host}|{dom}"
        checks.insert(1, ("eightfold", ef, eightfold.list_url(ef), eightfold.site_total))
    for provider, slug, url, total_of in checks:
        if time.monotonic() > deadline:
            break
        if not _allowed(session, url):
            continue
        try:
            n = total_of(session, slug)
        except Exception:
            n = None
        if n:
            found.append((provider, slug, n, None))
            break  # one system per host
    return found


def try_names(session, name: str, website: str | None, deadline: float) -> list[tuple[str, str, int, str | None]]:
    from app.ats import smartrecruiters
    from app.targets.ats_detect import guess_eightfold, guess_workday

    found = []
    for provider, guesser in (("workday", guess_workday), ("eightfold", guess_eightfold)):
        if time.monotonic() > deadline:
            return found
        try:
            g = guesser(session, name, website)
        except Exception:
            g = None
        if g and g[1]:
            found.append((provider, g[0], g[1], None))
    if not _allowed(session, f"{smartrecruiters.CAREERS}/x"):
        return found
    for cand in smartrecruiters.id_candidates(name, website)[:4]:
        if time.monotonic() > deadline:
            break
        try:
            r = smartrecruiters.probe_company(session, cand)
        except Exception:
            r = None
        if r and r[0] > 0:
            found.append(("smartrecruiters", cand, r[0], r[1]))
            break
        time.sleep(0.3)
    return found


def check(session, name: str, website: str | None, career_url: str | None, domain_only: bool) -> dict:
    deadline = time.monotonic() + COMPANY_DEADLINE
    dom = _domain(website, career_url)
    by_domain: list = []
    for host in domain_hosts(website, career_url):
        by_domain += try_domain(session, host, dom, deadline)
    by_name = [] if (by_domain or domain_only) else try_names(session, name, website, deadline)
    return {"domain": by_domain, "name": by_name}


def main() -> int:
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import AtsBoard, TargetCompany
    from app.targets.match import refresh_targets

    parser = argparse.ArgumentParser(description="Try our job systems at a target's own careers hosts and by its name.")
    parser.add_argument("--name", help="only targets whose name contains this text")
    parser.add_argument("--add", action="store_true", help="register what was found (default: check only)")
    parser.add_argument("--domain-only", action="store_true", help="only the company's own careers hosts (no name guesses)")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    settings = get_settings()

    with SessionLocal() as db:
        q = select(TargetCompany).where(TargetCompany.ats_match.in_(("none", "possible")))
        if args.name:
            q = q.where(TargetCompany.name.ilike(f"%{args.name}%"))
        work = [(t.name, t.company_type or "", t.website, t.career_url)
                for t in db.scalars(q.order_by(TargetCompany.name)).all() if t.website or t.career_url]
    print(f"Targets to check: {len(work)} ({'saving' if args.add else 'check only, nothing saved'})", flush=True)
    local = threading.local()

    def run(item):
        if not hasattr(local, "s"):
            local.s = make_session(settings.user_agent)
        return item, check(local.s, item[0], item[2], item[3], args.domain_only)

    results = []
    pool = ThreadPoolExecutor(max_workers=max(1, args.workers))
    futures = {pool.submit(run, w): w[0] for w in work}
    pending = set(futures)
    i = 0
    try:
        while pending:
            done, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
            if not done:
                print(f"  ... still checking: {', '.join(futures[f] for f in pending if f.running())}", flush=True)
                continue
            for f in done:
                i += 1
                try:
                    item, r = f.result()
                except Exception as exc:
                    print(f"  {i:>3}/{len(work)} {futures[f][:28]:<28} error: {exc}", flush=True)
                    continue
                results.append((item, r))
                hits = [f"{p} {s} ({n} jobs)" for p, s, n, _ in r["domain"]] + \
                       [f"{p} {s} ({n} jobs{', page says ' + repr(b) if b else ''}) [by name: check]" for p, s, n, b in r["name"]]
                print(f"  {i:>3}/{len(work)} {item[0][:28]:<28} {'; '.join(hits) or '-'}", flush=True)
    except KeyboardInterrupt:
        print("\nStopped (Ctrl+C).", flush=True)
        pool.shutdown(wait=False, cancel_futures=True)
        os._exit(130)
    pool.shutdown(wait=True)

    n_dom = sum(bool(r["domain"]) for _, r in results)
    n_name = sum(bool(r["name"]) for _, r in results)
    print(f"\nFound on the company's own careers host: {n_dom}; by name only (check them): {n_name}; "
          f"nothing: {len(results) - n_dom - n_name}")
    if not args.add:
        print("Check only. Run again with --add to register (or --add --domain-only for the own-host hits only).")
        return 0

    now = datetime.now(timezone.utc)
    added = 0
    with SessionLocal() as db:
        for (name, _, _, _), r in results:
            hits = [(*h, "domain_guess") for h in r["domain"][:1]] + [(*h, "name_guess") for h in r["name"][:1]]
            for provider, slug, n, board_name, via in hits:
                board = db.scalars(select(AtsBoard).where(AtsBoard.provider == provider, AtsBoard.slug == slug)).first()
                reason = ("careers site on the company's own domain (allowed by robots.txt)" if via == "domain_guess"
                          else "found by the company's name: check it is the same company")
                if board:
                    if board.enabled and board.status == "verified":
                        continue  # already fetched (it belongs to another target or company)
                    board.enabled, board.status, board.verify_reason = True, "verified", reason
                    board.open_jobs, board.last_checked_at = n, now
                else:
                    db.add(AtsBoard(provider=provider, slug=slug, company_name=name, board_name=board_name,
                                    status="verified", verify_reason=reason, discovered_via=via, enabled=True,
                                    open_jobs=n, last_checked_at=now))
                added += 1
                print(f"  added {provider} {slug} for {name}")
        db.commit()
        refresh_targets(db)
    print(f"Added {added} boards. Fetch them with: python -m app.ingest.cli <provider>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
