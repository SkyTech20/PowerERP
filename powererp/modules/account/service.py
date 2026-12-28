"""The account data (docs/decisions/0038 §5 and 0040 §8): the export of a company (Law 25 portability), the closing of
the account and the purge.

Exports: POST /api/account/exports queues one (one queued per account, held by the database too: 429
too_many_attempts); the job "account.exports" builds it under the company (one .xlsx per table holding the company's
rows, cells through core.spreadsheet, plus data.json of the same and account.json), zipped in ERP_EXPORT_DIR
(instance/exports by default), kept 7 days (then the file goes; the download answers 410 expired).

Closing (docs/decisions/0051): POST /api/account/close {confirm: "<account name>", password}: the owner of the account
only, with its password: the account becomes "closing" (writes refused but the account area's) with purge_after =
CLOSING_DAYS from today, the administrators are mailed; the job "account.purge" purges it that day. Until then the owner
(POST /api/v1/account/close/cancel) or the platform operator (POST /api/platform/accounts/<id>/cancel-closing) cancels:
the account gets back the status it had (accounts.closing_from) and the administrators are mailed.

Purge (job "account.purge", daily), each account checked again on its locked row: (a) the accounts closing whose
purge_after has come; (b) the accounts without any
member login for inactive_purge_days (platform setting, 365), the owner mailed inactive_purge_notice_days before
([30, 7]); any login stops the clock. Never purged for inactivity without the last notice (7 days) mailed at least
that many days before: when it was not (the setting lowered, the job stopped, no mail could go) it is sent first and
the purge waits. Not purged for inactivity: the platform's own account (an operator's) and an
account with a paid live tier. The purge deletes the business rows of the account's companies and its account rows
(keys, tokens, audit, mail settings, exports...), anonymizes its users and keeps the account, its companies' names, the
billing records and the policy acceptances (KEPT_TABLES); then the account is closed. Single-client deployments
(ERP_TENANCY=single) never purge.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import secrets
import zipfile
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from powererp import config
from powererp.core import clock, entitlements, platform_settings, spreadsheet
from powererp.core.errors import AppError, NotFound
from powererp.core.mail import MailService

from .repository import AccountRepository

logger = logging.getLogger(__name__)

Row = dict[str, Any]
ROOT = Path(__file__).resolve().parents[3]
EXPORT_DAYS = 7
CLOSING_DAYS = 30  # between the request to close an account and its purge (docs/decisions/0051)
SHEET_ROWS = 1_000_000  # an .xlsx sheet holds 1,048,576 lines


def export_dir() -> Path:
    """ERP_EXPORT_DIR, else instance/exports in the ERP folder (not served, not in git)."""
    return Path(os.environ.get("ERP_EXPORT_DIR") or ROOT / "instance" / "exports")


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def plain(value: Any) -> Any:
    """A value of a row as JSON / a cell can hold it: numbers and texts as they are, instants and dates as ISO text,
    Decimal as text (no rounding), bytes as base64, lists and objects as JSON text (cells) or kept (JSON)."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return base64.b64encode(bytes(value)).decode("ascii")
    return value


def _cell(value: Any) -> Any:
    v = plain(value)
    if isinstance(v, dict | list):
        v = json.dumps(v, ensure_ascii=False, default=str)
    return spreadsheet.cell(v)


def build_zip(tables: list[tuple[str, list[str], list[Row]]], account: Row) -> bytes:
    """The export file: <table>.xlsx for every table with rows, data.json ({table: [rows]}) and account.json."""
    out = io.BytesIO()
    data: dict[str, list[Row]] = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, columns, rows in tables:
            if not rows:
                continue
            data[name] = [{k: plain(v) for k, v in r.items()} for r in rows]
            wb = Workbook(write_only=True)
            ws = wb.create_sheet(name[:31])
            ws.append(columns)
            for r in rows[:SHEET_ROWS]:
                ws.append([_cell(r.get(c)) for c in columns])
            buf = io.BytesIO()
            wb.save(buf)
            z.writestr(f"{name}.xlsx", buf.getvalue())
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=1, default=str))
        z.writestr("account.json", json.dumps(account, ensure_ascii=False, indent=1, default=plain))
    return out.getvalue()


