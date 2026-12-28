"""Isolation between tenants (docs/decisions/0038 §8, tests 1 to 3).

Two accounts (fixtures in conftest.py): A, the demo's, with its company A1 (branches MAIN / X / Y) and a second
company A2; B, another subscriber whose company has the same code and the same demo data. Every name and description
of B's rows carries MARK_B (of A2's rows MARK_A2), and one row per table of B has a key only B has (ONLY / ONLY_NO).

1. The sweep: every rule of the url_map is called as account A (administrator session, Agent Key of A, and the
   sub-user limited to A1 / branch X), with A's keys and with B's: no B text in any answer, B's keys answer 404, and
   no write changes a row of B. ROUTES says how each rule is called; a rule that is not in it (a new route) fails
   test_every_route_is_covered.
2. The sub-user: only A1 / X in what it may use and in `me`, 403 context_forbidden for A2 / Y / B, and the sweep run
   as that user finds no A2 text either.
3. The statement auditor (conftest.py, on in every test): a SELECT / UPDATE / DELETE on a table with a company_id
   without company_id in its WHERE / JOIN fails the test; its own tests are at the end of this file.

The sweep runs twice: in single-tenant mode (the default) and with ERP_TENANCY=saas, where A and B each have a plan
with every module and no limit (so the gate opens what single mode opens). Then, in SaaS mode (§8 items 5 to 7 and 9,
where the code exists today):
6. The gate, rule by rule over the url_map: no plan -> every rule of a module answers 403 module_locked and the account
   area still answers; a suspended plan (read-only) -> every view goes through and every other action answers 403
   module_read_only (session and Agent Key); single mode never answers either code.
7. The limits are counted per account (B is never refused for A's companies, branches or users, and A's sub-user counts
   in A's max_users), `me` and My plan show each account its own figures, a downgrade refuses a creation and keeps the
   edits; two branch creations at once at limit - 1: one 201, one 409 (tests/test_branches.py).
9. The acceptance rows cannot be deleted while they name a user or a policy version (FK restrict).
Not here yet: 4 (RLS, task T8), 8 (purge and export, T7), the rest of 9 (the legal routes, T12).

A rule that leaks today is marked xfail(strict=True) with the reason and the task that fixes it: when the fix lands
the test passes, strict makes it fail, and the mark is removed.
"""

import io
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest
from conftest import MARK_A2, MARK_B, ONLY, ONLY_NO, company_fingerprint

from powererp import database
from powererp.core import permissions as P
from powererp.core import tenant
from powererp.core.modules import LIMITS, MODULE_KEYS, UNLIMITED

B_TEXTS = (MARK_B, "bossb", "tenant-b")  # B's marks, the user name of its administrator, the name of its key
A2_TEXTS = (MARK_A2,)


# ---------------------------------------------------------------- how the parameters of a rule are filled


class Row:
    """The key columns of a table's row: on A's side the row with the lowest id (B has a twin with the same key), on
    B's side B's row with a key of its own. `missing`: the value when the side has no row of that table."""

    def __init__(self, table, *cols, missing=ONLY):
        self.table, self.cols, self.missing = table, cols, missing

    def value(self, ts, side):
        row = (ts.a if side == "a" else ts.b).row(self.table)
        if row is None:
            return self.missing
        return "/".join(quote(str(row[c]), safe="") for c in self.cols)


class Id(Row):
    def __init__(self, table):
        super().__init__(table, "id", missing=999999999)


class Attr:
    """An attribute of the Tenants set per side, e.g. the Agent Key ids."""

    def __init__(self, a, b):
        self.a, self.b = a, b

    def value(self, ts, side):
        name = self.a if side == "a" else self.b
        return getattr(ts, name) if isinstance(name, str) and hasattr(ts, name) else name


class Lit:
    """The same value on both sides (an action, a kind): the rule has no key of B."""

    def __init__(self, value):
        self.v = value

    def value(self, ts, side):
        return self.v


class Side:
    """An id of the side's company (company_id, branch_id, account_id): A1's on A's side, B's on B's."""

    def __init__(self, name):
        self.name = name

    def value(self, ts, side):
        return getattr(ts.a if side == "a" else ts.b, self.name)


class R:
    """How a rule is swept.
    params: {path parameter: Row / Id / Attr / Lit}; query: {name: the same, or a plain value} for every method;
    body: the JSON of the writes; b_get / b_write: the statuses accepted for A's call with B's keys (default 404);
    xfail_get / xfail_write: a leak known today (strict xfail, the reason names the task that fixes it); skip: why
    the rule is not called."""

    def __init__(
        self, params=None, query=None, body=None, b_get=(404,), b_write=(404,), xfail_get="", xfail_write="", skip=""
    ):
        self.params = params or {}
        self.query = query or {}
        self.body = body if body is not None else {}
        self.b_get, self.b_write = b_get, b_write
        self.xfail_get, self.xfail_write = xfail_get, xfail_write
        self.skip = skip

    @property
    def keyed(self):
        """True when a parameter is a key of a row (B's call is then made with B's key)."""
        return any(not isinstance(p, Lit) for p in self.params.values()) or any(
            isinstance(q, Row | Id | Attr | Side) for q in self.query.values()
        )

    def url(self, rule, ts, side):
        url = rule
        for name, p in self.params.items():
            url = re.sub(rf"<(?:[^:<>]+:)?{name}>", str(p.value(ts, side)), url)
        assert "<" not in url, f"{rule}: a parameter is not filled"
        if self.query:
            q = {k: (v.value(ts, side) if hasattr(v, "value") else v) for k, v in self.query.items()}
            url += "?" + urlencode(q)
        return url


