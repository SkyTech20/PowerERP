"""Sales module (B2B, Quebec first), built step by step: V1 customers and company profile, V2 price lists and
discounts, V3 invoices (draft), V4 posting (the stock goes out), V5 printing FR / EN, V6 credit notes.

V1: /api/customers (ship-to addresses and contacts as child lists), lookups customers and customer_terms;
    customers v2 (docs/decisions/0041 section 2.2): GET /api/v1/customers/duplicates?email=&name=&exclude= (the
    possible duplicates, a warning), GET /api/v1/customers/next-code (the preview of the automatic code);
    GET /api/v1/crm/contacts?q=&customer=&page=&size=&sort= (the screen crm.contacts, read only, decision 0046 D3);
    GET /api/company (the header of the invoices, with the GST / QST numbers of the tax codes),
    PUT /api/admin/company (administrators).
    GET /api/company/logo (the logo as a PNG, 404 without one), PUT /api/admin/company/logo ({"cLogo": data URL};
    the image is made a PNG fitting in 600 x 240), DELETE /api/admin/company/logo (administrators).
V2: /api/price-lists (prices by product, unit and quantity as lines; discounts by category), lookup price_lists;
    lookup sellable_products; GET /api/pricing?customer=&product=&qty=&uom=&date=: the price, the discount and the rule that gave them.
Price resolver v2 (decision 0041 §3, P2): customer lists and tier lists (lookups price_lists / tier_lists), dated
    lines, currency; GET /api/v1/pricing/resolve?customer=&item=&qty=&uom=&date=&currency= (the contract's answer:
    price, discountPct, source, rule); POST /api/v1/sales-invoices/<no>/reprice (draft only: preview, then confirm with
    iVersion). The resolver is container.get("pricing") (quotes and orders call price() / reprice()).
V3: /api/sales-invoices (drafts: GET/POST, GET/PUT/DELETE /<no>; a posted one is 409),
    POST /api/sales-invoices/calc (and /<no>/calc): the draft calculated without saving it (prices, taxes, totals).
V4: POST /api/sales-invoices/<no>/check (what posting would do: problems, stock taken), POST /<no>/post.
V5: GET /api/sales-invoices/<no>/print?lang=fr|en: the invoice to print (HTML), in its language by default;
    &format=pdf: the same invoice as a PDF (powererp/core/pdf.py, decision 0041 §4.6; 503 pdf_unavailable without
    WeasyPrint).
V6: credit notes: sales invoices of cType "credit"; POST /api/sales-invoices/<no>/credit makes one from a posted
    invoice (every line still creditable); then saved, checked, posted and printed like an invoice.
Quotes 09A (decision 0041 §4, wave W3): /api/v1/quotes and the public buyer link /q/<token> (quotes_api.py; the
    rules in quotes.py, the tables in quotes_repository.py).
Sales v2 W0 (decision 0041 §7, §11): /api/v1/currencies and /api/v1/payment-terms (money.py); the invoices round the
    tax of each line (calc.py), carry cCurrency, dDueDate (set when posted) and iVersion: GET / PUT of a draft answer
    its ETag, and PUT, DELETE and POST .../post take If-Match (or iVersion in the body): 409 stale_version.

Sales never changes the stock directly: the invoices will post movements through the stock service of the
container (c.get("stock").add(...) with cDocType "SO"), so every stock rule applies to them.
"""

from __future__ import annotations

from datetime import date

from flask import Blueprint, Flask, Response, jsonify, render_template, request

from powererp import config
from powererp import schemas as S
from powererp.container import Container
from powererp.core import capabilities, pdf, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.http import if_match, json_payload, query_args, versioned
from powererp.core.idempotency import idempotent
from powererp.core.record_scope import current_record_scope
from powererp.core.security import current_username
from powererp.core.values import filter_day, text
from powererp.modules.common.crud import register_crud_routes
from powererp.modules.common.registry import label_lookup
from powererp.store import ci, store

