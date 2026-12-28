"""Suppliers module (/api/suppliers): identification, address, payment terms, buyer, TPS / TVQ numbers.

Read by SkyAI through getSupplierTerm.p; used by purchasing (names on POs, receptions, invoices) and products.
The rules are in service.py (SupplierService).
"""

from __future__ import annotations

from flask import Blueprint, Flask, jsonify, request

from powererp.container import Container
from powererp.core.http import if_match, json_payload, versioned
from powererp.core.pagination import paginate_request
from powererp.store import store

from .service import INT_FIELDS, TEXT_FIELDS, SupplierService

__all__ = ["INT_FIELDS", "SEARCH", "TEXT_FIELDS", "SupplierService", "register"]

SEARCH = ("cCode", "cName", "cCity", "cTermCode", "cDescAch")


def _blueprint(suppliers: SupplierService) -> Blueprint:
    bp = Blueprint("suppliers", __name__)

    @bp.route("/api/suppliers", methods=["GET", "POST"])
    def supplier_collection():
        if request.method == "GET":
            return jsonify(paginate_request(suppliers.list(), SEARCH))
        return versioned(suppliers.create(json_payload()), 201)

    @bp.route("/api/suppliers/<code>", methods=["GET", "PUT", "DELETE"])
    def supplier_item(code):
        if request.method == "GET":
            return versioned(suppliers.get(code))
        if request.method == "DELETE":
            suppliers.delete(code)
            return jsonify({"ok": True})
        suppliers.get(code)
        return versioned(suppliers.update(code, json_payload(), if_match()))

    return bp


def register(app: Flask, c: Container, seed: dict) -> None:
    references = c.get("references") if "references" in c else None
    suppliers = c.register("suppliers", SupplierService(store("suppliers"), references))
    app.register_blueprint(_blueprint(suppliers))
    lookups = c.get("lookups")
    lookups.register("suppliers", suppliers.lookup)
    lookups.register("terms", suppliers.terms_lookup)
    lookups.register("buyers", suppliers.buyers_lookup)
    c.get("dashboard").register(
        lambda: {"suppliers": suppliers.count(), "activeSuppliers": suppliers.count(active_only=True)}
    )
    seeded = [{**s, "iVersion": 1} for s in seed.get("supplier_terms_data", [])]
    c.get("lifecycle").add(suppliers.repo, "suppliers", seeded)
