"""Purchasing rules: purchase orders, receptions, supplier invoices, billing and document numbering.

The records keep the PowerWARE shape that SkyAI reads (see repository.py): a purchase order is a detail
(ttPOheader + ttPOdetail) and, while not fully invoiced, an "unbilled" record; a reception likewise.
The services build the screens' views from them and apply the rules when they change.

Amounts are computed in Decimal and rounded once (decision 0004); the quantities of the lines keep up to 4
decimals, like the stock. A flow that checks a status and then writes locks the document first (decision 0003).
The statuses of a supplier invoice and what each one allows: decision 0008.
What an invoice bills (its quantities), what is on order, the currencies and the versions (iVersion): decision 0047.

The GL account, cost center and project of a line (cGL, cCC1, cCC2, cProject) that are empty are filled from its
product when the document is saved or calculated, from any path (screens, SkyAI, replenishment): a reception line
first from its PO line, an invoice line first from its reception line, then its PO line (decision 0026). A value
sent is never replaced.
"""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from powererp.core import versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.values import boolean, decimal_text, money, now, number, quantity, text, to_decimal, today, unit_cost
from powererp.schemas import DEFAULT_MATCH_TOLERANCE_PCT

from . import matching
from . import repository as repo
from .taxes import PurchaseTaxes

Row = dict[str, Any]
Rows = list[Row]  # (a module-level alias: inside the classes, "list" is the list() method)
Warnings = list[str]  # the taxes without a rate at the date (purchasing/taxes.py)
NameOf = Callable[[str], str]
Quantities = list[tuple[str, str]]
Matches = list[Row | None]  # the match of each line of an invoice (matching.match_lines)
logger = logging.getLogger(__name__)
ACCOUNT_FIELDS = ("cGL", "cCC1", "cCC2", "cProject")  # the accounting of a line (decision 0026)


class FillAccounts(Protocol):
    """LineAccounts.fill of the ledger (decision 0026): the empty account fields of the lines from their sources,
    then their product."""

    def __call__(
        self,
        lines: Iterable[Any],
        product_field: str,
        use: str,
        sources: Callable[[Row], Iterable[Mapping[str, Any] | None]] | None = None,
    ) -> None: ...


def _accounts(ln: Mapping[str, Any]) -> Row:
    return {f: text(ln.get(f)) for f in ACCOUNT_FIELDS}


def _first_by_product(lines: Iterable[Row], field: str) -> dict[str, Row]:
    """PRODUCT -> its first line (the PO line of a reception line, the reception line of an invoice line)."""
    out: dict[str, Row] = {}
    for ln in lines:
        code = text(ln.get(field)).upper()
        if code and code not in out:
            out[code] = ln
    return out


def _copy_lines(p: Row) -> Rows:
    """The lines of a payload, each a new dict (the fill changes them; the caller's payload stays as sent)."""
    return [dict(ln) if isinstance(ln, dict) else ln for ln in p.get("lines") or []]


DEFAULT_COMPANY = "MA2"  # PowerWARE company of the demo data
EPS = 1e-9
DEFAULT_TOLERANCE = Decimal(DEFAULT_MATCH_TOLERANCE_PCT)  # price tolerance of the 3-way match, % (decision 0024)


def _total(qty: Any, unit: Any) -> str:
    """Amount of a line: quantity x unit cost, in Decimal, rounded half up to 2 decimals."""
    return money(to_decimal(qty) * to_decimal(unit))


def po_line_kept(ln: Any) -> bool:
    """A line of a PO payload that is saved (and taxed): a product code or a description; an empty line is dropped."""
    return isinstance(ln, dict) and bool(text(ln.get("cProductcode")) or text(ln.get("cProductDesc")))


def rec_line_kept(ln: Any) -> bool:
    """A line of a reception payload that is saved (and taxed): an item code or a description."""
    return isinstance(ln, dict) and bool(text(ln.get("CodeArticle")) or text(ln.get("Description")))


# A PO number typed on a screen or sent to /api/purchase-orders: letters, digits, "-", "_" and "." (not first), up to
# 30 characters; a "/" or a ".." would make /api/purchase-orders/<cPO> unreachable (the numbers given by the ERP and
# the demo data are digits)
PO_NUMBER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,29}")


def _po_line_values(ln: Row) -> tuple[str, Decimal, Decimal]:
    return (
        text(ln.get("cProductcode")).upper(),
        to_decimal(ln.get("dQuantity"), "lines"),
        to_decimal(ln.get("dUnitCost"), "lines"),
    )


def check_po_values(p: Row, cpo: str | None = None, saved: Iterable[Row] = ()) -> None:
    """The values of a PO payload of the API (create / update): its number (when given) is a PO_NUMBER (422
    invalid_value/cPO) and the lines a save keeps have no negative quantity or unit cost (422 negative/lines,
    detail "line <n>: <field>", n counted on the lines sent). `saved`: the lines of the PO before an update; a line
    sent unchanged (same product, quantity and unit cost) is not checked, so a PO saved before the rule (e.g. by
    apCreatePO.p) still saves. The web services (apCreatePO.p) and the replenishment call save() and are not
    checked here."""
    if cpo is not None and (not PO_NUMBER.fullmatch(cpo) or ".." in cpo):
        raise AppError("invalid_value", "cPO")
    before = {_po_line_values(ln) for ln in saved}
    for i, ln in enumerate(p.get("lines") or [], start=1):
        if not po_line_kept(ln) or _po_line_values(ln) in before:
            continue
        for field in ("dQuantity", "dUnitCost"):
            if to_decimal(ln.get(field), "lines") < 0:
                raise AppError("negative", "lines", detail=f"line {i}: {field}")


CURRENCY = re.compile(r"[A-Z]{3}")


def currency_code(value: Any, field: str) -> str:
    """A currency typed ("usd" -> "USD"); "" when empty; 422 invalid_value/<field> when it is not a code."""
    code = text(value).upper()
    if code and not CURRENCY.fullmatch(code):
        raise AppError("invalid_value", field)
    return code


def _same(a: Any, b: Any) -> bool:
    return text(a).upper() == text(b).upper()


def int_or_none(value: Any) -> int | None:
    """An invoice number given as text or number (?inv= of the routes); None when there is none."""
    s = text(value)
    return int(s) if s.isdigit() else None


BRANCH_PREFIXED = r"(?:[A-Z0-9]{1,6}-)?"  # the doc_prefix of a branch in front of a number (branches.doc_prefix)


class DocumentNumbering:
    """Next number of each document type (doc_sequences, row locked until the end of the transaction).

    The series is the company's (one legal entity, one series: docs/decisions/0038 section 3). A branch may have a
    doc_prefix, put in front of the numbers given as text in that branch ("MTL-" + "000123"): prefix() gives it,
    number_of() reads the number of a document back whatever its branch prefix."""

    def __init__(self, prefix: Callable[[int | None], str] | None = None) -> None:
        self._prefix = prefix

    def next(self, doc_type: str, start: int = 1, minimum: int | None = None) -> int:
        return repo.next_number(doc_type, start=start, minimum=minimum)

    def peek(self, doc_type: str, start: int = 1) -> int:
        """The next number of a document type without taking it (a preview: someone may take it first)."""
        return repo.peek_number(doc_type, start=start)

    def prefix(self, branch_id: int | None = None) -> str:
        """The text in front of the numbers: "MTL-" when the branch has the doc_prefix MTL. branch_id: the branch the
        document belongs to (a sales invoice numbered when it is posted); None: the branch of the work being done (a
        PO, numbered when it is created)."""
        p = self._prefix(branch_id) if self._prefix is not None else ""
        return f"{p}-" if p else ""

    @staticmethod
    def number_of(no: Any, lead: str = "") -> int | None:
        """The number of a document number given as text: "123", "MTL-123" (a branch prefix), lead + "45" with
        lead = "NC-" ("NC-45", "MTL-NC-45"); None for another text (typed by hand)."""
        found = re.fullmatch(BRANCH_PREFIXED + re.escape(lead) + r"(\d+)", text(no))
        return int(found.group(1)) if found else None

    def set_next(self, doc_type: str, value: int) -> None:
        repo.set_next_number(doc_type, value)


# ---------------------------------------------------------------------- purchase orders

PO_HEADER_TEXT = ("cSupplierCode", "cSupplierName", "cBuyerCode", "cBuyerName", "cApplicantCode", "dOrderDate")


def unbilled_po_record(cpo: str, det: Row) -> Row:
    """The unbilled record of a PO rebuilt from its detail (the PO is open again: getUnbilledPO.p lists it)."""
    h = det.get("ttPOheader", {})
    return {
        "COMPANY": det.get("COMPANY", DEFAULT_COMPANY),
        "cPO": cpo,
        "dCreationDate": text(h.get("dOrderDate")) or today(),
        "cSupplierName": text(h.get("cSupplierName")),
        "cSupplierCode": text(h.get("cSupplierCode")),
        "lBlanketOrder": False,  # po_set_unbilled puts back the flag the PO had
    }


# Who closed the remainder of a PO (cClosedReason, decision 0047): a person, or the ERP (migration 0069, the lists of a data
# set: nothing of it was put in the stock, it is supposed received)
CLOSED_BY_USER = "user"
AUTO_CLOSED = ("migration", "import")


