"""Another customer on a draft (invoice, quote): what happens to the prices already on its lines (docs/decisions/0050).

A price belongs to the customer and the currency it was made for. When the customer changes:
- a line priced by the resolver (a list, the base price) is emptied: the resolver prices it for the new customer;
- a price typed by hand is kept when the currency is the same (and reported), dropped when it is not: an amount in CAD
  never becomes the same number in USD. A dropped one the resolver cannot price must be typed (422 required).

Whose prices the lines carry: `cPricedFor` of the request (the screens send the customer their lines were last
calculated for), else the customer stored on the draft: always this one when the request has no lines (the stored lines
are its own). In the second case a price sent that differs from the stored ones was given with the new customer, in its
currency: it is kept as typed. A cPricedFor naming the new customer is not believed blindly: release_unmoved().

Pure functions on lines in the API format (cProduct, dPrice, dDiscountPct, cPriceSource): no database, no Flask.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from powererp.core.errors import AppError
from powererp.core.values import text, to_decimal, unit_cost

from .pricing import MANUAL

Row = dict[str, Any]
PRICED_FOR = "cPricedFor"  # request only, never stored
REPORT = "customerChange"  # answer only, never stored
REPRICED, KEPT, NO_PRICE = "repriced", "kept", "no_price"


def same_code(a: Any, b: Any) -> bool:
    return text(a).upper() == text(b).upper()


def stale(field_: str, payload: Mapping[str, Any], stored: Mapping[str, Any], moved: bool) -> bool:
    """A header field that still has the value of the old customer: not sent, or sent back as it was stored."""
    return field_ not in payload or (moved and same_code(payload.get(field_), stored.get(field_)))


def priced_for(payload: Mapping[str, Any]) -> str:
    """The customer the prices of the request were made for ("": it does not say, or it sends no prices)."""
    return text(payload.get(PRICED_FOR)) if "lines" in payload else ""


def header_changes(before: Mapping[str, Any], after: Mapping[str, Any], fields: Sequence[str]) -> list[Row]:
    """The header fields another customer changed, for the answer (customerChange.header)."""
    pairs = [(f, text(before.get(f)), text(after.get(f))) for f in fields if f in after]
    return [{"cField": f, "before": old, "after": new} for f, old, new in pairs if old != new]


def _stored_line(ln: Mapping[str, Any], i: int, stored: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The stored line this price comes from: the same product at the same price (the one at its place first)."""
    price = to_decimal(unit_cost(ln.get("dPrice")))
    for old in [*stored[i : i + 1], *stored]:
        if (
            text(old.get("dPrice"))
            and same_code(old.get("cProduct"), ln.get("cProduct"))
            and to_decimal(old["dPrice"]) == price
        ):
            return old
    return None


@dataclass
class CustomerChange:
    old: str
    new: str
    currency_from: str
    currency_to: str
    before: dict[int, Row] = field(default_factory=dict)  # line index -> what it had, its kind of price in cPriceSource
    kept: set[int] = field(default_factory=set)
    header: list[Row] = field(default_factory=list)  # header_changes()

    def _drop(self, i: int, ln: Row, source: str) -> None:
        self.before[i] = self._was(ln, source)
        ln["dPrice"], ln["dDiscountPct"] = "", ""

    @staticmethod
    def _was(ln: Mapping[str, Any], source: str) -> Row:
        return {"dPrice": text(ln["dPrice"]), "dDiscountPct": text(ln.get("dDiscountPct")), "cPriceSource": source}

    def release_unmoved(
        self, lines: Sequence[Any], stored: Sequence[Mapping[str, Any]], price_of: Callable[[Row], str]
    ) -> bool:
        """The request says its prices are already the new customer's, in another currency than the stored draft: a
        line that still has exactly its stored price is believed only when it is said to be typed (cPriceSource
        manual): kept and reported. Else it is priced again, unless price_of (the resolver, "" without a price) gives
        that same price. True when a line was touched."""
        for i, ln in enumerate(lines):
            if not isinstance(ln, dict) or not text(ln.get("cProduct")) or not text(ln.get("dPrice")):
                continue
            if _stored_line(ln, i, stored) is None:
                continue
            source = text(ln.get("cPriceSource")) or MANUAL
            try:
                price = price_of(ln)
            except AppError:  # a wrong quantity or unit: said when the line is calculated
                continue
            if price and to_decimal(price) == to_decimal(unit_cost(ln["dPrice"])):
                continue
            if text(ln.get("cPriceSource")) == MANUAL:
                self.before[i] = self._was(ln, source)
                self.kept.add(i)
            else:
                self._drop(i, ln, source)
        return bool(self.before)

    def release(self, lines: Sequence[Any], stored: Sequence[Mapping[str, Any]], declared: bool) -> None:
        """Empty the prices the new customer does not take over (in place). declared: the request said whose prices
        the lines carry (cPricedFor)."""
        for i, ln in enumerate(lines):
            if not isinstance(ln, dict) or not text(ln.get("cProduct")) or not text(ln.get("dPrice")):
                continue
            old = _stored_line(ln, i, stored)
            carried = declared or old is not None
            source = text(ln.get("cPriceSource")) if declared else ""
            source = source or text((old or {}).get("cPriceSource")) or MANUAL  # unknown: never silently replaced
            if not carried or (source == MANUAL and self.currency_from == self.currency_to):
                self.before[i] = self._was(ln, source)
                self.kept.add(i)
            else:
                self._drop(i, ln, source)

    def report(self, lines: Sequence[Mapping[str, Any]], shown: Sequence[int] | None = None) -> Row:
        """What happened to each price, for the answer (customerChange); shown: the lines' numbers on the screen."""
        rows = []
        for i, before in sorted(self.before.items()):
            ln = lines[i]
            action = KEPT if i in self.kept else REPRICED if text(ln.get("dPrice")) else NO_PRICE
            if action == REPRICED and text(ln.get("cPriceSource")) == "":  # a quote line in error (preview)
                action = NO_PRICE
            rows.append(
                {
                    "iLine": shown[i] if shown is not None else i + 1,
                    "cProduct": text(ln.get("cProduct")),
                    "cAction": action,
                    "before": before,
                    "after": {
                        k: "" if action == NO_PRICE else text(ln.get(k))
                        for k in ("dPrice", "dDiscountPct", "cPriceSource")
                    },
                }
            )
        return {
            "cFrom": self.old,
            "cTo": self.new,
            "cCurrencyFrom": self.currency_from,
            "cCurrencyTo": self.currency_to,
            "header": self.header,
            "kept": [r["iLine"] for r in rows if r["cAction"] == KEPT],
            "lines": rows,
        }
