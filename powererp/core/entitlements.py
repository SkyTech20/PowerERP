"""What an account may use: its modules (write / read-only), its limits, and the gate of every request
(docs/decisions/0038 section 5).

    entitlements.of_account(account_id)        Entitlement: write modules, read-only modules (until), limits
    entitlements.limit(account_id, "max_branches")   the account's limit, -1 = unlimited
    entitlements.check_limit(account_id, "max_branches")   409 limit_reached when one more is over the limit
    entitlements.usage(account_id)             {limit: {"limit": n | None, "used": n}} (me, My plan)
    entitlements.gate()                        the plan gate of the request (the guard calls it once): the
                                               capability service decides (core/capabilities.py, decision 0040 §7)

Single-tenant mode (ERP_TENANCY=single, the default): every module in write, no limit, the gate lets everything
through (except the platform operator's routes, which stay the operator's).

compute() is the rule itself, a pure function of the subscriptions (unit tests: tests/test_entitlements.py):
- write: the modules of the subscriptions `active` within their period (open-ended when it has no end), or
  `past_due` within billing_grace_days after it;
- read-only (Law 25: the client keeps reading and exporting its own data): the modules of the other subscriptions
  (suspended, cancelled, expired, or past their period) until their end + readonly_days, and every module of the
  account while it is suspended / closing; never a module that is also in write;
- limits: the snapshots of the write subscriptions summed per key (any -1 = unlimited), else the catalog default.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

from flask import g, has_request_context, request
from sqlalchemy import func, select

from powererp import config, database

from . import clock, permissions, platform_settings, tenant
from .errors import AppError
from .modules import LIMITS, MODULE_KEYS, UNLIMITED, combine_limits

WRITE_STATUSES = ("active", "past_due")
SUSPENDED_ACCOUNT = ("suspended", "closing")
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class Subscription:
    """What the rule reads of a subscription (its snapshot and state)."""

    status: str
    modules: tuple[str, ...]
    limits: Mapping[str, int]
    current_period_end: datetime | None = None
    ended_at: datetime | None = None


@dataclass(frozen=True)
class Entitlement:
    write: frozenset[str]
    read_only: Mapping[str, date | None]  # module -> last day it can be read (None: while the account is suspended)
    limits: Mapping[str, int]  # every key of LIMITS; -1 = unlimited
    account_status: str = "active"
    purge_after: date | None = None
    last_ended: datetime | None = field(default=None, compare=False)

    def readable(self, module: str) -> bool:
        return module in self.write or module in self.read_only


def everything() -> Entitlement:
    """Single-tenant mode: every module in write, no limit."""
    return Entitlement(frozenset(MODULE_KEYS), {}, {k: UNLIMITED for k in LIMITS})


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def write_until(sub: Subscription, grace_days: int) -> datetime | None:
    """When the subscription stops giving write access (None = open-ended) for a live one."""
    end = _utc(sub.current_period_end)
    if end is None:
        return None
    return end + timedelta(days=grace_days) if sub.status == "past_due" else end


def compute(
    subs: Iterable[Subscription],
    now: datetime,
    *,
    grace_days: int,
    readonly_days: int,
    account_status: str = "active",
    purge_after: date | None = None,
    purge_days: int | None = None,
) -> Entitlement:
    """The entitlement of an account from its subscriptions (every status) at `now` (see the top)."""
    now = cast(datetime, _utc(now))
    write: set[str] = set()
    write_limits: list[Mapping[str, int]] = []
    ended: list[tuple[datetime, tuple[str, ...]]] = []
    live_modules: set[str] = set()
    for sub in subs:
        if sub.status in WRITE_STATUSES:
            until = write_until(sub, grace_days)
            if until is None or now < until:
                if account_status in SUSPENDED_ACCOUNT:
                    live_modules.update(sub.modules)  # the account is stopped: read only while it stays so
                else:
                    write.update(sub.modules)
                    write_limits.append(sub.limits)
                continue
            ended.append((_utc(sub.ended_at) or until, sub.modules))
            continue
        end = _utc(sub.ended_at) or _utc(sub.current_period_end) or now
        if sub.status == "suspended" and account_status not in SUSPENDED_ACCOUNT and sub.ended_at is None:
            end = now  # suspended without a date: its read-only window starts now
        ended.append((end, sub.modules))
    read_only: dict[str, date | None] = {}
    for module in live_modules - write:
        read_only[module] = None
    for end, modules in ended:
        until = end + timedelta(days=readonly_days)
        if now >= until:
            continue
        day = until.date()
        for module in modules:
            if module in write or (module in read_only and read_only[module] is None):
                continue
            prev = read_only.get(module)
            read_only[module] = day if prev is None or day > prev else prev
    last_ended = max((e for e, _m in ended), default=None)
    if purge_after is None and not write and not live_modules and last_ended is not None and purge_days is not None:
        purge_after = (last_ended + timedelta(days=purge_days)).date()
    return Entitlement(
        write=frozenset(write),
        read_only=read_only,
        limits=combine_limits(write_limits),
        account_status=account_status,
        purge_after=purge_after,
        last_ended=last_ended,
    )


# ---------------------------------------------------------------- the database


def now() -> datetime:
    return clock.utcnow()


def _reader() -> Any:
    try:
        return database.current()
    except RuntimeError:
        return None


def _load(account_id: int) -> Entitlement:
    from powererp.models import Account, AccountSubscription

    def read(s: Any) -> Entitlement:
        account = s.execute(select(Account.status, Account.purge_after).where(Account.id == account_id)).first()
        rows = s.execute(
            select(
                AccountSubscription.status,
                AccountSubscription.modules,
                AccountSubscription.limits,
                AccountSubscription.current_period_end,
                AccountSubscription.ended_at,
            ).where(AccountSubscription.account_id == account_id, AccountSubscription.kind == "legacy")
        ).all()  # the 0038 subscriptions only: the per-company tiers of 0040 are read by the capability service (T4)
        subs = [
            Subscription(r.status, tuple(r.modules or ()), dict(r.limits or {}), r.current_period_end, r.ended_at)
            for r in rows
        ]
        return compute(
            subs,
            now(),
            grace_days=platform_settings.billing_grace_days(),
            readonly_days=platform_settings.readonly_days(),
            purge_days=platform_settings.purge_days(),
            account_status=account.status if account is not None else "closed",
            purge_after=account.purge_after if account is not None else None,
        )

    s = _reader()
    if s is not None:
        return read(s)
    with database.session_scope() as own:
        return read(own)


def of_account(account_id: int) -> Entitlement:
    """The entitlement of an account, once per request (kept in flask.g); everything in single-tenant mode."""
    if not config.is_saas():
        return everything()
    if has_request_context():
        cache: dict[int, Entitlement] = g.setdefault("_erp_entitlements", {})
        if account_id not in cache:
            cache[account_id] = _load(account_id)
        return cache[account_id]
    return _load(account_id)


def forget() -> None:
    """The entitlements of this request are read again (a subscription changed in it)."""
    if has_request_context():
        g.pop("_erp_entitlements", None)


# ---------------------------------------------------------------- limits


def limit(account_id: int, name: str) -> int:
    """The account's limit `name` (a key of core/modules.LIMITS): -1 = unlimited (always in single-tenant mode)."""
    if name not in LIMITS:
        raise KeyError(name)
    return int(of_account(account_id).limits.get(name, LIMITS[name]))