class PurchaseOrderService:
    def __init__(self, supplier_name: NameOf, numbering: DocumentNumbering, references: Any = None) -> None:
        self.supplier_name = supplier_name
        self.numbering = numbering
        # the ReferenceRegistry: what refers to a PO ("purchase_order": receptions, invoices) blocks a delete and a
        # change of its quantities (set by the module; None in the unit tests)
        self.references = references
        # the TPS / TVQ of the server (decision 0023), set by the module; None: the taxes are kept as given
        self.taxes: PurchaseTaxes | None = None
        # set by the module (decision 0026): the empty accounts of the lines from their product (LineAccounts.fill),
        # and the check of the accounts of the lines typed on the screen (AccountingCheck); None in the unit tests
        self.fill_accounts: FillAccounts | None = None
        self.check_lines: Callable[[list[Row]], None] | None = None
        # set by the module: the supplier of a code (None when unknown); None in the unit tests: not checked
        self.find_supplier: Callable[[str], Row | None] | None = None
        # the company's currency, set by the module: a new PO without one takes it
        self.company_currency: Callable[[], str] = lambda: "CAD"

    def _check_supplier(self, code: Any) -> None:
        """The supplier of a PO saved through the API exists (422 unknown_ref/cSupplierCode)."""
        if self.find_supplier is not None and self.find_supplier(text(code)) is None:
            raise AppError("unknown_ref", "cSupplierCode")

    def with_accounts(self, p: Row) -> Row:
        """The payload with the empty GL account, cost center and project of its lines filled from their product
        (decision 0026); the payload given is not changed."""
        lines = _copy_lines(p)
        if self.fill_accounts is not None:
            self.fill_accounts([ln for ln in lines if po_line_kept(ln)], "cProductcode", "purchase")
        return {**p, "lines": lines}

    def _checked(self, p: Row) -> Row:
        """with_accounts, then the accounts of the lines checked (the screens: unknown or inactive -> 422). A line a
        save drops is not checked, and the others keep their number in the error detail."""
        p = self.with_accounts(p)
        if self.check_lines:
            self.check_lines([ln if po_line_kept(ln) else {} for ln in p.get("lines") or []])
        return p

    @staticmethod
    def view(cpo: str, records: tuple[Row | None, Row | None]) -> Row | None:
        """The screen's view of a PO from its PowerWARE records (detail, unbilled)."""
        det, unb = records
        if det is None and unb is None:
            return None
        h = (det or {}).get("ttPOheader", {})
        lines = []
        for ln in (det or {}).get("ttPOdetail", []):
            lines.append(
                {
                    "cUnique": text(ln.get("cUnique")),
                    "cProductcode": text(ln.get("cProductcode")),
                    "cProductDesc": text(ln.get("cProductDesc")),
                    "dQuantity": text(ln.get("dQuantity")),
                    "dUnitCost": text(ln.get("dUnitCost")),
                    "dTotalAmount": text(ln.get("dTotalAmount")) or _total(ln.get("dQuantity"), ln.get("dUnitCost")),
                    **_accounts(ln),
                }
            )
        sub = text(h.get("dSubTotal")) or money(sum((to_decimal(ln["dTotalAmount"]) for ln in lines), Decimal(0)))
        return {
            "cPO": cpo,
            "COMPANY": (det or unb or {}).get("COMPANY", DEFAULT_COMPANY),
            "dCreationDate": text((unb or {}).get("dCreationDate")) or text(h.get("dOrderDate")),
            "cSupplierCode": text(h.get("cSupplierCode")) or text((unb or {}).get("cSupplierCode")),
            "cSupplierName": text(h.get("cSupplierName")) or text((unb or {}).get("cSupplierName")),
            "cBuyerCode": text(h.get("cBuyerCode")),
            "cBuyerName": text(h.get("cBuyerName")),
            "cApplicantCode": text(h.get("cApplicantCode")),
            "dDueDate": text(h.get("dDueDate")),
            "cReference": text(h.get("cReference")),
            "cSource": text(h.get("cSource")),
            "cDevise": text(h.get("cDevise")),  # empty: a PO older than its currency (decision 0047)
            "lClosed": boolean(h.get("lClosed")),
            "cClosedReason": text(h.get("cClosedReason")),  # CLOSED_BY_USER, or how the ERP closed it (AUTO_CLOSED)
            "lBlanketOrder": boolean((unb or {}).get("lBlanketOrder")),
            "lUnbilled": unb is not None,
            "dSubTotal": sub,
            "dFreight": text(h.get("dFreight")),
            "dGST": text(h.get("dGST")),
            "dPST": text(h.get("dPST")),
            "dTotalAmount": text(h.get("dTotalAmount"))
            or money(sum((to_decimal(h.get(f)) for f in ("dFreight", "dGST", "dPST")), to_decimal(sub))),
            "lines": lines,
            "lineCount": len(lines),
        }

    def find(self, cpo: str) -> Row | None:
        return self.view(cpo, repo.po_get(cpo))

    def get(self, cpo: str) -> Row:
        """The PO for the form: with its version (iVersion) and lToReceive (something of it is still on order)."""
        view = self.find(cpo)
        if view is None:
            raise NotFound()
        view[versioning.FIELD] = repo.po_version(cpo)
        view["lToReceive"] = any(q > 0 for q in repo.on_order(cpo=cpo).values())
        return view

    def exists(self, cpo: str) -> bool:
        """A PO with that number in the company, also in a branch the caller cannot use (the number is unique in the
        company: a new PO may not take it)."""
        return repo.po_exists(cpo)

    def list(self) -> Rows:
        return [v for no, det, unb in repo.po_all() if (v := self.view(no, (det, unb))) is not None]

    def lookup(self, args: Mapping[str, str] | None = None) -> tuple[Rows, int]:
        """The POs; args supplier: only that supplier's (ignoring case), as a supplier invoice or a reception
        with its supplier picked needs. No supplier: every PO (picking one fills the supplier)."""
        supplier = text((args or {}).get("supplier")).lower()
        rows = [p for p in self.list() if not supplier or text(p["cSupplierCode"]).lower() == supplier]
        return [{"code": p["cPO"], "label": p["cSupplierName"]} for p in rows], 20

    def create(self, payload: Row, recalc_taxes: bool = False) -> Row:
        """A new PO. recalc_taxes=True (the screens, /api/purchase-orders): the TPS / TVQ are the server's
        (with_taxes); False (the PowerERP web services, SkyAI): the ones given are kept."""
        require(payload, "cPO", "cSupplierCode")
        cpo = text(payload["cPO"])
        check_po_values(payload, cpo)
        if self.exists(cpo):
            raise AppError("duplicate", "cPO", 409)
        self._check_supplier(payload["cSupplierCode"])
        currency_code(payload.get("cDevise"), "cDevise")
        # it waits for its invoice (only billing changes it), and for its goods
        payload = {**self._checked(payload), "lUnbilled": True, "lClosed": False}
        self.save(cpo, self.with_taxes(payload) if recalc_taxes else payload, filled=True)
        return self.get(cpo)

    def with_taxes(self, p: Row, warnings: Warnings | None = None) -> Row:
        """The payload with the TPS / TVQ (dGST / dPST) calculated by the server from its supplier, lines, freight
        and date (purchasing/taxes.py, decision 0023), whatever it sent. The date is the one the screen edits
        (dCreationDate), else dOrderDate, else today; the PO is saved with that date as its order date, so the
        taxes stored and the date stored agree. A tax without a rate at that date is added to `warnings`."""
        if self.taxes is None:
            return p
        lines = [
            (text(ln.get("cProductcode")), _total(ln.get("dQuantity"), ln.get("dUnitCost")))
            for ln in p.get("lines") or []
            if po_line_kept(ln)
        ]
        on = text(p.get("dCreationDate")) or text(p.get("dOrderDate")) or today()
        gst, pst = self.taxes.of_lines(text(p.get("cSupplierCode")), lines, to_decimal(p.get("dFreight")), on, warnings)
        out = {**p, "dGST": money(gst), "dPST": money(pst)}
        if text(p.get("dCreationDate")):
            out["dOrderDate"] = on
        return out

    def calc(self, payload: Row) -> Row:
        """The PO of a screen with the server's taxes and totals, nothing saved (POST /api/purchase-orders/calc): the
        lines are returned as sent, in the same order; the totals count the lines a save keeps (po_line_kept).
        taxWarnings: the taxes without a rate at the date (not charged, decision 0013)."""
        warnings: Warnings = []
        out = self.with_taxes(self.with_accounts(dict(payload)), warnings)
        sub = sum(
            (
                to_decimal(_total(ln.get("dQuantity"), ln.get("dUnitCost")))
                for ln in out.get("lines") or []
                if po_line_kept(ln)
            ),
            Decimal(0),
        )
        extras = sum((to_decimal(out.get(f)) for f in ("dFreight", "dGST", "dPST")), Decimal(0))
        out.update({"dSubTotal": money(sub), "dTotalAmount": money(sub + extras), "taxWarnings": warnings})
        return out

    def _referenced(self, cpo: str) -> bool:
        return self.references is not None and self.references.is_used("purchase_order", cpo)

    @staticmethod
    def _quantities(lines: Iterable[Row]) -> Quantities:
        """What a PO orders: (PRODUCT, quantity) of its lines, sorted (the order of the lines does not matter)."""
        return sorted(
            (text(ln.get("cProductcode")).upper(), quantity(to_decimal(ln.get("dQuantity"))))
            for ln in lines
            if text(ln.get("cProductcode")) or text(ln.get("cProductDesc"))
        )

    def update(self, cpo: str, payload: Row, recalc_taxes: bool = False, if_match: str | None = None) -> Row:
        """Save a PO (409 stale_version when the version sent is not the current one, decision 0047). A payload of only
        lClosed (and iVersion) closes the remainder of the PO, what will not be received any more, or opens it again;
        nothing else is written. Once a reception or a supplier invoice refers to it, its products and quantities are kept
        (409 po_in_use): the receptions and the invoices were checked against them. Prices, dates and the other
        header fields may still change. recalc_taxes: as create()."""
        if not repo.po_lock(cpo):
            raise NotFound()
        current = self.get(cpo)
        versioning.check(current, versioning.expected(payload, if_match))
        if "lClosed" in payload and not set(payload) - {"lClosed", versioning.FIELD}:
            self.update_header(cpo, self._closing(boolean(payload["lClosed"])))
            return self.get(cpo)
        require(payload, "cSupplierCode")
        currency = currency_code(payload.get("cDevise"), "cDevise")
        check_po_values(payload, saved=current["lines"])
        if not _same(payload.get("cSupplierCode"), current["cSupplierCode"]):
            self._check_supplier(payload["cSupplierCode"])  # a PO kept with its supplier of before is not refused
        if self._referenced(cpo):
            if self._quantities(payload.get("lines") or []) != self._quantities(current["lines"]):
                raise AppError("po_in_use", "lines", 409)
            if not _same(payload.get("cSupplierCode"), current["cSupplierCode"]):
                raise AppError("po_in_use", "cSupplierCode", 409)
            if currency and current["cDevise"] and currency != current["cDevise"]:
                raise AppError("po_in_use", "cDevise", 409)  # its receptions and invoices are in the currency it had
        # "Not invoiced yet" belongs to the supplier invoices (BillingService, decision 0024): a save of the form
        # keeps it as it is (a form opened before the invoice would re-open a billed PO for getUnbilledPO.p)
        payload = {**self._checked(payload), "lUnbilled": current["lUnbilled"]}
        self.save(cpo, self.with_taxes(payload) if recalc_taxes else payload, filled=True)
        return self.get(cpo)

    @staticmethod
    def _closing(closed: bool) -> Row:
        """The header fields of a PO a person closes or opens again."""
        return {"lClosed": closed, "cClosedReason": CLOSED_BY_USER if closed else ""}

    def reopen_auto(self, cpos: Iterable[str]) -> None:
        """A reception of these POs (already locked) was entered, corrected, deleted or put in the stock: a PO the ERP
        closed by itself (AUTO_CLOSED: it was supposed received) is open again, so its quantity on order follows its
        receptions. A PO closed by a person stays closed (decision 0047)."""
        for cpo in sorted({text(c) for c in cpos} - {""}):
            header = (repo.po_get(cpo)[0] or {}).get("ttPOheader") or {}
            if boolean(header.get("lClosed")) and header.get("cClosedReason") in AUTO_CLOSED:
                self.update_header(cpo, self._closing(False))

    def delete(self, cpo: str) -> None:
        """Delete a PO no reception and no supplier invoice refers to (409 in_use otherwise)."""
        if not repo.po_lock(cpo):
            raise NotFound()
        if self.references is not None:
            self.references.check("purchase_order", cpo)
        repo.po_put(cpo, None, None)

    def save(self, cpo: str, p: Row, filled: bool = False) -> Row:
        """Write a PO from a screen (or service) payload: lines and totals, and its unbilled record. The TPS / TVQ
        are stored as given (create / update with recalc_taxes calculate them first). The empty accounts of the lines
        are filled from their product (decision 0026), also for the POs of SkyAI and of the replenishment (filled:
        create / update did it already)."""
        p = p if filled else self.with_accounts(p)
        company = text(p.get("COMPANY")) or DEFAULT_COMPANY
        if text(p.get("cSupplierCode")) and not text(p.get("cSupplierName")):
            p["cSupplierName"] = self.supplier_name(p["cSupplierCode"])
        lines = []
        for i, ln in enumerate(p.get("lines") or [], start=1):
            if not po_line_kept(ln):
                continue
            lines.append(
                {
                    "cUnique": text(ln.get("cUnique")) or str(i),
                    "cProductcode": text(ln.get("cProductcode")),
                    "cProductDesc": text(ln.get("cProductDesc")),
                    "dQuantity": quantity(to_decimal(ln.get("dQuantity"))),
                    "dUnitCost": decimal_text(ln.get("dUnitCost")),
                    "dTotalAmount": _total(ln.get("dQuantity"), ln.get("dUnitCost")),
                    **_accounts(ln),
                }
            )
        sub = sum((to_decimal(ln["dTotalAmount"]) for ln in lines), Decimal(0))
        freight, gst, pst = (to_decimal(p.get(f)) for f in ("dFreight", "dGST", "dPST"))
        header: Row = {f: text(p.get(f)) for f in PO_HEADER_TEXT}
        header["dOrderDate"] = header["dOrderDate"] or text(p.get("dCreationDate"))
        header.update(
            {
                "dSubTotal": money(sub),
                "dFreight": money(freight),
                "dGST": money(gst),
                "dPST": money(pst),
                "dTotalAmount": money(sub + freight + gst + pst),
            }
        )
        det, unb = repo.po_get(cpo)
        currency = text(p.get("cDevise")).upper()
        if det is None:
            det = {"COMPANY": company, "cPO": cpo, "ttPOheader": {}, "ttPOdetail": []}
            currency = currency or text(self.company_currency()).upper() or "CAD"
        if currency:  # a payload without it keeps the PO's (empty on a PO older than the column)
            header["cDevise"] = currency
        if "lClosed" in p and boolean(p["lClosed"]) != boolean(det["ttPOheader"].get("lClosed")):
            header.update(self._closing(boolean(p["lClosed"])))
        det["COMPANY"] = company
        det["ttPOheader"].update(header)
        det["ttPOdetail"] = lines
        if boolean(p.get("lUnbilled", True)):
            if unb is None:
                unb = {"COMPANY": company, "cPO": cpo}
            unb.update(
                {
                    "COMPANY": company,
                    "dCreationDate": text(p.get("dCreationDate")) or today(),
                    "cSupplierName": header["cSupplierName"],
                    "cSupplierCode": header["cSupplierCode"],
                    "lBlanketOrder": boolean(p.get("lBlanketOrder")),
                }
            )
        else:
            unb = None
        repo.po_put(cpo, det, unb)
        view = self.view(cpo, (det, unb))
        assert view is not None
        return view

    def detail(self, cpo: str) -> Row | None:
        """The PowerWARE detail record (ttPOheader + ttPOdetail), or None."""
        return repo.po_get(cpo)[0]

    def unbilled(self) -> Rows:
        """The PowerWARE unbilled records, in the order they became unbilled (getUnbilledPO.p)."""
        return repo.unbilled_po_list()

    def update_header(self, cpo: str, fields: Row) -> None:
        """Add header fields to a saved PO (due date, reference, source of the POs created by services)."""
        det, unb = repo.po_get(cpo)
        if det is None:
            raise NotFound()
        det["ttPOheader"].update(fields)
        repo.po_put(cpo, det, unb)

    def next_number(self, first: int) -> str:
        """Next PO number: from the "PO" sequence, never below `first` nor an existing (typed) number."""
        # every PO of the company, whatever its branch: the series is the company's (decision 0038 section 3)
        nums = [n for no in repo.po_numbers() if (n := self.numbering.number_of(no)) is not None]
        value = self.numbering.next("PO", start=first, minimum=max([first - 1, *nums]) + 1)
        return self.numbering.prefix() + str(value)

    def last_price(self, supplier: str, product: str) -> float:
        """Unit cost of the product on the supplier's most recent PO (0 when never ordered), in the company's
        currency: a PO in another currency has no price to propose."""
        best: tuple[str, float] | None = None
        company = text(self.company_currency()).upper() or "CAD"
        for po in repo.po_details_list():
            h = po.get("ttPOheader", {})
            if h.get("cSupplierCode") != supplier or (text(h.get("cDevise")) or company) != company:
                continue
            for ln in po.get("ttPOdetail", []):
                if ln.get("cProductcode") == product and (best is None or h.get("dOrderDate", "") > best[0]):
                    best = (h.get("dOrderDate", ""), number(ln.get("dUnitCost")))
        return best[1] if best else 0.0

    def quantities_on_order(self) -> dict[str, float]:
        """PRODUCT -> quantity still to receive, for every product at once (one query): per PO not closed, ordered less
        what its receptions put in the stock (a reception not posted yet is still on its way). The supplier invoices
        do not change it (decision 0047)."""
        return {product: float(q) for product, q in repo.on_order().items() if q > 0}

    def quantity_on_order(self, product: str) -> float:
        """Quantity of a product still to receive (quantities_on_order, that product only)."""
        code = text(product).upper()
        return float(repo.on_order(product=code).get(code, 0)) if code else 0.0

    def open_quantities(self, cpo: str, exclude_reception: str | None = None) -> dict[str, float] | None:
        """PRODUCT -> quantity of the PO not received yet by its other receptions; None when the PO is unknown."""
        det, unb = repo.po_get(cpo)
        if det is None:
            return None if unb is None else {}
        out: dict[str, float] = {}
        for ln in det.get("ttPOdetail", []):
            code = text(ln.get("cProductcode")).upper()
            if code:
                out[code] = out.get(code, 0.0) + number(ln.get("dQuantity"))
        for _no, rdet, _unb in repo.receptions_of_po(cpo, exclude=exclude_reception):
            for a in (rdet or {}).get("Articles", []):
                code = text(a.get("CodeArticle")).upper()
                if code in out:
                    out[code] -= number(a.get("QuantiteRecue"))
        return out

    def find_by_reference(self, reference: str, supplier: str) -> Row | None:
        """The PO a service created for a requisition and supplier (cReference), if any."""
        for po in repo.po_details_list():
            h = po.get("ttPOheader", {})
            if h.get("cReference") == reference and h.get("cSupplierCode") == supplier:
                return po
        return None

    def counts(self) -> Row:
        pos = repo.po_all()
        return {"purchaseOrders": len(pos), "unbilledPOs": sum(1 for _n, _d, u in pos if u is not None)}


