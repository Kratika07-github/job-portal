"""
What a press release is about (Agent 4 news; 2 Dec). Pure: text in, {"headline", "kind", "family"} out.

Used on the EX-99 exhibit of an SEC 8-K (app/demand/edgar.py): companies attach their press release there. The
headline decides; the first paragraph is read only when the headline says nothing. Kinds are the P score's
(app/demand/project.py):

    contract_award   "awarded", "wins", "selected by ... contract", "task order"
    acquisition      "acquire", "acquisition", "merger"
    migration        "migration", "modernization", "digital transformation"
    expansion        "expands", "opens new", "new delivery center", "to hire 500"
    funding          "raises $..", "series B", "funding round"
    material_agreement   "partnership", "strategic alliance", "collaboration" (an agreement, not yet work)
    product_launch   "launches", "unveils", "introduces", "now available"
    leadership_change    "appoints", "names ... chief", "steps down"

Never news for sales (kind None, whatever else the headline says): earnings and results, dividends, buybacks,
offerings of notes or shares, conference calls, shareholder meetings, investor days, guidance.

The skill area comes from the headline (else the first paragraph) when exactly one is named (ServiceNow, Salesforce,
SAP, Dynamics, Workday/Oracle, security, data, AI, cloud, testing), else None: company-wide.
"""

from __future__ import annotations

import html
import re

HEADLINE_MAX = 200
LEAD_CHARS = 1500

NOT_NEWS = re.compile(
    r"\b(?:financial results|(?:first|second|third|fourth|1st|2nd|3rd|4th)[- ]quarter|q[1-4]\b|fiscal (?:year|20\d\d)"
    r"|earnings|results of operations|dividend|share repurchase|buyback|stock split|(?:senior )?notes? offering"
    r"|offering of|pricing of|priced|public offering|conference call|webcast|annual (?:general )?meeting"
    r"|shareholder meeting|investor day|guidance|outlook|repurchas\w*|credit (?:facility|agreement)|revolving"
    r"|term loan|loan agreement|indenture|refinanc\w*|debt"
    # medicine: approvals and trials are not IT work
    r"|fda|(?:regulatory|traditional|accelerated|marketing) approval|clinical|phase (?:1|2|3|i{1,3})|topline|pivotal)\b",
    re.I)

KINDS = [(kind, re.compile(p, re.I)) for kind, p in (
    ("funding", r"\b(?:raises?|raised|closes?|secures?|secured)\b[^.]{0,60}\b(?:funding|financing round|series [a-f]"
                r"|seed round|growth (?:equity|investment)|venture)\b|\bseries [a-f] (?:funding|round|financing)\b"),
    ("contract_award", r"\b(?:awarded|award of|wins?|won|selected (?:by|as|to)|secures?|secured|lands?|landed|chosen by)"
                       r"\b[^.]{0,80}\b(?:contract|task order|idiq|bpa|engagement|deal)\b"
                       r"|\b(?:contract|task order) (?:award|win)\b"
                       r"|\b(?:receives?|received|wins?|won|secures?|secured|books?|booked)\b[^.]{0,40}\b(?:new )?"
                       r"(?:order|purchase order|deal)s?\b"),
    ("acquisition", r"\b(?:acquires?|acquired|acquiring|acquisition|to acquire|merger|merge with|combine with)\b"),
    ("migration", r"\b(?:migrat\w+|moderniz\w+|modernis\w+|digital transformation|cloud transformation"
                  r"|move[sd]? to (?:the )?cloud|go-live|goes live)\b"),
    ("expansion", r"\b(?:expands?|expanded|expanding|expansion|opens? (?:a |an |its )?new|inaugurates?"
                  r"|new (?:office|offices|facility|delivery cent(?:er|re)|innovation (?:hub|cent(?:er|re))|campus"
                  r"|headquarters)|(?:to )?(?:hire|hiring|add|create) [\d,]+ (?:new )?(?:jobs|employees|people|roles))\b"),
    ("material_agreement", r"\b(?:partnership|partners? with|partnered|strategic (?:alliance|agreement|collaboration)"
                           r"|collaborat\w+ with|teams? up with|signs? (?:a |an )?(?:definitive |multi-year )?agreement"
                           r"|memorandum of understanding)\b"),
    ("product_launch", r"\b(?:launch(?:es|ed)?|unveils?|unveiled|introduces?|introduced|debuts?"
                       r"|(?:general|now) availab\w+)\b"),
    ("leadership_change", r"\b(?:appoints?|appointed|names? [^.]{0,60}\b(?:chief|ceo|cfo|cio|cto|president|head of)"
                          r"|named (?:chief|ceo|cfo|cio|cto|president)|steps? down|to retire|retirement of"
                          r"|leadership transition)\b"),
)]

FAMILIES = [(re.compile(p, re.I), fam) for p, fam in (
    (r"\bservice\s?now\b", "servicenow"), (r"\bsalesforce\b", "salesforce"), (r"\bsap\b|\bs/4\s?hana\b", "sap"),
    (r"\bdynamics\s?365\b|\bpower\s?platform\b|\bpower\s?apps\b", "microsoft_dynamics_power"),
    (r"\bworkday\b|\boracle\b|\bpeoplesoft\b|\bpega\b|\bguidewire\b", "enterprise_apps"),
    (r"\bcyber\s?security\b|\bzero\s?trust\b|\bsecurity operations\b|\bsoc\b", "security"),
    (r"\bdata\s?(?:platform|warehouse|lake|lakehouse|analytics|management|engineering)\b|\betl\b|\bsnowflake\b"
     r"|\bdatabricks\b", "data_engineering"),
    (r"\bmachine learning\b|\bartificial intelligence\b|\b(?:gen)?ai\b|\bagentic\b", "data_science_ai"),
    (r"\bcloud\b|\bdevops\b|\bdevsecops\b|\bkubernetes\b|\baws\b|\bazure\b|\bgoogle cloud\b", "devops_cloud"),
    (r"\b(?:software|application) (?:testing|qa)\b|\bquality assurance\b", "qa_testing"),
)]