def limit_or_none(account_id: int, name: str) -> int | None:
    """limit() for the services that count and lock themselves (companies, branches, users, Agent Keys): None =
    unlimited, always in single-tenant mode. The container's "limits"."""
    if not config.is_saas():
        return None
    value = limit(account_id, name)
    from . import capabilities

    # the tier of the request's company may raise it (0040: branches unlimited on paid tiers)
    return capabilities.legacy_limit(None if value == UNLIMITED else value, name)


def used(account_id: int, name: str) -> int:
    """What the account uses of a limit: active branches, active companies, active users, live Agent Keys; storage
    is not measured yet (0)."""
    from powererp.models import AgentKey, Branch, Company, User

    if name == "max_storage_mb":
        return 0
    if name == "max_companies":
        q = select(func.count()).select_from(Company).where(Company.account_id == account_id, Company.active.is_(True))
    elif name == "max_branches":
        q = (
            select(func.count())
            .select_from(Branch)
            .join(Company, Company.id == Branch.company_id)
            .where(Company.account_id == account_id, Branch.active.is_(True))
        )
    elif name == "max_users":
        q = (
            select(func.count())
            .select_from(User)
            .where(User.account_id == account_id, User.active.is_(True), User.deleted_at.is_(None))
        )
    elif name == "max_agent_keys":
        q = (
            select(func.count())
            .select_from(AgentKey)
            .where(
                AgentKey.account_id == account_id,
                AgentKey.revoked_at.is_(None),
                (AgentKey.expires_at.is_(None)) | (AgentKey.expires_at > now()),
            )
        )
    else:
        raise KeyError(name)
    s = _reader()
    if s is not None:
        return int(s.scalar(q) or 0)
    with database.session_scope() as own:
        return int(own.scalar(q) or 0)


