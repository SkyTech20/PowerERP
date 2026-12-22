"""Outgoing e-mail (docs/decisions/0038 section 3): the platform sender, a company's own server, the daily cap, the log.

Two senders:
- the **platform sender**, configured by the operator (Platform > Settings, kept in `settings` under PLATFORM_KEY):
  provider `ses` (region, access key id, secret access key; Amazon SES API v2 signed here with SigV4, no SDK) or
  `smtp` (host, port, security, user name, password), from address, from name. It always sends the account mails
  (ACCOUNT_KINDS: sign-up, invitation, password reset, plan, policy, read-only and purge notices). For a business
  mail of a company without its own server it sends "<Company> via <from name>" with Reply-To the company's address,
  and those mails are capped at `mail_daily_cap` (CAP_KEY, default 2,000) a UTC day per company: above it 429
  `mail_cap_reached` (detail: the cap). Account mails are never capped;
- a **company's own server** (`company_mail_settings`, use_own): its business mails go through it, with no cap.

Secrets (the SES secret, the SMTP passwords) are encrypted with Fernet and the key ERP_SECRETS_KEY (never in the
database) through core/secretbox.py, the one Fernet helper of the ERP. They are never returned (the views say hasSecret / hasPassword) and
never logged. Without ERP_SECRETS_KEY a secret cannot be saved: 503 mail_not_configured (detail ERP_SECRETS_KEY).

Nothing configured: prepare() raises 503 `mail_not_configured` before anything is written, so a route that asks for a
mail answers it; a job catches it, logs the code and goes on. Development and tests: ERP_MAIL_FILE_DIR writes one
.eml per mail there instead of sending (the provider `file`; ignored, with a warning, when ERP_TENANCY=saas).

A mail asked by a request is sent **after the commit** of the request (init_app: an after_request hook registered
before the commit hook of powererp.database); a failure is logged and kept in `mail_log` (status failed), the user
can ask again. Outside a request it is sent at once. send_now() sends at once and raises 400 `mail_failed` (detail:
the server's answer, never a password): the "send a test" buttons.

`mail_log` keeps one row per mail (kind, sender, number of recipients, status, error code): never an address nor a
body (Law 25); rows older than LOG_DAYS are purged at start-up.

Templates: powererp/templates/mail/<lang>/<name>.txt, French first (Bill 96): the first line is "Subject: ...", then
a blank line, then the text; $name placeholders (string.Template). An unknown language falls back to French.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import smtplib
import ssl
import string
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from typing import Any, Protocol

from .. import config, database
from . import secretbox
from .errors import AppError

logger = logging.getLogger(__name__)

PLATFORM_KEY = "platform.mail"  # settings: the platform sender (JSON, secrets encrypted)
CAP_KEY = "platform.mail_daily_cap"  # settings: business mails a day per company through the platform sender
DEFAULT_CAP = 2000
DEFAULT_REGION = "ca-central-1"
DEFAULT_FROM_NAME = "PowerERP"
PROVIDERS = ("ses", "smtp")
SECURITIES = ("starttls", "ssl")
LANGS = ("fr", "en")
LOG_DAYS = 90
TIMEOUT = 15  # seconds, SMTP and SES
# the account mails: always the platform sender, never counted against the cap
ACCOUNT_KINDS = frozenset(
    {
        "signup_verify",
        "signup_known",
        "invite",
        "reset",
        "plan_requested",
        "policy_notice",
        "readonly_notice",
        "purge_notice",
        "account_closing",
        "platform_test",
    }
)
# the interval units of a price (models/billing.INTERVAL_UNITS) in the mails
UNIT_NAMES = {
    "fr": {"day": "jour(s)", "week": "semaine(s)", "month": "mois", "year": "an(s)"},
    "en": {"day": "day(s)", "week": "week(s)", "month": "month(s)", "year": "year(s)"},
}
TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "mail"
EMAIL = re.compile(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+")
REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-\d")
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")
Row = dict[str, Any]


def valid_email(value: str) -> bool:
    return bool(EMAIL.fullmatch(value or "")) and len(value) <= 200


def not_configured(field: str | None = None, detail: str | None = None) -> AppError:
    return AppError("mail_not_configured", field, status=503, detail=detail)


# ---------------------------------------------------------------- secrets (core/secretbox.py, ERP_SECRETS_KEY)


def secrets_ready() -> bool:
    return secretbox.available()


def encrypt_secret(value: str, field: str | None = None) -> str:
    """The secret encrypted for the database ("" stays ""). 503 mail_not_configured (detail ERP_SECRETS_KEY) when
    there is no key."""
    if not value:
        return ""
    try:
        return secretbox.encrypt(value)
    except secretbox.SecretsUnavailable:
        raise not_configured(field, "ERP_SECRETS_KEY") from None


def decrypt_secret(token: str) -> str:
    """The secret in clear, "" when there is none or it cannot be read (key missing or changed: logged, re-enter
    the password)."""
    return secretbox.read(token)


# ---------------------------------------------------------------- templates


def template_lang(lang: str | None) -> str:
    return lang if lang in LANGS else "fr"


def render(name: str, lang: str | None, values: Mapping[str, Any] | None = None) -> tuple[str, str]:
    """(subject, text) of templates/mail/<lang>/<name>.txt with the values ($name); French when the language has
    none. FileNotFoundError for an unknown template."""
    path = TEMPLATES / template_lang(lang) / f"{name}.txt"
    if not path.exists():
        path = TEMPLATES / "fr" / f"{name}.txt"
    raw = path.read_text(encoding="utf-8")
    head, _, body = raw.partition("\n\n")
    if not head.startswith("Subject:"):
        raise ValueError(f"{path}: the first line must be 'Subject: ...'")
    vals = {k: str(v) for k, v in (values or {}).items()}
    vals.setdefault("product", DEFAULT_FROM_NAME)
    subject = string.Template(head[len("Subject:") :].strip()).safe_substitute(vals)
    return " ".join(subject.split()), string.Template(body).safe_substitute(vals).rstrip() + "\n"


def template_names() -> dict[str, set[str]]:
    """{lang: {template names}}: tests check FR and EN have the same ones."""
    return {lang: {p.stem for p in (TEMPLATES / lang).glob("*.txt")} for lang in LANGS}


# ---------------------------------------------------------------- transports


class MailFailed(Exception):
    """A server refused or could not be reached: code (kept in mail_log) and detail (the server's answer)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code[:60]
        self.detail = detail[:500]


class Transport(Protocol):
    def send(self, msg: EmailMessage) -> None: ...


@dataclass(frozen=True)
class SmtpTransport:
    host: str
    port: int
    security: str  # starttls, ssl
    username: str = ""
    password: str = field(default="", repr=False)

    def send(self, msg: EmailMessage) -> None:
        context = ssl.create_default_context()
        try:
            if self.security == "ssl":
                server: smtplib.SMTP = smtplib.SMTP_SSL(self.host, self.port, timeout=TIMEOUT, context=context)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=TIMEOUT)
            with server:
                if self.security == "starttls":
                    server.starttls(context=context)
                if self.username:
                    server.login(self.username, self.password)
                server.send_message(msg)
        except smtplib.SMTPResponseException as e:
            raise MailFailed("smtp_error", f"{e.smtp_code} {_text(e.smtp_error)}") from None
        except (smtplib.SMTPException, OSError) as e:
            raise MailFailed("smtp_error", _scrub(str(e), self.password)) from None


