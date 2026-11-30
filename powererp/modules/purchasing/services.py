"""Purchasing rules: purchase orders, receptions, supplier invoices, billing and document numbering.

The records keep the PowerWARE shape that SkyAI reads (see repository.py): a purchase order is a detail
(ttPOheader + ttPOdetail) and, while not fully invoiced, an "unbilled" record; a reception likewise.
The services build the screens' views from them and apply the rules when they change.

Amounts are computed in Decimal and rounded once (decision 0004); the quantities of the lines keep up to 4
decimals, like the stock. A flow that checks a status and then writes locks the document first (decision 0003).
The statuses of a supplier invoice and what each one allows: decision 0008.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from decimal import Decimal
from typing import Any

from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.values import boolean, decimal_text, money, now, number, quantity, text, to_decimal, today

from . import repository as repo
from .taxes import PurchaseTaxes

Row = dict[str, Any]
Rows = list[Row]  # (a module-level alias: inside the classes, "list" is the list() method)
Warnings = list[str]  # the taxes without a rate at the date (purchasing/taxes.py)
NameOf = Callable[[str], str]
Quantities = list[tuple[str, str]]

DEFAULT_COMPANY = "MA2"  # PowerWARE company of the demo data
EPS = 1e-9


def _total(qty: Any, unit: Any) -> str:
    """Amount of a line: quantity x unit cost, in Decimal, rounded half up to 2 decimals."""
    return money(to_decimal(qty) * to_decimal(unit))


def po_line_kept(ln: Any) -> bool:
    """A line of a PO payload that is saved (and taxed): a product code or a description; an empty line is dropped."""
    return isinstance(ln, dict) and bool(text(ln.get("cProductcode")) or text(ln.get("cProductDesc")))


def rec_line_kept(ln: Any) -> bool:
    """A line of a reception payload that is saved (and taxed): an item code or a description."""
    return isinstance(ln, dict) and bool(text(ln.get("CodeArticle")) or text(ln.get("Description")))


def _same(a: Any, b: Any) -> bool:
    return text(a).upper() == text(b).upper()


class DocumentNumbering:
    """Next number of each document type (doc_sequences, row locked until the end of the transaction)."""

    def next(self, doc_type: str, start: int = 1, minimum: int | None = None) -> int:
        return repo.next_number(doc_type, start=start, minimum=minimum)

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
        return self.find(cpo) is not None

    def list(self) -> Rows:
        return [v for no, det, unb in repo.po_all() if (v := self.view(no, (det, unb))) is not None]

    def lookup(self) -> tuple[Rows, int]:
        return [{"code": p["cPO"], "label": p["cSupplierName"]} for p in self.list()], 20

    def create(self, payload: Row, recalc_taxes: bool = False) -> Row:
        """A new PO. recalc_taxes=True (the screens, /api/purchase-orders): the TPS / TVQ are the server's
        (with_taxes); False (the PowerERP web services, SkyAI): the ones given are kept."""
        require(payload, "cPO", "cSupplierCode")
        cpo = text(payload["cPO"])
        if self.exists(cpo):
            raise AppError("duplicate", "cPO", 409)
        return self.save(cpo, self.with_taxes(payload) if recalc_taxes else payload)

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
        out = self.with_taxes(dict(payload), warnings)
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
        if self._referenced(cpo):
            if self._quantities(payload.get("lines") or []) != self._quantities(current["lines"]):
                raise AppError("po_in_use", "lines", 409)
            if not _same(payload.get("cSupplierCode"), current["cSupplierCode"]):
                raise AppError("po_in_use", "cSupplierCode", 409)
        return self.save(cpo, self.with_taxes(payload) if recalc_taxes else payload)

    def delete(self, cpo: str) -> None:
        """Delete a PO no reception and no supplier invoice refers to (409 in_use otherwise)."""
        if not repo.po_lock(cpo):
            raise NotFound()
        if self.references is not None:
            self.references.check("purchase_order", cpo)
        repo.po_put(cpo, None, None)

    def save(self, cpo: str, p: Row) -> Row:
        """Write a PO from a screen (or service) payload: lines and totals, and its unbilled record. The TPS / TVQ
        are stored as given (create / update with recalc_taxes calculate them first)."""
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
        nums = [int(no) for no, _d, _u in repo.po_all() if str(no).isdigit()]
        return str(self.numbering.next("PO", start=first, minimum=max([first - 1, *nums]) + 1))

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
        # set by the module: the GL account and cost center of the lines typed on the screen (ledger AccountingCheck)
        self.check_lines: Callable[[list[Row]], None] | None = None
        # the TPS / TVQ of the server (decision 0023), set by the module; None: the taxes are kept as given
        self.taxes: PurchaseTaxes | None = None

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
        out = self.with_taxes(dict(payload), (po or {}).get("cSupplierCode", ""), warnings)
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
        if self.find(no):
            raise AppError("duplicate", "NoReception", 409)
        self._check_po(payload)
        if self.check_lines:
            self.check_lines(payload.get("lines") or [])
        return self.save(no, self.with_taxes(payload) if recalc_taxes else payload)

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
        if self.check_lines:
            self.check_lines(payload.get("lines") or [])
        if recalc_taxes:
            payload = self.with_taxes(payload, current["CodeFournisseur"])
        return self.save(no, payload)

    def delete(self, no: str) -> None:
        self.not_posted(no, lock=True)
        repo.rec_put(no, None, None)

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

    def save(self, no: str, p: Row) -> Row:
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
    no reception numbers bills every open reception of that PO. Billed receptions leave getUnbilledReceiving.p, and
    a PO whose receptions are all billed leaves getUnbilledPO.p. Deleting an invoice, or taking a reception off
    it, makes what it billed (and no other invoice bills) unbilled again (unbill).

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

    def mark_billed(self, invoice: Row) -> None:
        """Bill the receptions of an invoice (its lines, else the open receptions of its PO) and the POs that have no
        open reception left. Reads only that PO and those receptions."""
        recs = {text(ln.get("iNoReception")) for ln in invoice.get("lines") or []} - {"", "0"}
        po = text(invoice.get("cNoCommAch"))
        if po and not recs:
            recs = {no for no, _d, unb in repo.receptions_of_po(po) if unb is not None}
        if not recs:
            return
        pos = ({po} | set(repo.po_of_receptions(recs).values())) - {""}
        repo.rec_set_billed(recs)
        repo.po_set_billed(
            [
                cpo
                for cpo in sorted(pos)
                if repo.po_get(cpo)[1] is not None  # still unbilled
                and not any(unb is not None for _no, _d, unb in repo.receptions_of_po(cpo))  # no open reception
            ]
        )

    @staticmethod
    def covered(invoice: Row) -> set[str]:
        """The receptions an invoice bills: those of its lines, else (a PO and no reception number) every reception
        of its PO."""
        recs = {text(ln.get("iNoReception")) for ln in invoice.get("lines") or []} - {"", "0"}
        po = text(invoice.get("cNoCommAch"))
        if not recs and po:
            recs = {no for no, _d, _u in repo.receptions_of_po(po)}
        return recs

    def unbill(self, numbers: Iterable[str], invoice_id: int | None) -> None:
        """The receptions `numbers` are no longer billed by invoice `invoice_id`: those no other invoice bills are
        unbilled again (with their PO). The POs and the receptions are locked first, and what the other invoices
        bill is read after the locks: two invoices of one reception deleted at the same time cannot both leave it
        billed (the second one sees the first one gone)."""
        numbers = set(numbers)
        if not numbers:
            return
        self._lock((), numbers)
        numbers -= repo.still_billed(numbers, repo.po_of_receptions(numbers), invoice_id)
        pos: set[str] = set()
        for no in sorted(numbers):
            det, unb = repo.rec_get(no)
            if det is None or unb is not None:
                continue  # unknown (an unbilled-only record is gone once billed), or still unbilled
            repo.rec_set_unbilled(no, unbilled_reception_record(no, det, None, self.company_currency()))
            if text(det.get("NoBonCommande")):
                pos.add(text(det["NoBonCommande"]))
        for cpo in sorted(pos):
            det, unb = repo.po_get(cpo)
            if det is not None and unb is None:
                repo.po_set_unbilled(cpo, unbilled_po_record(cpo, det))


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


def compute_invoice(inv: Row, supplier_name: NameOf) -> Row:
    """Clean the lines (empty ones dropped, amount = quantity x unit cost) and compute the totals of an invoice.
    A total given by the supplier (_keepTotal) is kept as is."""
    lines = []
    for ln in inv.get("lines") or []:
        if not text(ln.get("cCodeProduit")) and not text(ln.get("cDescription")) and not number(ln.get("dMontant")):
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

    def _locked(self, no: int) -> Row:
        """The invoice, its row locked until the end of the request (the status is read after the lock)."""
        if not repo.inv_lock(no):
            raise NotFound()
        return self.get(no)

    def exists(self, supplier: str, number_: str, exclude_no: int | None = None) -> bool:
        return repo.inv_duplicate(supplier, number_, exclude_no)

    @staticmethod
    def _status(p: Row, current: str | None) -> str:
        """The status asked for: one of INVOICE_STATUSES (400 invalid_choice), reachable from `current` (409)."""
        status = text(p.get("cStatut")) or current or "Draft"
        if status not in INVOICE_STATUSES:
            raise AppError("invalid_choice", "cStatut")
        if current is not None and status not in INVOICE_NEXT.get(current, (current,)):
            raise AppError("invalid_transition", "cStatut", 409, detail=f"{current} -> {status}")
        return status

    def _from_payload(self, p: Row, inv: Row) -> Row:
        for f in INVOICE_TEXT:
            if f in p:
                inv[f] = text(p[f])
        for f in INVOICE_AMOUNTS:
            inv[f] = p.get(f, inv.get(f))
        inv["lines"] = p.get("lines") or []
        if self.check_lines:
            self.check_lines(inv["lines"])
        inv["cDevise"] = inv.get("cDevise") or self.company_currency() or "CAD"
        inv["cStatut"] = inv.get("cStatut") or "Draft"
        return compute_invoice(inv, self.supplier_name)

    def create(self, p: Row) -> Row:
        require(p, "cNoFourn", "cNoFacture", "dDateFacture")
        if self.exists(text(p["cNoFourn"]), text(p["cNoFacture"])):
            raise AppError("duplicate", "cNoFacture", 409)
        p = {**p, "cStatut": self._status(p, None)}
        inv = self._from_payload(p, {"cSource": "ERP"})
        self.billing.lock_for([inv])  # its PO and receptions, before it refers to them
        inv["id"] = self.numbering.next("AP_INVOICE")
        repo.inv_put(inv)
        self.billing.mark_billed(inv)
        return inv

    def update(self, no: int, p: Row) -> Row:
        """Save an invoice. Draft / Approved: everything may change; a reception taken off its lines is unbilled
        again. Posted: only its payment (cStatut Paid) is saved, the rest of the payload is ignored; Paid: 409."""
        inv = self._locked(no)
        current = text(inv.get("cStatut")) or "Draft"
        status = self._status(p, current)
        if current in INVOICE_LOCKED:
            if status == current:
                raise AppError("posted", "cStatut", 409)
            inv["cStatut"] = status  # Posted -> Paid
            repo.inv_put(inv)
            return inv
        require(p, "cNoFourn", "cNoFacture", "dDateFacture")
        if self.exists(text(p["cNoFourn"]), text(p["cNoFacture"]), no):
            raise AppError("duplicate", "cNoFacture", 409)
        old = copy.deepcopy(inv)
        before = self.billing.covered(inv)
        self._from_payload({**p, "cStatut": status}, inv)
        self.billing.lock_for([old, inv])  # every PO and reception it billed or bills, once, in order
        repo.inv_put(inv)
        self.billing.mark_billed(inv)
        self.billing.unbill(before - self.billing.covered(inv), no)
        return inv

    def delete(self, no: int) -> None:
        """Delete a Draft / Approved invoice (409 once Posted): what it billed is unbilled again."""
        inv = self._locked(no)
        if text(inv.get("cStatut")) in INVOICE_LOCKED:
            raise AppError("posted", "cStatut", 409)
        self.billing.lock_for([inv])
        covered = self.billing.covered(inv)
        repo.inv_delete(no)
        self.billing.unbill(covered, no)

    def add(self, inv: Row) -> Row:
        """Number, compute, save and bill an invoice built by a service (e.g. sent by SkyAI)."""
        compute_invoice(inv, self.supplier_name)
        self.billing.lock_for([inv])
        inv["id"] = self.numbering.next("AP_INVOICE")
        repo.inv_put(inv)
        self.billing.mark_billed(inv)
        return inv

    def from_powerware(self, header: Row, lines: Iterable[Row]) -> Row:
        """An ERP invoice from a PowerWARE dsInput (ttInputHD / ttInputDT), as SkyAI sends it."""
        inv: Row = {
            "cNoFourn": header.get("cNoFourn", ""),
            "cNoFacture": header.get("cNoFacture", ""),
            "dDateFacture": header.get("dDateFacture", "") or today(),
            "cNoCommAch": header.get("cNoCommAch", ""),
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
