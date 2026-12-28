"""Access control: the screens a role can be given, their actions, and the permission each API route needs.

A permission is "<screen>:<action>", e.g. "sales.invoices:post". The screens are the entries of the menu
(MENU in static/js/routes.js, same keys); the tabs of a screen share its permissions. Every screen has "view"; most also
have "create", "edit" and "delete"; some have their own actions (post, print, credit, approve, create_po).

Each API route (Flask endpoint) is classified here:
  OPEN_ENDPOINTS   any logged-in user (own account, dashboard, company header, My plan)
  ADMIN_ENDPOINTS  the administrator role only (users, roles, backups, system settings, audit log,
                 personal data, Agent Keys, API documentation); SESSION_ADMIN_ENDPOINTS (the Agent Keys, the backup folder and
                 files) also refuse the Agent Keys
  a screen route   the permission of that screen; CRUD routes take the action from the HTTP method
                   (GET view, POST create, PUT edit, DELETE delete)
  a screen "read"  a GET another screen needs (the PO form reads the supplier): allowed with the view of
                   either screen
  the lookups      GET /api/lookups/<kind> (LOOKUP_SCREENS): the view of a screen that owns or shows that list
A route that is in none of these is refused (tests/test_permissions.py fails when one is added unclassified).

The plans (SaaS mode only; the gate of powererp/core/entitlements.py calls the capability service of
powererp/core/capabilities.py, docs/decisions/0040 §7): each screen names its feature of the registry
(SCREEN_FEATURES, e.g. "sales.orders") and, for the 0038 subscriptions still running (kind legacy), the module that
opens it (`plan`); ENDPOINT_FEATURES / ENDPOINT_MODULES the feature and module of the other routes (companies,
branches, mail, system settings; a route of a screen whose feature differs from its screen's, e.g. a quote's
conversion into an order: "sales.orders"); the /cgi-bin/ services are `module.41` (External API and integrations,
0040 §2) / `ap`. A call is allowed when the company's tier opens the feature or a legacy subscription of the account
opens the module. ACCOUNT_ENDPOINTS open with no plan (own account, users, roles, keys, audit, personal data, My
plan, capabilities, export, legal, sign-up).
PLATFORM_ENDPOINTS: the platform operator only (a session of a user with platform_role "operator"; keys: 403).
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
    # endpoint -> action: routes of another screen this one opens too, writes included. Their own screen stays the
    # first of required(): it is the one the audit log names
    shares: Mapping[str, ActionRule] = field(default_factory=dict)
    # the module of the plans that opens it (powererp/core/modules.py, decision 0038 §5); "" = its menu group
    plan: str = ""

    @property
    def module_key(self) -> str:
        return self.plan or self.module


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
    Screen("gl.accounts", "gl", plan="master", crud=("ledger.gl", "ledger.cc")),
    # the projects (decision 0026): their own permission, given by migration 0042 to the roles of gl.accounts
    Screen("gl.projects", "gl", plan="master", crud=("ledger.projects",)),
    # Accounts payable
    Screen("ap.suppliers", "ap", plan="master", crud=("suppliers.supplier",)),
    Screen(
        "ap.invoices",
        "ap",
        plan="ap",
        crud=("purchasing.inv",),
        # the form: its taxes and match (calc), and the lines of its PO or reception left to invoice (billable)
        routes={"purchasing.inv_calc": "view", "purchasing.inv_billable": "view"},
        reads=("suppliers.supplier_item", "purchasing.po_item"),
    ),
    # the purchase price variance of the posted supplier invoices (decision 0025): a report, read only
    Screen(
        "ap.ppv",
        "ap",
        plan="ap",
        actions=("view",),
        routes={
            "purchasing.inv_price_variances": "view",
            "purchasing.inv_price_variances_export": "view",
            "inventory.value_variances": "view",
            "inventory.value_variances_export": "view",
        },
    ),
    # Purchasing
    Screen(
        "pur.po",
        "pur",
        plan="pur",
        crud=("purchasing.po",),
        routes={"purchasing.po_calc": "view"},
        reads=("suppliers.supplier_item",),
    ),
    Screen(
        "pur.receptions",
        "pur",
        plan="pur",
        actions=(*CRUD, "post"),
        crud=("purchasing.rec",),
        routes={"purchasing.rec_calc": "view", "purchasing.rec_check": "view", "purchasing.rec_post": "post"},
        reads=("suppliers.supplier_item", "purchasing.po_item"),
    ),
    # Sales
    # the Price check panel of the customer form asks GET /api/pricing (sales.price_of)
    # customers v2 (docs/decisions/0041 section 2.2): the duplicates of a name / e-mail, the next automatic code
    Screen(
        "sales.customers",
        "sales",
        plan="master",
        crud=("sales.customers",),
        routes={"sales.customer_duplicates": "view", "sales.customer_next_code": "create"},
        reads=("sales.price_of", "sales.pricing_resolve"),
    ),
    # the price resolver v2 (decision 0041 §3): GET /api/v1/pricing/resolve, read by every sales document screen
    Screen(
        "sales.priceLists",
        "sales",
        plan="sales",
        crud=("sales.price_lists",),
        routes={"sales.price_of": "view", "sales.pricing_resolve": "view"},
    ),
    Screen(
        "sales.invoices",
        "sales",
        plan="sales",
        actions=(*CRUD, "post", "credit", "print"),
        routes={
            "sales.sales_invoices": "crud",
            "sales.sales_invoice": "crud",
            "sales.sales_invoice_calc": "view",
            "sales.sales_invoice_check": "view",
            "sales.sales_invoice_post": "post",
            "sales.sales_invoice_credit": "credit",
            "sales.sales_invoice_print": "print",
            # decision 0041 §3: a draft priced again (feature sales.pricing_advanced, ENDPOINT_FEATURES)
            "sales.sales_invoice_reprice": "edit",
        },
        reads=("sales.price_of", "sales.pricing_resolve"),
    ),
    # quotes 09A (decision 0041 §4, wave W3): send (e-mail or marked sent), accept / decline (manual, with evidence),
    # approve (the discount approval: approve / reject a held revision; feature module.40 by ENDPOINT_FEATURES),
    # reprice (sales.pricing_advanced), print (the PDF of a revision), convert (into a sales order, 0041 §12.2: the
    # route comes with the orders, W4; the action exists ahead so the rep preset and the roles screen carry it)
    Screen(
        "sales.quotes",
        "sales",
        plan="sales",
        actions=(*CRUD, "send", "accept", "approve", "reprice", "print", "convert"),
        routes={
            "sales.quotes_collection": "crud",
            "sales.quote_item": "crud",
            "sales.quote_calc": "view",
            "sales.quote_submit": "edit",
            "sales.quote_approve": "approve",
            "sales.quote_reject": "approve",
            "sales.quote_send": "send",
            "sales.quote_accept": "accept",
            "sales.quote_decline": "accept",
            "sales.quote_revise": "edit",
            "sales.quote_reprice": "reprice",
            "sales.quote_attachment": "accept",
            "sales.quote_revisions": "view",
            "sales.quote_pdf": "print",
            "sales.quote_events": "view",
            "sales.sales_settings_get": "view",
            "sales.sales_settings_save": "approve",
        },
        # the editor reads the customer (GET /api/customers/<code>: currency, language, contacts) and the prices
        reads=("sales.price_of", "sales.pricing_resolve", "sales.customers_item"),
    ),
    # Inventory
    # cost: sees the costs and margins of the products (decision 0041 §3, QA-23; migration 0055 gave it to the roles
    # that had the view); the variants of a template are made with "create"
    Screen(
        "inv.items",
        "inv",
        plan="master",
        actions=(*CRUD, "cost"),
        crud=("inventory.products",),
        routes={
            "inventory.products_unit_check": "view",
            "inventory.items_by_barcode": "view",
            "inventory.items_variants": "create",
        },
    ),
    Screen(
        "inv.stock",
        "inv",
        plan="inv",
        actions=("view",),
        routes={"inventory.inventory_stock": "view", "inventory.inventory_stock_card": "view"},
    ),
    Screen(
        "inv.movements",
        "inv",
        plan="inv",
        crud=("inventory.movements",),
        routes={"inventory.movements_check_destination": "view"},  # read only: the form's check before Save
    ),
    Screen(
        "inv.replenishment",
        "inv",
        plan="inv",
        actions=("view", "create_po"),
        routes={"inventory.inventory_replenishment": "view", "inventory.replenishment_po": "create_po"},
    ),
    Screen(
        "inv.count",
        "inv",
        plan="inv",
        actions=(*CRUD, "post"),
        crud=("inventory.counts",),
        routes={"inventory.counts_generate": "edit", "inventory.counts_post": "post"},
    ),
    Screen("inv.valuation", "inv", plan="inv", actions=("view",), routes={"inventory.inventory_valuation": "view"}),
    Screen(
        "inv.warehouses",
        "inv",
        plan="master",
        crud=("inventory.warehouses", "inventory.locations"),
        routes={"inventory.warehouses_generate_locations": "create"},
    ),
    Screen("inv.params", "inv", plan="inv", crud=("inventory.stock_params",)),
    Screen(
        "inv.setup",
        "inv",
        plan="master",
        crud=("catalog.categories", "catalog.uom", "catalog.uom_conversions", "catalog.item_attributes"),
        routes={"catalog.conversion_factor": "view", "catalog.add_standard_conversions": "create"},
    ),
    # Production
    Screen(
        "prod.recipes",
        "prod",
        plan="prod",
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
        plan="prod",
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
        plan="prod",
        actions=("view",),
        routes={"production.traceability": "view", "production.traceability_export": "view"},
    ),
    Screen("prod.items", "prod", plan="prod", crud=("production.product_mfg",)),
    Screen(
        "prod.operations",
        "prod",
        plan="prod",
        crud=("production.operations",),
        routes={"production.operation_time": "view"},
        reads=("production.capability_resources", "production.resources_collection"),
    ),
    Screen(
        "prod.resources",
        "prod",
        plan="prod",
        crud=("production.resources",),
        routes={"production.resource_availability": "view"},
    ),
    Screen(
        "prod.workcenters",
        "prod",
        plan="prod",
        crud=("production.work_centers",),
        routes={"production.work_center_availability": "view"},
        reads=("production.resources_collection",),
    ),
    Screen(
        "prod.setupmatrix",
        "prod",
        plan="prod",
        crud=("production.setup_matrices",),
        routes={"production.setup_matrix_grid": "view", "production.setup_changeover": "view"},
    ),
    Screen(
        "prod.calendars",
        "prod",
        plan="prod",
        crud=("production.calendars", "production.calendar_exceptions"),
        routes={"production.calendar_availability": "view"},
    ),
    Screen(
        "prod.setup",
        "prod",
        plan="prod",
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
        plan="qa",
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
        plan="qa",
        actions=(*CRUD, "close"),
        routes={
            "quality.nonconformances": "crud",
            "quality.nonconformance": "crud",
            # close and reopen: reopening undoes a closing, so it takes the same right ("close"), on purpose
            "quality.nonconformance_action": "close",
        },
    ),
    # ---- CRM (decisions 0039 §5, 0041 §2 and §12; plan module "crm"; wave V2: T0 skeleton + T1 records) ----
    Screen(
        "crm.pipeline",  # the leads and opportunities: list, kanban, form, chatter, follow-ups
        "crm",
        plan="crm",
        # edit_shared_views: save a view of the pipeline shared with the company or a team (0041 §2.3, W2 task B)
        actions=(*CRUD, "convert", "close", "edit_shared_views"),
        routes={
            "crm.leads_list": "view",
            "crm.leads_create": "create",
            "crm.lead_item": "crud",
            "crm.lead_stage": "edit",
            "crm.lead_convert": "convert",
            "crm.lead_win": "close",
            "crm.lead_lose": "close",
            "crm.lead_restore": "close",
            "crm.lead_timeline": "view",
            "crm.lead_message": "edit",
            "crm.lead_activities": "view",
            "crm.lead_activity_create": "edit",
            "crm.crm_pipeline": "view",
            "crm.crm_won_report": "view",
            # ---- wave W2 task B: the timelines and related panels of a lead and of a customer
            "crm_insights.lead_history": "view",
            "crm_insights.lead_related": "view",
            "crm_insights.customer_timeline": "view",
            "crm_insights.customer_summary": "view",
            # ---- end task B
            "crm_data.lead_duplicates": "view",  # the lead form's possible duplicates (wave 6; crm.advanced)
            "crm.lead_assign": "edit",  # manual reassignment (wave W2 task C; feature crm.advanced)
            "sales.lead_quotes": "view",  # the quotes of an opportunity (wave W3, QA-02; their own record scope)
        },
        # the follow-ups in the form of a lead (0045 C4). Leads are the only records with activities: a second record
        # type needs a check per res_model
        shares={
            "records.activity_item": "crud",
            "records.activity_done": "edit",
            "records.activity_cancel": "edit",
        },
    ),
    Screen(
        "crm.activities",  # my activities (follow-ups), done / cancelled history, reminders
        "crm",
        plan="crm",
        routes={
            "records.activities_list": "view",
            "records.activities_reminders": "view",
            "records.activity_item": "crud",
            "records.activity_done": "edit",
            "records.activity_cancel": "edit",
        },
    ),
    # the contacts of the customers, read only (decision 0046 D3): the data of sales.customers, so its feature and plan
    Screen("crm.contacts", "crm", plan="master", actions=("view",), routes={"sales.crm_contacts": "view"}),
    Screen("crm.teams", "crm", plan="crm", crud=("crm.crm_teams", "crm.crm_stages")),
    Screen(
        "crm.setup",
        "crm",
        plan="crm",
        crud=(
            "crm.crm_tags",
            "crm.crm_lost_reasons",
            "crm.utm_sources",
            "crm.utm_mediums",
            "crm.utm_campaigns",
            "records.activity_types",
        ),
        # assignment, scoring and web form settings (wave W2 task C; feature crm.advanced, ENDPOINT_FEATURES)
        routes={
            "crm.assignment_settings": "crud",
            "crm.assign_run": "edit",
            "crm.scoring_settings": "crud",
            "crm.scoring_recompute": "edit",
            "crm.web_form_settings": "crud",
            "crm.web_form_token": "edit",
        },
    ),
    # ---- CRM import, duplicates and merge (decision 0041 §2.4, wave W2 task A; feature crm.advanced) ----
    Screen(
        "crm.import",  # the import wizard: customers, contacts, leads from CSV / Excel
        "crm",
        plan="crm",
        actions=("view", "create"),
        routes={
            "crm_data.imports_list": "view",
            "crm_data.import_item": "view",
            "crm_data.import_create": "create",
            "crm_data.import_preview": "create",
            "crm_data.import_confirm": "create",
        },
    ),
    Screen(
        "crm.duplicates",  # the possible duplicates to review, the merge of customers
        "crm",
        plan="crm",
        actions=("view", "edit", "merge"),
        routes={
            "crm_data.duplicates_list": "view",
            "crm_data.merge_preview": "view",
            "crm_data.duplicates_scan": "edit",
            "crm_data.duplicate_dismiss": "edit",
            "crm_data.customers_merge": "merge",
        },
    ),
    # ---- wave W2 task B: the owner report (0041 §2.5; feature crm.advanced, "CRM reports" of §12.1)
    Screen(
        "crm.report",
        "crm",
        plan="crm",
        actions=("view",),
        # the funnel: decision 0046 D3
        routes={"crm_insights.owner_report": "view", "crm.crm_funnel_report": "view"},
    ),
    # ---- end task B
    # ---- end CRM ----
    # Reports
    Screen("rep.scor", "rep", plan="rep", actions=("view",), routes={"reports.kpi_scor": "view"}),
    # Administration (the screens any role can be given; users, roles, backups and settings: ADMIN_ENDPOINTS)
    Screen(
        "admin.taxes",
        "admin",
        plan="master",
        # the money masters of the sales documents (decision 0041 §7) go with the taxes until they get a screen
        crud=("taxes.tax_codes", "taxes.tax_groups", "sales.currencies", "sales.payment_terms"),
        routes={"taxes.tax_group_calc": "view"},
    ),
)

SCREEN_BY_KEY = {s.key: s for s in SCREENS}

# Paths the guard (powererp/modules/auth) lets through before any authentication: the page, its icon (browsers ask
# for /favicon.ico at the root, also on the login screen), the health check, signing in and out, and the signed-in
# user (which answers 401 itself without a session); the public pages of the online service (decision 0038 §4, §4b,
# §7): its configuration, the sign-up and its e-mail link, the password reset, the invitation, the legal texts. The
# API documentation reads this set too (decision 0036).
OPEN_PATHS = frozenset(
    {
        "/",
        "/favicon.ico",
        "/api/health",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/me",
        "/api/public/config",
        "/api/signup",
        "/api/signup/resend",
        "/api/signup/verify",
        "/api/auth/password-reset",
        "/api/auth/password-reset/confirm",
        "/api/auth/invite/accept",
        "/api/legal/terms",
        "/api/legal/privacy",
        # the public web-to-lead form of a company (its token in the body; decision 0039 §2.4, wave W2 task C)
        "/api/v1/public/crm/web-leads",
        # the public pages (static/signup.html, served by the signup module; task C, decision 0040 §10)
        "/signup",
        "/signup/verify",
        "/verify",
        "/invite",
        "/reset-password",
        "/legal/terms",
        "/legal/privacy",
        "/signup.html",
    }
)
# Path prefixes the guard lets through like OPEN_PATHS: the public quote link /q/<token> and its accept / decline
# (decision 0041 §4.5, wave W3; the token names its company, the service checks its plan, limits per address).
OPEN_PREFIXES: tuple[str, ...] = ("/q/",)


def is_open_path(path: str) -> bool:
    """Answered before any authentication: an OPEN_PATHS path or one under an OPEN_PREFIXES prefix."""
    return path in OPEN_PATHS or path.startswith(OPEN_PREFIXES)


# A person's own account: a session only. A key (X-API-Key, an Agent Key) has no person: the guard answers 401
# unauthorized. Read by the guard and by the API documentation.
PERSON_ENDPOINTS = frozenset(
    {
        "auth.me",
        "auth.change_password",
        "auth.set_lang",
        "auth.context",  # POST /api/auth/context: the switcher (a key sends X-Company / X-Branch instead)
        "auth.marketing_consent",
        "legal.pending",
        "legal.accept",
    }
)

# Any logged-in user.
OPEN_ENDPOINTS = frozenset(
    {
        "auth.health",
        "auth.login",
        "auth.logout",
        "auth.me",
        "auth.change_password",
        "auth.set_lang",
        "auth.context",
        "auth.marketing_consent",
        "system.index",
        "system.assets",
        "system.summary",  # dashboard
        "system.sales_dashboard",  # each block needs its screen's view and feature (decision 0046 D3)
        "sales.company_profile",  # header of the documents
        "sales.company_logo",  # printed on them
        "help.help_toc",  # the help: each route answers with the items the role may see
        "help.help_page",
        "help.help_item",
        "help.help_search",
        # the online service (decision 0038): the open pages answer before any authentication (OPEN_PATHS)
        "signup.public_config",
        "signup.signup",
        "signup.resend",
        "signup.verify",
        "signup.page",
        "crm.web_lead_submit",  # the public web-to-lead form (OPEN_PATHS; checks its company's plan itself)
        # the public quote link (OPEN_PREFIXES "/q/"; checks its company's plan itself, decision 0041 §4.5)
        "sales.quote_link",
        "sales.quote_link_accept",
        "sales.quote_link_decline",
        "auth.password_reset",
        "auth.password_reset_confirm",
        "auth.invite_accept",
        "legal.public_policy",
        "legal.pending",
        "legal.accept",
        # My plan and the account export: reads to every user (the writes: ADMIN_ENDPOINTS)
        "billing.account_plan",
        "usage.account_usage",  # GET /api/account/usage (decision 0040 §6, task T5)
        "account.exports_list",
        # what the company's plan opens (docs/decisions/0040 §7): the menu reads it
        "capabilities.account_capabilities",
        "trial.trial_status",  # GET /api/account/trial: the trial banner of every user (decision 0040 §5)
        "trial.account_owner",  # GET /api/account/owner: who owns the account (0040 §16, wave 6)
        # ---- wave W2 task B: the saved views of the list screens (decision 0041 §2.3): the view permission of the
        # screen named and its plan feature are checked by the service (powererp/modules/views), per screen
        "views.saved_views_list",
        "views.saved_views_create",
        "views.saved_view_item",
        # ---- end task B
    }
)

# The platform operator only (decision 0038 §3): a session of a user with platform_role "operator" (the gate of
# powererp/core/entitlements.py refuses the others: 403 forbidden); also in ADMIN_ENDPOINTS and
# SESSION_ADMIN_ENDPOINTS (the API key and the Agent Keys get 403). Never a client's business data.
PLATFORM_ENDPOINTS = frozenset(
    {
        "billing.platform_modules",
        "billing.platform_limits",
        "billing.platform_plans",
        "billing.platform_plan",
        "billing.platform_accounts",
        "billing.platform_account",
        "billing.platform_account_subscribe",
        "billing.platform_account_action",
        "billing.platform_account_cancel_closing",
        "billing.platform_subscription_action",
        "billing.platform_settings",
        "billing.platform_mail_test",
        "legal.platform_policies",
        "legal.platform_versions",
        "legal.platform_version",
        "legal.platform_preview",
        "legal.platform_publish",
    }
)

# Platform-wide in SaaS mode (the whole database): the platform operator only there; the administrator role of a
# single-client server as before.
SAAS_PLATFORM_ENDPOINTS = frozenset(
    {"backup.backup_settings", "backup.backup_settings_save", "backup.backup_file", "backup.backup_run"}
)

# The owner's actions on the company's plan (decision 0040 §4-§5): start the Business trial, choose who keeps a seat,
# hand the account over (0040 §16, wave 6). An account administrator signed in (a person: an Agent Key and
# ERP_API_KEY get 403); open with no plan. The service then checks the caller is the owner (403 forbidden/owner).
TRIAL_OWNER_ENDPOINTS = frozenset({"trial.trial_start", "trial.account_seats", "trial.account_owner_transfer"})

# The administrator role only.
ADMIN_ENDPOINTS = frozenset(
    {
        "auth.users_collection",
        "auth.users_item",
        "auth.user_unlock",
        "auth.user_invite",  # POST /api/users/<id>/invite: the invitation sent again (SaaS)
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
        "auth.role_presets",  # GET /api/v1/roles/presets (docs/decisions/0041 section 12.2)
        "backup.backup_settings",
        "backup.backup_settings_save",
        "backup.backup_file",
        "backup.backup_run",
        "sales.company_save",
        "sales.company_logo_save",
        "agent_keys.agent_keys_collection",
        "agent_keys.agent_key_revoke",
        "agent_keys.agent_key_activity",
        # the API documentation (decision 0036): administrators and the Agent Keys (administrators), not ERP_API_KEY
        "apidocs.api_docs_openapi",
        "apidocs.api_docs_postman_collection",
        "apidocs.api_docs_postman_environment",
        # companies, branches and their mail settings (decision 0038 §7, module master)
        "companies.companies_collection",
        "companies.companies_item",
        "companies.branches_collection",
        "companies.branches_item",
        "companies.company_mail",
        "companies.company_mail_test",
        # My plan and the account: the account administrator
        "billing.account_plan_request",
        "account.export_create",
        "account.export_file",
        "account.close",
        "account.close_cancel",
        "account.onboarding_state",  # the onboarding of a new company (decision 0040 §10)
        "account.onboarding_save",
        *TRIAL_OWNER_ENDPOINTS,
        *PLATFORM_ENDPOINTS,
    }
)

# A logged-in administrator only (docs/decisions/0034). Also in ADMIN_ENDPOINTS (the API key gets 403); an Agent Key,
# which acts as an administrator everywhere else, gets 403 here too: the management of the keys, and the backup
# folder and files (a dump holds the password hashes of the users: one cracked offline would be a login that
# outlives the revoked key). A key may still read the backup settings and run a backup. The closing of the
# account, the onboarding saves (the demo replaces the data) and the platform operator's routes: a person too.
SESSION_ADMIN_ENDPOINTS = frozenset(
    {
        "agent_keys.agent_keys_collection",
        "agent_keys.agent_key_revoke",
        "agent_keys.agent_key_activity",
        "backup.backup_settings_save",
        "backup.backup_file",
        "account.close",
        "account.close_cancel",
        "account.onboarding_save",  # the demo first session replaces the company's data
        *TRIAL_OWNER_ENDPOINTS,
        *PLATFORM_ENDPOINTS,
    }
)

# The account area (decision 0038 §5): open with no plan, in every state of the account's subscriptions. A write here
# is also allowed while the account is suspended (My plan, the export, the closing).
ACCOUNT_ENDPOINTS = frozenset(
    {
        *(e for e in OPEN_ENDPOINTS if e not in ("sales.company_profile", "sales.company_logo")),
        "auth.users_collection",
        "auth.users_item",
        "auth.user_unlock",
        "auth.user_invite",
        "auth.permission_catalog",
        "auth.roles_collection",
        "auth.roles_item",
        "auth.role_history",
        "auth.role_presets",  # GET /api/v1/roles/presets (docs/decisions/0041 section 12.2)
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
        "agent_keys.agent_keys_collection",
        "agent_keys.agent_key_revoke",
        "agent_keys.agent_key_activity",
        "apidocs.api_docs_openapi",
        "apidocs.api_docs_postman_collection",
        "apidocs.api_docs_postman_environment",
        "billing.account_plan_request",
        "account.export_create",
        "account.export_file",
        "account.close",
        "account.close_cancel",
        "account.onboarding_state",
        "account.onboarding_save",
        *TRIAL_OWNER_ENDPOINTS,
        "system.favicon",
    }
)

# The module of the routes that are not a screen's (decision 0038 §5); the action is the method's (GET view).
ENDPOINT_MODULES: Mapping[str, str] = {
    "companies.companies_collection": "master",
    "companies.companies_item": "master",
    "companies.branches_collection": "master",
    "companies.branches_item": "master",
    "companies.company_mail": "master",
    "companies.company_mail_test": "master",
    "sales.company_profile": "master",  # the header of the documents: read only, so open while master is readable
    "sales.company_logo": "master",
    "sales.company_save": "master",
    "sales.company_logo_save": "master",
}
# The PowerERP web services SkyAI calls (/cgi-bin/, blueprint "powerware"): the supplier invoices
POWERWARE_PREFIX = "powerware."
POWERWARE_MODULE = "ap"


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
    # the lead form picks a customer (0039)
    "customers": ("sales.customers", "sales.invoices", "crm.pipeline", "sales.quotes"),
    "customer_terms": ("sales.customers", "sales.invoices", "sales.quotes"),
    "payment_terms": ("sales.customers", "sales.invoices", "sales.quotes"),  # the company's terms, by language
    "customer_addresses": ("sales.customers", "sales.invoices", "sales.quotes"),
    "price_lists": ("sales.priceLists", "sales.customers", "sales.quotes"),
    "tier_lists": ("sales.priceLists", "sales.customers"),  # decision 0041 §3: the lists of kind tier
    "sellable_products": ("inv.items", "sales.customers", "sales.invoices", "sales.priceLists", "sales.quotes"),
    "product_uoms": ("inv.items", "sales.invoices", "sales.priceLists", "sales.quotes"),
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
    "taxgroups": ("admin.taxes", "inv.items", "sales.customers", "sales.quotes"),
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
    # ---- CRM (wave V2) ----
    # crm.report: the owner report (W2 task B); crm.setup: the teams of the assignment rules and web form (W2 task C)
    "crm_teams": ("crm.teams", "crm.pipeline", "crm.report", "crm.setup"),
    "crm_stages": ("crm.teams", "crm.pipeline"),
    "crm_tags": ("crm.setup", "crm.pipeline"),
    "crm_lost_reasons": ("crm.setup", "crm.pipeline"),
    "utm_sources": ("crm.setup", "crm.pipeline"),
    "utm_mediums": ("crm.setup", "crm.pipeline"),
    "utm_campaigns": ("crm.setup", "crm.pipeline"),
    "activity_types": ("crm.setup", "crm.pipeline", "crm.activities"),
    # code + name only (0045 C5)
    "salespersons": ("crm.pipeline", "crm.activities", "crm.teams", "crm.setup", "crm.report", "sales.customers"),
    # ---- end CRM ----
    # "roles" (the Role field of the users): not listed, the administrator role only
}

# The feature of the registry (docs/decisions/0040 §2, 0041 §12.1; seeded by powererp/seed/registry.py) that opens
# each screen in the company's tier. A new screen adds its line (tests/test_capabilities.py fails on a screen
# without one, or with a key the registry does not seed). The keys of screens still to come are listed ahead.
SCREEN_FEATURES: Mapping[str, str] = {
    "gl.accounts": "module.22",
    "gl.projects": "module.31",
    "ap.suppliers": "module.13",
    "ap.invoices": "module.20",
    "ap.ppv": "module.20",
    "pur.po": "module.13",
    "pur.receptions": "module.13",
    "sales.customers": "sales.contacts",
    "sales.priceLists": "sales.pricing_advanced",
    "sales.invoices": "sales.invoices",
    "sales.quotes": "sales.quotes",  # 09A (screens of decision 0041)
    "sales.orders": "sales.orders",  # 09B
    "inv.items": "sales.catalog",
    "inv.stock": "module.14",
    "inv.movements": "module.14",
    "inv.replenishment": "module.16",
    "inv.count": "module.14",
    "inv.valuation": "module.14",
    "inv.warehouses": "module.03",  # how many: limit.warehouses
    "inv.params": "module.14",
    "inv.setup": "sales.catalog",
    "prod.recipes": "module.25",
    "prod.items": "module.25",
    "prod.operations": "module.26",
    "prod.setup": "module.26",
    "prod.resources": "module.28",
    "prod.workcenters": "module.28",
    "prod.setupmatrix": "module.28",
    "prod.calendars": "module.28",
    "prod.orders": "module.29",
    "prod.traceability": "module.29",
    "qa.lots": "module.30",
    "qa.nc": "module.30",
    # ---- CRM (wave V2): crm.advanced (import, merge, assignment, scoring, web-to-lead, team inbox, CRM reports)
    # comes with the screens of wave W2
    "crm.pipeline": "crm.basic",
    "crm.activities": "crm.basic",
    "crm.contacts": "sales.contacts",
    "crm.teams": "crm.basic",
    "crm.setup": "crm.basic",
    "crm.import": "crm.advanced",  # W2 task A: import, duplicates, merge (0041 §12.1)
    "crm.duplicates": "crm.advanced",
    "crm.report": "crm.advanced",  # wave W2 task B: the owner report
    # ---- end CRM ----
    "rep.scor": "module.39",
    "admin.taxes": "module.03",
}
# The menu entries that are not a screen of SCREENS (their routes are ENDPOINT_FEATURES'): their feature
MENU_FEATURES: Mapping[str, str] = {
    "admin.companies": "module.01",
    "admin.branches": "module.01",
    "admin.mail": "module.01",
    "admin.settings": "module.01",
}
# The feature of a route that is not a screen's, or whose feature is not its screen's (it wins over the screen's).
# E.g. the conversion of a quote into an order is a route of the quotes screen that needs "sales.orders" (09B,
# QA-41): "sales.quote_convert": "sales.orders" (added with that route).
ENDPOINT_FEATURES: Mapping[str, str] = {
    "companies.companies_collection": "module.01",
    "companies.companies_item": "module.01",
    "companies.branches_collection": "module.01",
    "companies.branches_item": "module.01",
    "companies.company_mail": "module.01",
    "companies.company_mail_test": "module.01",
    "sales.company_profile": "module.01",
    "sales.company_logo": "module.01",
    "sales.company_save": "module.01",
    "sales.company_logo_save": "module.01",
    # ---- Sales v2 W2 (decision 0041 §3, §12.1): reprice is sales.pricing_advanced (Team and up); the resolver
    # itself (sales.pricing_resolve) follows its screens: on Free it answers the base price
    "sales.sales_invoice_reprice": "sales.pricing_advanced",
    # ---- quotes 09A (wave W3): the discount approval is Automations and approvals (module.40, Team and up); reprice
    # is sales.pricing_advanced; the settings follow the approvals (the validity days come with them)
    "sales.quote_submit": "module.40",
    "sales.quote_approve": "module.40",
    "sales.quote_reject": "module.40",
    "sales.quote_reprice": "sales.pricing_advanced",
    "sales.lead_quotes": "sales.quotes",
    # ---- CRM assignment, scoring, web-to-lead (wave W2 task C): routes of crm.setup / crm.pipeline on crm.advanced
    "crm.assignment_settings": "crm.advanced",
    "crm.assign_run": "crm.advanced",
    "crm.lead_assign": "crm.advanced",
    "crm.scoring_settings": "crm.advanced",
    "crm.scoring_recompute": "crm.advanced",
    "crm.web_form_settings": "crm.advanced",
    "crm.web_form_token": "crm.advanced",
}
# The feature of the routes whose endpoint starts with one of these (decision 0041 §12.1), when ENDPOINT_FEATURES
# has no line of their own; the first prefix that matches wins. The CRM routes of wave W2 (wave 6), by their real
# blueprints: crm_data (task A: import, duplicates, merge) is crm.advanced; crm_insights (task B) is crm.basic (the
# lead history / related panel, the customer timeline / summary) except the owner report, crm.advanced. The saved
# views (views.*) are OPEN_ENDPOINTS: their service checks the screen's permission and feature. Task C's routes
# have their own ENDPOINT_FEATURES lines. The screen's permission is still given by SCREENS.
ENDPOINT_FEATURE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("crm_data.", "crm.advanced"),
    ("crm_insights.owner_report", "crm.advanced"),
    ("crm_insights.", "crm.basic"),
)


def endpoint_feature(endpoint: str) -> str | None:
    """The feature of a route whose feature is not its screen's: its ENDPOINT_FEATURES line, else the first
    ENDPOINT_FEATURE_PREFIXES prefix it starts with; None: its screen's."""
    found = ENDPOINT_FEATURES.get(endpoint)
    if found is not None:
        return found
    return next((feature for prefix, feature in ENDPOINT_FEATURE_PREFIXES if endpoint.startswith(prefix)), None)


