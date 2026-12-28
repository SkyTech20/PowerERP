"""The HTTP side of the quotes (decision 0041 §4 and §13; wave W3, task A). Business rules: quotes.py.

Staff routes (/api/v1, screen sales.quotes; IK = Idempotency-Key required, V = iVersion / If-Match required):
    GET  /api/v1/quotes                       the list (?status=&customer=&salesperson=&opportunity=&q=&sort=&page=&size=)
    POST /api/v1/quotes                       a new quote (revision 1 in draft; IK optional); 409 quota_exhausted on Free
    GET|PUT|DELETE /api/v1/quotes/<id>        the quote; PUT (V) = header + lines of the current draft revision
    POST /api/v1/quotes/calc                  the calculation without saving (lenient: warnings)
    POST /api/v1/quotes/<id>/submit|approve|reject   (IK, V) {revision, reason?}  feature approvals (module.40)
    POST /api/v1/quotes/<id>/send             (IK, V) {revision, recipients, templateCode, message, manual}
    POST /api/v1/quotes/<id>/accept           (IK) {revision, acceptedBy, acceptedAt, evidenceAttachmentId | evidenceNote}
    POST /api/v1/quotes/<id>/decline          (IK) {revision, reason}
    POST /api/v1/quotes/<id>/revise           (IK, V) {revision} -> 201
    POST /api/v1/quotes/<id>/reprice          (V when confirm) {confirm, lines[]}  feature sales.pricing_advanced
    POST /api/v1/quotes/<id>/attachments      an evidence file (multipart `file`, or JSON {filename, mime, contentBase64})
    GET  /api/v1/quotes/<id>/revisions, /revisions/<n>/pdf (?draft=1), /events
    GET|PUT /api/v1/sales/settings            discount approval and validity (PUT: sales.quotes:approve)
    GET  /api/v1/crm/leads/<no>/quotes        the quotes of an opportunity (screen crm.pipeline)
Public (no session; permissions.OPEN_PREFIXES "/q/"; limits per address):
    GET  /q/<token>                           the buyer's page (HTML, FR / EN switch ?lang=)
    POST /q/<token>/accept {typedName, acceptTerms} | /q/<token>/decline {reason}   JSON, or the page's form post
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast
from urllib.parse import urlsplit

from flask import Blueprint, Response, current_app, jsonify, render_template, request

from powererp.container import Container
from powererp.core import mail as mail_core
from powererp.core import outbox, tenant
from powererp.core.errors import AppError
from powererp.core.http import if_match, json_payload, versioned
from powererp.core.idempotency import HEADER as IDEMPOTENCY_HEADER
from powererp.core.idempotency import idempotent
from powererp.core.pdf import get_renderer
from powererp.core.record_scope import current_record_scope
from powererp.core.security import current_username
from powererp.core.values import text
from powererp.models.sales_quotes import QUOTE_STATUSES

from .. import views as saved_views
from .quotes import ACCEPTED_EVENT, QuoteService, accepted_handler, link_company
from .quotes_repository import QuoteRepository

F = TypeVar("F", bound=Callable[..., Any])
# The saved views of the quotes list (decision 0041 §2.3; static/js/screens/quotes.js): its filters and sorts
QUOTE_VIEWS = saved_views.ViewScreen(
    "sales.quotes",
    filters={"mode": ("list",), "status": QUOTE_STATUSES, "customer": None, "salesperson": None, "q": None},
    sorts=("-dCreated", "dCreated", "-cQuoteNo", "cQuoteNo", "cCustomer", "cStatus"),
)
EXPIRY_EVERY = 3600  # seconds: the expiry job looks every hour; a revision expires once its company's day is over
PUBLIC_PREFIX = "/q/"
# the public link's limits per address (per process): reads and changes in a window of WINDOW seconds
WINDOW = 600
READS_PER_WINDOW = 60
WRITES_PER_WINDOW = 10


def public_base() -> str:
    """The address the mailed quote links open: ERP_PUBLIC_URL, as the auth module's mail links. 503
    mail_not_configured (detail ERP_PUBLIC_URL) when it is not set or not an http(s) address: never the Host header
    of the request, since the link token lets its holder accept the quote."""
    base = os.environ.get("ERP_PUBLIC_URL", "").strip().rstrip("/")
    parts = urlsplit(base)
    if not base or parts.scheme not in ("http", "https") or not parts.netloc:
        raise mail_core.not_configured(detail="ERP_PUBLIC_URL")
    return base


def idempotency_required(view: F) -> F:
    """The POST actions of 0041 §13 marked IK: 422 required/Idempotency-Key without the header, then @idempotent."""
    inner = idempotent(view)

    @wraps(view)
    def run(*args: Any, **kwargs: Any) -> Any:
        if not text(request.headers.get(IDEMPOTENCY_HEADER)):
            raise AppError("required", IDEMPOTENCY_HEADER)
        return inner(*args, **kwargs)

    return cast(F, run)


class RateLimit:
    """A sliding window of hits per key (the public link: per address and kind), in this process."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float = WINDOW) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 10000:  # forget the idle keys
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] > window]:
                    self._hits.pop(k, None)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITS = RateLimit()