def _export_view(r: Row, now: datetime) -> Row:
    expired = r["status"] == "ready" and r["expires_at"] is not None and r["expires_at"] <= now
    return {
        "id": r["id"],
        "companyId": r["company_id"],
        "status": "expired" if expired else r["status"],
        "size": r["size"],
        "requestedBy": r["requested_by"],
        "createdAt": _iso(r["created_at"]),
        "expiresAt": _iso(r["expires_at"]),
    }


Work = Callable[[], AbstractContextManager[Any]]


class ExportService:
    def __init__(
        self, repo: AccountRepository, audit: Callable[..., None] | None = None, work: Work = nullcontext
    ) -> None:
        """audit(event, username, account_id=None, **details): a security event (account_exported); work(): one
        transaction of the job (database.unit_of_work: one per export)."""
        self.repo = repo
        self.audit = audit or (lambda *a, **k: None)
        self.work = work

    @staticmethod
    def now() -> datetime:
        return clock.utcnow().replace(microsecond=0)

    def create(self, account_id: int, current_company: int, payload: Row, by: str) -> Row:
        """POST /api/account/exports {companyId?} (the current company when left out) -> {id, status: queued}. 422
        invalid_value / unknown_ref companyId; 429 too_many_attempts (one export running per account)."""
        raw = payload.get("companyId", current_company)
        if raw is None:
            raw = current_company
        if not isinstance(raw, int) or isinstance(raw, bool):
            raise AppError("invalid_value", "companyId")
        if raw not in self.repo.company_ids(account_id):
            raise AppError("unknown_ref", "companyId")
        if self.repo.queued_export(account_id):
            raise AppError("too_many_attempts", status=429)
        export_id = self.repo.add_export(account_id, raw, by, self.now())
        return {"id": export_id, "status": "queued"}

    def list(self, account_id: int) -> list[Row]:
        now = self.now()
        return [_export_view(r, now) for r in self.repo.exports(account_id)]

    def file(self, account_id: int, export_id: int, by: str) -> Path:
        """GET /api/account/exports/<id>/file: the zip. 404 another account's, not ready or failed; 410 expired."""
        r = self.repo.export(account_id, export_id)
        if r is None or r["status"] != "ready":
            raise NotFound()
        if r["expires_at"] is not None and r["expires_at"] <= self.now():
            raise AppError("expired", status=410)
        path = Path(r["file_path"])
        if not r["file_path"] or not path.is_file():
            raise AppError("expired", status=410)
        self.audit("account_exported", by, account_id=account_id, export=export_id, company=r["company_id"])
        return path

    # ---------------------------------------------------------------- the job
    def run_queued(self) -> int:
        """Build every queued export (the job "account.exports"); the expired files are removed. Returns the exports
        built."""
        from powererp.core import tenant

        built = 0
        with self.work():
            queued = self.repo.queued_exports()
        for r in queued:
            try:
                with self.work(), tenant.use(r["company_id"]):
                    tables = list(self.repo.company_rows(r["company_id"]))
                    content = build_zip(tables, self.repo.account_rows(r["account_id"], r["company_id"]))
                    folder = export_dir()
                    folder.mkdir(parents=True, exist_ok=True)
                    name = f"export-{r['account_id']}-{r['company_id']}-{r['id']}-{secrets.token_hex(8)}.zip"
                    path = folder / name
                    path.write_bytes(content)
                    self.repo.finish_export(
                        r["id"],
                        {
                            "status": "ready",
                            "file_path": str(path),
                            "size": len(content),
                            "expires_at": self.now() + timedelta(days=EXPORT_DAYS),
                        },
                    )
                built += 1
            except Exception:
                logger.exception("PowerERP: the export %s failed", r["id"])
                with self.work():
                    self.repo.finish_export(r["id"], {"status": "failed"})
        with self.work():
            for r in self.repo.expired_files(self.now()):
                Path(r["file_path"]).unlink(missing_ok=True)
                self.repo.finish_export(r["id"], {"file_path": ""})
        return built


