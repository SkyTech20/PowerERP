"""Companies, branches and the mail settings of a company (docs/decisions/0038 sections 1, 3, 5 and 7).

An account has companies (legal entities: the isolation boundary of the business data) and each company has branches
(établissements, one of them the main branch). These services work on the account of the request only: a company or
branch of another account is a 404, as if it did not exist.

- Limits of the plans (SaaS): creating or **reactivating** a company or a branch is refused over max_companies /
  max_branches (409 limit_reached, detail {"limit", "used"}), after a lock of the account row so two creations at once
  cannot both pass. What already exists stays usable after a downgrade.
- Seats (SaaS, decision 0040 §4 and §16 wave 6): a company added (created or reactivated) starts on Free when it has
  no tier, and the users of the account who work in every company take a seat there at once: over its limit.seats,
  409 limit_reached/seats (`added`, given by the module: nothing on a single-client server).
- A company is created with its main branch, of the company's code (as the migration and the sign-up make them).
  The main branch of a company stays active and cannot be deleted (409 main_branch); another branch made main takes
  the flag over.
- A branch used by a document, a warehouse, a movement or a key cannot be deleted (409 in_use): deactivate it.
- The mail settings keep the passwords encrypted (ERP_SECRETS_KEY, the cipher given to the service) and never return
  them (hasSmtpPassword / hasImapPassword): a password not sent is kept, "" clears it.
- The company's own SMTP server is a public one on a mail port (core/netguard.py, docs/decisions/0051), checked when it is
  saved, before a test and at each sending: 422 mail_server_refused (smtpHost, smtpPort).
- A company, a branch and the mail settings have a version (iVersion, docs/decisions/0051 and 0041 §11.2): + 1 on each
  change (0: mail settings never saved). A save made from another one is refused (409 stale_version); without a version
  it is accepted.
- A change of a company's or branch's time zone, active flag or main branch drops the cached single-tenant default
  (tenant.forget, given as `forget`).

No Flask here: the routes (powererp/modules/companies/__init__.py) call these methods.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol

from powererp.core import clock, netguard, versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.pagination import paginate
from powererp.core.values import boolean, text

from .repository import CompanyRepository

logger = logging.getLogger(__name__)
Row = dict[str, Any]

# Canada only (docs/decisions/0038): the provinces and territories and the time zones of the country (the same lists
# as static/js/resources/admin.js)
PROVINCES = ("QC", "ON", "NB", "NS", "PE", "NL", "MB", "SK", "AB", "BC", "YT", "NT", "NU")
TIMEZONES = (
    "America/Toronto",
    "America/Halifax",
    "America/Moncton",
    "America/St_Johns",
    "America/Winnipeg",
    "America/Regina",
    "America/Edmonton",
    "America/Vancouver",
    "America/Whitehorse",
    "America/Yellowknife",
    "America/Iqaluit",
    "America/Blanc-Sablon",
)
CURRENCIES = ("CAD",)
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,19}")
DOC_PREFIX = re.compile(r"[A-Z0-9]{0,6}")
# the legal numbers, typed with spaces or dashes or not ("123 456 789 RT 0001")
FORMATS = {
    "bn": re.compile(r"\d{9}"),  # business number
    "gstNumber": re.compile(r"\d{9}RT\d{4}"),  # GST / HST account: BN + RT + 4 digits
    "qstNumber": re.compile(r"\d{10}TQ\d{4}"),  # Quebec QST: 10 digits + TQ + 4 digits
    "neq": re.compile(r"\d{10}"),  # Quebec enterprise number
}
SECURITIES = ("starttls", "ssl")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

COMPANY_FIELDS = {  # API -> column
    "code": "code",
    "name": "name",
    "legalName": "legal_name",
    "bn": "bn",
    "gstNumber": "gst_number",
    "qstNumber": "qst_number",
    "neq": "neq",
    "province": "province",
    "currency": "currency",
    "timezone": "timezone",
    "active": "active",
}
BRANCH_FIELDS = {
    "code": "code",
    "name": "name",
    "address1": "address1",
    "address2": "address2",
    "city": "city",
    "province": "province",
    "postalCode": "postal_code",
    "country": "country",
    "phone": "phone",
    "email": "email",
    "docPrefix": "doc_prefix",
    "timezone": "timezone",
    "isMain": "is_main",
    "active": "active",
}
BRANCH_TEXTS = {  # the free texts of a branch: API field -> longest length (the columns)
    "name": 200,
    "address1": 200,
    "address2": 200,
    "city": 100,
    "postalCode": 10,
    "phone": 40,
    "email": 200,
}
MAIL_FIELDS = {
    "useOwn": "use_own",
    "smtpHost": "smtp_host",
    "smtpPort": "smtp_port",
    "smtpSecurity": "smtp_security",
    "smtpUsername": "smtp_username",
    "fromAddress": "from_address",
    "fromName": "from_name",
    "imapHost": "imap_host",
    "imapPort": "imap_port",
    "imapSecurity": "imap_security",
    "imapUsername": "imap_username",
}
MAIL_DEFAULTS: Row = {
    "use_own": False,
    "smtp_host": "",
    "smtp_port": None,
    "smtp_security": "starttls",
    "smtp_username": "",
    "smtp_password_enc": "",
    "from_address": "",
    "from_name": "",
    "imap_host": "",
    "imap_port": None,
    "imap_security": "ssl",
    "imap_username": "",
    "imap_password_enc": "",
}
PASSWORDS = {"smtpPassword": "smtp_password_enc", "imapPassword": "imap_password_enc"}


class LimitReached(AppError):
    """409 {"error": "limit_reached", "field": <limit key>, "detail": {"limit", "used"}} (docs/decisions/0038 §7)."""

    def __init__(self, key: str, limit: int, used: int) -> None:
        super().__init__("limit_reached", key, status=409)
        self.limit, self.used = limit, used

    def to_dict(self) -> dict:
        return {**super().to_dict(), "detail": {"limit": self.limit, "used": self.used}}


class Cipher(Protocol):
    """Encrypts the stored mail passwords (Fernet, ERP_SECRETS_KEY: powererp/core/secretbox.py)."""

    def encrypt(self, value: str) -> str: ...

    def decrypt(self, value: str) -> str: ...


# (company id, recipient, language) -> {"ok": true}: the test message through the company's own server, sent now
# (powererp/core/mail.py MailService.send_test: 400 mail_failed with the server's answer, 503 mail_not_configured)
SendTest = Callable[[int, str, str | None], Row]
Limit = Callable[[int, str], int | None]


def _compact(value: Any) -> str:
    return re.sub(r"[\s-]", "", text(value)).upper()


def _company_out(r: Mapping[str, Any]) -> Row:
    return {"id": int(r["id"]), **{api: r[col] for api, col in COMPANY_FIELDS.items()}, "iVersion": int(r["version"])}


def _branch_out(r: Mapping[str, Any]) -> Row:
    fields = {api: r[col] for api, col in BRANCH_FIELDS.items()}
    return {"id": int(r["id"]), "companyId": int(r["company_id"]), **fields, "iVersion": int(r["version"])}


def _next_version(row: Mapping[str, Any], sent: int | None) -> int:
    """The version of the row (read locked) after a change made from the version `sent`: 409 stale_version when it is
    another one."""
    now = {versioning.FIELD: row["version"]}
    versioning.check(now, sent)
    return versioning.bump(now)


def _required(payload: Mapping[str, Any], field: str) -> str:
    v = text(payload.get(field))
    if not v:
        raise AppError("required", field)
    return v


def _code(payload: Mapping[str, Any]) -> str:
    code = _required(payload, "code")
    if not CODE.fullmatch(code):
        raise AppError("invalid_value", "code")
    return code


def _timezone(payload: Mapping[str, Any]) -> str | None:
    tz = text(payload.get("timezone"))
    if not tz:
        return None
    if tz not in TIMEZONES:
        raise AppError("invalid_choice", "timezone")
    return tz


def _id(value: Any, field: str) -> int:
    try:
        n = int(text(value))
    except ValueError:
        raise AppError("invalid_value", field) from None
    if n <= 0:
        raise AppError("invalid_value", field)
    return n


def _port(value: Any, field: str) -> int | None:
    v = text(value)
    if not v:
        return None
    if not v.isdigit() or not 1 <= int(v) <= 65535:
        raise AppError("invalid_value", field)
    return int(v)


def check_mail_server(row: Mapping[str, Any]) -> None:
    """422 mail_server_refused/smtpPort (detail: the ports) or /smtpHost: one answer for a name without an address and
    for one inside a network, so that the answers do not map the server's own network."""
    if netguard.private_allowed():
        return
    port = int(row["smtp_port"] or (465 if row["smtp_security"] == "ssl" else 587))
    try:
        netguard.checked_addresses(str(row["smtp_host"]), port)
    except netguard.ServerRefused as e:
        logger.warning("PowerERP: the mail server of a company is refused: %s", e.reason)
        if e.field == "port":
            ports = ", ".join(str(p) for p in netguard.PORTS)
            raise AppError("mail_server_refused", "smtpPort", detail=ports) from None
        raise AppError("mail_server_refused", "smtpHost") from None


