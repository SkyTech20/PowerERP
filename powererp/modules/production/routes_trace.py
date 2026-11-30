"""Routes of the traceability of a lot (step 3 of the SCOR / ISO plan): GET /api/traceability?product=&lot= and
/api/traceability/export?product=&lot=&lang= (the same as a spreadsheet); lookups traced_products, trace_lots."""

from __future__ import annotations

from flask import Blueprint, Response, jsonify, request

from powererp.container import Container
from powererp.core.values import text

from .repository import TraceData
from .trace import TraceService


def register_traceability(bp: Blueprint, c: Container) -> None:
    def data() -> TraceData:
        return TraceData()  # one per call: what it caches lives for one trace

    trace = c.register(
        "traceability",
        TraceService(
            {
                "stock": lambda: c.get("stock"),
                "orders": lambda: c.get("production_orders"),
                "receptions": lambda: c.get("receptions"),
                "invoices": lambda: c.get("sales_invoices"),
                "products": lambda: c.get("products").find,
                "lot_status": lambda: c.get("lot_status"),
                "data": data,
                "logo": lambda: c.get("company_profile").logo_png() if "company_profile" in c else None,
            }
        ),
    )

    @bp.route("/api/traceability")
    def traceability():
        return jsonify(trace.trace(text(request.args.get("product")), text(request.args.get("lot"))))

    @bp.route("/api/traceability/export")
    def traceability_export():
        product, lot = text(request.args.get("product")), text(request.args.get("lot"))
        content = trace.export(product, lot, text(request.args.get("lang")) or "en")
        name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in f"trace-{product}-{lot}") + ".xlsx"
        return Response(
            content,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    def traced_products():
        """The products that have lots in the stock (what can be traced)."""
        fields = ("cDescEN", "cDescFR") if request.args.get("lang") == "en" else ("cDescFR",)
        return trace.products(fields), 200

    def trace_lots():
        """The lots of a product (?product=): expiry and quantity on hand."""
        return trace.lots(text(request.args.get("product"))), 200

    c.get("lookups").register("traced_products", traced_products)
    c.get("lookups").register("trace_lots", trace_lots)
