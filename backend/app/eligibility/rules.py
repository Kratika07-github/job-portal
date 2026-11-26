"""
Extra text patterns Agent 3 needs on top of Agent 2's intel (app.intel.rules).

Agent 2 already finds: work model, eligible countries, engagement, restrictions (citizenship, clearance,
W2 only, no C2C, no agencies, local only, onsite required, work authorization, no sponsorship) and
contracting openness (C2C ok, vendors welcome). Here only what Agent 2 does not cover:
export control, regulated data, travel, timezone overlap, contractor openness, strong "anywhere".
"""

from __future__ import annotations

import re

from app.intel.rules import _first  # (match, quote) helper, same quote format as Agent 2

# legal: hard no for an offshore team
EXPORT_CONTROL = re.compile(r"\bitar\b|\bear\b-controlled|export[- ]controlled|export control (?:laws|regulations)|"
                            r"\bu\.?s\.? persons?\b(?! data)", re.I)
# legal: offshore may be possible, a person must check
REGULATED = {
    "hipaa_phi": re.compile(r"\bhipaa\b|\bphi\b|protected health information", re.I),
    "fedramp_gov": re.compile(r"\bfedramp\b|\bcjis\b|\birs (?:pub(?:lication)?\s*)?1075\b|\bfisma\b|federal (?:agency|government) client", re.I),
    "data_residency": re.compile(r"data (?:must )?(?:remain|stay|reside) (?:in|within) (?:the )?(?:us|u\.s\.|united states|uk|eu)|"
                                 r"(?:no|not) offshore|onshore only|offshore (?:is )?not (?:allowed|permitted)", re.I),
}
# delivery notes
TRAVEL = re.compile(r"\btravel (?:is )?(?:required|expected|up to|of up to)|\b\d{1,2}\s*%\s*travel|willing(?:ness)? to travel|"
                    r"travel to (?:client|customer) sites?", re.I)
TIMEZONE = re.compile(r"\b(?:est|edt|cst|cdt|mst|pst|pdt|et|ct|pt|gmt|bst|cet|eastern|central|pacific|mountain)\b"
                      r"(?:\s*(?:time|hours|business hours|time ?zone))|"
                      r"\boverlap(?:ping)? (?:with|of)?\s*(?:\d+\s*hours?|.{0,20}(?:hours|time ?zone))|"
                      r"\b(?:us|u\.s\.|uk|european) (?:business )?hours\b|\btime ?zone\b", re.I)
# engagement: open to contractors (Agent 2 has c2c_accepted / vendors_welcome)
CONTRACTORS_OK = re.compile(r"\bcontractors? (?:are )?welcome|open to (?:contractors|freelancers|agencies|vendors)|"
                            r"\bfreelancers? (?:are )?welcome|\bb2b (?:contract|basis)|\bcontractor basis\b|"
                            r"\bdeel\b|\bremote\.com\b|\bglobal contractor", re.I)
# geography: "worldwide" said about the job, not about the company ("a worldwide leader")
STRONG_ANYWHERE = re.compile(
    r"(?:remote|work|hire|hiring|candidates?|apply|based|located|live|team members?)\W+(?:\w+\W+){0,4}?"
    r"(?:worldwide|anywhere|globally|any country|any location|any time ?zone)|"
    r"(?:worldwide|anywhere|global(?:ly)?)\W+(?:\w+\W+){0,2}?(?:remote|candidates|applicants|hiring)|"
    r"anywhere in the world|work from anywhere", re.I)
# "India" said about the job (hiring / remote / based), not a region in the company blurb ("offices across Asia-Pacific")
STRONG_INDIA = re.compile(
    r"\bindia\b|\bindian\b|"
    r"(?:remote|work|hire|hiring|candidates?|apply|based|located|live|team members?)\W+(?:\w+\W+){0,4}?(?:apac|asia(?:[- ]pacific)?)\b|"
    r"\b(?:apac|asia(?:[- ]pacific)?)\W+(?:\w+\W+){0,2}?(?:remote|candidates|applicants|hiring|based)", re.I)
# "anywhere" limited to the company's own countries ("any country in which we have a physical presence")
LIMITED_ANYWHERE = re.compile(r"any (?:country|location|state|region)\W+(?:\w+\W+){0,2}?(?:in which|where)\W+(?:\w+\W+){0,3}?"
                              r"(?:have|has|operate|are registered|is registered|presence|entity|entities|office)", re.I)
# privacy / application boilerplate: an engagement word there says nothing about this job
BOILERPLATE = re.compile(r"personal (?:information|data)|privacy|as applicable|evaluate your application|"
                         r"equal (?:employment )?opportunity|applicants? for employment", re.I)
INDIA_PLACE = re.compile(r"\bindia\b|\b(?:bengaluru|bangalore|pune|hyderabad|chennai|mumbai|noida|gurugram|gurgaon|kolkata|ahmedabad)\b", re.I)
INDIA_TEXT = re.compile(r"\bindia\b|\bindian\b|\bapac\b|\basia(?:[- ]pacific)?\b|\bist\b", re.I)
WORLD_TEXT = re.compile(r"\bworldwide\b|\banywhere\b|\bglobal(?:ly)?\b|\bany country\b|\binternational\b", re.I)


def find(pattern: re.Pattern, text: str) -> str | None:
    """Quote around the first match, or None."""
    _m, q = _first(pattern, text)
    return q