@dataclass(frozen=True)
class SesTransport:
    """Amazon SES API v2 SendEmail with the raw message, signed with AWS Signature Version 4 (no SDK)."""

    region: str
    access_key_id: str
    secret_access_key: str = field(repr=False)
    now: Callable[[], datetime] = lambda: datetime.now(UTC)

    PATH = "/v2/email/outbound-emails"

    def request(self, msg: EmailMessage) -> urllib.request.Request:
        if not REGION.fullmatch(self.region):  # the host is built from it
            raise MailFailed("ses_region", self.region)
        host = f"email.{self.region}.amazonaws.com"
        body = json.dumps({"Content": {"Raw": {"Data": base64.b64encode(msg.as_bytes()).decode()}}}).encode()
        headers = sigv4_headers(
            "POST", host, self.PATH, body, self.region, "ses", self.access_key_id, self.secret_access_key, self.now()
        )
        return urllib.request.Request(f"https://{host}{self.PATH}", data=body, headers=headers, method="POST")

    def send(self, msg: EmailMessage) -> None:
        try:
            with urllib.request.urlopen(self.request(msg), timeout=TIMEOUT) as answer:  # noqa: S310 (https only)
                answer.read()
        except urllib.error.HTTPError as e:
            detail = _text(e.read()[:500])
            try:
                detail = str(json.loads(detail).get("message") or detail)
            except (ValueError, AttributeError):
                pass
            raise MailFailed(f"ses_{e.code}", detail) from None
        except (urllib.error.URLError, OSError) as e:
            raise MailFailed("ses_unreachable", str(getattr(e, "reason", e))) from None