# ---------------------------------------------------------------------- receptions

# Where and how a line goes into the stock (receiving.py): location, lot, supplier's lot, serial number, expiry
REC_STOCK_FIELDS = ("cLocation", "cLot", "cSupplierLot", "cSerial", "dExpiry")

REC_TEXT = (
    "DateReception",
    "NoBonCommande",
    "CodeFournisseur",
    "Fournisseur",
    "Statut",
    "Entrepot",
    "ResponsableReception",
    "Commentaires",
)
NEW_UNBILLED_RECEPTION = {
    "StatutFacturation": "En attente de facture",
    "JoursEnAttente": "0",
    "ResponsableFacturation": "Comptabilité",
    "PrioriteFacturation": "Normale",
    "TypeReception": "Standard",
}


def unbilled_reception_record(no: str, det: Row, unb: Row | None = None, company_currency: str = "CAD") -> Row:
    """The unbilled record of a reception (getUnbilledReceiving.p) from its detail: kept fields of `unb` when given,
    else a new one (a reception invoiced, then its invoice deleted, is unbilled again). Its currency: the one of its
    lines, else the company's."""
    out = dict(unb) if unb is not None else {"NoReception": no, **NEW_UNBILLED_RECEPTION}
    lines = det.get("Articles", [])
    currency = next((text(a.get("Devise")) for a in lines if a.get("Devise")), "") or company_currency or "CAD"
    out.update(
        {
            "COMPANY": det.get("COMPANY", DEFAULT_COMPANY),
            "DateReception": text(det.get("DateReception")),
            "NoBonCommande": text(det.get("NoBonCommande")),
            "Fournisseur": text(det.get("Fournisseur")),
            "CodeFournisseur": text(det.get("CodeFournisseur")),
            "MontantRecu": text(det.get("MontantTotal")) or "0.00",
            "Devise": text((unb or {}).get("Devise")) or currency,
            "Entrepot": text(det.get("Entrepot")),
        }
    )
    return out


def reception_currency(det: Row | None, unb: Row | None, company_currency: str = "CAD") -> str:
    """The currency of a reception: its unbilled record's, its lines', else the company's."""
    lines = (text(a.get("Devise")) for a in (det or {}).get("Articles", []) if a.get("Devise"))
    return text((unb or {}).get("Devise")) or next(lines, "") or company_currency


def check_rec_prices(lines: Iterable[Any]) -> None:
    """No negative unit price on the lines a save keeps (422 negative/lines, "line <n>: PrixUnitaire"): it would put
    the goods in the stock at a negative cost. A credit is an invoice matter."""
    for i, ln in enumerate(lines, start=1):
        if rec_line_kept(ln) and to_decimal(ln.get("PrixUnitaire"), "lines") < 0:
            raise AppError("negative", "lines", detail=f"line {i}: PrixUnitaire")


def _received_quantities(lines: Iterable[Row]) -> dict[str, Decimal]:
    """PRODUCT -> quantity received on the lines of a reception form."""
    out: dict[str, Decimal] = {}
    for ln in lines:
        code = text(ln.get("CodeArticle")).upper()
        if code:
            out[code] = out.get(code, Decimal(0)) + to_decimal(ln.get("QuantiteRecue"))
    return out