POWERWARE_FEATURE = "module.41"  # the /cgi-bin/ feeds SkyAI calls: External API and integrations (0040 §2)


def _legacy_index() -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}

    def add(feature: str, module: str) -> None:
        if module not in out.setdefault(feature, []):
            out[feature].append(module)

    for screen, feature in SCREEN_FEATURES.items():
        if screen in SCREEN_BY_KEY:
            add(feature, SCREEN_BY_KEY[screen].module_key)
    for endpoint, feature in ENDPOINT_FEATURES.items():
        if endpoint in ENDPOINT_MODULES:
            add(feature, ENDPOINT_MODULES[endpoint])
    add(POWERWARE_FEATURE, POWERWARE_MODULE)
    # master (the base data every plan opens) answers for a feature only when no other module does: the suppliers
    # screen (master) does not make a master-only plan open Purchasing (module.13, the pur screens)
    return {k: tuple(m for m in v if m != "master" or len(v) == 1) for k, v in out.items()}


def legacy_modules_of(feature: str) -> tuple[str, ...]:
    """The 0038 modules whose subscription opens this feature (its screens', its routes'): a live legacy subscription
    keeps working on the v2 checks too (powererp/core/capabilities.py). () when none."""
    return _LEGACY_OF.get(feature, ())


def feature_of_screen(screen: str) -> str | None:
    """The registry feature of a screen or menu entry (None: none, the account area)."""
    return SCREEN_FEATURES.get(screen) or MENU_FEATURES.get(screen)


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


