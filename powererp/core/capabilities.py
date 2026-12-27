"""The capability service (docs/decisions/0040 §7): the ONE decision function of what a company may do. The request
gate (powererp/core/entitlements.gate, called by the guard), the services (limits, meters), exports, background jobs
(again at execution, QA-38), the menu (GET /api/account/capabilities) and the Maestro integration all ask it; nothing
else reads subscriptions or plan_features to decide.

    capabilities.check(company_id, "sales.orders", "create")    raises AppError (see ANSWERS), else returns None
    capabilities.allows(company_id, "sales.orders", "create")   the same as a bool (jobs: recheck at execution)
    capabilities.check_limit(company_id, "warehouses", adding=1)  409 limit_reached (locks the company row first)
    capabilities.allowance(company_id, "quotes")                the plan's allowance of a meter (None = unlimited)
    capabilities.of_company(company_id)                         Capabilities: the tier, its values, the read window
    capabilities.register_meter(meter)                          the meters of task T5 (protocol QuotaMeter below)
    capabilities.register_counter("contacts", fn)               how a limit counts what is used (fn(company_id) -> n)
    @capabilities.gated("crm.basic")                            an outbox handler that runs only while allowed

Order of the checks and their answers (0040 §7; identity, company scope and role are the guard's, before the gate):

| step              | failure                                         | answer                                      |
|-------------------|-------------------------------------------------|---------------------------------------------|
| feature released  | unreleased feature or module, internal (06)     | 403 feature_unavailable, field = feature     |
| account           | suspended / closing (a change)                  | 403 account_suspended                        |
| subscription      | feature not in the tier                         | 403 upgrade_required, field = feature,       |
|                   |                                                 |     detail.plans = the cheapest tier with it |
| subscription      | read / export mode (a change)                   | 403 module_read_only, field = feature,       |
|                   |                                                 |     detail.reason = trial_expired /          |
|                   |                                                 |     payment_failed / downgraded / plan_ended |
| quota             | meter exhausted                                 | 409 quota_exhausted, field = meter,          |
|                   |                                                 |     detail = {meter, limit, used, resetsAt}  |
| limit             | seats, warehouses, contacts, companies...       | 409 limit_reached, field = the limit,        |
|                   |                                                 |     detail = {limit, used}                   |

The tier of a company: its live `account_subscriptions` row of kind tier / trial (trialing, active, past_due: write;
unpaid: read / export mode, reason payment_failed). Its features: the `features` snapshot of the row when set
({feature_key: value}), else the plan_features of its plan_version_id, else of the published version of its plan.
Items (subscription_items seat / warehouse) add to limit.seats / limit.warehouses. The features of the last tier /
trial that ended within `readonly_days` and that the live tier lacks are read / export mode (trial -> trial_expired,
cancelled -> plan_ended, else downgraded).

The 0038 subscriptions (kind legacy, per account) keep working: the gate allows a call when the company's tier
opens its feature OR a legacy subscription opens its legacy module (powererp/core/permissions.features_needed gives
both). A company with no live tier (none should exist after migration 0052; the tests' second account) answers as
0038 did: module_locked / module_read_only with the module as field. An unreleased feature is never usable, whatever
a legacy subscription says.

ERP_TENANCY=single: check / allows / check_limit let everything through, no subscription is read, no meter runs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import wraps
from typing import Any, Protocol, TypeVar, cast

from flask import g, has_request_context
from sqlalchemy import and_, func, or_, select

from powererp import config, database

from . import clock, permissions, platform_settings, tenant
from .errors import AppError

logger = logging.getLogger(__name__)

# what a feature is to a company (GET /api/account/capabilities "features")
WRITE, READ, UPGRADE, UNAVAILABLE, FORBIDDEN = "write", "read", "upgrade", "unavailable", "forbidden"
ORDER = {UNAVAILABLE: 0, FORBIDDEN: 0, UPGRADE: 1, READ: 2, WRITE: 3}
READ_ACTIONS = frozenset({"view", "read", "export"})
LIVE_STATUSES = ("trialing", "active", "past_due", "unpaid")
ENDED_STATUSES = ("expired", "cancelled", "suspended")
SUSPENDED_ACCOUNT = ("suspended", "closing")
READ_REASONS = ("trial_expired", "payment_failed", "downgraded", "plan_ended")
USABLE_STATUSES = ("released", "beta")
LEGACY_PREFIX = "legacy."
# the limits of a tier (feature limit.<name>) and the subscription items that add to them
LIMITS = ("seats", "warehouses", "branches", "companies", "contacts", "agent_keys", "ai_agents")
ITEM_LIMITS = {"seat": "seats", "warehouse": "warehouses"}
# the meters (0040 §6): the quota feature of each
METERS: Mapping[str, str] = {
    "quotes": "quota.quotes_month",
    "invoices": "quota.invoices_month",
    "ai_runs": "quota.ai_runs_month",
}
TRIAL_RUNS = "trial.ai_runs_total"  # replaces quota.ai_runs_month during the trial
WARNING_SHARE = 0.8  # the 80% warning (0040 §6)
# the 0038 limits the services still ask (entitlements.limit_or_none) and the v2 limit that may raise them
LEGACY_LIMITS: Mapping[str, str] = {
    "max_branches": "branches",
    "max_companies": "companies",
    "max_agent_keys": "agent_keys",
}
# the 0038 limit of each v2 limit, for an account on a live legacy plan (Legacy below); a v2 limit not listed here
# had no 0038 limit: unlimited under a legacy plan, except the Maestro agents, which no legacy plan opens
LEGACY_OF_LIMIT: Mapping[str, str] = {
    "seats": "max_users",
    "branches": "max_branches",
    "companies": "max_companies",
    "agent_keys": "max_agent_keys",
}
V2_ONLY_LIMITS = frozenset({"ai_agents"})
# the 0038 module of the documents each meter counts: a live legacy plan opening it has no quota (0038 had none)
METER_LEGACY_MODULES: Mapping[str, str] = {"quotes": "quotes", "invoices": "sales"}


# ---------------------------------------------------------------- the interfaces of the meters (task T5)


@dataclass(frozen=True)
class MeterState:
    """What the meter of a company holds for the current period (included buckets, then the packs)."""

    used: int
    reserved: int
    resets_at: datetime | None
    packs: tuple[Mapping[str, Any], ...] = ()  # [{"allowance", "used", "expiresAt"}] of the pack buckets
    extra: int = 0  # the runs left in packs (added to the remaining)


class QuotaMeter(Protocol):
    """The meters of 0040 §6, implemented by task T5 and registered with register_meter(). The capability service
    decides WHETHER a feature is in the plan and its allowance; the meter counts.

    state(company_id, meter, allowance): the current period of the company's meter ("quotes", "invoices",
        "ai_runs"); `allowance` is the plan's (None = unlimited, 0 = not included). None: nothing metered yet.
    ensure_available(company_id, meter, allowance, quantity): the pre-check of check(..., "consume"); raises
        quota_exhausted() when `quantity` more cannot be used now. The atomic consumption stays in the meter's own
        conditional UPDATE inside the business transaction (0040 §6); it raises quota_exhausted() too.
    """

    def state(self, company_id: int, meter: str, allowance: int | None) -> MeterState | None: ...

    def ensure_available(self, company_id: int, meter: str, allowance: int, quantity: int = 1) -> None: ...


Counter = Callable[[int], int]  # company_id -> what the company uses of a limit

_meter: QuotaMeter | None = None
_counters: dict[str, Counter] = {}


def register_meter(meter: QuotaMeter | None) -> None:
    """The meters of task T5 (None: none, the tests)."""
    global _meter
    _meter = meter


def register_counter(name: str, counter: Counter) -> None:
    """How the limit `name` (a key of LIMITS) counts what a company uses; replaces the default one."""
    if name not in LIMITS:
        raise KeyError(name)
    _counters[name] = counter


def quota_exhausted(meter: str, limit: int, used: int, resets_at: datetime | None) -> AppError:
    """409 quota_exhausted, field = the meter, detail = {meter, limit, used, resetsAt} (0040 §7)."""
    detail = {"meter": meter, "limit": limit, "used": used, "resetsAt": _iso(resets_at)}
    return AppError("quota_exhausted", meter, status=409, detail=cast(Any, detail))


# ---------------------------------------------------------------- the registry and the tier


@dataclass(frozen=True)
class FeatureDef:
    key: str
    module_id: str | None
    kind: str  # access, limit, quota
    meter: str | None
    release_status: str
    code: str = ""
    name_en: str = ""
    name_fr: str = ""


@dataclass(frozen=True)
class ModuleDef:
    id: str
    release_status: str
    internal: bool
    category: str | None = None


@dataclass(frozen=True)
class Offer:
    """A tier a company can move to by itself: public, active, self-service, with a published version."""

    code: str
    rank: int
    name_en: str
    name_fr: str
    features: frozenset[str]
    trial: bool = False  # a trial of it can be started (trial_eligible)


@dataclass(frozen=True)
class Registry:
    features: Mapping[str, FeatureDef]
    modules: Mapping[str, ModuleDef]
    offers: tuple[Offer, ...] = ()  # by rank

    def usable(self, key: str) -> bool:
        """Released (or beta), and so is its module; never an internal module (06) nor an unknown key."""
        f = self.features.get(key)
        if f is None or f.release_status not in USABLE_STATUSES:
            return False
        m = self.modules.get(f.module_id or "")
        return m is None or (m.release_status in USABLE_STATUSES and not m.internal)

    def plans_for(self, key: str, above: int = -1) -> list[str]:
        """The cheapest self-service tier above rank `above` whose published version holds the feature ([] none)."""
        for offer in self.offers:
            if offer.rank > above and key in offer.features:
                return [offer.code]
        return []

    def name_of(self, code: str, lang: str = "fr") -> str:
        for offer in self.offers:
            if offer.code == code:
                return offer.name_en if lang == "en" else offer.name_fr
        return code

    def access_keys(self) -> list[str]:
        return [k for k, f in self.features.items() if f.kind == "access" and not k.startswith(LEGACY_PREFIX)]


@dataclass(frozen=True)
class Tier:
    """The live tier / trial subscription of a company."""

    subscription_id: int
    plan_id: int
    plan_code: str
    name_en: str
    name_fr: str
    rank: int | None
    kind: str  # tier, trial
    status: str
    source: str
    values: Mapping[str, int | None]  # feature -> value (None: an access feature); absent: not included
    items: Mapping[str, int] = field(default_factory=dict)  # seats / warehouses -> extra quantity
    interval: str | None = None  # month, year (None: Free, the trial)
    period_start: datetime | None = None
    period_end: datetime | None = None
    billing_anchor: datetime | None = None
    cancel_at_period_end: bool = False
    pending_change: Mapping[str, Any] | None = None
    trial_ends_at: datetime | None = None


@dataclass(frozen=True)
class Legacy:
    """The 0038 subscriptions of the company's account (kind legacy), as core/entitlements computes them: a paid
    legacy account keeps its modules and its numbers on the v2 checks, never the Free tier's (wave 5 notes)."""

    write: frozenset[str] = frozenset()  # legacy modules open for writing (a live subscription)
    read_only: frozenset[str] = frozenset()  # legacy modules in read / export mode
    limits: Mapping[str, int] = field(default_factory=dict)  # 0038 limits (-1 = unlimited)

    def access(self, feature: str) -> str:
        """write / read / upgrade of an access feature through the legacy modules that open it."""
        modules = permissions.legacy_modules_of(feature)
        if any(m in self.write for m in modules):
            return WRITE
        if any(m in self.read_only for m in modules):
            return READ
        return UPGRADE

    def limit(self, name: str) -> int | None:
        """The 0038 number of a v2 limit while a legacy plan is live (None = unlimited); 0 when none is live."""
        if not self.write or name in V2_ONLY_LIMITS:
            return 0
        key = LEGACY_OF_LIMIT.get(name)
        if key is None:
            return None  # 0038 had no such limit
        raw = int(self.limits.get(key, -1))
        return None if raw < 0 else raw


