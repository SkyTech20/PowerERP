"""The calculator of the sales documents (decision 0041 §7.2): one set of rules for the invoices and credit notes
today, the quotes and orders later. Pure functions on Decimal: no database, no Flask.

- net price = price x (1 - discount % / 100): the discount comes before the tax;
- line amount = quantity x net price, rounded half up (decision 0004) to the decimals of the document's currency;
- each tax of each line is rounded half up on that line's amount (a compound tax on the amount plus the taxes before
  it); the tax of a code on the document, and every total, is a sum of rounded line values.

Fixture (QA-06): 12 x 100.00 less 10 % = 1,080.00; GST 5 % = 54.00; QST 9.975 % = 107.73; total 1,241.73.
Rounding per line may differ by a cent from rounding the total of a tax group (the rule before 0041): the client
chose per line. Posted documents keep the figures they were posted with.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from powererp.core.values import round_half_up, to_decimal

ZERO = Decimal(0)
DEFAULT_DECIMALS = 2


@dataclass(frozen=True)
class TaxRate:
    """One tax of a tax group at a date (TaxCalculator.rates gives them in their order)."""

    code: str
    rate: Decimal  # percent
    kind: str = ""
    compound: bool = False  # on the amount plus the taxes before it

    @classmethod
    def of(cls, row: Mapping[str, Any]) -> TaxRate:
        """From a row of TaxCalculator.rates (cTaxCode, dRate, cKind, lCompound)."""
        return cls(
            str(row["cTaxCode"]), to_decimal(row["dRate"]), str(row.get("cKind") or ""), bool(row.get("lCompound"))
        )


@dataclass(frozen=True)
class CalcLine:
    """What the totals need of a line: its quantity and price (the gross, for the discount total), its amount
    (already rounded, see line_amount) and its tax group ("" = no tax)."""

    qty: Any
    price: Any
    amount: Any
    group: str = ""


@dataclass
class TaxTotal:
    group: str
    code: str
    kind: str
    rate: Decimal
    base: Decimal = ZERO
    tax: Decimal = ZERO


@dataclass
class Totals:
    gross: Decimal  # the lines before their discounts (quantity x price, not rounded)
    sub_total: Decimal  # the sum of the rounded line amounts
    discount_total: Decimal  # gross - sub_total, rounded
    tax_total: Decimal
    total: Decimal
    taxes: list[TaxTotal] = field(default_factory=list)  # per tax group and code, by group then the group's order
    bases: dict[str, Decimal] = field(default_factory=dict)  # the amount of the lines of each tax group


def round_money(value: Any, decimals: int = DEFAULT_DECIMALS) -> Decimal:
    """An amount rounded half up (away from zero) to the currency's decimals."""
    return round_half_up(value, decimals)


def money_text(value: Any, decimals: int = DEFAULT_DECIMALS) -> str:
    """An amount as the API answers it: "1241.73" (2 decimals), "1242" (0 decimals)."""
    return f"{round_money(value, decimals):.{decimals}f}"


def net_price(price: Any, discount_pct: Any) -> Decimal:
    """The price after the line's discount (not rounded: the amount is rounded, not the unit price)."""
    return to_decimal(price) * (1 - to_decimal(discount_pct) / 100)


def line_amount(qty: Any, price: Any, discount_pct: Any, decimals: int = DEFAULT_DECIMALS) -> Decimal:
    """Quantity x net price, rounded half up to the currency's decimals."""
    return round_money(to_decimal(qty) * net_price(price, discount_pct), decimals)


def line_taxes(
    base: Any, rates: Sequence[TaxRate], decimals: int = DEFAULT_DECIMALS
) -> list[tuple[TaxRate, Decimal, Decimal]]:
    """The taxes of one line: [(rate, base, tax)], each tax rounded half up; a compound tax is charged on the amount
    plus the taxes before it."""
    amount_ = to_decimal(base)
    charged = ZERO
    out: list[tuple[TaxRate, Decimal, Decimal]] = []
    for r in rates:
        on = amount_ + (charged if r.compound else ZERO)
        tax = round_money(on * r.rate / 100, decimals)
        charged += tax
        out.append((r, on, tax))
    return out


def document_totals(
    lines: Iterable[CalcLine],
    rates_of: Callable[[str], Sequence[TaxRate]],
    decimals: int = DEFAULT_DECIMALS,
) -> Totals:
    """The totals of a document. rates_of(group): the taxes of a tax group (called once per group; it decides what a
    missing group or rate means: an error, or a warning and no tax)."""
    gross = sub = ZERO
    bases: dict[str, Decimal] = {}
    known: dict[str, Sequence[TaxRate]] = {}
    found: dict[tuple[str, str], TaxTotal] = {}
    for ln in lines:
        gross += to_decimal(ln.qty) * to_decimal(ln.price)
        value = to_decimal(ln.amount)
        sub += value
        if not ln.group:
            continue
        bases[ln.group] = bases.get(ln.group, ZERO) + value
        if ln.group not in known:
            known[ln.group] = rates_of(ln.group)
        for r, on, tax in line_taxes(value, known[ln.group], decimals):
            key = (ln.group, r.code.upper())
            total = found.get(key)
            if total is None:
                total = found[key] = TaxTotal(ln.group, r.code, r.kind, r.rate)
            total.base += on
            total.tax += tax
    order = sorted(bases)
    taxes = [t for g in order for t in found.values() if t.group == g]
    tax_total = sum((t.tax for t in taxes), ZERO)
    return Totals(
        gross=gross,
        sub_total=sub,
        discount_total=round_money(gross - sub, decimals),
        tax_total=tax_total,
        total=sub + tax_total,
        taxes=taxes,
        bases=bases,
    )


# the short name of a Canadian sales tax on a document, (French, English): "TPS" / "GST", "TVQ" / "QST" ...
SHORT_TAX_NAMES = {"gst": ("TPS", "GST"), "hst": ("TVH", "HST"), "qst": ("TVQ", "QST"), "pst": ("TVP", "PST")}
_TAX_CODE_KINDS = {"TPS": "gst", "GST": "gst", "TVH": "hst", "HST": "hst", "TVQ": "qst", "QST": "qst"}
_TAX_CODE_KINDS.update({"TVP": "pst", "PST": "pst"})


def tax_label(code: Any, lang: str, row: Mapping[str, Any] | None = None) -> str:
    """The name of a tax on a document in its language (fr / en): a known Canadian tax by its short name (FR "TPS" /
    "TVQ", EN "GST" / "QST"), from its code (TPS, GST, TVQ, QST, TVH, HST, TVP, PST) or the tax code's kind (gst,
    hst; pst in Quebec is the QST); any other tax by its description in the language (cDescEN / cDescFR), else
    its code. row: the tax code's row (cKind, cJurisdiction, cDescFR, cDescEN) when known."""
    c = str(code or "").strip()
    r = row or {}
    kind = _TAX_CODE_KINDS.get(c.upper(), "")
    if not kind:
        kind = str(r.get("cKind") or "").lower()
        if kind == "pst" and str(r.get("cJurisdiction") or "").upper() == "QC":
            kind = "qst"
    en = lang == "en"
    if kind in SHORT_TAX_NAMES:
        return SHORT_TAX_NAMES[kind][1 if en else 0]
    desc = (r.get("cDescEN") if en else "") or r.get("cDescFR") or ""
    return str(desc).strip() or c