class ReceptionService:
    def __init__(
        self,
        supplier_name: NameOf,
        purchase_orders: PurchaseOrderService | None = None,
        company_currency: Callable[[], str] = lambda: "CAD",
    ) -> None:
        self.supplier_name = supplier_name
        self.pos = purchase_orders  # the PO of a reception must exist, with the same supplier (None: not checked)
        self.company_currency = company_currency
        # set by the module: the GL account, cost center and project of the lines typed on the screen (ledger
        # AccountingCheck), and the fill of the empty ones (decision 0026: from the PO line, then the product)
        self.check_lines: Callable[[list[Row]], None] | None = None
        self.fill_accounts: FillAccounts | None = None
        # the TPS / TVQ of the server (decision 0023), set by the module; None: the taxes are kept as given
        self.taxes: PurchaseTaxes | None = None
        # BillingService.refresh(receptions, POs), set by the module: a reception edited is billed again from what
        # the invoices bill of its new quantities (decision 0024); None in the unit tests
        self.refresh_billing: Callable[[Iterable[str], Iterable[str], Iterable[str]], None] | None = None
        # BillingService.fully_billed(POs), set with it: the receptions billed before the change
        self.fully_billed: Callable[[Iterable[str]], set[str]] = lambda pos: set()

    @staticmethod
    def view(no: str, records: tuple[Row | None, Row | None], company_currency: str = "CAD") -> Row | None:
        """The screen's view of a reception; its currency: the unbilled record's, the lines', else the company's."""
        det, unb = records
        if det is None and unb is None:
            return None
        src = det or unb or {}
        lines = []
        for a in (det or {}).get("Articles", []):
            unit = a.get("PrixUnitaire") or a.get("dUnitCost") or ""
            lines.append(
                {
                    "CodeArticle": text(a.get("CodeArticle")),
                    "Description": text(a.get("Description")),
                    "QuantiteCommandee": text(a.get("QuantiteCommandee")),
                    "QuantiteRecue": text(a.get("QuantiteRecue")),
                    "PrixUnitaire": text(unit),
                    "cGL": text(a.get("cGL")),
                    "cCC1": text(a.get("cCC1")),
                    "cCC2": text(a.get("cCC2")),
                    "cProject": text(a.get("cProject")),
                    "Montant": text(a.get("dTotalAmount")) or _total(a.get("QuantiteRecue"), unit),
                    **{f: text(a.get(f)) for f in REC_STOCK_FIELDS},
                }
            )
        total = text((det or {}).get("MontantTotal")) or text((unb or {}).get("MontantRecu"))
        return {
            "NoReception": no,
            "COMPANY": src.get("COMPANY", DEFAULT_COMPANY),
            "DateReception": text(src.get("DateReception")),
            "NoBonCommande": text(src.get("NoBonCommande")),
            "CodeFournisseur": text(src.get("CodeFournisseur")),
            "Fournisseur": text(src.get("Fournisseur")),
            "Statut": text((det or {}).get("Statut")),
            "Entrepot": text(src.get("Entrepot")),
            "ResponsableReception": text((det or {}).get("ResponsableReception")),
            "Commentaires": text((det or {}).get("Commentaires")),
            "Devise": reception_currency(det, unb, company_currency),
            "dTauxChange": text((det or {}).get("dTauxChange")),
            "SousTotal": text((det or {}).get("SousTotal")),
            "Transport": text((det or {}).get("Transport")),
            "TPS": text((det or {}).get("TPS")),
            "TVQ": text((det or {}).get("TVQ")),
            "MontantTotal": total,
            "lUnbilled": unb is not None,
            "lStockPosted": boolean((det or {}).get("lStockPosted", False)),
            "dStockPosted": text((det or {}).get("dStockPosted")),
            "cStockPostedBy": text((det or {}).get("cStockPostedBy")),
            "lines": lines,
            "lineCount": len(lines),
        }

    def find(self, no: str) -> Row | None:
        return self.view(no, repo.rec_get(no), self.company_currency())

    def get(self, no: str) -> Row:
        """The reception for the form, with its version (iVersion)."""
        view = self.find(no)
        if view is None:
            raise NotFound()
        view[versioning.FIELD] = repo.rec_version(no)
        return view

    def list(self) -> Rows:
        cur = self.company_currency()
        return [v for no, det, unb in repo.rec_all() if (v := self.view(no, (det, unb), cur)) is not None]

    def detail(self, no: str) -> Row | None:
        """The PowerWARE detail record (with its Articles), or None."""
        return repo.rec_get(no)[0]

    def unbilled(self) -> Rows:
        """The PowerWARE unbilled records, in the order they became unbilled (getUnbilledReceiving.p)."""
        return repo.unbilled_receiving_list()

    def with_accounts(self, p: Row) -> Row:
        """The payload with the empty GL account, cost center and project of its lines filled from the PO line of
        the same product (the first one), then from the product (decision 0026); the payload given is not
        changed."""
        lines = _copy_lines(p)
        if self.fill_accounts is None:
            return {**p, "lines": lines}
        cpo = text(p.get("NoBonCommande"))
        po_lines = _first_by_product((repo.po_get(cpo)[0] or {}).get("ttPOdetail") or [], "cProductcode") if cpo else {}
        self.fill_accounts(
            [ln for ln in lines if rec_line_kept(ln)],
            "CodeArticle",
            "purchase",
            lambda ln: [po_lines.get(text(ln.get("CodeArticle")).upper())],
        )
        return {**p, "lines": lines}

    def _check_po(self, p: Row) -> None:
        """The PO of the reception exists and is the supplier's (the supplier and the currency are taken from the PO when
        empty)."""
        if self.pos is None:
            return
        repo.po_lock(text(p.get("NoBonCommande")))  # a PO being deleted waits for this reception, or the opposite
        po = self.pos.find(text(p.get("NoBonCommande")))
        if po is None:
            raise AppError("unknown_ref", "NoBonCommande")
        if not text(p.get("CodeFournisseur")):
            p["CodeFournisseur"] = po["cSupplierCode"]
        elif po["cSupplierCode"] and not _same(p["CodeFournisseur"], po["cSupplierCode"]):
            raise AppError("supplier_mismatch", "CodeFournisseur", detail=po["cSupplierCode"])
        if not text(p.get("Devise")) and po["cDevise"]:
            p["Devise"] = po["cDevise"]  # its prices are the PO's (another currency needs its rate: decision 0007)

    def with_taxes(self, p: Row, supplier: str = "", warnings: Warnings | None = None) -> Row:
        """The payload with the TPS / TVQ calculated by the server from its supplier (`supplier` when it has none),
        lines (quantity received x unit price), freight (Transport) and date (purchasing/taxes.py, decision 0023).
        A tax without a rate at that date is added to `warnings`."""
        if self.taxes is None:
            return p
        lines = [
            (text(ln.get("CodeArticle")), _total(ln.get("QuantiteRecue"), ln.get("PrixUnitaire")))
            for ln in p.get("lines") or []
            if rec_line_kept(ln)
        ]
        code = text(p.get("CodeFournisseur")) or text(supplier)
        on = text(p.get("DateReception")) or today()
        tps, tvq = self.taxes.of_lines(code, lines, to_decimal(p.get("Transport")), on, warnings)
        return {**p, "TPS": money(tps), "TVQ": money(tvq)}

    def calc(self, payload: Row) -> Row:
        """The reception of a screen with the server's taxes and totals, nothing saved (POST /api/receptions/calc);
        without a supplier, the one of its PO. The lines are returned as sent, in the same order; the totals count
        the lines a save keeps (rec_line_kept). taxWarnings: the taxes without a rate at the date (not charged)."""
        cpo = text(payload.get("NoBonCommande"))
        po = self.pos.find(cpo) if self.pos is not None and cpo and not text(payload.get("CodeFournisseur")) else None
        warnings: Warnings = []
        out = self.with_taxes(self.with_accounts(dict(payload)), (po or {}).get("cSupplierCode", ""), warnings)
        sub = sum(
            (
                to_decimal(_total(ln.get("QuantiteRecue"), ln.get("PrixUnitaire")))
                for ln in out.get("lines") or []
                if rec_line_kept(ln)
            ),
            Decimal(0),
        )
        extras = sum((to_decimal(out.get(f)) for f in ("Transport", "TPS", "TVQ")), Decimal(0))
        out.update({"SousTotal": money(sub), "MontantTotal": money(sub + extras), "taxWarnings": warnings})
        return out

    def create(self, payload: Row, recalc_taxes: bool = False) -> Row:
        """A new reception. recalc_taxes=True (the screens, /api/receptions): the TPS / TVQ are the server's
        (with_taxes); False: the ones given are kept."""
        require(payload, "NoReception", "NoBonCommande", "DateReception")
        no = text(payload["NoReception"])
        if not no.isdigit():
            raise AppError("numeric", "NoReception")
        if repo.rec_exists(no):  # in the company, also in a branch the caller cannot use: the number is unique there
            raise AppError("duplicate", "NoReception", 409)
        check_rec_prices(payload.get("lines") or [])
        self._check_po(payload)
        payload = self.with_accounts(payload)
        if self.check_lines:
            self.check_lines(payload.get("lines") or [])
        payload = {**payload, "lUnbilled": True}  # a new reception waits for its invoice (decision 0024)
        pos = [text(payload.get("NoBonCommande"))]
        was = self.fully_billed(pos)
        view = self.save(no, self.with_taxes(payload) if recalc_taxes else payload, filled=True)
        if self.refresh_billing is not None:
            # an invoice of the PO entered before the goods may bill it already; else its PO waits for an invoice again
            self.refresh_billing([no], pos, was)
            view = self.get(no)
        self._reopen(pos)
        return view

    def _reopen(self, cpos: Iterable[str]) -> None:
        if self.pos is not None:
            self.pos.reopen_auto(cpos)

    def update(self, no: str, payload: Row, recalc_taxes: bool = False, if_match: str | None = None) -> Row:
        """Save a reception not in the stock yet. A payload without a currency keeps the reception's; moved to another
        PO, it takes that PO's (its rate is then asked again). What a Posted or Paid invoice bills of it is kept
        (_check_invoiced)."""
        # lock order (decision 0008): the PO(s) first, then the reception
        before = self.find(no)
        for cpo in sorted({text(payload.get("NoBonCommande")), text((before or {}).get("NoBonCommande"))} - {""}):
            repo.po_lock(cpo)
        current = self.not_posted(no, lock=True)
        if not _same(current["NoBonCommande"], (before or {}).get("NoBonCommande")):  # as lock_with_po
            raise AppError("conflict", "NoBonCommande", 409)
        versioning.check(current, versioning.expected(payload, if_match))  # decision 0047
        require(payload, "NoBonCommande", "DateReception")
        check_rec_prices(payload.get("lines") or [])
        # a reception keeps its PO and supplier as they were (an older one may refer to a PO that is gone);
        # a new PO or supplier is checked like on a new reception
        moved = not _same(payload.get("NoBonCommande"), current["NoBonCommande"])
        self._check_invoiced(no, payload, current, moved)
        if not moved and not text(payload.get("Devise")):
            payload["Devise"] = current["Devise"]
        if moved or not _same(payload.get("CodeFournisseur") or current["CodeFournisseur"], current["CodeFournisseur"]):
            self._check_po(payload)
        if not text(payload.get("Devise")):  # the new PO has no known currency
            payload["Devise"] = current["Devise"]
        if "dTauxChange" not in payload and not _same(payload["Devise"], current["Devise"]):
            payload["dTauxChange"] = ""  # the rate saved is the one of the other currency
        payload = self.with_accounts(payload)
        if self.check_lines:
            self.check_lines(payload.get("lines") or [])
        if recalc_taxes:
            payload = self.with_taxes(payload, current["CodeFournisseur"])
        # "Not invoiced yet" belongs to the supplier invoices (BillingService, decision 0024): a save of the form
        # (Save, Check, Put in stock) keeps it as it is. A form opened before its invoice was saved sent True and
        # made a billed reception unbilled again, for good once it was put in the stock (locked).
        pos = {text(payload.get("NoBonCommande")), text(current["NoBonCommande"])}
        was = self.fully_billed(pos)
        view = self.save(no, {**payload, "lUnbilled": current["lUnbilled"]}, filled=True)
        if self.refresh_billing is not None:
            # its quantities may have changed: billed again from what the invoices bill (the POs and the reception
            # are already locked, in the order of decision 0008)
            self.refresh_billing([no], pos, was)
            view = self.get(no)
        if moved or _received_quantities(payload.get("lines") or []) != _received_quantities(current["lines"]):
            self._reopen(pos)
        return view

    @staticmethod
    def _check_invoiced(no: str, payload: Row, current: Row, moved: bool) -> None:
        """409 in_use (detail: the invoice) when a Posted or Paid invoice names the reception and the change moves it to
        another PO, or lowers the quantity of a product below what those invoices bill of it: the goods received again
        elsewhere would be invoiced twice."""
        new, old = (_received_quantities(p.get("lines") or []) for p in (payload, current))
        lowered = {code for code, qty in old.items() if new.get(code, Decimal(0)) < qty}
        if not moved and not lowered:
            return
        invoice = repo.invoice_naming(no, INVOICE_LOCKED)
        if invoice is None:
            return
        billed = repo.billed_of_reception(no, INVOICE_LOCKED)
        if moved or any(new.get(code, Decimal(0)) < billed.get(code, Decimal(0)) for code in lowered):
            raise AppError("in_use", None, 409, detail=invoice)

    def lock_with_po(self, no: str) -> Row:
        """The reception, not in the stock yet, locked after its PO (the order of decision 0008); 409 conflict when it
        was moved to another PO meanwhile (that PO is not locked)."""
        before = self.find(no)
        cpo = text((before or {}).get("NoBonCommande"))
        if cpo:
            repo.po_lock(cpo)
        current = self.not_posted(no, lock=True)
        if not _same(current.get("NoBonCommande"), cpo):
            raise AppError("conflict", "NoBonCommande", 409)
        return current

    def delete(self, no: str) -> None:
        """Delete a reception not in the stock yet (409 in_use while a Posted or Paid invoice names it: it is in the
        books); its PO is billed again from its other receptions (a PO whose last unbilled reception is deleted is
        billed)."""
        cpo = text(self.lock_with_po(no)["NoBonCommande"])
        invoice = repo.invoice_naming(no, INVOICE_LOCKED)
        if invoice is not None:
            raise AppError("in_use", None, 409, detail=invoice)
        was = self.fully_billed([cpo] if cpo else [])
        repo.rec_put(no, None, None)
        if self.refresh_billing is not None and cpo:
            self.refresh_billing([], [cpo], was)
        self._reopen([cpo])

    def not_posted(self, no: str, lock: bool = False) -> Row:
        """The reception, while it is not in the stock yet: once posted it is no longer changed or deleted (409).
        lock=True: its row is locked first (until the end of the request) and the status read after the lock."""
        if lock and not repo.rec_lock(no):
            raise NotFound()
        view = self.get(no)
        if view["lStockPosted"]:
            raise AppError("posted", status=409)
        return view

    def po_warnings(self, rec: Row) -> Rows:
        """What a reception receives beyond its PO: a product the PO does not order (not_on_po), or more than the PO
        still waits for after its other receptions (over_po, detail = the open quantity); another currency than the
        PO's (po_currency). Warnings: posting is not refused (a supplier may ship more, a PO may be incomplete)."""
        if self.pos is None:
            return []
        out: Rows = []
        po = self.pos.find(text(rec.get("NoBonCommande"))) or {}
        if po.get("cDevise") and not _same(po["cDevise"], rec.get("Devise")):  # decision 0047
            detail = f"{text(rec.get('Devise'))} / {po['cDevise']}"
            out.append({"iLine": 0, "cProduct": "", "code": "po_currency", "detail": detail})
        open_qty = self.pos.open_quantities(text(rec.get("NoBonCommande")), exclude_reception=rec["NoReception"])
        if not open_qty:  # unknown PO (an older reception), or a PO without product lines: nothing to compare
            return out
        received: dict[str, float] = {}
        for i, ln in enumerate(rec.get("lines", []), 1):
            code = text(ln.get("CodeArticle")).upper()
            if not code or number(ln.get("QuantiteRecue")) <= 0:
                continue
            if code not in open_qty:
                out.append({"iLine": i, "cProduct": ln["CodeArticle"], "code": "not_on_po", "detail": ""})
                continue
            received[code] = received.get(code, 0.0) + number(ln.get("QuantiteRecue"))
            if received[code] > open_qty[code] + EPS:
                left = quantity(max(0.0, open_qty[code] - (received[code] - number(ln.get("QuantiteRecue")))))
                out.append({"iLine": i, "cProduct": ln["CodeArticle"], "code": "over_po", "detail": left})
        return out

    def mark_in_stock(self, no: str, placed: Rows, user: str) -> None:
        """The reception is in the stock: the location / lot / expiry used on its lines (`placed`: iLine and those
        fields), when and by whom. It is then read only."""
        det, unb = repo.rec_get(no)
        if det is None:
            raise NotFound()
        articles = copy.deepcopy(det.get("Articles") or [])  # the lines of the view, in the same order
        for e in placed:
            if e["iLine"] <= len(articles):
                articles[e["iLine"] - 1].update({f: e[f] for f in ("cLocation", "cLot", "dExpiry")})
        det.update(
            {
                "Articles": articles,
                "lStockPosted": True,
                "dStockPosted": now(),
                "cStockPostedBy": user,
            }
        )
        repo.rec_put(no, det, unb)
        self._reopen([text(det.get("NoBonCommande"))])

    def save(self, no: str, p: Row, filled: bool = False) -> Row:
        """Write a reception; the empty accounts of its lines are filled (decision 0026) unless create / update did
        it already (filled)."""
        p = p if filled else self.with_accounts(p)
        company = text(p.get("COMPANY")) or DEFAULT_COMPANY
        if text(p.get("CodeFournisseur")) and not text(p.get("Fournisseur")):
            p["Fournisseur"] = self.supplier_name(p["CodeFournisseur"])
        currency = (text(p.get("Devise")) or self.company_currency() or "CAD").upper()
        rate = decimal_text(p.get("dTauxChange"), "") or ""
        if rate and to_decimal(rate) <= 0:
            raise AppError("positive", "dTauxChange")
        articles = []
        for ln in p.get("lines") or []:
            if not rec_line_kept(ln):
                continue
            articles.append(
                {
                    "CodeArticle": text(ln.get("CodeArticle")),
                    "Description": text(ln.get("Description")),
                    "QuantiteCommandee": quantity(to_decimal(ln.get("QuantiteCommandee"))),
                    "QuantiteRecue": quantity(to_decimal(ln.get("QuantiteRecue"))),
                    "PrixUnitaire": decimal_text(ln.get("PrixUnitaire")),
                    "Devise": currency,
                    "dTotalAmount": _total(ln.get("QuantiteRecue"), ln.get("PrixUnitaire")),
                    "cGL": text(ln.get("cGL")),
                    "cCC1": text(ln.get("cCC1")),
                    "cCC2": text(ln.get("cCC2")),
                    "cProject": text(ln.get("cProject")),
                    **{f: text(ln.get(f)) for f in REC_STOCK_FIELDS},
                }
            )
        sub = sum((to_decimal(a["dTotalAmount"]) for a in articles), Decimal(0))
        freight, tps, tvq = (to_decimal(p.get(f)) for f in ("Transport", "TPS", "TVQ"))
        total = sub + freight + tps + tvq
        det, unb = repo.rec_get(no)
        if det is None:
            det = {"NoReception": no}
        det.update({f: text(p.get(f)) for f in REC_TEXT})
        det.update(
            {
                "COMPANY": company,
                "Articles": articles,
                "SousTotal": money(sub),
                "Transport": money(freight),
                "TPS": money(tps),
                "TVQ": money(tvq),
                "MontantTotal": money(total),
            }
        )
        if "dTauxChange" in p:  # a payload without it (an older client) keeps the rate saved
            if rate:
                det["dTauxChange"] = rate
            else:
                det.pop("dTauxChange", None)
        if boolean(p.get("lUnbilled", True)):
            unb = unbilled_reception_record(no, det, unb, self.company_currency())
            unb["Devise"] = currency
        else:
            unb = None
        repo.rec_put(no, det, unb)
        view = self.view(no, (det, unb), self.company_currency())
        assert view is not None
        return view

    def counts(self) -> Row:
        recs = repo.rec_all()
        return {"receptions": len(recs), "unbilledReceptions": sum(1 for _n, _d, u in recs if u is not None)}