@dataclass(frozen=True)
class Capabilities:
    """What a company may do now (a pure value: tests build it by hand)."""

    company_id: int
    registry: Registry
    tier: Tier | None
    account_status: str = "active"
    ended: Mapping[str, str] = field(default_factory=dict)  # feature -> read reason (the read window)
    trial_used: bool = False
    legacy: Legacy | None = None  # the account's 0038 subscriptions (SaaS mode, when it has any)

    # ---- features
    def feature(self, key: str, legacy: bool = True) -> str:
        """write / read / upgrade / unavailable (the role aside): the better of the tier and, with `legacy`, of the
        account's 0038 plans through the modules that open the feature (permissions.legacy_modules_of). The request
        gate (enforce) passes legacy=False: it knows the exact module of the call."""
        if not self.registry.usable(key):
            return UNAVAILABLE
        v2 = self._tier_feature(key)
        if not legacy or self.legacy is None or v2 == WRITE:
            return v2
        return max((v2, self.legacy.access(key)), key=lambda v: ORDER[v])

    def _tier_feature(self, key: str) -> str:
        if self.tier is not None and key in self.tier.values:
            if self.tier.status == "unpaid" or self.account_status in SUSPENDED_ACCOUNT:
                return READ
            return WRITE
        if key in self.ended:
            return READ
        return UPGRADE

    def read_reason(self, key: str) -> str | None:
        if self.tier is not None and key in self.tier.values and self.tier.status == "unpaid":
            return "payment_failed"
        return self.ended.get(key)

    def decide(self, key: str, action: str, legacy: bool = True) -> AppError | None:
        """The answer of 0040 §7 for an access feature (None: allowed); `legacy` as in feature()."""
        value = self.feature(key, legacy)
        if value == UNAVAILABLE:
            return AppError("feature_unavailable", key, status=403)
        reads = action in READ_ACTIONS
        if not reads and self.account_status in SUSPENDED_ACCOUNT:
            return AppError("account_suspended", status=403)
        if value == WRITE or (value == READ and reads):
            return None
        if value == READ:
            reason = self.read_reason(key) or "plan_ended"
            return AppError("module_read_only", key, status=403, detail=cast(Any, {"reason": reason}))
        rank = self.tier.rank if self.tier is not None and self.tier.rank is not None else -1
        plans = self.registry.plans_for(key, rank) or self.registry.plans_for(key)
        return AppError("upgrade_required", key, status=403, detail=cast(Any, {"plans": plans}))

    # ---- numbers
    def value(self, key: str) -> int | None:
        """The number of a limit / quota feature: None = unlimited (-1); 0 when the tier lacks it."""
        if self.tier is None or key not in self.tier.values:
            return 0
        raw = self.tier.values[key]
        return None if raw is None or raw == -1 else int(raw)

    def limit(self, name: str) -> int | None:
        """limit.<name> + the items that add to it (None = unlimited); with a live legacy plan the larger of that and
        its 0038 number (legacy_limit())."""
        base = self.value(f"limit.{name}")
        if base is None:
            return None
        extra = sum(
            q for purpose, q in (self.tier.items if self.tier else {}).items() if ITEM_LIMITS.get(purpose) == name
        )
        if self.legacy is not None and self.legacy.write:
            old = self.legacy.limit(name)
            return None if old is None else max(old, base + extra)
        return base + extra

    def allowance(self, meter: str) -> int | None:
        """The allowance of a meter in the current period (None = unlimited); the trial's runs during a trial. A live
        legacy plan opening the meter's documents: unlimited (0038 had no quota)."""
        if self.legacy is not None and METER_LEGACY_MODULES.get(meter) in self.legacy.write:
            return None
        if meter == "ai_runs" and self.tier is not None and self.tier.kind == "trial":
            return self.value(TRIAL_RUNS)
        return self.value(METERS[meter])