class _Base:
    def __init__(
        self,
        repo: CompanyRepository,
        account: Callable[[], int],
        limit: Limit,
        forget: Callable[[], None],
        added: Callable[[int, int], None] | None = None,
    ):
        """added(account_id, company_id): a company was created or reactivated (its tier, its seats: 409
        limit_reached/seats rolls the request back)."""
        self.repo = repo
        self.account = account
        self.limit = limit
        self.forget = forget
        self.added = added or (lambda account_id, company_id: None)

    def _check_limit(self, account_id: int, key: str, used: int) -> None:
        """Over the limit of the plans: 409 limit_reached (the account row is locked by the caller)."""
        limit = self.limit(account_id, key)
        if limit is not None and used >= limit:
            raise LimitReached(key, limit, used)

    def company_of(self, company_id: Any, lock: bool = False) -> Row:
        """The company of the account (404 for another account's or an unknown one)."""
        try:
            cid = int(company_id)
        except (TypeError, ValueError):
            raise NotFound() from None
        r = self.repo.company(self.account(), cid, lock=lock)
        if r is None:
            raise NotFound()
        return r


class CompanyService(_Base):
    """GET|POST /api/companies, GET|PUT /api/companies/<id>."""

    def list(self) -> list[Row]:
        return [_company_out(r) for r in self.repo.companies(self.account())]

    def get(self, company_id: Any) -> Row:
        return _company_out(self.company_of(company_id))

    def _values(self, payload: Mapping[str, Any], current: Mapping[str, Any] | None) -> Row:
        """The columns of a company from the payload; a field not sent keeps its value (a new one: the default)."""
        base = {**{"legal_name": "", "bn": "", "gst_number": "", "qst_number": "", "neq": ""}, **(current or {})}

        def given(field: str) -> bool:
            return field in payload or current is None

        out: Row = {}
        out["code"] = _code(payload) if given("code") else base["code"]
        out["name"] = _required(payload, "name") if given("name") else base["name"]
        if len(out["name"]) > 200:
            raise AppError("invalid_value", "name")
        out["legal_name"] = text(payload.get("legalName")) if "legalName" in payload else base["legal_name"]
        if len(out["legal_name"]) > 200:
            raise AppError("invalid_value", "legalName")
        for field, pattern in FORMATS.items():
            col = COMPANY_FIELDS[field]
            v = _compact(payload.get(field)) if field in payload else base[col]
            if v and not pattern.fullmatch(v):
                raise AppError("invalid_value", field)
            out[col] = v
        province = text(payload.get("province")).upper() if "province" in payload else base.get("province") or "QC"
        if province not in PROVINCES:
            raise AppError("invalid_choice", "province")
        out["province"] = province
        currency = text(payload.get("currency")).upper() if "currency" in payload else base.get("currency") or "CAD"
        if currency not in CURRENCIES:
            raise AppError("invalid_choice", "currency")
        out["currency"] = currency
        out["timezone"] = _timezone(payload) if "timezone" in payload else base.get("timezone")
        out["active"] = boolean(payload.get("active", True)) if given("active") else bool(base["active"])
        return out

    def create(self, payload: Mapping[str, Any]) -> Row:
        account = self.account()
        values = self._values(payload, None)
        self.repo.lock_account(account)
        if self.repo.company_code_taken(account, values["code"]):
            raise AppError("duplicate", "code", status=409)
        if values["active"]:
            self._check_limit(account, "max_companies", self.repo.count_active_companies(account))
        cid = self.repo.insert_company(account, values)
        # a company works in a branch: its main one, at once, of the company's code (not counted against max_branches)
        self.repo.insert_branch(
            cid,
            {
                "code": values["code"],
                "name": values["name"][:200],
                "province": values["province"],
                "is_main": True,
                "active": True,
            },
        )
        if values["active"]:
            self.added(account, cid)
        self.forget()
        return self.get(cid)

    def update(self, company_id: Any, payload: Mapping[str, Any], if_match: str | None = None) -> Row:
        sent = versioning.expected(payload, if_match)
        account = self.account()
        current = self.company_of(company_id, lock=True)
        version = _next_version(current, sent)
        values = {**self._values(payload, current), "version": version}
        if values["code"].lower() != str(current["code"]).lower() and self.repo.company_code_taken(
            account, values["code"], exclude_id=current["id"]
        ):
            raise AppError("duplicate", "code", status=409)
        if values["active"] and not current["active"]:  # reactivating counts as creating
            self.repo.lock_account(account)
            self._check_limit(account, "max_companies", self.repo.count_active_companies(account))
        if current["active"] and not values["active"]:
            # the last active company of the account stays active: without one, nobody (its administrator included)
            # could sign in to a company, nor turn it back on
            self.repo.lock_account(account)
            if self.repo.count_active_companies(account) <= 1:
                raise AppError("in_use", "active", status=409, detail="last_company")
        self.repo.update_company(current["id"], values)
        if values["active"] and not current["active"]:
            self.added(account, int(current["id"]))
        if values["timezone"] != current["timezone"] or values["active"] != current["active"]:
            self.forget()
        return self.get(current["id"])


