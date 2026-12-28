"""Purchasing module: purchase orders (/api/purchase-orders), receptions (/api/receptions) and supplier invoices
(/api/invoices). A reception goes into the stock with POST /api/receptions/<no>/check (what it would put in, what
must be fixed) and POST /api/receptions/<no>/post (receiving.py). GET one, POST and PUT answer the version of the document
(iVersion, ETag); a PUT with an older one is 409 stale_version (decision 0047). SkyAI reads and writes the same records through the PowerERP web services (PowerWARE-compatible format)
(powererp.integrations.powerware).

The TPS / TVQ of a PO or a reception saved here (the screens) are calculated by the server (taxes.py, decision
0023); POST /api/purchase-orders/calc and /api/receptions/calc answer them for the form without saving. The web
services keep the taxes they send.

A supplier invoice is filled from its PO or one reception (GET /api/invoices/billable: what is received and not
invoiced yet), matched against them (PO x reception x invoice) and gets its TPS / TVQ proposed by
POST /api/invoices/calc; it is not Posted while the match fails (decision 0024). Posting it adjusts the cost of the stock
it bills and records the purchase price variance (cost_adjustment.py, decision 0025): GET /api/invoices/price-variances
(?from=&to=&supplier=) and its CSV export /api/invoices/price-variances/export (+ lang)."""

from __future__ import annotations

from decimal import Decimal

from flask import Blueprint, Flask, Response, jsonify, request

from powererp.container import Container
from powererp.core.http import if_match, json_payload, versioned
from powererp.core.pagination import paginate_request
from powererp.core.security import current_username
from powererp.core.values import decimal_text, text, to_decimal

from . import repository
from .cost_adjustment import CostAdjustmentService, report_csv
from .receiving import ReceptionStockService
from .services import (
    DEFAULT_TOLERANCE,
    BillingService,
    DocumentNumbering,
    InvoiceService,
    PurchaseOrderService,
    ReceptionService,
    compute_invoice,
    int_or_none,
)
from .taxes import PurchaseTaxes

__all__ = [
    "BillingService",
    "CostAdjustmentService",
    "DocumentNumbering",
    "InvoiceService",
    "PurchaseOrderService",
    "PurchaseTaxes",
    "ReceptionService",
    "ReceptionStockService",
    "compute_invoice",
    "register",
    "repository",
]