from . import printing, quotes_api
from .company import CompanyProfileService
from .customers import CustomerService
from .customers_repository import CustomerStore
from .invoices import CREDIT_PREFIX, CREDIT_SEQUENCE, DRAFT_SEQUENCE, INVOICE_SEQUENCE, SalesInvoiceService
from .money import CurrencyService, PaymentTermService, standard_currencies, standard_terms
from .pricing import FEATURE as PRICING_FEATURE
from .pricing import PriceListService, PriceResolver
from .repository import InvoiceRepository

SEARCH = ("cCode", "cName", "cLegalName", "cCity", "cEmail")
DESC_FR, DESC_EN = ("cDescFR",), ("cDescEN", "cDescFR")


def register(app: Flask, c: Container, seed: dict) -> None:
    bp = Blueprint("sales", __name__, template_folder="templates")
    products, categories, converter = c.get("products"), c.get("categories"), c.get("unit_converter")
    plist_refs = {
        "products": products.find,
        "categories": categories.find,
        "converter": converter,
        "company_currency": lambda: c.get("company_profile").get().get("cCurrency") or "CAD",
    }
    price_lists = c.register("price_lists", PriceListService(store("price_lists"), plist_refs, c.get("references")))

    def company_profile_row() -> dict:
        return c.get("company_profile").get()

    def code_format() -> tuple[str, int]:
        p = company_profile_row()
        return (p.get("cCustomerPrefix") or S.CUSTOMER_PREFIX), int(p.get("iCustomerDigits") or S.CUSTOMER_DIGITS)

    refs = {
        "tax_groups": c.get("tax_groups").find,
        "warehouses": c.get("warehouses").find,
        "price_lists": price_lists.find,
        # customers v2 (docs/decisions/0041 section 2.2); the CRM teams give the "team" scope when they exist
        "record_scope": lambda: current_record_scope(c.get("crm_teams").teams_of if "crm_teams" in c else None),
        "company_currency": lambda: company_profile_row().get("cCurrency") or "CAD",
        "currency_in_use": lambda code: c.get("sales_invoices").repo.uses("cCustomer", code),
        "numbering": c.get("numbering"),
        "code_format": code_format,
    }
    customer_store = CustomerStore(refs["company_currency"])
    if "usage" in c:  # the plan's limit of active contacts (decision 0040 §6; the seed's scratch app has no usage)
        refs["contacts_limit"] = lambda adding: c.get("usage").check_limit(tenant.company_id(), "contacts", adding)
        refs["contacts_lock"] = lambda: c.get("usage").lock_limit(tenant.company_id(), "contacts")
        c.get("usage").register_counter("contacts", customer_store.active_contacts)
    customers = c.register("customers", CustomerService(customer_store, refs, c.get("references")))
    price_lists.customers_of = customers.using_price_list
    price_lists.tier_customers_of = customers.using_tier_list

    def pricing_advanced() -> bool:
        """Customer / tier lists and dated lines (sales.pricing_advanced, Team and up; a plan in read mode: the base
        price for new drafts, decision 0041 §12.1). Single tenant: always."""
        return not config.is_saas() or capabilities.allows(tenant.company_id(), PRICING_FEATURE)

    pricing = c.register(
        "pricing",
        PriceResolver(price_lists, customers, products, categories, converter, company_profile_row, pricing_advanced),
    )
    register_crud_routes(bp, "customers", "customers", customers, SEARCH)

    @bp.route("/api/v1/customers/duplicates")
    def customer_duplicates():
        a = request.args
        return jsonify(customers.duplicates(a.get("email", ""), a.get("name", ""), a.get("exclude", "")))

    @bp.route("/api/v1/customers/next-code")
    def customer_next_code():
        return jsonify({"cCode": customers.next_code()})

    @bp.route("/api/v1/crm/contacts")
    def crm_contacts():
        return jsonify(customers.contacts(query_args()))

    register_crud_routes(bp, "price-lists", "price_lists", price_lists, ("cCode", "cDescFR", "cDescEN"))

    @bp.route("/api/pricing")
    def price_of():
        a = request.args
        if a.get("date"):
            try:
                date.fromisoformat(a["date"][:10])
            except ValueError:
                raise AppError("invalid_date", "date") from None
        return jsonify(
            pricing.price(
                a.get("customer", ""), a.get("product", ""), a.get("qty", ""), a.get("uom", ""), a.get("date") or None
            )
        )

    @bp.route("/api/v1/pricing/resolve")
    def pricing_resolve():
        """The price of a line for a document (decision 0041 §3 and §13): customer, item, qty, uom, date, currency."""
        a = request.args
        day = filter_day(a.get("date"), "date")
        currency = text(a.get("currency")).upper()
        if currency and (len(currency) != 3 or not currency.isalpha()):
            raise AppError("invalid_value", "currency")
        p = pricing.price(a.get("customer", ""), a.get("item", ""), a.get("qty", ""), a.get("uom", ""), day, currency)
        return jsonify(
            {
                "price": p["dPrice"],
                "discountPct": p["dDiscountPct"],
                "netPrice": p["dNetPrice"],
                "source": p["cPriceSource"],
                "rule": p["cPriceRule"],
                "priceList": p["cPriceList"],
                "customer": p["cCustomer"],
                "item": p["cProduct"],
                "qty": p["dQty"],
                "uom": p["cUOM"],
                "date": p["dDate"],
                "currency": p["cCurrency"],
                "listPrice": p["dListPrice"],
                "discountSource": p["cDiscountSource"],
                "belowMinPrice": p["lBelowMinPrice"],
                "noPrice": p["lNoPrice"],
                "warnings": p["warnings"],
            }
        )

    company = c.register(
        "company_profile", CompanyProfileService(store("company_profile"), c.get("tax_codes").list, price_lists.find)
    )
    c.get("references").register(
        "price_list", lambda code: text(company.get().get("cDefaultTierList")).upper() == text(code).upper()
    )
    _register_money(bp, c, customers)

    @bp.route("/api/company")
    def company_profile():
        return jsonify(company.view())

    @bp.route("/api/admin/company", methods=["PUT"])
    def company_save():
        company.save(json_payload(), if_match())
        return jsonify(company.view())

    @bp.route("/api/company/logo")
    def company_logo():
        png = company.logo_png()
        if png is None:
            raise NotFound()
        return Response(png, mimetype="image/png", headers={"Cache-Control": "no-cache"})

    @bp.route("/api/admin/company/logo", methods=["PUT", "DELETE"])
    def company_logo_save():
        if request.method == "DELETE":
            company.remove_logo(if_match())
        else:
            company.set_logo(str(json_payload().get("cLogo") or ""), if_match())
        return jsonify(company.view())

    _register_invoices(bp, c, customers, pricing, seed.get("sales_invoices", []))
    quotes_api.register(bp, c)  # quotes 09A (decision 0041 §4, wave W3): quotes_api.py, quotes.py

    lookups = c.get("lookups")
    lookups.register("customers", customers.lookup)  # the caller's record scope
    lookups.register("customer_terms", customers.terms_lookup)
    # the company's payment terms in the user's language (the quote editor's select, wave 8 B-11)
    lookups.register(
        "payment_terms", label_lookup(c.get("payment_terms"), DESC_FR, DESC_EN, keep=lambda r: r.get("lActive", True))
    )
    lookups.register("customer_addresses", lambda args: customers.addresses_lookup(args.get("customer", "")))
    lookups.register(
        "sellable_products",
        label_lookup(products, DESC_FR, DESC_EN, keep=lambda r: r.get("lSellable") and r.get("cStatus") == "active"),
    )
    # a customer's own list (kind customer) and its tiers (kind tier), decision 0041 §3
    lookups.register(
        "price_lists",
        label_lookup(price_lists, DESC_FR, DESC_EN, keep=lambda r: r.get("lActive") and r.get("cKind") != "tier"),
    )
    lookups.register(
        "tier_lists",
        label_lookup(price_lists, DESC_FR, DESC_EN, keep=lambda r: r.get("lActive") and r.get("cKind") == "tier"),
    )
    lifecycle = c.get("lifecycle")
    lifecycle.add(company.repo, "company_profile", seed.get("company_profile", []))
    lifecycle.add(price_lists.repo, "price_lists", seed.get("price_lists", []))
    lifecycle.add(customers.repo, "customers", seed.get("customers", []))
    app.register_blueprint(bp)