class BranchService(_Base):
    """GET|POST /api/branches, GET|PUT|DELETE /api/branches/<id>; the doc_prefix of the branch of the work being
    done (the document numbers, powererp/modules/purchasing DocumentNumbering)."""

    def __init__(
        self,
        repo: CompanyRepository,
        account: Callable[[], int],
        limit: Limit,
        forget: Callable[[], None],
        current_company: Callable[[], int],
        current_branch: Callable[[], int | None],
        in_use: Callable[[int], bool] = lambda _bid: False,
    ) -> None:
        super().__init__(repo, account, limit, forget)
        self.current_company = current_company
        self.current_branch = current_branch
        self.in_use = in_use  # the references registry ("branch"): a module may say a branch is still used

    def list(self, args: Mapping[str, str]) -> Row:
        """{total, page, size, items} of the branches of the account; companyId, active (true / false), q, sort,
        page, size."""
        company = text(args.get("companyId"))
        active = text(args.get("active")).lower()
        rows = self.repo.branches(
            self.account(),
            company_id=int(company) if company.isdigit() else None,
            active=True if active == "true" else False if active == "false" else None,
        )
        if company and not company.isdigit():
            rows = []
        rest = {k: v for k, v in args.items() if k not in ("companyId", "active")}
        return paginate([_branch_out(r) for r in rows], ("code", "name", "city", "address1", "docPrefix"), rest)

    def _branch(self, branch_id: Any, lock: bool = False) -> Row:
        try:
            bid = int(branch_id)
        except (TypeError, ValueError):
            raise NotFound() from None
        r = self.repo.branch(self.account(), bid, lock=lock)
        if r is None:
            raise NotFound()
        return r

    def get(self, branch_id: Any) -> Row:
        return _branch_out(self._branch(branch_id))

    def _values(self, payload: Mapping[str, Any], current: Mapping[str, Any] | None) -> Row:
        def given(field: str) -> bool:
            return field in payload or current is None

        out: Row = {}
        out["code"] = _code(payload) if given("code") else current["code"]  # type: ignore[index]
        out["name"] = _required(payload, "name") if given("name") else current["name"]  # type: ignore[index]
        for field, longest in BRANCH_TEXTS.items():
            if field == "name" or not given(field):
                continue
            v = text(payload.get(field))
            if len(v) > longest:
                raise AppError("invalid_value", field)
            out[BRANCH_FIELDS[field]] = v
        if given("email") and out["email"] and not EMAIL.fullmatch(out["email"]):
            raise AppError("invalid_value", "email")
        if given("province"):
            province = text(payload.get("province")).upper()
            if province and province not in PROVINCES:
                raise AppError("invalid_choice", "province")
            out["province"] = province
        if given("country"):
            country = text(payload.get("country")).upper() or "CA"
            if country != "CA":  # Canada only (docs/decisions/0038)
                raise AppError("invalid_choice", "country")
            out["country"] = country
        if given("docPrefix"):
            prefix = text(payload.get("docPrefix"))
            if not DOC_PREFIX.fullmatch(prefix):
                raise AppError("invalid_value", "docPrefix")
            out["doc_prefix"] = prefix
        if given("timezone"):
            out["timezone"] = _timezone(payload)
        out["is_main"] = boolean(payload.get("isMain")) if given("isMain") else bool(current["is_main"])  # type: ignore[index]
        out["active"] = boolean(payload.get("active", True)) if given("active") else bool(current["active"])  # type: ignore[index]
        if out["is_main"] and not out["active"]:
            raise AppError("main_branch", "active", status=409)
        return out

    def create(self, payload: Mapping[str, Any]) -> Row:
        account = self.account()
        raw = payload.get("companyId")
        company = self.repo.company(account, _id(raw, "companyId")) if text(raw) else None
        if text(raw) and company is None:
            raise AppError("unknown_ref", "companyId")
        cid = int(company["id"]) if company is not None else self.current_company()
        values = self._values(payload, None)
        self.repo.lock_account(account)
        if self.repo.branch_code_taken(cid, values["code"]):
            raise AppError("duplicate", "code", status=409)
        if values["active"]:
            self._check_limit(account, "max_branches", self.repo.count_active_branches(account))
        if values["is_main"]:
            self.repo.clear_main(cid)
        bid = self.repo.insert_branch(cid, values)
        if values["is_main"] or values["timezone"]:
            self.forget()
        return self.get(bid)

    def update(self, branch_id: Any, payload: Mapping[str, Any], if_match: str | None = None) -> Row:
        sent = versioning.expected(payload, if_match)
        account = self.account()
        current = self._branch(branch_id, lock=True)
        version = _next_version(current, sent)
        if "companyId" in payload and text(payload.get("companyId")) != str(current["company_id"]):
            raise AppError("invalid_value", "companyId")  # a branch never changes company (its documents stay)
        values = self._values(payload, current)
        if current["is_main"] and not values["is_main"]:  # another branch is made main instead
            raise AppError("main_branch", "isMain", status=409)
        if current["is_main"] and not values["active"]:
            raise AppError("main_branch", "active", status=409)
        if values["code"].lower() != str(current["code"]).lower() and self.repo.branch_code_taken(
            current["company_id"], values["code"], exclude_id=current["id"]
        ):
            raise AppError("duplicate", "code", status=409)
        if values["active"] and not current["active"]:  # reactivating counts as creating
            self.repo.lock_account(account)
            self._check_limit(account, "max_branches", self.repo.count_active_branches(account))
        if values["is_main"] and not current["is_main"]:
            self.repo.clear_main(current["company_id"])
        self.repo.update_branch(current["id"], {**values, "version": version})
        if any(values.get(k, current[k]) != current[k] for k in ("timezone", "active", "is_main")):
            self.forget()
        return self.get(current["id"])

    def delete(self, branch_id: Any) -> None:
        current = self._branch(branch_id, lock=True)
        if current["is_main"]:
            raise AppError("main_branch", status=409)
        bid = int(current["id"])
        if self.repo.branch_in_use(int(current["company_id"]), bid) or self.in_use(bid):
            raise AppError("in_use", status=409)
        self.repo.delete_branch(bid)
        self.forget()

    def doc_prefix(self, branch_id: int | None = None) -> str:
        """The doc_prefix of that branch, else of the branch of the work being done ("" when none)."""
        bid = branch_id if branch_id is not None else self.current_branch()
        return self.repo.doc_prefix(bid) if bid is not None else ""


