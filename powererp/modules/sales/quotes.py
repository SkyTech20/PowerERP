"""Quotes 09A (docs/decisions/0041 §4; wave W3, tasks Q1 + Q2): the quote root, its revisions, the ONE state machine,
the server-side calculation, the discount approval, sending (PDF, snapshot, e-mail, links), acceptance evidence,
decline, revisions and expiry. No Flask here (quotes_api.py is the HTTP side).

Deviations from the API contract of the wave (decision 0041 §4 and §13), for the screens:
- Versions: every change is checked against the ROOT's `iVersion` (body `iVersion` or `If-Match`, the `ETag` of
  GET /quotes/<id>) and bumps it; the revision's own `iVersion` (in `revision`) counts its changes, it is not checked.
- `revision` in the bodies of the actions is the revision NUMBER (`iRevision`), not its row id. An action on a revision
  that is not the current one: 409 `revision_superseded`.
- Validation (422) field names are `lines[<index from 0>].<field>` (e.g. `lines[0].dQty`), and the header fields their
  own name (`cCustomer`, `dValidUntil`...).
- The approval stays recorded when an approved revision is edited (it goes back to Draft with `cApprovalStatus`
  "approved" and the old hash): send then answers 409 `approval_stale` while the content still needs an approval
  (QA-07), and simply sends when it no longer does (e.g. the discount went back to the threshold).
- The quote e-mail is queued with the mail service's after-commit queue (powererp/core/mail.py), not as an outbox
  row: each recipient's link token is only in its e-mail and never stored (0041 §4.1), so it cannot wait in a table.
  `mail_not_configured` (503) is answered before anything is written. The acceptance notification to the owner IS
  an outbox event (`sales.quote_accepted`), written in the acceptance's transaction.
- The public link token is `q<company id>_<random>` (like the web form's): the company is read from it so its
  sha-256 is looked up under that company's row-level security.
- Extra routes for the screens: POST /quotes/<id>/attachments (the evidence file of a manual acceptance),
  GET|PUT /sales/settings (approval threshold, validity days), GET /crm/leads/<no>/quotes (QA-02).
- `iOpportunity` is the opportunity's number (`crm_leads.no`, the `iNo` of the CRM routes).
- Error codes of the catalogue (powererp/apidocs/errors.py) instead of new ones: a negative price is 422 `negative`
  (`lines[i].dPrice`), a discount or a setting out of its bounds 422 `out_of_range`; the approver who wrote the
  revision 403 `self_approval` (as the recipes). send never answers 422 `no_consent`: a quote is operational mail,
  the consent log comes with the marketing wave (W6).

State machine (0041 §4.2; every change locks the root, then the revision: decision 0003):
    draft --PUT--> draft | draft --submit--> pending (approval needed) | draft --send--> sent (approval not needed,
    or approved with the same hash) | pending --approve--> approved, --reject--> draft | approved --PUT--> draft
    (approval kept but stale) | approved --send--> sent | sent --accept--> accepted, --decline--> declined,
    --expiry--> expired | any but accepted --revise--> superseded (+ new revision N+1 in draft) | accepted: terminal.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import hmac
import json
import logging
import secrets
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from powererp import config
from powererp import schemas as S
from powererp.core import capabilities, clock, correlation, tenant, versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.pdf import format_date
from powererp.core.record_scope import RecordScope
from powererp.core.values import business_tz, quantity, text, to_decimal, unit_cost

from . import calc
from .customer_change import REPORT, CustomerChange, header_changes, priced_for, same_code, stale
from .invoices import _unchanged_price
from .money import check_term
from .printing import money
from .quotes_repository import Q, QuoteRepository

logger = logging.getLogger(__name__)

Row = dict[str, Any]
SEQUENCE = "SALES_QUOTE"
NUMBER_LEAD = "Q-"
FEATURE = "sales.quotes"
APPROVALS_FEATURE = "module.40"  # Automations and approvals (Team and up, decision 0040 §2)
LINKS_FEATURE = "sales.quote_links"  # per-recipient acceptance links (09A, Team and up; not the portal 11)
METER = "quotes"
ACCEPTED_EVENT = "sales.quote_accepted"
RES_QUOTE = "sales_quotes"
RES_REVISION = "sales_quote_revisions"
EDITABLE = ("draft", "approved")
REVISABLE = ("draft", "pending", "approved", "sent", "declined", "expired")
LINE_TYPES = ("product", "service", "section", "note")
PRICED = ("product", "service")
# what revise copies from the old revision (the header, addresses, terms and totals) and what it leaves out of the
# stored lines and taxes (their own ids)
REVISION_CONTENT = (
    "reference",
    "bill_to",
    "ship_to",
    "bill_to_address",
    "ship_to_address",
    "delivery_terms",
    "term_code",
    "term_desc",
    "price_list",
    "tax_group",
    "notes",
    "customer_notes",
    "terms_text",
    "sub_total",
    "discount_total",
    "tax_total",
    "total",
    "taxes",
    "max_discount_pct",
)
LINE_OWN = ("id", "company_id", "revision_id", "taxes")
TAX_OWN = ("id", "company_id", "line_id")
DEFAULT_THRESHOLD = Decimal("15")
DEFAULT_VALIDITY = 30
MAX_ATTACHMENT = 10 * 1024 * 1024
MAX_TEXT = 4000
# the header fields a customer gives, reported when another one changes them (customerChange.header)
CUSTOMER_FIELDS = ("cShipTo", "cTaxGroup", "cLang", "cTermCode", "cTermDesc")
HEADER_TEXTS = {  # API field -> (column, max length)
    "cReference": ("reference", 120),
    "cDeliveryTerms": ("delivery_terms", 500),
    "cNotes": ("notes", MAX_TEXT),
    "cCustomerNotes": ("customer_notes", MAX_TEXT),
    "cTermsText": ("terms_text", MAX_TEXT),
}


# ---------------------------------------------------------------- formatting (pure)


def number_for(value: Any, lang: str) -> str:
    """A quantity, a rate or a unit price as stored, trailing zeros dropped, the decimal comma in French."""
    d = to_decimal(value)
    s = f"{d:,.6f}".rstrip("0").rstrip(".")
    return s.replace(",", "\u00a0").replace(".", ",") if lang == "fr" else s


def canonical_hash(data: Any) -> str:
    """sha-256 of a JSON value in its canonical form (sorted keys, no spaces)."""
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def approval_hash(currency: str, lines: Sequence[Row], terms: Mapping[str, Any]) -> str:
    """0041 §4.4: sha-256 of the priced content (each line's product, quantity, unit, price, discount; the currency;
    the terms): any change of these voids an approval."""
    content = {
        "currency": currency.upper(),
        "lines": [
            [
                text(ln.get("cLineType")),
                text(ln.get("cProduct")).upper(),
                quantity(ln.get("dQty") or 0),
                text(ln.get("cUOM")).upper(),
                unit_cost(ln.get("dPrice") or 0),
                quantity(ln.get("dDiscountPct") or 0),
            ]
            for ln in lines
            if ln.get("cLineType") in PRICED
        ],
        "terms": {k: text(v) for k, v in sorted(terms.items())},
    }
    return canonical_hash(content)


def link_company(token: str) -> int | None:
    """The company a quote link token names ("q<company>_<random>"), None when it is not one."""
    t = text(token).strip()
    if not t.startswith("q") or "_" not in t or len(t) > 120:
        return None
    head = t[1 : t.index("_")]
    return int(head) if head.isdigit() and len(head) <= 18 else None


def token_hash(token: str) -> str:
    return hashlib.sha256(text(token).strip().encode("utf-8")).hexdigest()


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(business_tz()).isoformat(timespec="seconds")


def _day(value: date | None) -> str:
    return value.isoformat() if value else ""


def _parse_day(value: Any, field: str) -> date | None:
    raw = text(value)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        raise AppError("invalid_date", field) from None


def _decimal(value: Any, field: str) -> Decimal | None:
    raw = text(value)
    if raw == "":
        return None
    try:
        d = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise AppError("invalid_value", field) from None
    if not d.is_finite():
        raise AppError("invalid_value", field)
    return d


# ---------------------------------------------------------------- the service


class QuoteService:
    def __init__(self, repo: QuoteRepository, refs: Mapping[str, Any]) -> None:
        """refs (given by the container, see quotes_api.register): customers, products, pricing, tax_calculator,
        tax_groups, currency_decimals(code), company_currency(), numbering, username(), user(), record_scope(),
        usage(meter, request_id, **kw) or None, crm() or None, company() (the profile view), logo(), mail() or None,
        renderer(), publish(type, payload), secret(), owner_id(account_id) or None; optionally tax_codes() and
        payment_terms (money.PaymentTermService: the description of a term in the quote's language)."""
        self.repo = repo
        self.refs = refs

    # ------------------------------------------------------------ small helpers
    def _user(self) -> str:
        return text(self.refs["username"]())

    def _tax_codes(self) -> dict[str, Row]:
        fn = self.refs.get("tax_codes")
        return {text(t.get("cCode")).upper(): t for t in (fn() if fn is not None else [])}

    def _labelled(self, taxes: Sequence[Mapping[str, Any]]) -> list[Row]:
        """The taxes of a revision with their short name in both languages (cLabelFR "TPS" / cLabelEN "GST", B-08):
        a revision stored before the names were kept gets them from its tax codes now."""
        if all(t.get("cLabelFR") and t.get("cLabelEN") for t in taxes):
            return [dict(t) for t in taxes]
        codes = self._tax_codes()
        out = []
        for t in taxes:
            row = codes.get(text(t.get("cTaxCode")).upper())
            out.append(
                {
                    **t,
                    "cLabelFR": t.get("cLabelFR") or calc.tax_label(t.get("cTaxCode"), "fr", row),
                    "cLabelEN": t.get("cLabelEN") or calc.tax_label(t.get("cTaxCode"), "en", row),
                }
            )
        return out

    def _term_desc(self, code: str, lang: str) -> str:
        """The description of a payment term in the quote's language (B-11): the company's term, else the standard
        one ("N30": FR "Net 30 jours", EN "Net 30 days"); "" when the code has no description."""
        terms = self.refs.get("payment_terms")
        row = terms.term(code) if terms is not None and code else None
        if not row:
            return ""
        return text(row.get("cDescEN") if lang == "en" else "") or text(row.get("cDescFR"))

    def _scope(self) -> RecordScope:
        return self.refs["record_scope"]()

    def _decimals(self, currency: str) -> int:
        fn = self.refs.get("currency_decimals")
        return int(fn(currency)) if fn is not None and currency else calc.DEFAULT_DECIMALS

    def _money(self, value: Any, currency: str) -> str:
        return calc.money_text(value if value is not None else 0, self._decimals(currency))

    def _allows(self, feature: str, action: str = "create") -> bool:
        if not config.is_saas():
            return True
        return capabilities.allows(tenant.company_id(), feature, action)

    def settings(self) -> Row:
        row = self.repo.settings() or {}
        return {
            "lDiscountApproval": bool(row.get("discount_approval", True)),
            "dDiscountApprovalPct": quantity(row.get("discount_approval_pct", DEFAULT_THRESHOLD)),
            "iQuoteValidityDays": int(row.get("quote_validity_days") or DEFAULT_VALIDITY),
            "lApprovalsFeature": self._allows(APPROVALS_FEATURE),
            "lLinksFeature": self._allows(LINKS_FEATURE),
        }

    def save_settings(self, payload: Mapping[str, Any]) -> Row:
        values: Row = {}
        if "lDiscountApproval" in payload:
            values["discount_approval"] = payload.get("lDiscountApproval") is True or text(
                payload.get("lDiscountApproval")
            ).lower() in ("true", "1")
        if "dDiscountApprovalPct" in payload:
            pct = _decimal(payload.get("dDiscountApprovalPct"), "dDiscountApprovalPct")
            if pct is None:
                raise AppError("required", "dDiscountApprovalPct")
            if not 0 <= pct <= 100:
                raise AppError("out_of_range", "dDiscountApprovalPct", detail="0-100")
            values["discount_approval_pct"] = pct
        if "iQuoteValidityDays" in payload:
            try:
                days = int(text(payload.get("iQuoteValidityDays")))
            except ValueError:
                raise AppError("invalid_value", "iQuoteValidityDays") from None
            if not 1 <= days <= 365:
                raise AppError("out_of_range", "iQuoteValidityDays", detail="1-365")
            values["quote_validity_days"] = days
        values["updated_at"] = clock.utcnow()
        values["updated_by"] = self._user()
        self.repo.save_settings(values)
        return self.settings()

    def _threshold(self) -> Decimal | None:
        """The discount above which a revision needs an approval; None when no approval applies (the setting is off,
        or the company's plan lacks the approvals feature: Free has one user, 0041 §4.4)."""
        row = self.repo.settings() or {}
        if not row.get("discount_approval", True) or not self._allows(APPROVALS_FEATURE):
            return None
        return to_decimal(row.get("discount_approval_pct", DEFAULT_THRESHOLD))

    def _validity_days(self) -> int:
        return int((self.repo.settings() or {}).get("quote_validity_days") or DEFAULT_VALIDITY)

    # ------------------------------------------------------------ reads
    def _root(self, quote_id: int, lock: bool = False) -> Row:
        scope = self._scope()
        row = self.repo.quote(quote_id, scope.where(Q.c.salesperson, Q.c.team), lock=lock)
        if row is None:
            raise NotFound()
        return row

    def _current(self, root: Row, lock: bool = False) -> Row:
        rev = self.repo.revision(int(root["id"]), int(root["current_revision"]), lock=lock)
        if rev is None:  # never: a root always has its current revision
            raise NotFound()
        return rev

    def get(self, quote_id: int) -> Row:
        root = self._root(quote_id)
        return self.view(root)

    def page(self, args: Mapping[str, str]) -> Row:
        try:
            page = max(1, int(args.get("page") or 1))
            size = max(1, min(int(args.get("size") or 25), 200))
        except ValueError:
            raise AppError("invalid_value", "page") from None
        scope = self._scope()
        total, rows = self.repo.page(args, scope.where(Q.c.salesperson, Q.c.team), page, size)
        items = [
            {
                **self._root_view(r),
                "dTotal": self._money(r.get("rev_total"), r["currency"]),
                "dDate": _day(r.get("rev_date")),
                "dValidUntil": _day(r.get("rev_valid_until")),
                "dSent": _iso(r.get("rev_sent_at")),
            }
            for r in rows
        ]
        return {"total": total, "page": page, "size": size, "items": items}

    def of_opportunity(self, no: int) -> Row:
        """The quotes of an opportunity (its number), in the caller's scope (QA-02: the lead shows its quotes)."""
        crm_of = self.refs.get("crm")
        crm = crm_of() if crm_of is not None else None
        if crm is None:
            raise NotFound()
        crm.get(int(no))  # 404 for a lead of another company (or out of the caller's scope)
        return self.page({"opportunity": str(int(no)), "size": "200", "sort": "-id"})

    def _root_view(self, r: Row) -> Row:
        return {
            "id": int(r["id"]),
            "cQuoteNo": r["quote_no"],
            "cCustomer": r["customer"],
            "cCustomerName": r["customer_name"],
            "cContactUid": r["contact_uid"],
            "iOpportunity": int(r["opportunity"] or 0),
            "cSalesperson": r["salesperson"],
            "cTeam": r["team"],
            "cCurrency": r["currency"],
            "cLang": r["lang"],
            "iCurrentRevision": int(r["current_revision"]),
            "cStatus": r["status"],
            "cUtmCampaign": r["utm_campaign"],
            "iVersion": int(r["version"]),
            "dCreated": _iso(r["created_at"]),
            "cCreatedBy": r["created_by"],
            "branchId": int(r["branch_id"]),
        }

    def _line_view(self, ln: Row, currency: str) -> Row:
        priced = ln["line_type"] in PRICED
        return {
            "id": int(ln["id"]) if ln.get("id") else 0,
            "iSeq": int(ln["seq"]),
            "cLineType": ln["line_type"],
            "cProduct": ln["product"],
            "cDescription": ln["description"],
            "dQty": quantity(ln["qty"]) if priced else "",
            "cUOM": ln["uom"],
            "dPrice": unit_cost(ln["price"]) if priced else "",
            "dDiscountPct": quantity(ln["discount_pct"]) if priced else "",
            "dNetPrice": unit_cost(ln["net_price"]) if priced else "",
            "dAmount": self._money(ln["amount"], currency) if priced else "",
            "cTaxGroup": ln["tax_group"],
            "cPriceSource": ln["price_source"],
            "cPriceRule": ln["price_rule"],
            "cGL": ln["gl"],
            "cCC1": ln["cc1"],
            "cCC2": ln["cc2"],
            "cProject": ln["project"],
            "taxes": [
                {
                    "cTaxCode": t["tax_code"],
                    "dRate": quantity(t["rate"]),
                    "dBase": self._money(t["base"], currency),
                    "dTax": self._money(t["tax"], currency),
                }
                for t in ln.get("taxes", [])
            ],
        }

    def _revision_view(self, rev: Row, lines: list[Row], currency: str) -> Row:
        threshold = self._threshold()
        needs = threshold is not None and to_decimal(rev["max_discount_pct"]) > threshold
        content_hash = self._content_hash(rev, lines, currency)
        return {
            "id": int(rev["id"]),
            "iRevision": int(rev["revision"]),
            "cStatus": rev["status"],
            "cReference": rev["reference"],
            "dDate": _day(rev["date"]),
            "dValidUntil": _day(rev["valid_until"]),
            "cBillTo": rev["bill_to"],
            "cShipTo": rev["ship_to"],
            "billToAddress": rev["bill_to_address"] or {},
            "shipToAddress": rev["ship_to_address"] or {},
            "cDeliveryTerms": rev["delivery_terms"],
            "cTermCode": rev["term_code"],
            "cTermDesc": rev["term_desc"],
            "cPriceList": rev["price_list"],
            "cTaxGroup": rev["tax_group"],
            "cNotes": rev["notes"],
            "cCustomerNotes": rev["customer_notes"],
            "cTermsText": rev["terms_text"],
            "dSubTotal": self._money(rev["sub_total"], currency),
            "dDiscountTotal": self._money(rev["discount_total"], currency),
            "dTaxTotal": self._money(rev["tax_total"], currency),
            "dTotal": self._money(rev["total"], currency),
            "taxes": self._labelled(rev["taxes"] or []),
            "dMaxDiscountPct": quantity(rev["max_discount_pct"]),
            "lApprovalRequired": needs,
            "dApprovalThreshold": quantity(threshold) if threshold is not None else "",
            "cApprovalStatus": rev["approval_status"],
            "lApprovalStale": rev["approval_status"] == "approved" and rev["approval_hash"] != content_hash,
            "cApprovedBy": rev["approved_by"],
            "dApproved": _iso(rev["approved_at"]),
            "cRejectReason": rev["reject_reason"],
            "dSent": _iso(rev["sent_at"]),
            "cSentBy": rev["sent_by"],
            "dAccepted": _iso(rev["accepted_at"]),
            "cAcceptedBy": rev["accepted_name"],
            "cAcceptMethod": rev["accept_method"],
            "cDeclineReason": rev["decline_reason"],
            "dDeclined": _iso(rev["declined_at"]),
            "dExpired": _iso(rev["expired_at"]),
            "dSuperseded": _iso(rev["superseded_at"]),
            "cPdfSha256": rev["pdf_sha256"],
            "hasPdf": rev["pdf_attachment_id"] is not None,
            "cCreatedBy": rev["created_by"],
            "iVersion": int(rev["version"]),
            "lines": [self._line_view(ln, currency) for ln in lines],
        }

    def view(self, root: Row) -> Row:
        rev = self._current(root)
        lines = self.repo.lines(int(rev["id"]))
        out = self._root_view(root)
        out["revision"] = self._revision_view(rev, lines, root["currency"])
        out["revisions"] = [
            {
                "iRevision": int(r["revision"]),
                "cStatus": r["status"],
                "dTotal": self._money(r["total"], root["currency"]),
                "dSent": _iso(r["sent_at"]),
                "hasPdf": r["pdf_attachment_id"] is not None,
            }
            for r in self.repo.revisions(int(root["id"]))
        ]
        return out

    def revisions(self, quote_id: int) -> list[Row]:
        root = self._root(quote_id)
        return [
            {
                "iRevision": int(r["revision"]),
                "cStatus": r["status"],
                "dDate": _day(r["date"]),
                "dValidUntil": _day(r["valid_until"]),
                "dTotal": self._money(r["total"], root["currency"]),
                "dSent": _iso(r["sent_at"]),
                "dAccepted": _iso(r["accepted_at"]),
                "dSuperseded": _iso(r["superseded_at"]),
                "hasPdf": r["pdf_attachment_id"] is not None,
                "cPdfSha256": r["pdf_sha256"],
            }
            for r in self.repo.revisions(quote_id)
        ]

    def events(self, quote_id: int) -> list[Row]:
        root = self._root(quote_id)
        numbers = {int(r["id"]): int(r["revision"]) for r in self.repo.revisions(int(root["id"]))}
        return [
            {
                "id": int(e["id"]),
                "cKind": e["kind"],
                "iRevision": numbers.get(int(e["revision_id"] or 0), 0),
                "cActorKind": e["actor_kind"],
                "cActor": e["actor"],
                "recipients": e["recipients"] or [],
                "detail": e["detail"] or {},
                "cTermsHash": e["terms_hash"],
                "iAttachment": int(e["attachment_id"]) if e["attachment_id"] else 0,
                "lIpHash": bool(e["ip_hash"]),
                "cCorrelationId": e["correlation_id"],
                "dAt": _iso(e["created_at"]),
            }
            for e in self.repo.events(int(root["id"]))
        ]

    # ------------------------------------------------------------ the calculation
    def _customer(self, code: str) -> Row:
        code = text(code)
        customer = self.refs["customers"].find(code) if code else None
        if customer is None:
            raise AppError("required" if not code else "unknown_ref", "cCustomer")
        if not customer.get("lActive", True):
            raise AppError("inactive", "cCustomer")
        return dict(customer)

    @staticmethod
    def _address(row: Row | None) -> Row:
        if not row:
            return {}
        keys = ("cCode", "cName", "cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry")
        return {k: text(row.get(k)) for k in keys if k in row}

    def _line_tax_group(self, doc_group: str, doc_taxable: bool, prod: Row) -> str:
        """The document's tax group, unless it is taxable and the product is zero-rated or exempt (as invoices)."""
        if doc_taxable and prod.get("cSalesTaxGroup"):
            own = self.refs["tax_groups"].find(prod["cSalesTaxGroup"])
            if own is not None and own.get("cTreatment") in ("zero", "exempt"):
                return str(own["cCode"])
        return doc_group

    def _fail(self, error: AppError, strict: bool, warnings: list[str]) -> None:
        if strict:
            raise error
        warnings.append(f"{error.code}: {error.field}" + (f" ({error.detail})" if error.detail else ""))

    def compute(
        self,
        header: Row,
        lines_in: Sequence[Any],
        currency: str,
        lang: str,
        strict: bool = True,
        stored: Sequence[Row] | None = None,
    ) -> tuple[Row, list[Row], list[str]]:
        """The revision calculated by the server (0041 §4.2, §7.2): header (API names: cCustomer, cShipTo, dDate,
        dValidUntil, cTermCode...), the lines sent (API names), the quote's currency and language. Client totals are
        never read. strict=False (POST /quotes/calc): a line error, a missing price or tax rate is a warning and the
        line counts for nothing. stored: the lines as saved (API names), so a price sent back unchanged keeps its
        source. Returns (revision columns, line rows with their taxes, warnings)."""
        warnings: list[str] = []
        customers = self.refs["customers"]
        customer = self._customer(header.get("cCustomer", ""))
        ship_code = text(header.get("cShipTo"))
        ship = customers.ship_to(customer, ship_code) if ship_code else customers.ship_to(customer)
        if ship_code and ship is None:
            raise AppError("unknown_ref", "cShipTo")
        tax_group = customers.tax_group_for(customer, ship["cCode"] if ship else "")
        group = self.refs["tax_groups"].find(tax_group) if tax_group else None
        doc_taxable = group is None or group.get("cTreatment") == "taxable"
        day = _parse_day(header.get("dDate"), "dDate") or clock.today()
        valid = _parse_day(header.get("dValidUntil"), "dValidUntil") or day + timedelta(days=self._validity_days())
        if valid < day:
            raise AppError("out_of_range", "dValidUntil", detail="dValidUntil >= dDate")
        decimals = self._decimals(currency)
        on = day.isoformat()
        if not isinstance(lines_in, list):
            raise AppError("invalid_value", "lines")
        if len(lines_in) > 500:
            raise AppError("out_of_range", "lines", detail="500 lines at most")
        before = list(stored or [])
        rows: list[Row] = []
        for i, raw in enumerate(lines_in):
            f = f"lines[{i}]"
            if not isinstance(raw, Mapping):
                raise AppError("invalid_value", f)
            try:
                rows.append(
                    self._line(
                        raw,
                        i,
                        customer,
                        on,
                        currency,
                        lang,
                        tax_group,
                        doc_taxable,
                        decimals,
                        strict,
                        warnings,
                        before[i] if i < len(before) else None,
                    )
                )
            except AppError as e:
                if strict:
                    raise
                warnings.append(f"{e.code}: {e.field}" + (f" ({e.detail})" if e.detail else ""))
                rows.append(self._empty_line(raw, i))
        rev = self._totalled(header, customer, ship, day, valid, tax_group, rows, currency, lang, strict, warnings)
        return rev, rows, warnings

    def _totalled(
        self,
        header: Mapping[str, Any],
        customer: Row,
        ship: Row | None,
        day: date,
        valid: date,
        tax_group: str,
        rows: list[Row],
        currency: str,
        lang: str,
        strict: bool,
        warnings: list[str],
    ) -> Row:
        """The columns of a revision from its header and its calculated lines, whose `taxes` it fills."""
        on, decimals = day.isoformat(), self._decimals(currency)
        # the taxes of each line, rounded per line (calc.py), then the totals summed from the rounded values
        rates: dict[str, list[calc.TaxRate]] = {}
        for code in sorted({r["tax_group"] for r in rows if r["tax_group"] and r["line_type"] in PRICED}):
            found = self.refs["tax_calculator"].rates(code, on, strict=strict)
            if found is None:
                self._fail(AppError("no_tax_rate", "lines", detail=f"{code}: unknown tax group"), strict, warnings)
                rates[code] = []
                continue
            warnings += found.get("warnings", [])
            rates[code] = [calc.TaxRate.of(r) for r in found["rates"]]
        for r in rows:
            r["taxes"] = []
            if r["line_type"] not in PRICED or not r["tax_group"]:
                continue
            for rate, base, tax in calc.line_taxes(r["amount"], rates.get(r["tax_group"], []), decimals):
                r["taxes"].append({"tax_code": rate.code, "rate": rate.rate, "base": base, "tax": tax})
        priced = [r for r in rows if r["line_type"] in PRICED]
        totals = calc.document_totals(
            (calc.CalcLine(r["qty"], r["price"], r["amount"], r["tax_group"]) for r in priced),
            lambda g: rates.get(g, []),
            decimals,
        )
        tax_codes = {t["cCode"].upper(): t for t in (self.refs["tax_codes"]() if "tax_codes" in self.refs else [])}
        taxes = []
        for t in totals.taxes:
            code = tax_codes.get(t.code.upper(), {})
            taxes.append(
                {
                    "cTaxGroup": t.group,
                    "cTaxCode": t.code,
                    "cDescFR": text(code.get("cDescFR")) or t.code,
                    "cDescEN": text(code.get("cDescEN")) or text(code.get("cDescFR")) or t.code,
                    "cLabelFR": calc.tax_label(t.code, "fr", code),
                    "cLabelEN": calc.tax_label(t.code, "en", code),
                    "dRate": quantity(t.rate),
                    "dBase": calc.money_text(t.base, decimals),
                    "dTax": calc.money_text(t.tax, decimals),
                }
            )
        term_code = text(header.get("cTermCode")) or text(customer.get("cTermCode"))
        rev: Row = {
            "reference": text(header.get("cReference"))[:120],
            "date": day,
            "valid_until": valid,
            "bill_to": customer["cCode"],
            "ship_to": ship["cCode"] if ship else "",
            "bill_to_address": {**self._address(customer), "cLegalName": text(customer.get("cLegalName"))},
            "ship_to_address": self._address(ship),
            "delivery_terms": text(header.get("cDeliveryTerms"))[:500],
            "term_code": term_code,
            # the term's own description in the quote's language first (B-11: a revision whose language changed
            # takes the term's text in the new language), else the text sent / kept, else the customer's
            "term_desc": self._term_desc(term_code, lang)
            or text(header.get("cTermDesc"))
            or (text(customer.get("cTermDesc")) if term_code == text(customer.get("cTermCode")) else ""),
            "price_list": text(customer.get("cPriceList")),
            "tax_group": tax_group,
            "notes": text(header.get("cNotes"))[:MAX_TEXT],
            "customer_notes": text(header.get("cCustomerNotes"))[:MAX_TEXT],
            "terms_text": text(header.get("cTermsText"))[:MAX_TEXT],
            "sub_total": totals.sub_total,
            "discount_total": totals.discount_total,
            "tax_total": totals.tax_total,
            "total": totals.total,
            "taxes": taxes,
            "max_discount_pct": max((to_decimal(r["discount_pct"]) for r in priced), default=Decimal(0)),
        }
        return rev

    @staticmethod
    def _empty_line(raw: Mapping[str, Any], i: int) -> Row:
        kind = text(raw.get("cLineType")) or "product"
        return {
            "seq": i + 1,
            "line_type": kind if kind in LINE_TYPES else "product",
            "product": text(raw.get("cProduct")),
            "description": text(raw.get("cDescription"))[:MAX_TEXT],
            "qty": Decimal(0),
            "uom": text(raw.get("cUOM")),
            "price": Decimal(0),
            "discount_pct": Decimal(0),
            "net_price": Decimal(0),
            "amount": Decimal(0),
            "tax_group": "",
            "price_source": "",
            "price_rule": "",
            "cost_snapshot": None,
            "gl": text(raw.get("cGL")),
            "cc1": text(raw.get("cCC1")),
            "cc2": text(raw.get("cCC2")),
            "project": text(raw.get("cProject")),
        }

    def _line(
        self,
        raw: Mapping[str, Any],
        i: int,
        customer: Row,
        on: str,
        currency: str,
        lang: str,
        doc_group: str,
        doc_taxable: bool,
        decimals: int,
        strict: bool,
        warnings: list[str],
        stored: Row | None,
    ) -> Row:
        f = f"lines[{i}]"
        out = self._empty_line(raw, i)
        kind = text(raw.get("cLineType")) or "product"
        if kind not in LINE_TYPES:
            raise AppError("invalid_choice", f"{f}.cLineType")
        out["line_type"] = kind
        if kind not in PRICED:  # a section title or a note: text only
            out["product"], out["uom"] = "", ""
            return out
        prod = self.refs["products"].for_new_line(text(raw.get("cProduct")), f"{f}.cProduct")
        if not prod.get("lSellable", True):
            raise AppError("not_sellable", f"{f}.cProduct", detail=prod["cCode"])
        out["product"] = prod["cCode"]
        qty = _decimal(raw.get("dQty"), f"{f}.dQty")
        if qty is None or qty <= 0:
            raise AppError("positive", f"{f}.dQty")
        out["qty"] = Decimal(quantity(qty))
        default = text(prod.get("cDescEN") if lang == "en" else "") or text(prod.get("cDescFR"))
        # an empty description takes the product's name in the quote's language; one that is still the product's
        # name in a language (not typed by the user) follows the quote's language when it changes (B-11)
        if not out["description"] or out["description"] in (text(prod.get("cDescFR")), text(prod.get("cDescEN"))):
            out["description"] = default
        try:
            p = self.refs["pricing"].price(customer["cCode"], prod["cCode"], quantity(qty), out["uom"], on, currency)
        except AppError as e:
            raise AppError(
                e.code, f"{f}.{'cUOM' if e.field in ('uom', 'cUOM') else 'cProduct'}", detail=e.detail
            ) from None
        out["uom"] = text(p.get("cUOM")) or out["uom"]
        price = _decimal(raw.get("dPrice"), f"{f}.dPrice")
        if price is not None:
            if price < 0:
                raise AppError("negative", f"{f}.dPrice")
            sent = to_decimal(unit_cost(price))
            line_api = {"cProduct": out["product"], "cUOM": out["uom"], "dQty": quantity(qty)}
            if text(p.get("dPrice")) and sent == to_decimal(p["dPrice"]):
                out["price_source"], out["price_rule"] = text(p.get("cPriceSource")), text(p.get("cPriceRule"))
            elif stored is not None and _unchanged_price(stored, line_api, sent):
                out["price_source"], out["price_rule"] = text(stored.get("cPriceSource")), text(
                    stored.get("cPriceRule")
                )
            else:
                out["price_source"], out["price_rule"] = "manual", ""
            out["price"] = sent
        elif not text(p.get("dPrice")):  # no price in the quote's currency: it must be typed
            raise AppError("required", f"{f}.dPrice", detail=", ".join(p.get("warnings") or []) or None)
        else:
            out["price"] = to_decimal(p["dPrice"])
            out["price_source"], out["price_rule"] = text(p.get("cPriceSource")), text(p.get("cPriceRule"))
        disc = _decimal(raw.get("dDiscountPct"), f"{f}.dDiscountPct")
        if disc is None:
            disc = to_decimal(p.get("dDiscountPct") or 0)
        if not 0 <= disc <= 100:
            raise AppError("out_of_range", f"{f}.dDiscountPct", detail="0-100")
        out["discount_pct"] = Decimal(quantity(disc))
        net = calc.net_price(out["price"], out["discount_pct"])
        if text(p.get("dMinPrice")) and net < to_decimal(p["dMinPrice"]):
            raise AppError("below_min_price", f"{f}.dPrice", detail=f"{unit_cost(net)} < {p['dMinPrice']}")
        out["net_price"] = Decimal(unit_cost(net))
        out["amount"] = calc.line_amount(out["qty"], out["price"], out["discount_pct"], decimals)
        out["tax_group"] = self._line_tax_group(doc_group, doc_taxable, prod) if doc_group else ""
        cost = prod.get("dAvgCost") or prod.get("dCost")
        out["cost_snapshot"] = to_decimal(unit_cost(cost)) if text(cost) else None  # the average has more decimals
        return out

    def _content_hash(self, rev: Row, lines: Sequence[Row], currency: str) -> str:
        api_lines = [
            {
                "cLineType": ln["line_type"],
                "cProduct": ln["product"],
                "dQty": ln["qty"],
                "cUOM": ln["uom"],
                "dPrice": ln["price"],
                "dDiscountPct": ln["discount_pct"],
            }
            for ln in lines
        ]
        terms = {
            "cTermCode": rev.get("term_code"),
            "cTermsText": rev.get("terms_text"),
            "cDeliveryTerms": rev.get("delivery_terms"),
        }
        return approval_hash(currency, api_lines, terms)

    def calc_preview(self, payload: Mapping[str, Any], quote_id: int | None = None) -> Row:
        """POST /quotes/calc: the revision calculated without saving (lenient: warnings, never a missing rate)."""
        lang, currency = "fr", ""
        stored: list[Row] = []
        header = dict(payload)
        root: Row = {}
        if quote_id is not None:
            root = self._root(quote_id)
            lang, currency = root["lang"], root["currency"]
            header["cCustomer"] = text(header.get("cCustomer")) or root["customer"]
            stored = [self._line_view(ln, currency) for ln in self.repo.lines(int(self._current(root)["id"]))]
        customer = self._customer(header.get("cCustomer", ""))
        same = same_code(root.get("customer"), customer["cCode"])
        if not same:  # a new quote, or another customer on this one: its currency and language
            currency = self._currency_of(customer)
            lang = (text(header.get("cLang")) or text(customer.get("cLang")) or "fr").lower()
        if quote_id is None:  # the currency of its opportunity, as create(): never a CAD price shown, then saved in USD
            currency = text(self._opportunity(header).get("cCurrency")).upper() or currency
        lines, change = self._customer_change(payload, root, stored, customer, currency, payload.get("lines") or [])
        rev, rows, warnings = self.compute(header, lines, currency, lang, False, stored if same else None)
        rev.update({"id": 0, "revision": 0, "status": "draft", "approval_status": "not_required"})
        for k in ("approved_by", "approval_hash", "reject_reason", "sent_by", "accepted_name", "accept_method"):
            rev.setdefault(k, "")
        for k in ("approved_at", "sent_at", "accepted_at", "declined_at", "expired_at", "superseded_at"):
            rev.setdefault(k, None)
        rev.update({"decline_reason": "", "pdf_attachment_id": None, "pdf_sha256": "", "version": 0, "created_by": ""})
        out = self._revision_view(rev, [{**r, "id": 0} for r in rows], currency)
        out["cCurrency"] = currency
        own = customer.get("cTermCode")
        check_term(self.refs.get("payment_terms"), header.get("cTermCode"), (own,), False, warnings)
        out["warnings"] = warnings
        if change is not None:
            if root and not same:
                saved = self._current(root)
                was = {**self._header_of(saved), "cLang": root["lang"], "cTaxGroup": saved["tax_group"]}
                change.header = header_changes(was, {**out, "cLang": lang}, CUSTOMER_FIELDS)
            out[REPORT] = change.report(out["lines"])
        return out

    def _company_currency(self) -> str:
        fn = self.refs.get("company_currency")
        return (text(fn()) if fn is not None else "").upper() or "CAD"

    def _currency_of(self, customer: Row) -> str:
        return text(customer.get("cCurrency")).upper() or self._company_currency()

    def _customer_change(
        self,
        payload: Mapping[str, Any],
        root: Mapping[str, Any],
        stored: Sequence[Row],
        customer: Row,
        currency: str,
        lines: Any,
    ) -> tuple[Any, CustomerChange | None]:
        """The lines (copied) without the prices `customer` does not take over from the one they were priced for
        (customer_change.py, docs/decisions/0050), and what to report; the lines as sent when it is the same one."""
        declared = priced_for(payload)
        prior = declared or text(root.get("customer"))
        if not prior or not isinstance(lines, list):
            return lines, None
        if same_code(prior, customer["cCode"]):
            old_currency = text(root.get("currency")).upper()
            if not root or same_code(root["customer"], customer["cCode"]) or old_currency == currency:
                return lines, None
            change = CustomerChange(root["customer"].upper(), customer["cCode"], old_currency, currency)
            rows = [dict(ln) if isinstance(ln, Mapping) else ln for ln in lines]
            pricing = self.refs["pricing"]
            on = (_parse_day(payload.get("dDate"), "dDate") or clock.today()).isoformat()

            def price_of(ln: Row) -> str:
                p = pricing.price(
                    customer["cCode"], text(ln["cProduct"]), text(ln.get("dQty")), text(ln.get("cUOM")), on, currency
                )
                return text(p.get("dPrice"))

            return rows, change if change.release_unmoved(rows, stored, price_of) else None
        if same_code(prior, root.get("customer")):
            before = text(root["currency"]).upper()
        else:
            old = self.refs["customers"].find(prior)
            before = self._currency_of(old) if old is not None else ""  # unknown: never the same currency
        change = CustomerChange(prior.upper(), customer["cCode"], before, currency)
        rows = [dict(ln) if isinstance(ln, Mapping) else ln for ln in lines]
        change.release(rows, stored, bool(declared))
        return rows, change

    # ------------------------------------------------------------ create / update / delete
    def _store_revision(self, revision_id: int, rev: Row, rows: list[Row]) -> None:
        self.repo.update_revision(revision_id, rev)
        self.repo.replace_lines(revision_id, rows)

    def _opportunity(self, body: Mapping[str, Any]) -> Row:
        """The open opportunity a new quote is made from (iOpportunity), with its campaign; {} without one."""
        raw = text(body.get("iOpportunity"))
        if not raw or raw == "0":
            return {}
        if not raw.isdigit():
            raise AppError("invalid_value", "iOpportunity")
        crm_of = self.refs.get("crm")
        crm = crm_of() if crm_of is not None else None
        if crm is None:
            raise AppError("unknown_ref", "iOpportunity")
        try:
            lead = crm.for_quote(int(raw))
            full = crm.get(int(raw))
        except NotFound:
            raise AppError("unknown_ref", "iOpportunity") from None
        return {**lead, "cCampaign": text(full.get("cCampaign"))}

    def create(self, payload: Mapping[str, Any]) -> Row:
        """A new quote with its revision 1 in draft (0041 §4.1): numbered now (SALES_QUOTE), which is its first save:
        the Free plan's quota of quotes is consumed now (request id quote_root:<id>), never given back."""
        body = dict(payload)
        opportunity = 0
        lead = self._opportunity(body)
        if lead:
            opportunity = int(lead["iNo"])
            body["cCustomer"] = lead["cCustomer"]  # the opportunity's customer, always (QA-02)
        customer = self._customer(body.get("cCustomer", ""))
        currency = (text(lead.get("cCurrency")) or text(customer.get("cCurrency"))).upper() or self._company_currency()
        lang = (text(body.get("cLang")) or text(lead.get("cLang")) or text(customer.get("cLang")) or "fr").lower()
        if lang not in S.LANGS:
            raise AppError("invalid_choice", "cLang")
        contact = text(body.get("cContactUid")) or text(lead.get("cContactUid"))
        self._check_contact(customer, contact)
        salesperson = (
            text(body.get("cSalesperson"))
            or text(lead.get("cSalesperson"))
            or text(customer.get("cSalesperson"))
            or self._user()
        )
        team = text(body.get("cTeam")) or text(lead.get("cTeam")) or text(customer.get("cTeam"))
        check_term(self.refs.get("payment_terms"), body.get("cTermCode"), (customer.get("cTermCode"),), True, [])
        lines, change = self._customer_change(body, {}, [], customer, currency, body.get("lines") or [])
        rev, rows, _w = self.compute(body, lines, currency, lang, True)
        branch_id = tenant.branch_id()
        if branch_id is None:
            raise AppError("no_branch", status=403)
        numbering = self.refs["numbering"]
        number = f"{numbering.prefix(branch_id)}{NUMBER_LEAD}{numbering.next(SEQUENCE):05d}"
        now = clock.utcnow()
        quote_id = self.repo.insert_quote(
            {
                "branch_id": branch_id,
                "quote_no": number,
                "customer": customer["cCode"],
                "customer_name": text(customer.get("cName")),
                "contact_uid": contact,
                "opportunity": opportunity,
                "salesperson": salesperson,
                "team": team,
                "currency": currency,
                "lang": lang,
                "current_revision": 1,
                "status": "draft",
                "utm_campaign": text(lead.get("cCampaign")),
                "version": 1,
                "created_at": now,
                "created_by": self._user(),
            }
        )
        usage = self.refs.get("usage")
        if usage is not None:  # the plan's meter (0040 §6): 409 quota_exhausted rolls everything back
            usage(METER, f"quote_root:{quote_id}", ref_type=RES_QUOTE, ref_id=number)
        rev_id = self.repo.insert_revision(
            {
                **rev,
                "quote_id": quote_id,
                "revision": 1,
                "status": "draft",
                "created_at": now,
                "created_by": self._user(),
            }
        )
        self.repo.replace_lines(rev_id, rows)
        return self._view_after(quote_id, change)

    def _view_after(self, quote_id: int, change: CustomerChange | None) -> Row:
        """The quote as saved, with what its new customer did to its prices (customerChange) when it changed."""
        out = self.view(self._root(quote_id))
        if change is not None:
            out[REPORT] = change.report(out["revision"]["lines"])
        return out

    def _check_contact(self, customer: Row, uid: str) -> None:
        if uid and not any(text(c.get("cUid")) == uid for c in customer.get("contacts", [])):
            raise AppError("unknown_ref", "cContactUid")

    def update(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None) -> Row:
        """PUT: the header and the lines of the current revision, while it is Draft or Approved (an approved one goes
        back to Draft; its approval is kept but no longer matches: send answers approval_stale). Version required.
        Another customer: the quote takes its currency, language, ship-to address, taxes, terms and prices
        (docs/decisions/0050); an approval given for the old customer no longer holds."""
        sent = versioning.expected(payload, if_match)
        root = self._root(quote_id, lock=True)
        versioning.check({"iVersion": root["version"]}, sent, required=True)
        rev = self._current(root, lock=True)
        if rev["status"] not in EDITABLE:
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        body = dict(payload)
        values: Row = {}
        customer_code = text(body.get("cCustomer")) or root["customer"]
        same = same_code(customer_code, root["customer"])
        if not same:
            if int(root["opportunity"] or 0) or int(rev["revision"]) > 1:
                raise AppError("invalid_value", "cCustomer", detail="the customer of a revised or opportunity quote")
            customer = self._customer(customer_code)
            values.update(
                {
                    "customer": customer["cCode"],
                    "customer_name": text(customer.get("cName")),
                    "currency": self._currency_of(customer),
                    "contact_uid": "",
                    "lang": (text(customer.get("cLang")) or root["lang"]).lower(),
                }
            )
        else:
            customer = self._customer(root["customer"])
        currency = values.get("currency", root["currency"])
        # the lines (and the header sent) are still those of the old customer
        moved = not same and not same_code(priced_for(body), customer["cCode"])
        if "cLang" in body and (same or not stale("cLang", body, {"cLang": root["lang"]}, moved)):
            lang = (text(body.get("cLang")) or root["lang"]).lower()
            if lang not in S.LANGS:
                raise AppError("invalid_choice", "cLang")
            values["lang"] = lang
        if "cContactUid" in body and (
            same or not stale("cContactUid", body, {"cContactUid": root["contact_uid"]}, moved)
        ):
            self._check_contact(customer, text(body.get("cContactUid")))
            values["contact_uid"] = text(body.get("cContactUid"))
        for api, col in (("cSalesperson", "salesperson"), ("cTeam", "team")):
            if api in body:
                values[col] = text(body.get(api))
        was = self._header_of(rev)
        header = {**was, **{k: v for k, v in body.items() if k != "lines"}, "cCustomer": customer["cCode"]}
        if not same:
            header.update({f: "" for f in ("cShipTo", "cTermCode", "cTermDesc") if stale(f, body, was, moved)})
        accepted = (was["cTermCode"], customer.get("cTermCode"))
        check_term(self.refs.get("payment_terms"), header.get("cTermCode"), accepted, True, [])
        stored = [self._line_view(ln, root["currency"]) for ln in self.repo.lines(int(rev["id"]))]
        lines, change = self._customer_change(
            body, root, stored, customer, currency, body["lines"] if "lines" in body else stored
        )
        lang = values.get("lang", root["lang"])
        new, rows, _w = self.compute(header, lines, currency, lang, True, stored if same else None)
        if not same:
            new["approval_hash"] = ""
        new["status"] = "draft"
        new["version"] = int(rev["version"]) + 1
        values.update({"status": "draft", "version": int(root["version"]) + 1})
        self._store_revision(int(rev["id"]), new, rows)
        self.repo.update_quote(quote_id, values)
        if change is not None and not same:
            old = {**was, "cLang": root["lang"], "cTaxGroup": rev["tax_group"], "cContactUid": root["contact_uid"]}
            now = {
                **self._header_of(self._current(self._root(quote_id))),
                "cLang": lang,
                "cTaxGroup": new["tax_group"],
                "cContactUid": values["contact_uid"],
            }
            change.header = header_changes(old, now, (*CUSTOMER_FIELDS, "cContactUid"))
        return self._view_after(quote_id, change)

    @staticmethod
    def _header_of(rev: Row) -> Row:
        return {
            "cReference": rev["reference"],
            "dDate": _day(rev["date"]),
            "dValidUntil": _day(rev["valid_until"]),
            "cShipTo": rev["ship_to"],
            "cDeliveryTerms": rev["delivery_terms"],
            "cTermCode": rev["term_code"],
            "cTermDesc": rev["term_desc"],
            "cNotes": rev["notes"],
            "cCustomerNotes": rev["customer_notes"],
            "cTermsText": rev["terms_text"],
        }

    def delete(self, quote_id: int, if_match: str | None) -> None:
        """A quote never sent (0041 §4.2): its number stays used and the quota is not given back."""
        sent = versioning.expected(None, if_match)
        root = self._root(quote_id, lock=True)
        versioning.check({"iVersion": root["version"]}, sent)
        rev = self._current(root, lock=True)
        if rev["status"] not in ("draft", "pending", "approved") or self.repo.ever_sent(quote_id):
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        self.repo.delete_quote(quote_id)

    # ------------------------------------------------------------ the actions
    def _action(
        self, quote_id: int, payload: Mapping[str, Any], if_match: str | None, version: bool
    ) -> tuple[Row, Row]:
        """The locked root and its current revision for an action on `revision` (its number): 409 stale_version
        (when `version`), 409 revision_superseded for another revision than the current one."""
        sent = versioning.expected(payload, if_match) if version else None
        root = self._root(quote_id, lock=True)
        if version:
            versioning.check({"iVersion": root["version"]}, sent, required=True)
        number = self._revision_number(payload)
        rev = self._current(root, lock=True)
        if number != int(rev["revision"]):
            other = self.repo.revision(quote_id, number)
            if other is None:
                raise AppError("unknown_ref", "revision")
            if other["status"] == "accepted":
                raise AppError("already_accepted", "revision", status=409, detail=str(other["revision"]))
            raise AppError("revision_superseded", "revision", status=409, detail=str(rev["revision"]))
        return root, rev

    @staticmethod
    def _revision_number(payload: Mapping[str, Any]) -> int:
        raw = text(payload.get("revision"))
        if not raw:
            raise AppError("required", "revision")
        if not raw.isdigit() or int(raw) < 1:
            raise AppError("invalid_value", "revision")
        return int(raw)

    def _event(
        self,
        root: Row,
        rev: Row | None,
        kind: str,
        actor_kind: str = "user",
        actor: str | None = None,
        **extra: Any,
    ) -> int:
        return self.repo.add_event(
            {
                "quote_id": int(root["id"]),
                "revision_id": int(rev["id"]) if rev is not None else None,
                "kind": kind,
                "actor_kind": actor_kind,
                "actor": self._user() if actor is None else actor,
                "correlation_id": correlation.current()[:80],
                "created_at": clock.utcnow(),
                **extra,
            }
        )

    def _touch(self, root: Row, rev: Row, status: str, rev_values: Row) -> None:
        self.repo.update_revision(int(rev["id"]), {**rev_values, "status": status, "version": int(rev["version"]) + 1})
        self.repo.update_quote(int(root["id"]), {"status": status, "version": int(root["version"]) + 1})

    def _needs_approval(self, rev: Row) -> bool:
        threshold = self._threshold()
        return threshold is not None and to_decimal(rev["max_discount_pct"]) > threshold

    def submit(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None) -> Row:
        root, rev = self._action(quote_id, payload, if_match, True)
        if rev["status"] != "draft":
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        if not self._needs_approval(rev):
            raise AppError("invalid_state", "cApprovalStatus", status=409, detail="not_required")
        self._touch(root, rev, "pending", {"approval_status": "pending", "reject_reason": ""})
        self._event(root, rev, "approval_requested", detail={"maxDiscountPct": quantity(rev["max_discount_pct"])})
        return self.view(self._root(quote_id))

    def _is_owner(self) -> bool:
        user = self.refs["user"]()
        if user is None:
            return True  # the API key / an Agent Key act for the company
        if user.get("is_admin"):
            return True
        owner = self.refs.get("owner_id")
        return owner is not None and owner(tenant.account_id()) == user.get("id")

    def approve(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None) -> Row:
        root, rev = self._action(quote_id, payload, if_match, True)
        if rev["status"] != "pending":
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        author = text(rev["created_by"]).lower()
        if author and author == self._user().lower() and not self._is_owner():
            raise AppError("self_approval", "revision", status=403)
        lines = self.repo.lines(int(rev["id"]))
        digest = self._content_hash(rev, lines, root["currency"])
        self._touch(
            root,
            rev,
            "approved",
            {
                "approval_status": "approved",
                "approval_hash": digest,
                "approved_by": self._user(),
                "approved_at": clock.utcnow(),
            },
        )
        self._event(root, rev, "approved", detail={"approvalHash": digest})
        return self.view(self._root(quote_id))

    def reject(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None) -> Row:
        root, rev = self._action(quote_id, payload, if_match, True)
        reason = text(payload.get("reason"))[:1000]
        if not reason:
            raise AppError("required", "reason")
        if rev["status"] != "pending":
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        self._touch(root, rev, "draft", {"approval_status": "rejected", "reject_reason": reason, "approval_hash": ""})
        self._event(root, rev, "rejected", detail={"reason": reason})
        return self.view(self._root(quote_id))

    # ------------------------------------------------------------ sending (0041 §4.5)
    def _recipients(self, customer: Row, raw: Any) -> list[Row]:
        if raw in (None, ""):
            return []
        if not isinstance(raw, list):
            raise AppError("invalid_value", "recipients")
        contacts = {text(c.get("cUid")): c for c in customer.get("contacts", []) if text(c.get("cUid"))}
        out: list[Row] = []
        seen: set[str] = set()
        from powererp.core.mail import valid_email

        for i, r in enumerate(raw):
            f = f"recipients[{i}]"
            if not isinstance(r, Mapping):
                raise AppError("invalid_value", f)
            uid = text(r.get("contactUid"))
            email = text(r.get("email")).strip()
            name = text(r.get("name"))
            if uid:
                c = contacts.get(uid)
                if c is None:
                    raise AppError("unknown_ref", f"{f}.contactUid")
                email, name = text(c.get("cEmail")).strip(), text(c.get("cName"))
                if not email:
                    raise AppError("required", f"{f}.email", detail="the contact has no e-mail")
            if not email:
                raise AppError("required", f"{f}.email")
            if not valid_email(email):
                raise AppError("invalid_value", f"{f}.email")
            if email.lower() in seen:
                continue
            seen.add(email.lower())
            out.append({"email": email, "contactUid": uid, "name": name})
        if len(out) > 20:
            raise AppError("out_of_range", "recipients", detail="20 at most")
        return out

    def snapshot(self, root: Row, rev: Row, lines: list[Row]) -> Row:
        """What the revision shows, frozen at send (decision 0017): the company identity (0032), the customer and its
        addresses, the lines, the taxes, the totals and the terms, as stored (amounts as text)."""
        company = self.refs["company"]()
        customer = self.refs["customers"].find(root["customer"]) or {}
        contact: Row = next(
            (c for c in customer.get("contacts", []) if root["contact_uid"] and c.get("cUid") == root["contact_uid"]),
            {},
        )
        currency = root["currency"]
        return {
            "company": {
                "name": text(company.get("cLegalName")) or text(company.get("cName")),
                "tradeName": text(company.get("cName")),
                "address": self._address(company),
                "phone": text(company.get("cPhone")),
                "email": text(company.get("cEmail")),
                "website": text(company.get("cWebsite")),
                "neq": text(company.get("cNEQ")),
                "taxNumbers": [
                    {
                        "code": text(t.get("cTaxCode")),
                        # the QST's kind is "pst": its name comes from its code or its jurisdiction (calc.tax_label)
                        "labelFR": calc.tax_label(t.get("cTaxCode"), "fr", t),
                        "labelEN": calc.tax_label(t.get("cTaxCode"), "en", t),
                        "number": text(t.get("cRegistrationNo")),
                    }
                    for t in company.get("taxNumbers", [])
                ],
                "logo": self.refs["logo"](),
            },
            "quote": {
                "id": int(root["id"]),
                "number": root["quote_no"],
                "revision": int(rev["revision"]),
                "date": _day(rev["date"]),
                "validUntil": _day(rev["valid_until"]),
                "reference": rev["reference"],
                "lang": root["lang"],
                "currency": currency,
                "decimals": self._decimals(currency),
                "salesperson": root["salesperson"],
                "termCode": rev["term_code"],
                "termDesc": rev["term_desc"],
                # the term in both languages: the buyer's page switched to the other language shows it in that one
                "termDescs": {lg: self._term_desc(rev["term_code"], lg) for lg in S.LANGS},
                "deliveryTerms": rev["delivery_terms"],
                "termsText": rev["terms_text"],
                "customerNotes": rev["customer_notes"],
            },
            "customer": {
                "code": root["customer"],
                "name": text(customer.get("cLegalName")) or root["customer_name"],
                "billTo": rev["bill_to_address"] or {},
                "shipTo": rev["ship_to_address"] or {},
                "contactName": text(contact.get("cName")),
            },
            "lines": [
                {
                    "seq": int(ln["seq"]),
                    "type": ln["line_type"],
                    "product": ln["product"],
                    "description": ln["description"],
                    "qty": quantity(ln["qty"]) if ln["line_type"] in PRICED else "",
                    "uom": ln["uom"],
                    "price": unit_cost(ln["price"]) if ln["line_type"] in PRICED else "",
                    "discountPct": quantity(ln["discount_pct"]) if ln["line_type"] in PRICED else "",
                    "netPrice": unit_cost(ln["net_price"]) if ln["line_type"] in PRICED else "",
                    "amount": self._money(ln["amount"], currency) if ln["line_type"] in PRICED else "",
                    "taxes": [
                        {"code": t["tax_code"], "rate": quantity(t["rate"]), "tax": self._money(t["tax"], currency)}
                        for t in ln.get("taxes", [])
                    ],
                }
                for ln in lines
            ],
            "totals": {
                "subTotal": self._money(rev["sub_total"], currency),
                "discountTotal": self._money(rev["discount_total"], currency),
                "taxes": self._labelled(rev["taxes"] or []),
                "taxTotal": self._money(rev["tax_total"], currency),
                "total": self._money(rev["total"], currency),
            },
        }

    @staticmethod
    def pdf_context(snap: Mapping[str, Any], lang: str, draft: bool, url: str | None = None) -> Row:
        """The context of the quote template (the PDF CONTEXT CONTRACT of the wave), every amount formatted for the
        language and the quote's currency from the snapshot (FR "1 241,73 $", EN "$1,241.73"; in USD "1 241,73 $ US",
        "US$1,241.73")."""
        lang = lang if lang in S.LANGS else "fr"
        q, c, cu = snap["quote"], snap["company"], snap["customer"]
        cur, dec = q["currency"], int(q["decimals"]) if text(q.get("decimals")) else 2  # 0: the yen has none

        def m(v: Any) -> str:
            return money(v or 0, lang, cur, dec) if text(v) != "" else ""

        def lines_of(a: Mapping[str, Any]) -> list[str]:
            city = " ".join(x for x in (text(a.get("cCity")), text(a.get("cProvince")), text(a.get("cZipCode"))) if x)
            country = text(a.get("cCountry"))
            out = [text(a.get("cName")), text(a.get("cAddress1")), text(a.get("cAddress2")), city]
            if country not in ("", "CA"):
                out.append(country)
            return [x for x in out if x]

        label = "labelEN" if lang == "en" else "labelFR"
        short = "cLabelEN" if lang == "en" else "cLabelFR"
        # the short name of each tax in the language (B-08: EN "GST" / "QST", FR "TPS" / "TVQ"), also for the line
        # notes ("Taxes: GST, QST"); a snapshot frozen before the names were kept: from its code
        names = {
            text(t["cTaxCode"]).upper(): t.get(short) or calc.tax_label(t["cTaxCode"], lang)
            for t in snap["totals"]["taxes"]
        }

        def tax_name(code: Any) -> str:
            return names.get(text(code).upper()) or calc.tax_label(code, lang)

        bill_to = lines_of(cu.get("billTo") or {})
        if bill_to and bill_to[0] == cu["name"]:  # the customer's name is printed above the address (B-30)
            bill_to = bill_to[1:]
        ship_to = lines_of(cu.get("shipTo") or {})
        ship_name = ship_to.pop(0) if ship_to and text((cu.get("shipTo") or {}).get("cName")) else ""
        terms = q.get("termDescs") or {}
        return {
            "company": {
                "name": c["name"],
                "tradeName": c.get("tradeName", ""),
                # the address only: the names are printed above it, each once (the legal name when it differs)
                "address": lines_of({k: v for k, v in (c.get("address") or {}).items() if k != "cName"}),
                "phone": c.get("phone", ""),
                "email": c.get("email", ""),
                "website": c.get("website", ""),
                "neq": c.get("neq", ""),
                # the registration numbers under the name of the tax in the language ("GST 123456789 RT0001", B-08)
                "taxNumbers": [
                    {"code": t.get(label) or t["code"], "label": t[label], "number": t["number"]}
                    for t in c["taxNumbers"]
                ],
                "logoUrl": c.get("logo", ""),
            },
            "doc": {
                "kind": "quote",
                "number": f"{q['number']}-R{q['revision']}",
                "revision": q["revision"],
                # written in the language (B-30): "23 décembre 2026" / "December 23, 2026", as the invoices
                "date": format_date(q["date"], lang),
                "validUntil": format_date(q["validUntil"], lang),
                "reference": q.get("reference", ""),
                "lang": lang,
                "currency": cur,
                "draft": bool(draft),
            },
            "customer": {
                "code": cu["code"],
                "name": cu["name"],
                "billTo": bill_to,
                "shipTo": ship_to,
                "shipToName": ship_name,  # the ship-to's own name above its address, not the customer's again
                "contactName": cu.get("contactName", ""),
            },
            "salesperson": q.get("salesperson", ""),
            "lines": [
                {
                    "seq": ln["seq"],
                    "type": ln["type"],
                    "product": ln["product"],
                    "description": ln["description"],
                    "qty": number_for(ln["qty"], lang) if ln["qty"] != "" else "",
                    "uom": ln["uom"],
                    "price": m(ln["price"]),
                    "discountPct": number_for(ln["discountPct"], lang) if ln["discountPct"] != "" else "",
                    "netPrice": m(ln["netPrice"]),
                    "amount": m(ln["amount"]),
                    "taxes": [
                        {"code": tax_name(t["code"]), "rate": number_for(t["rate"], lang), "tax": m(t["tax"])}
                        for t in ln["taxes"]
                    ],
                }
                for ln in snap["lines"]
            ],
            "totals": {
                "subTotal": m(snap["totals"]["subTotal"]),
                # no line under the subtotal for a quote without a discount
                "discountTotal": (
                    m(snap["totals"]["discountTotal"]) if to_decimal(snap["totals"]["discountTotal"]) else ""
                ),
                "taxes": [
                    {
                        # the name in the language as its code too: "GST 5 %", never "GST (TPS)" (B-08)
                        "code": tax_name(t["cTaxCode"]),
                        "label": tax_name(t["cTaxCode"]),
                        "rate": number_for(t["dRate"], lang),
                        "base": m(t["dBase"]),
                        "tax": m(t["dTax"]),
                    }
                    for t in snap["totals"]["taxes"]
                ],
                "taxTotal": m(snap["totals"]["taxTotal"]),
                "total": m(snap["totals"]["total"]),
            },
            "terms": {
                "paymentTerm": terms.get(lang) or q.get("termDesc") or q.get("termCode", ""),
                "deliveryTerms": q.get("deliveryTerms", ""),
                "termsText": q.get("termsText", ""),
                "customerNotes": q.get("customerNotes", ""),
            },
            "acceptance": {"url": url} if url else None,
        }

    def _render(self, snap: Row, lang: str, draft: bool) -> bytes:
        return self.refs["renderer"]().render("quote", self.pdf_context(snap, lang, draft), lang)

    def send(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None, base_url: Callable[[], str]) -> Row:
        """Send the current revision (0041 §4.5): approval checked (approval_required / approval_stale), the PDF
        rendered and stored, the snapshot frozen, one e-mail per recipient with the PDF (and its own link on Team and
        up), a `sent` event with the recipients and the PDF hash. {"manual": true} marks it sent with no e-mail.
        base_url() gives the links' address (ERP_PUBLIC_URL); it is asked only when links are made, before anything is
        written, so its 503 mail_not_configured leaves nothing behind."""
        root, rev = self._action(quote_id, payload, if_match, True)
        manual = payload.get("manual") is True or text(payload.get("manual")).lower() == "true"
        if rev["status"] not in ("draft", "approved"):
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        lines = self.repo.lines(int(rev["id"]))
        if not any(ln["line_type"] in PRICED for ln in lines):
            raise AppError("required", "lines")
        if rev["valid_until"] < clock.today():
            raise AppError("quote_expired", "dValidUntil", status=409, detail=_day(rev["valid_until"]))
        if self._needs_approval(rev):
            digest = self._content_hash(rev, lines, root["currency"])
            if rev["approval_status"] == "approved" and rev["approval_hash"] != digest:
                raise AppError("approval_stale", "revision", status=409)
            if rev["status"] != "approved" or rev["approval_hash"] != digest:
                raise AppError("approval_required", "revision", status=409, detail=quantity(rev["max_discount_pct"]))
        customer = self.refs["customers"].find(root["customer"]) or {}
        recipients = [] if manual else self._recipients(customer, payload.get("recipients"))
        if not manual and not recipients:
            raise AppError("required", "recipients")
        template = text(payload.get("templateCode")) or "quote_send"
        if not template.startswith("quote_") or not template.replace("_", "").isalnum():
            raise AppError("invalid_choice", "templateCode")
        message = text(payload.get("message"))[:MAX_TEXT]
        mail = self.refs["mail"]() if not manual else None
        if not manual and mail is None:
            raise AppError("mail_not_configured", status=503)
        links = not manual and self._allows(LINKS_FEATURE)
        base = base_url().rstrip("/") if links else ""
        snap = self.snapshot(root, rev, lines)
        terms = canonical_hash(snap)
        pdf = self._render(snap, root["lang"], False)
        digest = hashlib.sha256(pdf).hexdigest()
        number = f"{root['quote_no']}-R{rev['revision']}"
        attachment = self.repo.add_attachment(
            {
                "res_model": RES_REVISION,
                "res_id": int(rev["id"]),
                "filename": f"{number}.pdf",
                "mime": "application/pdf",
                "size_bytes": len(pdf),
                "sha256": digest,
                "content": pdf,
                "portal_visible": True,
                "created_by": self._user(),
                "created_at": clock.utcnow(),
            }
        )
        outgoing = []
        if not manual:
            expires = self._end_of_day(rev["valid_until"])
            for r in recipients:
                url = ""
                if links:
                    token = f"q{tenant.company_id()}_{secrets.token_urlsafe(24)}"
                    self.repo.add_link(
                        {
                            "revision_id": int(rev["id"]),
                            "recipient_email": r["email"],
                            "contact_uid": r["contactUid"],
                            "token_hash": token_hash(token),
                            "expires_at": expires,
                            "created_at": clock.utcnow(),
                        }
                    )
                    url = f"{base}/q/{token}"
                outgoing.append(self._mail(mail, root, rev, snap, r, template, message, url, pdf, number))
        now = clock.utcnow()
        self._touch(
            root,
            rev,
            "sent",
            {
                "sent_at": now,
                "sent_by": self._user(),
                "snapshot": snap,
                "pdf_attachment_id": attachment,
                "pdf_sha256": digest,
            },
        )
        event = self._event(
            root,
            rev,
            "sent",
            recipients=[{"email": r["email"], "contactUid": r["contactUid"]} for r in recipients],
            detail={"pdfSha256": digest, "manual": manual, "links": bool(links), "template": template},
            terms_hash=terms,
            attachment_id=attachment,
        )
        for out in outgoing:  # after the commit of the request (core/mail.py): nothing goes if the send fails
            assert mail is not None
            mail.send(out)
        result = self.view(self._root(quote_id))
        result["event"] = {
            "id": event,
            "cKind": "sent",
            "recipients": [r["email"] for r in recipients],
            "cPdfSha256": digest,
            "lLinks": bool(links),
        }
        return result

    def _mail(
        self,
        mail: Any,
        root: Row,
        rev: Row,
        snap: Row,
        recipient: Row,
        template: str,
        message: str,
        url: str,
        pdf: bytes,
        number: str,
    ) -> Any:
        lang = root["lang"]
        ctx = self.pdf_context(snap, lang, False)
        values = {
            "company": ctx["company"]["tradeName"] or ctx["company"]["name"],
            "number": number,
            "customer": ctx["customer"]["name"],
            "contact": recipient.get("name") or ctx["customer"]["contactName"],
            "total": ctx["totals"]["total"],
            "valid_until": ctx["doc"]["validUntil"],
            "message": message,
            "link": (("Consulter et accepter : " if lang == "fr" else "View and accept: ") + url) if url else "",
        }
        try:
            out = mail.prepare(
                "quote", recipient["email"], template, lang, values, tenant.account_id(), tenant.company_id()
            )
        except FileNotFoundError:
            raise AppError("invalid_choice", "templateCode") from None
        out.message.add_attachment(pdf, maintype="application", subtype="pdf", filename=f"{number}.pdf")
        return out

    def _end_of_day(self, day: date) -> datetime:
        tz: ZoneInfo = business_tz()  # type: ignore[assignment]
        return datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=tz).astimezone(UTC) - timedelta(
            microseconds=1
        )

    # ------------------------------------------------------------ acceptance (0041 §4.5)
    def _check_acceptable(self, root: Row, rev: Row) -> Row | None:
        """None: the revision may be accepted now; a row: it is accepted already (the recorded acceptance, answered
        again with no new event, QA-18). 409 already_accepted / revision_superseded / quote_expired / invalid_state."""
        if rev["status"] == "accepted":
            return rev
        accepted = self.repo.accepted_revision(int(root["id"]))
        if accepted is not None:
            raise AppError("already_accepted", "revision", status=409, detail=str(accepted["revision"]))
        if rev["status"] == "superseded" or int(rev["revision"]) != int(root["current_revision"]):
            raise AppError("revision_superseded", "revision", status=409, detail=str(root["current_revision"]))
        if rev["status"] == "expired" or (rev["status"] == "sent" and rev["valid_until"] < clock.today()):
            raise AppError("quote_expired", "revision", status=409, detail=_day(rev["valid_until"]))
        if rev["status"] != "sent":
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        return None

    def _accepted(self, root: Row, rev: Row, method: str, name: str, at: datetime, event: Row) -> None:
        self._touch(root, rev, "accepted", {"accepted_at": at, "accepted_name": name[:200], "accept_method": method})
        terms = canonical_hash(rev["snapshot"]) if rev.get("snapshot") else ""
        self._event(root, rev, "accepted", terms_hash=terms, **event)
        # the owner is told through the outbox, in the acceptance's transaction (committed together, 0041 §4.5)
        self.refs["publish"](
            ACCEPTED_EVENT,
            {
                "quote": str(root["id"]),
                "quoteNo": root["quote_no"],
                "revision": str(rev["revision"]),
                "method": method,
                "salesperson": root["salesperson"],
                "customer": root["customer"],
            },
        )

    def _acceptance_view(self, quote_id: int, replayed: bool) -> Row:
        out = self.view(self._root(quote_id))
        out["replayed"] = replayed
        return out

    def accept(self, quote_id: int, payload: Mapping[str, Any]) -> Row:
        """Manual acceptance by staff (every plan): who accepted, when, and the evidence (a file of the quote, or a
        note): 422 required/evidence without one. A second accept of the accepted revision answers it again."""
        root, rev = self._lock_revision(quote_id, payload)
        done = self._check_acceptable(root, rev)
        if done is not None:
            return self._acceptance_view(quote_id, True)
        name = text(payload.get("acceptedBy")).strip()
        if not name:
            raise AppError("required", "acceptedBy")
        raw_at = text(payload.get("acceptedAt"))
        at = clock.utcnow()
        if raw_at:
            try:
                parsed = datetime.fromisoformat(raw_at)
            except ValueError:
                raise AppError("invalid_value", "acceptedAt") from None
            at = (parsed if parsed.tzinfo else parsed.replace(tzinfo=business_tz())).astimezone(UTC)
            if at > clock.utcnow() + timedelta(minutes=5):
                raise AppError("out_of_range", "acceptedAt", detail="not in the future")
        note = text(payload.get("evidenceNote")).strip()[:MAX_TEXT]
        raw_att = text(payload.get("evidenceAttachmentId"))
        attachment_id = None
        if raw_att:
            if not raw_att.isdigit():
                raise AppError("invalid_value", "evidenceAttachmentId")
            att = self.repo.attachment(int(raw_att))
            if att is None or att["res_model"] != RES_QUOTE or int(att["res_id"]) != quote_id:
                raise AppError("unknown_ref", "evidenceAttachmentId")
            attachment_id = int(raw_att)
        if attachment_id is None and not note:
            raise AppError("required", "evidence")
        self._accepted(
            root,
            rev,
            "manual",
            name,
            at,
            {"detail": {"acceptedBy": name, "acceptedAt": _iso(at), "note": note}, "attachment_id": attachment_id},
        )
        return self._acceptance_view(quote_id, False)

    def _lock_revision(self, quote_id: int, payload: Mapping[str, Any]) -> tuple[Row, Row]:
        root = self._root(quote_id, lock=True)
        number = self._revision_number(payload)
        rev = self.repo.revision(quote_id, number, lock=True)
        if rev is None:
            raise AppError("unknown_ref", "revision")
        return root, rev

    def decline(self, quote_id: int, payload: Mapping[str, Any]) -> Row:
        root, rev = self._lock_revision(quote_id, payload)
        reason = text(payload.get("reason")).strip()[:1000]
        if rev["status"] == "declined":
            return self._acceptance_view(quote_id, True)
        if rev["status"] == "accepted":
            raise AppError("already_accepted", "revision", status=409, detail=str(rev["revision"]))
        self._check_acceptable(root, rev)
        if not reason:
            raise AppError("required", "reason")
        self._touch(root, rev, "declined", {"decline_reason": reason, "declined_at": clock.utcnow()})
        self._event(root, rev, "declined", detail={"reason": reason})
        return self._acceptance_view(quote_id, False)

    def add_attachment(self, quote_id: int, filename: str, mime: str, content: bytes) -> Row:
        """A file of the quote (the evidence of a manual acceptance: a signed copy, a purchase order)."""
        self._root(quote_id)
        name = text(filename).strip().replace("\\", "/").split("/")[-1][:200]
        if not name:
            raise AppError("required", "filename")
        if not content:
            raise AppError("required", "file")
        if len(content) > MAX_ATTACHMENT:
            raise AppError("out_of_range", "file", detail=f"{MAX_ATTACHMENT // (1024 * 1024)} MB at most")
        digest = hashlib.sha256(content).hexdigest()
        att = self.repo.add_attachment(
            {
                "res_model": RES_QUOTE,
                "res_id": quote_id,
                "filename": name,
                "mime": (text(mime) or "application/octet-stream")[:100],
                "size_bytes": len(content),
                "sha256": digest,
                "content": content,
                "created_by": self._user(),
                "created_at": clock.utcnow(),
            }
        )
        return {"id": att, "cFilename": name, "cMime": text(mime), "iSize": len(content), "cSha256": digest}

    @staticmethod
    def decode_base64(value: Any) -> bytes:
        try:
            return base64.b64decode(text(value), validate=True)
        except (binascii.Error, ValueError):
            raise AppError("invalid_value", "contentBase64") from None

    # ------------------------------------------------------------ revisions (0041 §4.3)
    def revise(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None) -> Row:
        """Revision N+1 in draft (header and lines copied, prices kept); the old one superseded, its links revoked,
        its PDF and snapshot kept (QA-08). For the master, with its taxes, when its customer was merged since."""
        root, rev = self._action(quote_id, payload, if_match, True)
        if rev["status"] not in REVISABLE:
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        now = clock.utcnow()
        self.repo.update_revision(
            int(rev["id"]), {"status": "superseded", "superseded_at": now, "version": int(rev["version"]) + 1}
        )
        revoked = self.repo.revoke_links(int(rev["id"]), now)
        self._event(root, rev, "superseded", detail={"by": int(rev["revision"]) + 1})
        if revoked:
            self._event(root, rev, "link_revoked", detail={"links": revoked})
        today = clock.today()
        length = max((rev["valid_until"] - rev["date"]).days, 1)
        # copied as stored, never recomputed: an archived product, an inactive customer, a UOM or a minimum price
        # changed since must not block the revision (0041 §4.3, QA-04); reprice is the way to refresh the prices
        new: Row = {k: copy.deepcopy(rev[k]) for k in REVISION_CONTENT}
        new.update({"date": today, "valid_until": max(rev["valid_until"], today + timedelta(days=length))})
        rows = [
            {
                **{k: v for k, v in ln.items() if k not in LINE_OWN},
                "taxes": [{k: v for k, v in t.items() if k not in TAX_OWN} for t in ln.get("taxes", [])],
            }
            for ln in self.repo.lines(int(rev["id"]))
        ]
        merged = self._merged_into(root["customer"])
        customer: Row | None = None
        if merged:
            customer, changes, rows = self._for_master(root, {**rev, **new}, merged[-1], merged[:-1])
            new.update(changes)
        number = int(rev["revision"]) + 1
        new_id = self.repo.insert_revision(
            {
                **new,
                "quote_id": quote_id,
                "revision": number,
                "status": "draft",
                "created_at": now,
                "created_by": self._user(),
            }
        )
        self.repo.replace_lines(new_id, rows)
        values: Row = {"current_revision": number, "status": "draft", "version": int(root["version"]) + 1}
        if customer is not None:
            values.update({"customer": customer["cCode"], "customer_name": text(customer.get("cName"))})
        self.repo.update_quote(quote_id, values)
        return self.view(self._root(quote_id))

    def _merged_into(self, code: str) -> list[str]:
        """[the customer, those it was merged into one after the other (cMergedInto), the last one], [] when it was
        not merged: a quote sent before a merge keeps its customer, its next revision is for the last one."""
        chain = [code]
        while True:
            into = text((self.refs["customers"].find(chain[-1]) or {}).get("cMergedInto"))
            if not into or into.lower() in (c.lower() for c in chain):
                return chain if len(chain) > 1 else []
            chain.append(into)

    def _for_master(self, root: Row, rev: Row, master: str, merged: Sequence[str]) -> tuple[Row, Row, list[Row]]:
        """(the master, the columns, the lines) of a draft revision of a merged customer (`merged`: the customer of the
        quote first) once it is the master's: calculated as a save with the customer changed (its taxes, terms kept),
        except the currency and the prices of the quote, which stay, and the place of delivery. When a save would
        refuse a line (an archived product, a minimum price...), the lines stay as stored and only the taxes and the
        totals are calculated: neither a merge nor a revision waits for that."""
        customers = self.refs["customers"]
        ship_code = customers.merged_ship_to(master, merged, rev)
        customer = dict(customers.find(master))
        currency, lang = root["currency"], root["lang"]
        header = {**self._header_of(rev), "cCustomer": master, "cShipTo": ship_code}
        lines = self.repo.lines(int(rev["id"]))
        stored = [self._line_view(ln, currency) for ln in lines]
        try:
            new, rows, _w = self.compute(header, stored, currency, lang, True, stored)
            return customer, new, rows
        except AppError:
            pass
        ship = customers.ship_to(customer, ship_code)
        tax_group = customers.tax_group_for(customer, ship["cCode"] if ship else "")
        group = self.refs["tax_groups"].find(tax_group) if tax_group else None
        taxable = group is None or group.get("cTreatment") == "taxable"
        rows = [{k: v for k, v in ln.items() if k not in LINE_OWN} for ln in lines]
        for r in rows:
            if r["line_type"] in PRICED:
                product = self.refs["products"].find(r["product"]) or {}
                r["tax_group"] = self._line_tax_group(tax_group, taxable, product) if tax_group else ""
        new = self._totalled(
            header, customer, ship, rev["date"], rev["valid_until"], tax_group, rows, currency, lang, True, []
        )
        return customer, new, rows

    def customers_merged(self, codes: Sequence[str], master: str) -> None:
        """A merge of customers (crm_data/duplicates.py, in its transaction, the customers locked): the open quotes of
        the merged ones (never sent; whatever their salesperson or branch, as the invoices) become the master's, see
        _for_master(). Their version goes up: a screen open on one answers stale_version. An approval stays when the
        content approved and the amounts are the same; else the quote is a draft again, as after a save. The older
        revisions and the quotes issued keep their customer and snapshot (0017)."""
        for root in self.repo.open_of(codes):
            rev = self._current(root, lock=True)
            before = self._content_hash(rev, self.repo.lines(int(rev["id"])), root["currency"])
            customer, new, rows = self._for_master(root, rev, master, [root["customer"], *codes])
            same = before == self._content_hash(new, rows, root["currency"]) and all(
                to_decimal(new[k]) == to_decimal(rev[k]) for k in ("sub_total", "discount_total", "tax_total", "total")
            )
            status = "draft" if rev["status"] == "approved" and not same else rev["status"]
            self._store_revision(int(rev["id"]), {**new, "status": status, "version": int(rev["version"]) + 1}, rows)
            self.repo.update_quote(
                int(root["id"]),
                {
                    "customer": customer["cCode"],
                    "customer_name": text(customer.get("cName")),
                    "status": status,
                    "version": int(root["version"]) + 1,
                },
            )

    def reprice(self, quote_id: int, payload: Mapping[str, Any], if_match: str | None) -> Row:
        """Price the lines of the draft revision again (0041 §3): {"confirm": false} the before / after, nothing saved;
        {"confirm": true, "iVersion": n} applied. Manual prices are kept unless their number (1-based) is listed."""
        confirm = payload.get("confirm") is True or text(payload.get("confirm")).lower() == "true"
        only = payload.get("lines") or []
        if not isinstance(only, list) or not all(isinstance(n, int) and not isinstance(n, bool) for n in only):
            raise AppError("invalid_value", "lines")
        sent = versioning.expected(payload, if_match)
        root = self._root(quote_id, lock=confirm)
        versioning.check({"iVersion": root["version"]}, sent, required=confirm)
        rev = self._current(root, lock=confirm)
        if rev["status"] != "draft":
            raise AppError("invalid_state", "cStatus", status=409, detail=rev["status"])
        stored = [self._line_view(ln, root["currency"]) for ln in self.repo.lines(int(rev["id"]))]
        priced_index = [i for i, ln in enumerate(stored) if ln["cLineType"] in PRICED]
        priced = [stored[i] for i in priced_index]
        changes = self.refs["pricing"].reprice(priced, root["customer"], _day(rev["date"]), root["currency"], only)
        lines = copy.deepcopy(stored)
        for i, ch in zip(priced_index, changes, strict=True):
            if ch["lRepriced"]:
                lines[i]["dPrice"], lines[i]["dDiscountPct"] = ch["after"]["dPrice"], ch["after"]["dDiscountPct"]
        header = {**self._header_of(rev), "cCustomer": root["customer"]}
        new, rows, _w = self.compute(header, lines, root["currency"], root["lang"], confirm, stored)
        out: Row = {
            "id": quote_id,
            "confirmed": confirm,
            "lines": changes,
            "dTotalBefore": self._money(rev["total"], root["currency"]),
            "dTotalAfter": self._money(new["total"], root["currency"]),
            "cCurrency": root["currency"],
        }
        if not confirm:
            out["iVersion"] = int(root["version"])
            return out
        new["version"] = int(rev["version"]) + 1
        self._store_revision(int(rev["id"]), new, rows)
        self.repo.update_quote(quote_id, {"version": int(root["version"]) + 1})
        out["quote"] = self.view(self._root(quote_id))
        out["iVersion"] = out["quote"]["iVersion"]
        return out

    # ------------------------------------------------------------ the stored PDF
    def pdf(self, quote_id: int, number: int, draft: bool) -> tuple[bytes, str]:
        """(bytes, file name): the PDF stored at send (never rendered again, QA-04 / QA-08); draft=True renders the
        revision now with the DRAFT / BROUILLON watermark, not stored."""
        root = self._root(quote_id)
        rev = self.repo.revision(quote_id, number)
        if rev is None:
            raise NotFound()
        name = f"{root['quote_no']}-R{number}"
        if draft:
            snap = rev["snapshot"] or self.snapshot(root, rev, self.repo.lines(int(rev["id"])))
            return self._render(snap, root["lang"], True), f"{name}-draft.pdf"
        if rev["pdf_attachment_id"] is None:
            raise NotFound()
        att = self.repo.attachment(int(rev["pdf_attachment_id"]), with_content=True)
        if att is None:
            raise NotFound()
        return bytes(att["content"]), text(att["filename"]) or f"{name}.pdf"

    # ------------------------------------------------------------ expiry (0041 §4.3)
    def expire_due(self) -> int:
        """The sent revisions of the tenant's company whose validity ended before today (company time): expired, their
        links revoked, an `expired` event each. Returns how many."""
        now = clock.utcnow()
        n = 0
        for due in self.repo.due_expiry(clock.today()):
            root = self.repo.quote(int(due["quote_id"]), lock=True)
            rev = self.repo.revision_by_id(int(due["id"]), lock=True)
            if root is None or rev is None or rev["status"] != "sent" or rev["valid_until"] >= clock.today():
                continue
            self.repo.update_revision(
                int(rev["id"]), {"status": "expired", "expired_at": now, "version": int(rev["version"]) + 1}
            )
            if int(root["current_revision"]) == int(rev["revision"]):
                self.repo.update_quote(int(root["id"]), {"status": "expired", "version": int(root["version"]) + 1})
            revoked = self.repo.revoke_links(int(rev["id"]), now)
            self._event(root, rev, "expired", actor_kind="system", actor="system", detail={"links": revoked})
            n += 1
        return n

    # ------------------------------------------------------------ the public link (0041 §4.5, Team and up)
    def _link(self, token: str, lock: bool = False) -> tuple[Row, Row, Row]:
        """(link, root, revision) of a token of the tenant's company; 404 link_invalid when unknown, or when the
        company's plan no longer has the feature in write (downgrade, trial end, unpaid, suspended: also during the read
        window; history kept, the links work again if the feature comes back while they are valid)."""
        if not self._allows(LINKS_FEATURE):  # write access: links stop when the feature ends (0041 §12.1)
            raise AppError("link_invalid", status=404)
        link = self.repo.link_by_hash(token_hash(token), lock=lock)
        if link is None:
            raise AppError("link_invalid", status=404)
        rev = self.repo.revision_by_id(int(link["revision_id"]), lock=lock)
        root = self.repo.quote(int(rev["quote_id"]), lock=lock) if rev is not None else None
        if rev is None or root is None:
            raise AppError("link_invalid", status=404)
        return link, root, rev

    def link_state(self, link: Row, root: Row, rev: Row) -> str:
        """What the buyer can do: accept (open), accepted, declined, superseded, expired, revoked."""
        if rev["status"] in ("accepted", "declined"):
            return rev["status"]
        if rev["status"] == "superseded" or int(rev["revision"]) != int(root["current_revision"]):
            return "superseded"
        if rev["status"] == "expired" or rev["valid_until"] < clock.today() or link["expires_at"] < clock.utcnow():
            return "expired"
        if link["revoked_at"] is not None:
            return "revoked"
        return "open" if rev["status"] == "sent" else "revoked"

    def buyer_view(self, token: str, lang: str, ip: str, agent: str) -> Row:
        """The frozen revision as the buyer sees it (an allow-list: no internal notes, costs or margins) and what
        the buyer can do; the first view of a link records a `viewed` event."""
        link, root, rev = self._link(token)
        if rev["snapshot"] is None:
            raise AppError("link_invalid", status=404)
        lang = lang if lang in S.LANGS else root["lang"]
        if link["viewed_at"] is None and self.repo.mark_viewed(int(link["id"]), clock.utcnow()):
            self._event(
                root,
                rev,
                "viewed",
                actor_kind="link",
                actor=link["recipient_email"],
                ip_hash=self.ip_hash(ip),
                user_agent=agent[:300],
            )
        return {
            "state": self.link_state(link, root, rev),
            "lang": lang,
            "docLang": root["lang"],
            "doc": self.pdf_context(rev["snapshot"], lang, False),
            "acceptedBy": rev["accepted_name"] if rev["status"] == "accepted" else "",
            "accepted": _iso(rev["accepted_at"]),
        }

    def ip_hash(self, ip: str) -> str:
        """The buyer's address kept as an HMAC-SHA256 of "company:ip" with the server's secret key (decision 0043)."""
        if not ip:
            return ""
        secret = text(self.refs["secret"]())
        return hmac.new(secret.encode(), f"{tenant.company_id()}:{ip}".encode(), hashlib.sha256).hexdigest()

    def link_accept(self, token: str, payload: Mapping[str, Any], ip: str, agent: str) -> Row:
        """The buyer accepts on the link: typed name and the terms ticked (422 required/typedName,
        required/acceptTerms); the event keeps the recipient, the name, the terms hash, the time and the IP hash. A
        second accept answers the recorded acceptance (no new event); superseded / expired: 409."""
        link, _r, _v = self._link(token)
        root, rev = self.repo.quote(int(_r["id"]), lock=True), self.repo.revision_by_id(int(_v["id"]), lock=True)
        assert root is not None and rev is not None
        done = self._check_acceptable(root, rev)
        if done is not None:
            return self._public_result(rev, True)
        if link["revoked_at"] is not None or link["expires_at"] < clock.utcnow():
            raise AppError("link_invalid", status=404)
        name = text(payload.get("typedName")).strip()[:200]
        if not name:
            raise AppError("required", "typedName")
        terms = payload.get("acceptTerms")
        if not (terms is True or text(terms).lower() in ("true", "on", "1", "yes", "oui")):
            raise AppError("required", "acceptTerms")
        self._accepted(
            root,
            rev,
            "link",
            name,
            clock.utcnow(),
            {
                "actor_kind": "link",
                "actor": link["recipient_email"],
                "detail": {"typedName": name, "acceptTerms": True, "contactUid": link["contact_uid"]},
                "ip_hash": self.ip_hash(ip),
                "user_agent": agent[:300],
            },
        )
        return self._public_result(self.repo.revision_by_id(int(rev["id"])) or rev, False)

    def link_decline(self, token: str, payload: Mapping[str, Any], ip: str, agent: str) -> Row:
        link, _r, _v = self._link(token)
        root, rev = self.repo.quote(int(_r["id"]), lock=True), self.repo.revision_by_id(int(_v["id"]), lock=True)
        assert root is not None and rev is not None
        if rev["status"] == "declined":
            return self._public_result(rev, True)
        if rev["status"] == "accepted":
            raise AppError("already_accepted", "revision", status=409, detail=str(rev["revision"]))
        self._check_acceptable(root, rev)
        if link["revoked_at"] is not None or link["expires_at"] < clock.utcnow():
            raise AppError("link_invalid", status=404)
        reason = text(payload.get("reason")).strip()[:1000]
        if not reason:
            raise AppError("required", "reason")
        self._touch(root, rev, "declined", {"decline_reason": reason, "declined_at": clock.utcnow()})
        self._event(
            root,
            rev,
            "declined",
            actor_kind="link",
            actor=link["recipient_email"],
            detail={"reason": reason},
            ip_hash=self.ip_hash(ip),
            user_agent=agent[:300],
        )
        return self._public_result(self.repo.revision_by_id(int(rev["id"])) or rev, False)

    @staticmethod
    def _public_result(rev: Row, replayed: bool) -> Row:
        return {
            "status": rev["status"],
            "revision": int(rev["revision"]),
            "acceptedBy": rev["accepted_name"],
            "accepted": _iso(rev["accepted_at"]),
            "replayed": replayed,
        }


def accepted_handler(event: Any) -> None:
    """The handler of "sales.quote_accepted": the in-app notice is the quote's status and events; the owner's e-mail
    is added by the notifications work (it replaces this handler)."""
    logger.info("PowerERP: quote %s accepted", (getattr(event, "payload", {}) or {}).get("quoteNo"))


def company_ids_for_expiry(companies: Callable[[], list[int]]) -> list[int]:
    return list(companies())