def _register_money(bp: Blueprint, c: Container, customers: CustomerService) -> None:
    """The currencies and payment terms (decision 0041 §7): new routes, so under /api/v1 only (§11.1)."""
    references = c.get("references")
    currencies = c.register("currencies", CurrencyService(store("currencies"), references))
    terms = c.register("payment_terms", PaymentTermService(store("payment_terms"), references))
    register_crud_routes(bp, "v1/currencies", "currencies", currencies, ("cCode", "cDescFR", "cDescEN"))
    register_crud_routes(bp, "v1/payment-terms", "payment_terms", terms, ("cCode", "cDescFR", "cDescEN"))
    references.register(
        "payment_term", lambda code: customers.repo.exists(lambda col: [ci(col["cTermCode"]) == text(code).lower()])
    )
    lifecycle = c.get("lifecycle")
    lifecycle.add(currencies.repo, "currencies", standard_currencies(), clear_to=standard_currencies)
    lifecycle.add(terms.repo, "payment_terms", standard_terms(), clear_to=standard_terms)


INVOICE_SEARCH = ("iNo", "cInvoiceNo", "cOrigInvoice", "cCustomer", "cCustomerName", "cCustomerPO", "dDate")


def _register_invoices(
    bp: Blueprint, c: Container, customers: CustomerService, pricing: PriceResolver, demo: list[dict]
) -> None:
    refs = {
        "customers": customers,
        "products": c.get("products"),
        "warehouses": c.get("warehouses"),
        "tax_groups": c.get("tax_groups"),
        "pricing": pricing,
        "tax_calculator": c.get("tax_calculator"),
        "stock": c.get("stock"),
        "unit_factor": c.get("unit_converter").factor,
        "held_lots": lambda: c.get("lot_status").held() if "lot_status" in c else set(),  # quality: lots not released
        "invoice_start": lambda: c.get("company_profile").get().get("iInvoiceStart") or 0,
        # the snapshot of a posted invoice (what it printed, docs/decisions/0017)
        "company": lambda: c.get("company_profile").view(),
        "tax_codes": lambda: c.get("tax_codes").list(),
        # the accounting of the lines (docs/decisions/0026): the empty ones from the product, then checked
        "fill_accounts": c.get("line_accounts").fill if "line_accounts" in c else None,
        "check_lines": c.get("accounting_check").lines if "accounting_check" in c else None,
        # the money of the documents (decision 0041 §7): decimals of a currency, the company's, the due dates
        "currency_decimals": c.get("currencies").decimals,
        "company_currency": lambda: c.get("company_profile").get().get("cCurrency") or "CAD",
        "payment_terms": c.get("payment_terms"),
        # the plan's meter of issued invoices (decision 0040 §6): one unit at the post, in its transaction
        "usage": (
            (lambda meter, request_id, **kw: c.get("usage").consume(tenant.company_id(), meter, request_id, **kw))
            if "usage" in c
            else None
        ),
    }
    numbering = c.get("numbering")
    invoices = c.register(
        "sales_invoices",
        SalesInvoiceService(InvoiceRepository(), refs, numbering, current_username, c.get("references")),
    )

    # The stock card links a sales movement (its document number is the invoice / credit note number) to its invoice
    c.get("stock").document_ids["SO"] = invoices.repo.document_ids
    references = c.get("references")
    references.register("currency", lambda code: invoices.repo.uses("cCurrency", code))
    references.register("payment_term", lambda code: invoices.repo.uses("cTermCode", code))

    @idempotent  # a retry with the same Idempotency-Key answers the same draft (decision 0042)
    def create_invoice():
        return jsonify(invoices.for_screen(invoices.create(json_payload()))), 201

    @bp.route("/api/sales-invoices", methods=["GET", "POST"])
    def sales_invoices():
        if request.method == "GET":
            return jsonify(invoices.page(request.args, INVOICE_SEARCH))
        return create_invoice()

    @bp.route("/api/sales-invoices/<int:no>", methods=["GET", "PUT", "DELETE"])
    def sales_invoice(no):
        inv = invoices.get(no)
        if request.method == "GET":
            return versioned(invoices.for_screen(inv))
        if request.method == "DELETE":
            invoices.delete(no, if_match())
            return jsonify({"ok": True})
        return versioned(invoices.for_screen(invoices.update(no, json_payload(), if_match())))

    @bp.route("/api/sales-invoices/calc", methods=["POST"])
    @bp.route("/api/sales-invoices/<int:no>/calc", methods=["POST"])
    def sales_invoice_calc(no=None):
        return jsonify(invoices.for_screen(invoices.preview(json_payload(), no)))

    @bp.route("/api/sales-invoices/<int:no>/credit", methods=["POST"])
    @idempotent  # a retry with the same Idempotency-Key answers the same draft (decision 0042)
    def sales_invoice_credit(no):
        return jsonify(invoices.for_screen(invoices.credit_from(no))), 201

    @bp.route("/api/v1/sales-invoices/<int:no>/reprice", methods=["POST"])
    def sales_invoice_reprice(no):
        """Decision 0041 §3: a draft priced again; {"confirm": false} the preview, {"confirm": true, "iVersion": n}."""
        return jsonify(invoices.reprice(no, json_payload(), if_match()))

    @bp.route("/api/sales-invoices/<int:no>/print")
    def sales_invoice_print(no):
        inv = invoices.get(no)
        company, customer, ship_to, codes = invoices.print_sources(inv)  # a posted one: what it printed then
        lang = (request.args.get("lang") or inv.get("cLang") or "fr").lower()
        money = invoices.print_money(inv)
        money["currency_name"] = c.get("currencies").name(money["currency"], lang)
        ctx = printing.context(inv, company, customer, ship_to, codes, lang, **money)
        ctx["logo"] = c.get("company_profile").logo_url()
        fmt = (request.args.get("format") or "html").strip().lower()
        if fmt == "pdf":  # decision 0041 §4.6: the shared print templates, rendered by the PDF renderer (not stored)
            doc = printing.pdf_context(inv, ctx)
            body = pdf.get_renderer().render(doc["doc"]["kind"], doc, ctx["lang"])
            name = pdf.file_name(doc["doc"]["kind"], ctx["number"])
            return Response(
                body,
                mimetype="application/pdf",
                headers={"Content-Disposition": f'inline; filename="{name}.pdf"', "Cache-Control": "no-store"},
            )
        if fmt != "html":
            raise AppError("invalid_choice", "format", detail="html, pdf")
        return render_template("sales_invoice.html", **ctx)

    @bp.route("/api/sales-invoices/<int:no>/check", methods=["POST"])
    def sales_invoice_check(no):
        return jsonify(invoices.check(no))

    @bp.route("/api/sales-invoices/<int:no>/post", methods=["POST"])
    def sales_invoice_post(no):
        return versioned(invoices.post(no, if_match()))

    c.get("sales_dashboard").register("sales", "sales.invoices", invoices.monthly_sales)
    c.get("sales_dashboard").currency = invoices.company_currency
    lifecycle = c.get("lifecycle")
    lifecycle.add(invoices.repo, "sales_invoices", demo)

    def renumber(data: dict) -> None:
        """The drafts go on from the last number loaded."""
        if "sales_invoices" in data:
            last = max((int(i.get("iNo") or 0) for i in data["sales_invoices"]), default=0)
            numbering.set_next(DRAFT_SEQUENCE, last + 1)
            posted = [int(i["cInvoiceNo"]) for i in data["sales_invoices"] if str(i.get("cInvoiceNo", "")).isdigit()]
            numbering.set_next(INVOICE_SEQUENCE, max(posted, default=0) + 1)
            credits = [
                int(n[len(CREDIT_PREFIX) :])
                for n in (str(i.get("cInvoiceNo", "")) for i in data["sales_invoices"])
                if n.startswith(CREDIT_PREFIX) and n[len(CREDIT_PREFIX) :].isdigit()
            ]
            numbering.set_next(CREDIT_SEQUENCE, max(credits, default=0) + 1)

    lifecycle.after_load(renumber)