def sigv4_headers(
    method: str,
    host: str,
    path: str,
    body: bytes,
    region: str,
    service: str,
    key_id: str,
    secret: str,
    at: datetime,
) -> dict[str, str]:
    """The headers of an AWS Signature Version 4 request (JSON body, no query string)."""
    amz_date = at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    day = amz_date[:8]
    payload = hashlib.sha256(body).hexdigest()
    canonical_headers = f"content-type:application/json\nhost:{host}\nx-amz-date:{amz_date}\n"
    signed = "content-type;host;x-amz-date"
    canonical = "\n".join([method, path, "", canonical_headers, signed, payload])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = ("AWS4" + secret).encode()
    for part in (day, region, service, "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "Host": host,
        "X-Amz-Date": amz_date,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={signed}, Signature={signature}",
    }


@dataclass(frozen=True)
class FileTransport:
    """Development and tests: one .eml per mail in a folder (ERP_MAIL_FILE_DIR)."""

    folder: Path

    def send(self, msg: EmailMessage) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}-{uuid.uuid4().hex[:8]}.eml"
        (self.folder / name).write_bytes(msg.as_bytes())


def _text(value: Any) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _scrub(message: str, secret: str) -> str:
    return message.replace(secret, "***") if secret else message


def file_dir() -> Path | None:
    """ERP_MAIL_FILE_DIR, never in SaaS mode (a warning at start-up instead)."""
    raw = os.environ.get("ERP_MAIL_FILE_DIR", "").strip()
    if not raw or config.is_saas():
        return None
    return Path(raw)


# ---------------------------------------------------------------- the platform sender (settings)


@dataclass(frozen=True)
class PlatformMail:
    """The platform sender as stored in `settings` under PLATFORM_KEY: the field names are those of
    core/platform_settings.py (MAIL_FIELDS, MAIL_SECRETS), which Platform > Settings writes."""

    provider: str = ""  # ses, smtp; "" = not configured
    region: str = DEFAULT_REGION
    access_key_id: str = ""
    secret_access_key_enc: str = field(default="", repr=False)
    host: str = ""
    port: int | None = None
    security: str = "starttls"
    username: str = ""
    password_enc: str = field(default="", repr=False)
    from_address: str = ""
    from_name: str = DEFAULT_FROM_NAME

    @classmethod
    def from_json(cls, raw: Any) -> PlatformMail:
        try:
            data = json.loads(raw) if isinstance(raw, str) and raw else (raw or {})
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if "secret_enc" in data and not data.get("secret_access_key_enc"):  # the name of the first wave 2 drafts
            data = {**data, "secret_access_key_enc": data["secret_enc"]}
        known = {f: data[f] for f in cls.__dataclass_fields__ if f in data and data[f] is not None}
        return cls(**known)

    def to_json(self) -> str:
        return json.dumps({f: getattr(self, f) for f in self.__dataclass_fields__}, sort_keys=True)

    @property
    def configured(self) -> bool:
        if not self.from_address:
            return False
        if self.provider == "ses":
            return bool(self.region and self.access_key_id and self.secret_access_key_enc)
        if self.provider == "smtp":
            return bool(self.host and self.port)
        return False

    def view(self) -> Row:
        """What GET /api/platform/settings shows under "mail": never a secret."""
        return {
            "provider": self.provider,
            "region": self.region,
            "accessKeyId": self.access_key_id,
            "hasSecret": bool(self.secret_access_key_enc),
            "host": self.host,
            "port": self.port,
            "security": self.security,
            "username": self.username,
            "hasPassword": bool(self.password_enc),
            "fromAddress": self.from_address,
            "fromName": self.from_name,
        }

    def transport(self) -> Transport:
        if self.provider == "ses":
            return SesTransport(self.region, self.access_key_id, decrypt_secret(self.secret_access_key_enc))
        return SmtpTransport(
            self.host, int(self.port or 0), self.security, self.username, decrypt_secret(self.password_enc)
        )