# ---------------------------------------------------------------- loading


def _reader() -> Any:
    try:
        return database.current()
    except RuntimeError:
        return None


def _read(fn: Callable[[Any], Any]) -> Any:
    s = _reader()
    if s is not None:
        return fn(s)
    with database.session_scope() as own:
        return fn(own)


def load_registry(s: Any) -> Registry:
    from powererp.models import CatalogFeature, CatalogModule, Plan, PlanFeature, PlanVersion

    modules = {
        r.id: ModuleDef(r.id, r.release_status, bool(r.internal), r.category_code)
        for r in s.execute(
            select(CatalogModule.id, CatalogModule.release_status, CatalogModule.internal, CatalogModule.category_code)
        )
    }
    features = {
        r.key: FeatureDef(r.key, r.module_id, r.kind, r.meter, r.release_status, r.code, r.name_en, r.name_fr)
        for r in s.execute(
            select(
                CatalogFeature.key,
                CatalogFeature.module_id,
                CatalogFeature.kind,
                CatalogFeature.meter,
                CatalogFeature.release_status,
                CatalogFeature.code,
                CatalogFeature.name_en,
                CatalogFeature.name_fr,
            )
        )
    }
    rows = s.execute(
        select(Plan.code, Plan.tier_rank, Plan.name_en, Plan.name_fr, Plan.trial_eligible, PlanFeature.feature_key)
        .join(PlanVersion, and_(PlanVersion.plan_id == Plan.id, PlanVersion.status == "published"))
        .outerjoin(PlanFeature, PlanFeature.plan_version_id == PlanVersion.id)
        .where(
            Plan.kind == "tier",
            Plan.tier_rank.is_not(None),
            Plan.self_service.is_(True),
            Plan.public.is_(True),
            Plan.active.is_(True),
        )
        .order_by(Plan.tier_rank)
    ).all()
    offers: dict[str, tuple[int, str, str, bool, set[str]]] = {}
    for r in rows:
        entry = offers.setdefault(r.code, (int(r.tier_rank), r.name_en, r.name_fr, bool(r.trial_eligible), set()))
        if r.feature_key:
            entry[4].add(r.feature_key)
    return Registry(
        features,
        modules,
        tuple(
            Offer(code, rank, en, fr, frozenset(keys), trial)
            for code, (rank, en, fr, trial, keys) in sorted(offers.items(), key=lambda kv: kv[1][0])
        ),
    )