PW = "/cgi-bin/cgiip.exe/WService=wsbroker1/wm/custom/vol100/SkyAI"
ROUTES = {
    # ---- open, static and help (no tenant data)
    "/": R(),
    "/favicon.ico": R(),
    "/assets/<path:filename>": R({"filename": Lit("js/core.js")}),
    "/api/health": R(),
    "/api/help/item/<code>": R({"code": Lit("products")}),
    "/api/help/page/<screen>": R({"screen": Lit("master.products")}),
    "/api/help/search": R(query={"q": "product"}),
    "/api/help/toc": R(),
    "/api/permissions": R(),
    "/api/admin/api-docs/openapi.json": R(),
    "/api/admin/api-docs/postman-collection.json": R(),
    "/api/admin/api-docs/postman-environment.json": R(),
    # ---- session and account
    "/api/auth/login": R(body={"username": "nobody", "password": "wrong-password"}),
    "/api/auth/logout": R(),
    "/api/auth/me": R(),
    "/api/auth/password": R(body={"current": "x", "password": "y"}),
    "/api/auth/lang": R(body={"lang": "fr"}),
    "/api/users": R(body={"username": "u-new", "name": "x", "role": ONLY, "password": "Secret-123"}),
    "/api/users/<int:user_id>": R({"user_id": Attr("sub_user_id", "admin_b_id")}, body={"name": "x"}),
    "/api/users/<int:user_id>/unlock": R({"user_id": Attr("sub_user_id", "admin_b_id")}),
    "/api/users/<int:user_id>/invite": R({"user_id": Attr("sub_user_id", "admin_b_id")}),
    "/api/auth/context": R(body={}),
    "/api/auth/marketing-consent": R(body={"consent": False}),
    "/api/auth/password-reset": R(
        skip="open; mails a link (503 here: no sender) and writes no tenant data: tests/test_users_saas.py"
    ),
    "/api/auth/password-reset/confirm": R(body={"token": "x", "password": "y"}),
    "/api/auth/invite/accept": R(body={"token": "x", "password": "y"}),
    # ---- companies, branches and their mail (decision 0038)
    "/api/companies": R(body={}),
    "/api/companies/<int:company_id>": R({"company_id": Side("company_id")}, body={"name": "x"}),
    "/api/companies/<int:company_id>/mail": R({"company_id": Side("company_id")}, body={}),
    "/api/companies/<int:company_id>/mail/test": R({"company_id": Side("company_id")}, body={"to": "x@example.com"}),
    "/api/branches": R(body={}),
    "/api/branches/<int:branch_id>": R({"branch_id": Side("branch_id")}, body={"name": "x"}),
    # ---- plans: My plan of the account, and the platform operator's routes (an account's admin gets 403)
    "/api/account/plan": R(),
    "/api/account/capabilities": R(),
    "/api/account/usage": R(),  # the usage of the current company (decision 0040 §6)
    "/api/account/plan/request": R(body={}),
    # the Business trial and the seats (decision 0040 §4-§5): the current company of the caller only
    "/api/account/trial": R(),
    "/api/account/seats": R(body={"keepUserIds": []}),
    # SaaS: a transfer to another account's user is unknown_ref (tests/test_account_owner.py)
    "/api/account/owner": R(body={"userId": 1}),
    "/api/platform/modules": R(),
    "/api/platform/limits": R(),
    "/api/platform/plans": R(body={}),
    "/api/platform/plans/<int:plan_id>": R({"plan_id": Lit(1)}, body={}),
    "/api/platform/accounts": R(),
    "/api/platform/accounts/<int:account_id>": R({"account_id": Side("account_id")}, b_get=(403,)),
    "/api/platform/accounts/<int:account_id>/<any(suspend, resume):action>": R(
        {"account_id": Side("account_id"), "action": Lit("suspend")}, b_write=(403,)
    ),
    "/api/platform/accounts/<int:account_id>/cancel-closing": R({"account_id": Side("account_id")}, b_write=(403,)),
    "/api/platform/accounts/<int:account_id>/subscriptions": R({"account_id": Side("account_id")}, b_write=(403,)),
    "/api/platform/subscriptions/<int:sub_id>/<any(suspend, resume, renew, cancel):action>": R(
        {"sub_id": Lit(1), "action": Lit("suspend")}
    ),
    "/api/platform/settings": R(body={}),
    "/api/platform/settings/mail-test": R(body={"to": "x@example.com"}),
    # ---- sign-up (open: no tenant data; 403 signup_closed / 422 here), onboarding and account data (0040 §10)
    "/signup": R(),
    "/signup/verify": R(),
    "/verify": R(),
    "/invite": R(),
    "/reset-password": R(),
    "/legal/terms": R(),
    "/legal/privacy": R(),
    "/signup.html": R(),
    "/api/public/config": R(),
    "/api/signup": R(body={}),
    "/api/signup/resend": R(body={}),
    "/api/signup/verify": R(body={"token": "x"}),
    "/api/account/onboarding": R(),
    "/api/account/onboarding/<step>": R({"step": Lit("maestro")}, body={}),
    "/api/account/exports": R(body={}),
    "/api/account/exports/<int:export_id>/file": R({"export_id": Lit(999999)}),
    "/api/account/close": R(body={"confirm": "not the name of the account"}),
    "/api/v1/account/close/cancel": R(),
    # ---- legal policies (decision 0038 §4b): platform texts (no tenant data); an acceptance is the caller's own
    "/api/legal/terms": R(),
    "/api/legal/privacy": R(),
    "/api/legal/pending": R(),
    "/api/legal/accept": R(body={"policy": "terms", "version": 1, "locale": "fr"}),
    "/api/platform/policies": R(),
    "/api/platform/policies/<any(terms, privacy):policy>/versions": R({"policy": Lit("terms")}, body={}),
    "/api/platform/policies/<any(terms, privacy):policy>/versions/<int:version>": R(
        {"policy": Lit("terms"), "version": Lit(1)}, body={}
    ),
    "/api/platform/policies/<any(terms, privacy):policy>/versions/<int:version>/preview": R(
        {"policy": Lit("terms"), "version": Lit(1)}, body={"locale": "fr"}
    ),
    "/api/platform/policies/<any(terms, privacy):policy>/versions/<int:version>/publish": R(
        {"policy": Lit("terms"), "version": Lit(1)}, body={}
    ),
    "/api/roles": R(body={"cCode": "R1", "cDescFR": "x", "cDescEN": "x"}),
    "/api/roles/<code>": R({"code": Attr("USER", ONLY)}, body={"cDescFR": "x"}),
    "/api/roles/<code>/history": R({"code": Attr("USER", ONLY)}),
    "/api/v1/roles/presets": R(),
    "/api/admin/agent-keys": R(body={"name": "robot-x"}),
    "/api/admin/agent-keys/<int:key_id>/activity": R({"key_id": Attr("key_a_id", "key_b_id")}),
    "/api/admin/agent-keys/<int:key_id>/revoke": R({"key_id": Attr("key_a_id", "key_b_id")}),
    "/api/audit": R(query={"size": 500}),
    "/api/audit/export": R(),
    "/api/audit/filters": R(),
    # ---- system
    "/api/summary": R(),
    "/api/lookups/<kind>": R({"kind": Lit("products")}, query={"all": 1}),  # every kind: test_every_lookup
    "/api/admin/backup": R(skip="platform-wide (whole database): T7 makes the backups platform-only"),
    "/api/admin/backup/run": R(skip="runs pg_dump of the whole database: T7 makes the backups platform-only"),
    "/api/admin/backup/files/<name>": R(skip="files of the whole database: T7 makes the backups platform-only"),
    "/api/company": R(),
    "/api/company/logo": R(),
    "/api/admin/company": R(body={"cName": "x"}),
    "/api/admin/company/logo": R(),
    # ---- privacy (Law 25)
    "/api/privacy/policy": R(body={}),
    "/api/privacy/search": R(query={"q": MARK_B}),
    "/api/privacy/retention": R(),
    "/api/privacy/retention/<action>": R({"action": Lit("apply")}),
    "/api/privacy/<kind>/<ref>": R({"kind": Lit("user"), "ref": Attr("sub_user_id", "admin_b_id")}),
    "/api/privacy/<kind>/<ref>/export": R(
        {"kind": Lit("user"), "ref": Attr("sub_user_id", "admin_b_id")}, query={"format": "json"}
    ),
    "/api/privacy/<kind>/<ref>/<action>": R(
        {"kind": Lit("user"), "ref": Attr("sub_user_id", "admin_b_id"), "action": Lit("anonymize")}
    ),
    # ---- master data (generic CRUD)
    "/api/categories": R(body={"cCode": ONLY, "cDescFR": "x"}),
    "/api/categories/<path:key>": R({"key": Row("product_categories", "code")}),
    "/api/uom": R(body={"cCode": ONLY}),
    "/api/uom/<path:key>": R({"key": Row("uoms", "code")}),
    "/api/uom-conversions": R(body={"cFromUOM": ONLY, "cToUOM": "G"}),
    "/api/uom-conversions/<path:key>": R({"key": Row("uom_conversions", "from_uom", "to_uom")}),
    "/api/uom-conversions/factor": R(
        query={"from": Row("uom_conversions", "from_uom"), "to": Row("uom_conversions", "to_uom")},
        b_get=(200, 422, 404),
    ),
    "/api/uom-conversions/standard": R(),
    "/api/products": R(body={"cCode": ONLY}),
    "/api/products/<path:key>": R({"key": Row("products", "code")}),
    "/api/products/<code>/recipe": R({"code": Row("recipes", "product")}),
    "/api/products/unit-check": R(body={"cCode": ONLY}),
    # catalog v2 (decision 0041 §3): attributes of the variants, the variants of a template, a product by its barcode
    "/api/item-attributes": R(body={"cCode": ONLY, "cDescFR": "x"}),
    "/api/item-attributes/<path:key>": R({"key": Row("item_attributes", "code")}),
    "/api/v1/items/<path:code>/variants": R({"code": Row("products", "code")}, body={"attributes": {"SIZE": []}}),
    "/api/v1/items/by-barcode/<path:code>": R({"code": Lit("4006381333931")}),
    "/api/suppliers": R(body={"cCode": ONLY}),
    "/api/suppliers/<code>": R({"code": Row("suppliers", "code")}),
    "/api/customers": R(body={"cCode": ONLY}),
    "/api/customers/<path:key>": R({"key": Row("customers", "code")}),
    # customers v2: the duplicates of B's names / e-mails are never A's, the next code is A's sequence
    "/api/v1/customers/duplicates": R(query={"name": "ZQXB customer", "email": "ap@zqxb.example"}),
    "/api/v1/customers/next-code": R(),
    "/api/price-lists": R(body={"cCode": ONLY}),
    "/api/price-lists/<path:key>": R({"key": Row("price_lists", "code")}),
    "/api/pricing": R(
        query={"customer": Row("customers", "code"), "product": Row("products", "code"), "qty": 1},
        b_get=(200, 422, 404),
    ),
    # the price resolver v2 (decision 0041 §3): B's keys are unknown to A (422 unknown_ref) or A's own codes
    "/api/v1/pricing/resolve": R(
        query={"customer": Row("customers", "code"), "item": Row("products", "code"), "qty": 1},
        b_get=(200, 422, 404),
    ),
    "/api/gl-accounts": R(body={"cCode": ONLY}),
    "/api/gl-accounts/<code>": R({"code": Row("gl_accounts", "code")}),
    "/api/cost-centers": R(body={"cCC1": ONLY}),
    "/api/cost-centers/<cc1>": R({"cc1": Row("cost_centers", "cc1")}),
    "/api/cost-centers/<cc1>/<cc2>": R({"cc1": Row("cost_centers", "cc1"), "cc2": Lit("X1")}),
    "/api/projects": R(body={"cCode": ONLY}),
    "/api/projects/<code>": R({"code": Row("projects", "code")}),
    "/api/tax-codes": R(body={"cCode": ONLY}),
    "/api/tax-codes/<path:key>": R({"key": Row("tax_codes", "code")}),
    "/api/tax-groups": R(body={"cCode": ONLY}),
    "/api/tax-groups/<path:key>": R({"key": Row("tax_groups", "code")}),
    "/api/tax-groups/<code>/calc": R({"code": Row("tax_groups", "code")}, query={"amount": "100"}),
    # ---- the money masters of Sales v2 (decision 0041 §7): routes under /api/v1 only
    "/api/v1/currencies": R(body={"cCode": "ZZA", "cDescFR": ONLY}),
    "/api/v1/currencies/<path:key>": R({"key": Row("currencies", "code")}),
    "/api/v1/payment-terms": R(body={"cCode": ONLY}),
    "/api/v1/payment-terms/<path:key>": R({"key": Row("payment_terms", "code")}),
    # ---- inventory
    "/api/warehouses": R(body={"cCode": ONLY}),
    "/api/warehouses/<path:key>": R({"key": Row("warehouses", "code")}),
    "/api/warehouses/<code>/generate-locations": R({"code": Row("warehouses", "code")}),
    "/api/locations": R(body={"cWarehouse": "ENT-01", "cCode": ONLY}),
    "/api/locations/<path:key>": R({"key": Row("locations", "warehouse", "code")}),
    "/api/stock-params": R(body={"cProduct": ONLY, "cWarehouse": "ENT-01"}),
    "/api/stock-params/<path:key>": R({"key": Row("stock_params", "product", "warehouse")}),
    "/api/stock-movements": R(body={"cType": "adjust", "cProduct": ONLY}),
    "/api/stock-movements/<int:no>": R({"no": Row("stock_movements", "no", missing=ONLY_NO)}),
    "/api/stock-movements/check-destination": R(
        query={"warehouse": Row("warehouses", "code"), "location": "A"}, b_get=(200, 422, 404)
    ),
    "/api/stock-counts": R(body={"cWarehouse": ONLY}),
    "/api/stock-counts/<int:no>": R({"no": Row("stock_counts", "no", missing=ONLY_NO)}),
    "/api/stock-counts/<int:no>/generate": R({"no": Row("stock_counts", "no", missing=ONLY_NO)}),
    "/api/stock-counts/<int:no>/post": R({"no": Row("stock_counts", "no", missing=ONLY_NO)}),
    "/api/inventory/stock": R(query={"size": 500}),
    "/api/inventory/stock/card": R(
        query={"product": Row("stock_params", "product"), "warehouse": Row("stock_params", "warehouse")},
        b_get=(200, 422, 404),
    ),
    "/api/inventory/valuation": R(query={"size": 500}),
    "/api/v1/inventory/value-variances": R(),
    "/api/v1/inventory/value-variances/export": R(),
    "/api/inventory/replenishment": R(),
    "/api/inventory/replenishment/po": R(body={"lines": [{"cProduct": ONLY, "dQty": "1"}]}),
    # ---- quality
    "/api/lot-status": R(),
    "/api/lot-status/hold": R(body={"lots": [{"cProduct": "EXT-5LB", "cLot": ONLY}], "cReason": "x"}),
    "/api/lot-status/<product>/<lot>": R(
        {"product": Row("lot_status", "product"), "lot": Row("lot_status", "lot")},
        body={"cStatus": "released", "cReason": "x"},
    ),
    "/api/nonconformances": R(body={"cSource": "customer", "cRef": ONLY}),
    "/api/nonconformances/<int:no>": R({"no": Row("nonconformances", "no", missing=ONLY_NO)}),
    "/api/nonconformances/<int:no>/close": R({"no": Row("nonconformances", "no", missing=ONLY_NO)}),
    "/api/nonconformances/<int:no>/reopen": R({"no": Row("nonconformances", "no", missing=ONLY_NO)}),
    # ---- purchasing
    "/api/purchase-orders": R(body={"cPO": ONLY}),
    "/api/purchase-orders/<cpo>": R({"cpo": Row("purchase_orders", "po_no")}),
    "/api/purchase-orders/calc": R(),
    "/api/receptions": R(body={"NoReception": ONLY}),
    "/api/receptions/<no>": R({"no": Row("receptions", "reception_no")}),
    "/api/receptions/<no>/check": R({"no": Row("receptions", "reception_no")}),
    "/api/receptions/<no>/post": R({"no": Row("receptions", "reception_no")}),
    "/api/receptions/calc": R(),
    "/api/invoices": R(query={"size": 500}),
    "/api/invoices/<int:inv_id>": R({"inv_id": Id("ap_invoices")}),
    "/api/invoices/billable": R(query={"reception": Row("receptions", "reception_no")}, b_get=(200, 422, 404)),
    "/api/invoices/calc": R(),
    "/api/invoices/price-variances": R(),
    "/api/invoices/price-variances/export": R(),
    # ---- sales
    "/api/sales-invoices": R(body={"cCustomer": ONLY}),
    "/api/sales-invoices/<int:no>": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    "/api/sales-invoices/<int:no>/calc": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    "/api/sales-invoices/<int:no>/check": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    "/api/sales-invoices/<int:no>/credit": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    "/api/sales-invoices/<int:no>/post": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    "/api/sales-invoices/<int:no>/print": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    "/api/sales-invoices/calc": R(),
    "/api/v1/sales-invoices/<int:no>/reprice": R({"no": Row("sales_invoices", "no", missing=ONLY_NO)}),
    # ---- quotes 09A (wave W3, task A): B's quote id answers 404 (record_attachments / revisions follow their root);
    # the actions that require an Idempotency-Key answer 422 required/Idempotency-Key first (the sweep sends none)
    "/api/v1/quotes": R(body={"cCustomer": ONLY}),
    "/api/v1/quotes/calc": R(body={"cCustomer": ONLY}),
    "/api/v1/quotes/<int:quote_id>": R({"quote_id": Id("sales_quotes")}, body={"iVersion": 1}),
    "/api/v1/quotes/<int:quote_id>/accept": R(
        {"quote_id": Id("sales_quotes")},
        body={"revision": 1, "acceptedBy": "x", "evidenceNote": "x"},
        b_write=(404, 422),
    ),
    "/api/v1/quotes/<int:quote_id>/approve": R(
        {"quote_id": Id("sales_quotes")}, body={"revision": 1, "iVersion": 1}, b_write=(404, 422)
    ),
    "/api/v1/quotes/<int:quote_id>/attachments": R(
        {"quote_id": Id("sales_quotes")}, body={"filename": "x.txt", "contentBase64": "eA=="}
    ),
    "/api/v1/quotes/<int:quote_id>/decline": R(
        {"quote_id": Id("sales_quotes")}, body={"revision": 1, "reason": "x"}, b_write=(404, 422)
    ),
    "/api/v1/quotes/<int:quote_id>/events": R({"quote_id": Id("sales_quotes")}),
    "/api/v1/quotes/<int:quote_id>/reject": R(
        {"quote_id": Id("sales_quotes")}, body={"revision": 1, "reason": "x", "iVersion": 1}, b_write=(404, 422)
    ),
    "/api/v1/quotes/<int:quote_id>/reprice": R({"quote_id": Id("sales_quotes")}, body={"confirm": False}),
    "/api/v1/quotes/<int:quote_id>/revise": R(
        {"quote_id": Id("sales_quotes")}, body={"revision": 1, "iVersion": 1}, b_write=(404, 422)
    ),
    "/api/v1/quotes/<int:quote_id>/revisions": R({"quote_id": Id("sales_quotes")}),
    "/api/v1/quotes/<int:quote_id>/revisions/<int:number>/pdf": R({"quote_id": Id("sales_quotes"), "number": Lit(1)}),
    "/api/v1/quotes/<int:quote_id>/send": R(
        {"quote_id": Id("sales_quotes")}, body={"revision": 1, "iVersion": 1, "manual": True}, b_write=(404, 422)
    ),
    "/api/v1/quotes/<int:quote_id>/submit": R(
        {"quote_id": Id("sales_quotes")}, body={"revision": 1, "iVersion": 1}, b_write=(404, 422)
    ),
    "/api/v1/sales/settings": R(body={"iQuoteValidityDays": 30}),
    "/api/v1/crm/leads/<int:no>/quotes": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    # the public link: the token names its company; an unknown token answers 404 link_invalid (HTML / JSON)
    "/q/<token>": R({"token": Lit("q1_unknown")}),
    "/q/<token>/accept": R({"token": Lit("q1_unknown")}, body={"typedName": "x", "acceptTerms": True}),
    "/q/<token>/decline": R({"token": Lit("q1_unknown")}, body={"reason": "x"}),
    # ---- production
    "/api/calendars": R(body={"cCode": ONLY}),
    "/api/calendars/<path:key>": R({"key": Row("calendars", "code")}),
    "/api/calendars/<code>/availability": R({"code": Row("calendars", "code")}),
    "/api/calendar-exceptions": R(body={"cCalendar": ONLY}),
    "/api/calendar-exceptions/<path:key>": R({"key": Row("calendar_exceptions", "calendar", "date")}),
    "/api/capabilities": R(body={"cCode": ONLY}),
    "/api/capabilities/<path:key>": R({"key": Row("capabilities", "code")}),
    "/api/capabilities/<code>/resources": R({"code": Row("capabilities", "code")}),
    "/api/work-centers": R(body={"cCode": ONLY}),
    "/api/work-centers/<path:key>": R({"key": Row("work_centers", "code")}),
    "/api/work-centers/<code>/availability": R({"code": Row("work_centers", "code")}),
    "/api/resources": R(body={"cCode": ONLY}),
    "/api/resources/<path:key>": R({"key": Row("resources", "code")}),
    "/api/resources/<code>/availability": R({"code": Row("resources", "code")}),
    "/api/operations": R(body={"cCode": ONLY}),
    "/api/operations/<path:key>": R({"key": Row("operations", "code")}),
    "/api/operations/<code>/time": R({"code": Row("operations", "code")}, query={"qty": 1}),
    "/api/downtime-reasons": R(body={"cCode": ONLY}),
    "/api/downtime-reasons/<path:key>": R({"key": Row("downtime_reasons", "code")}),
    "/api/scrap-reasons": R(body={"cCode": ONLY}),
    "/api/scrap-reasons/<path:key>": R({"key": Row("scrap_reasons", "code")}),
    "/api/setup-families": R(body={"cCode": ONLY}),
    "/api/setup-families/<path:key>": R({"key": Row("setup_families", "code")}),
    "/api/setup-matrices": R(body={"cScope": "work_center", "cScopeCode": ONLY}),
    "/api/setup-matrices/<path:key>": R({"key": Row("setup_matrices", "scope", "scope_code")}),
    "/api/setup-matrices/<scope>/<code>/grid": R(
        {"scope": Lit("work_center"), "code": Row("setup_matrices", "scope_code")}
    ),
    "/api/setup-changeover": R(query={"workCenter": Row("setup_matrices", "scope_code")}, b_get=(200, 422, 404)),
    "/api/product-mfg": R(body={"cProduct": ONLY}),
    "/api/product-mfg/<path:key>": R({"key": Row("product_mfg", "product")}),
    "/api/recipes": R(body={"cProduct": ONLY}),
    "/api/recipes/<path:key>": R({"key": Row("recipes", "product", "revision")}),
    "/api/recipes/<product>/compare": R({"product": Row("recipes", "product")}),
    "/api/recipes/<product>/<revision>/<action>": R(
        {"product": Row("recipes", "product"), "revision": Row("recipes", "revision"), "action": Lit("approve")}
    ),
    "/api/recipes/<product>/<revision>/explode": R(
        {"product": Row("recipes", "product"), "revision": Row("recipes", "revision")}
    ),
    "/api/recipes/<product>/<revision>/steps/check": R(
        {"product": Row("recipes", "product"), "revision": Row("recipes", "revision")}
    ),
    "/api/production-orders": R(body={"cProduct": ONLY, "dQty": "1"}),
    "/api/production-orders/calc": R(),
    "/api/production-orders/<int:no>": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/production-orders/<int:no>/<action>": R(
        {"no": Row("production_orders", "no", missing=ONLY_NO), "action": Lit("release")}
    ),
    "/api/production-orders/<int:no>/calc": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/production-orders/<int:no>/issue": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/production-orders/<int:no>/issue/check": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/production-orders/<int:no>/report": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/v1/production-orders/<int:no>/report/reverse": R(
        {"no": Row("production_orders", "no", missing=ONLY_NO)}, body={"iMovement": 1}
    ),
    "/api/production-orders/<int:no>/return": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/production-orders/<int:no>/steps": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/production-orders/<int:no>/steps/record": R({"no": Row("production_orders", "no", missing=ONLY_NO)}),
    "/api/traceability": R(
        query={"product": Row("lot_status", "product"), "lot": Row("lot_status", "lot")}, b_get=(200, 422, 404)
    ),
    "/api/traceability/export": R(
        query={"product": Row("lot_status", "product"), "lot": Row("lot_status", "lot")}, b_get=(200, 422, 404)
    ),
    # ---- CRM and activities (wave V2): the two-tenant set has no CRM rows yet (tests/conftest.py ONLY_KEYS, task
    # S1): the keyed calls use a key no company has; tests/test_crm.py covers the rules
    "/api/v1/crm/leads": R(body={"cName": ONLY}),
    "/api/v1/crm/leads/<int:no>": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}, body={"cName": "x"}),
    "/api/v1/crm/leads/<int:no>/activities": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}, body={"cSummary": "x"}),
    "/api/v1/crm/leads/<int:no>/convert": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    "/api/v1/crm/leads/<int:no>/lose": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}, body={"cLostReason": "x"}),
    "/api/v1/crm/leads/<int:no>/messages": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}, body={"cBody": "x"}),
    "/api/v1/crm/leads/<int:no>/restore": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    "/api/v1/crm/leads/<int:no>/stage": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}, body={"cStage": "x"}),
    "/api/v1/crm/leads/<int:no>/timeline": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    "/api/v1/crm/leads/<int:no>/win": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    # CRM import, duplicates and merge (0041 §2.4, W2 task A): A has no job / pair of its own (missing ids: 404 on
    # both sides); tests/test_crm_import.py covers B's jobs, pairs and customers seen from A
    "/api/v1/imports": R(body={"kind": "customers"}),
    "/api/v1/imports/<int:job_id>": R({"job_id": Id("import_jobs")}),
    "/api/v1/imports/<int:job_id>/preview": R({"job_id": Id("import_jobs")}, body={"mapping": {}}),
    "/api/v1/imports/<int:job_id>/confirm": R({"job_id": Id("import_jobs")}),
    "/api/v1/crm/duplicates": R(query={"status": "all"}),
    "/api/v1/crm/duplicates/scan": R(),
    "/api/v1/crm/leads/<int:no>/duplicates": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    "/api/v1/crm/duplicates/<int:cand_id>/dismiss": R({"cand_id": Id("crm_duplicate_candidates")}),
    "/api/v1/customers/<code>/merge-preview": R({"code": Row("customers", "code")}, query={"others": "HOTEL-LAURIER"}),
    "/api/v1/customers/merge": R(body={"master": ONLY, "others": ["HOTEL-LAURIER"], "versions": {}}),
    "/api/v1/crm/pipeline": R(),
    "/api/v1/crm/reports/won": R(),
    "/api/v1/crm/reports/funnel": R(),
    "/api/v1/dashboard/sales": R(),
    "/api/v1/crm/contacts": R(),  # B's rows from A: tests/test_crm_contacts.py
    "/api/v1/crm/teams": R(body={"cCode": ONLY}),
    "/api/v1/crm/teams/<path:key>": R({"key": Row("crm_teams", "code")}),
    "/api/v1/crm/stages": R(body={"cCode": ONLY}),
    "/api/v1/crm/stages/<path:key>": R({"key": Row("crm_stages", "code")}),
    "/api/v1/crm/tags": R(body={"cCode": ONLY}),
    "/api/v1/crm/tags/<path:key>": R({"key": Row("crm_tags", "code")}),
    "/api/v1/crm/lost-reasons": R(body={"cCode": ONLY}),
    "/api/v1/crm/lost-reasons/<path:key>": R({"key": Row("crm_lost_reasons", "code")}),
    "/api/v1/utm/sources": R(body={"cCode": ONLY}),
    "/api/v1/utm/sources/<path:key>": R({"key": Row("utm_sources", "code")}),
    "/api/v1/utm/mediums": R(body={"cCode": ONLY}),
    "/api/v1/utm/mediums/<path:key>": R({"key": Row("utm_mediums", "code")}),
    "/api/v1/utm/campaigns": R(body={"cCode": ONLY}),
    "/api/v1/utm/campaigns/<path:key>": R({"key": Row("utm_campaigns", "code")}),
    "/api/v1/activity-types": R(body={"cCode": ONLY}),
    "/api/v1/activity-types/<path:key>": R({"key": Row("activity_types", "code")}),
    "/api/v1/activities": R(query={"user": "*"}),
    "/api/v1/activities/reminders": R(),
    "/api/v1/activities/<int:activity_id>": R({"activity_id": Id("activities")}, body={"cSummary": "x"}),
    "/api/v1/activities/<int:activity_id>/cancel": R({"activity_id": Id("activities")}),
    "/api/v1/activities/<int:activity_id>/done": R({"activity_id": Id("activities")}),
    # ---- wave W2 task B: timelines, related panels, the owner report, the saved views
    "/api/v1/crm/leads/<int:no>/history": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    "/api/v1/crm/leads/<int:no>/related": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}),
    "/api/v1/customers/<code>/timeline": R({"code": Row("customers", "code")}),
    "/api/v1/customers/<code>/summary": R({"code": Row("customers", "code")}),
    "/api/v1/crm/reports/owners": R(),
    "/api/v1/saved-views": R(query={"screen": "crm.pipeline"}, body={"screen": "crm.pipeline", "name": ONLY}),
    "/api/v1/saved-views/<int:view_id>": R({"view_id": Id("saved_views")}, body={"name": "x"}),
    # ---- end task B
    # ---- CRM assignment, scoring, web-to-lead (wave W2 task C): settings of the caller's company only; the public
    # form finds its company by its token (tests/test_crm_assignment.py: a B token never makes an A lead)
    "/api/v1/crm/settings/assignment": R(body={}),
    "/api/v1/crm/assign": R(body={}),
    "/api/v1/crm/leads/<int:no>/assign": R({"no": Row("crm_leads", "no", missing=ONLY_NO)}, body={"cSalesperson": "x"}),
    "/api/v1/crm/settings/scoring": R(body={}),
    "/api/v1/crm/scoring/recompute": R(),
    "/api/v1/crm/settings/web-form": R(body={}),
    "/api/v1/crm/settings/web-form/token": R(),
    "/api/v1/public/crm/web-leads": R(body={"token": "x"}),
    # ---- reports
    "/api/kpi/scor": R(query={"from": "2026-01-01", "to": "2026-12-31"}),
    # ---- PowerWARE feeds (SkyAI): the API key / an Agent Key
    f"{PW}/getGLaccounts.p": R(query={"COMPANY": "MA2"}),
    f"{PW}/getPODetails.p": R(query={"COMPANY": "MA2", "PO": Row("purchase_orders", "po_no")}, b_get=(200, 401, 404)),
    f"{PW}/getReceivingDetails.p": R(
        query={"COMPANY": "MA2", "NoReception": Row("receptions", "reception_no")}, b_get=(200, 401, 404)
    ),
    f"{PW}/getStats.p": R(query={"COMPANY": "MA2"}),
    f"{PW}/getSupplierTerm.p": R(query={"COMPANY": "MA2", "Supplier": Row("suppliers", "code")}, b_get=(200, 401, 404)),
    f"{PW}/getUnbilledPO.p": R(query={"COMPANY": "MA2"}),
    f"{PW}/getUnbilledReceiving.p": R(query={"COMPANY": "MA2"}),
    f"{PW}/apCreatePO.p": R(),
    f"{PW}/apInvoiceNoPO.p": R(),
    f"{PW}/apInvoiceWithPO.p": R(),
}