def _secret_change(p: Mapping[str, Any], key: str, kept: str, field_name: str) -> str:
    """A secret of a form: not sent = kept, "" = cleared, a value = encrypted."""
    if key not in p or p[key] is None:
        return kept
    value = str(p[key])
    return encrypt_secret(value, field_name) if value else ""


def platform_from_payload(p: Mapping[str, Any], existing: PlatformMail) -> PlatformMail:
    """The platform sender from the "mail" object of PUT /api/platform/settings (field names mail.<x> in the
    errors). A field not sent keeps its value; a secret not sent is kept, "" clears it."""
    if not isinstance(p, Mapping):
        raise AppError("invalid_body", "mail")

    def pick(key: str, current: Any) -> Any:
        return p[key] if key in p and p[key] is not None else current

    provider = str(pick("provider", existing.provider)).strip().lower()
    if provider and provider not in PROVIDERS:
        raise AppError("invalid_choice", "mail.provider")
    port_raw = pick("port", existing.port)
    port: int | None
    if port_raw in (None, ""):
        port = None
    else:
        try:
            port = int(port_raw)
        except (TypeError, ValueError):
            raise AppError("invalid_value", "mail.port") from None
        if not 0 < port < 65536:
            raise AppError("invalid_value", "mail.port")
    out = PlatformMail(
        provider=provider,
        region=str(pick("region", existing.region) or DEFAULT_REGION).strip(),
        access_key_id=str(pick("accessKeyId", existing.access_key_id)).strip(),
        secret_access_key_enc=_secret_change(
            p, "secretAccessKey", existing.secret_access_key_enc, "mail.secretAccessKey"
        ),
        host=str(pick("host", existing.host)).strip(),
        port=port,
        security=str(pick("security", existing.security) or "starttls").strip().lower(),
        username=str(pick("username", existing.username)).strip(),
        password_enc=_secret_change(p, "password", existing.password_enc, "mail.password"),
        from_address=str(pick("fromAddress", existing.from_address)).strip(),
        from_name=str(pick("fromName", existing.from_name)).strip() or DEFAULT_FROM_NAME,
    )
    if not provider:
        return out  # no platform sender: the mails answer 503 mail_not_configured
    if provider == "ses":
        if not REGION.fullmatch(out.region):
            raise AppError("invalid_value", "mail.region")
        if not out.access_key_id:
            raise AppError("required", "mail.accessKeyId")
        if not out.secret_access_key_enc:
            raise AppError("required", "mail.secretAccessKey")
    else:
        if not out.host:
            raise AppError("required", "mail.host")
        if not HOST.fullmatch(out.host):
            raise AppError("invalid_value", "mail.host")
        if out.port is None:
            raise AppError("required", "mail.port")
        if out.security not in SECURITIES:
            raise AppError("invalid_choice", "mail.security")
    if not out.from_address:
        raise AppError("required", "mail.fromAddress")
    if not valid_email(out.from_address):
        raise AppError("invalid_value", "mail.fromAddress")
    return out