def current_registry() -> Registry:
    """The registry as it is now (read in the request's transaction when there is one)."""
    return cast(Registry, _read(load_registry))


def _version_values(s: Any, version_id: int | None) -> dict[str, int | None]:
    from powererp.models import PlanFeature

    if version_id is None:
        return {}
    rows = s.execute(
        select(PlanFeature.feature_key, PlanFeature.value).where(PlanFeature.plan_version_id == version_id)
    )
    return {r.feature_key: r.value for r in rows if not r.feature_key.startswith(LEGACY_PREFIX)}


def _published_version(s: Any, plan_id: int) -> int | None:
    from powererp.models import PlanVersion

    return s.scalar(
        select(PlanVersion.id).where(PlanVersion.plan_id == plan_id, PlanVersion.status == "published").limit(1)
    )


def _snapshot(features: Any) -> dict[str, int | None] | None:
    """The `features` snapshot of a subscription: {feature_key: value} (also {"features": {...}}); None: not set."""
    if not isinstance(features, dict) or not features:
        return None
    inner = features.get("features")
    values = inner if isinstance(inner, dict) else features
    return {
        str(k): (None if v is None else int(v))
        for k, v in values.items()
        if isinstance(k, str) and "." in k and not k.startswith(LEGACY_PREFIX) and (v is None or isinstance(v, int))
    }


def _values_of(s: Any, row: Any) -> dict[str, int | None]:
    snap = _snapshot(row.features)
    if snap is not None:
        return snap
    version = row.plan_version_id or _published_version(s, int(row.plan_id))
    return _version_values(s, version)


