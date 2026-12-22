"""Agent Keys (docs/decisions/0034): named API keys that act as an administrator.

A key is "perp_ak_" + secrets.token_urlsafe(32). It is shown once, when it is created; only its SHA-256 (hex) is
kept, with its prefix (the first 8 characters after "perp_ak_") for the lists. A request sends it as
"Authorization: Bearer <key>"; admit() decides what the request gets:
- the key is looked up first; an unknown, revoked or expired key: 401 invalid_key (the same answer for the three),
  kept in the audit log as agent_key_failed; once an address has ERP_LOGIN_IP_ATTEMPTS of them within
  ERP_LOGIN_IP_MINUTES (decision 0014), its wrong keys get 429 too_many_attempts, and nothing more is written;
- a valid key over its rate limit (ERP_AGENT_RATE_LIMIT requests per minute, fixed one-minute window kept on the
  key's row, so every process shares it): 429 rate_limited with the seconds to wait;
- else the request acts as the principal "agent:<name>": an administrator with scope "admin" (the default), a service
  caller with the rules of ERP_API_KEY with scope "services" (docs/decisions/0038: SkyAI in SaaS).
A key belongs to an account (docs/decisions/0038): its company (companyId, default the request's) and branch (branchId,
null = the company's main one) are where it works by default; max_agent_keys (the account's limit, SaaS) caps the
active keys: 409 limit_reached.
Every request made with a key is kept in agent_key_activity (never a body; secret-looking query values redacted),
ERP_AGENT_LOG_DAYS days (default 365), then purged.

No Flask here: the routes and the guard (powererp/modules/auth) call these methods.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol
from urllib.parse import parse_qsl, urlencode

from powererp.core import clock
from powererp.core.errors import AppError, NotFound
from powererp.core.values import business_tz, filter_day, text
from powererp.modules.auth.service import limit_reached

KEY_PREFIX = "perp_ak_"
SECRET_LEN = 43  # secrets.token_urlsafe(32): 43 characters
PREFIX_LEN = 8
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,59}")  # "agent:<name>" fits the 80 characters of a user name
RATE_LIMIT = 600  # requests per minute per key (ERP_AGENT_RATE_LIMIT; 0: off)
LOG_DAYS = 365  # days the activity is kept (ERP_AGENT_LOG_DAYS; 0: kept for good)
PURGE_EVERY = 1000  # calls recorded by a process between two purges of the old activity (besides start-up and reads)
LAST_USED_EVERY = timedelta(minutes=1)  # last_used_at / last_used_ip are written at most this often
# A query parameter is a secret when its name contains one of these ("access_token", "client_secret", "apiKey",
# "X-Amz-Signature", "Authorization") ...
SECRET_QUERY = (
    "token",
    "password",
    "passwd",
    "pwd",
    "secret",
    "credential",
    "signature",
    "apikey",
    "api_key",
    "api-key",
    "authorization",
)
# ... or has one of these as a whole word, camelCase split ("key", "access_key", "sig", "cPin"; not "monkey",
# "f_cAuthor", "shipping") ...
SECRET_WORDS = {"key", "auth", "sig", "otp", "pin", "hmac", "jwt"}
# ... or is "code" between separators or alone ("code", "otp_code", "code_verifier"). A code glued to a word is a
# business code of the ERP feeds ("f_cCode", "SupplierCode", "TermCode", "postalCode") and is kept.
CODE_WORD = "code"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
SCOPES = ("admin", "services")
FAILED_EVENT = "agent_key_failed"
Row = dict[str, Any]


def _now() -> datetime:
    return clock.utcnow()


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


def rate_limit() -> int:
    """ERP_AGENT_RATE_LIMIT: requests per minute per key (default 600; 0 turns the limit off)."""
    return _env_int("ERP_AGENT_RATE_LIMIT", RATE_LIMIT)


def log_days() -> int:
    """ERP_AGENT_LOG_DAYS: days the activity of the keys is kept (default 365; 0 keeps it for good)."""
    return _env_int("ERP_AGENT_LOG_DAYS", LOG_DAYS)


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def prefix_of(key: str) -> str:
    return key[len(KEY_PREFIX) : len(KEY_PREFIX) + PREFIX_LEN]


def well_formed(key: str) -> bool:
    return key.startswith(KEY_PREFIX) and len(key) == len(KEY_PREFIX) + SECRET_LEN


def secret_name(name: str) -> bool:
    """A parameter name that looks like a secret: SECRET_QUERY anywhere in it, SECRET_WORDS as a word of it, or
    CODE_WORD as a part between separators (_ - . [ ])."""
    low = name.lower()
    if any(s in low for s in SECRET_QUERY):
        return True
    words = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name)
    if any(w.lower() in SECRET_WORDS for w in words):
        return True
    return CODE_WORD in re.split(r"[_\-.\[\]]+", low)


def redact_query(query: str, limit: int = 1000) -> str:
    """The query string to keep: the values of the parameters whose name looks like a secret become ***."""
    pairs = parse_qsl(query, keep_blank_values=True)
    kept = [(k, "***" if secret_name(k) and v else v) for k, v in pairs]
    return urlencode(kept, safe="*")[:limit]


def status_of(row: Mapping[str, Any], now: datetime) -> str:
    """active, expired or revoked."""
    if row.get("revoked_at"):
        return "revoked"
    if row.get("expires_at") and row["expires_at"] <= now:
        return "expired"
    return "active"


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat(timespec="seconds") if value else None


def view(row: Mapping[str, Any], now: datetime) -> Row:
    """A key as the API returns it: never its hash."""
    expires = row.get("expires_at")
    return {
        "id": row["id"],
        "name": row["name"],
        "prefix": row["prefix"],
        "createdBy": row.get("created_by") or "",
        "createdAt": _iso(row.get("created_at")),
        "expiresAt": _iso(expires),
        # the last day the key works, in the business time zone (what the screen asked for)
        "expiresOn": (expires.astimezone(business_tz()) - timedelta(seconds=1)).date().isoformat() if expires else None,
        "revokedAt": _iso(row.get("revoked_at")),
        "revokedBy": row.get("revoked_by"),
        "lastUsedAt": _iso(row.get("last_used_at")),
        "lastUsedIp": row.get("last_used_ip"),
        "status": status_of(row, now),
        "scope": row.get("scope") or "admin",
        "companyId": row.get("company_id"),
        "branchId": row.get("branch_id"),
    }


def activity_view(row: Mapping[str, Any]) -> Row:
    return {
        "id": row["id"],
        "at": _iso(row["at"]),
        "method": row["method"],
        "path": row["path"],
        "query": row["query"],
        "status": row["status"],
        "ip": row["ip"],
        "durationMs": row["duration_ms"],
        "record": row["record"],
    }


def _id(payload: Mapping[str, Any], field: str) -> int | None:
    """An id of the payload (a positive integer), None when not sent; 422 invalid_value otherwise."""
    value = payload.get(field)
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise AppError("invalid_value", field)
    return value


def _page_args(args: Mapping[str, Any], default: int) -> tuple[int, int]:
    try:
        size = max(1, min(int(args.get("size") or default), 500))
        page = max(1, int(args.get("page") or 1))
    except ValueError:
        size, page = default, 1
    return page, size


class Repository(Protocol):
    def exists(self, name: str) -> bool: ...
    def add(self, row: Row) -> Row: ...
    def place_error(self, company_id: int | None, branch_id: int | None) -> str | None: ...
    def count_active(self, now: datetime) -> int: ...
    def all(self) -> list[Row]: ...
    def get(self, key_id: int) -> Row | None: ...
    def get_for_update(self, key_id: int) -> Row | None: ...
    def revoke(self, key_id: int, by: str, at: datetime) -> Row: ...
    def by_prefix(self, prefix: str) -> list[Row]: ...
    def touch(self, key_id: int, ip: str, now: datetime, window: datetime, every: timedelta) -> int: ...
    def add_activity(self, row: Row) -> None: ...
    def activity(self, key_id: int, filters: Mapping[str, Any], page: int, size: int) -> tuple[int, list[Row]]: ...
    def purge(self, before: datetime) -> int: ...


@dataclass(frozen=True)
class Admission:
    """What admit() decided: agent (the key's id, name, prefix) when the key is valid; error / status / retry_after
    when the request is refused (a valid key over its rate limit has both: its refusal is logged as its activity)."""

    agent: Row | None = None
    error: str = ""
    status: int = 200
    retry_after: int = 0
    scope: str = "admin"  # admin, services (docs/decisions/0038)
    account_id: int | None = None


class AgentKeyService:
    def __init__(
        self,
        repo: Repository,
        audit: Callable[[str, str, Row], None],
        failures: Callable[[str, datetime], int],
        failed: Callable[[str, str], None],
        throttle: Callable[[], tuple[int, int]],
        now: Callable[[], datetime] = _now,
        limit: Callable[[], int | None] | None = None,
    ):
        """audit(event, record, details): a security event of the audit log, in the request's transaction;
        failures(ip, since): the failed attempts of an address (audit log); failed(ip, reason): keeps one;
        throttle(): (attempts, minutes) of the login throttle (decision 0014); limit(): max_agent_keys of the
        request's account (None = unlimited, single tenancy)."""
        self.repo = repo
        self.audit = audit
        self.failures = failures
        self.failed = failed
        self.throttle = throttle
        self.now = now
        self.limit = limit or (lambda: None)
        self._recorded = 0  # calls recorded by this process: every PURGE_EVERY, the old activity is purged

    # ---------------------------------------------------------------- management (a logged-in administrator)
    def list(self, args: Mapping[str, Any]) -> Row:
        """The keys, newest first: q (name or prefix), status (active, expired, revoked), page, size (25)."""
        now = self.now()
        rows = [view(r, now) for r in self.repo.all()]
        q = text(args.get("q")).lower()
        if q:
            rows = [r for r in rows if q in r["name"].lower() or q in r["prefix"].lower()]
        if text(args.get("status")):
            rows = [r for r in rows if r["status"] == text(args.get("status"))]
        page, size = _page_args(args, 25)
        start = (page - 1) * size
        return {"total": len(rows), "page": page, "size": size, "items": rows[start : start + size]}

    def create(self, payload: Mapping[str, Any], by: str) -> Row:
        """A new key {name, expiresAt?: YYYY-MM-DD the last day it works, scope?: admin | services, companyId?,
        branchId?}: the key itself is in the answer only. 422 invalid_choice/scope, unknown_ref/companyId|branchId
        (not of the account / of that company); 409 duplicate/name, limit_reached/max_agent_keys."""
        name = text(payload.get("name"))
        if not name:
            raise AppError("required", "name")
        if not NAME.fullmatch(name):
            raise AppError("invalid_value", "name")
        scope = text(payload.get("scope")) or "admin"
        if scope not in SCOPES:
            raise AppError("invalid_choice", "scope")
        company_id, branch_id = _id(payload, "companyId"), _id(payload, "branchId")
        wrong = self.repo.place_error(company_id, branch_id) if company_id or branch_id else None
        if wrong:
            raise AppError("unknown_ref", wrong)
        if self.repo.exists(name):
            raise AppError("duplicate", "name", status=409)
        expires_at = self._expiry(payload.get("expiresAt"))
        limit = self.limit()
        if limit is not None and limit >= 0:
            used = self.repo.count_active(self.now())
            if used >= limit:
                raise limit_reached("max_agent_keys", limit, used)
        key = new_key()
        row = self.repo.add(
            {
                "scope": scope,
                "company_id": company_id,
                "branch_id": branch_id,
                "name": name,
                "prefix": prefix_of(key),
                "key_hash": key_hash(key),
                "created_by": by,
                "created_at": self.now(),
                "expires_at": expires_at,
            }
        )
        out = view(row, self.now())
        self.audit(
            "agent_key_created",
            str(row["id"]),
            {
                "name": name,
                "prefix": row["prefix"],
                "expiresOn": out["expiresOn"],
                **({"scope": scope} if scope != "admin" else {}),
            },
        )
        return {**out, "key": key}

    def _expiry(self, value: Any) -> datetime | None:
        """The end of that day (business time zone); empty: never. A day before today: 422 invalid_date."""
        day = filter_day(value, "expiresAt")
        if not day:
            return None
        last = date.fromisoformat(day)
        if last < self.now().astimezone(business_tz()).date():
            raise AppError("invalid_date", "expiresAt")
        return datetime.combine(last + timedelta(days=1), time.min, business_tz()).astimezone(UTC)

    def revoke(self, key_id: int, by: str) -> Row:
        row = self.repo.get_for_update(key_id)
        if row is None:
            raise NotFound()
        if row.get("revoked_at"):
            raise AppError("already_revoked", status=409)
        row = self.repo.revoke(key_id, by, self.now())
        self.audit("agent_key_revoked", str(key_id), {"name": row["name"], "prefix": row["prefix"]})
        return view(row, self.now())

    def activity(self, key_id: int, args: Mapping[str, Any]) -> Row:
        """The calls of a key (and the key: "key"), newest first: from / to (YYYY-MM-DD, UTC days as the audit log), method, status
        (a number, or 2xx / 3xx / 4xx / 5xx), path (contains), page, size (50). Purges the old rows first."""
        key = self.repo.get(key_id)
        if key is None:
            raise NotFound()
        self.purge()
        f: Row = {"from": filter_day(args.get("from"), "from"), "to": filter_day(args.get("to"), "to")}
        method = text(args.get("method")).upper()
        if method:
            if method not in METHODS:
                raise AppError("invalid_choice", "method")
            f["method"] = method
        status = text(args.get("status")).lower()
        if status:
            if re.fullmatch(r"[1-5]xx", status):
                f["status_from"] = int(status[0]) * 100
                f["status_to"] = f["status_from"] + 99
            elif re.fullmatch(r"\d{3}", status):
                f["status_from"] = f["status_to"] = int(status)
            else:
                raise AppError("invalid_value", "status")
        if text(args.get("path")):
            f["path"] = text(args.get("path"))
        page, size = _page_args(args, 50)
        total, rows = self.repo.activity(key_id, f, page, size)
        out = {"total": total, "page": page, "size": size, "items": [activity_view(r) for r in rows]}
        return {**out, "key": view(key, self.now())}

    # ---------------------------------------------------------------- a request with a key
    def admit(self, token: str, ip: str) -> Admission:
        """The guard's decision for "Authorization: Bearer <token>" (see the top of this file). The key is looked up
        first: a valid key goes to its rate limit only (an agent behind a shared address is never blocked by someone
        else's failures). Only a wrong key meets the throttle of the address: once the address is over the limit it
        answers 429 without writing anything (a flood of wrong keys does not flood the audit log)."""
        now = self.now()
        key = self.find(token, now)
        if key is None:
            attempts, minutes = self.throttle()
            # an unknown address (no remote_addr) is not throttled, as the login (one shared budget would block all)
            if attempts and ip and self.failures(ip, now - timedelta(minutes=minutes)) >= attempts:
                return Admission(error="too_many_attempts", status=429)
            self.failed(ip, "invalid_key")
            return Admission(error="invalid_key", status=401)
        window = now.replace(second=0, microsecond=0)
        count = self.repo.touch(key["id"], ip, now, window, LAST_USED_EVERY)
        agent = {"id": key["id"], "name": key["name"], "prefix": key["prefix"]}
        scope, account_id = str(key.get("scope") or "admin"), key.get("account_id")
        limit = rate_limit()
        if limit and count > limit:
            wait = max(1, int((window + timedelta(minutes=1) - now).total_seconds() + 0.999))
            return Admission(
                agent=agent, error="rate_limited", status=429, retry_after=wait, scope=scope, account_id=account_id
            )
        return Admission(agent=agent, scope=scope, account_id=account_id)

    def find(self, token: str, now: datetime) -> Row | None:
        """The active key whose hash is the token's, else None (unknown, revoked or expired alike)."""
        if not well_formed(token):
            return None
        digest = key_hash(token)
        for row in self.repo.by_prefix(prefix_of(token)):
            if hmac.compare_digest(row["key_hash"], digest):
                return row if status_of(row, now) == "active" else None
        return None

    def record(self, agent: Mapping[str, Any], call: Row) -> None:
        """Keeps one call of a key: method, path, query (redacted here), status, ip, duration_ms, record."""
        self.repo.add_activity(
            {
                "key_id": agent["id"],
                "at": call.get("at") or self.now(),
                "method": text(call.get("method"))[:10],
                "path": text(call.get("path"))[:500],
                "query": redact_query(text(call.get("query"))),
                "status": int(call.get("status") or 0),
                "ip": text(call.get("ip"))[:64],
                "duration_ms": max(0, int(call.get("duration_ms") or 0)),
                "record": text(call.get("record"))[:200],
            }
        )
        # Not locked: two threads may skip or repeat a purge. Harmless, the purge is idempotent and also runs at
        # start-up and on every read of the activity.
        self._recorded += 1
        if self._recorded % PURGE_EVERY == 0:
            self.purge()  # a server that runs for months without a restart nor a read of the activity

    def purge(self) -> int:
        """Deletes the activity older than ERP_AGENT_LOG_DAYS days (none when it is 0)."""
        days = log_days()
        return self.repo.purge(self.now() - timedelta(days=days)) if days else 0