# ---------------------------------------------------------------- a company's own server


@dataclass(frozen=True)
class CompanyMail:
    """What the sender needs of a company: its name, its own server (when use_own and complete), its address."""

    company_id: int
    name: str
    use_own: bool = False
    host: str = ""
    port: int | None = None
    security: str = "starttls"
    username: str = ""
    password_enc: str = field(default="", repr=False)
    from_address: str = ""
    from_name: str = ""

    @property
    def own_server(self) -> bool:
        """It sends through its own server: use_own, a host and a from address (the port defaults by security)."""
        return self.use_own and bool(self.host and self.from_address)

    def transport(self) -> SmtpTransport:
        port = int(self.port or (465 if self.security == "ssl" else 587))
        return SmtpTransport(self.host, port, self.security, self.username, decrypt_secret(self.password_enc))


# ---------------------------------------------------------------- the log (mail_log)


class MailLog(Protocol):
    def add(self, row: Row) -> None: ...
    def count_platform(self, company_id: int, since: datetime) -> int: ...
    def purge(self, before: datetime) -> int: ...


class MailLogRepository:
    """mail_log, each write in a transaction of its own (kept even when the request fails afterwards)."""

    def add(self, row: Row) -> None:
        from powererp.models import MailLog as MailLogRow

        with database.session_scope() as s:
            s.add(MailLogRow(**row))

    def count_platform(self, company_id: int, since: datetime) -> int:
        from sqlalchemy import func, select

        from powererp.models import MailLog as MailLogRow

        q = select(func.count()).where(
            MailLogRow.company_id == company_id,
            MailLogRow.sender == "platform",
            MailLogRow.status == "sent",
            MailLogRow.at >= since,
        )
        with database.session_scope() as s:
            return int(s.scalar(q) or 0)

    def purge(self, before: datetime) -> int:
        from sqlalchemy import delete

        from powererp.models import MailLog as MailLogRow

        with database.session_scope() as s:
            return int(s.execute(delete(MailLogRow).where(MailLogRow.at < before)).rowcount or 0)


@contextmanager
def _reader() -> Iterator[Any]:
    """The request's session when there is one (sees what it wrote), else a short transaction."""
    try:
        yield database.current()
        return
    except RuntimeError:
        pass
    with database.session_scope() as s:
        yield s


def company_mail(company_id: int) -> CompanyMail | None:
    """The company's name and mail settings (company_mail_settings), None when the company does not exist."""
    from sqlalchemy import select

    from powererp.models import Company, CompanyMailSettings

    with _reader() as s:
        name = s.scalar(select(Company.name).where(Company.id == company_id))
        if name is None:
            return None
        m = s.get(CompanyMailSettings, company_id)
    if m is None:
        return CompanyMail(company_id, name)
    return CompanyMail(
        company_id=company_id,
        name=name,
        use_own=bool(m.use_own),
        host=m.smtp_host,
        port=m.smtp_port,
        security=m.smtp_security,
        username=m.smtp_username,
        password_enc=m.smtp_password_enc,
        from_address=m.from_address,
        from_name=m.from_name,
    )


def operator_addresses() -> list[tuple[str, str]]:
    """(e-mail, language) of the platform operators (users.platform_role = operator, active, not deleted, with an
    e-mail): where the platform's own notices go (a plan request)."""
    from sqlalchemy import select

    from powererp.models import User

    q = (
        select(User.email, User.lang)
        .where(
            User.platform_role == "operator",
            User.active.is_(True),
            User.deleted_at.is_(None),
            User.email != "",
        )
        .order_by(User.id)
    )
    with _reader() as s:
        return [(str(email), str(lang or "fr")) for email, lang in s.execute(q)]


def account_name(account_id: int) -> str:
    from sqlalchemy import select

    from powererp.models import Account

    with _reader() as s:
        return str(s.scalar(select(Account.name).where(Account.id == account_id)) or "")


# ---------------------------------------------------------------- the service