def usage(account_id: int) -> dict[str, dict[str, int | None]]:
    """{limit: {"limit": n or None (unlimited), "used": n}} for every limit of the catalog."""
    ent = of_account(account_id)
    out: dict[str, dict[str, int | None]] = {}
    for name in LIMITS:
        value = int(ent.limits.get(name, LIMITS[name]))
        out[name] = {"limit": None if value == UNLIMITED else value, "used": used(account_id, name)}
    return out


def check_limit(account_id: int, name: str, adding: int = 1) -> None:
    """Before creating or reactivating `adding` rows counted by the limit `name`: 409 limit_reached (field = the
    limit, detail = {"limit", "used"}) when they would go over it. Locks the account row first (SELECT ... FOR
    UPDATE, in the request's transaction): two creations at once cannot both pass. Nothing in single-tenant mode."""
    from powererp.models import Account

    if not config.is_saas():
        return
    value = limit(account_id, name)
    if value == UNLIMITED:
        return
    database.current().execute(select(Account.id).where(Account.id == account_id).with_for_update())
    count = used(account_id, name)
    if count + adding > value:
        raise AppError("limit_reached", name, status=409, detail=cast(Any, {"limit": value, "used": count}))


# ---------------------------------------------------------------- what the menu shows


def locked_plans(modules: Iterable[str], lang: str = "fr") -> dict[str, list[dict[str, str]]]:
    """{module: [{"code", "name"}]}: the public, active plans with an active price that unlock each module."""
    from powererp.models import Plan, PlanModule, PlanPrice

    wanted = list(modules)
    out: dict[str, list[dict[str, str]]] = {m: [] for m in wanted}
    if not wanted:
        return out
    q = (
        select(PlanModule.module, Plan.code, Plan.name_en, Plan.name_fr)
        .join(Plan, Plan.id == PlanModule.plan_id)
        .where(
            PlanModule.module.in_(wanted),
            Plan.public.is_(True),
            Plan.active.is_(True),
            select(PlanPrice.id).where(PlanPrice.plan_id == Plan.id, PlanPrice.active.is_(True)).exists(),
        )
        .order_by(Plan.sort, Plan.code)
    )
    s = _reader()
    rows = s.execute(q).all() if s is not None else []
    if s is None:
        with database.session_scope() as own:
            rows = own.execute(q).all()
    for r in rows:
        out[r.module].append({"code": r.code, "name": (r.name_en if lang == "en" else r.name_fr) or r.name_fr})
    return out


