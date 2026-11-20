"""Turn a company name into likely ATS board slugs, and compare names."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Words that are usually not part of a board slug
SUFFIXES = {
    "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company", "gmbh", "plc",
    "sa", "ag", "bv", "nv", "pvt", "private", "pte", "srl", "oy", "ab", "as", "the",
    "technologies", "technology", "tech", "labs", "group", "holdings", "software", "solutions", "systems",
}


def _ascii_words(name: str) -> list[str]:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return [w for w in text.split() if w]


def normalize_name(name: str | None) -> str:
    """'Bask Health, Inc.' -> 'bask health'  (used for comparing names)."""
    if not name:
        return ""
    words = [w for w in _ascii_words(name) if w not in SUFFIXES]
    return " ".join(words) or " ".join(_ascii_words(name))


def slug_candidates(name: str | None, max_candidates: int = 3) -> list[str]:
    """Most likely slugs first: 'Bask Health Inc' -> ['baskhealth', 'bask-health', 'baskhealthinc']."""
    if not name:
        return []
    all_words = _ascii_words(name)
    core = [w for w in all_words if w not in SUFFIXES] or all_words
    if not core:
        return []
    candidates = ["".join(core), "-".join(core), "".join(all_words), "-".join(all_words)]
    out: list[str] = []
    for c in candidates:
        if len(c) >= 2 and c not in out:
            out.append(c)
    return out[:max_candidates]


def name_similarity(a: str | None, b: str | None) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def normalize_title(title: str | None) -> str:
    return " ".join(_ascii_words(title or ""))


def verify_board(company: str, our_titles: list[str], board_name: str | None, board_titles: list[str]) -> tuple[str, str]:
    """
    Decide whether a board found by slug really belongs to this company.
    Returns (status, reason): status is 'verified' or 'unverified'.
    """
    if board_name:
        score = name_similarity(company, board_name)
        if score >= 0.85:
            return "verified", f"board name '{board_name}' matches (similarity {score:.2f})"
    ours = {normalize_title(t) for t in our_titles if t}
    theirs = {normalize_title(t) for t in board_titles if t}
    common = ours & theirs
    if common:
        example = sorted(common)[0]
        return "verified", f"{len(common)} job title(s) match, e.g. '{example}'"
    if board_name:
        return "unverified", f"board name '{board_name}' differs and no job titles match"
    if not theirs:
        return "unverified", "board has no open jobs to compare"
    return "unverified", "no job titles match ours"
