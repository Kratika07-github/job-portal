"""
English-only filter (JOBS_ENGLISH_ONLY, on by default): jobs written in another language are not stored.
It applies to the sources in ENGLISH_ONLY_SOURCES (default "personio,teamtailor"; "*" = every source).

Ziventra places India-based people with clients abroad: a job written in German, Swedish, French ... nearly
always needs that language, so it is not stored. The check is a small rule set, no external service:
  - mostly non-Latin letters (Cyrillic, Arabic, CJK, ...)                        -> not English
  - common short words of each language are counted in the title and the start of the description;
    English is kept when it scores at least ENGLISH_SHARE of the strongest other language
    (a posting in English and German is kept)
  - too little text to tell (e.g. a title only)                                   -> kept, unless the title
    carries the German "(m/w/d)" marker
Skipped jobs are remembered in skipped_jobs (source + ID), so the next runs do not open their pages again;
those rows are kept SKIPPED_KEEP_DAYS days.

  python -m app.ingest.language --text "Wir suchen eine Entwicklerin (m/w/d)"
  python -m app.ingest.language --count              # stored jobs that are not in English, per source
  python -m app.ingest.language --delete             # delete them (asks nothing: run --count first)
"""

from __future__ import annotations

import argparse
import re

ENGLISH_SHARE = 0.6
MIN_HITS = 4
SAMPLE = 1500
SKIPPED_KEEP_DAYS = 14

# short, frequent words; words that are also common in English are left out (a, in, on, is, for, do, I, me ...)
WORDS = {
    "en": "the and to of with you we our are as be will this your at or an from have by that it who team "
          "experience work about what join looking skills role us they their can must should within across",
    "de": "und der die das mit für wir sie ist ein eine zu von auf den im bei dein deine ihre unser unsere oder "
          "auch werden als nicht dich uns sich wird sind kenntnisse aufgaben erfahrung",
    "fr": "et le la les des un une pour avec vous nous est dans du sur votre nos au ce qui sont être vos poste "
          "expérience",
    "es": "y el la los las de del un una para con es que por nuestro tu se como su al nuestra puesto experiencia",
    "it": "e il la le di un una per con che è del della nel sono siamo tuo nostro nostra esperienza",
    "pt": "e o os de do da um uma para com em que é nosso você na experiência",
    "nl": "en de het een van voor met je wij jij op te zijn ons onze als bij ervaring werken",
    "sv": "och att det som en för med på är vi du av till har ett vår dig om inom erfarenhet arbeta söker",
    "no": "og å det som en med på er vi du av til har et vår deg om erfaring jobbe søker",
    "da": "og det som en med på er vi du af til har et vores dig om erfaring arbejde søger",
    "fi": "ja että ei se olla sinä meidän kanssa tai työ kokemusta haemme",
    "pl": "w na z że jest się dla nie oraz jako doświadczenie praca",
}
SETS = {lang: frozenset(words.split()) for lang, words in WORDS.items()}
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_GERMAN_TITLE = re.compile(r"\((?:m|w|d|x|f|div)\s*/\s*(?:m|w|d|x|f|div)\s*/\s*(?:m|w|d|x|f|div)\)", re.I)


def _non_latin_share(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if ord(c) > 0x024F) / len(letters)


def scores(text: str) -> dict[str, int]:
    words = [w.lower() for w in _WORD.findall(text or "")]
    return {lang: sum(1 for w in words if w in s) for lang, s in SETS.items()}


def detect(title: str | None, description: str | None = None) -> str | None:
    """'en', another language code, 'other' (non-Latin script) or None (too little text to tell)."""
    title = title or ""
    text = f"{title}\n{(description or '')[:SAMPLE]}"
    if _non_latin_share(text) > 0.3:
        return "other"
    s = scores(text)
    best_other = max((n, lang) for lang, n in s.items() if lang != "en")
    if s["en"] + best_other[0] < MIN_HITS:
        if _GERMAN_TITLE.search(title) and "(m/f/d)" not in title.lower():
            return "de"
        return None
    if s["en"] >= ENGLISH_SHARE * best_other[0]:
        return "en"
    return best_other[1]


def is_english(row: dict) -> bool:
    return detect(row.get("title"), row.get("description")) in ("en", None)


def main() -> int:
    parser = argparse.ArgumentParser(description="English-only filter: test a text, or count / delete stored jobs.")
    parser.add_argument("--text")
    parser.add_argument("--count", action="store_true")
    parser.add_argument("--delete", action="store_true")
    args = parser.parse_args()
    if args.text:
        print(detect(args.text, args.text), scores(args.text))
        return 0
    if not (args.count or args.delete):
        parser.error("choose --text, --count or --delete")
    from collections import Counter

    from sqlalchemy import delete, select

    from app.db import SessionLocal
    from app.models import Job

    with SessionLocal() as db:
        bad: list[int] = []
        per_source: Counter = Counter()
        for jid, source, title, desc in db.execute(select(Job.id, Job.source, Job.title, Job.description)).yield_per(2000):
            if detect(title, desc) not in ("en", None):
                bad.append(jid)
                per_source[source] += 1
        for source, n in per_source.most_common():
            print(f"  {source:<20} {n}")
        print(f"Jobs not in English: {len(bad)}")
        if args.delete and bad:
            for i in range(0, len(bad), 1000):
                db.execute(delete(Job).where(Job.id.in_(bad[i:i + 1000])), execution_options={"synchronize_session": False})
            db.commit()
            print(f"Deleted {len(bad)} jobs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
