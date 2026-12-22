"""Purchasing rules: purchase orders, receptions, supplier invoices, billing and document numbering.

The records keep the PowerWARE shape that SkyAI reads (see repository.py): a purchase order is a detail
(ttPOheader + ttPOdetail) and, while not fully invoiced, an "unbilled" record; a reception likewise.
The services build the screens' views from them and apply the rules when they change.

Amounts are computed in Decimal and rounded once (decision 0004); the quantities of the lines keep up to 4
decimals, like the stock. A flow that checks a status and then writes locks the document first (decision 0003).
The statuses of a supplier invoice and what each one allows: decision 0008.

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
from decimal import Decimal
from typing import Any, Protocol

from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.values import boolean, decimal_text, money, now, number, quantity, text, to_decimal, today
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
        view = self.find(cpo)
        if view is None:
            raise NotFound()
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
        payload = {**self._checked(payload), "lUnbilled": True}  # it waits for its invoice (only billing changes it)
        return self.save(cpo, self.with_taxes(payload) if recalc_taxes else payload, filled=True)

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

    def update(self, cpo: str, payload: Row, recalc_taxes: bool = False) -> Row:
        """Save a PO. Once a reception or a supplier invoice refers to it, its products and quantities are kept
        (409 po_in_use): the receptions and the invoices were checked against them. Prices, dates and the other
        header fields may still change. recalc_taxes: as create()."""
        if not repo.po_lock(cpo):
            raise NotFound()
        current = self.get(cpo)
        require(payload, "cSupplierCode")
        check_po_values(payload, saved=current["lines"])
        if not _same(payload.get("cSupplierCode"), current["cSupplierCode"]):
            self._check_supplier(payload["cSupplierCode"])  # a PO kept with its supplier of before is not refused
        if self._referenced(cpo):
            if self._quantities(payload.get("lines") or []) != self._quantities(current["lines"]):
                raise AppError("po_in_use", "lines", 409)
            if not _same(payload.get("cSupplierCode"), current["cSupplierCode"]):
                raise AppError("po_in_use", "cSupplierCode", 409)
        # "Not invoiced yet" belongs to the supplier invoices (BillingService, decision 0024): a save of the form
        # keeps it as it is (a form opened before the invoice would re-open a billed PO for getUnbilledPO.p)
        payload = {**self._checked(payload), "lUnbilled": current["lUnbilled"]}
        return self.save(cpo, self.with_taxes(payload) if recalc_taxes else payload, filled=True)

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
        header = {f: text(p.get(f)) for f in PO_HEADER_TEXT}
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
        if det is None:
            det = {"COMPANY": company, "cPO": cpo, "ttPOheader": {}, "ttPOdetail": []}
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
        """Unit cost of the product on the supplier's most recent PO (0 when never ordered)."""
        best: tuple[str, float] | None = None
        for po in repo.po_details_list():
            h = po.get("ttPOheader", {})
            if h.get("cSupplierCode") != supplier:
                continue
            for ln in po.get("ttPOdetail", []):
                if ln.get("cProductcode") == product and (best is None or h.get("dOrderDate", "") > best[0]):
                    best = (h.get("dOrderDate", ""), number(ln.get("dUnitCost")))
        return best[1] if best else 0.0

    def quantities_on_order(self) -> dict[str, float]:
        """PRODUCT -> quantity ordered on open POs (not invoiced yet) and not received yet, for every product at
        once (two queries: the open PO lines, the quantities received by PO and product)."""
        received = repo.received_by_po_product()
        ordered: dict[str, float] = {}
        got: dict[str, float] = {}
        seen: set[tuple[str, str]] = set()
        for cpo, code, qty in repo.ordered_on_open_pos():
            ordered[code] = ordered.get(code, 0.0) + qty
            if (cpo, code) not in seen:
                seen.add((cpo, code))
                got[code] = got.get(code, 0.0) + received.get((cpo, code), 0.0)
        return {code: max(0.0, qty - got.get(code, 0.0)) for code, qty in ordered.items()}

    def quantity_on_order(self, product: str) -> float:
        """Quantity of a product ordered on open POs (not invoiced yet) and not received yet."""
        return self.quantities_on_order().get(text(product).upper(), 0.0)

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
        self.refresh_billing: Callable[[Iterable[str], Iterable[str]], None] | None = None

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
            "Devise": text((unb or {}).get("Devise"))
            or next((text(a.get("Devise")) for a in (det or {}).get("Articles", []) if a.get("Devise")), "")
            or company_currency
            or "CAD",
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
        view = self.find(no)
        if view is None:
            raise NotFound()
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
        """The PO of the reception exists and is the supplier's (the supplier is taken from the PO when empty)."""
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
        self._check_po(payload)
        payload = self.with_accounts(payload)
        if self.check_lines:
            self.check_lines(payload.get("lines") or [])
        payload = {**payload, "lUnbilled": True}  # a new reception waits for its invoice (decision 0024)
        return self.save(no, self.with_taxes(payload) if recalc_taxes else payload, filled=True)

    def update(self, no: str, payload: Row, recalc_taxes: bool = False) -> Row:
        # lock order (decision 0008): the PO(s) first, then the reception
        before = self.find(no)
        for cpo in sorted({text(payload.get("NoBonCommande")), text((before or {}).get("NoBonCommande"))} - {""}):
            repo.po_lock(cpo)
        current = self.not_posted(no, lock=True)
        require(payload, "NoBonCommande", "DateReception")
        # a reception keeps its PO and supplier as they were (an older one may refer to a PO that is gone);
        # a new PO or supplier is checked like on a new reception
        if not _same(payload.get("NoBonCommande"), current["NoBonCommande"]) or not _same(
            payload.get("CodeFournisseur") or current["CodeFournisseur"], current["CodeFournisseur"]
        ):
            self._check_po(payload)
        payload = self.with_accounts(payload)
        if self.check_lines:
            self.check_lines(payload.get("lines") or [])
        if recalc_taxes:
            payload = self.with_taxes(payload, current["CodeFournisseur"])
        # "Not invoiced yet" belongs to the supplier invoices (BillingService, decision 0024): a save of the form
        # (Save, Check, Put in stock) keeps it as it is. A form opened before its invoice was saved sent True and
        # made a billed reception unbilled again, for good once it was put in the stock (locked).
        view = self.save(no, {**payload, "lUnbilled": current["lUnbilled"]}, filled=True)
        if self.refresh_billing is not None:
            # its quantities may have changed: billed again from what the invoices bill (the POs and the reception
            # are already locked, in the order of decision 0008)
            pos = {text(payload.get("NoBonCommande")), text(current["NoBonCommande"])}
            self.refresh_billing([no], pos)
            view = self.get(no)
        return view

    def delete(self, no: str) -> None:
        """Delete a reception not in the stock yet; its PO is billed again from its other receptions (a PO whose
        last unbilled reception is deleted is billed). Lock order (decision 0008): the PO, then the reception."""
        before = self.find(no)
        cpo = text((before or {}).get("NoBonCommande"))
        if cpo:
            repo.po_lock(cpo)
        current = self.not_posted(no, lock=True)
        if not _same(current.get("NoBonCommande"), cpo):  # moved to another PO meanwhile: that PO is not locked
            raise AppError("conflict", "NoBonCommande", 409)
        repo.rec_put(no, None, None)
        if self.refresh_billing is not None and cpo:
            self.refresh_billing([], [cpo])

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
        still waits for after its other receptions (over_po, detail = the open quantity). Warnings: posting is
        not refused (a supplier may ship more, a PO may be incomplete)."""
        if self.pos is None:
            return []
        open_qty = self.pos.open_quantities(text(rec.get("NoBonCommande")), exclude_reception=rec["NoReception"])
        if not open_qty:  # unknown PO (an older reception), or a PO without product lines: nothing to compare
            return []
        out: Rows = []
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


class BillingService:
    """What an invoice bills. An invoice bills the receptions on its lines (iNoReception); an invoice with a PO and
    no reception numbers bills every reception of that PO. A reception is billed (it leaves getUnbilledReceiving.p)
    once the invoices bill all it received: for each of its products, the quantity of the invoice lines naming it
    reaches the quantity received (decision 0024); an invoice of its PO without reception numbers bills it whole.
    A PO whose receptions are all billed leaves getUnbilledPO.p. After an invoice is created, saved or deleted,
    `refresh` sets the flags again of the receptions it billed or bills (and of their POs), from all the invoices.

    Locks (decision 0008): the invoice row, then the POs, then the receptions (each sorted), then the products; the
    billing flags are written column by column (rec_set_billed / rec_set_unbilled...), never the whole document, so
    a reception put into the stock or a PO edited at the same time keeps its change."""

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

    def refresh(self, numbers: Iterable[str], pos: Iterable[str] = ()) -> None:
        """Set again the billing flags of the receptions `numbers` (and of their POs and `pos`) from what all the
        invoices bill now. Call it after the invoice is written or deleted, with what it billed before and bills
        now, once lock_for() locked them: what the other invoices bill is read after the locks (two invoices of one
        reception deleted together: the second sees the first gone)."""
        numbers = set(numbers) - {"", "0"}
        po_of = repo.po_of_receptions(numbers)
        invoiced = repo.invoiced_quantities(numbers)
        whole = repo.po_wide_invoiced(set(po_of.values()))
        for no in sorted(numbers):
            det, unb = repo.rec_get(no)
            if det is None and unb is None:
                continue  # unknown (an unbilled-only record is gone once billed)
            billed = po_of.get(no) in whole or matching.fully_invoiced(det, invoiced, no)
            if billed and unb is not None:
                repo.rec_set_billed([no])
            elif not billed and unb is None and det is not None:
                repo.rec_set_unbilled(no, unbilled_reception_record(no, det, None, self.company_currency()))
        for cpo in sorted((set(pos) | set(po_of.values())) - {""}):
            det, unb = repo.po_get(cpo)
            recs = repo.receptions_of_po(cpo)
            still_open = any(u is not None for _n, _d, u in recs)
            if unb is not None and recs and not still_open:
                repo.po_set_billed([cpo])
            elif unb is None and det is not None and still_open:
                repo.po_set_unbilled(cpo, unbilled_po_record(cpo, det))

    @staticmethod
    def covered(invoice: Row) -> set[str]:
        """The receptions an invoice bills: those of its lines, else (a PO and no reception number) every reception
        of its PO."""
        recs = {text(ln.get("iNoReception")) for ln in invoice.get("lines") or []} - {"", "0"}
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


def compute_invoice(inv: Row, supplier_name: NameOf) -> Row:
    """Clean the lines (empty ones dropped, amount = quantity x unit cost) and compute the totals of an invoice.
    A total given by the supplier (_keepTotal) is kept as is."""
    lines = []
    for ln in inv.get("lines") or []:
        if not invoice_line_kept(ln):
            continue
        qty = to_decimal(ln.get("dQuantite")) if decimal_text(ln.get("dQuantite"), "") else Decimal(1)
        unit = to_decimal(ln.get("dCoutUnitaire"))
        line_amount = qty * unit if unit else to_decimal(ln.get("dMontant"))
        lines.append(
            {
                "cCodeProduit": text(ln.get("cCodeProduit")) or "LINE",
                "cDescription": text(ln.get("cDescription")),
                "dQuantite": quantity(qty),
                "dCoutUnitaire": money(unit if unit else line_amount / (qty or 1)),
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
    price differs from the PO's by more than the tolerance (company setting) - 409 match_failed. SkyAI's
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
        matches = self.match(out, int_or_none(out.get("id")), tolerance)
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

    def _from_payload(self, p: Row, inv: Row) -> Row:
        for f in INVOICE_TEXT:
            if f in p:
                inv[f] = text(p[f])
        for f in INVOICE_AMOUNTS:
            inv[f] = p.get(f, inv.get(f))
        inv["lines"] = _copy_lines(p)
        self.fill_lines(inv["lines"], text(inv.get("cNoCommAch")))
        if self.check_lines:
            self.check_lines(inv["lines"])
        inv["cDevise"] = inv.get("cDevise") or self.company_currency() or "CAD"
        inv["cStatut"] = inv.get("cStatut") or "Draft"
        return compute_invoice(inv, self.supplier_name)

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
        records = {no: repo.rec_get(no) for no in sorted(numbers)}
        invoiced = repo.invoiced_quantities(numbers, exclude)
        po_of = {no: text((r[0] or r[1] or {}).get("NoBonCommande")) for no, r in records.items()}
        whole = repo.po_wide_invoiced(set(po_of.values()), exclude)
        po = text(inv.get("cNoCommAch"))
        for i, ln in enumerate(lines, 1):
            no = text(ln.get("iNoReception"))
            if no in ("", "0"):
                continue
            det, unb = records[no]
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
            done = po_of[no] in whole or (
                product in got and matching.of_reception(invoiced, no).get(product, Decimal(0)) >= got[product]
            )
            if done:
                raise AppError("reception_invoiced", "lines", 409, detail=where)

    def match(self, inv: Row, exclude: int | None, tolerance: Decimal | None = None) -> Matches | None:
        """The 3-way match of the (computed) lines of an invoice with a PO, against what the other invoices (all but
        `exclude`) left to invoice; None for an invoice without a PO (matching.match_lines). `tolerance`: the
        company's (self.tolerance()) when not given."""
        po = text(inv.get("cNoCommAch"))
        if not po:
            return None
        lines = inv.get("lines") or []
        po_det = repo.po_get(po)[0]
        recs: dict[str, Row | None] = {no: det for no, det, _u in repo.receptions_of_po(po)}
        for no in sorted({text(ln.get("iNoReception")) for ln in lines} - {"", "0"} - set(recs)):
            recs[no] = repo.rec_get(no)[0]
        invoiced = repo.invoiced_quantities(recs, exclude)
        rec_po = {no: text((det or {}).get("NoBonCommande")) or po for no, det in recs.items()}
        whole = repo.po_wide_invoiced(set(rec_po.values()), exclude)
        open_rec: dict[tuple[str, str], Decimal] = {}
        open_po: dict[str, Decimal] = {}
        rec_prices: dict[tuple[str, str], Decimal] = {}
        for no, det in recs.items():
            left = {} if rec_po[no] in whole else matching.open_quantities(det, invoiced, no)
            for p, q in left.items():
                open_rec[(no, p)] = q
                if _same(rec_po[no], po):
                    open_po[p] = open_po.get(p, Decimal(0)) + q
            for p, price in matching.reception_prices(det).items():
                rec_prices[(no, p)] = price
        prices = matching.po_prices(po_det)
        tol = self.tolerance() if tolerance is None else tolerance
        return matching.match_lines(lines, prices, open_rec, open_po, tol, rec_prices)

    def _check_match(self, inv: Row, exclude: int | None) -> None:
        """An invoice going to Posted (or Paid) is refused while its match has a blocking line (409 match_failed)."""
        matches = self.match(inv, exclude)
        if matches and any(m is not None and m["blocking"] for m in matches):
            raise AppError("match_failed", "lines", 409, detail=matching.blocking_detail(matches))

    def calc(self, payload: Row) -> Row:
        """The invoice of the form with what the server calculates, nothing saved (POST /api/invoices/calc): the
        lines as sent, in the same order, each with its match; the subtotal and total; the TPS / TVQ of the
        purchase (dTotalTPSCalc / dTotalTVPCalc) and the ones kept in dTotalTPS / dTotalTVP (matching.follow_tax:
        they follow the calculation until the user types another amount); taxDiff, the taxes typed that differ
        from the calculated ones by more than 0.02 (a warning); taxWarnings (a tax without a rate at the date);
        matchSummary (None without a PO)."""
        out = copy.deepcopy(payload)
        sent = [ln for ln in out.get("lines") or [] if isinstance(ln, dict)]
        out["lines"] = sent
        kept = [ln for ln in sent if invoice_line_kept(ln)]
        self.fill_lines(kept, text(out.get("cNoCommAch")))  # the lines come back with their accounts (0026)
        inv = compute_invoice({**copy.deepcopy(out), "lines": copy.deepcopy(kept)}, self.supplier_name)
        out["cNomFourn"] = inv["cNomFourn"]
        tolerance = self.tolerance()  # the company profile, read once
        self._taxes(out, inv["lines"], keep=False)
        sub = to_decimal(inv["dSousTotal"])
        out["dSousTotal"] = money(sub)
        out["dTotalFacture"] = money(sub + sum((to_decimal(out.get(f)) for f in INVOICE_AMOUNTS), Decimal(0)))
        matches = self.match(inv, int_or_none(out.get("id")), tolerance)
        for ln in sent:
            ln["match"] = None
        for ln, m in zip(kept, matches or Matches(), strict=False):
            ln["match"] = m
        out["matchSummary"] = matching.summary(matches, tolerance) if matches is not None else None
        return out

    def billable(self, po: str = "", reception: str = "", exclude: int | None = None) -> Row:
        """What is left to invoice of a PO (each of its receptions), or of one reception (GET /api/invoices/billable):
        the PO's supplier and the currency of its receptions, and one line per reception line received and not
        invoiced yet by the other invoices (all but `exclude`, the invoice being edited): matching.billable_lines.
        A PO an invoice bills whole (no reception numbers) has nothing left."""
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
        invoiced = repo.invoiced_quantities([no for no, _d, _u in recs], exclude)
        lines: Rows = []
        if po not in repo.po_wide_invoiced({po}, exclude):
            prices = matching.po_prices(po_det)
            for no, det, _u in recs:
                lines.extend(matching.billable_lines(no, det, invoiced, prices))
            if self.fill_accounts is not None:
                # the accounts of the reception line, else the PO line's, else the product's: given to the fill as its
                # first source (not copied), so an account, cost center or project no longer usable is left out
                copied = [{f: ln.get(f, "") for f in ACCOUNT_FIELDS} for ln in lines]
                for ln in lines:
                    ln.update({f: "" for f in ACCOUNT_FIELDS})
                source = {id(ln): c for ln, c in zip(lines, copied, strict=True)}
                self.fill_lines(lines, po, lambda ln: source.get(id(ln)))
        currency = ""
        for _no, det, unb in recs:  # the currency of the receptions (unbilled record, else lines)
            lines_cur = (text(a.get("Devise")) for a in (det or {}).get("Articles", []) if a.get("Devise"))
            currency = text((unb or {}).get("Devise")) or next(lines_cur, "")
            if currency:
                break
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
        invoiced = matching.by_reception(repo.invoiced_quantities([no for no, _d in rows], exclude))
        whole = repo.po_wide_invoiced({text(det.get("NoBonCommande")) for _n, det in rows}, exclude)
        out = []
        for no, det in rows:
            if text(det.get("NoBonCommande")) in whole:
                continue
            if any(q > 0 for q in matching.left_of(det, invoiced.get(no, {})).values()):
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
        inv["id"] = self.numbering.next("AP_INVOICE")
        repo.inv_put(inv)
        self.billing.refresh(self.billing.covered(inv), [text(inv.get("cNoCommAch"))])
        if inv["cStatut"] in INVOICE_LOCKED:
            self._posted(inv)
        return self.view(inv)

    def update(self, no: int, p: Row) -> Row:
        """Save an invoice. Draft / Approved: everything may change; a reception taken off its lines is unbilled
        again. Posted: only its payment (cStatut Paid) is saved, the rest of the payload is ignored; Paid: 409.
        Going to Posted: refused while the match has a blocking line (409 match_failed)."""
        inv = self._locked(no)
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
        before = self.billing.covered(inv)
        self._from_payload({**p, "cStatut": status}, inv)
        self.billing.lock_for([old, inv])  # every PO and reception it billed or bills, once, in order
        if not _same(old.get("cNoCommAch"), inv.get("cNoCommAch")) or not _same(
            old.get("cNoFourn"), inv.get("cNoFourn")
        ):
            self.check_po(inv)  # an older invoice whose PO is gone is still saved while neither changes (0027)
        self.check_receptions(inv, no)
        if status in INVOICE_LOCKED:
            self._check_match(inv, no)
        repo.inv_put(inv)
        pos = {text(old.get("cNoCommAch")), text(inv.get("cNoCommAch"))}
        self.billing.refresh(before | self.billing.covered(inv), pos)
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
        repo.inv_delete(no)
        self.billing.refresh(covered, [text(inv.get("cNoCommAch"))])

    def add(self, inv: Row) -> Row:
        """Number, compute, save and bill an invoice built by a service (e.g. sent by SkyAI): no reception check
        and no match refusal (the web services' contract is unchanged), but its PO must exist and be of its supplier
        (422 unknown_ref / supplier_mismatch, decision 0027). The empty accounts of the lines are filled
        (decision 0026); the ones sent are kept."""
        self.fill_lines(inv.get("lines") or [], text(inv.get("cNoCommAch")))
        compute_invoice(inv, self.supplier_name)
        self.billing.lock_for([inv])
        self.check_po(inv)  # the PO named must exist and be the supplier's (decision 0027)
        inv["id"] = self.numbering.next("AP_INVOICE")
        repo.inv_put(inv)
        self.billing.refresh(self.billing.covered(inv), [text(inv.get("cNoCommAch"))])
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

    def from_powerware(self, header: Row, lines: Iterable[Row]) -> Row:
        """An ERP invoice from a PowerWARE dsInput (ttInputHD / ttInputDT), as SkyAI sends it."""
        inv: Row = {
            "cNoFourn": header.get("cNoFourn", ""),
            "cNoFacture": header.get("cNoFacture", ""),
            "dDateFacture": header.get("dDateFacture", "") or today(),
            # "0" is SkyAI's "no PO", as for iNoReception (decision 0027)
            "cNoCommAch": "" if header.get("cNoCommAch", "") in ("", "0") else header.get("cNoCommAch", ""),
            "cDevise": "CAD",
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
                inv["cDevise"] = (art or {}).get("Devise") or inv["cDevise"]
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