def _rules(app):
    """{rule: methods} of the url_map (HEAD and OPTIONS left out)."""
    out = {}
    for r in app.url_map.iter_rules():
        if r.endpoint == "static":
            continue
        out.setdefault(r.rule, set()).update(m for m in r.methods if m not in ("HEAD", "OPTIONS"))
    return out


def _cases(kind):
    """One case per rule of ROUTES and mode (single, saas) (the url_map is read in the test: the app is imported
    only once the test database exists); the xfail / skip marks of the rule."""
    cases = []
    for mode in MODES:
        for rule, how in sorted(ROUTES.items()):
            marks = []
            if how.skip:
                marks.append(pytest.mark.skip(reason=how.skip))
            reason = how.xfail_get if kind == "get" else how.xfail_write
            if reason:
                marks.append(pytest.mark.xfail(strict=True, reason=reason))
            cases.append(pytest.param(mode, rule, marks=marks, id=f"{mode}:{rule}"))
    return cases


def test_every_route_is_covered(app):
    """A new route must say in ROUTES how the sweep calls it (or why it does not)."""
    rules = _rules(app)
    missing = sorted(set(rules) - set(ROUTES))
    assert not missing, f"routes not covered by the isolation sweep (add them to ROUTES): {missing}"
    stale = sorted(set(ROUTES) - set(rules))
    assert not stale, f"ROUTES lists rules that no longer exist: {stale}"