# ---------------------------------------------------------------------- billing


@dataclass
class BillingState:
    """The receptions of some POs and what the invoices bill of them."""

    records: dict[str, tuple[Row | None, Row | None]]  # RECEPTION -> its detail and unbilled record
    po_of: dict[str, str]  # RECEPTION -> its PO
    billed: list[matching.Billed]
    settled: matching.Settled

    def fully_billed(self) -> set[str]:
        """The receptions of which the invoices bill all that was received."""
        taken = matching.by_reception(self.settled.taken)
        return {
            no
            for no, (det, _unb) in self.records.items()
            if no in taken and matching.fully_invoiced(det, {(no, p): q for p, q in taken[no].items()}, no)
        }

    def received(self, cpo: str) -> dict[str, Decimal]:
        """PRODUCT -> quantity received on a PO."""
        out: dict[str, Decimal] = {}
        for no, (det, _unb) in self.records.items():
            if self.po_of[no] == cpo:
                for p, q in matching.received(det).items():
                    out[p] = out.get(p, Decimal(0)) + q
        return out


class BillingService:
    """What an invoice bills: the quantities of its lines (decision 0047), whatever its status. A line naming a
    reception (iNoReception) bills that reception; a line of an invoice with a PO and no reception number bills the
    receptions of that PO, on what the named lines leave (matching.settle); the freight and the lines without a product
    bill no goods. A reception is billed (it leaves getUnbilledReceiving.p) once all it received is; a PO whose
    receptions are all billed leaves getUnbilledPO.p. After an invoice is created, saved or deleted, or a reception
    changed, `refresh` sets the flags again, from all the invoices.

    Locks (decision 0008): the invoice row, then the POs, then the receptions (each sorted), then the products; the
    billing flags are written column by column (rec_set_billed / rec_set_unbilled...), never the whole document, so
    a reception put into the stock or a PO edited at the same time keeps its change (and its version)."""

    def __init__(self, company_currency: Callable[[], str] = lambda: "CAD") -> None:
        self.company_currency = company_currency

    def lock_for(self, invoices: Iterable[Row]) -> None:
        """Lock what these invoices bill or billed: their POs and the POs of their receptions, then the receptions
        (sorted each time: two requests always lock in the same order)."""
        recs: set[str] = set()
        pos: set[str] = set()
        for inv in invoices:
            recs |= self.covered(inv)
            pos.add(text(inv.get("cNoCommAch")))
        self._lock(pos, recs)

    @staticmethod
    def _lock(pos: Iterable[str], recs: Iterable[str]) -> None:
        """Lock the POs, then the receptions (sorted each time), the POs of the receptions included. The PO of a
        reception is read again once the reception is locked: when it changed in between (a reception moved to
        another PO), that PO would be locked after a reception (a cycle with another request): 409 conflict, the
        request is retried by the user, nothing was written."""
        recs = set(recs)
        locked = (set(pos) | set(repo.po_of_receptions(recs).values())) - {""}
        for cpo in sorted(locked):
            repo.po_lock(cpo)
        for no in sorted(recs):
            repo.rec_lock(no)
        if set(repo.po_of_receptions(recs).values()) - {""} - locked:
            raise AppError("conflict", "cNoCommAch", 409)

    @staticmethod
    def state(numbers: Iterable[str] = (), pos: Iterable[str] = (), exclude: int | None = None) -> BillingState:
        """The receptions `numbers`, every reception of their POs and of `pos` (an invoice without reception numbers
        bills them together), and what the invoices, all but `exclude`, bill of them. A few queries, whatever the
        number of receptions."""
        wanted = {text(n) for n in numbers} - {"", "0"}
        cpos = {text(p) for p in pos} | set(repo.po_of_receptions(wanted).values())
        records: dict[str, tuple[Row | None, Row | None]] = {}
        po_of: dict[str, str] = {}
        for no, cpo, det, unb in repo.receptions_of_pos(cpos):
            records[no], po_of[no] = (det, unb), cpo
        for no in sorted(wanted - set(records)):  # without a PO
            det, unb = repo.rec_get(no)
            if det is not None or unb is not None:
                records[no], po_of[no] = (det, unb), ""
        billed = [
            matching.Billed(
                matching.product_of(ln["product"]),
                ln["qty"],
                matching.billed_price(ln["qty"], ln["unit"], ln["amount"]),
                ln["reception"],
                ln["po"],
            )
            for ln in repo.billed_lines(records, cpos, exclude)
        ]
        settled = matching.settle([(no, po_of[no], det) for no, (det, _u) in records.items()], billed)
        return BillingState(records, po_of, billed, settled)

    def fully_billed(self, pos: Iterable[str]) -> set[str]:
        """The receptions of these POs billed in full now: read before a change, for `refresh`."""
        return self.state((), pos).fully_billed()

    def refresh(self, numbers: Iterable[str], pos: Iterable[str] = (), was: Iterable[str] = ()) -> None:
        """Set again the billing flags of the receptions of the POs concerned (those of `numbers` and `pos`) from what
        all the invoices bill now. Call it after the invoice (or the reception) is written or deleted, once lock_for()
        locked the POs: what the other invoices bill is read after the locks (two invoices of one reception deleted
        together: the second sees the first gone).

        A reception becomes billed as soon as the invoices bill all of it. It waits for an invoice again only when it is
        one of `numbers` (what the change is about) or of `was` (fully_billed() before the change): a reception flagged
        billed without an invoice here (older data) is not reopened by an invoice of the rest of its PO."""
        numbers = {text(n) for n in numbers} - {"", "0"}
        state = self.state(numbers, pos)
        full = state.fully_billed()
        may_open = numbers | set(was)
        for no in sorted(state.records):
            waiting = state.records[no][1] is not None
            if waiting != (no in full) or not (waiting or no in may_open):
                continue  # as it should be already, or not ours to reopen
            repo.rec_lock(no)
            det, unb = repo.rec_get(no)
            if no in full and unb is not None:
                repo.rec_set_billed([no])
            elif no not in full and unb is None and det is not None:
                repo.rec_set_unbilled(no, unbilled_reception_record(no, det, None, self.company_currency()))
        for cpo in sorted((set(pos) | set(state.po_of.values())) - {""}):
            det, unb = repo.po_get(cpo)
            recs = repo.receptions_of_po(cpo)
            still_open = any(u is not None for _n, _d, u in recs)
            if unb is not None and recs and not still_open:
                repo.po_set_billed([cpo])
            elif unb is None and det is not None and still_open:
                repo.po_set_unbilled(cpo, unbilled_po_record(cpo, det))

    @staticmethod
    def named(invoice: Row) -> set[str]:
        """The receptions the lines of an invoice name."""
        return {text(ln.get("iNoReception")) for ln in invoice.get("lines") or []} - {"", "0"}

    @staticmethod
    def covered(invoice: Row) -> set[str]:
        """The receptions an invoice may bill: those of its lines, else (a PO and no reception number) every reception
        of its PO."""
        recs = BillingService.named(invoice)
        po = text(invoice.get("cNoCommAch"))
        if not recs and po:
            recs = {no for no, _d, _u in repo.receptions_of_po(po)}
        return recs


