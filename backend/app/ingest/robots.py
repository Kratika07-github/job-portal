"""
robots.txt rules as the standard reads them (RFC 9309, the way Google and Bing apply them).

Python's urllib.robotparser applies the first matching line, so a file like
    User-agent: *
    Disallow: /
    Allow: /api/pcsx
reads as "everything disallowed". RFC 9309 says the longest matching rule wins (Allow wins a tie),
so /api/pcsx is allowed. This module follows the RFC:

  - the group for our user agent is used if there is one, else the "*" group
    (several groups for the same agent are merged)
  - the longest matching Allow/Disallow path wins; on a tie Allow wins
  - "*" matches any characters, "$" ends the path
  - robots.txt answering 4xx (404, 401, 403 ...) = no rules: everything allowed
  - robots.txt not answering (timeout, 5xx) = we do not know: treat as disallowed for now
  - Crawl-delay is read (not in the RFC, but many sites ask for it)
"""

from __future__ import annotations

import re
import threading
import time
from urllib.parse import unquote, urlparse

import requests

TIMEOUT = (8, 20)
MAX_AGE = 6 * 3600


class Rules:
    def __init__(self, rules: list[tuple[bool, str]] | None = None, crawl_delay: float | None = None, state: str = "robots.txt"):
        self.rules = rules or []  # (allow, path pattern)
        self.crawl_delay = crawl_delay
        self.state = state  # "robots.txt" | "no robots.txt" | "no answer"

    def allows(self, url_or_path: str) -> bool:
        if self.state == "no answer":
            return False
        p = urlparse(url_or_path)
        path = (p.path or "/") + (f"?{p.query}" if p.query else "") if p.scheme else url_or_path
        path = unquote(path) or "/"
        best_len, best_allow = -1, True
        for allow, pattern in self.rules:
            if not pattern:
                continue  # "Disallow:" with no path disallows nothing
            if _match(pattern, path):
                n = len(pattern)
                if n > best_len or (n == best_len and allow):
                    best_len, best_allow = n, allow
        return best_allow


def _match(pattern: str, path: str) -> bool:
    regex = "".join(".*" if ch == "*" else ("$" if ch == "$" and i == len(pattern) - 1 else re.escape(ch))
                    for i, ch in enumerate(pattern))
    return re.match(regex, path) is not None


def parse(text: str, agent: str = "*") -> Rules:
    """Rules for `agent` (product token, e.g. "ZiventraBot") from a robots.txt text."""
    agent = agent.lower()
    groups: list[tuple[list[str], list[tuple[bool, str]], float | None]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    delay: float | None = None
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (x.strip() for x in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if not last_was_agent and agents:
                groups.append((agents, rules, delay))
                agents, rules, delay = [], [], None
            agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if not agents:
            continue
        if key in ("allow", "disallow"):
            rules.append((key == "allow", value))
        elif key == "crawl-delay":
            try:
                delay = float(value)
            except ValueError:
                pass
    if agents:
        groups.append((agents, rules, delay))
    mine = [g for g in groups if agent != "*" and any(a != "*" and a in agent for a in g[0])]
    chosen = mine or [g for g in groups if "*" in g[0]]
    merged = [r for g in chosen for r in g[1]]
    delays = [g[2] for g in chosen if g[2] is not None]
    return Rules(merged, max(delays) if delays else None)


class RobotsCache:
    """robots.txt per host, read once and kept for MAX_AGE seconds (thread safe)."""

    def __init__(self, user_agent: str = "Mozilla/5.0", agent_token: str = "*"):
        self.user_agent = user_agent
        self.agent_token = agent_token
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Rules]] = {}

    def rules(self, session: requests.Session | None, host: str) -> Rules:
        host = host.lower()
        with self._lock:
            hit = self._cache.get(host)
            if hit and time.time() - hit[0] < MAX_AGE:
                return hit[1]
        rules = self._load(session, host)
        with self._lock:
            self._cache[host] = (time.time(), rules)
        return rules

    def _load(self, session: requests.Session | None, host: str) -> Rules:
        url = f"https://{host}/robots.txt"
        headers = {"User-Agent": self.user_agent, "Accept": "text/plain,*/*"}
        try:
            if session is None:
                resp = requests.get(url, timeout=TIMEOUT, headers=headers)
            elif hasattr(session, "get"):
                resp = session.get(url, timeout=TIMEOUT, headers=headers)
            else:
                resp = session.request("GET", url, timeout=TIMEOUT, headers=headers)
        except Exception:  # network errors, and anything else odd: we do not know the rules
            return Rules(state="no answer")
        if resp is None:
            return Rules(state="no answer")
        if resp.status_code >= 500 or resp.status_code == 429:
            return Rules(state="no answer")
        if resp.status_code >= 400:
            return Rules(state="no robots.txt")  # RFC 9309: 4xx = no rules
        ctype = (resp.headers.get("Content-Type") or "").lower() if hasattr(resp, "headers") else ""
        text = resp.text or ""
        if "html" in ctype and "<html" in text[:500].lower():
            return Rules(state="no robots.txt")  # a web page instead of robots.txt (e.g. a firewall page)
        return parse(text, self.agent_token)

    def allows(self, session: requests.Session | None, url: str) -> bool:
        return self.rules(session, urlparse(url).netloc).allows(url)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()


DEFAULT = RobotsCache()