# ---------------------------------------------------------------- what an answer may not contain


def body_text(r):
    """The text of an answer; a zip (xlsx) is read through its XML parts."""
    data = r.get_data()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = b"".join(z.read(n) for n in z.namelist())
    return data.decode("utf-8", "replace")


def assert_clean(r, forbidden, what):
    body = body_text(r)
    found = [t for t in forbidden if t.lower() in body.lower()]
    assert not found, f"{what}: answer {r.status_code} shows another tenant's data {found}: {body[:300]}"
    assert r.status_code < 500, f"{what}: {r.status_code} {body[:300]}"


def _callers(app, tenants, admin, agent_a, sub_user):
    """(name, client, texts it may not see, statuses accepted besides the expected one)."""
    return (
        ("admin of A", admin, B_TEXTS, ()),
        ("Agent Key of A", agent_a, B_TEXTS, (403,)),  # key management is for a session only
        ("sub-user A1 / X", sub_user, B_TEXTS + A2_TEXTS, (403,)),  # the administrator's screens
    )


def _send(client, method, url, body):
    if method == "GET":
        return client.get(url)
    return client.open(url, method=method, json=body)


# ---------------------------------------------------------------- SaaS mode: plans of the two accounts

MODES = ("single", "saas")
PLAN_CODES = iter(range(1, 1_000_000))


