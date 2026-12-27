"""The normalized e-mail, name, phone and NEQ / business number of a customer (docs/decisions/0041 sections 2.2 and
2.4): what the duplicate detection compares. Migration 0056 keeps a frozen copy of normalize_name for the rows that existed before it."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from powererp.core.values import text

LEGAL_SUFFIXES = frozenset({"inc", "ltee", "ltd", "llc"})  # dropped from the normalized name (after the accents)


def normalize_email(value: Any) -> str:
    """The e-mail compared by the duplicate detection: trimmed, lower case."""
    return text(value).strip().lower()


def normalize_name(value: Any) -> str:
    """The name compared by the duplicate detection: lower case, without accents, punctuation and legal suffixes
    (inc, ltée, ltd, llc), spaces collapsed. "Boulangerie Ste-Thérèse Ltée." -> "boulangerie ste therese"."""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text(value)) if not unicodedata.combining(ch))
    words = re.sub(r"[\W_]+", " ", plain.lower()).split()
    return " ".join(w for w in words if w not in LEGAL_SUFFIXES)


# an extension at the end of a phone: "ext 204", "x204", "#204", "poste 204"
EXTENSION = re.compile(r"(?:extension|ext|poste|post|x|#)[\s.:]*\d{1,6}\s*$", re.IGNORECASE)


def normalize_phone(value: Any) -> str:
    """The phone compared by the duplicate detection, of a customer and of a lead (0041 §2.4): its last 10 digits
    without the extension ("+1 (514) 555-0101 ext. 204" -> "5145550101"); what looks like an extension is kept when
    fewer than 7 digits are left before it. Migration 0067 has the same rule in SQL for the existing rows."""
    v = text(value)
    number = re.sub(r"\D", "", EXTENSION.sub("", v))
    return (number if len(number) >= 7 else re.sub(r"\D", "", v))[-10:]


def normalize_business_no(value: Any) -> str:
    """The NEQ / business number compared by the duplicate detection: letters and digits only, upper case
    ("1234 567 890 RT0001" -> "1234567890RT0001")."""
    return re.sub(r"[^0-9A-Za-z]", "", text(value)).upper()
