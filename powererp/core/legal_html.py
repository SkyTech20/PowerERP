"""The HTML of the legal policies (docs/decisions/0038 section 4b): one sanitizer, used on publish and again when a
text is served, and the text helpers of the policies (placeholders, the effective date).

sanitize(html) keeps an allowlist only (nh3): p, h1-h4, ul, ol, li, strong, em, a (href http / https / mailto only),
table, thead, tbody, tr, td, th, br, hr. Everything else goes: <script> and <style> with their content, every other
tag (its text is kept), every attribute but the href of a link, comments. It never raises: on any error it returns
the text escaped (shown as plain text, never as HTML).

Placeholders: any text in brackets (`[LEGAL NAME]`, `[ADDRESS]`...) is a placeholder the operator still has to fill,
except EFFECTIVE_DATE, which is replaced by the effective date of the version, in the text's language, at preview
and at publish. Same rule as static/js/legal.js placeholdersOf().
"""

from __future__ import annotations

import html
import logging
import re
from datetime import date

import nh3

logger = logging.getLogger(__name__)

TAGS = frozenset(
    {
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "ul",
        "ol",
        "li",
        "strong",
        "em",
        "a",
        "table",
        "thead",
        "tbody",
        "tr",
        "td",
        "th",
        "br",
        "hr",
    }
)
ATTRIBUTES = {"a": {"href"}}
URL_SCHEMES = frozenset({"http", "https", "mailto"})
EFFECTIVE_DATE = "[EFFECTIVE DATE]"
PLACEHOLDER = re.compile(r"\[[^\[\]<>\n]{1,80}\]")
MONTHS = {
    "fr": (
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}


def escaped(text: str) -> str:
    """The text as plain text inside a paragraph (what is served when the sanitizer fails)."""
    return f"<p>{html.escape(text or '')}</p>"


def sanitize(content: str | None) -> str:
    """The HTML of a policy with only the allowed tags and attributes; never raises (escaped text on error)."""
    raw = content if isinstance(content, str) else ""
    try:
        return nh3.clean(
            raw,
            tags=set(TAGS),
            attributes={k: set(v) for k, v in ATTRIBUTES.items()},
            url_schemes=set(URL_SCHEMES),
            link_rel="noopener noreferrer",
            strip_comments=True,
        )
    except Exception:  # never a 500 for a text: shown escaped
        logger.exception("PowerERP legal: the sanitizer failed, the text is served escaped")
        return escaped(raw)


def placeholders(content: str | None) -> list[str]:
    """The placeholders of a text, once each, in the order of the text ([EFFECTIVE DATE] is not one)."""
    out: list[str] = []
    for m in PLACEHOLDER.finditer(content or ""):
        if m.group(0) != EFFECTIVE_DATE and m.group(0) not in out:
            out.append(m.group(0))
    return out


def date_text(day: date, locale: str) -> str:
    """A day written in the language of the text: "1er mars 2027", "March 1, 2027"."""
    if locale == "en":
        return f"{MONTHS['en'][day.month - 1]} {day.day}, {day.year}"
    first = "1er" if day.day == 1 else str(day.day)
    return f"{first} {MONTHS['fr'][day.month - 1]} {day.year}"


def with_effective_date(content: str | None, day: date, locale: str) -> str:
    """The text with every [EFFECTIVE DATE] replaced by the day, in the text's language."""
    return (content or "").replace(EFFECTIVE_DATE, date_text(day, locale))