@dataclass(frozen=True)
class Outgoing:
    """A mail ready to go: the message, how it goes, and what mail_log keeps of it."""

    kind: str
    message: EmailMessage = field(repr=False)
    transport: Transport = field(repr=False)
    sender: str  # platform, company
    recipients: int
    account_id: int | None = None
    company_id: int | None = None


def _today_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


class MailService:
    """Builds, sends and logs the mails. No Flask: init_app() gives it the after-commit queue of the requests."""

    def __init__(
        self,
        get_setting: Callable[..., Any],
        log: MailLog | None = None,
        companies: Callable[[int], CompanyMail | None] = company_mail,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        defer: Callable[[Outgoing], None] | None = None,
        operators: Callable[[], list[tuple[str, str]]] = operator_addresses,
        accounts: Callable[[int], str] = account_name,
    ):
        """get_setting(key, default): the platform settings; companies(id): a company's name and own server;
        defer(out): sends after the commit of the request (init_app), else at once; operators(): (e-mail, language)
        of the platform operators; accounts(id): an account's name."""
        self.get_setting = get_setting
        self.log = log or MailLogRepository()
        self.companies = companies
        self.operators = operators
        self.accounts = accounts
        self.now = now
        self.defer = defer or self.deliver

    # ---------------------------------------------------------------- configuration
    def platform(self) -> PlatformMail:
        return PlatformMail.from_json(self.get_setting(PLATFORM_KEY))

    def daily_cap(self) -> int:
        try:
            return max(0, int(self.get_setting(CAP_KEY, DEFAULT_CAP)))
        except (TypeError, ValueError):
            return DEFAULT_CAP

    def platform_ready(self) -> bool:
        """The platform sender can send (or the file folder of development is set)."""
        return file_dir() is not None or self.platform().configured

    def _platform(self) -> tuple[Transport, PlatformMail]:
        folder = file_dir()
        conf = self.platform()
        if folder is not None:
            address = conf.from_address or "no-reply@powererp.invalid"
            return FileTransport(folder), replace(conf, from_address=address)
        if not conf.configured:
            raise not_configured()
        return conf.transport(), conf

    # ---------------------------------------------------------------- building
    def prepare(
        self,
        kind: str,
        to: str | list[str],
        template: str,
        lang: str | None = None,
        values: Mapping[str, Any] | None = None,
        account_id: int | None = None,
        company_id: int | None = None,
    ) -> Outgoing:
        """A mail from a template, checked now: 503 mail_not_configured when no sender can send it, 429
        mail_cap_reached (detail: the cap) when the company's business mails through the platform sender reached
        the cap today. Nothing is sent nor written here."""
        recipients = [to] if isinstance(to, str) else list(to)
        recipients = [r for r in (x.strip() for x in recipients) if r]
        if not recipients or not all(valid_email(r) for r in recipients):
            raise AppError("invalid_value", "to")
        subject, body = render(template, lang, values)
        msg = EmailMessage()
        msg["To"] = ", ".join(recipients)
        msg["Subject"] = subject
        msg.set_content(body)
        business = kind not in ACCOUNT_KINDS
        company = self.companies(company_id) if company_id is not None else None
        if business and company is not None and company.own_server:
            transport: Transport = company.transport()
            msg["From"] = formataddr((company.from_name or company.name, company.from_address))
            sender = "company"
        else:
            transport, conf = self._platform()
            if business and company is not None:
                self._check_cap(company.company_id)
                msg["From"] = formataddr((f"{company.name} via {conf.from_name}", conf.from_address))
                if company.from_address:
                    msg["Reply-To"] = company.from_address
            else:
                msg["From"] = formataddr((conf.from_name, conf.from_address))
            sender = "platform"
        msg["Message-ID"] = make_msgid(domain=msg["From"].addresses[0].domain or "powererp.invalid")
        msg["Date"] = self.now().astimezone(UTC).strftime("%a, %d %b %Y %H:%M:%S +0000")
        return Outgoing(kind, msg, transport, sender, len(recipients), account_id, company_id)

    def _check_cap(self, company_id: int) -> None:
        cap = self.daily_cap()
        if self.log.count_platform(company_id, _today_start(self.now())) >= cap:
            raise AppError("mail_cap_reached", status=429, detail=str(cap))

    # ---------------------------------------------------------------- sending
    def send(self, out: Outgoing) -> None:
        """Sends after the commit of the request (or at once outside a request)."""
        self.defer(out)

    def deliver(self, out: Outgoing) -> bool:
        """Sends now; a failure is logged (never raised). Returns True when sent."""
        try:
            self._deliver(out)
            return True
        except MailFailed as e:
            logger.warning("PowerERP mail %s not sent: %s %s", out.kind, e.code, e.detail)
            return False

    def send_now(self, out: Outgoing) -> None:
        """Sends now: 400 mail_failed (detail: the server's answer) when it fails (the "send a test" buttons)."""
        try:
            self._deliver(out)
        except MailFailed as e:
            raise AppError("mail_failed", detail=e.detail or e.code) from None

    def _deliver(self, out: Outgoing) -> None:
        status, error = "sent", ""
        try:
            out.transport.send(out.message)
        except MailFailed as e:
            status, error = "failed", e.code
            raise
        except Exception as e:  # an unexpected failure of a transport is a failed mail, not a 500
            status, error = "failed", "unexpected"
            raise MailFailed("unexpected", type(e).__name__) from None
        finally:
            self._log(out, status, error)

    def _log(self, out: Outgoing, status: str, error: str) -> None:
        try:
            self.log.add(
                {
                    "account_id": out.account_id,
                    "company_id": out.company_id,
                    "at": self.now(),
                    "kind": out.kind[:30],
                    "sender": out.sender,
                    "recipients": out.recipients,
                    "status": status,
                    "error": error[:60],
                }
            )
        except Exception:
            logger.exception("PowerERP mail: mail_log row of %s not written", out.kind)

    def send_test(
        self, to: str, lang: str | None = None, company_id: int | None = None, account_id: int | None = None
    ) -> Row:
        """A test mail, sent now: with company_id through that company's own server (503 mail_not_configured when
        it has none: the test is of its server, never the platform sender), else through the platform sender (POST
        /api/platform/settings/mail-test). 400 invalid_value/to, 503 mail_not_configured, 400 mail_failed."""
        if company_id is not None:
            company = self.companies(company_id)
            if company is None or not company.own_server:
                raise not_configured()
            out = self.prepare("company_test", to, "mail_test", lang, {}, account_id, company_id)
        else:
            out = self.prepare("platform_test", to, "mail_test", lang, {}, account_id=account_id)
        self.send_now(out)
        return {"ok": True}

    def notify_operator(self, event: str, details: Mapping[str, Any]) -> int:
        """The platform's notice to its operators (decision 0038 section 7): "requested" = an account asks for a plan
        (POST /api/account/plan/request; details: accountId, planCode, amount, currency, interval, by). One mail per
        operator in its language, through the platform sender, after the commit. Never fails the request: no
        sender (503 mail_not_configured) or no operator is logged and skipped. Returns the mails queued."""
        if event != "requested":
            return 0
        operators = [(to, lang) for to, lang in self.operators() if valid_email(to)]
        if not operators:
            logger.warning("PowerERP mail: no platform operator with an e-mail, the plan request is not mailed")
            return 0
        account_id = details.get("accountId")
        interval = details.get("interval") or {}
        values = {
            "account": self.accounts(int(account_id)) if account_id is not None else "",
            "account_id": account_id if account_id is not None else "",
            "plan": details.get("planCode", ""),
            "by": details.get("by", ""),
        }
        queued = 0
        for to, lang in operators:
            unit = str(interval.get("unit", ""))
            every = f"{interval.get('count', 1)} {UNIT_NAMES[template_lang(lang)].get(unit, unit)}"
            price = f"{details.get('amount', '')} {details.get('currency', '')} / {every}"
            try:
                out = self.prepare(
                    "plan_requested",
                    to,
                    "plan_requested",
                    lang,
                    {**values, "price": price},
                    account_id=int(account_id) if account_id is not None else None,
                )
            except AppError as e:  # no platform sender: the request stands, the operator sees it in Accounts
                logger.warning("PowerERP mail: the plan request is not mailed to the operator (%s)", e.code)
                return queued
            self.send(out)
            queued += 1
        return queued

    def purge_log(self) -> int:
        return self.log.purge(self.now() - timedelta(days=LOG_DAYS))


