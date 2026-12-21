"""Access control: the screens a role can be given, their actions, and the permission each API route needs.

A permission is "<screen>:<action>", e.g. "sales.invoices:post". The screens are the entries of the menu
(MENU in static/js/routes.js, same keys); the tabs of a screen share its permissions. Every screen has "view"; most also
have "create", "edit" and "delete"; some have their own actions (post, print, credit, approve, create_po).

Each API route (Flask endpoint) is classified here:
  OPEN_ENDPOINTS   any logged-in user (own account, dashboard, company header)
  ADMIN_ENDPOINTS  the administrator role only (users, roles, backups, system settings, demo data, audit log,
                 personal data, Agent Keys, API documentation); SESSION_ADMIN_ENDPOINTS (the Agent Keys, the backup folder and
                 files) also refuse the Agent Keys
  a screen route   the permission of that screen; CRUD routes take the action from the HTTP method
                   (GET view, POST create, PUT edit, DELETE delete)
  a screen "read"  a GET another screen needs (the PO form reads the supplier): allowed with the view of
                   either screen
  the lookups      GET /api/lookups/<kind> (LOOKUP_SCREENS): the view of a screen that owns or shows that list
A route that is in none of these is refused (tests/test_permissions.py fails when one is added unclassified).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

CRUD = ("view", "create", "edit", "delete")
METHOD_ACTION = {"GET": "view", "HEAD": "view", "POST": "create", "PUT": "edit", "PATCH": "edit", "DELETE": "delete"}

# The routes of register_crud_routes and the hand-written CRUD routes: "<name>_collection" / "<name>_item".
ActionRule = str | Callable[[Mapping[str, str]], str]


@dataclass(frozen=True)
class Screen:
    key: str  # menu key, e.g. "sales.invoices"
    module: str  # menu group, e.g. "sales"
    actions: tuple[str, ...] = CRUD
    crud: tuple[str, ...] = ()  # endpoint prefixes with _collection / _item routes
    routes: Mapping[str, ActionRule] = field(default_factory=dict)  # endpoint -> action ("crud": by method)
    reads: tuple[str, ...] = ()  # GET endpoints of other screens this screen needs


def _recipe_action(args: Mapping[str, str]) -> str:
    action = args.get("action", "")
    if action == "copy":
        return "create"
    if action == "submit":
        return "edit"
    return "approve"  # approve, reject, obsolete, default (and unknown ones: 404 for whoever may approve)


# POST /api/production-orders/<no>/<action>: completing, closing and reopening an order are actions of their own;
# release / unrelease / cancel (and unknown ones: 404 for whoever may release) stay "release". Migration 0037 gave the
# three new actions to every role that had "release", so nobody lost an ability.
ORDER_ACTIONS = {"complete": "complete", "close": "close", "reopen": "reopen"}


def _order_action(args: Mapping[str, str]) -> str:
    return ORDER_ACTIONS.get(args.get("action", ""), "release")


SCREENS: tuple[Screen, ...] = (
    # General ledger
    Screen("gl.accounts", "gl", crud=("ledger.gl", "ledger.cc")),
    # the projects (decision 0026): their own permission, given by migration 0042 to the roles of gl.accounts
    Screen("gl.projects", "gl", crud=("ledger.projects",)),
    # Accounts payable
    Screen("ap.suppliers", "ap", crud=("suppliers.supplier",)),
    Screen(
        "ap.invoices",
        "ap",
        crud=("purchasing.inv",),
        # the form: its taxes and match (calc), and the lines of its PO or reception left to invoice (billable)
        routes={"purchasing.inv_calc": "view", "purchasing.inv_billable": "view"},
        reads=("suppliers.supplier_item", "purchasing.po_item"),
    ),
    # the purchase price variance of the posted supplier invoices (decision 0025): a report, read only
    Screen(
        "ap.ppv",
        "ap",
        actions=("view",),
        routes={"purchasing.inv_price_variances": "view", "purchasing.inv_price_variances_export": "view"},
    ),
    # Purchasing
    Screen(
        "pur.po",
        "pur",
        crud=("purchasing.po",),
        routes={"purchasing.po_calc": "view"},
        reads=("suppliers.supplier_item",),
    ),
    Screen(
        "pur.receptions",
        "pur",
        actions=(*CRUD, "post"),
        crud=("purchasing.rec",),
        routes={"purchasing.rec_calc": "view", "purchasing.rec_check": "view", "purchasing.rec_post": "post"},
        reads=("suppliers.supplier_item", "purchasing.po_item"),
    ),
    # Sales
    # the Price check panel of the customer form asks GET /api/pricing (sales.price_of)
    Screen("sales.customers", "sales", crud=("sales.customers",), reads=("sales.price_of",)),
    Screen("sales.priceLists", "sales", crud=("sales.price_lists",), routes={"sales.price_of": "view"}),
    Screen(
        "sales.invoices",
        "sales",
        actions=(*CRUD, "post", "credit", "print"),
        routes={
            "sales.sales_invoices": "crud",
            "sales.sales_invoice": "crud",
            "sales.sales_invoice_calc": "view",
            "sales.sales_invoice_check": "view",
            "sales.sales_invoice_post": "post",
            "sales.sales_invoice_credit": "credit",
            "sales.sales_invoice_print": "print",
        },
        reads=("sales.price_of",),
    ),
    # Inventory
    Screen("inv.items", "inv", crud=("inventory.products",), routes={"inventory.products_unit_check": "view"}),
    Screen(
        "inv.stock",
        "inv",
        actions=("view",),
        routes={"inventory.inventory_stock": "view", "inventory.inventory_stock_card": "view"},
    ),
    Screen(
        "inv.movements",
        "inv",
        crud=("inventory.movements",),
        routes={"inventory.movements_check_destination": "view"},  # read only: the form's check before Save
    ),
    Screen(
        "inv.replenishment",
        "inv",
        actions=("view", "create_po"),
        routes={"inventory.inventory_replenishment": "view", "inventory.replenishment_po": "create_po"},
    ),
    Screen(
        "inv.count",
        "inv",
        actions=(*CRUD, "post"),
        crud=("inventory.counts",),
        routes={"inventory.counts_generate": "edit", "inventory.counts_post": "post"},
    ),
    Screen("inv.valuation", "inv", actions=("view",), routes={"inventory.inventory_valuation": "view"}),
    Screen(
        "inv.warehouses",
        "inv",
        crud=("inventory.warehouses", "inventory.locations"),
        routes={"inventory.warehouses_generate_locations": "create"},
    ),
    Screen("inv.params", "inv", crud=("inventory.stock_params",)),
    Screen(
        "inv.setup",
        "inv",
        crud=("catalog.categories", "catalog.uom", "catalog.uom_conversions"),
        routes={"catalog.conversion_factor": "view", "catalog.add_standard_conversions": "create"},
    ),
    # Production
    Screen(
        "prod.recipes",
        "prod",
        actions=(*CRUD, "approve"),
        crud=("production.recipes",),
        routes={
            "production.recipe_action": _recipe_action,
            "production.recipe_explode": "view",
            "production.recipe_step_check": "view",
            "production.recipe_compare": "view",
            "production.product_current_recipe": "view",
        },
    ),
    Screen(
        "prod.orders",
        "prod",
        actions=(*CRUD, "release", "complete", "close", "reopen", "report"),
        routes={
            "production.production_orders": "crud",
            "production.production_order": "crud",
            "production.production_order_calc": "view",
            "production.production_order_action": _order_action,
            "production.production_order_issue_check": "view",
            "production.production_order_floor": "report",
            "production.production_order_steps": "view",
            "production.production_order_step_record": "report",
        },
    ),
    Screen(
        "prod.traceability",
        "prod",
        actions=("view",),
        routes={"production.traceability": "view", "production.traceability_export": "view"},
    ),
    Screen("prod.items", "prod", crud=("production.product_mfg",)),
    Screen(
        "prod.operations",
        "prod",
        crud=("production.operations",),
        routes={"production.operation_time": "view"},
        reads=("production.capability_resources", "production.resources_collection"),
    ),
    Screen(
        "prod.resources",
        "prod",
        crud=("production.resources",),
        routes={"production.resource_availability": "view"},
    ),
    Screen(
        "prod.workcenters",
        "prod",
        crud=("production.work_centers",),
        routes={"production.work_center_availability": "view"},
        reads=("production.resources_collection",),
    ),
    Screen(
        "prod.setupmatrix",
        "prod",
        crud=("production.setup_matrices",),
        routes={"production.setup_matrix_grid": "view", "production.setup_changeover": "view"},
    ),
    Screen(
        "prod.calendars",
        "prod",
        crud=("production.calendars", "production.calendar_exceptions"),
        routes={"production.calendar_availability": "view"},
    ),
    Screen(
        "prod.setup",
        "prod",
        crud=(
            "production.capabilities",
            "production.setup_families",
            "production.downtime_reasons",
            "production.scrap_reasons",
        ),
        routes={"production.capability_resources": "view"},
    ),
    # Quality
    Screen(
        "qa.lots",
        "qa",
        actions=("view", "change"),
        routes={
            "quality.lot_status_list": "view",
            "quality.lot_status_item": "view",
            "quality.lot_status_change": "change",
            "quality.lot_status_hold": "change",
        },
    ),
    Screen(
        "qa.nc",
        "qa",
        actions=(*CRUD, "close"),
        routes={
            "quality.nonconformances": "crud",
            "quality.nonconformance": "crud",
            # close and reopen: reopening undoes a closing, so it takes the same right ("close"), on purpose
            "quality.nonconformance_action": "close",
        },
    ),
    # Reports
    Screen("rep.scor", "rep", actions=("view",), routes={"reports.kpi_scor": "view"}),
    # Administration (the screens any role can be given; users, roles, backups and settings: ADMIN_ENDPOINTS)
    Screen(
        "admin.taxes", "admin", crud=("taxes.tax_codes", "taxes.tax_groups"), routes={"taxes.tax_group_calc": "view"}
    ),
)

SCREEN_BY_KEY = {s.key: s for s in SCREENS}

# Paths the guard (powererp/modules/auth) lets through before any authentication: the page, its icon (browsers ask
# for /favicon.ico at the root, also on the login screen), the health check, signing in and out, and the signed-in
# user (which answers 401 itself without a session). The API documentation reads this set too (decision 0036).
OPEN_PATHS = frozenset({"/", "/favicon.ico", "/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"})

# A person's own account: a session only. A key (X-API-Key, an Agent Key) has no person: the guard answers 401
# unauthorized. Read by the guard and by the API documentation.
PERSON_ENDPOINTS = frozenset({"auth.me", "auth.change_password", "auth.set_lang"})

# Any logged-in user.
OPEN_ENDPOINTS = frozenset(
    {
        "auth.health",
        "auth.login",
        "auth.logout",
        "auth.me",
        "auth.change_password",
        "auth.set_lang",
        "system.index",
        "system.assets",
        "system.summary",  # dashboard
        "sales.company_profile",  # header of the documents
        "sales.company_logo",  # printed on them
        "help.help_toc",  # the help: each route answers with the items the role may see
        "help.help_page",
        "help.help_item",
        "help.help_search",
    }
)

# The administrator role only.
ADMIN_ENDPOINTS = frozenset(
    {
        "auth.users_collection",
        "auth.users_item",
        "auth.user_unlock",
        "audit.audit_list",
        "audit.audit_filters",
        "audit.audit_export",
        "privacy.privacy_policy",
        "privacy.privacy_search",
        "privacy.privacy_retention",
        "privacy.privacy_retention_apply",
        "privacy.privacy_export",
        "privacy.privacy_action",
        "privacy.privacy_file",
        "auth.permission_catalog",
        "auth.roles_collection",
        "auth.roles_item",
        "auth.role_history",
        "backup.backup_settings",
        "backup.backup_settings_save",
        "backup.backup_file",
        "backup.backup_run",
        "sales.company_save",
        "sales.company_logo_save",
        "system.demo",
        "system.reset",
        "system.clear",
        "agent_keys.agent_keys_collection",
        "agent_keys.agent_key_revoke",
        "agent_keys.agent_key_activity",
        # the API documentation (decision 0036): administrators and the Agent Keys (administrators), not ERP_API_KEY
        "apidocs.api_docs_openapi",
        "apidocs.api_docs_postman_collection",
        "apidocs.api_docs_postman_environment",
    }
)

# A logged-in administrator only (docs/decisions/0034). Also in ADMIN_ENDPOINTS (the API key gets 403); an Agent Key,
# which acts as an administrator everywhere else, gets 403 here too: the management of the keys, and the backup
# folder and files (a dump holds the password hashes of the users: one cracked offline would be a login that
# outlives the revoked key). A key may still read the backup settings and run a backup.
SESSION_ADMIN_ENDPOINTS = frozenset(
    {
        "agent_keys.agent_keys_collection",
        "agent_keys.agent_key_revoke",
        "agent_keys.agent_key_activity",
        "backup.backup_settings_save",
        "backup.backup_file",
    }
)


# The code + description lists of the form fields (GET /api/lookups/<kind>, endpoint LOOKUP_ENDPOINT): the screens
# whose view opens each one. First the screen that owns the data, then every screen whose form, grid, filter or
# own page reads the list (static/js: `lookup: "<kind>"` of the resources, lookupRows / api("lookups/...") of the
# screens; tests/js/forms.test.mjs and tests/test_permissions.py check that each use is listed). The administrator
# role reads every list, the API key too (guard); a kind not listed here: the administrator role only.
LOOKUP_ENDPOINT = "system.lookup"
LOOKUP_SCREENS: Mapping[str, tuple[str, ...]] = {
    # General ledger
    "gl": (
        "gl.accounts",
        "admin.taxes",
        "ap.invoices",
        "inv.items",
        "pur.po",
        "pur.receptions",
        "sales.invoices",
    ),
    "cc": ("gl.accounts", "inv.items", "prod.workcenters"),
    "cc1": ("gl.accounts", "ap.invoices", "pur.po", "pur.receptions", "sales.invoices"),
    "cc2": ("gl.accounts", "ap.invoices", "pur.po", "pur.receptions", "sales.invoices"),
    "projects": ("gl.projects", "ap.invoices", "inv.items", "pur.po", "pur.receptions", "sales.invoices"),
    # Accounts payable, purchasing
    "suppliers": (
        "ap.suppliers",
        "ap.invoices",
        "ap.ppv",
        "inv.items",
        "prod.operations",
        "prod.workcenters",
        "pur.po",
        "pur.receptions",
    ),
    "terms": ("ap.suppliers",),
    "buyers": ("ap.suppliers", "pur.po"),
    "po": ("pur.po", "ap.invoices", "pur.receptions"),
    "billable_receptions": ("pur.receptions", "ap.invoices"),
    # Sales
    "customers": ("sales.customers", "sales.invoices"),
    "customer_terms": ("sales.customers", "sales.invoices"),
    "customer_addresses": ("sales.customers", "sales.invoices"),
    "price_lists": ("sales.priceLists", "sales.customers"),
    "sellable_products": ("inv.items", "sales.customers", "sales.invoices", "sales.priceLists"),
    "product_uoms": ("inv.items", "sales.invoices", "sales.priceLists"),
    # Inventory
    "products": ("inv.items", "prod.items", "prod.recipes", "qa.nc"),
    "stockproducts": ("inv.items", "inv.count", "inv.movements", "inv.params"),
    "stock_lots": ("inv.stock", "inv.movements"),
    "uom": ("inv.setup", "inv.items", "prod.recipes"),
    "categories": ("inv.setup", "inv.items", "sales.priceLists"),
    "warehouses": (
        "inv.warehouses",
        "inv.count",
        "inv.items",
        "inv.movements",
        "inv.params",
        "inv.replenishment",
        "inv.stock",
        "inv.valuation",
        "prod.orders",
        "prod.recipes",
        "prod.workcenters",
        "pur.receptions",
        "sales.customers",
        "sales.invoices",
    ),
    "locations": (
        "inv.warehouses",
        "inv.count",
        "inv.movements",
        "inv.params",
        "inv.stock",  # the stock by location, and the refusal of a location for a lot, as stock_lots
        "prod.orders",
        "prod.workcenters",
        "pur.receptions",
    ),
    # Taxes
    "taxcodes": ("admin.taxes",),
    "taxgroups": ("admin.taxes", "inv.items", "sales.customers"),
    # Production
    "calendars": ("prod.calendars", "prod.resources", "prod.workcenters"),
    "work_centers": ("prod.workcenters", "prod.operations", "prod.recipes", "prod.resources", "prod.setupmatrix"),
    "resources": ("prod.resources", "prod.recipes", "prod.setupmatrix"),
    "operations": ("prod.operations", "prod.recipes"),
    "capabilities": ("prod.setup", "prod.operations", "prod.recipes", "prod.resources"),
    "setup_families": ("prod.setup", "prod.items", "prod.setupmatrix"),
    "downtime_reasons": ("prod.setup", "prod.resources"),
    "scrap_reasons": ("prod.setup",),
    "made_products": ("prod.recipes", "prod.orders"),
    "approved_revisions": ("prod.recipes", "prod.orders"),
    "traced_products": ("prod.traceability",),
    "trace_lots": ("prod.traceability",),
    # Quality
    "lot_products": ("qa.lots",),
    "lot_choices": ("qa.lots", "qa.nc"),
    # "roles" (the Role field of the users): not listed, the administrator role only
}


def lookup_allowed(kind: str, perms: Iterable[str], admin: bool) -> bool:
    """May a user with these permissions read the lookup `kind`? (the view of one of its LOOKUP_SCREENS)"""
    if admin:
        return True
    have = set(perms)
    return any(f"{screen}:view" in have for screen in LOOKUP_SCREENS.get(kind, ()))


# The figures of the dashboard (/api/summary): the screen whose view shows each one.
DASHBOARD_KEYS = {
    "glAccounts": "gl.accounts",
    "costCenters": "gl.accounts",
    "suppliers": "ap.suppliers",
    "activeSuppliers": "ap.suppliers",
    "invoices": "ap.invoices",
    "openInvoices": "ap.invoices",
    "openInvoicesAmount": "ap.invoices",
    "recentInvoices": "ap.invoices",
    "purchaseOrders": "pur.po",
    "unbilledPOs": "pur.po",
    "receptions": "pur.receptions",
    "unbilledReceptions": "pur.receptions",
    "products": "inv.valuation",
    "warehouses": "inv.valuation",
    "stockValue": "inv.valuation",
    "reorderItems": "inv.valuation",
}


def dashboard_for(summary: Mapping[str, object], can: Callable[[str], bool]) -> dict[str, object]:
    """The figures of the dashboard the user may see (a figure no screen claims is left out)."""
    return {k: v for k, v in summary.items() if k in DASHBOARD_KEYS and can(DASHBOARD_KEYS[k] + ":view")}


def all_permissions() -> list[str]:
    """Every permission a role can be given, in menu order."""
    return [f"{s.key}:{a}" for s in SCREENS for a in s.actions]


def _index() -> tuple[dict[str, list[tuple[str, ActionRule]]], dict[str, list[str]]]:
    rules: dict[str, list[tuple[str, ActionRule]]] = {}
    reads: dict[str, list[str]] = {}
    for s in SCREENS:
        for prefix in s.crud:
            for suffix in ("_collection", "_item"):
                rules.setdefault(prefix + suffix, []).append((s.key, "crud"))
        for endpoint, rule in s.routes.items():
            rules.setdefault(endpoint, []).append((s.key, rule))
        for endpoint in s.reads:
            reads.setdefault(endpoint, []).append(s.key)
    return rules, reads


_RULES, _READS = _index()


def classified(endpoint: str) -> bool:
    """True when the endpoint has an access rule (used by the coverage test)."""
    return (
        endpoint in OPEN_ENDPOINTS or endpoint in ADMIN_ENDPOINTS or endpoint in _RULES or endpoint == LOOKUP_ENDPOINT
    )


def required(endpoint: str, method: str, args: Mapping[str, str]) -> list[str] | None:
    """The permissions that each allow the call (any one is enough); None for an unclassified endpoint."""
    if endpoint not in _RULES:
        return None
    needed = []
    for screen, rule in _RULES[endpoint]:
        action = rule(args) if callable(rule) else rule
        if action == "crud":
            action = METHOD_ACTION.get(method.upper(), "edit")
        needed.append(f"{screen}:{action}")
    if method.upper() in ("GET", "HEAD"):
        needed += [f"{screen}:view" for screen in _READS.get(endpoint, [])]
    return needed


def allowed(endpoint: str | None, method: str, args: Mapping[str, str], perms: Iterable[str], admin: bool) -> bool:
    """May a user with these permissions (or the administrator role) call this endpoint?"""
    if endpoint is None or endpoint in OPEN_ENDPOINTS:
        return True  # no route (404) or open to every logged-in user
    if endpoint == LOOKUP_ENDPOINT:
        return lookup_allowed(args.get("kind", ""), perms, admin)
    if admin:
        return True
    if endpoint in ADMIN_ENDPOINTS:
        return False
    needed = required(endpoint, method, args)
    if needed is None:
        return False  # unclassified: refused until it gets a rule
    have = set(perms)
    return any(p in have for p in needed)


def clean(perms: Iterable[str]) -> list[str]:
    """Known permissions only, without duplicates, in menu order."""
    wanted = set(perms)
    return [p for p in all_permissions() if p in wanted]