def give_plan(account_id, modules=MODULE_KEYS, limits=None, status="active"):
    """A subscription of the account straight in the database (the operator's routes are tested in test_plans.py):
    these modules, these limits (default: every limit unlimited), this status. Returns its id."""
    from decimal import Decimal

    from powererp.models import AccountSubscription, Plan, PlanPrice

    limits = {k: UNLIMITED for k in LIMITS} if limits is None else limits
    with database.session_scope() as s:
        plan = Plan(code=f"T11-{next(PLAN_CODES)}", name_en="Plan", name_fr="Forfait")
        s.add(plan)
        s.flush()
        price = PlanPrice(plan_id=plan.id, interval_unit="month", amount=Decimal("10"))
        s.add(price)
        s.flush()
        sub = AccountSubscription(
            account_id=account_id,
            plan_id=plan.id,
            plan_price_id=price.id,
            plan_code=plan.code,
            plan_name_en="Plan",
            plan_name_fr="Forfait",
            modules=list(modules),
            limits=limits,
            interval_unit="month",
            interval_count=1,
            amount=Decimal("10"),
            status=status,
        )
        s.add(sub)
        s.flush()
        return sub.id


def enter(mode, request, plans=True):
    """Switch to `mode` once the callers are signed in (in SaaS the login is by e-mail only: their sessions go on).
    plans: A and B each get every module, no limit. The companies' tiers of decision 0040 (Free) are taken away: the
    sweeps check the 0038 plans (the tiers: tests/test_capabilities.py)."""
    if mode != "saas":
        return
    from test_entitlements import legacy_only

    legacy_only()
    if plans:
        tenants = request.getfixturevalue("tenants")
        for side in (tenants.a, tenants.b):
            give_plan(side.account_id)
    request.getfixturevalue("monkeypatch").setenv("ERP_TENANCY", "saas")


# ---------------------------------------------------------------- 1. the sweep


@pytest.mark.parametrize(("mode", "rule"), _cases("get"))
def test_reads_show_nothing_of_another_tenant(app, request, mode, rule):
    how = ROUTES[rule]
    if "GET" not in _rules(app)[rule]:
        pytest.skip("no GET")  # before the fixtures below: they put the data back and log in
    tenants, admin, agent_a, sub_user = (
        request.getfixturevalue(n) for n in ("tenants", "admin", "agent_a", "sub_user")
    )
    enter(mode, request)
    for name, c, forbidden, also in _callers(app, tenants, admin, agent_a, sub_user):
        url = how.url(rule, tenants, "a")
        assert_clean(c.get(url), forbidden, f"{name} GET {url}")
        if how.keyed:  # with B's keys: not found
            url = how.url(rule, tenants, "b")
            r = c.get(url)
            assert_clean(r, forbidden, f"{name} GET {url}")
            assert (
                r.status_code in how.b_get + also
            ), f"{name} GET {url} with B's key: {r.status_code} {body_text(r)[:300]}"


@pytest.mark.parametrize(("mode", "rule"), _cases("write"))
def test_writes_change_nothing_of_another_tenant(app, request, mode, rule):
    how = ROUTES[rule]
    methods = sorted(_rules(app)[rule] - {"GET"})
    if not methods:
        pytest.skip("no write")
    tenants, admin, agent_a = (request.getfixturevalue(n) for n in ("tenants", "admin", "agent_a"))
    enter(mode, request)
    before = company_fingerprint(tenants.b.company_id, tenants.b.account_id)
    for method, (name, c, also) in [
        (m, caller) for m in methods for caller in (("admin of A", admin, ()), ("Agent Key of A", agent_a, (403,)))
    ]:
        side = "b" if how.keyed else "a"  # a rule with a key is called with B's; the others as A's own write
        url = how.url(rule, tenants, side)
        r = _send(c, method, url, how.body)
        assert_clean(r, B_TEXTS, f"{name} {method} {url}")
        if how.keyed:
            assert r.status_code in how.b_write + also, f"{name} {method} {url}: {r.status_code} {body_text(r)[:300]}"
        after = company_fingerprint(tenants.b.company_id, tenants.b.account_id)
        changed = sorted(t for t in before if before[t] != after[t])
        assert not changed, f"{name} {method} {url} changed rows of account B: {changed}"


def test_fingerprint_keys_are_unique(tenants):
    """The fingerprint of the sweep does not depend on the order of its rows. account_subscriptions has a company_id
    since migration 0052 and is also read by account: with one key for both parts, dict() kept whichever row came
    last, and the sweep failed now and then on an unchanged table (no write: the rows were the same)."""
    import conftest
    from sqlalchemy import text

    give_plan(tenants.b.account_id)
    company_fingerprint(tenants.b.company_id, tenants.b.account_id)  # builds the statement
    with database.engine.connect() as con:
        rows = con.execute(
            text(conftest._FINGERPRINT_SQL[True]), {"c": tenants.b.company_id, "a": tenants.b.account_id}
        ).all()
    keys = [t for t, _h in rows]
    assert sorted(k for k in set(keys) if keys.count(k) > 1) == []
    assert {"account_subscriptions", "account_subscriptions (account)"} <= set(keys)
    assert dict(rows) == dict(reversed(rows))  # any order of the rows gives the same fingerprint
    assert company_fingerprint(tenants.b.company_id, tenants.b.account_id) == dict(rows)


@pytest.mark.parametrize("mode", MODES)
def test_every_lookup_shows_nothing_of_another_tenant(app, request, mode, tenants, admin, agent_a, sub_user):
    from powererp.container import container_of

    enter(mode, request)
    kinds = sorted(container_of(app).get("lookups"))
    assert kinds
    for name, c, forbidden, _also in _callers(app, tenants, admin, agent_a, sub_user):
        for kind in kinds:
            assert_clean(c.get(f"/api/lookups/{kind}?all=1"), forbidden, f"{name} lookup {kind}")


def test_the_marks_are_there_for_their_own_tenant(app, tenants, admin, admin_b, agent_b):
    """The sweep is not empty: B's own callers see B's marks, A's administrator sees A2's in A2."""
    for c in (admin_b, agent_b):
        assert MARK_B in body_text(c.get("/api/products?size=500"))
        assert MARK_B in body_text(c.get("/api/suppliers?size=500"))
        r = c.get(f"/api/purchase-orders/{ONLY}")
        assert r.status_code == 200, r.get_json()
    a2 = {"X-Company": str(tenants.a2.company_id)}
    assert MARK_A2 in body_text(admin.get("/api/products?size=500", headers=a2))
    assert admin.get(f"/api/products/{ONLY}", headers=a2).status_code == 200
    assert admin.get(f"/api/products/{ONLY}").status_code == 404


def test_another_accounts_company_or_branch_in_the_headers_is_forbidden(tenants, admin, agent_a, admin_b, agent_b):
    # Company and branch ids come from separate sequences and overlap, so each id names its header.
    a_ctx = (
        ("X-Company", tenants.a.company_id),
        ("X-Branch", tenants.a.branch_id),
        ("X-Company", tenants.a2.company_id),
        ("X-Branch", tenants.a2.branch_id),
        ("X-Branch", tenants.branch_x),
        ("X-Branch", tenants.branch_y),
    )
    b_ctx = (("X-Company", tenants.b.company_id), ("X-Branch", tenants.b.branch_id))
    for c, others in ((admin, b_ctx), (agent_a, b_ctx), (admin_b, a_ctx), (agent_b, a_ctx)):
        for header, other in others:
            r = c.get("/api/products", headers={header: str(other)})
            assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"}), (header, other)


