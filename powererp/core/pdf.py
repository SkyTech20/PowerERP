"""The PDF of the sales documents: quotes, invoices, credit notes, statements (decision 0041 §4.6).

- `PdfRenderer.render(template, context, lang) -> bytes`: the Jinja print template `powererp/templates/print/
  <template>.html` (quote, invoice, credit, statement; one base layout) filled with `context`, in `lang` (fr / en,
  anything else is fr: Bill 96), turned into a PDF.
- `WeasyPrintRenderer`: the real one. WeasyPrint is imported only when a PDF is rendered; without it (or without its
  system libraries, Pango) the request answers 503 `pdf_unavailable` and nothing else breaks (the HTML print works).
  It fetches no URL: only `data:` images (the company logo), never a file or the network.
- `FakeRenderer`: the tests'. It renders the same template (a template error still shows) and answers
  `b"%PDF-FAKE\\n"` + the HTML; every call is kept in `calls`.
- `get_renderer()`: `ERP_PDF` = `weasyprint` (default) or `fake` (the tests). Any other value is a configuration
  mistake: ValueError.

The context of a document (the PDF CONTEXT CONTRACT of wave 7; every amount already formatted for the language with
`format_money`, dates ISO `YYYY-MM-DD` or already written, the template writes an ISO date in the language):

    {"company": {"name" (the legal name, else the name), "tradeName" (optional: printed under it when it differs),
                 "address": [lines, without the name], "phone", "email", "website", "neq",
                 "taxNumbers": [{"code": "GST", "number": "123456789 RT0001"}], "logoUrl": data URI or ""},
     "doc": {"kind": "quote" | "invoice" | "credit" | "statement", "number": "Q-000123-R2", "revision", "date",
             "validUntil", "dueDate", "reference", "lang", "currency", "draft": bool, "origInvoice" (credit)},
     "customer": {"code", "name", "billTo": [lines], "shipTo": [lines], "shipToName", "contactName", "taxExemptNo"},
     "salesperson": "",
     "lines": [{"seq", "type": "product" | "service" | "section" | "note", "product", "description", "qty", "uom",
                "price", "discountPct", "netPrice", "amount", "taxes": [{"code", "rate", "tax"}], "lots": [text]}],
     "totals": {"subTotal", "discountTotal", "taxes": [{"code", "label", "rate", "number", "base", "tax"}],
                "taxTotal", "total", "amountPaid", "balance"},
     "terms": {"paymentTerm", "deliveryTerms", "termsText", "customerNotes"},
     "acceptance": {"url": text or None},
     "paper": "letter" | "A4" (optional, else ERP_PDF_PAPER, default letter),
     # statement only:
     "entries": [{"date", "type": "invoice" | "credit" | "payment", "number", "reference", "dueDate", "amount",
                  "balance"}],
     "aging": [{"key": "current" | "1_30" | "31_60" | "61_90" | "over_90", "label"?, "amount"}]}

Every text of the context is escaped (autoescape): a customer's `<script>` prints as text.
"""

from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from jinja2 import ChainableUndefined, Environment, FileSystemLoader, select_autoescape

from powererp.core.errors import AppError
from powererp.core.values import round_half_up

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "print"
TEMPLATES = ("quote", "invoice", "credit", "statement")
LANGS = ("fr", "en")
PAPERS = {"letter": "letter", "a4": "A4"}
BACKENDS = ("weasyprint", "fake")
FAKE_HEADER = b"%PDF-FAKE\n"

Row = dict[str, Any]