def dashboard_for(
    summary: Mapping[str, object],
    can: Callable[[str], bool],
    readable: Callable[[str], bool] | None = None,
) -> dict[str, object]:
    """The figures of the dashboard the user may see (a figure no screen claims is left out). `readable`: may the
    plans of the company read this screen (its feature, or its legacy module; SaaS mode)? None: every screen."""

    def shown(screen: str) -> bool:
        return can(screen + ":view") and (readable is None or readable(screen))

    return {k: v for k, v in summary.items() if k in DASHBOARD_KEYS and shown(DASHBOARD_KEYS[k])}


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
    for s in SCREENS:  # after every screen's own routes
        for endpoint, rule in s.shares.items():
            rules.setdefault(endpoint, []).append((s.key, rule))
    return rules, reads


_RULES, _READS = _index()


def classified(endpoint: str) -> bool:
    """True when the endpoint has an access rule (used by the coverage test)."""
    return (
        endpoint in OPEN_ENDPOINTS or endpoint in ADMIN_ENDPOINTS or endpoint in _RULES or endpoint == LOOKUP_ENDPOINT
    )


def _action_of_method(method: str) -> str:
    return METHOD_ACTION.get(method.upper(), "edit")


def modules_needed(endpoint: str, method: str, args: Mapping[str, str]) -> list[tuple[str, str]] | None:
    """What the plans must open for this call (decision 0038 §5): [(module, action)], any one is enough; an action
    "view" needs the module readable (write or read-only), any other its write access. None: no module (the account
    area, the platform operator's routes, a list only the administrators read). []: an unclassified endpoint."""
    if endpoint in ACCOUNT_ENDPOINTS or endpoint in PLATFORM_ENDPOINTS or endpoint in SAAS_PLATFORM_ENDPOINTS:
        return None
    if endpoint == LOOKUP_ENDPOINT:
        screens = LOOKUP_SCREENS.get(args.get("kind", ""), ())
        return [(SCREEN_BY_KEY[s].module_key, "view") for s in screens] or None
    if endpoint in ENDPOINT_MODULES:
        return [(ENDPOINT_MODULES[endpoint], _action_of_method(method))]
    if endpoint.startswith(POWERWARE_PREFIX):
        return [(POWERWARE_MODULE, _action_of_method(method))]  # apCreatePO.p and apInvoice*.p (POST) write
    needed = required(endpoint, method, args)
    if needed is None:
        return []
    out = []
    for perm in needed:
        screen, action = perm.split(":", 1)
        pair = (SCREEN_BY_KEY[screen].module_key, action)
        if pair not in out:
            out.append(pair)
    return out