def _load(company_id: int) -> Capabilities:
    from powererp.models import (
        Account,
        AccountSubscription,
        Company,
        Plan,
        SubscriptionItem,
        TrialHistory,
    )

    def read(s: Any) -> Capabilities:
        registry = load_registry(s)
        account = s.execute(
            select(Account.id, Account.status)
            .join(Company, Company.account_id == Account.id)
            .where(Company.id == company_id)
        ).first()
        subs = s.execute(
            select(
                AccountSubscription.id,
                AccountSubscription.plan_id,
                AccountSubscription.plan_code,
                AccountSubscription.plan_name_en,
                AccountSubscription.plan_name_fr,
                AccountSubscription.kind,
                AccountSubscription.status,
                AccountSubscription.source,
                AccountSubscription.interval_unit,
                AccountSubscription.current_period_start,
                AccountSubscription.current_period_end,
                AccountSubscription.billing_anchor,
                AccountSubscription.cancel_at_period_end,
                AccountSubscription.pending_change,
                AccountSubscription.ended_at,
                AccountSubscription.features,
                AccountSubscription.plan_version_id,
                Plan.tier_rank,
            )
            .join(Plan, Plan.id == AccountSubscription.plan_id)
            .where(AccountSubscription.company_id == company_id, AccountSubscription.kind.in_(("tier", "trial")))
            .order_by(AccountSubscription.id.desc())
        ).all()
        live = next((r for r in subs if r.status in LIVE_STATUSES), None)
        trial = s.execute(select(TrialHistory.ends_at).where(TrialHistory.company_id == company_id).limit(1)).first()
        tier = None
        if live is not None:
            items: dict[str, int] = {}
            for it in s.execute(
                select(SubscriptionItem.purpose, SubscriptionItem.quantity).where(
                    SubscriptionItem.company_id == company_id, SubscriptionItem.subscription_id == live.id
                )
            ):
                items[it.purpose] = items.get(it.purpose, 0) + int(it.quantity or 0)
            free = live.source == "free"
            tier = Tier(
                subscription_id=int(live.id),
                plan_id=int(live.plan_id),
                plan_code=live.plan_code,
                name_en=live.plan_name_en,
                name_fr=live.plan_name_fr,
                rank=live.tier_rank,
                kind=live.kind,
                status=live.status,
                source=live.source,
                values=_values_of(s, live),
                items=items,
                interval=None if free or live.kind == "trial" else live.interval_unit,
                period_start=live.current_period_start,
                period_end=live.current_period_end,
                billing_anchor=live.billing_anchor,
                cancel_at_period_end=bool(live.cancel_at_period_end),
                pending_change=live.pending_change,
                trial_ends_at=(trial.ends_at if trial is not None and live.kind == "trial" else None),
            )
        ended = _read_window(s, subs, live, tier)
        return Capabilities(
            company_id=company_id,
            registry=registry,
            tier=tier,
            account_status=account.status if account is not None else "closed",
            ended=ended,
            trial_used=trial is not None,
            legacy=_legacy_grant(int(account.id)) if account is not None and config.is_saas() else None,
        )

    return cast(Capabilities, _read(read))


def _legacy_grant(account_id: int) -> Legacy | None:
    """The account's 0038 subscriptions (core/entitlements), None when none is live or in its read window."""
    from . import entitlements

    ent = entitlements.of_account(account_id)
    if not ent.write and not ent.read_only:
        return None
    return Legacy(frozenset(ent.write), frozenset(ent.read_only), dict(ent.limits))


def _read_window(s: Any, subs: list[Any], live: Any, tier: Tier | None) -> dict[str, str]:
    """The features of the last tier / trial that ended within readonly_days and the live tier lacks."""
    now = clock.utcnow()
    days = platform_settings.readonly_days()
    for r in subs:
        if live is not None and r.id == live.id or r.status not in ENDED_STATUSES:
            continue
        end = _utc(r.ended_at) or _utc(r.current_period_end) or now
        if now >= end + timedelta(days=days):
            return {}
        reason = "trial_expired" if r.kind == "trial" else "plan_ended" if r.status == "cancelled" else "downgraded"
        have = set(tier.values) if tier is not None else set()
        return {k: reason for k in _values_of(s, r) if k not in have}
    return {}


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _iso(value: datetime | None) -> str | None:
    v = _utc(value)
    return v.astimezone(UTC).isoformat().replace("+00:00", "Z") if v is not None else None


def of_company(company_id: int) -> Capabilities:
    """The capabilities of a company, once per request (flask.g); read again outside a request (jobs)."""
    if has_request_context():
        cache: dict[int, Capabilities] = g.setdefault("_erp_capabilities", {})
        if company_id not in cache:
            cache[company_id] = _load(company_id)
        return cache[company_id]
    return _load(company_id)


def forget() -> None:
    """The capabilities of this request are read again (a subscription changed in it)."""
    if has_request_context():
        g.pop("_erp_capabilities", None)


# ---------------------------------------------------------------- the decision


def check(company_id: int, feature_key: str, action: str = "create") -> None:
    """May the company do `action` ("view" / "read" / "export" read; anything else writes; "consume" uses one unit of
    a quota feature) with the feature? Raises the AppError of the table at the top; None when allowed. A limit
    feature (limit.<name>) checks one more (check_limit). Single-tenant mode: always allowed."""
    if not config.is_saas():
        return
    caps = of_company(company_id)
    feature = caps.registry.features.get(feature_key)
    if feature is not None and feature.kind == "limit":
        check_limit(company_id, feature_key.split(".", 1)[1])
        return
    if feature is not None and feature.kind == "quota":
        if not caps.registry.usable(feature_key):
            raise AppError("feature_unavailable", feature_key, status=403)
        if action in READ_ACTIONS:
            return
        if caps.account_status in SUSPENDED_ACCOUNT:
            raise AppError("account_suspended", status=403)
        meter = feature.meter or ""
        allowance = caps.allowance(meter)
        if allowance is None:
            return
        if allowance <= 0:
            raise quota_exhausted(meter, 0, 0, None)
        if _meter is not None:
            _meter.ensure_available(company_id, meter, allowance, 1)
        return
    error = caps.decide(feature_key, action)
    if error is not None:
        raise error


def allows(company_id: int, feature_key: str, action: str = "create") -> bool:
    """check() as a bool: a background job or an export rechecks at execution (QA-38)."""
    try:
        check(company_id, feature_key, action)
    except AppError:
        return False
    return True