def register(bp: Blueprint, c: Container) -> QuoteService:
    from powererp import database
    from powererp.modules.audit import client_ip
    from powererp.modules.auth import current_user

    def usage(meter: str, request_id: str, **kw: Any) -> Any:
        return c.get("usage").consume(tenant.company_id(), meter, request_id, **kw)

    def owner_id(account_id: int) -> int | None:
        return c.get("trial_repository").owner_id(account_id) if "trial_repository" in c else None

    refs = {
        "customers": c.get("customers"),
        "products": c.get("products"),
        "pricing": c.get("pricing"),
        "tax_calculator": c.get("tax_calculator"),
        "tax_groups": c.get("tax_groups"),
        "tax_codes": lambda: c.get("tax_codes").list(),
        "payment_terms": c.get("payment_terms"),  # the term's text in the quote's language (B-11)
        "currency_decimals": c.get("currencies").decimals,
        "company_currency": lambda: c.get("company_profile").get().get("cCurrency") or "CAD",
        "numbering": c.get("numbering"),
        "username": current_username,
        "user": current_user,
        "record_scope": lambda: current_record_scope(c.get("crm_teams").teams_of if "crm_teams" in c else None),
        "usage": usage if "usage" in c else None,  # registered before the modules (factory)
        "crm": lambda: c.get("crm") if "crm" in c else None,  # registered after sales
        "company": lambda: c.get("company_profile").view(),
        "logo": lambda: c.get("company_profile").logo_url(),
        "mail": lambda: c.get("mail") if "mail" in c else None,
        # the renderer of ERP_PDF (core/pdf.py: WeasyPrint, or fake in the tests); a "pdf_renderer" in the container wins
        "renderer": lambda: c.get("pdf_renderer") if "pdf_renderer" in c else get_renderer(),
        "publish": lambda kind, payload: outbox.publish(kind, payload),
        "secret": lambda: str(current_app.secret_key or ""),
        "owner_id": owner_id,
    }
    quotes = c.register("quotes", QuoteService(QuoteRepository(), refs))
    saved_views.declare(c, QUOTE_VIEWS)
    if "outbox_handlers" in c:  # not on the scratch app of the demo scenarios
        c.get("outbox_handlers").register(ACCEPTED_EVENT, accepted_handler)

    # ------------------------------------------------------------ the quotes
    @idempotent  # optional here: a retry with the same Idempotency-Key answers the same quote (decision 0042)
    def create_quote():
        return versioned(quotes.create(json_payload()), 201)

    @bp.route("/api/v1/quotes", methods=["GET", "POST"])
    def quotes_collection():
        if request.method == "GET":
            return jsonify(quotes.page(request.args))
        return create_quote()

    @bp.route("/api/v1/quotes/calc", methods=["POST"])
    def quote_calc():
        payload = json_payload()
        raw = text(payload.get("id"))
        return jsonify(quotes.calc_preview(payload, int(raw) if raw.isdigit() and raw != "0" else None))

    @bp.route("/api/v1/quotes/<int:quote_id>", methods=["GET", "PUT", "DELETE"])
    def quote_item(quote_id):
        if request.method == "GET":
            return versioned(quotes.get(quote_id))
        if request.method == "DELETE":
            quotes.delete(quote_id, if_match())
            return jsonify({"ok": True})
        return versioned(quotes.update(quote_id, json_payload(), if_match()))

    @bp.route("/api/v1/quotes/<int:quote_id>/submit", methods=["POST"])
    @idempotency_required
    def quote_submit(quote_id):
        return versioned(quotes.submit(quote_id, json_payload(), if_match()))

    @bp.route("/api/v1/quotes/<int:quote_id>/approve", methods=["POST"])
    @idempotency_required
    def quote_approve(quote_id):
        return versioned(quotes.approve(quote_id, json_payload(), if_match()))

    @bp.route("/api/v1/quotes/<int:quote_id>/reject", methods=["POST"])
    @idempotency_required
    def quote_reject(quote_id):
        return versioned(quotes.reject(quote_id, json_payload(), if_match()))

    @bp.route("/api/v1/quotes/<int:quote_id>/send", methods=["POST"])
    @idempotency_required
    def quote_send(quote_id):
        return versioned(quotes.send(quote_id, json_payload(), if_match(), public_base))

    @bp.route("/api/v1/quotes/<int:quote_id>/accept", methods=["POST"])
    @idempotency_required
    def quote_accept(quote_id):
        return versioned(quotes.accept(quote_id, json_payload()))

    @bp.route("/api/v1/quotes/<int:quote_id>/decline", methods=["POST"])
    @idempotency_required
    def quote_decline(quote_id):
        return versioned(quotes.decline(quote_id, json_payload()))

    @bp.route("/api/v1/quotes/<int:quote_id>/revise", methods=["POST"])
    @idempotency_required
    def quote_revise(quote_id):
        return versioned(quotes.revise(quote_id, json_payload(), if_match()), 201)

    @bp.route("/api/v1/quotes/<int:quote_id>/reprice", methods=["POST"])
    def quote_reprice(quote_id):
        return jsonify(quotes.reprice(quote_id, json_payload(), if_match()))

    @bp.route("/api/v1/quotes/<int:quote_id>/attachments", methods=["POST"])
    def quote_attachment(quote_id):
        upload = request.files.get("file")
        if upload is not None:
            content = upload.read()
            name, mime = upload.filename or "", upload.mimetype or ""
        else:
            body = json_payload()
            content = quotes.decode_base64(body.get("contentBase64"))
            name, mime = text(body.get("filename")), text(body.get("mime"))
        return jsonify(quotes.add_attachment(quote_id, name, mime, content)), 201

    @bp.route("/api/v1/quotes/<int:quote_id>/revisions")
    def quote_revisions(quote_id):
        return jsonify({"items": quotes.revisions(quote_id)})

    @bp.route("/api/v1/quotes/<int:quote_id>/revisions/<int:number>/pdf")
    def quote_pdf(quote_id, number):
        draft = text(request.args.get("draft")).lower() in ("1", "true")
        data, name = quotes.pdf(quote_id, number, draft)
        return Response(
            data,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store"},
        )

    @bp.route("/api/v1/quotes/<int:quote_id>/events")
    def quote_events(quote_id):
        return jsonify({"items": quotes.events(quote_id)})

    @bp.route("/api/v1/sales/settings", methods=["GET"])
    def sales_settings_get():
        return jsonify(quotes.settings())

    @bp.route("/api/v1/sales/settings", methods=["PUT"])
    def sales_settings_save():
        return jsonify(quotes.save_settings(json_payload()))

    @bp.route("/api/v1/crm/leads/<int:no>/quotes")
    def lead_quotes(no):
        return jsonify(quotes.of_opportunity(no))

    # ------------------------------------------------------------ the public link (0041 §4.5)
    def _public(token: str, kind: str) -> int:
        """The company of a link token, inside the limits of the caller's address: 404 link_invalid / 429."""
        ip = client_ip()
        limit = READS_PER_WINDOW if kind == "read" else WRITES_PER_WINDOW
        if not LIMITS.hit(f"{kind}:{ip}", limit):
            raise AppError("rate_limited", status=429)
        company_id = link_company(token)
        if company_id is None:
            raise AppError("link_invalid", status=404)
        return company_id

    def _page(token: str, view: dict[str, Any] | None, status: int, error: str = "", done: str = "") -> Response:
        lang = view["lang"] if view else (text(request.args.get("lang")) or "fr")
        html = render_template(
            "quote_link.html",
            v=view,
            lang=lang if lang in ("fr", "en") else "fr",
            token=token,
            error=error,
            done=done,
        )
        r = Response(html, status=status, mimetype="text/html")
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Robots-Tag"] = "noindex"
        r.headers["Referrer-Policy"] = "no-referrer"
        return r

    def _run(company_id: int, fn: Callable[[], Any]) -> Any:
        try:
            with tenant.use(company_id):
                return fn()
        except tenant.NoTenant:
            raise AppError("link_invalid", status=404) from None

    def _form() -> dict[str, Any]:
        if request.is_json:
            return json_payload()
        return {k: v for k, v in request.form.items()}

    @bp.route("/q/<token>", methods=["GET"])
    def quote_link(token):
        lang = text(request.args.get("lang")).lower()
        try:
            company_id = _public(token, "read")
            view = _run(
                company_id,
                lambda: quotes.buyer_view(token, lang, client_ip(), text(request.headers.get("User-Agent"))),
            )
        except AppError as e:
            if e.status == 429:
                raise
            return _page(token, None, e.status or 404, e.code)
        return _page(token, view, 200)

    def _act(token: str, action: str) -> Any:
        company_id = _public(token, "write")
        body = _form()
        html = not request.is_json
        ip, agent = client_ip(), text(request.headers.get("User-Agent"))
        fn = quotes.link_accept if action == "accept" else quotes.link_decline
        try:
            result = _run(company_id, lambda: fn(token, body, ip, agent))
        except AppError as e:
            if not html:
                raise
            lang = text(body.get("lang")) or "fr"
            view = None
            try:
                view = _run(company_id, lambda: quotes.buyer_view(token, lang, ip, agent))
            except AppError:
                pass
            return _page(token, view, e.status or 422, e.code + (f":{e.field}" if e.field else ""))
        if html:
            lang = text(body.get("lang")) or "fr"
            view = _run(company_id, lambda: quotes.buyer_view(token, lang, ip, agent))
            return _page(token, view, 200, done=action)
        return jsonify(result)

    @bp.route("/q/<token>/accept", methods=["POST"])
    def quote_link_accept(token):
        return _act(token, "accept")

    @bp.route("/q/<token>/decline", methods=["POST"])
    def quote_link_decline(token):
        return _act(token, "decline")

    # ------------------------------------------------------------ the expiry job (0041 §4.3)
    if "jobs" in c:
        from powererp.modules.records import active_companies

        def run_expiry() -> int:
            done = 0
            for company_id in active_companies():
                try:
                    with tenant.use(company_id), database.unit_of_work():
                        done += quotes.expire_due()
                except Exception:  # one company's failure never stops the others
                    import logging

                    logging.getLogger(__name__).exception("PowerERP: the quote expiry of company %s failed", company_id)
            return done

        c.get("jobs").add("sales.quotes_expiry", run_expiry, every=EXPIRY_EVERY)
    return quotes