# ---------------------------------------------------------------- the platform settings (for the operator's API)


def platform_view(get_setting: Callable[..., Any]) -> Row:
    """The "mail" object of GET /api/platform/settings (never a secret) and the cap."""
    return {"mail": PlatformMail.from_json(get_setting(PLATFORM_KEY)).view(), "mailDailyCap": _cap(get_setting)}


def _cap(get_setting: Callable[..., Any]) -> int:
    try:
        return max(0, int(get_setting(CAP_KEY, DEFAULT_CAP)))
    except (TypeError, ValueError):
        return DEFAULT_CAP


def save_platform(
    get_setting: Callable[..., Any], set_setting: Callable[..., Any], mail: Mapping[str, Any] | None, cap: Any = None
) -> Row:
    """Saves the "mail" object and / or mailDailyCap of PUT /api/platform/settings (None: left as is). 400
    invalid_value / invalid_choice / required on mail.<field>, invalid_value/mailDailyCap; 503 mail_not_configured
    (detail ERP_SECRETS_KEY) for a secret without the key. Returns platform_view(). The caller audits the change
    (never a secret in the details: changed_fields() names them)."""
    if mail is not None:
        conf = platform_from_payload(mail, PlatformMail.from_json(get_setting(PLATFORM_KEY)))
        set_setting(PLATFORM_KEY, conf.to_json())
    if cap is not None:
        try:
            value = int(cap)
        except (TypeError, ValueError):
            raise AppError("invalid_value", "mailDailyCap") from None
        if value < 0 or isinstance(cap, bool):
            raise AppError("invalid_value", "mailDailyCap")
        set_setting(CAP_KEY, str(value))
    return platform_view(get_setting)