def test_the_same_codes_in_two_accounts_never_collide(tenants, admin, admin_b):
    """Both companies are MAIN with the same products; a write in one is never seen in the other."""
    code = tenants.a.row("products")["code"]
    r = admin.put(f"/api/products/{code}", json={"cDescFR": "Changé par A"})
    assert r.status_code == 200, r.get_json()
    mine = admin_b.get(f"/api/products/{code}").get_json()
    assert mine["cDescFR"] != "Changé par A" and MARK_B in mine["cDescFR"]
    assert admin_b.delete(f"/api/products/{ONLY}").status_code in (200, 204, 409)  # B's own key: B's business
    assert admin.get(f"/api/products/{code}").get_json()["cDescFR"] == "Changé par A"


def test_users_of_another_account_are_neither_listed_nor_reachable(tenants, admin):
    names = {u["username"] for u in admin.get("/api/users?size=500").get_json()["items"]}
    assert "bossb" not in names
    assert admin.get(f"/api/users/{tenants.admin_b_id}").status_code == 404


# ---------------------------------------------------------------- 2. the sub-user


def test_the_sub_user_may_use_only_its_company_and_branch(app, tenants):
    with app.test_request_context():
        allowed = tenant.allowed_for_user(tenants.sub_user_id)
    assert allowed is not None and allowed.account_id == tenants.a.account_id
    assert [c.id for c in allowed.companies] == [tenants.a.company_id]
    company = allowed.companies[0]
    assert [b.id for b in company.branches] == [tenants.branch_x] and company.all_branches is False


def test_the_sub_user_is_kept_in_its_company_and_branch(tenants, sub_user):
    r = sub_user.get("/api/products")
    assert r.status_code == 200 and MARK_A2 not in body_text(r)
    assert sub_user.get("/api/products", headers={"X-Branch": str(tenants.branch_x)}).status_code == 200
    for header, other in (
        ("X-Company", tenants.a2.company_id),  # the other company of its account
        ("X-Branch", tenants.branch_y),  # another branch of its company
        ("X-Branch", tenants.a.branch_id),  # the main branch of its company
        ("X-Branch", tenants.a2.branch_id),
        ("X-Company", tenants.b.company_id),  # another account
        ("X-Branch", tenants.b.branch_id),
    ):
        r = sub_user.get("/api/products", headers={header: str(other)})
        assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"}), (header, other)


def test_the_sub_user_works_in_its_branch_by_default(app, tenants, sub_user):
    with app.test_request_context():
        from flask import g

        g._erp_user = {"id": tenants.sub_user_id}
        t = tenant.resolve_request()
    assert (t.company_id, t.branch_id, t.branch_ids) == (tenants.a.company_id, tenants.branch_x, (tenants.branch_x,))


def test_me_lists_only_the_sub_users_company_and_branch(tenants, sub_user):
    me = sub_user.get("/api/auth/me").get_json()
    assert me["allCompanies"] is False
    assert [c["id"] for c in me["companies"]] == [tenants.a.company_id]
    assert [b["id"] for b in me["companies"][0]["branches"]] == [tenants.branch_x]
    assert (me["company"]["id"], me["branch"]["id"]) == (tenants.a.company_id, tenants.branch_x)
    text = json.dumps(me)
    assert MARK_A2 not in text and MARK_B not in text


def test_an_administrator_works_in_every_company_of_its_account_only(tenants, admin):
    a2 = {"X-Company": str(tenants.a2.company_id)}
    assert MARK_A2 in body_text(admin.get("/api/suppliers?size=500", headers=a2))
    assert MARK_A2 not in body_text(admin.get("/api/suppliers?size=500"))
    with database.unit_of_work():
        assert tenant.current().company_id == tenants.a.company_id  # the single-tenant default is still A1


# ---------------------------------------------------------------- 3. the statement auditor (conftest.py)


def test_the_auditor_flags_a_statement_without_the_company():
    from conftest import unscoped_tables
    from sqlalchemy import delete, select, update

    from powererp.models import DocSequence
    from powererp.store import store

    t = store("products").t
    assert unscoped_tables(select(t)) == {"products"}
    assert unscoped_tables(select(t).where(t.c.code == "X")) == {"products"}
    assert unscoped_tables(update(t).where(t.c.id == 1).values(status="x")) == {"products"}
    assert unscoped_tables(delete(t).where(t.c.id == 1)) == {"products"}
    assert unscoped_tables(select(DocSequence)) == {"doc_sequences"}  # an ORM statement too
    other = store("suppliers").t
    joined = select(t.c.code).join_from(t, other, t.c.code == other.c.code).where(t.c.company_id == 1)
    assert unscoped_tables(joined) == {"suppliers"}  # each table needs its own company


def test_the_auditor_accepts_a_statement_with_the_company():
    from conftest import unscoped_tables
    from sqlalchemy import and_, false, func, select, text, update

    from powererp.models import Branch, DocSequence
    from powererp.store import store

    t = store("products").t
    assert unscoped_tables(select(t).where(t.c.company_id == 1, t.c.code == "X")) == set()
    assert unscoped_tables(select(t).where(t.c.company_id.in_([1, 2]))) == set()
    assert unscoped_tables(update(t).where(t.c.company_id == 1, t.c.id == 1).values(status="x")) == set()
    assert unscoped_tables(select(DocSequence).where(DocSequence.company_id == 1)) == set()
    alias = t.alias("p2")
    assert unscoped_tables(select(alias).where(alias.c.company_id == 1)) == set()
    lines = store("products").children["lines"][0]  # a child table: reached through its scoped parent
    assert (
        unscoped_tables(select(lines).where(lines.c.parent_id.in_(select(t.c.id).where(t.c.company_id == 1)))) == set()
    )
    other = store("suppliers").t
    both = select(t.c.code).join_from(t, other, and_(t.c.company_id == other.c.company_id, t.c.code == other.c.code))
    assert unscoped_tables(both.where(t.c.company_id == 1)) == set()
    assert unscoped_tables(select(func.count()).select_from(t).where(and_(t.c.company_id == 1, false()))) == set()
    assert unscoped_tables(select(Branch)) == set()  # read across the account on purpose (§2)
    assert unscoped_tables(text("SELECT * FROM products")) == set()  # raw SQL is not read


def test_the_auditor_names_the_application_code_and_ignores_the_tests(app):
    from conftest import AUDITOR, UNSCOPED_CALLERS
    from sqlalchemy import select

    from powererp.store import lock_row, store

    t = store("products").t
    AUDITOR.found = []
    with database.unit_of_work():
        lock_row(t, t.c.code == "X")  # a test giving its own conditions to a helper: not the application's
    assert AUDITOR.found == []
    with database.unit_of_work() as s:
        s.execute(select(t))  # the test itself
    assert AUDITOR.found == []
    # a statement sent from a file of the application is named by it (compiled with such a file name here)
    root = Path(__file__).resolve().parent.parent
    code = compile(
        "with database.unit_of_work() as s:\n    s.execute(select(t))\n", str(root / "powererp" / "x.py"), "exec"
    )
    exec(code, {"database": database, "select": select, "t": t})
    found, AUDITOR.found = AUDITOR.found, []  # this test must not fail for it
    assert [(caller, tables) for caller, tables, _sql in found] == [("powererp/x.py:<module>", ["products"])]
    for caller in UNSCOPED_CALLERS:  # every exception still points to code that exists
        path, function = caller.split(":")
        assert f"def {function}(" in (root / path).read_text("utf-8"), caller


# ---------------------------------------------------------------- SaaS mode: the sweep is really in SaaS mode


def test_the_saas_sweep_runs_in_saas_mode_with_both_plans(request, tenants, admin, admin_b, agent_a, sub_user):
    enter("saas", request)
    for c in (admin, admin_b, sub_user):
        me = c.get("/api/auth/me").get_json()
        assert me["tenancy"] == "saas" and set(me["modules"]) == set(MODULE_KEYS), me
    assert agent_a.get("/api/products").status_code == 200


# ---------------------------------------------------------------- 6. the gate, rule by rule (SaaS)

# rules the gate sweep does not call: their own effect would end the callers of the sweep (logout, a revoked key)
GATE_NOT_CALLED = {"/api/auth/logout", "/api/admin/agent-keys/<int:key_id>/revoke"}


def _gate_calls(app, tenants):
    """(rule, endpoint, method, url, body, needed) of every rule of the url_map the sweep may call, with A's keys;
    needed: what modules_needed says (None: the account area)."""
    out = []
    for r in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        how = ROUTES.get(r.rule)
        if r.endpoint == "static" or how is None or how.skip or r.rule in GATE_NOT_CALLED:
            continue
        url = how.url(r.rule, tenants, "a")
        args = {name: str(p.value(tenants, "a")) for name, p in how.params.items()}
        for method in sorted(m for m in r.methods if m not in ("HEAD", "OPTIONS")):
            needed = P.modules_needed(r.endpoint, method, args)
            out.append((r.rule, r.endpoint, method, url, how.body, needed))
    return out


def _gate_callers(app, rule, endpoint, admin, agent):
    """The session (never on the PowerWARE feeds: a key or the API key there) and the Agent Key (never on the
    routes of a person or of a logged-in administrator: 401 / 403 before the gate)."""
    callers = []
    if not rule.startswith(PW):
        callers.append(("admin of A", admin))
    if endpoint not in P.SESSION_ADMIN_ENDPOINTS and endpoint not in P.PERSON_ENDPOINTS:
        if not rule.startswith("/api/platform/"):
            callers.append(("Agent Key of A", agent))
    return callers