# the labels of the print templates, by language (French first: Bill 96)
LABELS: dict[str, dict[str, str]] = {
    "fr": {
        "colon": "\u00a0:",
        "title_quote": "Soumission",
        "title_invoice": "Facture",
        "title_credit": "Note de crédit",
        "title_statement": "Relevé de compte",
        "number_quote": "No de soumission",
        "number_invoice": "No de facture",
        "number_credit": "No de note de crédit",
        "number_statement": "No de relevé",
        "draft": "BROUILLON",
        "draftNo": "Brouillon no",
        "revision": "Révision",
        "date": "Date",
        "validUntil": "Valide jusqu'au",
        "dueDate": "Échéance",
        "asOf": "En date du",
        "reference": "Votre référence",
        "salesperson": "Représentant",
        "customer": "Client",
        "contact": "À l'attention de",
        "billTo": "Facturer à",
        "shipTo": "Livrer à",
        "credits": "Facture créditée",
        "product": "Produit",
        "description": "Description",
        "qty": "Qté",
        "unit": "Unité",
        "price": "Prix",
        "discount": "Esc. %",
        "net": "Prix net",
        "amount": "Montant",
        "lineTaxes": "Taxes",
        "subTotal": "Sous-total",
        "discountTotal": "Escomptes accordés",
        "taxTotal": "Total des taxes",
        "total": "Total",
        "amountPaid": "Montant payé",
        "balance": "Solde dû",
        "paymentTerm": "Conditions de paiement",
        "deliveryTerms": "Conditions de livraison",
        "termsText": "Modalités",
        "customerNotes": "Notes",
        "acceptance": "Pour accepter cette soumission en ligne :",
        "currency": "Montants en {currency}.",
        "neq": "NEQ",
        "exempt": "No d'exemption",
        "page": "Page",
        "entryDate": "Date",
        "entryType": "Document",
        "entryNumber": "Numéro",
        "entryAmount": "Montant",
        "entryBalance": "Solde",
        "type_invoice": "Facture",
        "type_credit": "Note de crédit",
        "type_payment": "Paiement",
        "aging": "Âge du solde",
        "aging_current": "Courant",
        "aging_1_30": "1 à 30 jours",
        "aging_31_60": "31 à 60 jours",
        "aging_61_90": "61 à 90 jours",
        "aging_over_90": "Plus de 90 jours",
        "noEntries": "Aucun document ouvert.",
    },
    "en": {
        "colon": ":",
        "title_quote": "Quote",
        "title_invoice": "Invoice",
        "title_credit": "Credit note",
        "title_statement": "Statement of account",
        "number_quote": "Quote no.",
        "number_invoice": "Invoice no.",
        "number_credit": "Credit note no.",
        "number_statement": "Statement no.",
        "draft": "DRAFT",
        "draftNo": "Draft no.",
        "revision": "Revision",
        "date": "Date",
        "validUntil": "Valid until",
        "dueDate": "Due date",
        "asOf": "As of",
        "reference": "Your reference",
        "salesperson": "Salesperson",
        "customer": "Customer",
        "contact": "Attention",
        "billTo": "Bill to",
        "shipTo": "Ship to",
        "credits": "Invoice credited",
        "product": "Product",
        "description": "Description",
        "qty": "Qty",
        "unit": "Unit",
        "price": "Price",
        "discount": "Disc. %",
        "net": "Net price",
        "amount": "Amount",
        "lineTaxes": "Taxes",
        "subTotal": "Subtotal",
        "discountTotal": "Discounts given",
        "taxTotal": "Total taxes",
        "total": "Total",
        "amountPaid": "Amount paid",
        "balance": "Balance due",
        "paymentTerm": "Payment terms",
        "deliveryTerms": "Delivery terms",
        "termsText": "Terms and conditions",
        "customerNotes": "Notes",
        "acceptance": "To accept this quote online:",
        "currency": "Amounts in {currency}.",
        "neq": "NEQ",
        "exempt": "Exemption no.",
        "page": "Page",
        "entryDate": "Date",
        "entryType": "Document",
        "entryNumber": "Number",
        "entryAmount": "Amount",
        "entryBalance": "Balance",
        "type_invoice": "Invoice",
        "type_credit": "Credit note",
        "type_payment": "Payment",
        "aging": "Aging",
        "aging_current": "Current",
        "aging_1_30": "1-30 days",
        "aging_31_60": "31-60 days",
        "aging_61_90": "61-90 days",
        "aging_over_90": "Over 90 days",
        "noEntries": "No open document.",
    },
}