def me_fields(account_id: int, lang: str = "fr") -> dict[str, Any]:
    """The plan part of GET /api/auth/me (decision 0038 §7): modules (write), readOnly ({module: {"until"}}), locked
    ({module: [plans]}) and limits. {} in single-tenant mode (the screens then show no plan at all)."""
    if not config.is_saas():
        return {}
    ent = of_account(account_id)
    locked = [m for m in MODULE_KEYS if not ent.readable(m)]
    return {
        "modules": [m for m in MODULE_KEYS if m in ent.write],
        "readOnly": {
            m: {"until": until.isoformat() if until else None}
            for m, until in sorted(ent.read_only.items(), key=lambda kv: MODULE_KEYS.index(kv[0]))
        },
        "locked": locked_plans(locked, lang),
        "limits": usage(account_id),
    }


# ---------------------------------------------------------------- the gate


def _forbidden() -> AppError:
    return AppError("forbidden", status=403)


def _caller() -> tuple[dict | None, dict | None]:
    return g.get("_erp_user"), g.get("_erp_agent")


def user_attr(user: Mapping[str, Any], name: str) -> Any:
    """account_id / platform_role of a logged-in user: from its row when the login gave them, else from the table."""
    if name in user:
        return user[name]
    from powererp.models import User

    s = _reader()
    q = select(getattr(User, name)).where(User.id == int(user["id"]))
    if s is not None:
        return s.scalar(q)
    with database.session_scope() as own:
        return own.scalar(q)


def is_operator(user: Mapping[str, Any] | None) -> bool:
    """A platform operator (decision 0038 §3): users.platform_role = 'operator'."""
    return user is not None and user_attr(user, "platform_role") == "operator"


def caller_readable() -> Callable[[str], bool]:
    """Is this screen (a key of permissions.SCREENS) readable (write or read / export mode) by the plans of the
    request's caller: its company's tier or the account's 0038 subscriptions? Everything is in single mode. For a
    route of the account area that shows figures of other screens (the dashboard)."""
    from . import capabilities

    return capabilities.caller_screen_readable()


def check(ent: Entitlement, needed: list[tuple[str, str]]) -> None:
    """Refuse a call that needs these (module, action) pairs (any one is enough) with this entitlement: 403
    module_read_only / account_suspended (a change on a module that can only be read) or module_locked."""
    for module, action in needed:
        if module in ent.write or (action == "view" and module in ent.read_only):
            return
    for module, action in needed:
        if action != "view" and module in ent.read_only:
            if ent.account_status in SUSPENDED_ACCOUNT:
                raise AppError("account_suspended", status=403)
            raise AppError("module_read_only", module, status=403)
    raise AppError("module_locked", needed[0][0], status=403)


def gate(endpoint: str | None = None, method: str | None = None, args: Mapping[str, str] | None = None) -> None:
    """The plan gate of a request, after its caller is known and the permission checked: the feature its endpoint
    needs must be open in the company's tier, or its module in the account's 0038 plans (a change: in write); the
    capability service decides (core/capabilities.enforce, decision 0040 §7). Raises AppError 403 (forbidden,
    feature_unavailable, upgrade_required, module_locked, module_read_only, account_suspended); returns None when
    the call may go on.

    The platform operator's routes: a session of an operator only (both modes). The rest: SaaS mode only."""
    endpoint = request.endpoint if endpoint is None else endpoint
    method = request.method if method is None else method
    args = (request.view_args or {}) if args is None else args
    if endpoint is None:
        return  # no route: 404
    user, agent = _caller()
    platform_route = endpoint in permissions.PLATFORM_ENDPOINTS or (
        config.is_saas() and endpoint in permissions.SAAS_PLATFORM_ENDPOINTS
    )
    if platform_route:
        if agent is not None or not is_operator(user):
            raise _forbidden()
        return
    if not config.is_saas():
        return
    needed = permissions.features_needed(endpoint, method, args)
    if needed is None:
        return  # the account area: open with no plan
    if not needed:
        raise _forbidden()  # unclassified: refused until it gets a rule
    from . import capabilities

    account = int(user_attr(user, "account_id")) if user is not None else tenant.account_id()
    known = tenant.peek()
    capabilities.enforce(needed, account, known.company_id if known is not None else None)
