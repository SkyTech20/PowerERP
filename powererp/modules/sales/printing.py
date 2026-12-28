"""Printing the sales invoices (V5): one HTML page in the invoice's language (FR or EN), printed or saved as PDF
by the browser.

What is printed:
- the company (profile, V1): name, address, NEQ, and the GST / HST and QST registration numbers of the active tax
  codes (an invoice with taxes must show them in Quebec);
- the customer: billing address, ship-to address, customer PO, payment terms and due date (terms "n30" = 30 days
  after the invoice date);
- the lines: product, description, quantity, unit, price, discount, net price, amount, and under each line the lots /
  serial numbers that went out of the stock (a posted invoice);
- the totals: subtotal, each tax (code, rate, registration number), total; the note of the company in the language.
A draft prints as such ("DRAFT", its draft number), never with an invoice number. A credit note (V6) prints with
its own title and number and the number of the invoice it credits; its amounts are what is credited.
The same invoice as a PDF (?format=pdf, decision 0041 §4.6): pdf_context() turns this context into the context of
the shared print templates (powererp/templates/print/invoice.html, credit.html) rendered by powererp/core/pdf.py.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from powererp.core import pdf
from powererp.core.values import number, unit_cost

from . import calc

Row = dict[str, Any]

TEXTS: dict[str, dict[str, str]] = {
    "fr": {
        "invoice": "Facture",
        "credit": "Note de crédit",
        "credits": "Facture créditée",
        "creditNo": "No de note de crédit",
        "draft": "BROUILLON",
        "draftNo": "Brouillon no",
        "invoiceNo": "No de facture",
        "date": "Date",
        "due": "Échéance",
        "terms": "Conditions",
        "customerPO": "Votre bon de commande",
        "customer": "Client",
        "billTo": "Facturer à",
        "shipTo": "Livrer à",
        "product": "Produit",
        "description": "Description",
        "qty": "Qté",
        "unit": "Unité",
        "price": "Prix",
        "discount": "Esc. %",
        "net": "Prix net",
        "amount": "Montant",
        "subTotal": "Sous-total",
        "discountTotal": "Escomptes accordés",
        "total": "Total",
        "lot": "Lot",
        "serial": "No de série",
        "expiry": "exp.",
        "neq": "NEQ",
        "exempt": "No d'exemption",
        "page": "Imprimer",
        "currencyCAD": "Montants en dollars canadiens (CAD).",
        "currency": "Montants en {currency}.",
    },
    "en": {
        "invoice": "Invoice",
        "credit": "Credit note",
        "credits": "Invoice credited",
        "creditNo": "Credit note no.",
        "draft": "DRAFT",
        "draftNo": "Draft no.",
        "invoiceNo": "Invoice no.",
        "date": "Date",
        "due": "Due date",
        "terms": "Terms",
        "customerPO": "Your PO",
        "customer": "Customer",
        "billTo": "Bill to",
        "shipTo": "Ship to",
        "product": "Product",
        "description": "Description",
        "qty": "Qty",
        "unit": "Unit",
        "price": "Price",
        "discount": "Disc. %",
        "net": "Net price",
        "amount": "Amount",
        "subTotal": "Subtotal",
        "discountTotal": "Discounts given",
        "total": "Total",
        "lot": "Lot",
        "serial": "Serial no.",
        "expiry": "exp.",
        "neq": "NEQ",
        "exempt": "Exemption no.",
        "page": "Print",
        "currencyCAD": "Amounts in Canadian dollars (CAD).",
        "currency": "Amounts in {currency}.",
    },
}


def money(v: Any, lang: str, currency: str = "CAD", places: int = 2) -> str:
    """1234.5 -> "1 234,50 $" (fr) / "$1,234.50" (en), "1 234,50 $ US" / "US$1,234.50" in USD: as the PDF, rounded
    half up (docs/decisions/0004), with no-break spaces."""
    return pdf.format_money(v, lang, currency, places).replace(" ", "\u00a0")


def currency_note(currency: str, name: str, lang: str) -> str:
    """The currency of the document in words: "Amounts in USD (US dollar)."."""
    if currency == "CAD":
        return TEXTS[lang]["currencyCAD"]
    return TEXTS[lang]["currency"].format(currency=f"{currency} ({name})" if name else currency)


def decimal(v: Any, lang: str, places: int | None = None) -> str:
    """A quantity, a price or a rate as typed (trailing zeros dropped unless `places`), with the decimal comma in fr."""
    n = number(v)
    s = f"{n:,.{places}f}" if places is not None else f"{n:,.6f}".rstrip("0").rstrip(".")
    if lang == "fr":
        return s.replace(",", " ").replace(".", ",")
    return s


def price(v: Any, lang: str) -> str:
    """A unit price as it was calculated: 2 to 4 decimals (unit_cost: "1.2346", "2.00"), the decimal comma in fr."""
    s = unit_cost(v)
    whole, _, decimals = s.partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = f"{int(whole.lstrip('-') or 0):,}"
    s = f"{sign}{whole}.{decimals}"
    if lang == "fr":
        return s.replace(",", " ").replace(".", ",")
    return s


def due_date(term_code: str, day: str) -> str:
    """Terms "n30" (net 30 days) -> the invoice date + 30 days; "" when the terms say no number of days."""
    m = re.fullmatch(r"n(?:et)?\s*(\d+)", (term_code or "").strip().lower())
    if not m or not day:
        return ""
    try:
        return (date.fromisoformat(day[:10]) + timedelta(days=int(m.group(1)))).isoformat()
    except ValueError:
        return ""


def address_lines(a: Row | None) -> list[str]:
    if not a:
        return []
    city = " ".join(x for x in (a.get("cCity", ""), a.get("cProvince", ""), a.get("cZipCode", "")) if x)
    country = a.get("cCountry", "")
    lines = [a.get("cAddress1", ""), a.get("cAddress2", ""), city, "" if country in ("", "CA") else country]
    return [x for x in lines if x]


def context(
    inv: Row,
    company: Row,
    customer: Row | None,
    ship_to: Row | None,
    tax_codes: dict[str, Row],
    lang: str,
    currency: str = "CAD",
    currency_name: str = "",
    decimals: int = 2,
    due: str = "",
) -> Row:
    """Everything the template prints, already formatted in the language and in the document's currency (currency,
    decimals and due: SalesInvoiceService.print_money())."""
    lang = lang if lang in TEXTS else "fr"

    def money_of(v: Any) -> str:
        return money(v, lang, currency, decimals)

    by_line: dict[int, list[str]] = {}
    tx = TEXTS[lang]
    for a in inv.get("allocations", []):
        what = (
            f"{tx['lot']} {a['cLot']}"
            if a.get("cLot")
            else f"{tx['serial']} {a['cSerial']}" if a.get("cSerial") else ""
        )
        if not what:
            continue
        if a.get("dExpiry"):
            what += f" ({tx['expiry']} {a['dExpiry']})"
        by_line.setdefault(int(a["iLine"]), []).append(f"{what} × {decimal(a['dQty'], lang)}")
    lines = [
        {
            "cProduct": ln["cProduct"],
            "cDescription": ln["cDescription"],
            "qty": decimal(ln["dQty"], lang),
            "cUOM": ln["cUOM"],
            "price": price(ln["dPrice"], lang),
            "discount": decimal(ln["dDiscountPct"], lang) if number(ln["dDiscountPct"]) else "",
            "net": price(ln["dNetPrice"], lang),
            "amount": money_of(ln["dAmount"]),
            "taxGroup": ln.get("cTaxGroup", "") if ln.get("cTaxGroup") != inv.get("cTaxGroup") else "",
            "lots": by_line.get(i, []),
        }
        for i, ln in enumerate(inv.get("lines", []), 1)
    ]
    taxes = []
    for t in inv.get("taxes", []):
        code = tax_codes.get(t["cTaxCode"].upper(), {})
        taxes.append(
            {
                "label": calc.tax_label(t["cTaxCode"], lang, code),  # FR "TPS" / EN "GST" (B-08)
                "code": t["cTaxCode"],
                "rate": decimal(t["dRate"], lang),
                "number": code.get("cRegistrationNo", ""),
                "base": money_of(t["dBase"]),
                "tax": money_of(t["dTax"]),
            }
        )
    posted = inv.get("cStatus") == "posted"
    customer = customer or {}
    return {
        "lang": lang,
        "t": tx,
        "posted": posted,
        "credit": inv.get("cType") == "credit",
        "title": tx["credit"] if inv.get("cType") == "credit" else tx["invoice"],
        "number": inv.get("cInvoiceNo") if posted else str(inv.get("iNo", "")),
        "inv": inv,
        "due": due,
        "currency": currency,
        "currencyNote": currency_note(currency, currency_name, lang),
        "decimals": decimals,
        "company": company,
        "companyAddress": address_lines(company),
        "taxNumbers": company.get("taxNumbers", []),
        "customerName": customer.get("cLegalName") or customer.get("cName") or inv.get("cCustomerName", ""),
        "billTo": address_lines(customer),
        "shipToName": (ship_to or {}).get("cName", ""),
        "shipTo": address_lines(ship_to),
        "exemptNo": customer.get("cTaxExemptNo", "") if not inv.get("taxes") else "",
        "lines": lines,
        "taxes": taxes,
        "subTotal": money_of(inv.get("dSubTotal", 0)),
        "discountTotal": money_of(inv.get("dDiscountTotal", 0)) if number(inv.get("dDiscountTotal")) else "",
        "total": money_of(inv.get("dTotal", 0)),
        "note": company.get("cInvoiceNoteEN" if lang == "en" else "cInvoiceNoteFR", ""),
    }


def pdf_context(inv: Row, ctx: Row) -> Row:
    """The PDF context of an invoice or a credit note (powererp/core/pdf.py, decision 0041 §4.6) from the printed
    context above (`context()`): the same sources (a posted invoice: what it printed when it was posted), amounts
    formatted in the language with the invoice's currency."""
    lang = ctx["lang"]
    currency = ctx["currency"]

    def amount(v: Any) -> str:
        return pdf.format_money(v, lang, currency, ctx["decimals"])

    tax_total = sum((Decimal(str(t.get("dTax") or 0)) for t in inv.get("taxes", [])), Decimal(0))
    company = pdf.company_identity(ctx["company"], ctx["taxNumbers"], ctx.get("logo", ""))
    company["neq"] = ctx["company"].get("cNEQ", "") or ""
    return {
        "company": company,
        "doc": {
            "kind": "credit" if ctx["credit"] else "invoice",
            "number": ctx["number"],
            "date": inv.get("dDate", ""),
            "dueDate": ctx["due"],
            "reference": inv.get("cCustomerPO", ""),
            "lang": lang,
            "currency": currency,
            "draft": not ctx["posted"],
            "origInvoice": inv.get("cOrigInvoice", "") if ctx["credit"] else "",
        },
        "customer": {
            "code": inv.get("cCustomer", ""),
            "name": ctx["customerName"],
            "billTo": ctx["billTo"],
            "shipTo": ctx["shipTo"],
            "shipToName": ctx["shipToName"],
            "contactName": "",
            "taxExemptNo": ctx["exemptNo"],
        },
        "salesperson": inv.get("cSalesperson", ""),
        "lines": [
            {
                "seq": i,
                "type": "product",
                "product": ln["cProduct"],
                "description": ln["cDescription"],
                "qty": ln["qty"],
                "uom": ln["cUOM"],
                "price": ln["price"],
                "discountPct": ln["discount"],
                "netPrice": ln["net"],
                "amount": amount(raw.get("dAmount", 0)),
                "taxes": [],
                "lots": ln["lots"],
            }
            for i, (ln, raw) in enumerate(zip(ctx["lines"], inv.get("lines", []), strict=False), 1)
        ],
        "totals": {
            "subTotal": amount(inv.get("dSubTotal", 0)),
            "discountTotal": amount(inv["dDiscountTotal"]) if number(inv.get("dDiscountTotal")) else "",
            "taxes": [
                # the tax by its name in the language only (B-08: "GST 5 %", never "GST (TPS)" in English)
                {**x, "code": x["label"], "base": amount(t.get("dBase", 0)), "tax": amount(t.get("dTax", 0))}
                for x, t in zip(ctx["taxes"], inv.get("taxes", []), strict=False)
            ],
            "taxTotal": amount(tax_total),
            "total": amount(inv.get("dTotal", 0)),
        },
        "terms": {
            "paymentTerm": inv.get("cTermDesc") or inv.get("cTermCode", ""),
            "deliveryTerms": "",
            "termsText": ctx["note"],
            "customerNotes": inv.get("cNotes", ""),
        },
        "acceptance": {"url": None},
    }
