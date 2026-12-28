"""Routes of the production orders (M3a), their shop floor (M3b) and the records of their steps (M4).

Each route reads the request and calls one service method (orders.py, floor.py, records.py); the endpoint names
(production.production_order_action...) are the ones powererp/core/permissions.py classifies.
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request

from powererp.container import Container
from powererp.core.http import if_match, json_payload, versioned
from powererp.core.idempotency import idempotent
from powererp.core.pagination import paginate_request
from powererp.core.security import current_is_admin, current_role, current_username
from powererp.core.values import boolean, text
from powererp.store import store

from .floor import ShopFloorService
from .orders import SEQUENCE, LoadedOrders, ProductionOrderService
from .records import StepRecordService


def _fields() -> tuple[str, ...]:
    """The description fields of a lookup, in the language asked (?lang=)."""
    return ("cDescEN", "cDescFR") if request.args.get("lang") == "en" else ("cDescFR",)


def register_orders(bp: Blueprint, c: Container) -> None:
    refs = {
        "products": c.get("products").find,
        "stocked": c.get("products").stocked,  # the materials followed in the stock, read at once (order view)
        "product_mfg": c.get("product_mfg").find,
        "warehouses": c.get("warehouses").find,
        "recipes": c.get("recipes"),
        "current_recipe": c.get("recipe_flow").current,
        "stock": lambda: c.get("stock"),
        "held_lots": lambda: c.get("lot_status").held() if "lot_status" in c else set(),  # quality: lots not released
    }
    numbering = c.get("numbering")
    orders = c.register(
        "production_orders",
        ProductionOrderService(store("production_orders"), refs, numbering, current_username, c.get("references")),
    )

    @bp.route("/api/production-orders", methods=["GET", "POST"])
    def production_orders():
        if request.method == "GET":
            rows = [orders.summary(o) for o in orders.list()]
            return jsonify(paginate_request(rows, ("cProduct", "cDescFR", "cDescEN", "cLot", "cNotes")))
        return versioned(orders.create(json_payload()), 201)

    @bp.route("/api/production-orders/<int:no>", methods=["GET", "PUT", "DELETE"])
    def production_order(no):
        if request.method == "GET":
            return versioned(orders.view(orders.get(no)))
        if request.method == "DELETE":
            orders.delete(no)
            return jsonify({"ok": True})
        return versioned(orders.update(no, json_payload(), if_match()))

    @bp.route("/api/production-orders/calc", methods=["POST"])
    @bp.route("/api/production-orders/<int:no>/calc", methods=["POST"])
    def production_order_calc(no=None):
        return jsonify(orders.preview(json_payload(), no))

    floor = c.register("shop_floor", ShopFloorService(orders, current_username))
    records = c.register(
        "step_records",
        StepRecordService(
            orders,
            {
                "operator": _operator,
                "signer": lambda user, password: c.get("auth").signer(user, password),
                "lots": lambda: c.get("lot_status") if "lot_status" in c else None,
            },
        ),
    )
    orders.records = records
    orders.floor = floor

    @bp.route("/api/production-orders/<int:no>/steps")
    def production_order_steps(no):
        return jsonify(records.board(orders.get(no)))

    @bp.route("/api/production-orders/<int:no>/steps/record", methods=["POST"])
    def production_order_step_record(no):
        return jsonify(records.record(no, json_payload()))

    @bp.route("/api/production-orders/<int:no>/issue/check", methods=["POST"])
    def production_order_issue_check(no):
        return jsonify(floor.issue_check(no, json_payload()))

    @bp.route("/api/production-orders/<int:no>/issue", methods=["POST"], defaults={"step": "issue"})
    @bp.route("/api/production-orders/<int:no>/return", methods=["POST"], defaults={"step": "return"})
    @bp.route("/api/production-orders/<int:no>/report", methods=["POST"], defaults={"step": "report"})
    @bp.route(
        "/api/v1/production-orders/<int:no>/report/reverse", methods=["POST"], defaults={"step": "report_reverse"}
    )
    @idempotent  # a double click or a retry of a report counts once (decision 0042)
    def production_order_floor(no, step):
        steps = {
            "issue": floor.issue,
            "return": floor.give_back,
            "report": floor.report,
            "report_reverse": floor.reverse,
        }
        return jsonify(steps[step](no, json_payload()))

    @bp.route("/api/production-orders/<int:no>/<action>", methods=["POST"])
    def production_order_action(no, action):
        body = request.get_json(silent=True) or {}
        return jsonify(orders.move(no, action, text(body.get("cComment")), boolean(body.get("lConfirm"))))

    recipes = c.get("recipes")
    c.get("lookups").register("made_products", lambda: (recipes.made_products(_fields()), 200))
    c.get("lookups").register(
        "approved_revisions", lambda: (recipes.approved_revisions(text(request.args.get("product")), _fields()), 200)
    )
    c.get("lifecycle").add(LoadedOrders(orders.repo), "prod_orders", [])  # seeds without the product of a lot made

    def renumber(data: dict) -> None:
        if "prod_orders" in data:
            numbering.set_next(SEQUENCE, max((int(o.get("iNo") or 0) for o in data["prod_orders"]), default=0) + 1)

    c.get("lifecycle").after_load(renumber)


def _operator() -> dict[str, Any]:
    """Who records a step: the logged-in user (the API key and the start-up act as the service caller / system)."""
    return {"username": current_username(), "role": current_role(), "is_admin": current_is_admin()}