def _blueprint(
    pos: PurchaseOrderService,
    recs: ReceptionService,
    invs: InvoiceService,
    entry: ReceptionStockService,
    costs: CostAdjustmentService,
) -> Blueprint:
    bp = Blueprint("purchasing", __name__)

    @bp.route("/api/purchase-orders", methods=["GET", "POST"])
    def po_collection():
        if request.method == "GET":
            rows = [{k: v for k, v in r.items() if k != "lines"} for r in pos.list()]
            return jsonify(paginate_request(rows, ("cPO", "cSupplierCode", "cSupplierName", "cBuyerName")))
        return versioned(pos.create(json_payload(), recalc_taxes=True), 201)

    @bp.route("/api/purchase-orders/calc", methods=["POST"])
    def po_calc():
        return jsonify(pos.calc(json_payload()))

    @bp.route("/api/purchase-orders/<cpo>", methods=["GET", "PUT", "DELETE"])
    def po_item(cpo):
        view = pos.get(cpo)
        if request.method == "GET":
            return versioned(view)
        if request.method == "DELETE":
            pos.delete(cpo)
            return jsonify({"ok": True})
        return versioned(pos.update(cpo, json_payload(), recalc_taxes=True, if_match=if_match()))

    @bp.route("/api/receptions", methods=["GET", "POST"])
    def rec_collection():
        if request.method == "GET":
            rows = [{k: v for k, v in r.items() if k != "lines"} for r in recs.list()]
            return jsonify(paginate_request(rows, ("NoReception", "NoBonCommande", "CodeFournisseur", "Fournisseur")))
        return versioned(recs.create(json_payload(), recalc_taxes=True), 201)

    @bp.route("/api/receptions/calc", methods=["POST"])
    def rec_calc():
        return jsonify(recs.calc(json_payload()))

    @bp.route("/api/receptions/<no>", methods=["GET", "PUT", "DELETE"])
    def rec_item(no):
        view = recs.get(no)
        if request.method == "GET":
            return versioned(entry.with_stock(view))
        if request.method == "DELETE":
            recs.delete(no)
            return jsonify({"ok": True})
        return versioned(recs.update(no, json_payload(), recalc_taxes=True, if_match=if_match()))

    @bp.route("/api/receptions/<no>/check", methods=["POST"])
    def rec_check(no):
        return jsonify(entry.check(no))

    @bp.route("/api/receptions/<no>/post", methods=["POST"])
    def rec_post(no):
        return jsonify(entry.post(no))

    @bp.route("/api/invoices", methods=["GET", "POST"])
    def inv_collection():
        if request.method == "GET":
            rows = [{k: v for k, v in invs.with_count(i).items() if k != "lines"} for i in invs.list()]
            return jsonify(paginate_request(rows, ("cNoFacture", "cNoFourn", "cNomFourn", "cNoCommAch")))
        return versioned(invs.create(json_payload()), 201)

    @bp.route("/api/invoices/calc", methods=["POST"])
    def inv_calc():
        return jsonify(invs.calc(json_payload()))

    @bp.route("/api/invoices/billable")
    def inv_billable():
        a = request.args
        return jsonify(invs.billable(a.get("po", ""), a.get("reception", ""), int_or_none(a.get("inv"))))

    @bp.route("/api/invoices/price-variances")
    def inv_price_variances():
        a = request.args
        return jsonify(costs.report(a.get("from", ""), a.get("to", ""), a.get("supplier", "")))

    @bp.route("/api/invoices/price-variances/export")
    def inv_price_variances_export():
        a = request.args
        report = costs.report(a.get("from", ""), a.get("to", ""), a.get("supplier", ""))
        lang = "fr" if a.get("lang") == "fr" else "en"
        name = "ecarts-sur-prix" if lang == "fr" else "purchase-price-variance"
        return Response(
            "﻿" + report_csv(report, lang),  # the BOM: Excel reads the accents as UTF-8
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
        )

    @bp.route("/api/invoices/<int:inv_id>", methods=["GET", "PUT", "DELETE"])
    def inv_item(inv_id):
        inv = invs.get(inv_id)
        if request.method == "GET":
            return versioned(invs.view(inv))
        if request.method == "DELETE":
            invs.delete(inv_id)
            return jsonify({"ok": True})
        return versioned(invs.update(inv_id, json_payload(), if_match()))

    return bp