def allowance(company_id: int, meter: str) -> int | None:
    """The plan's allowance of a meter ("quotes", "invoices", "ai_runs") in the current period: None = unlimited
    (and always in single-tenant mode), 0 = not included. The trial's runs during a trial."""
    if not config.is_saas():
        return None
    return of_company(company_id).allowance(meter)


def limit(company_id: int, name: str) -> int | None:
    """The company's limit `name` (LIMITS): None = unlimited (always in single-tenant mode)."""
    if name not in LIMITS:
        raise KeyError(name)
    if not config.is_saas():
        return None
    return of_company(company_id).limit(name)


def used(company_id: int, name: str) -> int:
    """What the company uses of a limit (its counter)."""
    counter = _counters.get(name) or DEFAULT_COUNTERS.get(name)
    return int(counter(company_id)) if counter is not None else 0


def check_limit(company_id: int, name: str, adding: int = 1) -> None:
    """Before adding `adding` rows counted by the limit `name`: 409 limit_reached (field = the limit, detail =
    {"limit", "used"}) when they would go over it. Locks the company row first (SELECT ... FOR NO KEY
    UPDATE, in the caller's transaction): two additions at once cannot both pass, and the inserts of the company, whose
    foreign key takes a shared lock on this row, do not wait (nor dead lock) as with FOR UPDATE. Nothing in single-
    tenant mode, nor for a company without a live tier (the 0038 account limits apply)."""
    from powererp.models import Company

    if not config.is_saas():
        return
    caps = of_company(company_id)
    if caps.tier is None:
        return
    value = caps.limit(name)
    if value is None:
        return
    database.current().execute(select(Company.id).where(Company.id == company_id).with_for_update(key_share=True))
    count = used(company_id, name)
    if count + adding > value:
        raise AppError("limit_reached", name, status=409, detail=cast(Any, {"limit": value, "used": count}))


def legacy_limit(account_limit: int | None, name: str) -> int | None:
    """A 0038 account limit asked by a service (entitlements.limit_or_none: branches, companies, Agent Keys) when the
    request's company has a tier: the tier's number when its plan version sets limit.<name> (the operator's value,
    -1 = unlimited; a live 0038 plan of the account already raises it, Capabilities.limit), else the larger of the
    two. No tier (or no tenant, single mode): the 0038 limit as before."""
    v2 = LEGACY_LIMITS.get(name)
    t = tenant.peek() if v2 is not None else None
    if v2 is None or t is None or not config.is_saas():
        return account_limit
    caps = of_company(t.company_id)
    if caps.tier is None:
        return account_limit
    value = caps.limit(v2)
    if f"limit.{v2}" in caps.tier.values:
        return value
    if account_limit is None or value is None:
        return None
    return max(account_limit, value)


# ---------------------------------------------------------------- the request gate


def _legacy(account_id: int | None) -> Any:
    from . import entitlements

    return entitlements.of_account(account_id) if account_id is not None else None


def _legacy_value(ent: Any, module: str) -> str:
    if ent is None:
        return UPGRADE
    if module in ent.write:
        return WRITE
    if module in ent.read_only:
        return READ
    return UPGRADE


def enforce(needed: Iterable[permissions.Need], account_id: int | None, company_id: int | None) -> None:
    """The plan gate of a call that needs one of these (feature, legacy module, action): allowed when the company's
    tier allows the feature or a legacy subscription of the account opens the module; an unreleased feature never.
    Raises the AppError of the first refusal (see the top)."""
    from . import entitlements

    needed = list(needed)
    caps = of_company(company_id) if company_id is not None else None
    ent = _legacy(account_id)
    read_only_legacy: tuple[str, str] | None = None
    first_v2: AppError | None = None
    v2_read_only: AppError | None = None
    # the company has (or had, within the read window) a tier: its answers are the v2 ones
    v2_active = caps is not None and (caps.tier is not None or bool(caps.ended))
    for feature, module, action in needed:
        reads = action in READ_ACTIONS
        v2_error = caps.decide(feature, action, legacy=False) if caps is not None else None
        if v2_error is not None and v2_error.code == "feature_unavailable":
            first_v2 = first_v2 or v2_error
            continue  # never usable, whatever a legacy plan says
        if caps is not None and v2_error is None:
            return
        legacy = _legacy_value(ent, module)
        if legacy == WRITE or (legacy == READ and reads):
            return
        if legacy == READ and read_only_legacy is None:
            read_only_legacy = (module, action)
        if v2_active:
            if v2_error is not None and v2_error.code in ("module_read_only", "account_suspended"):
                v2_read_only = v2_read_only or v2_error
            first_v2 = first_v2 or v2_error
    if read_only_legacy is not None and ent is not None:
        entitlements.check(ent, [read_only_legacy])  # module_read_only / account_suspended as in 0038
    if v2_read_only is not None:
        raise v2_read_only
    if first_v2 is not None:
        raise first_v2
    raise AppError("module_locked", needed[0][1], status=403)


def screen_access(screen: str, account_id: int | None, company_id: int | None) -> str:
    """write / read / upgrade / unavailable of a screen (or menu entry) for the menu: its feature in the company's
    tier, or its legacy module in the account's 0038 subscriptions, the better of the two; unavailable wins."""
    feature = permissions.feature_of_screen(screen)
    caps = of_company(company_id) if company_id is not None else None
    v2 = UPGRADE
    if feature is not None and caps is not None:
        v2 = caps.feature(feature, legacy=False)  # the legacy plans: by the screen's own module below
        if v2 == UNAVAILABLE:
            return UNAVAILABLE
    module = permissions.SCREEN_BY_KEY[screen].module_key if screen in permissions.SCREEN_BY_KEY else "master"
    legacy = _legacy_value(_legacy(account_id), module)
    return max((v2, legacy), key=lambda v: ORDER[v])


