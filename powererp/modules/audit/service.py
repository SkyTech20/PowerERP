"""The audit trail (step 4 of the SCOR / ISO plan: ISO 27001 8.15 logging, 8.5 secure authentication; Quebec Law 25).

Two kinds of events, kept in the table audit_log, each in its own transaction (an event is kept even when the
request fails, and is never changed afterwards):
- security: login_ok, login_failed, locked (the account is locked after too many failed logins), login_locked
  (a login refused while locked), unlocked (by the administrator), invite_sent (an invitation sent again), logout,
  password_changed, password_failed, signature_ok / signature_failed (the second signature of a shop floor step,
  checked with the password),
  access_denied (a call refused by the role); and the reads of sensitive data: backup_downloaded, audit_exported,
  privacy_viewed / privacy_exported (a person's file, Law 25);
- change: every call that changes data (POST / PUT / PATCH / DELETE answered with a success), with the screen of the
  permission it needs, the action (create, edit, delete, post, release...), the record and what was sent
  (passwords and secrets masked, long values cut). The calls that only read or calculate (their permission is the
  view of the screen: calc, check, preview) are not changes and are not kept.
The administrator reads it in Administration > Audit log (filters by date, user, kind, event, screen, text) and
exports it to a spreadsheet (texts that a spreadsheet would run as a formula are written as text: core.spreadsheet).
The failed logins / signatures of the log are also what the login throttle counts per address (count_since).

Per account (docs/decisions/0038 §2, §3): every row keeps the account and the company it was done in (account_id,
company_id), taken from the caller (the `context` given by the routes: the session's user or the Agent Key, and the
tenant of the request or of the job), or given by the caller of record(): the events of a known user without a caller
yet (login_ok, login_failed, locked, login_locked, a reset, an invitation accepted) are given the user's account by the
auth module, in SaaS too. A refused login of an unknown user (and an event before any account exists) has neither. The log is read for one account only (the caller's: page, filters,
export); in single tenancy the rows without an account (the refused logins of the deployment's only account) are
read with it, as before; in SaaS they are the platform's, never an account's.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, Text, cast, false, func, or_, select

from powererp import config, database
from powererp.core import correlation, permissions
from powererp.core.security import reserved_username
from powererp.core.spreadsheet import row as sheet_row
from powererp.core.values import text
from powererp.models import AuditEvent

Row = dict[str, Any]
Context = Callable[[], tuple[int | None, int | None]]  # (account_id, company_id) of the work being done
LoginAccount = Callable[[str], int | None]  # the account of a login name (single tenancy), None when unknown
KINDS = ("security", "change")
SECURITY_EVENTS = (
    "login_ok",
    "login_failed",
    "locked",
    "login_locked",
    "unlocked",
    "invite_sent",
    "logout",
    "password_changed",
    "password_failed",
    "signature_ok",
    "signature_failed",
    "access_denied",
    "backup_downloaded",
    "audit_exported",
    "privacy_viewed",
    "privacy_exported",
    "agent_key_created",
    "agent_key_revoked",
    "agent_key_failed",
)
SECRET_KEYS = ("password", "passwd", "pwd", "current", "secret", "token", "apikey", "api_key")
SECRET_WORDS = {"pin"}  # a whole word of the key only ("cPin", "pin_code"; not "shipping")
MAX_VALUE = 300  # characters kept of one value sent
MAX_ITEMS = 50  # lines kept of a list sent
RECORD_KEYS = ("iNo", "cInvoiceNo", "cPO", "NoReception", "cCode", "cProduct", "username", "id")
# The administrator's routes: the screen they belong to (their permission is the administrator role)
ADMIN_SCREENS = {
    "auth.users_collection": "admin.users",
    "auth.users_item": "admin.users",
    "auth.user_unlock": "admin.users",
    "auth.roles_collection": "admin.roles",
    "auth.roles_item": "admin.roles",
    "backup.backup_settings": "admin.backups",
    "backup.backup_settings_save": "admin.backups",
    "backup.backup_run": "admin.backups",
    "sales.company_save": "admin.settings",
    "privacy.privacy_policy": "admin.privacy",
    "privacy.privacy_retention_apply": "admin.privacy",
    "system.reset": "admin.settings",
    "system.clear": "admin.settings",
}
# Writes that are not changes of data (the language of the screens) or have their own security event
# (an anonymization keeps its own event, without the name of the person in the path)
NOT_CHANGES = {
    "auth.login",
    "auth.logout",
    "auth.set_lang",
    "auth.change_password",
    "auth.user_unlock",
    "auth.user_invite",  # its own security event (invite_sent)
    "privacy.privacy_action",
    "agent_keys.agent_keys_collection",  # created / revoked: their own security events (agent_key_created...)
    "agent_keys.agent_key_revoke",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _kept(value: dict) -> dict:
    """A dict fit for a JSONB column of the log: masked (see mask), every value JSON (dates, decimals as text)."""
    kept: dict = json.loads(json.dumps(mask(value), default=str))
    return kept


def _secret(key: Any) -> bool:
    k = str(key)
    if any(s in k.lower() for s in SECRET_KEYS):
        return True
    words = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", k)
    return any(w.lower() in SECRET_WORDS for w in words)


def mask(value: Any, depth: int = 0) -> Any:
    """What was sent, fit to keep: secrets masked, long texts and lists cut."""
    if isinstance(value, dict):
        return {k: ("***" if _secret(k) and v else mask(v, depth + 1)) for k, v in list(value.items())[:MAX_ITEMS]}
    if isinstance(value, list):
        out = [mask(v, depth + 1) for v in value[:MAX_ITEMS]]
        return out + ([f"... {len(value) - MAX_ITEMS} more"] if len(value) > MAX_ITEMS else [])
    if isinstance(value, str) and len(value) > MAX_VALUE:
        return value[:MAX_VALUE] + "..."
    return value


def screen_action(endpoint: str | None, method: str, args: dict) -> tuple[str, str] | None:
    """The screen and the action of a call (None: not a change to keep)."""
    if not endpoint or endpoint in NOT_CHANGES:
        return None
    action = text(args.get("action") or args.get("step"))
    if endpoint in ADMIN_SCREENS:
        verb = endpoint.split(".")[-1] if endpoint.startswith("system.") or endpoint == "backup.backup_run" else ""
        return ADMIN_SCREENS[endpoint], action or verb or permissions.METHOD_ACTION.get(method, "edit")
    needed = permissions.required(endpoint, method, args)
    if needed:
        screen, _, perm = needed[0].partition(":")
        if perm == "view":
            return None  # calc, check, preview: nothing changes
        return screen, action or perm
    if endpoint in permissions.OPEN_ENDPOINTS:
        return None
    module = endpoint.split(".")[0]
    # the web services SkyAI calls (/cgi-bin/): "api" (PowerERP web services), never the internal blueprint name;
    # the rows kept before under "powerware" are not rewritten: they are read as "api" (screen_name)
    module = MODULE_NAMES.get(module, module)
    return module, action or permissions.METHOD_ACTION.get(method, "edit")


# Internal blueprint name -> the module recorded in the audit trail
MODULE_NAMES = {"powerware": "api"}


def screen_name(screen: str) -> str:
    """The screen of a row as shown (the rows recorded before under an internal name: their module's name)."""
    return MODULE_NAMES.get(screen, screen)


def record_of(args: dict, answer: Any) -> str:
    """The record a change is about: the keys of its address, else the key of the record the call answered."""
    keys = [text(v) for k, v in args.items() if k not in ("action", "step")]
    if keys:
        return "/".join(keys)
    if isinstance(answer, dict):
        for k in RECORD_KEYS:
            if text(answer.get(k)):
                return text(answer[k])
    return ""


def owned(account_id: int | None) -> ColumnElement[bool]:
    """The rows of this account: in single tenancy also those without an account (refused logins); in SaaS only the
    account's. No account: no row."""
    if account_id is None:
        return false()
    mine = AuditEvent.account_id == account_id
    return mine if config.is_saas() else or_(mine, AuditEvent.account_id.is_(None))


def _none() -> tuple[int | None, int | None]:
    return None, None


class AuditService:
    def __init__(self, context: Context = _none, login_account: LoginAccount | None = None) -> None:
        """context(): the (account, company) of the caller / job when record() is not given them; login_account(name):
        the account of a security event without a caller (a login is recorded before its session exists)."""
        self._context, self._login_account = context, login_account

    def _owner(self, kind: str, username: str) -> tuple[int | None, int | None]:
        account, company = self._context()
        if account is None and kind == "security" and username and not reserved_username(username):
            if self._login_account is not None and not config.is_saas():
                account = self._login_account(username)
        return account, company

    def record(
        self,
        kind: str,
        event: str,
        username: str = "",
        *,
        screen: str = "",
        method: str = "",
        path: str = "",
        record: str = "",
        status: int = 0,
        ip: str = "",
        details: dict | None = None,
        own_transaction: bool = True,
        account_id: int | None = None,
        company_id: int | None = None,
        correlation_id: str | None = None,
        before: dict | None = None,
        after: dict | None = None,
    ) -> None:
        """Keep one event, in its own transaction (kept even when the request fails); own_transaction=False writes
        it in the request's transaction (kept only with the change it describes, e.g. an anonymization).
        account_id / company_id: given by the caller, else those of the context (see the top). correlation_id: the
        request's X-Request-Id (or the job's id, core/correlation.py) unless given. before / after: the record before
        and after the change, when the caller has them (masked like details)."""
        if account_id is None:
            account_id, found = self._owner(kind, username)
            company_id = company_id if company_id is not None else found
        event_row = AuditEvent(
            account_id=account_id,
            company_id=company_id,
            username=username[:80],
            kind=kind,
            event=event[:40],
            screen=screen[:60],
            method=method,
            path=path[:500],
            record=record[:200],
            status=status,
            ip=ip[:64],
            details=_kept(details or {}),
            correlation_id=(correlation.current() if correlation_id is None else correlation_id)[:128],
            before=None if before is None else _kept(before),
            after=None if after is None else _kept(after),
        )
        if not own_transaction:
            database.current().add(event_row)
            return
        with database.session_scope() as s:
            s.add(event_row)

    def count_since(self, events: Iterable[str], ip: str, since: datetime) -> int:
        """The security events of these kinds from this address since then (the login throttle)."""
        with database.session_scope() as s:
            return int(
                s.scalar(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(
                        AuditEvent.at >= since,
                        AuditEvent.kind == "security",
                        AuditEvent.event.in_(list(events)),
                        AuditEvent.ip == ip[:64],
                    )
                )
                or 0
            )

    # ---------------------------------------------------------------- reading
    @staticmethod
    def _query(f: dict, account_id: int | None) -> Select:
        q = select(AuditEvent).where(owned(account_id))
        start, end = _day(f.get("from")), _day(f.get("to"))
        if start:
            q = q.where(AuditEvent.at >= datetime.combine(start, datetime.min.time(), UTC))
        if end:
            q = q.where(AuditEvent.at < datetime.combine(end + timedelta(days=1), datetime.min.time(), UTC))
        if text(f.get("user")):
            q = q.where(func.lower(AuditEvent.username) == text(f["user"]).lower())
        if text(f.get("kind")) in KINDS:
            q = q.where(AuditEvent.kind == f["kind"])
        if text(f.get("event")):
            q = q.where(AuditEvent.event == text(f["event"]))
        if text(f.get("screen")):
            names = {text(f["screen"])} | {old for old, new in MODULE_NAMES.items() if new == text(f["screen"])}
            q = q.where(AuditEvent.screen.in_(sorted(names)))
        if text(f.get("q")):
            like = f"%{text(f['q']).lower()}%"
            q = q.where(
                or_(
                    func.lower(AuditEvent.record).like(like),
                    func.lower(AuditEvent.path).like(like),
                    func.lower(AuditEvent.username).like(like),
                    func.lower(cast(AuditEvent.details, Text)).like(like),
                )
            )
        return q

    def page(self, f: dict, account_id: int | None) -> Row:
        """The events of the account (newest first) matching the filters, one page (size 50 by default, 500 at
        most)."""
        try:
            size = max(1, min(int(f.get("size") or 50), 500))
            page = max(1, int(f.get("page") or 1))
        except ValueError:
            size, page = 50, 1
        q = self._query(f, account_id)
        with database.session_scope() as s:
            total = s.scalar(select(func.count()).select_from(q.subquery())) or 0
            rows = s.scalars(
                q.order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(size).offset((page - 1) * size)
            )
            items = [view(e) for e in rows]
        return {"total": total, "page": page, "size": size, "items": items}

    def filters(self, account_id: int | None) -> Row:
        """The user names and the events found in the account's log, by kind (the lists of the screen's filters)."""
        mine = owned(account_id)
        with database.session_scope() as s:
            users = sorted(s.scalars(select(AuditEvent.username).where(mine).distinct()), key=str.lower)
            found = s.execute(select(AuditEvent.kind, AuditEvent.event).where(mine).distinct()).all()
        events = {k: sorted({e for kind, e in found if kind == k}) for k in KINDS}
        events["security"] = [e for e in SECURITY_EVENTS if e in events["security"]]
        return {"users": users, "events": events}

    def export(self, f: dict, account_id: int | None, lang: str = "en") -> bytes:
        """The account's events matching the filters as a spreadsheet (.xlsx), newest first, 50 000 at most."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        fr = lang == "fr"
        head = (
            [
                "Date (UTC)",
                "Utilisateur",
                "Type",
                "Événement",
                "Écran",
                "Méthode",
                "Adresse",
                "Fiche",
                "Résultat",
                "IP",
                "Détails",
            ]
            if fr
            else [
                "Date (UTC)",
                "User",
                "Kind",
                "Event",
                "Screen",
                "Method",
                "Path",
                "Record",
                "Status",
                "IP",
                "Details",
            ]
        )
        wb = Workbook()
        ws = wb.active
        ws.title = "Journal d'audit" if fr else "Audit log"
        ws.append(head)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        q = self._query(f, account_id).order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(50000)
        with database.session_scope() as s:
            for e in s.scalars(q):
                ws.append(
                    sheet_row(
                        [
                            e.at.astimezone(UTC).replace(tzinfo=None),
                            e.username,
                            e.kind,
                            e.event,
                            screen_name(e.screen),
                            e.method,
                            e.path,
                            e.record,
                            e.status,
                            e.ip,
                            json.dumps(e.details, ensure_ascii=False) if e.details else "",
                        ]
                    )
                )
        for col, width in zip("ABCDEFGHIJK", (20, 16, 10, 16, 20, 8, 40, 20, 8, 16, 80), strict=True):
            ws.column_dimensions[col].width = width
        ws.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()


def view(e: AuditEvent) -> Row:
    return {
        "id": e.id,
        "at": e.at.astimezone(UTC).isoformat(timespec="seconds"),
        "username": e.username,
        "kind": e.kind,
        "event": e.event,
        "screen": screen_name(e.screen),
        "method": e.method,
        "path": e.path,
        "record": e.record,
        "status": e.status,
        "ip": e.ip,
        "details": e.details or {},
    }


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(text(value)[:10]) if text(value) else None
    except ValueError:
        return None