# ---------------------------------------------------------------------- invoices

INVOICE_TEXT = ("cNoFourn", "cNoFacture", "dDateFacture", "cNoCommAch", "cDevise", "cStatut")
INVOICE_AMOUNTS = ("dTransport", "dTotalTPS", "dTotalTVP")

# The statuses of a supplier invoice and the changes allowed (decision 0008). Posted is in the books: only its
# payment (Paid) may follow; Paid is final.
INVOICE_STATUSES = ("Draft", "Approved", "Posted", "Paid")
INVOICE_NEXT = {
    "Draft": ("Draft", "Approved", "Posted"),
    "Approved": ("Draft", "Approved", "Posted"),
    "Posted": ("Posted", "Paid"),
    "Paid": ("Paid",),
}
INVOICE_LOCKED = ("Posted", "Paid")  # no longer edited nor deleted


def invoice_line_kept(ln: Any) -> bool:
    """A line of an invoice payload that is saved: a product code, a description or an amount."""
    return isinstance(ln, dict) and bool(
        text(ln.get("cCodeProduit")) or text(ln.get("cDescription")) or number(ln.get("dMontant"))
    )


def _line_key(ln: Row) -> tuple[str, Decimal, Decimal]:
    return (matching.product_of(ln.get("cCodeProduit")), matching.line_qty(ln), to_decimal(ln.get("dCoutUnitaire")))


def compute_invoice(inv: Row, supplier_name: NameOf, saved: Iterable[Row] = ()) -> Row:
    """Clean the lines (empty ones dropped, amount = quantity x unit cost) and compute the totals of an invoice.
    A total given by the supplier (_keepTotal) is kept as is.

    The unit cost is kept with 4 decimals, the amount is of the price typed. `saved`: the lines of the invoice as they
    are stored; a line sent with the product, quantity and unit cost of one of them keeps its amount, so saving an
    invoice again never changes an amount whatever the decimals of the supplier's price (decision 0047)."""
    kept: dict[tuple[str, Decimal, Decimal], list[str]] = {}
    for ln in saved:
        kept.setdefault(_line_key(ln), []).append(text(ln.get("dMontant")))
    lines = []
    for ln in inv.get("lines") or []:
        if not invoice_line_kept(ln):
            continue
        qty = matching.line_qty(ln)
        unit = to_decimal(ln.get("dCoutUnitaire"))
        line_amount = qty * unit if unit else to_decimal(ln.get("dMontant"))
        if unit and (same := kept.get(_line_key(ln))):
            line_amount = to_decimal(same.pop(0))
        lines.append(
            {
                "cCodeProduit": text(ln.get("cCodeProduit")) or "LINE",
                "cDescription": text(ln.get("cDescription")),
                "dQuantite": quantity(qty),
                "dCoutUnitaire": unit_cost(unit if unit else line_amount / (qty or 1)),
                "dMontant": money(line_amount),
                "cGL": text(ln.get("cGL")),
                "cCC1": text(ln.get("cCC1")),
                "cCC2": text(ln.get("cCC2")),
                "cProject": text(ln.get("cProject")),
                "iNoReception": text(ln.get("iNoReception")),
            }
        )
    inv["lines"] = lines
    sub = sum((to_decimal(ln["dMontant"]) for ln in lines), Decimal(0))
    inv["dSousTotal"] = money(sub)
    for f in INVOICE_AMOUNTS:
        inv[f] = money(inv.get(f))
    if not inv.get("_keepTotal"):
        inv["dTotalFacture"] = money(sub + sum((to_decimal(inv[f]) for f in INVOICE_AMOUNTS), Decimal(0)))
    inv.pop("_keepTotal", None)
    inv["cNomFourn"] = supplier_name(inv.get("cNoFourn") or "") or text(inv.get("cNomFourn"))
    inv["lineCount"] = len(lines)
    return inv


