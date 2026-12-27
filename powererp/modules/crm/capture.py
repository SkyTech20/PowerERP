"""Web-to-lead (docs/decisions/0039 §2.4 as built in wave W2, task C; feature crm.advanced): a public form a company
puts on its own site, which creates a lead (source "web") in that company.

POST /api/v1/public/crm/web-leads (open: permissions.OPEN_PATHS; JSON, or a form post multipart / urlencoded so the
snippet needs no CORS preflight; answers carry Access-Control-Allow-Origin: *, never cookies)
    token            the company's form token (crm_settings.web_token, "wf_<company id>_<secret>"): wrong, disabled,
                     or the plan has no crm.advanced -> 404 not_found (one answer for all)
    idempotencyKey   (or the Idempotency-Key header) the form's key: a retry with it creates nothing more and answers
                     the same, looked up before the captcha (a Turnstile token is single-use: a genuine retry gets 201,
                     not captcha_failed); without one, a hash of the fields and the day stands for it, looked up only
                     after the captcha (no probing of what was sent)
    cContactName, cPartnerName, cEmail, cPhone, cNotes, cCity, cProvince   (an e-mail or a phone is required)
    consent          "1" / true: the consent box was ticked (cConsent express, dConsentDate today)
    lang             fr (default) / en: the language of the answer and of the lead
    website_url      the honeypot: must stay empty (filled: answered as a success, nothing created)
    cf-turnstile-response (or captcha)   the Turnstile token, when the platform set the captcha (core/captcha.py)
Answers: 201 {"ok": true, "message"} (also for spam and retries: it never tells whether an e-mail is known);
200 {"ok": false, "message"} when the plan's contacts are full (Free: 100): nothing created, the company's
administrators are told by e-mail once a day (outbox "crm.web_lead_refused") and the setup screen shows the refusals;
429 too_many_attempts over the company's rate per hour or 20 an hour from one address; 422 required/cEmail,
invalid_value/cEmail, captcha_failed; 503 captcha_unavailable. Every post that passes the token counts toward the
limits: a captcha or a field refused is recorded "rejected" in its own transaction (not a 503 Turnstile outage);
the refused posts count for the address's limit and for their own company cap (REJECTED_FACTOR times the rate), the
others for the company's rate, so a robot can neither make unlimited Turnstile calls nor shut the form cheaply. The sender's address is kept only as an HMAC of the company and the address
with the server's secret key (ERP_SECRET_KEY), for KEEP_DAYS days. The leads are written by "web", a reserved user
name (core/security.py). docs/decisions/0043.
A visitor is never refused for a fault of the settings: when the form's team can no longer take the lead (deactivated
since, no open stage), the lead is created without a team (the assignment rules then apply) and the setup screen
shows it in `warnings`.

WebFormService also gives the setup screen its settings and the HTML snippet (FR / EN) to paste on the site.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import re
import secrets
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError

from powererp.core import clock, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.mail import valid_email
from powererp.core.values import text

from .automation_repository import AutomationRepository
from .service import LeadService, TeamService, UtmService

logger = logging.getLogger(__name__)

Row = dict[str, Any]
SOURCE = "web"
SOURCE_NAMES = {"cDescFR": "Formulaire Web", "cDescEN": "Web form"}
TOKEN = re.compile(r"^wf_(\d{1,18})_[A-Za-z0-9_-]{16,64}$")
IP_PER_HOUR = 20
REJECTED_FACTOR = 10  # the refused posts of a company an hour: at most this times its rate (see _submit)
KEY_PREFIX = "k:"  # the keys sent by the form; a key made from the fields starts with "h:" (never sent as is)
KEEP_DAYS = 30
NOTICE_EVERY = timedelta(hours=24)
REFUSED_EVENT = "crm.web_lead_refused"
MAX_RATE = 1000
LIMITS = {  # the longest value kept of each field
    "cContactName": 200,
    "cPartnerName": 200,
    "cEmail": 200,
    "cPhone": 40,
    "cCity": 100,
    "cProvince": 40,
    "cNotes": 4000,
}
TAGS = re.compile(r"<[^>]*>")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ANSWERS = {
    "fr": {
        "ok": "Merci! Nous vous répondrons bientôt.",
        "full": "Nous ne pouvons pas recevoir votre demande pour le moment. Écrivez-nous ou appelez-nous directement.",
        "error": "L'envoi n'a pas fonctionné. Vérifiez vos renseignements et réessayez.",
    },
    "en": {
        "ok": "Thank you! We will get back to you soon.",
        "full": "We cannot take your request right now. Please e-mail or call us directly.",
        "error": "Your request could not be sent. Check your details and try again.",
    },
}
DEFAULT_CONSENT = {
    "fr": "J'accepte que l'entreprise communique avec moi au sujet de ma demande et m'envoie de l'information. Je "
    "peux retirer mon consentement en tout temps.",
    "en": "I agree that the company may contact me about my request and send me information. I can withdraw my "
    "consent at any time.",
}
LABELS = {
    "fr": {
        "cContactName": "Nom",
        "cPartnerName": "Entreprise",
        "cEmail": "Courriel",
        "cPhone": "Téléphone",
        "cNotes": "Message",
        "send": "Envoyer",
    },
    "en": {
        "cContactName": "Name",
        "cPartnerName": "Company",
        "cEmail": "E-mail",
        "cPhone": "Phone",
        "cNotes": "Message",
        "send": "Send",
    },
}


def company_of(token: str) -> int | None:
    """The company id a token names (its format only), None when it is not a form token."""
    m = TOKEN.match(text(token).strip())
    return int(m.group(1)) if m else None


def new_token(company_id: int) -> str:
    return f"wf_{company_id}_{secrets.token_urlsafe(24)}"


def clean(value: Any, limit: int) -> str:
    """A text of the public form: no HTML, no control characters, spaces collapsed at the ends, at most `limit`."""
    v = CONTROL.sub("", TAGS.sub("", text(value)))
    return v.strip()[:limit]


def _lang(value: Any) -> str:
    v = text(value).strip().lower()[:2]
    return v if v in ANSWERS else "fr"


def _truthy(value: Any) -> bool:
    return value is True or text(value).strip().lower() in ("1", "true", "on", "yes", "oui")


class WebFormService:
    def __init__(
        self,
        repo: AutomationRepository,
        leads: LeadService,
        teams: TeamService,
        sources: UtmService,
        allowed: Callable[[int], bool],
        contacts_limit: Callable[[int, int], None] | None,
        captcha: Callable[[], Any],
        publish: Callable[[str, dict[str, Any]], Any],
        username: Callable[[], str],
        secret: Callable[[], str],
    ) -> None:
        """allowed(company_id): the company's plan opens crm.advanced; contacts_limit(company_id, adding): 409
        limit_reached when the plan's contacts are full (None: no limits); captcha(): the Turnstile of
        core/captcha.py (check(token, ip)); publish(type, payload): an outbox event of the tenant's company;
        secret(): the server's secret key (the HMAC of the senders' addresses)."""
        self.repo = repo
        self.leads = leads
        self.teams = teams
        self.sources = sources
        self.allowed = allowed
        self.contacts_limit = contacts_limit
        self.captcha = captcha
        self.publish = publish
        self.username = username
        self.secret = secret

    # ------------------------------------------------------------ the setup screen
    def config(self, endpoint: str) -> Row:
        row = self.repo.settings() or {}
        token = text(row.get("web_token"))
        count, last = self.repo.refused_since(clock.utcnow() - timedelta(days=KEEP_DAYS))
        captcha = self.captcha()
        site_key = text(captcha.site_key()) if captcha is not None and captcha.configured() else ""
        out = {
            "lEnabled": bool(row.get("web_enabled")),
            "cTeam": text(row.get("web_team")),
            "cConsentFR": text(row.get("web_consent_fr")),
            "cConsentEN": text(row.get("web_consent_en")),
            "iRatePerHour": int(row.get("web_rate_per_hour") or 30),
            "cToken": token,
            "cEndpoint": endpoint,
            "lCaptcha": bool(site_key),
            "refused": {"count": count, "dLast": last.isoformat(timespec="seconds") if last else ""},
            "snippetFR": "",
            "snippetEN": "",
            "warnings": self._warnings(text(row.get("web_team"))),
        }
        if token:
            for lang in ("fr", "en"):
                consent = text(out["cConsent" + lang.upper()]) or DEFAULT_CONSENT[lang]
                out["snippet" + lang.upper()] = snippet(endpoint, token, lang, consent, site_key)
        return out

    def _warnings(self, code: str) -> list[Row]:
        """What is wrong with the settings kept, [{error, field, detail}]: the form still takes the requests, without
        its team."""
        if not code:
            return []
        team = self.teams.find(code)
        if team is None or not team.get("lActive"):
            return [{"error": "unknown_ref", "field": "cTeam", "detail": code}]
        if not team.get("lUseLeads") and self.leads.stages.first(team["cCode"]) is None:
            return [{"error": "required", "field": "cStage", "detail": code}]  # its opportunities have no open stage
        return []

    def save(self, payload: Mapping[str, Any], endpoint: str) -> Row:
        """lEnabled, cTeam (an active team when it changes, or empty), cConsentFR / cConsentEN (at most 1,000 characters),
        iRatePerHour (1 to 1,000). Enabling a form with no token makes one."""
        row = self.repo.settings_for_update()
        team = text(payload.get("cTeam")).strip()
        if team and team.lower() != text(row.get("web_team")).lower():  # checked when it changes (decision 0045 C6)
            team = self.teams.active(team, "cTeam")["cCode"]
        try:
            rate = int(payload.get("iRatePerHour", row.get("web_rate_per_hour") or 30))
        except (TypeError, ValueError):
            raise AppError("invalid_value", "iRatePerHour") from None
        if not 1 <= rate <= MAX_RATE:
            raise AppError("out_of_range", "iRatePerHour", detail=f"1..{MAX_RATE}")
        values: Row = {
            "web_enabled": bool(payload.get("lEnabled")),
            "web_team": team,
            "web_rate_per_hour": rate,
            "updated_at": clock.utcnow(),
            "updated_by": self.username(),
        }
        for field, column in (("cConsentFR", "web_consent_fr"), ("cConsentEN", "web_consent_en")):
            consent = clean(payload.get(field), 2000)
            if len(consent) > 1000:
                raise AppError("out_of_range", field, detail="0..1000")
            values[column] = consent
        if values["web_enabled"] and not text(row.get("web_token")):
            values["web_token"] = new_token(tenant.company_id())
        self.repo.save_settings(values)
        return self.config(endpoint)

    def rotate(self, endpoint: str) -> Row:
        """A new token: the old snippet stops working at once (404)."""
        self.repo.settings_for_update()
        self.repo.save_settings(
            {"web_token": new_token(tenant.company_id()), "updated_at": clock.utcnow(), "updated_by": self.username()}
        )
        return self.config(endpoint)

    # ------------------------------------------------------------ the public form
    def submit(self, form: Mapping[str, Any], ip: str, key: str) -> tuple[Row, int]:
        """(answer, status) of a submission of the public form (see the module's text)."""
        token = text(form.get("token")).strip()
        company_id = company_of(token)
        if company_id is None or not self.repo.company_active(company_id):
            raise NotFound()
        with tenant.use(company_id):
            return self._submit(company_id, token, form, ip, key)

    def _submit(self, company_id: int, token: str, form: Mapping[str, Any], ip: str, key: str) -> tuple[Row, int]:
        row = self.repo.settings()
        stored = text((row or {}).get("web_token"))
        if not row or not row.get("web_enabled") or not stored or not hmac.compare_digest(stored, token):
            raise NotFound()
        if not self.allowed(company_id):
            raise NotFound()  # the plan no longer opens the web form: the same answer as a wrong token
        lang = _lang(form.get("lang"))
        answers = ANSWERS[lang]
        now = clock.utcnow()
        ip_hash = self._ip_hash(company_id, ip)
        hour = now - timedelta(hours=1)
        rate = int(row.get("web_rate_per_hour") or 30)
        # the company's rate counts the posts that were taken (created, refused for a full plan); the refused ones
        # (captcha, fields) and the honeypot's spam have their own, higher cap, so whoever has the public token cannot
        # shut the form with bad posts,
        # and still cannot make unlimited Turnstile calls; one address counts every post
        if self.repo.submissions_since(hour, rejected=False) >= rate:
            raise AppError("too_many_attempts", status=429)
        if self.repo.submissions_since(hour, rejected=True) >= rate * REJECTED_FACTOR:
            raise AppError("too_many_attempts", status=429)
        if ip_hash and self.repo.submissions_since(hour, ip_hash) >= IP_PER_HOUR:
            raise AppError("too_many_attempts", status=429)
        values = {f: clean(form.get(f), n) for f, n in LIMITS.items()}
        sent_key = clean(key, 100 - len(KEY_PREFIX))
        # a sent key lives in its own namespace: it can never be the key made from the fields ("h:..."), which is
        # only looked up after the captcha
        key = KEY_PREFIX + sent_key if sent_key else self._key_of(values, now.date().isoformat())
        if text(form.get("website_url")).strip():  # the honeypot: a robot filled the hidden field
            self.repo.record(key, ip_hash, "spam", now)
            return {"ok": True, "message": answers["ok"]}, 201
        if sent_key and self.repo.created_with(key) is not None:
            return {"ok": True, "message": answers["ok"]}, 201  # a retry of the form's own key: its lead exists
        try:
            captcha = self.captcha()
            if captcha is not None:
                captcha.check(text(form.get("cf-turnstile-response") or form.get("captcha")) or None, ip)
            if not values["cEmail"] and not values["cPhone"]:
                raise AppError("required", "cEmail")
            if values["cEmail"] and not valid_email(values["cEmail"]):
                raise AppError("invalid_value", "cEmail")
        except AppError as e:
            # the request is rolled back: the refusal is written in its own transaction and counts for the limits;
            # not a Turnstile outage (503 captcha_unavailable): the sender did nothing wrong
            if e.code != "captcha_unavailable":
                self.repo.record_rejected(key, ip_hash, now, now - timedelta(days=KEEP_DAYS))
            raise
        if self.repo.created_with(key) is not None:
            return {"ok": True, "message": answers["ok"]}, 201  # a retry: its lead exists
        # the limit locks the company's row: before the first insert, whose foreign key takes a shared lock on that row
        # (two posts that inserted first would wait for each other)
        full: AppError | None = None
        if self.contacts_limit is not None:
            try:
                self.contacts_limit(company_id, 1)
            except AppError as e:
                if e.code != "limit_reached":
                    raise
                full = e
        claim = self.repo.claim(key, ip_hash, now)
        if claim is None:
            return {"ok": True, "message": answers["ok"]}, 201  # the same retry, sent at the same time
        self.repo.purge_submissions(now - timedelta(days=KEEP_DAYS))
        if full is not None:
            self.repo.finish(claim, "refused")
            self._tell_owner(full)
            return {"ok": False, "message": answers["full"]}, 200
        self._source()
        consent = _truthy(form.get("consent"))
        name = values["cPartnerName"] or values["cContactName"] or values["cEmail"] or values["cPhone"]
        lead = self._create(
            {
                "cName": name[:200],
                "cContactName": values["cContactName"],
                "cPartnerName": values["cPartnerName"],
                "cEmail": values["cEmail"],
                "cPhone": values["cPhone"],
                "cCity": values["cCity"],
                "cProvince": values["cProvince"],
                "cNotes": values["cNotes"],
                "cLang": lang,
                "cSource": SOURCE,
                "cTeam": text(row.get("web_team")),
                "cConsent": "express" if consent else "none",
                "dConsentDate": clock.today().isoformat() if consent else "",
            }
        )
        self.repo.finish(claim, "created", int(self.leads.find_unscoped(int(lead["iNo"]))["id"]))
        return {"ok": True, "message": answers["ok"]}, 201

    def _create(self, values: Row) -> Row:
        """The lead of a request; without the form's team when a rule refuses it with that team (see _warnings): the
        visitor's fields were checked before, so the fault is in the settings."""
        if values["cTeam"]:
            try:
                with self.repo.savepoint():
                    return self.leads.create(values, created_by=SOURCE)
            except AppError as e:
                if e.code == "limit_reached":
                    raise
                logger.warning(
                    "PowerERP: web form of company %s: team %s refused (%s/%s), lead created without it",
                    tenant.company_id(),
                    values["cTeam"],
                    e.code,
                    e.field or "",
                )
        return self.leads.create({**values, "cTeam": ""}, created_by=SOURCE)

    def _ip_hash(self, company_id: int, ip: str) -> str:
        """The sender's address kept for the limits: an HMAC-SHA256 of "company:ip" with the server's secret key (a
        copy of the table cannot be turned back into addresses by trying every IPv4). "" without an address."""
        if not ip:
            return ""
        return hmac.new(self.secret().encode(), f"{company_id}:{ip}".encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _key_of(values: Mapping[str, str], day: str) -> str:
        """The key of a submission sent without one: the same fields the same day are the same submission."""
        raw = json.dumps({**{k: v.lower() for k, v in values.items()}, "day": day}, sort_keys=True)
        return "h:" + hashlib.sha256(raw.encode()).hexdigest()[:64]

    def _source(self) -> None:
        """The UTM source "web" of the leads of the form (made the first time, or made active again)."""
        found = self.sources.find(SOURCE)
        if found is None:
            try:
                with self.repo.savepoint():
                    self.sources.create({"cCode": SOURCE, **SOURCE_NAMES, "lActive": True})
            except (AppError, IntegrityError):  # another visitor's first post has just made it
                if self.sources.find(SOURCE) is None:
                    raise
        elif not found.get("lActive"):
            self.sources.update([found["cCode"]], {**found, "lActive": True})

    def _tell_owner(self, error: AppError) -> None:
        """The plan's contacts are full: the administrators are mailed once a day (outbox), the setup screen counts
        the refusals."""
        row = self.repo.settings_for_update()
        last = row.get("web_refused_notified_at")
        now = clock.utcnow()
        if last is not None and now - last < NOTICE_EVERY:
            return
        self.repo.save_settings({"web_refused_notified_at": now})
        detail: Any = error.detail
        payload = {"limit": "contacts"}
        if isinstance(detail, Mapping):
            payload.update({k: detail[k] for k in ("limit", "used") if k in detail})
        self.publish(REFUSED_EVENT, payload)


def snippet(endpoint: str, token: str, lang: str, consent: str, site_key: str = "") -> str:
    """The HTML to paste on the company's site (its texts in `lang`): the form, the honeypot, the consent box, the
    Turnstile widget when the platform has one, and a small script that posts it with its idempotency key and shows
    the answer."""
    lab = LABELS[lang]
    e = html.escape
    fields = "".join(
        f'<p><label>{e(lab[f])}<br><input name="{f}" type="{kind}" maxlength="{LIMITS[f]}"{req}></label></p>\n'
        for f, kind, req in (
            ("cContactName", "text", " required"),
            ("cPartnerName", "text", ""),
            ("cEmail", "email", ""),
            ("cPhone", "tel", ""),
        )
    )
    turnstile = (
        f'<div class="cf-turnstile" data-sitekey="{e(site_key)}"></div>\n'
        '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>\n'
        if site_key
        else ""
    )
    error = json.dumps(ANSWERS[lang]["error"])
    return (
        f'<form class="powererp-lead" data-endpoint="{e(endpoint)}" lang="{lang}">\n'
        f'<input type="hidden" name="token" value="{e(token)}">\n'
        f'<input type="hidden" name="lang" value="{lang}">\n'
        '<p style="position:absolute;left:-9999px" aria-hidden="true"><label>Website '
        '<input name="website_url" tabindex="-1" autocomplete="off"></label></p>\n'
        f"{fields}"
        f'<p><label>{e(lab["cNotes"])}<br><textarea name="cNotes" maxlength="{LIMITS["cNotes"]}"></textarea>'
        "</label></p>\n"
        f'<p><label><input type="checkbox" name="consent" value="1"> {e(consent)}</label></p>\n'
        f"{turnstile}"
        f'<p><button type="submit">{e(lab["send"])}</button></p>\n'
        '<p class="powererp-lead-answer" role="status"></p>\n'
        "</form>\n"
        "<script>(function (f) {\n"
        "  var key = function () { return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : "
        "String(Date.now()) + Math.random(); };\n"
        "  var k = key(), out = f.querySelector('.powererp-lead-answer');\n"
        "  f.addEventListener('submit', function (ev) {\n"
        "    ev.preventDefault();\n"
        "    var d = new FormData(f); d.append('idempotencyKey', k);\n"
        "    fetch(f.getAttribute('data-endpoint'), { method: 'POST', body: d })\n"
        "      .then(function (r) { return r.json().then(function (j) { return [r.status, j]; }); })\n"
        f"      .then(function (x) {{ out.textContent = x[1].message || {error};\n"
        "        if (x[0] === 201) { f.reset(); k = key();\n"
        "          if (window.turnstile) { try { turnstile.reset(); } catch (e) {} } } })\n"
        f"      .catch(function () {{ out.textContent = {error}; }});\n"
        "  });\n"
        "})(document.currentScript.previousElementSibling);</script>\n"
    )