@pytest.fixture
def gate_sweep(request, monkeypatch, tenants, admin, agent_a):
    """SaaS mode, no rate limit on the Agent Key; returns the calls of the sweep."""
    monkeypatch.setenv("ERP_AGENT_RATE_LIMIT", "0")
    enter("saas", request, plans=False)
    return _gate_calls(request.getfixturevalue("app"), tenants)


def _error(r):
    body = r.get_json(silent=True)
    return body.get("error") if isinstance(body, dict) else None


def test_no_plan_locks_every_module_route_and_leaves_the_account_area(app, gate_sweep, admin, agent_a):
    wrong, checked = [], 0
    for rule, endpoint, method, url, body, needed in gate_sweep:
        if needed is None and method != "GET":
            continue  # an account write is not called: it would change what the next calls see
        for name, c in _gate_callers(app, rule, endpoint, admin, agent_a):
            r = _send(c, method, url, body)
            checked += 1
            if needed is None:  # the account area answers with no plan
                if _error(r) in ("module_locked", "module_read_only") or r.status_code >= 500:
                    wrong.append(f"{name} {method} {url}: {r.status_code} {_error(r)} (account area)")
            elif needed == []:  # unclassified: refused
                if r.status_code != 403:
                    wrong.append(f"{name} {method} {url}: {r.status_code} (unclassified, 403 expected)")
            else:
                modules = {m for m, _a in needed}
                got = (r.status_code, _error(r), (r.get_json(silent=True) or {}).get("field"))
                if got[:2] != (403, "module_locked") or got[2] not in modules:
                    wrong.append(f"{name} {method} {url}: {got} (module_locked of {sorted(modules)} expected)")
    assert checked > 300
    assert not wrong, "\n".join(wrong)


def test_a_read_only_plan_lets_every_view_through_and_refuses_every_change(app, gate_sweep, tenants, admin, agent_a):
    give_plan(tenants.a.account_id, status="suspended")  # every module, the subscription suspended: read-only
    wrong, views, changes = [], 0, 0
    for rule, endpoint, method, url, body, needed in gate_sweep:
        if not needed:
            continue  # the account area (above) and the unclassified rules
        is_view = any(a == "view" for _m, a in needed)
        for name, c in _gate_callers(app, rule, endpoint, admin, agent_a):
            r = _send(c, method, url, body)
            if is_view:
                views += 1
                if _error(r) in ("module_locked", "module_read_only", "account_suspended") or r.status_code >= 500:
                    wrong.append(f"{name} {method} {url}: {r.status_code} {_error(r)} (a view: it goes through)")
            else:
                changes += 1
                got = (r.status_code, _error(r), (r.get_json(silent=True) or {}).get("field"))
                if got[:2] != (403, "module_read_only") or got[2] not in {m for m, _a in needed}:
                    wrong.append(f"{name} {method} {url}: {got} (module_read_only expected)")
    assert views > 100 and changes > 100, (views, changes)
    assert not wrong, "\n".join(wrong)


def test_single_mode_never_answers_a_gate_code(app, tenants, admin, agent_a, monkeypatch):
    """No plan at all and the default tenancy: the gate is off (only the operator's platform routes are gated)."""
    monkeypatch.setenv("ERP_AGENT_RATE_LIMIT", "0")
    wrong = []
    for rule, endpoint, method, url, _body, _needed in _gate_calls(app, tenants):
        if method != "GET":
            continue  # the writes run in the sweep above (single mode): here only what each view answers
        for name, c in _gate_callers(app, rule, endpoint, admin, agent_a):
            r = c.get(url)
            if _error(r) in ("module_locked", "module_read_only", "account_suspended", "policy_acceptance_required"):
                wrong.append(f"{name} GET {url}: {r.status_code} {_error(r)}")
    assert not wrong, "\n".join(wrong)


# ---------------------------------------------------------------- 7. the routes of §7 across accounts and limits (SaaS)


def _saas_mail(monkeypatch):
    """A platform SMTP sender (fake) and the links' address: the invitations of SaaS go out."""
    from test_users_saas import FakeSMTP

    from powererp import settings
    from powererp.core import mail

    FakeSMTP.sent = []
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test")
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    settings.set_setting(
        mail.PLATFORM_KEY,
        mail.PlatformMail(
            provider="smtp", host="smtp.example.test", port=587, from_address="no-reply@x.test"
        ).to_json(),
    )
    return FakeSMTP


def _company(code):
    from test_companies import NEW

    return {**NEW, "code": code, "name": f"Company {code}", "legalName": f"Company {code}"}


def _branch(code, company_id=None):
    body = {"code": code, "name": f"Branch {code}", "docPrefix": code}
    return body if company_id is None else {**body, "companyId": company_id}


def _active_users(account_id):
    from sqlalchemy import func, select

    from powererp.models import User

    with database.session_scope() as s:
        return s.scalar(
            select(func.count())
            .select_from(User)
            .where(User.account_id == account_id, User.active.is_(True), User.deleted_at.is_(None))
        )


def test_another_accounts_companies_branches_and_mail_are_not_found_in_saas(request, tenants, admin, agent_a, admin_b):
    enter("saas", request)
    b_company, b_branch = tenants.b.company_id, tenants.b.branch_id
    before = company_fingerprint(b_company, tenants.b.account_id)
    for name, c in (("admin of A", admin), ("Agent Key of A", agent_a)):
        for method, url, body in (
            ("GET", f"/api/companies/{b_company}", None),
            ("PUT", f"/api/companies/{b_company}", {"name": "x"}),
            ("GET", f"/api/companies/{b_company}/mail", None),
            ("PUT", f"/api/companies/{b_company}/mail", {"useOwn": False}),
            ("POST", f"/api/companies/{b_company}/mail/test", {"to": "x@example.com"}),
            ("GET", f"/api/branches/{b_branch}", None),
            ("PUT", f"/api/branches/{b_branch}", {"name": "x"}),
            ("DELETE", f"/api/branches/{b_branch}", None),
        ):
            r = _send(c, method, url, body)
            assert r.status_code == 404, f"{name} {method} {url}: {r.status_code} {body_text(r)[:200]}"
        assert b_company not in {co["id"] for co in c.get("/api/companies").get_json()}
        assert c.get(f"/api/branches?companyId={b_company}").get_json()["items"] == []
        assert b_branch not in {b["id"] for b in c.get("/api/branches?size=500").get_json()["items"]}
        r = c.post("/api/branches", json=_branch("ZZ", b_company))
        assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "companyId"}), name
    # the ids of B in a user's companies, the context of the session, the place of an Agent Key
    r = admin.post(
        "/api/users",
        json={
            "username": "u-b",
            "name": "x",
            "role": "USER",
            "email": "u-b@example.com",
            "allCompanies": False,
            "companies": [{"companyId": b_company, "branchIds": [b_branch]}],
        },
    )
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "companies"})
    r = admin.post("/api/auth/context", json={"companyId": b_company})
    assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"})
    r = admin.post("/api/admin/agent-keys", json={"name": "robot-b", "companyId": b_company})
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "companyId"})
    after = company_fingerprint(b_company, tenants.b.account_id)
    assert not sorted(t for t in before if before[t] != after[t])
    # B's administrator sees its own and none of A's
    assert {co["id"] for co in admin_b.get("/api/companies").get_json()} == {b_company}
    ids = {b["id"] for b in admin_b.get("/api/branches?size=500").get_json()["items"]}
    assert ids == {b_branch}
    assert admin_b.get(f"/api/companies/{tenants.a2.company_id}").status_code == 404
    assert admin_b.get(f"/api/branches/{tenants.branch_x}").status_code == 404


def test_the_sub_user_reaches_no_company_branch_or_platform_route_in_saas(request, tenants, sub_user):
    enter("saas", request)
    for method, url in (
        ("GET", "/api/companies"),
        ("GET", f"/api/companies/{tenants.a.company_id}"),
        ("GET", f"/api/companies/{tenants.a2.company_id}"),
        ("GET", f"/api/companies/{tenants.a.company_id}/mail"),
        ("GET", "/api/branches"),
        ("GET", f"/api/branches/{tenants.branch_y}"),
        ("POST", "/api/branches"),
        ("POST", "/api/companies"),
        ("GET", "/api/platform/plans"),
        ("GET", f"/api/platform/accounts/{tenants.b.account_id}"),
        ("POST", "/api/account/plan/request"),
    ):
        r = _send(sub_user, method, url, {})
        assert (r.status_code, r.get_json()) == (403, {"error": "forbidden"}), (method, url, r.get_json())
    for header, other in (("X-Company", tenants.a2.company_id), ("X-Branch", tenants.branch_y)):
        r = sub_user.get("/api/account/plan", headers={header: str(other)})
        assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"}), header
    r = sub_user.post("/api/auth/context", json={"companyId": tenants.a2.company_id})
    assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"})
    r = sub_user.post("/api/auth/context", json={"companyId": tenants.a.company_id, "branchId": tenants.branch_y})
    assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"})
    plan = sub_user.get("/api/account/plan")  # My plan: a read of every user of the account
    assert plan.status_code == 200 and MARK_B not in body_text(plan)