class InvoiceService:
    """The supplier invoices of the ERP (/api/invoices) and of SkyAI (from_powerware).

    The ERP routes (create / update) check the receptions of the lines (decision 0024): a reception that does not
    exist, of another supplier, of another PO than the invoice's, or already invoiced in full by the other invoices
    is refused. An invoice with a PO is matched (PO x reception x invoice, matching.py): it is saved with its
    warnings, but it is not Posted while a line invoices more than was received and not invoiced yet, or its unit
    price differs from the PO's by more than the tolerance (company setting) - 409 match_failed - or it is in another
    currency than its receptions or its PO - 409 currency_mismatch (decision 0047). SkyAI's
    apInvoiceWithPO.p (from_powerware / add) gets no reception check nor match refusal; posting one of its drafts
    from the ERP is matched. On both paths the PO an invoice names must exist and be of its supplier (check_po,
    decision 0027; on a save only when the PO or the supplier changes)."""

    def __init__(
        self,
        supplier_name: NameOf,
        billing: BillingService,
        numbering: DocumentNumbering,
        receptions: ReceptionService,
        company_currency: Callable[[], str] = lambda: "CAD",
    ) -> None:
        self.supplier_name = supplier_name
        self.billing = billing
        self.numbering = numbering
        self.receptions = receptions
        self.company_currency = company_currency
        self.check_lines: Callable[[list[Row]], None] | None = None  # set by the module, as for the receptions
        self.fill_accounts: FillAccounts | None = None  # decision 0026: reception line, PO line, then the product
        # the TPS / TVQ calculated for the form (decision 0023 / 0024), set by the module; None: not calculated
        self.taxes: PurchaseTaxes | None = None
        # the price tolerance of the match, in percent (company setting dMatchTolerancePct), set by the module
        self.tolerance: Callable[[], Decimal] = lambda: DEFAULT_TOLERANCE
        # set by the module: a product of the item master that is not stocked (freight, a service)
        self.is_charge: Callable[[str], bool] = lambda code: False
        # decision 0025, set by the module (CostAdjustmentService): on_posted(invoice) adjusts the stock cost when an
        # invoice enters Posted (or is created Posted / Paid); cost_info(invoice) gives its view costAdjustments and
        # costWarnings. None in the unit tests: nothing is adjusted.
        self.on_posted: Callable[[Row], Any] | None = None
        self.cost_info: Callable[[Row], Row] | None = None

    @staticmethod
    def with_count(inv: Row) -> Row:
        return {**inv, "lineCount": len(inv.get("lines", []))}

    def list(self) -> Rows:
        return repo.inv_all()

    def get(self, no: int) -> Row:
        inv = repo.inv_get(no)
        if inv is None:
            raise NotFound()
        return inv

    def view(self, inv: Row) -> Row:
        """The invoice for the form: each line with its match (None: not matched), matchSummary (None: an invoice
        without a PO), and the TPS / TVQ the server calculates now (dTotalTPSCalc / dTotalTVPCalc, taxDiff,
        taxWarnings). The amounts saved stay as they are; on the form they follow the calculation again only while
        they equal it (matching.follow_tax). Nothing is stored."""
        out = copy.deepcopy(self.with_count(inv))
        tolerance = self.tolerance()  # the company profile, read once
        self._taxes(out, out.get("lines") or [], keep=True)
        state = self._state(out, int_or_none(out.get("id")))
        matches = self.match(out, state, tolerance)
        out["currencyGap"] = self.currency_gap(out, state)
        for ln, m in zip(out.get("lines") or [], matches or Matches(), strict=False):
            ln["match"] = m
        out["matchSummary"] = matching.summary(matches, tolerance) if matches is not None else None
        # Posted / Paid: in the books, read only on the form (only Posted -> Paid); what the posting did to the costs
        out["lPosted"] = text(out.get("cStatut")) in INVOICE_LOCKED
        out.update(self.cost_info(out) if self.cost_info is not None else {"costAdjustments": [], "costWarnings": []})
        return out

    def _posted(self, inv: Row) -> None:
        """The invoice just entered Posted (or was created Posted / Paid): the stock cost follows its prices (decision
        0025). Called after it is written and billed, its POs and receptions locked."""
        if self.on_posted is not None:
            self.on_posted(inv)

    def _taxes(self, out: Row, lines: Rows, keep: bool) -> None:
        """The TPS / TVQ of the purchase (decision 0023) into dTotalTPSCalc / dTotalTVPCalc, taxDiff and
        taxWarnings of `out` (`lines`: computed lines). keep=True (a saved invoice shown): dTotalTPS / dTotalTVP are
        left as saved; else they follow the calculation until typed by hand (matching.follow_tax; before any
        calculation only a new invoice follows)."""
        warnings: Warnings = []
        out["taxWarnings"] = warnings
        if self.taxes is None:
            return
        amounts = [(matching.product_of(ln.get("cCodeProduit")), ln.get("dMontant")) for ln in lines]
        on = text(out.get("dDateFacture")) or today()
        supplier = text(out.get("cNoFourn"))
        calc = self.taxes.of_lines(supplier, amounts, to_decimal(out.get("dTransport")), on, warnings)
        gaps = []
        new = int_or_none(out.get("id")) is None
        for f, value in zip(("dTotalTPS", "dTotalTVP"), calc, strict=True):
            if keep:
                out[f] = money(out.get(f))
            else:
                out[f] = matching.follow_tax(out.get(f), out.get(f + "Calc"), value, new)
            out[f + "Calc"] = money(value)
            if matching.tax_gap(out[f], value):
                gaps.append({"f": f, "dCalc": money(value)})
        out["taxDiff"] = gaps

    def _locked(self, no: int) -> Row:
        """The invoice, its row locked until the end of the request (the status is read after the lock)."""
        if not repo.inv_lock(no):
            raise NotFound()
        return self.get(no)

    def exists(self, supplier: str, number_: str, exclude_no: int | None = None) -> bool:
        return repo.inv_duplicate(supplier, number_, exclude_no)

    @staticmethod
    def _status(p: Row, current: str | None) -> str:
        """The status asked for: one of INVOICE_STATUSES (422 invalid_choice), reachable from `current` (409)."""
        status = text(p.get("cStatut")) or current or "Draft"
        if status not in INVOICE_STATUSES:
            raise AppError("invalid_choice", "cStatut")
        if current is not None and status not in INVOICE_NEXT.get(current, (current,)):
            raise AppError("invalid_transition", "cStatut", 409, detail=f"{current} -> {status}")
        return status

    def fill_lines(self, lines: Iterable[Any], po: str, first: Callable[[Row], Row | None] | None = None) -> None:
        """The empty GL account, cost center and project of invoice lines (dicts, changed in place) from `first`
        (the reception line a billable line comes from), the reception line of the same product on the line's
        reception, then the PO line of that product (the invoice's PO), then the product (decision 0026)."""
        if self.fill_accounts is None:
            return
        po_lines = _first_by_product((repo.po_get(po)[0] or {}).get("ttPOdetail") or [], "cProductcode") if po else {}
        receptions: dict[str, dict[str, Row]] = {}

        def sources(ln: Row) -> list[Row | None]:
            no, code = text(ln.get("iNoReception")), text(ln.get("cCodeProduit")).upper()
            if no and no != "0" and no not in receptions:
                receptions[no] = _first_by_product((repo.rec_get(no)[0] or {}).get("Articles") or [], "CodeArticle")
            return [first(ln) if first is not None else None, receptions.get(no, {}).get(code), po_lines.get(code)]

        self.fill_accounts([ln for ln in lines if invoice_line_kept(ln)], "cCodeProduit", "purchase", sources)

    @staticmethod
    def _po_of_receptions(inv: Row) -> str:
        """The PO of an invoice that names receptions and no PO: theirs, when they are all of one PO of the invoice's
        supplier (decision 0047: it is matched like an invoice with its PO); else ""."""
        numbers = BillingService.named(inv)
        po_of = repo.po_of_receptions(numbers)
        pos = set(po_of.values())
        if not numbers or set(po_of) != numbers or len(pos) != 1:
            return ""
        cpo = pos.pop()
        po = PurchaseOrderService.view(cpo, repo.po_get(cpo)) if cpo else None
        return cpo if po is not None and _same(po["cSupplierCode"], inv.get("cNoFourn")) else ""

    def _from_payload(self, p: Row, inv: Row, saved: Iterable[Row] = ()) -> Row:
        for f in INVOICE_TEXT:
            if f in p:
                inv[f] = text(p[f])
        for f in INVOICE_AMOUNTS:
            inv[f] = p.get(f, inv.get(f))
        inv["lines"] = _copy_lines(p)
        inv["cDevise"] = currency_code(inv.get("cDevise"), "cDevise") or self.company_currency() or "CAD"
        if not text(inv.get("cNoCommAch")):
            inv["cNoCommAch"] = self._po_of_receptions(inv)
        self.fill_lines(inv["lines"], text(inv.get("cNoCommAch")))
        if self.check_lines:
            self.check_lines(inv["lines"])
        inv["cStatut"] = inv.get("cStatut") or "Draft"
        return compute_invoice(inv, self.supplier_name, saved)

    @staticmethod
    def check_po(inv: Row) -> None:
        """The PO an invoice names (cNoCommAch) exists (422 unknown_ref) and is of the invoice's supplier (422
        supplier_mismatch, detail: the PO's supplier), ignoring case (decision 0027). An invoice without a PO is
        allowed (decision 0024). Called once BillingService.lock_for locked the PO (decision 0008 order)."""
        cpo = text(inv.get("cNoCommAch"))
        if not cpo:
            return
        po = PurchaseOrderService.view(cpo, repo.po_get(cpo))
        if po is None:
            raise AppError("unknown_ref", "cNoCommAch")
        if po["cSupplierCode"] and not _same(inv.get("cNoFourn"), po["cSupplierCode"]):
            raise AppError("supplier_mismatch", "cNoFourn", detail=po["cSupplierCode"])

    # ------------------------------------------------------------------ receptions and match (decision 0024)

    def check_receptions(self, inv: Row, exclude: int | None) -> None:
        """The receptions named on the lines of an ERP invoice: each exists (422 unknown_reception), is of the
        invoice's supplier (422 reception_supplier) and of its PO when it has one (422 reception_po), and the other
        invoices (all but `exclude`) do not already bill all it received of the line's product (409
        reception_invoiced). The detail names the line and the reception ("line 2: 700101")."""
        lines = inv.get("lines") or []
        numbers = {text(ln.get("iNoReception")) for ln in lines} - {"", "0"}
        if not numbers:
            return
        state = self.billing.state(numbers, exclude=exclude)
        po_of = state.po_of
        po = text(inv.get("cNoCommAch"))
        for i, ln in enumerate(lines, 1):
            no = text(ln.get("iNoReception"))
            if no in ("", "0"):
                continue
            det, unb = state.records.get(no, (None, None))
            where = f"line {i}: {no}"
            if det is None and unb is None:
                raise AppError("unknown_reception", "lines", detail=where)
            supplier = text((det or unb or {}).get("CodeFournisseur"))
            if supplier and not _same(supplier, inv.get("cNoFourn")):
                raise AppError("reception_supplier", "lines", detail=f"{where} ({supplier})")
            if po and not _same(po_of[no], po):
                raise AppError("reception_po", "lines", detail=f"{where} ({po_of[no]})")
            got = matching.received(det)
            product = text(ln.get("cCodeProduit")).upper()
            if product in got and state.settled.open_for(no, po_of[no], product) <= 0:
                raise AppError("reception_invoiced", "lines", 409, detail=where)

    def _state(self, inv: Row, exclude: int | None) -> BillingState | None:
        """The receptions of the invoice's PO and of its lines, and what the other invoices (all but `exclude`) bill of
        them; None for an invoice without a PO and a reception."""
        po, numbers = text(inv.get("cNoCommAch")), self.billing.named(inv)
        return self.billing.state(numbers, [po], exclude) if po or numbers else None

    def match(self, inv: Row, state: BillingState | None, tolerance: Decimal | None = None) -> Matches | None:
        """The 3-way match of the (computed) lines of an invoice against what the other invoices (`state`, see _state)
        left to invoice; None for an invoice without a PO and a reception. Without a PO, a line that names a reception
        is matched with the reception's PO (decision 0047). `tolerance`: the company's (self.tolerance()) when not
        given. A product that is not stocked (freight, a service), is not on the PO and was not received on it is a
        charge, not goods, as a line without a product: it is listed as not checked, whoever gave the PO."""
        if state is None:
            return None
        po, lines = text(inv.get("cNoCommAch")), inv.get("lines") or []
        tol = self.tolerance() if tolerance is None else tolerance
        groups: dict[str, list[int]] = {}  # PO -> its lines ("": a line with neither, not matched)
        for i, ln in enumerate(lines):
            groups.setdefault(po or state.po_of.get(text(ln.get("iNoReception")), ""), []).append(i)
        open_rec: dict[tuple[str, str], Decimal] = {}
        rec_prices: dict[tuple[str, str], list[Decimal]] = {}
        for no, (det, _unb) in state.records.items():
            for p in matching.received(det):
                open_rec[(no, p)] = state.settled.open_for(no, state.po_of[no], p)
            for p, received_at in matching.reception_prices(det).items():
                rec_prices[(no, p)] = received_at
        out: Matches = [None] * len(lines)
        for cpo, group in groups.items():
            if not cpo and not any(text(lines[i].get("iNoReception")) in state.records for i in group):
                continue
            po_det = repo.po_get(cpo)[0] if cpo else None
            tiers = matching.price_tiers(po_det, state.received(cpo))
            for b in state.billed:  # what the other invoices took of each price
                if b.price is not None and b.product in tiers and (state.po_of.get(b.reception) or b.po) == cpo:
                    tiers[b.product].bill(b.qty, b.price, tol, force=True)
            open_po = {p: q for (c, p), q in state.settled.left_po.items() if c == cpo}
            prices = matching.po_prices(po_det)
            for i in group:
                p = matching.product_of(lines[i].get("cCodeProduit"))
                if p and p not in prices and p not in open_po and self.is_charge(p):
                    out[i] = matching.not_checked()
            group = [i for i in group if out[i] is None]
            mine = [lines[i] for i in group]
            found = matching.match_lines(mine, prices, open_rec, open_po, tol, rec_prices, tiers)
            for i, m in zip(group, found, strict=True):
                out[i] = m
        return out

    def currency_gap(self, inv: Row, state: BillingState | None) -> Row | None:
        """The currency an invoice should be in when it is in another one: {"cDevise", "cExpected"}, else None. Its
        prices are compared with those of the receptions its lines name; without one, of the receptions of its PO;
        without a reception, of its PO (when its currency is known). The first rule that gives a currency applies."""
        if state is None:
            return None
        company = text(self.company_currency()).upper() or "CAD"
        mine = text(inv.get("cDevise")).upper() or company
        named = self.billing.named(inv)
        recs = [r for no, r in state.records.items() if no in named or not named]
        found = sorted({reception_currency(det, unb, company).upper() for det, unb in recs})
        if not found:
            po_det = repo.po_get(text(inv.get("cNoCommAch")))[0] or {}
            found = [cur] if (cur := text(po_det.get("ttPOheader", {}).get("cDevise")).upper()) else []
        wrong = found != [mine] if named else mine not in found
        return {"cDevise": mine, "cExpected": ", ".join(found)} if found and wrong else None

    def _check_match(self, inv: Row, exclude: int | None) -> None:
        """An invoice going to Posted (or Paid) is refused while it is in another currency than its receptions or its
        PO (409 currency_mismatch, "CAD / USD"), or its match has a blocking line (409 match_failed)."""
        state = self._state(inv, exclude)
        gap = self.currency_gap(inv, state)
        if gap is not None:
            raise AppError("currency_mismatch", "cDevise", 409, detail=f"{gap['cDevise']} / {gap['cExpected']}")
        matches = self.match(inv, state)
        if matches and any(m is not None and m["blocking"] for m in matches):
            raise AppError("match_failed", "lines", 409, detail=matching.blocking_detail(matches))

    def calc(self, payload: Row) -> Row:
        """The invoice of the form with what the server calculates, nothing saved (POST /api/invoices/calc): the
        lines as sent, in the same order, each with its match; the subtotal and total; the TPS / TVQ of the
        purchase (dTotalTPSCalc / dTotalTVPCalc) and the ones kept in dTotalTPS / dTotalTVP (matching.follow_tax:
        they follow the calculation until the user types another amount); taxDiff, the taxes typed that differ
        from the calculated ones by more than 0.02 (a warning); taxWarnings (a tax without a rate at the date);
        matchSummary (None without a PO and a reception); currencyGap (currency_gap). dMontantCalc of a line: its
        amount on the invoice, which the unit cost shown with 4 decimals does not always give (the form shows it)."""
        out = copy.deepcopy(payload)
        sent = [ln for ln in out.get("lines") or [] if isinstance(ln, dict)]
        out["lines"] = sent
        kept = [ln for ln in sent if invoice_line_kept(ln)]
        self.fill_lines(kept, text(out.get("cNoCommAch")))  # the lines come back with their accounts (0026)
        no = int_or_none(out.get("id"))
        stored = (repo.inv_get(no) if no is not None else None) or {}
        inv = {**copy.deepcopy(out), "lines": copy.deepcopy(kept)}
        inv = compute_invoice(inv, self.supplier_name, stored.get("lines") or [])
        out["cNomFourn"] = inv["cNomFourn"]
        tolerance = self.tolerance()  # the company profile, read once
        self._taxes(out, inv["lines"], keep=False)
        sub = to_decimal(inv["dSousTotal"])
        out["dSousTotal"] = money(sub)
        out["dTotalFacture"] = money(sub + sum((to_decimal(out.get(f)) for f in INVOICE_AMOUNTS), Decimal(0)))
        state = self._state(inv, no)
        matches = self.match(inv, state, tolerance)
        out["currencyGap"] = self.currency_gap(inv, state)
        for ln in sent:
            ln["match"] = None
        for ln, computed in zip(kept, inv["lines"], strict=True):
            ln["dMontantCalc"] = computed["dMontant"]
        for ln, m in zip(kept, matches or Matches(), strict=False):
            ln["match"] = m
        out["matchSummary"] = matching.summary(matches, tolerance) if matches is not None else None
        return out

    def billable(self, po: str = "", reception: str = "", exclude: int | None = None) -> Row:
        """What is left to invoice of a PO (each of its receptions), or of one reception (GET /api/invoices/billable):
        the PO's supplier and the currency of its receptions, and one line per reception line received and not
        invoiced yet by the other invoices (all but `exclude`, the invoice being edited): matching.billable_lines.
        The lines of an invoice of the PO without a reception number are taken off the receptions of the PO."""
        po, reception = text(po), text(reception)
        if reception:
            det, unb = repo.rec_get(reception)
            if det is None and unb is None:
                raise AppError("unknown_reception", "iNoReception")
            rec_po = text((det or unb or {}).get("NoBonCommande"))
            if po and not _same(po, rec_po):
                raise AppError("reception_po", "iNoReception", detail=f"{reception} ({rec_po})")
            po = po or rec_po
            recs: list[tuple[str, Row | None, Row | None]] = [(reception, det, unb)]
        elif po:
            recs = repo.receptions_of_po(po)
        else:
            raise AppError("required", "cNoCommAch")
        po_det, po_unb = repo.po_get(po)
        view = PurchaseOrderService.view(po, (po_det, po_unb))
        if view is None:
            raise AppError("unknown_ref", "cNoCommAch")
        settled = self.billing.state([reception] if reception else [], [po], exclude).settled
        lines: Rows = []
        prices = matching.po_prices(po_det)
        for no, det, _u in recs:
            lines.extend(matching.billable_lines(no, det, settled.taken, prices, settled))
        if self.fill_accounts is not None:
            # the accounts of the reception line, else the PO line's, else the product's: given to the fill as its
            # first source (not copied), so an account, cost center or project no longer usable is left out
            copied = [{f: ln.get(f, "") for f in ACCOUNT_FIELDS} for ln in lines]
            for ln in lines:
                ln.update({f: "" for f in ACCOUNT_FIELDS})
            source = {id(ln): c for ln, c in zip(lines, copied, strict=True)}
            self.fill_lines(lines, po, lambda ln: source.get(id(ln)))
        # the currency of the receptions (unbilled record, else lines), else the PO's
        currency = next((cur for _no, det, unb in recs if (cur := reception_currency(det, unb, ""))), view["cDevise"])
        return {
            "cNoCommAch": po,
            "cNoFourn": view["cSupplierCode"],
            "cNomFourn": view["cSupplierName"],
            "cDevise": currency or self.company_currency() or "CAD",
            "lines": lines,
        }

    def reception_lookup(self, args: Mapping[str, str]) -> tuple[Rows, int]:
        """The receptions with something left to invoice, of a supplier (args supplier) and / or a PO (args po), for
        the invoice lines (args inv: the invoice being edited, its own lines do not count)."""
        supplier, po = text(args.get("supplier")), text(args.get("po"))
        if not supplier and not po:
            return [], 500  # no supplier and no PO yet: nothing to propose
        exclude = int_or_none(args.get("inv"))
        rows = repo.reception_details(supplier, po)  # filtered in the query
        settled = self.billing.state([no for no, _d in rows], exclude=exclude).settled
        waiting = {no for (no, _line), left in settled.left.items() if left > 0}
        out = []
        for no, det in rows:
            if no in waiting:
                label = f"{text(det.get('DateReception'))} — {text(det.get('NoBonCommande'))}"
                out.append({"code": no, "label": label})
        return out, 500

    # ------------------------------------------------------------------ create, save, delete

    def create(self, p: Row) -> Row:
        require(p, "cNoFourn", "cNoFacture", "dDateFacture")
        if self.exists(text(p["cNoFourn"]), text(p["cNoFacture"])):
            raise AppError("duplicate", "cNoFacture", 409)
        p = {**p, "cStatut": self._status(p, None)}
        inv = self._from_payload(p, {"cSource": "ERP"})
        self.billing.lock_for([inv])  # its PO and receptions, before it refers to them
        self.check_po(inv)
        self.check_receptions(inv, None)
        if inv["cStatut"] in INVOICE_LOCKED:
            self._check_match(inv, None)
        pos = [text(inv.get("cNoCommAch"))]
        was = self.billing.fully_billed(pos)
        inv["id"] = self.numbering.next("AP_INVOICE")
        versioning.bump(inv)
        repo.inv_put(inv)
        self.billing.refresh(self.billing.named(inv), pos, was)
        if inv["cStatut"] in INVOICE_LOCKED:
            self._posted(inv)
        return self.view(inv)

    def update(self, no: int, p: Row, if_match: str | None = None) -> Row:
        """Save an invoice (409 stale_version when the version sent is not the current one, decision 0047). Draft / Approved: everything may change; a reception taken off its lines is unbilled
        again. Posted: only its payment (cStatut Paid) is saved, the rest of the payload is ignored; Paid: 409.
        Going to Posted: refused while the match has a blocking line (409 match_failed)."""
        inv = self._locked(no)
        versioning.check(inv, versioning.expected(p, if_match))
        versioning.bump(inv)
        current = text(inv.get("cStatut")) or "Draft"
        status = self._status(p, current)
        if current in INVOICE_LOCKED:
            if status == current:
                raise AppError("posted", "cStatut", 409)
            inv["cStatut"] = status  # Posted -> Paid
            repo.inv_put(inv)
            return self.view(inv)
        require(p, "cNoFourn", "cNoFacture", "dDateFacture")
        if self.exists(text(p["cNoFourn"]), text(p["cNoFacture"]), no):
            raise AppError("duplicate", "cNoFacture", 409)
        old = copy.deepcopy(inv)
        self._from_payload({**p, "cStatut": status}, inv, old.get("lines") or [])
        self.billing.lock_for([old, inv])  # every PO and reception it billed or bills, once, in order
        if not _same(old.get("cNoCommAch"), inv.get("cNoCommAch")) or not _same(
            old.get("cNoFourn"), inv.get("cNoFourn")
        ):
            self.check_po(inv)  # an older invoice whose PO is gone is still saved while neither changes (0027)
        self.check_receptions(inv, no)
        if status in INVOICE_LOCKED:
            self._check_match(inv, no)
        pos = {text(old.get("cNoCommAch")), text(inv.get("cNoCommAch"))}
        pos |= set(repo.po_of_receptions(self.billing.covered(old)).values())
        was = self.billing.fully_billed(pos)
        repo.inv_put(inv)
        self.billing.refresh(self.billing.named(old) | self.billing.named(inv), pos, was)
        if status in INVOICE_LOCKED:  # from Draft / Approved (a Posted invoice returned above: Paid adjusts nothing)
            self._posted(inv)
        return self.view(inv)

    def delete(self, no: int) -> None:
        """Delete a Draft / Approved invoice (409 once Posted): what it billed is unbilled again."""
        inv = self._locked(no)
        if text(inv.get("cStatut")) in INVOICE_LOCKED:
            raise AppError("posted", "cStatut", 409)
        self.billing.lock_for([inv])
        covered = self.billing.covered(inv)
        pos = {text(inv.get("cNoCommAch")), *repo.po_of_receptions(covered).values()}
        was = self.billing.fully_billed(pos)
        repo.inv_delete(no)
        self.billing.refresh(covered, pos, was)

    def add(self, inv: Row) -> Row:
        """Number, compute, save and bill an invoice built by a service (e.g. sent by SkyAI): no reception check
        and no match refusal (the web services' contract is unchanged), but its PO must exist and be of its supplier
        (422 unknown_ref / supplier_mismatch, decision 0027). The empty accounts of the lines are filled
        (decision 0026); the ones sent are kept."""
        self.fill_lines(inv.get("lines") or [], text(inv.get("cNoCommAch")))
        compute_invoice(inv, self.supplier_name)
        self.billing.lock_for([inv])
        self.check_po(inv)  # the PO named must exist and be the supplier's (decision 0027)
        pos = [text(inv.get("cNoCommAch"))]
        was = self.billing.fully_billed(pos)
        inv["id"] = self.numbering.next("AP_INVOICE")
        versioning.bump(inv)
        repo.inv_put(inv)
        self.billing.refresh(self.billing.named(inv), pos, was)
        if text(inv.get("cStatut")) in INVOICE_LOCKED and self.on_posted is not None:
            # SkyAI's posted invoice (its answer does not change): the invoice is kept even when the cost adjustment
            # fails unexpectedly (a savepoint undoes only the adjustment; logged); the screens' path stays strict
            point = repo.savepoint()
            try:
                self._posted(inv)
                point.commit()
            except Exception:
                point.rollback()
                logger.exception("apInvoice: stock cost of invoice %s not adjusted", inv.get("id"))
        return inv

    def _currency_of_po(self, cpo: str) -> str:
        """The currency of the receptions of a PO, else the PO's; "" when neither says."""
        recs = repo.receptions_of_po(cpo) if cpo else []
        first = next((cur for _n, det, unb in recs if (cur := reception_currency(det, unb, ""))), "")
        return first or (text(((repo.po_get(cpo)[0] or {}).get("ttPOheader") or {}).get("cDevise")) if cpo else "")

    def from_powerware(self, header: Row, lines: Iterable[Row]) -> Row:
        """An ERP invoice from a PowerWARE dsInput (ttInputHD / ttInputDT), as SkyAI sends it. The dsInput has no
        currency: it is that of the receptions its lines name, else of its PO, else the company's (decision 0047)."""
        inv: Row = {
            "cNoFourn": header.get("cNoFourn", ""),
            "cNoFacture": header.get("cNoFacture", ""),
            "dDateFacture": header.get("dDateFacture", "") or today(),
            # "0" is SkyAI's "no PO", as for iNoReception (decision 0027)
            "cNoCommAch": "" if header.get("cNoCommAch", "") in ("", "0") else header.get("cNoCommAch", ""),
            "cDevise": "",
            "cStatut": "Draft" if boolean(header.get("lIncomplete")) else "Posted",
            "cSource": "SkyAI",
            "dTransport": header.get("dTransport", "0"),
            "dTotalTPS": header.get("dTotalTPS", "0"),
            "dTotalTVP": header.get("dTotalTVP", "0"),
            "lines": [],
        }
        for d in lines:
            rec_no = d.get("iNoReception", "")
            rec_no = "" if rec_no in ("", "0") else rec_no
            code = d.get("cCodeProduit", "")
            desc = ""
            if rec_no:
                rec = self.receptions.detail(rec_no)
                art = next((a for a in (rec or {}).get("Articles", []) if a.get("CodeArticle") == code), None)
                desc = (art or {}).get("Description", "")
                inv["cDevise"] = inv["cDevise"] or reception_currency(rec, None, "")
            inv["lines"].append(
                {
                    "cCodeProduit": code,
                    "cDescription": desc,
                    "dQuantite": d.get("dQteFacturee") or d.get("dQuantite") or "1",
                    "dCoutUnitaire": d.get("dCoutUnitaire", ""),
                    "dMontant": d.get("dMontant", ""),
                    "cGL": d.get("cGL", ""),
                    "cCC1": d.get("cCC1", ""),
                    "cCC2": d.get("cCC2", ""),
                    "iNoReception": rec_no,
                }
            )
        inv["cDevise"] = inv["cDevise"] or self._currency_of_po(inv["cNoCommAch"]) or self.company_currency() or "CAD"
        if header.get("dTotalFacture"):
            inv["dTotalFacture"] = money(header["dTotalFacture"])
            inv["_keepTotal"] = True
        return self.add(inv)

    @staticmethod
    def prepare_seed(invoices: Iterable[Row], supplier_name: NameOf) -> Rows:
        """The seed invoices numbered 1, 2, ... and computed (no database: done at start-up)."""
        out = []
        for i, raw in enumerate(invoices, 1):
            inv = copy.deepcopy(raw)
            inv["id"] = i
            out.append(compute_invoice(inv, supplier_name))
        return out

    def dashboard(self) -> Row:
        invoices = self.list()
        open_inv = [i for i in invoices if i.get("cStatut") in ("Draft", "Approved")]
        return {
            "invoices": len(invoices),
            "openInvoices": len(open_inv),
            "openInvoicesAmount": float(money(sum((to_decimal(i.get("dTotalFacture")) for i in open_inv), Decimal(0)))),
            "recentInvoices": [self.with_count(i) for i in sorted(invoices, key=lambda i: i["id"], reverse=True)[:5]],
        }