def caller_screen_readable() -> Callable[[str], bool]:
    """Is this screen readable by the plans of the request's company? (the dashboard's figures; everything in single
    mode)"""
    if not config.is_saas():
        return lambda screen: True
    account_id, company_id = _caller_ids()
    return lambda screen: screen_access(screen, account_id, company_id) in (WRITE, READ)


def _caller_ids() -> tuple[int | None, int | None]:
    from . import entitlements

    user, _agent = g.get("_erp_user"), g.get("_erp_agent")
    t = tenant.peek()
    account: int | None
    if user is not None:
        account = int(entitlements.user_attr(user, "account_id"))
    else:
        account = tenant.account_id() if t is not None else None
    return account, (t.company_id if t is not None else None)


# ---------------------------------------------------------------- jobs and exports: recheck at execution

F = TypeVar("F", bound=Callable[..., Any])


def gated(feature_key: str, action: str = "create") -> Callable[[F], F]:
    """An outbox handler (or any job step taking an event with `company_id`) that runs only while the company may
    still use the feature: checked again at execution, not when the event was written (QA-38). Skipped (logged) when
    it may not: the event is done, nothing is sent."""

    def wrap(fn: F) -> F:
        @wraps(fn)
        def run(event: Any, *args: Any, **kwargs: Any) -> Any:
            company_id = int(event.company_id)
            if not allows(company_id, feature_key, action):
                logger.info("PowerERP: %s skipped for company %s: %s not allowed", fn.__name__, company_id, feature_key)
                return None
            return fn(event, *args, **kwargs)

        return cast(F, run)

    return wrap


# ---------------------------------------------------------------- GET /api/account/capabilities


def body(
    company_id: int,
    account_id: int | None,
    lang: str = "fr",
    perms: Iterable[str] | None = None,
    admin: bool = True,
) -> dict[str, Any]:
    """The body of GET /api/account/capabilities (0040 §14) and of `capabilities` in GET /api/auth/me: company,
    subscription, features (write / read / upgrade / unavailable / forbidden), upgrade ({feature: [plans]}), limits,
    usage; plus, for the menu, screens ({menu key: write / read / upgrade / unavailable}, the 0038 subscriptions
    included), screenFeatures ({menu key: feature}) and plans ({code: name})."""
    caps = of_company(company_id)
    name = company_name(company_id)
    have = set(perms or ())
    feature_screens: dict[str, list[str]] = {}
    for screen, key in {**permissions.SCREEN_FEATURES, **permissions.MENU_FEATURES}.items():
        feature_screens.setdefault(key, []).append(screen)
    features: dict[str, str] = {}
    upgrade: dict[str, list[str]] = {}
    for key in caps.registry.access_keys():
        screens = [s for s in feature_screens.get(key, []) if s in permissions.SCREEN_BY_KEY]
        if not admin and screens and not any(f"{s}:view" in have for s in screens):
            features[key] = FORBIDDEN
            continue
        value = caps.feature(key, legacy=False)  # the tier's; the 0038 plans show in `screens`
        features[key] = value
        if value == UPGRADE:
            rank = caps.tier.rank if caps.tier is not None and caps.tier.rank is not None else -1
            upgrade[key] = caps.registry.plans_for(key, rank)
    screens_out = {
        screen: screen_access(screen, account_id, company_id)
        for screen in (*permissions.SCREEN_FEATURES, *permissions.MENU_FEATURES)
        if screen in permissions.SCREEN_BY_KEY or screen in permissions.MENU_FEATURES
    }
    return {
        "company": {"id": company_id, "name": name},
        "subscription": _subscription(caps),
        "features": features,
        "upgrade": upgrade,
        "limits": _limits(caps),
        "usage": _usage(caps),
        "screens": screens_out,
        "screenFeatures": {screen: permissions.feature_of_screen(screen) for screen in screens_out},
        "plans": {o.code: (o.name_en if lang == "en" else o.name_fr) for o in caps.registry.offers},
    }


def company_name(company_id: int | None) -> str | None:
    """The company's name (`company.name` of the capabilities body, both modes)."""
    from powererp.models import Company

    if company_id is None:
        return None
    return cast(str | None, _read(lambda s: s.scalar(select(Company.name).where(Company.id == company_id))))


def _subscription(caps: Capabilities) -> dict[str, Any] | None:
    t = caps.tier
    if t is None:
        return None
    ended = list(caps.ended.values())
    reason = "payment_failed" if t.status == "unpaid" else (ended[0] if ended else None)
    trial_offer = any(o.trial and o.rank > (t.rank or 0) for o in caps.registry.offers)
    return {
        "plan": t.plan_code,
        "kind": t.kind,
        "status": t.status,
        "interval": t.interval,
        "periodEnd": _iso(t.period_end),
        "trialEndsAt": _iso(t.trial_ends_at),
        "trialAvailable": t.source == "free" and not caps.trial_used and trial_offer,
        "readOnlyReason": reason,
        "pendingChange": t.pending_change or None,
        "cancelAtPeriodEnd": t.cancel_at_period_end,
    }