MONTHS = {
    "fr": (
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}

# the sign of a currency (the code otherwise): fr after the amount, en before
CURRENCY_SIGNS: dict[str, dict[str, str]] = {
    "fr": {"CAD": "$", "USD": "$ US", "EUR": "€", "GBP": "£"},
    "en": {"CAD": "$", "USD": "US$", "EUR": "€", "GBP": "£"},
}


def language(lang: str | None) -> str:
    """fr or en; anything else (empty, unknown) is fr: the documents are in French unless the customer's is English."""
    value = (lang or "").strip().lower()[:2]
    return value if value in LANGS else "fr"


def _grouped(value: Decimal, places: int, lang: str) -> str:
    s = f"{abs(value):,.{places}f}"
    return s.replace(",", " ").replace(".", ",") if lang == "fr" else s


def format_money(value: Any, lang: str, currency: str = "CAD", places: int = 2) -> str:
    """1241.73 -> "1 241,73 $" (fr) / "$1,241.73" (en); rounded half up; another currency than CAD shows its sign
    ("1 241,73 $ US", "US$1,241.73") or its code."""
    lang = language(lang)
    n = round_half_up(value, places)
    code = (currency or "CAD").upper()
    sign = CURRENCY_SIGNS[lang].get(code, code)
    minus = "-" if n < 0 else ""
    digits = _grouped(n, places, lang)
    if lang == "fr":
        return f"{minus}{digits} {sign}"
    return f"{minus}{sign}{digits}" if len(sign) <= 3 and not sign.isalpha() else f"{minus}{sign} {digits}"


def format_number(value: Any, lang: str, places: int | None = None) -> str:
    """A quantity, a price or a rate: "2,5" (fr) / "2.5" (en); trailing zeros dropped unless `places` is given."""
    lang = language(lang)
    n = Decimal(str(value if value not in (None, "") else 0))
    if places is not None:
        n = round_half_up(n, places)
        s = _grouped(n, places, lang)
    else:
        s = _grouped(n, 6, lang).rstrip("0").rstrip(",.")
    return ("-" if n < 0 else "") + s


_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def format_date(value: Any, lang: str) -> str:
    """An ISO date (or a datetime) -> "23 décembre 2026" (fr) / "December 23, 2026" (en); any other text as is."""
    if isinstance(value, date):
        d: date | None = value
    else:
        m = _ISO_DATE.match(str(value or ""))
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
        except ValueError:
            d = None
    if d is None:
        return "" if value is None else str(value)
    lang = language(lang)
    month = MONTHS[lang][d.month - 1]
    if lang == "fr":
        return f"{'1er' if d.day == 1 else d.day} {month} {d.year}"
    return f"{month} {d.day}, {d.year}"


def address_lines(a: Mapping[str, Any] | None) -> list[str]:
    """An address row (cAddress1, cAddress2, cCity, cProvince, cZipCode, cCountry) as printed lines (Canada not
    written)."""
    if not a:
        return []
    city = " ".join(str(x) for x in (a.get("cCity", ""), a.get("cProvince", ""), a.get("cZipCode", "")) if x)
    country = a.get("cCountry", "") or ""
    lines = [a.get("cAddress1", ""), a.get("cAddress2", ""), city, "" if country in ("", "CA") else country]
    return [str(x) for x in lines if x]


def company_identity(profile: Mapping[str, Any], tax_numbers: list[Row] | None = None, logo_url: str = "") -> Row:
    """The `company` block of a PDF from the company profile (decision 0032: the company's own logo, not the
    ERP's) and its registration numbers (CompanyProfileService.tax_numbers(): cTaxCode, cRegistrationNo)."""
    numbers = tax_numbers if tax_numbers is not None else profile.get("taxNumbers") or []
    return {
        "name": profile.get("cLegalName") or profile.get("cName") or "",
        "address": address_lines(profile),
        "phone": profile.get("cPhone", "") or "",
        "email": profile.get("cEmail", "") or "",
        "website": profile.get("cWebsite", "") or "",
        "neq": profile.get("cNEQ", "") or "",
        "taxNumbers": [
            {"code": n.get("cTaxCode") or n.get("code", ""), "number": n.get("cRegistrationNo") or n.get("number", "")}
            for n in numbers
        ],
        "logoUrl": logo_url or "",
    }


def paper(value: Any = None) -> str:
    """The page size: the context's, else ERP_PDF_PAPER, else letter (Canada); only letter or A4."""
    for v in (value, os.environ.get("ERP_PDF_PAPER")):
        key = str(v or "").strip().lower()
        if key in PAPERS:
            return PAPERS[key]
    return PAPERS["letter"]


def file_name(kind: str, number: Any) -> str:
    """The download name of a PDF, ASCII only (a header value): "quote-Q-000123-R2"."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", f"{kind}-{number}").strip("-") or "document"


def pdf_unavailable() -> AppError:
    """503 pdf_unavailable: this server cannot make PDFs (WeasyPrint or its libraries are missing)."""
    return AppError("pdf_unavailable", status=503)


_env: Environment | None = None


def environment() -> Environment:
    """The Jinja environment of the print templates (autoescaped, a missing value prints nothing)."""
    global _env
    if _env is None:
        env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            autoescape=select_autoescape(["html"], default=True),
            undefined=ChainableUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        env.filters["date"] = format_date
        _env = env
    return _env


def _template_name(template: str) -> str:
    name = template[:-5] if template.endswith(".html") else template
    if name not in TEMPLATES:
        raise ValueError(f"unknown print template {template!r} (one of {', '.join(TEMPLATES)})")
    return f"{name}.html"


def _prepare(context: Mapping[str, Any], lang: str) -> Row:
    """The context with what the layout computes: the labels, the page size, the columns shown."""
    ctx = dict(context)
    lines = [ln for ln in ctx.get("lines") or [] if isinstance(ln, Mapping)]
    items = [ln for ln in lines if ln.get("type", "product") not in ("section", "note")]
    tax_sets = {tuple(sorted(str(t.get("code", "")) for t in ln.get("taxes") or [])) for ln in items}
    ctx["lang"] = lang
    ctx["t"] = LABELS[lang]
    ctx["paper"] = paper(ctx.get("paper"))
    ctx["hasDiscount"] = any(str(ln.get("discountPct") or "").strip() not in ("", "0", "0,00", "0.00") for ln in items)
    ctx["showLineTaxes"] = len(tax_sets) > 1  # the codes under each line only when the lines are not all alike
    doc = dict(ctx.get("doc") or {})
    doc["kind"] = doc.get("kind") or "quote"
    ctx["doc"] = doc
    currency = str(doc.get("currency") or "CAD").upper()
    ctx["currencyNote"] = LABELS[lang]["currency"].format(currency=currency)
    return ctx


class PdfRenderer(ABC):
    """Turns a print template and its context into a PDF in a language."""

    def html(self, template: str, context: Mapping[str, Any], lang: str) -> str:
        """The HTML of the document (what the PDF is made from)."""
        lang = language(lang)
        return environment().get_template(_template_name(template)).render(**_prepare(context, lang))

    @abstractmethod
    def render(self, template: str, context: Mapping[str, Any], lang: str) -> bytes:
        """The PDF of `template` filled with `context`, in `lang`."""


def _fetch_data_only(url: str, *args: Any, **kwargs: Any) -> Row:
    """WeasyPrint's url_fetcher: `data:` URIs only (the company logo). No file, no network: a logo URL or a text of
    the context can never make the server read a file or fetch an address (the resource is left out)."""
    if not url.startswith("data:"):
        raise ValueError(f"not fetched: {url[:60]}")
    from weasyprint import default_url_fetcher

    result: Row = default_url_fetcher(url, *args, **kwargs)
    return result


class WeasyPrintRenderer(PdfRenderer):
    def render(self, template: str, context: Mapping[str, Any], lang: str) -> bytes:
        html = self.html(template, context, lang)
        try:
            import weasyprint  # lazy: the server starts and prints HTML without it
        except (ImportError, OSError):  # OSError: the package is there, Pango / GObject are not
            raise pdf_unavailable() from None
        pdf = weasyprint.HTML(string=html, url_fetcher=_fetch_data_only).write_pdf()
        return bytes(pdf or b"")


class FakeRenderer(PdfRenderer):
    """The tests' renderer: the same template, no PDF library; `calls` keeps (template, context, lang)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Mapping[str, Any], str]] = []

    def render(self, template: str, context: Mapping[str, Any], lang: str) -> bytes:
        html = self.html(template, context, lang)
        self.calls.append((template, context, language(lang)))
        return FAKE_HEADER + html.encode("utf-8")


def weasyprint_available() -> bool:
    """WeasyPrint and its system libraries can be loaded here (the real render test runs only then)."""
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


_renderers: dict[str, PdfRenderer] = {}


def backend() -> str:
    """ERP_PDF: weasyprint (default) or fake. Any other value: ValueError, never a silent choice."""
    value = (os.environ.get("ERP_PDF") or "weasyprint").strip().lower()
    if value not in BACKENDS:
        raise ValueError(f"ERP_PDF must be one of {', '.join(BACKENDS)} (got {value!r})")
    return value


def get_renderer() -> PdfRenderer:
    """The renderer chosen by ERP_PDF (one per process and backend)."""
    name = backend()
    if name not in _renderers:
        _renderers[name] = FakeRenderer() if name == "fake" else WeasyPrintRenderer()
    return _renderers[name]