# lines that come before the headline in an exhibit: exhibit labels, logos, contacts, "for immediate release"
BOILERPLATE = re.compile(
    r"^(?:exhibit\b|ex-?99|press release|news release|for immediate release|for release|media (?:contact|relations)"
    r"|investor (?:contact|relations)|contacts?:|source:|logo|page \d|\(?nyse|\(?nasdaq|[\w.+-]+@[\w-]+\.\w"
    r"|\+?[\d(][\d\s().-]{7,}$|www\.|https?://"
    # a 6-K's cover page
    r"|securities and exchange commission|washington,? d\.?c|form 6-k|report of foreign (?:private )?issuer|pursuant to rule"
    r"|(?:the |under the )?securities exchange act|inside information:?\s*$"
    r"|under the securities exchange act|for the month of|commission file number|\(?exact name|\(?translation of"
    r"|\(?address of|indicate by check mark|form 20-f|form 40-f|signatures?\b|yes\b|no\b|by:|name:|title:|date:)", re.I)
DATELINE = re.compile(r"--\s*\(?(?:business wire|globe ?newswire|pr ?newswire|accesswire|marketwired)\)?\s*--"
                      r"|^[A-Z][A-Za-z .,&'-]{2,60},?\s+(?:[A-Z][a-z]+\.?\s+){0,3}(?:[\u2013\u2014:-]\s*)?"
                      r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2},? \d{4}", re.I)
_BLOCK = re.compile(r"<\s*(?:/p|br\s*/?|/div|/tr|/h\d|/li|/title|/td)\s*>", re.I)
_TAG = re.compile(r"<[^>]+>")


def text_lines(raw: str) -> list[str]:
    """HTML or plain text -> non-empty lines (blocks become lines; entities decoded; spaces collapsed)."""
    raw = re.sub(r"(?is)<(script|style|head)\b.*?</\1\s*>", " ", raw or "")
    raw = _BLOCK.sub("\n", raw)
    raw = html.unescape(_TAG.sub(" ", raw)).replace("\xa0", " ")
    raw = re.sub(r"[\u200b-\u200f\ufeff]", "", raw)  # zero-width characters
    return [ln for ln in (re.sub(r"\s+", " ", x).strip(" *\u2022\u25cf\u2610\u2612\u2611-") for x in raw.splitlines())
            if ln]


def headline_and_lead(raw: str) -> tuple[str | None, str]:
    lines = text_lines(raw)
    # a 6-K's cover page ends with the "Form 20-F / Form 40-F" check box: the news starts after it
    cover = [i for i, ln in enumerate(lines[:80])
             if re.search(r"form 40-f|form 20-f|regulation s-t|indicate by check mark", ln, re.I)]
    if cover:
        lines = lines[cover[-1] + 1:]
    head, at = None, 0
    for i, ln in enumerate(lines[:40]):
        if DATELINE.search(ln):
            break
        if BOILERPLATE.search(ln) or len(ln.split()) < 4 or len(ln) < 20:
            continue
        head, at = ln, i
        # a headline whose start sits on its own short line ("CrowdStrike to" / "Acquire Zscaler, ...")
        prev = lines[i - 1] if i else ""
        if (prev and len(prev.split()) < 4 and not BOILERPLATE.search(prev) and not DATELINE.search(prev)
                and (prev.split()[-1].islower() or head[:1].islower())):
            head = f"{prev} {head}"
        # a headline broken over two lines ("... Repurchase of 8 Million Shares Directly from" / "Its Founder")
        while at + 1 < len(lines) and len(head) < HEADLINE_MAX:
            nxt = lines[at + 1]
            last = head.split()[-1]
            if DATELINE.search(nxt) or BOILERPLATE.search(nxt) or not (last.islower() or nxt[:1].islower()):
                break
            head, at = f"{head} {nxt}", at + 1
        head = head[:HEADLINE_MAX]
        break
    lead = " ".join(lines[at + 1:at + 30])[:LEAD_CHARS] if head else " ".join(lines[:30])[:LEAD_CHARS]
    # the lead starts after the dateline ("NEW YORK, Dec. 1, 2026 -- (BUSINESS WIRE) --")
    m = DATELINE.search(lead)
    if m:
        lead = lead[m.end():]
    return head, lead


def family_of(text: str | None) -> str | None:
    hits = {fam for rx, fam in FAMILIES if rx.search(text or "")}
    return hits.pop() if len(hits) == 1 else None


def kind_of(text: str | None) -> str | None:
    if not text or NOT_NEWS.search(text):
        return None
    return next((kind for kind, rx in KINDS if rx.search(text)), None)


def classify(raw: str) -> dict:
    head, lead = headline_and_lead(raw)
    if head and NOT_NEWS.search(head):
        return {"headline": head, "kind": None, "family": None}
    first = re.split(r"(?<=[a-z0-9)])\.\s", lead, maxsplit=1)[0] if lead else ""  # the first sentence
    kind = kind_of(head) or kind_of(first)
    family = (family_of(head) or family_of(first)) if kind else None
    return {"headline": head, "kind": kind, "family": family}