def test_the_platform_routes_refuse_every_account_caller_in_saas(request, tenants, admin, admin_b, agent_a, agent_b):
    enter("saas", request)
    for c in (admin, admin_b, agent_a, agent_b):
        for method, url in (
            ("GET", "/api/platform/accounts"),
            ("GET", f"/api/platform/accounts/{tenants.a.account_id}"),
            ("GET", f"/api/platform/accounts/{tenants.b.account_id}"),
            ("POST", f"/api/platform/accounts/{tenants.b.account_id}/suspend"),
            ("POST", f"/api/platform/accounts/{tenants.b.account_id}/subscriptions"),
            ("GET", "/api/platform/settings"),
        ):
            r = _send(c, method, url, {})
            assert (r.status_code, r.get_json()) == (403, {"error": "forbidden"}), (method, url)
    with database.session_scope() as s:
        from sqlalchemy import select

        from powererp.models import Account

        assert s.scalar(select(Account.status).where(Account.id == tenants.b.account_id)) == "active"


def test_me_and_my_plan_show_each_account_its_own_plan_and_figures(request, tenants, admin, admin_b, sub_user):
    enter("saas", request, plans=False)
    give_plan(tenants.a.account_id, limits={"max_companies": 5, "max_branches": 9})
    give_plan(tenants.b.account_id, modules=("master", "crm"), limits={"max_companies": 1, "max_branches": 1})
    a_plan, b_plan = admin.get("/api/account/plan").get_json(), admin_b.get("/api/account/plan").get_json()
    a_codes = [x["planCode"] for x in a_plan["subscriptions"]]
    b_codes = [x["planCode"] for x in b_plan["subscriptions"]]
    assert len(a_codes) == 1 and len(b_codes) == 1 and set(a_codes).isdisjoint(b_codes)
    assert set(b_plan["modules"]) == {"master", "crm"} and set(a_plan["modules"]) == set(MODULE_KEYS)
    assert sub_user.get("/api/account/plan").get_json()["subscriptions"] == a_plan["subscriptions"]
    a_me, b_me = admin.get("/api/auth/me").get_json(), admin_b.get("/api/auth/me").get_json()
    assert a_me["account"]["id"] == tenants.a.account_id and b_me["account"]["id"] == tenants.b.account_id
    assert a_me["limits"]["max_companies"] == {"limit": 5, "used": 2}  # A1 and A2
    assert a_me["limits"]["max_branches"] == {"limit": 9, "used": 4}  # MAIN, X, Y and A2's MAIN
    assert b_me["limits"]["max_companies"] == {"limit": 1, "used": 1}
    assert b_me["limits"]["max_branches"] == {"limit": 1, "used": 1}
    assert b_me["limits"]["max_users"]["used"] == 1 and a_me["limits"]["max_users"]["used"] >= 2
    assert MARK_B not in json.dumps(a_me) + json.dumps(a_plan)
    assert MARK_A2 not in json.dumps(b_me) + json.dumps(b_plan)


def test_companies_and_branches_limits_count_each_account_only(request, tenants, admin, admin_b):
    enter("saas", request, plans=False)
    give_plan(tenants.a.account_id, limits={"max_companies": 2, "max_branches": 4})
    give_plan(tenants.b.account_id, limits={"max_companies": 2, "max_branches": 3})
    # A is at its limits
    r = admin.post("/api/companies", json=_company("A3"))
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_companies", "detail": {"limit": 2, "used": 2}}
    r = admin.post("/api/branches", json=_branch("Z1"))
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_branches", "detail": {"limit": 4, "used": 4}}
    # B is not refused for A's rows: one branch, then one company (with its main branch)
    assert admin_b.post("/api/branches", json=_branch("B2")).status_code == 201
    r = admin_b.post("/api/companies", json=_company("B3"))
    assert r.status_code == 201, r.get_json()
    r = admin_b.post("/api/companies", json=_company("B4"))
    assert r.get_json() == {"error": "limit_reached", "field": "max_companies", "detail": {"limit": 2, "used": 2}}
    r = admin_b.post("/api/branches", json=_branch("B5"))
    assert r.get_json() == {"error": "limit_reached", "field": "max_branches", "detail": {"limit": 3, "used": 3}}
    # and A is still where it was
    me = admin.get("/api/auth/me").get_json()
    assert me["limits"]["max_companies"]["used"] == 2 and me["limits"]["max_branches"]["used"] == 4


def test_sub_users_count_in_max_users_of_their_account_only(request, monkeypatch, tenants, admin, admin_b):
    smtp = _saas_mail(monkeypatch)
    enter("saas", request, plans=False)
    used_a = _active_users(tenants.a.account_id)
    give_plan(tenants.a.account_id, limits={"max_users": used_a})
    give_plan(tenants.b.account_id, limits={"max_users": 2})
    invite = {"name": "New", "role": "USER", "allCompanies": True}
    r = admin.post("/api/users", json={**invite, "username": "new-a", "email": "new-a@example.com"})
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_users", "detail": {"limit": used_a, "used": used_a}}
    assert smtp.sent == []
    # the sub-user is one of them: switched off, its place is free
    r = admin.put(f"/api/users/{tenants.sub_user_id}", json={"active": False})
    assert r.status_code == 200, r.get_json()
    r = admin.post("/api/users", json={**invite, "username": "new-a", "email": "new-a@example.com"})
    assert r.status_code == 201, r.get_json()
    # B has its own count: one user (its administrator), so one invitation goes, the next is refused
    b_invite = {**invite, "role": ONLY}
    r = admin_b.post("/api/users", json={**b_invite, "username": "new-b", "email": "new-b@example.com"})
    assert r.status_code == 201, r.get_json()
    r = admin_b.post("/api/users", json={**b_invite, "username": "new-b2", "email": "new-b2@example.com"})
    assert r.get_json() == {"error": "limit_reached", "field": "max_users", "detail": {"limit": 2, "used": 2}}


def test_agent_keys_limit_counts_each_account_only(request, tenants, admin, admin_b):
    enter("saas", request, plans=False)
    give_plan(tenants.a.account_id, limits={"max_agent_keys": 1})  # A has key_a
    give_plan(tenants.b.account_id, limits={"max_agent_keys": 2})  # B has key_b
    r = admin.post("/api/admin/agent-keys", json={"name": "robot-2"})
    assert r.get_json() == {"error": "limit_reached", "field": "max_agent_keys", "detail": {"limit": 1, "used": 1}}
    assert admin_b.post("/api/admin/agent-keys", json={"name": "robot-2"}).status_code == 201


def test_another_accounts_plan_request_and_subscription_are_never_touched(request, tenants, admin, admin_b):
    """My plan's request is the caller's account's: B's subscriptions and events stay as they were."""
    enter("saas", request)
    before = company_fingerprint(tenants.b.company_id, tenants.b.account_id)
    r = admin.post("/api/account/plan/request", json={"planCode": "NOPE", "priceId": 1})
    assert r.status_code in (422, 404, 409), r.get_json()
    after = company_fingerprint(tenants.b.company_id, tenants.b.account_id)
    assert not sorted(t for t in before if before[t] != after[t])


def test_the_operator_changes_only_the_account_it_names(request, tenants, admin, admin_b):
    """The operator (A's administrator made operator) subscribes and suspends B: A's plans and status stay."""
    from test_plans import make_operator, plan_body

    make_operator()
    enter("saas", request, plans=False)
    r = admin.post("/api/platform/plans", json=plan_body(code="CRMB", modules=("master", "crm")))
    assert r.status_code == 201, r.get_json()
    price = r.get_json()["prices"][0]["id"]
    r = admin.post(
        f"/api/platform/accounts/{tenants.b.account_id}/subscriptions", json={"planCode": "CRMB", "priceId": price}
    )
    assert r.status_code == 201, r.get_json()
    assert set(admin_b.get("/api/auth/me").get_json()["modules"]) == {"master", "crm"}
    assert admin.get("/api/auth/me").get_json()["modules"] == []  # A has no plan
    assert admin.post(f"/api/platform/accounts/{tenants.b.account_id}/suspend").status_code == 200
    r = admin_b.post("/api/products", json={"cCode": "B-NEW"})
    assert (r.status_code, r.get_json()) == (403, {"error": "account_suspended"})
    assert admin_b.get("/api/products").status_code == 200  # a suspended account reads
    assert admin.get("/api/auth/me").get_json()["account"]["status"] == "active"
    r = admin.post("/api/products", json={"cCode": "A-NEW"})  # A: no plan, not suspended
    assert (r.status_code, r.get_json()) == (403, {"error": "module_locked", "field": "master"})
    detail = admin.get(f"/api/platform/accounts/{tenants.b.account_id}").get_json()
    assert detail["id"] == tenants.b.account_id and detail["status"] == "suspended"
    assert [x["planCode"] for x in detail["subscriptions"]] == ["CRMB"]


# ---------------------------------------------------------------- 9. the acceptances stay (FK restrict)


def test_an_acceptance_keeps_its_user_and_its_policy_version(tenants):
    from sqlalchemy import delete
    from sqlalchemy.exc import IntegrityError

    from powererp.models import PolicyAcceptance, PolicyVersion, User

    with database.session_scope() as s:
        v = PolicyVersion(policy="terms", version=90, locale="fr", content="<p>x</p>", status="published")
        s.add(v)
        s.flush()
        s.add(
            PolicyAcceptance(
                user_id=tenants.admin_b_id,
                account_id=tenants.b.account_id,
                policy="terms",
                version=90,
                locale="fr",
                source="app",
            )
        )
    for stmt in (
        delete(PolicyVersion).where(PolicyVersion.policy == "terms", PolicyVersion.version == 90),
        delete(User).where(User.id == tenants.admin_b_id),
    ):
        with pytest.raises(IntegrityError):
            with database.session_scope() as s:
                s.execute(stmt)
    with database.session_scope() as s:
        from sqlalchemy import func, select

        assert s.scalar(select(func.count()).select_from(PolicyAcceptance)) == 1
