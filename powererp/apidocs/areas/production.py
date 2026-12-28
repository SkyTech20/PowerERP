"""Manufacturing: the production set-up (calendars, work centers, resources, operations...), the recipes, the
production orders on the shop floor, the traceability and the quality (lot status, nonconformances)."""

from __future__ import annotations

from ..model import (
    IDEMPOTENCY_ERRORS,
    IDEMPOTENCY_KEY,
    IF_MATCH,
    VERSION_ERRORS,
    Area,
    Op,
    P,
    crud,
    load_examples,
    obj,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ORDER_ACTIONS = ("release", "unrelease", "cancel", "complete", "reopen", "close")
RECIPE_ACTIONS = ("copy", "submit", "approve", "reject", "obsolete", "default")
WEEK = (
    P("from", "First day (Monday of this week by default).", type="date"),
    P("to", "Last day (6 days after `from` by default).", type="date"),
)
NO = {"no": "The order number (`iNo`)."}
NC = {"no": "The nonconformance number (`iNo`)."}
RECIPE = {"product": "The product made.", "revision": "The revision of the recipe (A, B...)."}
ORDER_BODY = obj(
    {
        "cProduct": "string",
        "cRevision": "string The recipe revision (empty: the approved default on the start date).",
        "dQty": "decimal In the unit of the recipe.",
        "cWarehouse": "string Where the materials come from and the product goes (the product's default when empty).",
        "dStart": "date",
        "dDue": "date",
        "cNotes": "string",
    },
    ("cProduct", "dQty"),
)
ORDER_ERRORS = (
    "422 required/cProduct",
    "422 not_made/cProduct",
    "422 no_approved_recipe/cProduct",
    "422 unknown_ref/cRevision",
    "422 no_approved_recipe/cRevision",
    "422 recipe_not_valid/cRevision",
    "422 end_before_start/dDue",
    "422 below_min_batch/dQty",
)
FLOOR_DAY = ("422 invalid_date/dDate", "422 future_date/dDate", "422 before_release/dDate", "409 invalid_status")
NC_BODY = obj(
    {
        "dDate": "date",
        "cSource": ("internal", "reception", "production", "customer"),
        "cRef": "string The document it comes from (reception, order, invoice, complaint).",
        "cProduct": "string",
        "cLot": "string",
        "dQty": "decimal",
        "cUOM": "string",
        "cSeverity": ("minor", "major", "critical"),
        "cDescription": "string What is wrong.",
        "lHoldLot": "boolean Hold the lot while the nonconformance is open.",
        "cCause": "string Root cause.",
        "cAction": "string Corrective action.",
    },
    ("dDate", "cProduct", "cDescription"),
)


def areas() -> list[Area]:
    prod, quality = load_examples("production"), load_examples("quality")
    return [
        Area(
            "Production setup",
            "What production runs on (*Production > Setup*): calendars and their exceptions, capabilities, set-up "
            "families and matrices, downtime and scrap reasons, work centers, resources, operations, and the "
            "manufacturing data of the products.",
            [
                *crud(
                    "/api/calendars",
                    "/api/calendars/<path:key>",
                    "a calendar",
                    "calendars",
                    description="A work calendar: its shifts per weekday (`lines`) and breaks.",
                    create_errors=(
                        "422 invalid_code/cCode",
                        "422 invalid_weekday/lines",
                        "422 shift_overlap/lines",
                        "422 invalid_time",
                        "422 break_too_long",
                    ),
                ),
                Op(
                    "GET /api/calendars/<code>/availability",
                    "Calendar availability",
                    "The minutes available per day of a calendar over a period (this week by default), its "
                    "exceptions included.",
                    path_params={"code": "The calendar."},
                    params=WEEK,
                    errors=("422 invalid_date/from", "422 invalid_range/to", "422 range_too_long/to"),
                ),
                *crud(
                    "/api/calendar-exceptions",
                    "/api/calendar-exceptions/<path:key>",
                    "a calendar exception",
                    "calendar exceptions",
                    description="A day a calendar works differently (a holiday, overtime).",
                    create_errors=("422 unknown_ref/cCalendar",),
                ),
                *crud(
                    "/api/capabilities",
                    "/api/capabilities/<path:key>",
                    "a capability",
                    "capabilities",
                    description="A skill a resource has and an operation needs (welding, painting...).",
                ),
                Op(
                    "GET /api/capabilities/<code>/resources",
                    "Resources with a capability",
                    "The resources that have this capability.",
                    path_params={"code": "The capability."},
                ),
                *crud(
                    "/api/setup-families",
                    "/api/setup-families/<path:key>",
                    "a set-up family",
                    "set-up families",
                    description="A family of products that share a set-up (the change-over between families is in the set-up matrices).",
                ),
                *crud(
                    "/api/setup-matrices",
                    "/api/setup-matrices/<path:key>",
                    "a set-up matrix",
                    "set-up matrices",
                    description="The change-over minutes from one set-up family to another, for a resource or a work center (`cScope` + `cScopeCode`).",
                    create_errors=("422 unknown_ref/lines", "422 duplicate/lines", "422 negative/lines"),
                ),
                Op(
                    "GET /api/setup-matrices/<scope>/<code>/grid",
                    "Set-up matrix grid",
                    "The matrix as a grid: every family to every family, `default` minutes where none is set.",
                    path_params={"scope": "`resource` or `work_center`.", "code": "The resource or work center."},
                    params=(P("default", "Minutes when no change-over is set.", type="number"),),
                    errors=("422 numeric/default",),
                ),
                Op(
                    "GET /api/setup-changeover",
                    "Change-over time",
                    "The minutes to change from family `from` to family `to` on a resource or a work center.",
                    params=(
                        P("from", "The family before.", required=True),
                        P("to", "The family after.", required=True),
                        P("resource", "The resource."),
                        P("workCenter", "The work center."),
                        P("default", "Minutes when none is set.", type="number"),
                    ),
                    errors=("422 unknown_ref/resource", "422 unknown_ref/workCenter", "422 numeric/default"),
                ),
                *crud(
                    "/api/downtime-reasons",
                    "/api/downtime-reasons/<path:key>",
                    "a downtime reason",
                    "downtime reasons",
                    description="Why a resource is stopped.",
                ),
                *crud(
                    "/api/scrap-reasons",
                    "/api/scrap-reasons/<path:key>",
                    "a scrap reason",
                    "scrap reasons",
                    description="Why goods are scrapped.",
                ),
                *crud(
                    "/api/work-centers",
                    "/api/work-centers/<path:key>",
                    "a work center",
                    "work centers",
                    description="A work center: its calendar, efficiency, utilization, costs and warehouse; or a subcontractor (`cSupplier`).",
                    create_errors=(
                        "422 unknown_ref",
                        "422 out_of_range",
                        "422 negative",
                        "422 unknown_ref/cCostCenter",
                        "422 required/cWarehouse",
                        "422 subcontract_only/cSupplier",
                    ),
                ),
                Op(
                    "GET /api/work-centers/<code>/availability",
                    "Work center availability",
                    "The minutes of its calendar per day, and the capacity (x utilization) the scheduling can load.",
                    path_params={"code": "The work center."},
                    params=WEEK,
                    errors=("422 invalid_date/from", "422 no_calendar/cCalendar"),
                ),
                *crud(
                    "/api/resources",
                    "/api/resources/<path:key>",
                    "a resource",
                    "resources",
                    description="A machine or a team of a work center: capabilities, attributes, sub-resources, planned downtime.",
                    create_errors=(
                        "422 unknown_ref/cWorkCenter",
                        "422 subcontract_no_resources/cWorkCenter",
                        "422 unknown_ref/cCalendar",
                        "422 out_of_range/dSpeedFactor",
                        "422 out_of_range/iParallel",
                        "422 unknown_ref/capabilities",
                        "422 duplicate/capabilities",
                        "422 duplicate/attributes",
                        "422 max_below_min/attributes",
                        "422 duplicate/subresources",
                        "422 required/subresources",
                        "422 unknown_ref/downtime",
                        "422 end_before_start/downtime",
                    ),
                ),
                Op(
                    "GET /api/resources/<code>/availability",
                    "Resource availability",
                    "The minutes a resource is available per day (its calendar or its work center's, less its downtime).",
                    path_params={"code": "The resource."},
                    params=WEEK,
                    errors=("422 invalid_date/from", "422 no_calendar/cCalendar"),
                ),
                *crud(
                    "/api/operations",
                    "/api/operations/<path:key>",
                    "an operation",
                    "operations",
                    description="A standard operation: where it runs (a work center or a capability), its set-up and run times.",
                    create_errors=(
                        "422 unknown_ref/cWorkCenter",
                        "422 unknown_ref/cCapability",
                        "422 unknown_ref/cSupplier",
                        "422 work_center_or_capability/cWorkCenter",
                        "422 negative",
                        "422 positive/dRunValue",
                    ),
                ),
                Op(
                    "GET /api/operations/<code>/time",
                    "Operation time",
                    "The minutes of an operation for `qty` units (`lot`: the lot size of a per-lot run time), on a "
                    "resource (its speed and the efficiency of its work center) or at the standard.",
                    path_params={"code": "The operation."},
                    params=(
                        P("qty", "Units to make (1 by default).", type="number", example=200),
                        P("lot", "Lot size.", type="number"),
                        P("resource", "The resource."),
                    ),
                    errors=("422 numeric/qty", "422 negative/qty"),
                ),
                *crud(
                    "/api/product-mfg",
                    "/api/product-mfg/<path:key>",
                    "manufacturing data",
                    "manufacturing data of products",
                    description="The manufacturing data of a product: make or buy, phantom, trace level, set-up family, lead time, lot sizes and attributes.",
                    create_errors=(
                        "422 unknown_ref/cSetupFamily",
                        "422 negative",
                        "422 negative/iMfgLeadDays",
                        "422 phantom_is_made/lPhantom",
                        "422 lot_control_required/cTraceLevel",
                        "422 serial_control_required/cTraceLevel",
                        "422 duplicate/attributes",
                    ),
                ),
            ],
            examples=prod,
        ),
        Area(
            "Recipes",
            "Recipes (bills of materials and routings) with their revisions and approval flow (*Production > "
            "Recipes*): draft, in review, approved, obsolete. An approved recipe cannot change: copy it to a new "
            "revision.",
            [
                *crud(
                    "/api/recipes",
                    "/api/recipes/<path:key>",
                    "a recipe",
                    "recipes",
                    description="A revision of the recipe of a product: `materials`, `operations` (with their "
                    "`steps` to record on the shop floor) and `outputs` (co-products).",
                    create_errors=(
                        "422 not_made/cProduct",
                        "422 end_before_start/dEffectiveTo",
                        "422 positive/dBaseQty",
                        "422 max_below_min/dMaxBatch",
                        "422 out_of_range/dYieldPct",
                        "422 unknown_ref/operations",
                        "422 invalid_predecessors/operations",
                        "422 predecessor_cycle/operations",
                        "422 unknown_ref/materials",
                        "422 component_is_product/materials",
                        "422 unknown_ref/outputs",
                        "422 cost_share_too_high/outputs",
                        "422 out_of_range/outputs",
                        "422 invalid_param/steps",
                        "422 invalid_condition/steps",
                        "422 target_out_of_limits/steps",
                        "422 material_other_operation/steps",
                        "422 no_conversion/materials",
                        "409 recipe_locked/cStatus",
                    ),
                    delete_errors=("409 recipe_locked/cStatus", "409 in_use"),
                ),
                Op(
                    "POST /api/recipes/<product>/<revision>/<action>",
                    "Move a recipe",
                    "`submit` (draft to in review), `approve` (by another user than the author), `reject` (back to "
                    "draft, `cComment` required), `obsolete`, `default` (the revision new orders use), or `copy` "
                    "(a new draft revision `cRevision`, answered with 201).",
                    path_enums={"action": RECIPE_ACTIONS},
                    path_params={**RECIPE, "action": "What to do."},
                    body=obj({"cComment": "string", "cRevision": "string copy: the new revision."}),
                    errors=(
                        "422 no_operations/operations",
                        "422 required/cComment",
                        "403 self_approval/cStatus",
                        "409 invalid_status/cStatus",
                    ),
                ),
                Op(
                    "GET /api/recipes/<product>/compare",
                    "Compare two revisions",
                    "The differences between revisions `a` and `b` of the recipe of a product.",
                    path_params={"product": "The product made."},
                    params=(
                        P("a", "A revision.", required=True, example="A"),
                        P("b", "Another revision.", required=True, example="B"),
                    ),
                ),
                Op(
                    "GET /api/recipes/<product>/<revision>/explode",
                    "Explode a recipe",
                    "The materials and operations for a quantity (the base quantity of the recipe by default), with "
                    "the sub-recipes of phantom components.",
                    path_params=RECIPE,
                    params=(P("qty", "Quantity to make.", type="number", example=10),),
                    errors=("422 numeric/qty", "422 positive/qty"),
                ),
                Op(
                    "POST /api/recipes/<product>/<revision>/steps/check",
                    "Check a step value",
                    "Whether a value is within the limits of a step of the recipe: `ok`, else the `action` "
                    "(warn, block, hold the lot) and the `reason`.",
                    path_params=RECIPE,
                    body=obj({"iOpSeq": "integer", "iStep": "integer", "value": "string"}, ("iOpSeq", "iStep")),
                    errors=("422 unknown_ref/iStep",),
                ),
                Op(
                    "GET /api/products/<code>/recipe",
                    "Current recipe of a product",
                    "The approved recipe new orders of the product use on a day (today by default).",
                    path_params={"code": "The product."},
                    params=(P("date", "The day.", type="date"),),
                    errors=("422 invalid_date/date", "404 no_approved_recipe", "404 not_found"),
                ),
            ],
            examples=prod,
        ),
        Area(
            "Production orders",
            "Production orders and the shop floor (*Production > Orders*): draft, released, in progress, completed, "
            "closed. The materials are issued from the stock, the product made is reported into it (a lot "
            "`MO<no>`), the steps of the recipe are recorded.",
            [
                Op(
                    "GET /api/production-orders",
                    "List production orders",
                    "The orders with their quantities, costs and status.",
                    paged="list",
                    search=("cProduct", "cDescFR", "cDescEN", "cLot", "cNotes"),
                ),
                Op(
                    "POST /api/production-orders/calc",
                    "Calculate a production order",
                    "The materials, operations, times and estimated cost of an order being edited, without saving.",
                    body=ORDER_BODY,
                    errors=ORDER_ERRORS,
                ),
                Op(
                    "POST /api/production-orders",
                    "Create a production order",
                    "Creates a draft order from the recipe of the product.",
                    status=201,
                    body=ORDER_BODY,
                    errors=ORDER_ERRORS,
                ),
                Op(
                    "GET /api/production-orders/<int:no>",
                    "Read a production order",
                    "One order with its materials, operations, issues, reports and steps.",
                    path_params=NO,
                ),
                Op(
                    "POST /api/production-orders/<int:no>/calc",
                    "Calculate a saved production order",
                    "Like the calculation of a new order, for an order being changed.",
                    path_params=NO,
                    body=ORDER_BODY,
                    errors=ORDER_ERRORS,
                ),
                Op(
                    "PUT /api/production-orders/<int:no>",
                    "Update a production order",
                    "Changes a draft order. With the version it was read at (`If-Match`, or `iVersion` in the body), it is "
                    "refused when the order changed since.",
                    path_params=NO,
                    params=(IF_MATCH,),
                    body=ORDER_BODY,
                    errors=(*ORDER_ERRORS, *VERSION_ERRORS, "409 invalid_status"),
                ),
                Op(
                    "DELETE /api/production-orders/<int:no>",
                    "Delete a production order",
                    "Deletes a draft order.",
                    path_params=NO,
                    errors=("409 invalid_status",),
                ),
                Op(
                    "POST /api/production-orders/<int:no>/<action>",
                    "Move a production order",
                    "`release` (draft to released), `unrelease`, `cancel` (while nothing has moved in the stock), "
                    "`complete` (in progress to completed), `reopen`, `close`. Completing puts the cost still in work in "
                    "progress in the variance; with materials never issued it needs `lConfirm`.",
                    path_enums={"action": ORDER_ACTIONS},
                    path_params={**NO, "action": "What to do."},
                    body=obj({"cComment": "string", "lConfirm": "boolean complete: even with materials never issued."}),
                    errors=(
                        "409 invalid_status",
                        "409 nothing_made",
                        "409 steps_missing",
                        "409 step_blocked",
                        "409 materials_never_issued/materials",
                    ),
                ),
                Op(
                    "POST /api/production-orders/<int:no>/issue/check",
                    "Check an issue",
                    "What issuing the materials would take (`allocations`: lot, location, quantity, first expiry "
                    "first) and the `problems` (not enough stock...). Changes nothing.",
                    path_params=NO,
                    body=obj(
                        {
                            "dDate": "date",
                            "lines": {
                                "type": "array",
                                "items": obj(
                                    {"iSeq": "integer", "dQty": "decimal", "cLot": "string", "cLocation": "string"}
                                ),
                            },
                        }
                    ),
                ),
                Op(
                    "POST /api/production-orders/<int:no>/issue",
                    "Issue materials",
                    "Takes the materials out of the stock for the order (all that is left to issue, or the `lines` "
                    "sent). The order goes in progress. Materials the quantity already made needed raise the value of "
                    "the goods still in the stock (the rest is a variance).",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "dDate": "date",
                            "lines": {
                                "type": "array",
                                "items": obj(
                                    {"iSeq": "integer", "dQty": "decimal", "cLot": "string", "cLocation": "string"}
                                ),
                            },
                        }
                    ),
                    errors=(
                        *FLOOR_DAY,
                        "409 insufficient_stock/materials",
                        "409 nothing_to_issue",
                        "409 location_mixed",
                        "409 location_mixed_lots",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/production-orders/<int:no>/return",
                    "Return materials",
                    "Puts back in the stock part of a material issued (`iSeq`, the lot and location it came from): at "
                    "most what the quantity made did not need.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "iSeq": "integer",
                            "cLot": "string",
                            "cLocation": "string",
                            "dQty": "decimal",
                            "dDate": "date",
                        },
                        ("iSeq", "dQty"),
                    ),
                    errors=(
                        *FLOOR_DAY,
                        "409 not_issued/iSeq",
                        "409 over_return/dQty",
                        "409 material_used/dQty",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/production-orders/<int:no>/report",
                    "Report production",
                    "Puts the good quantity made into the stock (lot `MO<no>`, at the actual cost of what it needed). "
                    "The materials must be issued and the blocking steps recorded. More than what is left to make "
                    "needs `lConfirmOver`, and is at most 25% above the order.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "dQty": "decimal",
                            "dDate": "date",
                            "dExpiry": "date",
                            "lConfirmOver": "boolean More than what is left to make: confirmed.",
                        },
                        ("dQty",),
                    ),
                    errors=(
                        *FLOOR_DAY,
                        "422 required/dExpiry",
                        "422 invalid_date/dExpiry",
                        "422 expiry_before_day/dExpiry",
                        "422 expiry_after_shelf_life/dExpiry",
                        "409 materials_not_issued/materials",
                        "409 step_blocked",
                        "409 steps_missing",
                        "409 over_production/dQty",
                        "422 over_production_limit/dQty",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/v1/production-orders/<int:no>/report/reverse",
                    "Reverse a report",
                    "Undoes one report (`iReport` of the `outputs`): the goods made go out of the same lot and "
                    "location, the materials it backflushed come back at the cost they left, the order is as before it.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"iReport": "integer", "cComment": "string"}, ("iReport",)),
                    errors=(
                        "422 required/iReport",
                        "422 unknown_ref/iReport",
                        "409 invalid_status",
                        "409 report_reversed/iReport",
                        "409 report_not_on_hand/iReport",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "GET /api/production-orders/<int:no>/steps",
                    "Steps board",
                    "The steps of the recipe to record for the order, with their state (todo, done, skipped, "
                    "deviation) and what blocks the report.",
                    path_params=NO,
                ),
                Op(
                    "POST /api/production-orders/<int:no>/steps/record",
                    "Record a step",
                    "Records the value of a step (a check, a measure, a parameter). Out of its limits, a corrective "
                    "action (`cComment`) is required; a critical step may need a second signature "
                    "(`cSecondUser`, `cSecondPassword`) or a role.",
                    path_params=NO,
                    body=obj(
                        {
                            "iOpSeq": "integer",
                            "iStep": "integer",
                            "cValue": "string",
                            "cComment": "string",
                            "cLot": "string",
                            "cSecondUser": "string",
                            "cSecondPassword": "string",
                        },
                        ("iOpSeq", "iStep"),
                    ),
                    errors=(
                        "422 unknown_ref/iStep",
                        "422 step_not_applicable/iStep",
                        "422 required/cValue",
                        "422 numeric/cValue",
                        "422 corrective_action/cComment",
                        "422 required/cSecondUser",
                        "422 bad_signature/cSecondPassword",
                        "422 same_signer/cSecondUser",
                        "422 role_required/cSecondUser",
                        "422 role_required/iStep",
                        "409 invalid_status",
                        "429 too_many_attempts/cSecondPassword",
                    ),
                ),
            ],
            examples=prod,
        ),
        Area(
            "Traceability",
            "Where a lot comes from and where it went (*Production > Traceability*): the receptions, orders, "
            "issues and sales of a lot, backward and forward.",
            [
                Op(
                    "GET /api/traceability",
                    "Trace a lot",
                    "The tree of a lot: the lots it was made from (backward) and the lots and invoices it went into "
                    "(forward).",
                    params=(
                        P("product", "The product.", required=True, example="PAIN-BL-675"),
                        P("lot", "The lot.", required=True, example="MO1"),
                    ),
                    errors=("422 required/cProduct", "422 required/cLot", "404 unknown_lot/cLot"),
                ),
                Op(
                    "GET /api/traceability/export",
                    "Export a trace",
                    "The same trace as an Excel file.",
                    params=(
                        P("product", "The product.", required=True),
                        P("lot", "The lot.", required=True),
                        P("lang", "Language.", enum=("en", "fr")),
                    ),
                    media=XLSX,
                    response_description="The Excel file.",
                    errors=("422 required/cProduct", "422 required/cLot", "404 unknown_lot/cLot"),
                ),
            ],
            examples=prod,
        ),
        Area(
            "Quality",
            "The status of the lots (released, on hold, quarantine, rejected: only released lots can be used or "
            "sold) and the nonconformances (*Quality*).",
            [
                Op(
                    "GET /api/lot-status",
                    "List lots",
                    "The lots in stock, and every lot that is not released, with their status, quantity and "
                    "where they are. What needs a decision first. `counts` gives the number of lots of each "
                    "status, for the whole list (before the `status` filter).",
                    params=(
                        P(
                            "status",
                            "One status, or `blocked`: every status but released.",
                            enum=("released", "on_hold", "quarantine", "rejected", "blocked"),
                        ),
                        P("product", "Only this product."),
                        P("q", "Text in the product, lot, description, reason or location."),
                    ),
                ),
                Op(
                    "GET /api/lot-status/<product>/<lot>",
                    "Read a lot",
                    "One lot with its status history.",
                    path_params={"product": "The product.", "lot": "The lot."},
                    errors=("404 unknown_lot/cLot",),
                ),
                Op(
                    "POST /api/lot-status/<product>/<lot>",
                    "Change the status of a lot",
                    "Sets the status of a lot, with the reason (kept in its history).",
                    path_params={"product": "The product.", "lot": "The lot."},
                    body=obj(
                        {"cStatus": ("released", "on_hold", "quarantine", "rejected"), "cReason": "string"},
                        ("cStatus", "cReason"),
                    ),
                    errors=(
                        "422 invalid_choice/cStatus",
                        "422 required/cReason",
                        "422 same_status/cStatus",
                        "404 unknown_lot/cLot",
                    ),
                ),
                Op(
                    "POST /api/lot-status/hold",
                    "Hold lots",
                    "Puts several lots on hold at once (a recall): `changed`, and `kept` the lots already blocked.",
                    body=obj(
                        {
                            "lots": {"type": "array", "items": obj({"cProduct": "string", "cLot": "string"})},
                            "cReason": "string",
                        },
                        ("lots", "cReason"),
                    ),
                    errors=("400 invalid_body/lots", "422 required/cReason"),
                ),
                Op(
                    "GET /api/nonconformances",
                    "List nonconformances",
                    "The nonconformances, newest first.",
                    paged="list",
                    search=("cProduct", "cLot", "cRef", "cDescription", "cCause", "cAction"),
                ),
                Op(
                    "POST /api/nonconformances",
                    "Open a nonconformance",
                    "Opens a nonconformance on a product or a lot; `lHoldLot` puts the lot on hold while it is open.",
                    status=201,
                    body=NC_BODY,
                    errors=(
                        "422 required/dDate",
                        "422 required/cProduct",
                        "422 required/cDescription",
                        "422 unknown_ref/cProduct",
                        "422 unknown_lot/cLot",
                        "422 negative/dQty",
                    ),
                ),
                Op(
                    "GET /api/nonconformances/<int:no>",
                    "Read a nonconformance",
                    "One nonconformance with its history.",
                    path_params=NC,
                ),
                Op(
                    "PUT /api/nonconformances/<int:no>",
                    "Update a nonconformance",
                    "Changes an open nonconformance (its product and lot stay while it holds the lot).",
                    path_params=NC,
                    body=NC_BODY,
                    errors=(
                        "422 unknown_ref/cProduct",
                        "422 unknown_lot/cLot",
                        "409 nc_closed",
                        "409 nc_holds_lot/cLot",
                    ),
                ),
                Op(
                    "DELETE /api/nonconformances/<int:no>",
                    "Delete a nonconformance",
                    "Deletes an open nonconformance that does not hold its lot.",
                    path_params=NC,
                    errors=("409 nc_closed", "409 nc_holds_lot/cLot"),
                ),
                Op(
                    "POST /api/nonconformances/<int:no>/close",
                    "Close a nonconformance",
                    "Closes it with the disposition of the product and the corrective action. The lot it held is "
                    "released, or rejected when scrapped or returned; it stays held while another nonconformance asks "
                    "for it, and rejected when another one rejected it.",
                    path_params=NC,
                    body=obj(
                        {
                            "cDisposition": ("use_as_is", "rework", "scrap", "return_supplier"),
                            "cAction": "string",
                            "cCause": "string",
                        },
                        ("cDisposition", "cAction"),
                    ),
                    errors=("422 required/cDisposition", "422 required/cAction", "409 nc_closed"),
                ),
                Op(
                    "POST /api/nonconformances/<int:no>/reopen",
                    "Reopen a nonconformance",
                    "Reopens a closed nonconformance, with the reason.",
                    path_params=NC,
                    body=obj({"cComment": "string"}, ("cComment",)),
                    errors=("422 required/cComment", "409 invalid_status"),
                ),
            ],
            examples=quality,
        ),
    ]
