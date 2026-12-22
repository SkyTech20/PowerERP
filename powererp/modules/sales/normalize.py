"""The normalized e-mail and name of a customer (docs/decisions/0041 section 2.2): what the duplicate detection
compares. Migration 0056 keeps a frozen copy of normalize_name for the rows that existed before it."""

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
