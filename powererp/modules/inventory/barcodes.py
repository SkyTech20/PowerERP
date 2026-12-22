"""Barcodes of the products (decision 0041 §3): GTIN-8, GTIN-12 (UPC-A), GTIN-13 (EAN) and GTIN-14, with their check
digit. No rule here, only the arithmetic; ProductService refuses a wrong one (422 invalid_value/cUPC)."""

from __future__ import annotations

from typing import Any

from powererp.core.values import text

GTIN_LENGTHS = (8, 12, 13, 14)


def normalize(code: Any) -> str:
    """The barcode as stored: the spaces typed between the groups of digits left out."""
    return "".join(text(code).split())


def check_digit(body: str) -> int:
    """The GS1 check digit of the digits before it: weights 3, 1, 3... from the right, then up to the next ten."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def is_gtin(code: str) -> bool:
    """True for 8, 12, 13 or 14 digits whose last one is the check digit of the others."""
    return code.isascii() and code.isdigit() and len(code) in GTIN_LENGTHS and int(code[-1]) == check_digit(code[:-1])
