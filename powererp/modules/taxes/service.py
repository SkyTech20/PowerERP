"""Taxes: tax codes with their rate history, tax groups (the codes charged together) and the tax calculation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from powererp import schemas as S
from powererp.core.errors import AppError
from powererp.core.http import require
from powererp.core.values import amount, number, quantity, round_half_up, text, to_decimal, today
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.store import Store


def rate_on(tax: Row, on: str | None = None) -> float | None:
    """The rate (percent) valid at a date: the rate line with the latest start date that applies."""
    on = on or today()
    valid = [
        r
        for r in tax.get("lines", [])
        if (r.get("dStartDate") or "0000") <= on and (not r.get("dEndDate") or r["dEndDate"] >= on)
    ]
    if not valid:
        return None
    return number(max(valid, key=lambda r: r.get("dStartDate") or "")["dRate"])


class TaxCodeService(CrudService):
    line_schema = S.TAX_RATE

    def __init__(self, repo: Store, references: ReferenceRegistry):
        super().__init__(repo, S.TAX_CODE, S.DEFAULTS["tax_codes"])
        self.references = references
        references.register("gl_account", self.uses_gl_account)

    def uses_gl_account(self, code: str) -> bool:
        """A GL account is the account of the tax collected or recoverable of a tax code."""
        c = text(code).upper()
        return bool(c) and any(
            c in (text(t.get("cGLCollected")).upper(), text(t.get("cGLRecoverable")).upper())
            for t in self.repo.all(lines=False)
        )

    def keep_line(self, line: Row) -> bool:
        return bool(line["dRate"] != "" or line["dStartDate"])

    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cDescFR")
        for i, ln in enumerate(row.get("lines", []), 1):
            if ln["dRate"] == "":
                raise AppError("required", "lines", detail=f"line {i}: rate")
            if ln["dEndDate"] and ln["dStartDate"] and ln["dEndDate"] < ln["dStartDate"]:
                raise AppError("invalid_dates", "lines", detail=f"line {i}")
        row.setdefault("lines", []).sort(key=lambda r: r.get("dStartDate") or "")

    def view(self, row: Row, full: bool = True) -> Row:
        rate = rate_on(row)
        return {**row, "dCurrentRate": "" if rate is None else quantity(rate)}

    def before_delete(self, row: Row) -> None:
        self.references.check("tax_code", row["cCode"])


class TaxGroupService(CrudService):
    line_schema = S.TAX_GROUP_LINE

    def __init__(self, repo: Store, codes: TaxCodeService, references: ReferenceRegistry):
        super().__init__(repo, S.TAX_GROUP, S.DEFAULTS["tax_groups"])
        self.codes = codes
        self.references = references
        references.register("tax_code", self.uses_tax_code)

    def uses_tax_code(self, code: str) -> bool:
        return any(
            str(ln.get("cTaxCode") or "").upper() == code.upper() for g in self.list() for ln in g.get("lines", [])
        )

    def keep_line(self, line: Row) -> bool:
        return bool(line["cTaxCode"])

    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cDescFR")
        for i, ln in enumerate(row.get("lines", []), 1):
            tax = self.codes.find(ln["cTaxCode"])
            if tax is None:
                raise AppError("unknown_ref", "lines", detail=f"line {i}: {ln['cTaxCode']}")
            ln["cTaxCode"] = tax["cCode"]
            ln["iSeq"] = ln["iSeq"] or i
        row["lines"] = sorted(row.get("lines", []), key=lambda ln: ln["iSeq"])

    def view(self, row: Row, full: bool = True) -> Row:
        names = [ln["cTaxCode"] for ln in sorted(row.get("lines", []), key=lambda ln: ln["iSeq"])]
        return {**row, "cTaxList": " + ".join(names) if names and row.get("cTreatment") == "taxable" else ""}

    def before_delete(self, row: Row) -> None:
        self.references.check("tax_group", row["cCode"])


class TaxCalculator:
    """Taxes of an amount for a tax group at a date. A compound tax is calculated on the amount plus the taxes
    before it (tax on tax); groups that are not "taxable" (exempt, zero-rated) charge nothing. Amounts in Decimal,
    each tax rounded half up to the cent (docs/decisions/0004).

    A tax of a taxable group without a rate at that date (or a code that no longer exists) is never charged as 0
    silently: strict=True raises AppError("no_tax_rate", "lines", detail="GROUP: CODE date"); otherwise the result
    lists it in "warnings" (the preview of a screen) and charges nothing for it (docs/decisions/0013)."""

    def __init__(self, codes: TaxCodeService, groups: TaxGroupService):
        self.codes = codes
        self.groups = groups

    def rates(self, group_code: str, on: str | None = None, strict: bool = False) -> Row | None:
        """The taxes a group charges at a date, in their order: {"cTaxGroup", "cTreatment", "dDate", "rates":
        [{"tax" (the tax code's row), "cTaxCode", "cKind", "dRate" (Decimal), "lCompound"}], "warnings"?}; no rate for
        a group that is not taxable. None: no such group. A missing rate: see the class (strict / warnings). The
        sales documents round the tax of each line with these (powererp/modules/sales/calc.py, decision 0041)."""
        group = self.groups.find(group_code)
        if group is None:
            return None
        on = on or today()
        out: list[Row] = []
        warnings: list[str] = []
        if group.get("cTreatment") == "taxable":
            for ln in sorted(group.get("lines", []), key=lambda ln: ln["iSeq"]):
                tax = self.codes.find(ln["cTaxCode"])
                rate = rate_on(tax, on) if tax else None
                if tax is None or rate is None:
                    missing = f"{group['cCode']}: {ln['cTaxCode']} {on}"
                    if strict:
                        raise AppError("no_tax_rate", "lines", detail=missing)
                    warnings.append(missing)
                    continue
                out.append(
                    {
                        "tax": tax,
                        "cTaxCode": tax["cCode"],
                        "cKind": tax.get("cKind", ""),
                        "dRate": to_decimal(rate),
                        "lCompound": bool(ln.get("lCompound")),
                    }
                )
        result: Row = {"cTaxGroup": group["cCode"], "cTreatment": group.get("cTreatment"), "dDate": on, "rates": out}
        if warnings:
            result["warnings"] = warnings
        return result

    def calc(self, group_code: str, base_amount: Any, on: str | None = None, strict: bool = False) -> Row | None:
        found = self.rates(group_code, on, strict)
        if found is None:
            return None
        base_amount = round_half_up(base_amount, 2)
        out: list[Row] = []
        total = Decimal(0)
        for r in found["rates"]:
            tax = r["tax"]
            base = base_amount + (total if r["lCompound"] else Decimal(0))
            value = round_half_up(base * r["dRate"] / 100, 2)
            total += value
            recoverable = to_decimal(tax.get("dRecoverablePct")) if text(tax.get("dRecoverablePct")) else 100
            out.append(
                {
                    "cTaxCode": tax["cCode"],
                    "cKind": tax.get("cKind", ""),
                    "dRate": quantity(r["dRate"]),
                    "dBase": amount(base),
                    "dTax": amount(value),
                    "cGLCollected": tax.get("cGLCollected", ""),
                    "cGLRecoverable": tax.get("cGLRecoverable", ""),
                    "dRecoverable": amount(value * to_decimal(recoverable) / 100),
                }
            )
        result: Row = {
            "cTaxGroup": found["cTaxGroup"],
            "cTreatment": found["cTreatment"],
            "dDate": found["dDate"],
            "dAmount": amount(base_amount),
            "taxes": out,
            "dTotalTax": amount(total),
            "dTotal": amount(base_amount + total),
        }
        if found.get("warnings"):
            result["warnings"] = found["warnings"]
        return result
