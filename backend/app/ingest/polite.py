"""
Polite fetching for every fetch run: robots.txt checked on each run and its Crawl-delay kept.

    from app.ingest.polite import polite_session
    session = polite_session(user_agent, log)      # use it like requests.Session

Every request first looks at the robots.txt of its host (read once per host, kept 6 hours, see app.ingest.robots):

  - Crawl-delay: requests to that host are spaced at least that many seconds apart, across all threads
    (capped at CRAWL_DELAY_MAX_SECONDS; 0 switches the spacing off).
  - Disallowed URL, depending on ROBOTS_MODE:
        log      (default) the request goes ahead; the first disallowed URL of each host is logged
        enforce  the request is not sent: RobotsDisallowed is raised (the board / source counts as failed)
        off      robots.txt is not read at all (no spacing either)
  - robots.txt that does not answer (timeout, 5xx) never stops a request here: connectors that need a strict check
    (SmartRecruiters, Working Nomads, HN Hiring) keep their own.

Start with "log", read the fetch logs for "[robots]" lines for a few runs, then set ROBOTS_MODE=enforce.
Nothing here changes what a connector parses or stores.
"""

from __future__ import annotations

import threading
import time
from typing import Callable
from urllib.parse import urlparse

import requests

from app.ingest.robots import RobotsCache

MODES = ("log", "enforce", "off")


class RobotsDisallowed(requests.RequestException):
    """robots.txt does not allow this URL (ROBOTS_MODE=enforce)."""


_lock = threading.Lock()
_next_at: dict[str, float] = {}  # host -> earliest time of the next request (time.monotonic)
_logged: set[tuple[str, str]] = set()  # (host, what) already logged in this process
_robots: dict[str, RobotsCache] = {}  # one cache per user agent, shared by all sessions


def _cache(user_agent: str) -> RobotsCache:
    with _lock:
        if user_agent not in _robots:
            _robots[user_agent] = RobotsCache(user_agent=user_agent)
        return _robots[user_agent]


def _once(host: str, what: str) -> bool:
    with _lock:
        if (host, what) in _logged:
            return False
        _logged.add((host, what))
        return True


def wait_turn(host: str, delay: float, sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic) -> float:
    """Keep requests to one host `delay` seconds apart (all threads). Returns the seconds waited."""
    if delay <= 0:
        return 0.0
    with _lock:
        now = clock()
        start = max(now, _next_at.get(host, 0.0))
        _next_at[host] = start + delay
    wait = start - now
    if wait > 0:
        sleep(wait)
    return max(wait, 0.0)


class PoliteSession(requests.Session):
    def __init__(self, user_agent: str, mode: str = "log", max_delay: float = 10.0,
                 log: Callable[[str], None] = print):
        super().__init__()
        self.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        self.mode = mode if mode in MODES else "log"
        self.max_delay = max(0.0, float(max_delay))
        self.log = log
        self.robots = _cache(user_agent)

    def request(self, method, url, *args, **kwargs):  # every get / post / head goes through here
        if self.mode != "off" and isinstance(url, str) and url.startswith("http"):
            self._before(url)
        return super().request(method, url, *args, **kwargs)

    def _before(self, url: str) -> None:
        host = (urlparse(url).netloc or "").lower()
        if not host or host.endswith("/robots.txt"):
            return
        try:
            rules = self.robots.rules(None, host)  # a plain request: never loops back into this session
        except Exception:  # reading robots.txt must never break a fetch
            return
        if rules.state == "robots.txt" and not rules.allows(url):
            path = urlparse(url).path or "/"
            if self.mode == "enforce":
                if _once(host, "blocked"):
                    self.log(f"[robots] {host}: robots.txt disallows {path}: not fetched (ROBOTS_MODE=enforce)")
                raise RobotsDisallowed(f"robots.txt of {host} disallows {path}")
            if _once(host, "disallowed"):
                self.log(f"[robots] {host}: robots.txt disallows {path} (fetched anyway: ROBOTS_MODE=log)")
        delay = min(rules.crawl_delay or 0.0, self.max_delay)
        if delay > 0:
            if _once(host, "delay"):
                self.log(f"[robots] {host}: Crawl-delay {rules.crawl_delay:g}s, requests spaced {delay:g}s apart")
            wait_turn(host, delay)


def polite_session(user_agent: str, log: Callable[[str], None] = print) -> PoliteSession:
    """A session with the ROBOTS_MODE / CRAWL_DELAY_MAX_SECONDS settings."""
    from app.config import get_settings

    s = get_settings()
    return PoliteSession(user_agent, mode=s.robots_mode, max_delay=s.crawl_delay_max_seconds, log=log)
