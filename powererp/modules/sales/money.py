"""The money masters of the sales documents (decision 0041 §7): currencies and payment terms.

- currencies (/api/v1/currencies): ISO 4217 code, names FR / EN, iDecimals (the decimals of an amount in it: line
  amounts, taxes and totals are rounded to them; CAD, USD, EUR = 2). A company without a row for a currency gets the
  standard one (STANDARD_CURRENCIES, else 2 decimals): a company created after the migration needs no seed.
- payment terms (/api/v1/payment-terms): code, descriptions FR / EN, iDays and cBasis: `invoice_date` (due iDays after
  the invoice date) or `end_of_month` (iDays after the last day of the invoice's month). The due date of an invoice is
  computed and stored when it is posted (issued). A term code with no row is looked up in STANDARD_TERMS, then read
  as "N<days>" ("n30" = 30 days); anything else (or no term) is due on the invoice date.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from powererp import schemas as S
from powererp.core.errors import AppError
from powererp.core.http import require
from powererp.core.values import text
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.store import Store

MAX_DECIMALS = 4
MAX_DAYS = 3650

STANDARD_CURRENCIES: list[Row] = [
    {"cCode": "CAD", "cDescFR": "Dollar canadien", "cDescEN": "Canadian dollar", "iDecimals": 2, "lActive": True},
    {"cCode": "USD", "cDescFR": "Dollar américain", "cDescEN": "US dollar", "iDecimals": 2, "lActive": True},
    {"cCode": "EUR", "cDescFR": "Euro", "cDescEN": "Euro", "iDecimals": 2, "lActive": True},
]
STANDARD_TERMS: list[Row] = [
    {
        "cCode": "DUE",
        "cDescFR": "Payable sur réception",
        "cDescEN": "Due on receipt",
        "iDays": 0,
        "cBasis": "invoice_date",
        "lActive": True,
    },
    *(
        {
            "cCode": f"N{days}",
            "cDescFR": f"Net {days} jours",
            "cDescEN": f"Net {days} days",
            "iDays": days,
            "cBasis": "invoice_date",
            "lActive": True,
        }
        for days in (15, 30, 45, 60)
    ),
    {
        "cCode": "EOM30",
        "cDescFR": "Net 30 jours fin de mois",
        "cDescEN": "Net 30 days end of month",
        "iDays": 30,
        "cBasis": "end_of_month",
        "lActive": True,
    },
]
_NET_DAYS = re.compile(r"^N(?:ET)?\s*(\d{1,4})$", re.IGNORECASE)


def standard_currencies() -> list[Row]:
    return [dict(r) for r in STANDARD_CURRENCIES]


def standard_terms() -> list[Row]:
    return [dict(r) for r in STANDARD_TERMS]


def due_date(invoice_date: str, days: int, basis: str = "invoice_date") -> str:
    """The due date (YYYY-MM-DD) of an invoice of that date: `days` after it, or after the end of its month."""
    start = date.fromisoformat(text(invoice_date)[:10])
    if basis == "end_of_month":
        start = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    return (start + timedelta(days=int(days))).isoformat()


class CurrencyService(CrudService):
    def __init__(self, repo: Store, references: ReferenceRegistry):
        super().__init__(repo, S.CURRENCY, S.DEFAULTS["currencies"])
        self.references = references

    def validate(self, row: Row, is_new: bool) -> None:
        row["cCode"] = text(row["cCode"]).upper()
        if not re.fullmatch(r"[A-Z]{3}", row["cCode"]):
            raise AppError("invalid_value", "cCode")
        require(row, "cDescFR")
        if not 0 <= int(row.get("iDecimals") or 0) <= MAX_DECIMALS:
            raise AppError("out_of_range", "iDecimals", detail=f"0-{MAX_DECIMALS}")

    def before_delete(self, row: Row) -> None:
        self.references.check("currency", row["cCode"])

    def _row(self, code: Any) -> Row | None:
        """The company's row of that currency, else the standard one."""
        c = text(code).upper()
        row = self.find(c) if c else None
        return row or next((r for r in STANDARD_CURRENCIES if r["cCode"] == c), None)

    def decimals(self, code: Any) -> int:
        """The decimals of an amount in that currency (2 when it is not known)."""
        row = self._row(code)
        return int(row["iDecimals"]) if row is not None else 2

    def name(self, code: Any, lang: str) -> str:
        """The name of the currency in a language ("" when it is not known)."""
        row = self._row(code) or {}
        return (text(row.get("cDescEN")) if lang == "en" else "") or text(row.get("cDescFR"))


def check_term(
    terms: PaymentTermService | None, code: Any, accepted: Sequence[Any], strict: bool, warnings: list[str]
) -> None:
    """The payment term of a sales document (docs/decisions/0050): a new code must be known, its due date could not be
    calculated (422 unknown_ref/cTermCode; a warning in a preview). accepted: the code already on the document and the
    customer's own, never refused: with an unknown one the document is due on its date (due_date())."""
    c = text(code).upper()
    if terms is None or not c or terms.term(c) is not None:
        return
    if strict and c not in {text(a).upper() for a in accepted}:
        raise AppError("unknown_ref", "cTermCode", detail=text(code))
    if not strict:
        warnings.append(f"unknown_ref: cTermCode ({text(code)})")


class PaymentTermService(CrudService):
    def __init__(self, repo: Store, references: ReferenceRegistry):
        super().__init__(repo, S.PAYMENT_TERM, S.DEFAULTS["payment_terms"])
        self.references = references

    def validate(self, row: Row, is_new: bool) -> None:
        row["cCode"] = text(row["cCode"]).upper()
        require(row, "cDescFR")
        if not 0 <= int(row.get("iDays") or 0) <= MAX_DAYS:
            raise AppError("out_of_range", "iDays", detail=f"0-{MAX_DAYS}")

    def before_delete(self, row: Row) -> None:
        self.references.check("payment_term", row["cCode"])

    def term(self, code: Any) -> Row | None:
        """The term of a code: the company's row, else the standard one, else "N<days>" read as days; None: unknown."""
        c = text(code).upper()
        if not c:
            return None
        row = self.find(c) or next((r for r in STANDARD_TERMS if r["cCode"] == c), None)
        if row is None and (m := _NET_DAYS.match(c)):
            row = {"cCode": c, "iDays": int(m.group(1)), "cBasis": "invoice_date"}
        return row

    def due_date(self, code: Any, invoice_date: str) -> str:
        """The due date of an invoice of that date with that term (no term or an unknown one: the invoice date)."""
        row = self.term(code)
        if row is None:
            return due_date(invoice_date, 0)
        return due_date(invoice_date, int(row.get("iDays") or 0), text(row.get("cBasis")) or "invoice_date")
