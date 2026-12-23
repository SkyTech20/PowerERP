"""The sign-up of the online service (docs/decisions/0038 section 4, 0040 sections 4 and 10, QA-25).

request()  POST /api/signup: checks the fields, the policies accepted, the captcha and the throttles, then writes a
           signup_requests row (password hash, token hash, ip, user agent, policies, locale, CASL box; 24 h) and mails
           the link. Nothing else exists before the e-mail is verified (no junk accounts). The same answer whether the
           e-mail is known or not: a known e-mail gets "you already have an account" instead.
resend()   POST /api/signup/resend: a new link for the newest open request of the address (same answer always).
verify()   POST /api/signup/verify: in ONE transaction, account, company (onboarding at its first step), main branch,
           roles, the owner (verified, every company, an active seat), the company's Free subscription, the starter
           data of the company and the two policy acceptances. Idempotent (QA-25): a repeated verification of the
           same link (refresh, retry) answers the same rows and creates nothing; two at once wait for each other.

Abuse: per address ERP_SIGNUP_IP_ATTEMPTS (5) requests a ERP_LOGIN_IP_MINUTES (10), counted in the audit log
(event signup_requested) -> 429 too_many_attempts; per e-mail 3 links an hour (more: answered 202, nothing sent);
the password policy of 0014; ERP_SIGNUP=0 or a single-client server (ERP_TENANCY=single) -> 403 signup_closed.
No Flask here: the routes give the caller's address and user agent.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from werkzeug.security import generate_password_hash

from powererp import config
from powererp.core import clock, tenant
from powererp.core.errors import AppError
from powererp.core.mail import MailService, not_configured, valid_email
from powererp.core.values import text
from powererp.modules.auth.service import DetailError, check_password, new_token, token_hash

from .repository import SignupRepository

logger = logging.getLogger(__name__)

Row = dict[str, Any]
LANGS = ("fr", "en")
PROVINCES = ("QC", "ON", "NB", "NS", "PE", "NL", "MB", "SK", "AB", "BC", "YT", "NT", "NU")
# the time zone of a new company, from its province (the onboarding lets the owner change it)
PROVINCE_ZONES = {
    "QC": "America/Toronto",
    "ON": "America/Toronto",
    "NB": "America/Moncton",
    "NS": "America/Halifax",
    "PE": "America/Halifax",
    "NL": "America/St_Johns",
    "MB": "America/Winnipeg",
    "SK": "America/Regina",
    "AB": "America/Edmonton",
    "BC": "America/Vancouver",
    "YT": "America/Whitehorse",
    "NT": "America/Yellowknife",
    "NU": "America/Iqaluit",
}
MAIN_BRANCH_NAME = {"fr": "Siège social", "en": "Head office"}
LINK_HOURS = 24
LINKS_PER_HOUR = 3  # links mailed to one e-mail within an hour (more: 202, nothing sent)
KEEP_DAYS = 7  # requests older than this are purged
IP_ATTEMPTS = 5  # ERP_SIGNUP_IP_ATTEMPTS: sign-up requests from one address within ERP_LOGIN_IP_MINUTES
IP_MINUTES = 10
EVENT = "signup_requested"
MAX_NAME = 200


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def open_for_signup() -> bool:
    """The sign-up answers: the online service (ERP_TENANCY=saas) and not closed by ERP_SIGNUP=0."""
    return config.is_saas() and os.environ.get("ERP_SIGNUP", "1").strip() != "0"


def closed() -> AppError:
    return AppError("signup_closed", status=403)


class SignupService:
    def __init__(
        self,
        repo: SignupRepository,
        mailer: MailService,
        links: Callable[[], str],
        optional: Callable[[str], Any],
        audit: Callable[..., None],
        count_events: Callable[[Iterable[str], str, datetime], int],
        starter: Callable[[Row], None],
    ) -> None:
        """links(): the public page of the mailed links (503 mail_not_configured without ERP_PUBLIC_URL);
        optional(name): the container's "legal" / "captcha" when registered; audit(event, username, account_id=None,
        **details): a security event; count_events(events, ip, since): the throttle; starter({company_id, name,
        province, email, lang}): the starter data of a new company (called inside tenant.use(company))."""
        self.repo = repo
        self.mailer = mailer
        self.links = links
        self.optional = optional
        self.audit = audit
        self.count_events = count_events
        self.starter = starter

    @staticmethod
    def now() -> datetime:
        return clock.utcnow().replace(microsecond=0)

    # ---------------------------------------------------------------- the open configuration
    def public_config(self) -> Row:
        """GET /api/public/config: is the sign-up open, the Turnstile site key ("" = no captcha), the languages;
        signupReady: the policies are in effect too (before, a sign-up answers 503 policies_not_published: the pages
        say "not open yet" and the login hides "Create an account"); login: what the sign-in asks, "email" in the
        online service (the verified e-mail), "username" on a single-client server."""
        captcha = self.optional("captcha")
        site_key = ""
        if captcha is not None and captcha.configured():
            site_key = str(captcha.site_key())
        legal = self.optional("legal")
        signup = open_for_signup()
        return {
            "signup": signup,
            "signupReady": signup and legal is not None and bool(legal.published()),
            "turnstileSiteKey": site_key,
            "langs": list(LANGS),
            "login": "email" if config.is_saas() else "username",
        }

    # ---------------------------------------------------------------- checks
    def _captcha(self, token: Any, ip: str) -> None:
        captcha = self.optional("captcha")
        if captcha is not None:
            captcha.check(text(token) or None, ip)

    def _throttle(self, ip: str) -> None:
        attempts = _env_int("ERP_SIGNUP_IP_ATTEMPTS", IP_ATTEMPTS)
        minutes = max(1, _env_int("ERP_LOGIN_IP_MINUTES", IP_MINUTES))
        if attempts and ip and self.count_events((EVENT,), ip, self.now() - timedelta(minutes=minutes)) >= attempts:
            raise AppError("too_many_attempts", status=429)

    def _mail_ready(self) -> str:
        """The public page of the links; 503 mail_not_configured (before anything is written) without a sender."""
        if not self.mailer.platform_ready():
            raise not_configured()
        return self.links()

    def _legal(self) -> Any:
        """The legal service; 503 policies_not_published while a policy has no version in effect."""
        legal = self.optional("legal")
        if legal is None or not legal.published():
            raise AppError("policies_not_published", status=503)
        return legal

    @staticmethod
    def _email(raw: Any) -> str:
        email = text(raw).strip()
        if not email:
            raise AppError("required", "email")
        if not valid_email(email):
            raise AppError("invalid_value", "email")
        return email

    @staticmethod
    def _fields(p: Row) -> Row:
        """The fields of a sign-up, checked: 422 required / invalid_choice / invalid_value / password_*."""
        company = text(p.get("companyName")).strip()
        if not company:
            raise AppError("required", "companyName")
        if len(company) > MAX_NAME:
            raise AppError("invalid_value", "companyName")
        province = text(p.get("province")).strip().upper() or "QC"
        if province not in PROVINCES:
            raise AppError("invalid_choice", "province")
        name = text(p.get("name")).strip()
        if not name:
            raise AppError("required", "name")
        if len(name) > MAX_NAME:
            raise AppError("invalid_value", "name")
        email = SignupService._email(p.get("email"))
        password = p.get("password") if isinstance(p.get("password"), str) else ""
        if not password:
            raise AppError("required", "password")
        check_password(password, username=email.split("@", 1)[0])
        lang = text(p.get("lang")).strip().lower() or "fr"
        if lang not in LANGS:
            raise AppError("invalid_choice", "lang")
        locale = text(p.get("locale")).strip().lower() or lang
        if locale not in LANGS:
            raise AppError("invalid_choice", "locale")
        marketing = p.get("marketingConsent", False)
        if not isinstance(marketing, bool):
            raise AppError("invalid_value", "marketingConsent")
        return {
            "company": company,
            "province": province,
            "name": name,
            "email": email,
            "password": password,
            "lang": lang,
            "locale": locale,
            "marketing": marketing,
        }

    # ---------------------------------------------------------------- sign up, resend
    def request(self, p: Row, ip: str, user_agent: str) -> None:
        """POST /api/signup -> 202 (see the top). 403 signup_closed; 422 required / invalid_value / invalid_choice /
        password_short / password_weak / policy_acceptance_required (detail: the versions) / captcha_failed; 429
        too_many_attempts; 503 policies_not_published, mail_not_configured, captcha_unavailable."""
        if not open_for_signup():
            raise closed()
        f = self._fields(p)
        legal = self._legal()
        missing = legal.missing(p.get("accepted"))
        if missing:
            raise DetailError("policy_acceptance_required", "accepted", 422, missing)
        accepted = [{"policy": k, "version": int(v["version"])} for k, v in sorted(legal.current().items())]
        self._captcha(p.get("captcha"), ip)
        self._throttle(ip)
        page = self._mail_ready()
        self.audit(EVENT, "")  # counted by the throttle whatever happens next
        self._send_link(
            f["email"],
            f["lang"],
            page,
            lambda raw_hash: {
                "email": f["email"],
                "payload": {
                    "companyName": f["company"],
                    "province": f["province"],
                    "name": f["name"],
                    "lang": f["lang"],
                },
                "password_hash": generate_password_hash(f["password"]),
                "token_hash": raw_hash,
                "ip": ip[:64],
                "user_agent": user_agent[:500],
                "policies": accepted,
                "locale": f["locale"],
                "marketing_consent": f["marketing"],
            },
            {"name": f["name"], "company": f["company"]},
        )

    def resend(self, p: Row, ip: str) -> None:
        """POST /api/signup/resend {email, captcha?} -> 202: a new 24 h link for the newest open request of the address
        (a known e-mail gets "you already have an account"; an unknown one nothing). 403 signup_closed; 422
        required / invalid_value / captcha_failed; 429 too_many_attempts; 503 mail_not_configured,
        captcha_unavailable."""
        if not open_for_signup():
            raise closed()
        email = self._email(p.get("email"))
        self._captcha(p.get("captcha"), ip)
        self._throttle(ip)
        page = self._mail_ready()
        self.audit(EVENT, "", resend=True)
        pending = self.repo.latest_pending(email, self.now())
        if pending is None:
            known = self.repo.verified_user(email)
            if known is not None:
                self._known(email, known.lang, page)
            return
        values = dict(pending.payload or {})
        self._send_link(
            email,
            text(values.get("lang")) or pending.locale,
            page,
            lambda raw_hash: {
                "email": pending.email,
                "payload": values,
                "password_hash": pending.password_hash,
                "token_hash": raw_hash,
                "ip": ip[:64],
                "user_agent": pending.user_agent,
                "policies": list(pending.policies or []),
                "locale": pending.locale,
                "marketing_consent": bool(pending.marketing_consent),
            },
            {"name": text(values.get("name")), "company": text(values.get("companyName"))},
        )

    def _send_link(self, email: str, lang: str, page: str, row_of: Callable[[str], Row], values: Row) -> None:
        """A request row and its mail, unless the address got LINKS_PER_HOUR links this hour (nothing sent) or it
        already signs in (the "you already have an account" mail instead, no row)."""
        now = self.now()
        if self.repo.links_since(email, now - timedelta(hours=1)) >= LINKS_PER_HOUR:
            logger.info("PowerERP sign-up: link limit of the hour reached, nothing sent")
            return
        known = self.repo.verified_user(email)
        if known is not None:
            self._known(email, known.lang or lang, page)
            return
        raw, digest = new_token()
        out = self.mailer.prepare(
            "signup_verify",
            email,
            "signup_verify",
            lang,
            {**values, "hours": LINK_HOURS, "link": f"{page}#verify={raw}"},
        )
        row = row_of(digest)
        row["expires_at"] = now + timedelta(hours=LINK_HOURS)
        row["created_at"] = now
        self.repo.add_request(row)
        self.mailer.send(out)

    def _known(self, email: str, lang: str, page: str) -> None:
        out = self.mailer.prepare("signup_known", email, "signup_known", lang, {"link": page.rsplit("/", 1)[0] + "/"})
        self.mailer.send(out)

    # ---------------------------------------------------------------- verify
    def verify(self, token: Any) -> tuple[Row, bool]:
        """POST /api/signup/verify {token}: (the body {account, company, branch, user, onboarding}, created). created
        False: the link was verified before (a refresh, a retry): the same rows, nothing new (QA-25). 403
        signup_closed; 422 invalid_token (unknown, expired, or its owner is gone: one answer); 409 duplicate/email
        (another account verified this e-mail meanwhile)."""
        if not open_for_signup():
            raise closed()
        raw = text(token)
        req = self.repo.by_token(token_hash(raw)) if raw else None
        now = self.now()
        if req is None:
            raise AppError("invalid_token", "token")
        if req.used_at is not None:
            done = self.repo.result(int(req.user_id)) if req.user_id is not None else None
            if done is None:
                raise AppError("invalid_token", "token")
            return done, False
        if req.expires_at <= now:
            raise AppError("invalid_token", "token")
        if self.repo.verified_user(req.email) is not None:
            raise AppError("duplicate", "email", 409)
        payload = dict(req.payload or {})
        lang = text(payload.get("lang")) if text(payload.get("lang")) in LANGS else "fr"
        province = text(payload.get("province")) if text(payload.get("province")) in PROVINCES else "QC"
        company_name = text(payload.get("companyName"))[:MAX_NAME] or req.email
        made = self.repo.create_owner(
            req,
            {
                "company_name": company_name,
                "province": province,
                "timezone": PROVINCE_ZONES[province],
                "lang": lang,
                "branch_name": MAIN_BRANCH_NAME[lang],
                "name": text(payload.get("name"))[:MAX_NAME] or req.email,
                "email": req.email,
                "marketing": bool(req.marketing_consent),
            },
            now,
        )
        legal = self.optional("legal")
        if legal is not None:
            legal.record(
                made["user_id"], made["account_id"], req.policies, req.locale, "signup", req.ip, req.user_agent
            )
        with tenant.use(made["company_id"]):
            self.starter(
                {
                    "company_id": made["company_id"],
                    "name": company_name,
                    "province": province,
                    "email": req.email,
                    "lang": lang,
                }
            )
        req.used_at = now
        req.user_id = made["user_id"]
        self.repo.spend_others(req.email, int(req.id), now)
        done = self.repo.result(made["user_id"])
        assert done is not None
        self.audit("signup_verified", done["user"]["username"], account_id=made["account_id"])
        return done, True

    def purge(self) -> int:
        """Requests older than KEEP_DAYS (start-up and the daily job)."""
        return self.repo.purge(self.now() - timedelta(days=KEEP_DAYS))


__all__ = ["LANGS", "PROVINCES", "PROVINCE_ZONES", "SignupService", "closed", "open_for_signup"]