# (feature, legacy module, action): one way the plans open a call
Need = tuple[str, str, str]


def features_needed(endpoint: str, method: str, args: Mapping[str, str]) -> list[Need] | None:
    """What the plans must open for this call (decision 0040 §7): [(feature, legacy module, action)], any one is
    enough; an action "view" needs it readable (write or read / export mode), any other its write access. None: no
    plan (the account area, the platform operator's routes, a list only the administrators read). []: an
    unclassified endpoint (refused)."""
    if endpoint in ACCOUNT_ENDPOINTS or endpoint in PLATFORM_ENDPOINTS or endpoint in SAAS_PLATFORM_ENDPOINTS:
        return None
    if endpoint == LOOKUP_ENDPOINT:
        screens = LOOKUP_SCREENS.get(args.get("kind", ""), ())
        views = [(SCREEN_FEATURES[s], SCREEN_BY_KEY[s].module_key, "view") for s in screens]
        return list(dict.fromkeys(views)) or None
    if endpoint in ENDPOINT_MODULES:
        return [(ENDPOINT_FEATURES[endpoint], ENDPOINT_MODULES[endpoint], _action_of_method(method))]
    if endpoint.startswith(POWERWARE_PREFIX):
        return [(POWERWARE_FEATURE, POWERWARE_MODULE, _action_of_method(method))]
    needed = required(endpoint, method, args)
    if needed is None:
        return []
    override = endpoint_feature(endpoint)
    out: list[Need] = []
    for perm in needed:
        screen, action = perm.split(":", 1)
        need = (override or SCREEN_FEATURES[screen], SCREEN_BY_KEY[screen].module_key, action)
        if need not in out:
            out.append(need)
    return out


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


_LEGACY_OF = _legacy_index()  # feature -> its 0038 modules (legacy_modules_of)