class MailSettingsService(_Base):
    """GET|PUT /api/companies/<id>/mail, POST /api/companies/<id>/mail/test (docs/decisions/0038 section 3)."""

    def __init__(
        self,
        repo: CompanyRepository,
        account: Callable[[], int],
        within: Callable[[int], AbstractContextManager[Any]],
        cipher: Callable[[], Cipher | None],
        send_test: SendTest,
        now: Callable[[], datetime] = clock.utcnow,
    ) -> None:
        super().__init__(repo, account, lambda _a, _k: None, lambda: None)
        self.within = within  # tenant.use(<company>): the company's own rows (row-level security, 0038 section 2)
        self.cipher = cipher
        self.send_test = send_test
        self.now = now

    def _stored(self, company_id: int) -> Row:
        return {**MAIL_DEFAULTS, "version": 0, **(self.repo.mail_settings(company_id) or {})}

    @staticmethod
    def _out(r: Mapping[str, Any]) -> Row:
        return {
            **{api: r[col] for api, col in MAIL_FIELDS.items()},
            "hasSmtpPassword": bool(r["smtp_password_enc"]),
            "hasImapPassword": bool(r["imap_password_enc"]),
            "iVersion": int(r["version"]),
        }

    def get(self, company_id: Any) -> Row:
        cid = int(self.company_of(company_id)["id"])
        with self.within(cid):
            return self._out(self._stored(cid))

    def _cipher(self, field: str) -> Cipher:
        c = self.cipher()
        if c is None:  # no ERP_SECRETS_KEY: a password is never kept in clear
            raise AppError("secrets_unavailable", field, status=503)
        return c

    def _values(self, payload: Mapping[str, Any], current: Mapping[str, Any]) -> Row:
        out: Row = {}
        for api, col in MAIL_FIELDS.items():
            if api not in payload:
                continue
            v = payload.get(api)
            if api == "useOwn":
                out[col] = boolean(v)
            elif api in ("smtpPort", "imapPort"):
                out[col] = _port(v, api)
            elif api in ("smtpSecurity", "imapSecurity"):
                sv = text(v).lower() or MAIL_DEFAULTS[col]
                if sv not in SECURITIES:
                    raise AppError("invalid_choice", api)
                out[col] = sv
            else:
                sv = text(v)
                if len(sv) > (255 if api.endswith(("Host", "Username")) else 200):
                    raise AppError("invalid_value", api)
                out[col] = sv
        merged = {**current, **out}
        if merged["from_address"] and not EMAIL.fullmatch(merged["from_address"]):
            raise AppError("invalid_value", "fromAddress")
        if merged["use_own"] and not merged["smtp_host"]:
            raise AppError("required", "smtpHost")
        server = ("use_own", "smtp_host", "smtp_port", "smtp_security")
        if merged["use_own"] and any(merged[k] != current[k] for k in server):
            check_mail_server(merged)
        for api, col in PASSWORDS.items():
            if api not in payload or payload.get(api) is None:
                continue  # not sent: kept
            pw = str(payload.get(api))
            out[col] = self._cipher(api).encrypt(pw) if pw else ""
        return out

    def save(self, company_id: Any, payload: Mapping[str, Any], by: str, if_match: str | None = None) -> Row:
        sent = versioning.expected(payload, if_match)
        cid = int(
            self.company_of(company_id, lock=True)["id"]
        )  # the company's row: the first save has no other to lock
        with self.within(cid):
            current = self._stored(cid)
            version = _next_version(current, sent)
            values = {**self._values(payload, current), "version": version}
            self.repo.save_mail_settings(cid, {**_strip(current), **values}, by, self.now())
            return self._out(self._stored(cid))

    def test(self, company_id: Any, payload: Mapping[str, Any], lang: str | None = None) -> Row:
        """Send a test message with the company's own server: {"ok": true}, or 400 mail_failed (no detail: the log has
        the server's answer), 422 mail_server_refused. Without its own server (useOwn, smtpHost) 503
        mail_not_configured: the platform sender then sends the company's mails (powererp/core/mail.py); without a
        from address 422 required/fromAddress."""
        to = _required(payload, "to")
        if not EMAIL.fullmatch(to):
            raise AppError("invalid_value", "to")
        cid = int(self.company_of(company_id)["id"])
        with self.within(cid):
            s = self._stored(cid)
            if not s["use_own"] or not s["smtp_host"]:
                raise AppError("mail_not_configured", status=503)
            if not s["from_address"]:
                raise AppError("required", "fromAddress")
            check_mail_server(s)
            return self.send_test(cid, to, lang)


def _strip(row: Mapping[str, Any]) -> Row:
    """The columns of company_mail_settings a save writes (not the key nor the last change)."""
    return {k: row[k] for k in MAIL_DEFAULTS}


__all__ = (
    "BranchService",
    "Cipher",
    "CompanyService",
    "LimitReached",
    "MailSettingsService",
)
