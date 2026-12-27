"""The tables of the usage meters (docs/decisions/0040 §6, migration 0052): usage_buckets, usage_events, and what the
meters read of the company's live tier (account_subscriptions kind tier / trial, its plan version's features).

Every statement on a company table names its company_id (row-level security and the statement auditor of the
tests); the stale-reservation job is the only one that reads every company (stale_events).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert

from powererp import database
from powererp.models import (
    AccountSubscription,
    Company,
    Plan,
    PlanFeature,
    PlanVersion,
    UsageBucket,
    UsageEvent,
)

LIVE_STATUSES = ("trialing", "active", "past_due", "unpaid")


@dataclass(frozen=True)
class LiveTier:
    """What the meters read of the company's live tier / trial subscription."""

    id: int
    kind: str  # tier / trial
    source: str  # free / trial / manual / stripe
    plan_code: str
    rank: int | None  # tier_rank of the plan (0 Free .. 3 Industry)
    features: dict[str, int | None]
    billing_anchor: datetime | None
    period_start: datetime
    period_end: datetime | None


def _value(v: Any) -> int | None:
    """A feature value of a snapshot ({key: n} or {key: {"value": n}}) or of plan_features."""
    if isinstance(v, dict):
        v = v.get("value")
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


class UsageRepository:
    # ------------------------------------------------------------ the company and its tier
    def lock_company(self, company_id: int) -> None:
        """SELECT ... FROM companies WHERE id = :c FOR NO KEY UPDATE: the count limits of one company, one at a time.
        Not FOR UPDATE: it would also stop every insert of the company (its foreign key takes a shared lock on this
        row), and a request that inserted before asking for its limit would dead lock with another."""
        q = select(Company.id).where(Company.id == company_id).with_for_update(key_share=True)
        database.current().execute(q)

    def company_timezone(self, company_id: int) -> str | None:
        return database.current().scalar(select(Company.timezone).where(Company.id == company_id))

    def live_tier(self, company_id: int) -> LiveTier | None:
        s = database.current()
        sub = s.execute(
            select(
                AccountSubscription.id,
                AccountSubscription.kind,
                AccountSubscription.source,
                AccountSubscription.plan_code,
                AccountSubscription.plan_id,
                AccountSubscription.plan_version_id,
                AccountSubscription.features,
                AccountSubscription.billing_anchor,
                AccountSubscription.current_period_start,
                AccountSubscription.current_period_end,
                Plan.tier_rank,
            )
            .join(Plan, Plan.id == AccountSubscription.plan_id)
            .where(
                AccountSubscription.company_id == company_id,
                AccountSubscription.kind.in_(("tier", "trial")),
                AccountSubscription.status.in_(LIVE_STATUSES),
            )
            .order_by(AccountSubscription.id.desc())
            .limit(1)
        ).first()
        if sub is None:
            return None
        if sub.features is not None:
            features = {str(k): _value(v) for k, v in dict(sub.features).items()}
        else:
            version = sub.plan_version_id or s.scalar(
                select(PlanVersion.id).where(PlanVersion.plan_id == sub.plan_id, PlanVersion.status == "published")
            )
            rows = (
                s.execute(
                    select(PlanFeature.feature_key, PlanFeature.value).where(PlanFeature.plan_version_id == version)
                ).all()
                if version is not None
                else []
            )
            features = {r.feature_key: _value(r.value) for r in rows}
        return LiveTier(
            int(sub.id),
            sub.kind,
            sub.source,
            sub.plan_code,
            sub.tier_rank,
            features,
            sub.billing_anchor,
            sub.current_period_start,
            sub.current_period_end,
        )

    def higher_tiers(self, rank: int, key: str) -> list[tuple[str, bool, int | None]]:
        """(code, has the feature, its value) of the published self-service tiers ranked above `rank`, cheapest
        first: where an upgrade lifts a quota or a limit."""
        version = select(PlanVersion.id, PlanVersion.plan_id).where(PlanVersion.status == "published").subquery()
        feature = (
            select(PlanFeature.plan_version_id, PlanFeature.value).where(PlanFeature.feature_key == key).subquery()
        )
        rows = database.current().execute(
            select(Plan.code, feature.c.plan_version_id, feature.c.value)
            .join(version, version.c.plan_id == Plan.id)
            .outerjoin(feature, feature.c.plan_version_id == version.c.id)
            .where(
                Plan.kind == "tier",
                Plan.active.is_(True),
                Plan.self_service.is_(True),
                Plan.tier_rank > rank,
            )
            .order_by(Plan.tier_rank)
        )
        return [(r.code, r.plan_version_id is not None, _value(r.value)) for r in rows]

    # ------------------------------------------------------------ buckets
    @staticmethod
    def _bucket_view(b: Any) -> dict[str, Any]:
        return {
            "id": int(b.id),
            "meter": b.meter,
            "source": b.source,
            "period_start": b.period_start,
            "period_end": b.period_end,
            "allowance": int(b.allowance),
            "used": int(b.used),
            "reserved": int(b.reserved),
            "purchase_id": b.purchase_id,
            "created_at": b.created_at,
        }

    def bucket(self, company_id: int, bucket_id: int) -> dict[str, Any] | None:
        row = (
            database.current()
            .scalars(
                select(UsageBucket)
                .where(UsageBucket.company_id == company_id, UsageBucket.id == bucket_id)
                .execution_options(populate_existing=True)
            )
            .first()
        )
        return self._bucket_view(row) if row is not None else None

    def included_bucket(self, company_id: int, meter: str, source: str, start: datetime) -> dict[str, Any] | None:
        row = (
            database.current()
            .scalars(
                select(UsageBucket)
                .where(
                    UsageBucket.company_id == company_id,
                    UsageBucket.meter == meter,
                    UsageBucket.source == source,
                    UsageBucket.period_start == start,
                    UsageBucket.purchase_id.is_(None),
                )
                .execution_options(populate_existing=True)
            )
            .first()
        )
        return self._bucket_view(row) if row is not None else None

    def covering(self, company_id: int, meter: str, at: datetime, sources: tuple[str, ...]) -> list[dict[str, Any]]:
        """The buckets of these sources whose period holds `at`, oldest first."""
        rows = database.current().scalars(
            select(UsageBucket)
            .where(
                UsageBucket.company_id == company_id,
                UsageBucket.meter == meter,
                UsageBucket.source.in_(sources),
                UsageBucket.period_start <= at,
                UsageBucket.period_end > at,
            )
            .order_by(UsageBucket.created_at, UsageBucket.id)
            .execution_options(populate_existing=True)
        )
        return [self._bucket_view(r) for r in rows]

    def packs(self, company_id: int, meter: str, at: datetime) -> list[dict[str, Any]]:
        """The live pack buckets of the meter at `at`, oldest first (the order they are used in)."""
        return self.covering(company_id, meter, at, ("pack",))

    def pack_of(self, company_id: int, purchase_id: int) -> dict[str, Any] | None:
        row = (
            database.current()
            .scalars(
                select(UsageBucket).where(UsageBucket.company_id == company_id, UsageBucket.purchase_id == purchase_id)
            )
            .first()
        )
        return self._bucket_view(row) if row is not None else None

    def add_bucket(
        self,
        company_id: int,
        meter: str,
        source: str,
        start: datetime,
        end: datetime,
        allowance: int,
        used: int = 0,
        purchase_id: int | None = None,
    ) -> None:
        """Insert the bucket unless it exists (two first uses at once: the second waits for the first, then adds
        nothing: ON CONFLICT DO NOTHING on uq_usage_buckets_period)."""
        database.current().execute(
            insert(UsageBucket)
            .values(
                company_id=company_id,
                meter=meter,
                source=source,
                period_start=start,
                period_end=end,
                allowance=allowance,
                used=used,
                reserved=0,
                purchase_id=purchase_id,
            )
            .on_conflict_do_nothing(constraint="uq_usage_buckets_period")
        )

    def set_allowance(self, company_id: int, bucket_id: int, allowance: int, end: datetime, now: datetime) -> None:
        """The plan of the period changed (an upgrade with the same anchor, a new version): the allowance follows it,
        never below what is used and reserved (the CHECK)."""
        database.current().execute(
            update(UsageBucket)
            .where(UsageBucket.company_id == company_id, UsageBucket.id == bucket_id)
            .values(
                allowance=func.greatest(allowance, UsageBucket.used + UsageBucket.reserved),
                period_end=end,
                updated_at=now,
            )
        )

    def take(self, company_id: int, bucket_id: int, field: str, now: datetime) -> int | None:
        """One unit more of `field` (used or reserved) when the bucket has one left: the conditional UPDATE of 0040 §6,
        atomic (the row lock serializes two requests; the second sees the first's unit). Returns used + reserved
        after, or None when the bucket is exhausted."""
        col = UsageBucket.used if field == "used" else UsageBucket.reserved
        row = (
            database.current()
            .execute(
                update(UsageBucket)
                .where(
                    UsageBucket.company_id == company_id,
                    UsageBucket.id == bucket_id,
                    UsageBucket.used + UsageBucket.reserved < UsageBucket.allowance,
                )
                .values({col: col + 1, UsageBucket.updated_at: now})
                .returning(UsageBucket.used, UsageBucket.reserved)
            )
            .first()
        )
        return None if row is None else int(row.used) + int(row.reserved)

    def settle(self, company_id: int, bucket_id: int, consumed: bool, now: datetime) -> None:
        """A reservation ends: one unit leaves `reserved`, into `used` when consumed."""
        values: dict[Any, Any] = {UsageBucket.reserved: UsageBucket.reserved - 1, UsageBucket.updated_at: now}
        if consumed:
            values[UsageBucket.used] = UsageBucket.used + 1
        database.current().execute(
            update(UsageBucket)
            .where(UsageBucket.company_id == company_id, UsageBucket.id == bucket_id, UsageBucket.reserved > 0)
            .values(values)
        )

    # ------------------------------------------------------------ events
    @staticmethod
    def _event_view(e: Any) -> dict[str, Any]:
        return {
            "id": int(e.id),
            "company_id": int(e.company_id),
            "meter": e.meter,
            "request_id": e.request_id,
            "bucket_id": int(e.bucket_id),
            "state": e.state,
            "ref_type": e.ref_type,
            "ref_id": e.ref_id,
            "result_ref": e.result_ref,
            "reserved_at": e.reserved_at,
            "finalized_at": e.finalized_at,
        }

    def event(self, company_id: int, meter: str, request_id: str, lock: bool = False) -> dict[str, Any] | None:
        q = select(UsageEvent).where(
            UsageEvent.company_id == company_id, UsageEvent.meter == meter, UsageEvent.request_id == request_id
        )
        if lock:
            q = q.with_for_update()
        row = database.current().scalars(q.execution_options(populate_existing=True)).first()
        return self._event_view(row) if row is not None else None

    def add_event(
        self,
        company_id: int,
        meter: str,
        request_id: str,
        bucket_id: int,
        state: str,
        now: datetime,
        ref_type: str = "",
        ref_id: str = "",
        user_id: int | None = None,
    ) -> None:
        database.current().execute(
            insert(UsageEvent).values(
                company_id=company_id,
                meter=meter,
                request_id=request_id,
                bucket_id=bucket_id,
                quantity=1,
                state=state,
                ref_type=ref_type[:30],
                ref_id=ref_id[:64],
                user_id=user_id,
                reserved_at=now,
                finalized_at=None if state == "reserved" else now,
            )
        )

    def set_event(self, company_id: int, event_id: int, **values: Any) -> None:
        database.current().execute(
            update(UsageEvent).where(UsageEvent.company_id == company_id, UsageEvent.id == event_id).values(**values)
        )

    def events(self, company_id: int, meter: str | None, page: int, size: int) -> tuple[int, list[dict[str, Any]]]:
        """The events of the company (of one meter), newest first, one page."""
        where = [UsageEvent.company_id == company_id]
        if meter:
            where.append(UsageEvent.meter == meter)
        s = database.current()
        total = int(s.scalar(select(func.count()).select_from(UsageEvent).where(*where)) or 0)
        rows = s.scalars(
            select(UsageEvent)
            .where(*where)
            .order_by(UsageEvent.reserved_at.desc(), UsageEvent.id.desc())
            .limit(size)
            .offset((page - 1) * size)
        )
        return total, [self._event_view(r) for r in rows]

    @staticmethod
    def stale_events(before: datetime, limit: int = 500) -> list[tuple[int, str, str]]:
        """(company_id, meter, request_id) of the reservations older than `before`, every company (a platform job,
        run as the owner of the tables)."""
        rows = database.current().execute(
            select(UsageEvent.company_id, UsageEvent.meter, UsageEvent.request_id)
            .where(and_(UsageEvent.state == "reserved", UsageEvent.reserved_at < before))
            .order_by(UsageEvent.reserved_at)
            .limit(limit)
        )
        return [(int(r.company_id), r.meter, r.request_id) for r in rows]
