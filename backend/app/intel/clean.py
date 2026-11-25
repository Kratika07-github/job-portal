"""
JD cleaning (Agent 2, step 1): HTML -> plain text, then drop the boilerplate that is not about the job
(EEO / equal-opportunity statements, benefits lists, privacy notices). Standard library only.

    clean_text(raw)          -> plain text, one line per paragraph or list item
    split_sections(text)     -> [(heading, body)], heading "" for text before the first heading
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "table"}

# Paragraphs that start like this are boilerplate, not job content.
BOILERPLATE = re.compile(
    r"^(?:"
    r".{0,40}\b(?:is an? |are an? )?equal (?:employment )?opportunit|"
    r"we are an equal|eeo\b|e-verify|"
    r"we (?:do not|don't) discriminate|.{0,60}without regard to (?:race|color|religion)|"
    r"reasonable accommodation|if you (?:need|require) (?:a |an )?accommodation|"
    r"pay transparency|privacy (?:notice|policy)|by applying,? you|"
    r"applicants? (?:must be|will be) (?:considered|required) .{0,40}background check"
    r")",
    re.IGNORECASE,
)

BENEFIT_HEADINGS = re.compile(
    r"^(?:what we offer|our benefits|benefits(?: and perks| & perks)?|perks(?: and benefits| & benefits)?|"
    r"why (?:join|work)|life at |about us|about the company|who we are|our culture)\b",
    re.IGNORECASE,
)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")
            if tag == "li":
                self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(raw: str) -> str:
    if "<" not in raw:
        return html.unescape(raw)
    parser = _TextParser()
    parser.feed(raw)
    parser.close()
    return "".join(parser.parts)


KNOWN_HEADING = re.compile(
    r"^(?:#+\s*)?(?:requirements?|qualifications?|(?:minimum|basic|preferred|required|desired|additional) (?:qualifications?|skills?|experience)|"
    r"nice[- ]to[- ]haves?|good to have|bonus(?: points)?|preferred|must[- ]haves?|skills?(?: (?:and|&) experience)?|"
    r"responsibilities|key responsibilities|duties|what you(?:'ll| will) do|what you(?:'ll| will)? bring|what you need|what we(?:'re| are) looking for|"
    r"who you are|about (?:you|the role|the job|the team|us|the company)|the role|role overview|job description|overview|"
    r"benefits|perks|what we offer|compensation|location|technical skills|tech stack|education)\s*:?$",
    re.IGNORECASE,
)


def _is_heading(line: str) -> bool:
    """A short line ending with ':', a known heading ('Nice to have'), or written like a title ('Key Skills')."""
    s = line.strip().rstrip(":").strip()
    if not s or len(s) > 60 or s.startswith("- "):
        return False
    if line.strip().endswith(":") or KNOWN_HEADING.match(s):
        return True
    words = s.split()
    return 2 <= len(words) <= 6 and not s.endswith(".") and (s.isupper() or all(w[:1].isupper() for w in words if w.isalpha()))


def clean_text(raw: str | None) -> str:
    """Plain text without HTML or boilerplate; '' when there is no description."""
    if not raw:
        return ""
    text = html_to_text(raw).replace("\r", "\n").replace(" ", " ").replace("•", "\n- ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    out: list[str] = []
    in_benefits = False
    for ln in lines:
        if not ln:
            continue
        if _is_heading(ln):
            in_benefits = bool(BENEFIT_HEADINGS.match(ln.lstrip("#* ").strip()))
            if in_benefits:
                continue
        elif in_benefits:
            continue
        if BOILERPLATE.match(ln.lstrip("- ")):
            continue
        out.append(ln)
    return "\n".join(out)


def split_sections(text: str) -> list[tuple[str, str]]:
    """[(heading, body)] in order; text before the first heading has heading ''."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for ln in text.split("\n"):
        if _is_heading(ln):
            sections.append((ln.strip().rstrip(":").strip(), []))
        else:
            sections[-1][1].append(ln)
    return [(h, "\n".join(body)) for h, body in sections if body or h]