def register(app: Flask, c: Container, seed: dict) -> None:
    supplier_name = c.get("suppliers").name_of
    references = c.get("references")

    def company_currency() -> str:
        """The currency of the company (Administration > System settings, company profile): CAD when none."""
        if "company_profile" not in c:  # registered by Sales, after Purchasing
            return "CAD"
        return text(c.get("company_profile").get().get("cCurrency")).upper() or "CAD"

    def doc_prefix(branch_id: int | None = None) -> str:
        """The doc_prefix of that branch, else of the branch of the work being done (modules/companies registers
        "branches")."""
        return c.get("branches").doc_prefix(branch_id) if "branches" in c else ""

    numbering = c.register("numbering", DocumentNumbering(doc_prefix))
    pos = c.register("purchase_orders", PurchaseOrderService(supplier_name, numbering, references))
    recs = c.register("receptions", ReceptionService(supplier_name, pos, company_currency))
    # The TPS / TVQ of a purchase (decision 0023): POs and receptions saved from the screens, POs of the
    # replenishment. The products are registered by Inventory, after Purchasing: read when called.
    taxes = c.register(
        "purchase_taxes",
        PurchaseTaxes(
            lambda: c.get("tax_calculator") if "tax_calculator" in c else None,
            c.get("suppliers").find,
            lambda codes: c.get("products").purchase_tax_groups(codes) if "products" in c else {},
        ),
    )
    pos.taxes = recs.taxes = taxes
    pos.company_currency = company_currency
    pos.find_supplier = c.get("suppliers").find  # the POs of the API name an existing supplier
    billing = c.register("billing", BillingService(company_currency))
    invs = c.register("invoices", InvoiceService(supplier_name, billing, numbering, recs, company_currency))
    recs.refresh_billing = billing.refresh  # a reception edited is billed again from its new quantities
    recs.fully_billed = billing.fully_billed
    invs.taxes = taxes  # the TPS / TVQ the invoice form proposes (decision 0024: editable, a warning if different)

    def match_tolerance() -> Decimal:
        """The price tolerance of the 3-way match, in percent (System settings, company profile): 2 when none."""
        if "company_profile" not in c:  # registered by Sales, after Purchasing
            return DEFAULT_TOLERANCE
        value = decimal_text(c.get("company_profile").get().get("dMatchTolerancePct"), "")
        return to_decimal(value) if value else DEFAULT_TOLERANCE

    invs.tolerance = match_tolerance

    def is_charge(code: str) -> bool:
        prod = c.get("stock").product(code)
        return prod is not None and not prod.get("lStocked")

    invs.is_charge = is_charge
    entry = c.register(
        "reception_stock", ReceptionStockService(recs, lambda: c.get("stock"), current_username, company_currency)
    )
    # Posting a supplier invoice adjusts the stock cost and records the purchase price variance (decision 0025), also
    # for a reception put in the stock after its invoice was posted
    costs = c.register(
        "cost_adjustment",
        CostAdjustmentService(lambda: c.get("stock"), entry, current_username, company_currency),
    )
    invs.on_posted = costs.post_invoice
    invs.cost_info = costs.of_invoice
    entry.on_stock_posted = costs.post_reception
    # A PO a reception or an invoice refers to is not deleted (nor its quantities changed); a supplier with
    # purchasing documents is not deleted
    references.register("purchase_order", repository.po_referenced)
    references.register("supplier", repository.supplier_used)
    if "accounting_check" in c:  # the GL account, cost center and project of the lines typed on the screens
        pos.check_lines = recs.check_lines = invs.check_lines = c.get("accounting_check").lines
    if "line_accounts" in c:  # the empty ones filled from the product, from any path (decision 0026)
        pos.fill_accounts = recs.fill_accounts = invs.fill_accounts = c.get("line_accounts").fill
    app.register_blueprint(_blueprint(pos, recs, invs, entry, costs))

    c.get("lookups").register("po", pos.lookup)
    # the receptions with something left to invoice (args supplier, po, inv): the reception of an invoice line
    c.get("lookups").register("billable_receptions", invs.reception_lookup)
    dashboard = c.get("dashboard")
    dashboard.register(pos.counts)
    dashboard.register(recs.counts)
    dashboard.register(invs.dashboard)

    # Seed: the PowerWARE lists of the dataset; the invoices are computed now with the seed suppliers' names
    names = {s["cCode"].upper(): s["cName"] for s in seed["supplier_terms_data"]}
    seed_invoices = InvoiceService.prepare_seed(
        seed.get("seed_invoices", []), lambda code: names.get(str(code).strip().upper(), "")
    )
    lifecycle = c.get("lifecycle")
    lifecycle.add_dataset(
        {"po_details": seed["po_details"], "unbilled_po": seed["unbilled_po"]},
        lambda d: repository.po_replace_all(d.get("po_details", []), d.get("unbilled_po", [])),
        repository.po_clear,
        repository.has_documents,
    )
    lifecycle.add_dataset(
        {"receiving_details": seed["receiving_details"], "unbilled_receiving": seed["unbilled_receiving"]},
        lambda d: repository.rec_replace_all(d.get("receiving_details", []), d.get("unbilled_receiving", [])),
        repository.rec_clear,
    )
    lifecycle.add_dataset(
        {"invoices": seed_invoices}, lambda d: repository.inv_replace_all(d["invoices"]), repository.inv_clear
    )