def changed_fields(before: Row, after: Row) -> list[str]:
    """The fields of two platform_view() that differ: what an audit event may name (the views hold no secret)."""
    a, b = before.get("mail", {}), after.get("mail", {})
    out = [f"mail.{k}" for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
    if before.get("mailDailyCap") != after.get("mailDailyCap"):
        out.append("mailDailyCap")
    return out


# ---------------------------------------------------------------- Flask: send after the commit


def init_app(app: Any, service: MailService) -> None:
    """The mails a request asks for are sent once the request is committed (response < 400). Must be called
    before powererp.database.init_app (after_request hooks run in the reverse order: this one after the commit)."""
    from flask import g, has_request_context

    def defer(out: Outgoing) -> None:
        if has_request_context():
            g.setdefault("_erp_mail", []).append(out)
        else:
            service.deliver(out)

    def after(response: Any) -> Any:
        pending = g.pop("_erp_mail", None)
        if pending and response.status_code < 400:
            for out in pending:
                service.deliver(out)
        return response

    service.defer = defer
    app.after_request(after)
    if os.environ.get("ERP_MAIL_FILE_DIR", "").strip() and config.is_saas():
        logger.warning("PowerERP: ERP_MAIL_FILE_DIR is ignored with ERP_TENANCY=saas (development only)")


__all__ = [
    "ACCOUNT_KINDS",
    "CAP_KEY",
    "PLATFORM_KEY",
    "CompanyMail",
    "FileTransport",
    "MailFailed",
    "MailLogRepository",
    "MailService",
    "Outgoing",
    "PlatformMail",
    "SesTransport",
    "SmtpTransport",
    "changed_fields",
    "company_mail",
    "decrypt_secret",
    "encrypt_secret",
    "init_app",
    "operator_addresses",
    "platform_from_payload",
    "platform_view",
    "render",
    "save_platform",
    "secrets_ready",
    "sigv4_headers",
    "valid_email",
]