class ClosureService:
    def __init__(
        self,
        repo: AccountRepository,
        mailer: MailService | None = None,
        links: Callable[[], str] | None = None,
        audit: Callable[..., None] | None = None,
        work: Work = nullcontext,
        owner: Callable[[int], int | None] | None = None,
        check_password: Callable[[Row, str], None] | None = None,
    ) -> None:
        """work(): one transaction of the purge job (database.unit_of_work: one per account). owner(account_id): the
        user id of the account's owner. check_password(user, password): raises when it is not the user's (counted and
        throttled like a sign-in). Without them nobody closes."""
        self.repo = repo
        self.mailer = mailer
        self.links = links
        self.audit = audit or (lambda *a, **k: None)
        self.work = work
        self.owner = owner or (lambda account_id: None)
        self.check_password = check_password

    @staticmethod
    def now() -> datetime:
        return clock.utcnow().replace(microsecond=0)

    def _owner_only(self, account_id: int, user: Row | None) -> Row:
        if user is None or int(user["id"]) != self.owner(account_id):
            raise AppError("forbidden", "owner", status=403)
        return user

    def close(self, account_id: int, payload: Row, user: Row | None) -> Row:
        """POST /api/account/close {confirm: "<account name>", password} -> {status: closing, purgeOn}. SaaS only (404
        on a single-client server). 403 forbidden/owner (`user` is not the account's owner); 422 invalid_value/confirm
        (not the account's name, case and spaces aside), required/password, bad_password/password (then 423 locked,
        429 too_many_attempts, as at the sign-in); 409 invalid_status (closing or closed already; detail: the status),
        platform_account (a platform operator is in it: its purge would remove who runs the service). The administrators are mailed (a mail that cannot go never stops the closing: Law 25).
        """
        if not config.is_saas():
            raise NotFound()
        owner = self._owner_only(account_id, user)
        seen = self.repo.account(account_id)
        if seen is None:
            raise NotFound()
        confirm = payload.get("confirm")
        if (
            not isinstance(confirm, str)
            or " ".join(confirm.split()).casefold() != " ".join(seen.name.split()).casefold()
        ):
            raise AppError("invalid_value", "confirm")
        password = payload.get("password")
        if not isinstance(password, str) or not password:
            raise AppError("required", "password")
        if self.check_password is None:
            raise AppError("forbidden", "owner", status=403)
        self.check_password(owner, password)
        a = self.repo.account(account_id, lock=True)
        assert a is not None  # an account row is never deleted
        self._owner_only(account_id, user)  # on the locked account: an owner transfer at the same time ran first
        if a.status in ("closing", "closed"):
            raise AppError("invalid_status", status=409, detail=a.status)
        if self.repo.has_operator(account_id):
            raise AppError("platform_account", status=409)
        by = str(owner["username"])
        purge_on = clock.today() + timedelta(days=CLOSING_DAYS)
        self.repo.close(a, purge_on)
        self.audit("account_close_requested", by, account_id=account_id, purgeOn=purge_on.isoformat())
        self._mail(account_id, "account_closing", "account_closing", {"account": a.name, "by": by, "date": purge_on})
        entitlements.forget()
        return {"status": "closing", "purgeOn": purge_on.isoformat()}

    def cancel(self, account_id: int, user: Row | None) -> Row:
        """POST /api/v1/account/close/cancel: the owner keeps the account -> {status} (the one it had before). 404 on a
        single-client server; 403 forbidden/owner; 409 invalid_status (not closing; detail: the status)."""
        if not config.is_saas():
            raise NotFound()
        self._owner_only(account_id, user)
        return self._cancel(account_id, str((user or {})["username"]), lambda: self._owner_only(account_id, user))

    def cancel_by_operator(self, account_id: int, by: str) -> Row:
        """POST /api/platform/accounts/<id>/cancel-closing. 404 not_found; 409 invalid_status (detail: the status)."""
        return self._cancel(account_id, by, shown="PowerERP")

    def _cancel(self, account_id: int, by: str, check: Callable[[], Any] | None = None, shown: str = "") -> Row:
        a = self.repo.account(account_id, lock=True)
        if a is None:
            raise NotFound()
        if check is not None:
            check()
        if a.status != "closing":
            raise AppError("invalid_status", status=409, detail=a.status)
        was = a.purge_after
        self.repo.cancel_closing(a)
        self.audit("account_close_cancelled", by, account_id=account_id, purgeOn=_iso(was))
        self._mail(
            account_id,
            "account_closing_cancelled",
            "account_closing_cancelled",
            {"account": a.name, "by": shown or by, "date": clock.today()},
        )
        entitlements.forget()
        return {"status": a.status}

    def _mail(self, account_id: int, kind: str, template: str, values: Row) -> int:
        if self.mailer is None:
            return 0
        sent = 0
        for admin in self.repo.admins(account_id):
            try:
                out = self.mailer.prepare(
                    kind, admin["email"], template, admin["lang"], {**values}, account_id=account_id
                )
            except AppError as e:  # no sender: logged, the closing / notice goes on
                logger.warning("PowerERP mail: %s of account %s not sent (%s)", kind, account_id, e.code)
                return sent
            self.mailer.send(out)
            sent += 1
        return sent

    # ---------------------------------------------------------------- the purge job
    def run_purge(self) -> dict[str, list[int]]:
        """The job "account.purge": {"purged": [account ids], "noticed": [account ids]}. Nothing in single mode."""
        out: dict[str, list[int]] = {"purged": [], "noticed": []}
        if not config.is_saas():
            return out
        now = self.now()
        today = now.date()
        with self.work():
            due = self.repo.closing_due(clock.today())
            days = platform_settings.inactive_purge_days()
            notices = platform_settings.inactive_purge_notice_days()
            watched = self.repo.inactivity()
        for account_id in due:
            if self._purge(account_id, now, "closing"):
                out["purged"].append(account_id)
        last_notice = min(notices)
        for a in watched:
            last: datetime = a["last"]
            deadline = (last + timedelta(days=days)).date()
            left = (deadline - today).days
            if left <= 0:
                # never without the last notice, and never before the date it announced (decision 0040 §8): the
                # setting lowered or the job stopped during the notice window push the purge back
                with self.work():
                    announced = self.repo.notice_sent(a["id"], last_notice, last)
                    if announced is None:
                        if self._notice(a, last_notice, today):
                            out["noticed"].append(a["id"])
                        continue
                if today < announced:
                    continue
                if self._purge(a["id"], now, "inactive", last):
                    out["purged"].append(a["id"])
                continue
            if not any(left <= d for d in notices):
                continue
            notice = min(d for d in notices if left <= d)
            with self.work():
                if self.repo.notice_sent(a["id"], notice, last) is not None:
                    continue
                if not self._notice(a, notice, today, deadline):
                    continue
            out["noticed"].append(a["id"])
        return out

    def _notice(self, a: Row, notice: int, today: date, deadline: date | None = None) -> bool:
        """Mail the purge notice to the account's administrators; the date announced is the inactivity deadline, but
        never less than `notice` days away. Recorded (audit purge_notice, with that date) only when one went: a notice
        not sent is tried again on the next run, and the purge waits for it."""
        earliest = today + timedelta(days=notice)
        deadline = earliest if deadline is None or deadline < earliest else deadline
        link = ""
        if self.links is not None:
            try:
                link = self.links()
            except AppError:
                link = ""
        sent = self._mail(
            a["id"],
            "purge_notice",
            "inactive_notice",
            {"account": a["name"], "date": deadline.isoformat(), "days": notice, "link": link},
        )
        if not sent:
            logger.warning("PowerERP: the purge notice of account %s was not sent; the purge waits", a["id"])
            return False
        self.audit("purge_notice", "system", account_id=a["id"], days=notice, deadline=deadline.isoformat())
        return True

    def _purge(self, account_id: int, now: datetime, reason: str, inactive_since: datetime | None = None) -> bool:
        """Purge one account, in its own transaction; False when the locked row says it is not due any more (the
        closing cancelled, its date moved, a member back since the list was read)."""
        with self.work():
            a = self.repo.account(account_id, lock=True)
            if a is None:
                return False
            if reason == "closing":
                still_due = a.status == "closing" and a.purge_after is not None and a.purge_after <= clock.today()
            else:
                still_due = any(w["last"] == inactive_since for w in self.repo.inactivity(account_id))
            if not still_due:
                logger.warning("PowerERP: account %s not purged (%s): no longer due", account_id, reason)
                return False
            files = [r["file_path"] for r in self.repo.exports(account_id) if r["file_path"]]
            counts = self.repo.purge(account_id, now)
            self.audit("account_purged", "system", account=account_id, reason=reason, rows=sum(counts.values()))
        for f in files:
            if f:
                Path(f).unlink(missing_ok=True)
        logger.warning("PowerERP: account %s purged (%s): %s rows", account_id, reason, sum(counts.values()))
        return True


__all__ = ["CLOSING_DAYS", "EXPORT_DAYS", "ClosureService", "ExportService", "build_zip", "export_dir", "plain"]