def _limits(caps: Capabilities) -> dict[str, dict[str, int | None]]:
    if caps.tier is None:
        return {}
    out: dict[str, dict[str, int | None]] = {}
    for name in ("seats", "warehouses", "contacts", "branches"):
        if f"limit.{name}" in caps.tier.values:
            out[name] = {"limit": caps.limit(name), "used": used(caps.company_id, name)}
    return out


def _usage(caps: Capabilities) -> dict[str, dict[str, Any]]:
    if caps.tier is None:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for meter in METERS:
        allowance_ = caps.allowance(meter)
        if allowance_ == 0 and meter != "ai_runs":
            continue  # not in the plan (the documents are then upgrade_required)
        state = _meter.state(caps.company_id, meter, allowance_) if _meter is not None else _bucket_state(caps, meter)
        state = state or MeterState(0, 0, None)
        remaining = None if allowance_ is None else max(0, allowance_ - state.used - state.reserved) + state.extra
        entry: dict[str, Any] = {
            "allowance": allowance_,
            "used": state.used,
            "reserved": state.reserved,
            "remaining": remaining,
            "resetsAt": _iso(state.resets_at),
            "warning": bool(allowance_) and (state.used + state.reserved) >= WARNING_SHARE * (allowance_ or 0),
        }
        if meter == "ai_runs":
            entry["packs"] = list(state.packs)
        out[meter] = entry
    return out


def _bucket_state(caps: Capabilities, meter: str) -> MeterState | None:
    """Without the meters of T5: the buckets of the current period as they are (nothing is created here)."""
    from powererp.models import UsageBucket

    now = clock.utcnow()

    def read(s: Any) -> MeterState | None:
        rows = s.execute(
            select(
                UsageBucket.source,
                UsageBucket.allowance,
                UsageBucket.used,
                UsageBucket.reserved,
                UsageBucket.period_end,
            ).where(
                UsageBucket.company_id == caps.company_id,
                UsageBucket.meter == meter,
                UsageBucket.period_start <= now,
                UsageBucket.period_end > now,
            )
        ).all()
        if not rows:
            return None
        trial = caps.tier is not None and caps.tier.kind == "trial"
        included = [r for r in rows if r.source != "pack" and (r.source == "trial") == trial]
        packs = [r for r in rows if r.source == "pack"]
        return MeterState(
            used=sum(int(r.used) for r in included),
            reserved=sum(int(r.reserved) for r in included),
            resets_at=min((r.period_end for r in included), default=None),
            packs=tuple(
                {"allowance": int(r.allowance), "used": int(r.used), "expiresAt": _iso(r.period_end)} for r in packs
            ),
            extra=sum(max(0, int(r.allowance) - int(r.used) - int(r.reserved)) for r in packs),
        )

    return cast(MeterState | None, _read(read))


# ---------------------------------------------------------------- the default counters of the limits


def _count(q: Any) -> int:
    return int(_read(lambda s: s.scalar(q)) or 0)


def _account_of(company_id: int) -> int | None:
    from powererp.models import Company

    return cast(int | None, _read(lambda s: s.scalar(select(Company.account_id).where(Company.id == company_id))))


def count_seats(company_id: int) -> int:
    """Internal memberships with an active seat of active users (0040 §4); a user with all_companies and no row for
    the company counts too (implementation notes of wave 4)."""
    from powererp.models import User, UserCompany

    account = _account_of(company_id)
    member = select(UserCompany.user_id).where(UserCompany.company_id == company_id, UserCompany.user_id == User.id)
    q = (
        select(func.count())
        .select_from(User)
        .where(
            User.account_id == account,
            User.active.is_(True),
            User.deleted_at.is_(None),
            or_(
                member.where(UserCompany.kind == "internal", UserCompany.seat_state == "active").exists(),
                and_(User.all_companies.is_(True), ~member.exists()),
            ),
        )
    )
    return _count(q)


def count_warehouses(company_id: int) -> int:
    from powererp.models import SPECS

    t = SPECS["warehouses"].table
    return _count(select(func.count()).select_from(t).where(t.c.company_id == company_id, t.c.active.is_(True)))


def count_branches(company_id: int) -> int:
    from powererp.models import Branch

    return _count(
        select(func.count()).select_from(Branch).where(Branch.company_id == company_id, Branch.active.is_(True))
    )


def count_companies(company_id: int) -> int:
    from powererp.models import Company

    account = _account_of(company_id)
    return _count(
        select(func.count()).select_from(Company).where(Company.account_id == account, Company.active.is_(True))
    )


def count_contacts(company_id: int) -> int:
    """Active customers (task T5 may register a finer counter: contacts of the CRM)."""
    from powererp.models import SPECS

    t = SPECS["customers"].table
    return _count(select(func.count()).select_from(t).where(t.c.company_id == company_id, t.c.active.is_(True)))


def count_agent_keys(company_id: int) -> int:
    from . import entitlements

    account = _account_of(company_id)
    return entitlements.used(account, "max_agent_keys") if account is not None else 0


DEFAULT_COUNTERS: Mapping[str, Counter] = {
    "seats": count_seats,
    "warehouses": count_warehouses,
    "branches": count_branches,
    "companies": count_companies,
    "contacts": count_contacts,
    "agent_keys": count_agent_keys,
}
