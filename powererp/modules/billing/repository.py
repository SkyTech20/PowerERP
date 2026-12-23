"""The tables of the plans and subscriptions (docs/decisions/0038 section 5), in the request's transaction.

Platform tables (plans, plan_modules, plan_limits, plan_prices) have no company; the subscriptions and their events
belong to an account (account_id), read by the account itself (My plan) or by the platform operator.

SaaS v2 (docs/decisions/0040, migration 0052): these 0038 reads see only the legacy rows (kind legacy, their events
without a company) and, in the plan list, not the ranked v2 tiers (FREE...): the per-company tiers, trials and their
events are read by the capability service (task T4) and the v2 console (T11).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from powererp import database
from powererp.models import (
    Account,
    AccountSubscription,
    Company,
    Plan,
    PlanLimit,
    PlanModule,
    PlanPrice,
    SubscriptionEvent,
    User,
)

Row = dict[str, Any]
LIVE = ("active", "past_due", "suspended")
LIVE_TIER = ("trialing", "active", "past_due", "unpaid")  # a live tier / trial of a company (0040 §4)
LEGACY = AccountSubscription.kind == "legacy"  # the 0038 subscriptions (see the top)


def _rows(result: Iterable[Any]) -> list[Row]:
    return [dict(r._mapping) for r in result]


class BillingRepository:
    """Plans with their modules, limits and prices; subscriptions and their events; the accounts the operator lists."""

    @staticmethod
    def _s() -> Session:
        return database.current()

    # ------------------------------------------------------------ plans
    def plans(self, ids: Iterable[int] | None = None) -> list[Row]:
        """Every 0038 plan (or those of `ids`) with "modules", "limits" and recurring "prices", by sort then code.

        Only the 0038 plans (kind tier without a tier_rank) and their recurring prices: the v2 tiers, add-ons, packs,
        onboarding and enterprise plans and the one-time prices (0040) are not sold by the 0038 flow."""
        s = self._s()
        q = select(Plan.__table__).where(Plan.kind == "tier", Plan.tier_rank.is_(None)).order_by(Plan.sort, Plan.code)
        if ids is not None:
            q = q.where(Plan.id.in_(list(ids)))
        plans = _rows(s.execute(q))
        if not plans:
            return []
        by_id = {p["id"]: {**p, "modules": [], "limits": {}, "prices": []} for p in plans}
        for m in s.execute(select(PlanModule.plan_id, PlanModule.module).where(PlanModule.plan_id.in_(by_id))):
            by_id[m.plan_id]["modules"].append(m.module)
        for lim in s.execute(
            select(PlanLimit.plan_id, PlanLimit.key, PlanLimit.value).where(PlanLimit.plan_id.in_(by_id))
        ):
            by_id[lim.plan_id]["limits"][lim.key] = int(lim.value)
        for r in _rows(
            s.execute(
                select(PlanPrice.__table__)
                .where(PlanPrice.plan_id.in_(by_id), PlanPrice.billing == "recurring")
                .order_by(PlanPrice.sort, PlanPrice.id)
            )
        ):
            by_id[r["plan_id"]]["prices"].append(r)
        return [by_id[p["id"]] for p in plans]

    def plan(self, plan_id: int) -> Row | None:
        found = self.plans([plan_id])
        return found[0] if found else None

    def plan_by_code(self, code: str) -> Row | None:
        pid = self._s().scalar(select(Plan.id).where(func.upper(Plan.code) == code.upper()))
        return self.plan(int(pid)) if pid is not None else None

    def code_taken(self, code: str, except_id: int | None = None) -> bool:
        q = select(Plan.id).where(func.upper(Plan.code) == code.upper())
        if except_id is not None:
            q = q.where(Plan.id != except_id)
        return self._s().scalar(q) is not None

    def insert_plan(self, values: Row) -> int:
        return int(self._s().execute(insert(Plan).values(**values).returning(Plan.id)).scalar_one())

    def update_plan(self, plan_id: int, values: Row) -> None:
        self._s().execute(update(Plan).where(Plan.id == plan_id).values(**values, updated_at=func.now()))

    def set_modules(self, plan_id: int, modules: list[str]) -> None:
        s = self._s()
        s.execute(delete(PlanModule).where(PlanModule.plan_id == plan_id))
        if modules:
            s.execute(insert(PlanModule), [{"plan_id": plan_id, "module": m} for m in modules])

    def set_limits(self, plan_id: int, limits: dict[str, int]) -> None:
        s = self._s()
        s.execute(delete(PlanLimit).where(PlanLimit.plan_id == plan_id))
        if limits:
            s.execute(insert(PlanLimit), [{"plan_id": plan_id, "key": k, "value": v} for k, v in limits.items()])

    def insert_price(self, values: Row) -> int:
        return int(self._s().execute(insert(PlanPrice).values(**values).returning(PlanPrice.id)).scalar_one())

    def update_price(self, price_id: int, values: Row) -> None:
        self._s().execute(update(PlanPrice).where(PlanPrice.id == price_id).values(**values))

    def delete_plan(self, plan_id: int) -> None:
        self._s().execute(delete(Plan).where(Plan.id == plan_id))

    def plan_in_use(self, plan_id: int) -> bool:
        return (
            self._s().scalar(select(AccountSubscription.id).where(AccountSubscription.plan_id == plan_id).limit(1))
            is not None
        )

    # ------------------------------------------------------------ accounts
    def account(self, account_id: int, lock: bool = False) -> Row | None:
        q = select(Account.__table__).where(Account.id == account_id)
        if lock:
            q = q.with_for_update()
        row = self._s().execute(q).first()
        return dict(row._mapping) if row is not None else None

    def accounts(self, q: str = "", status: str = "") -> list[Row]:
        stmt = select(Account.__table__).order_by(Account.name, Account.id)
        if q:
            stmt = stmt.where(Account.name.ilike(f"%{q.replace('%', '').replace('_', '')}%"))
        if status:
            stmt = stmt.where(Account.status == status)
        return _rows(self._s().execute(stmt))

    def set_account(self, account_id: int, values: Row) -> None:
        self._s().execute(update(Account).where(Account.id == account_id).values(**values))

    def companies(self, account_id: int) -> list[Row]:
        return _rows(
            self._s().execute(
                select(Company.id, Company.code, Company.name, Company.active)
                .where(Company.account_id == account_id)
                .order_by(Company.id)
            )
        )

    def user_counts(self, account_ids: list[int]) -> dict[int, int]:
        if not account_ids:
            return {}
        rows = self._s().execute(
            select(User.account_id, func.count())
            .where(User.account_id.in_(account_ids), User.active.is_(True), User.deleted_at.is_(None))
            .group_by(User.account_id)
        )
        return {int(a): int(n) for a, n in rows}

    # ------------------------------------------------------------ subscriptions
    def subscriptions(self, account_id: int) -> list[Row]:
        return _rows(
            self._s().execute(
                select(AccountSubscription.__table__)
                .where(AccountSubscription.account_id == account_id, LEGACY)
                .order_by(AccountSubscription.created_at.desc(), AccountSubscription.id.desc())
            )
        )

    def live_counts(self, account_ids: list[int]) -> dict[int, int]:
        if not account_ids:
            return {}
        rows = self._s().execute(
            select(AccountSubscription.account_id, func.count())
            .where(AccountSubscription.account_id.in_(account_ids), AccountSubscription.status.in_(LIVE), LEGACY)
            .group_by(AccountSubscription.account_id)
        )
        return {int(a): int(n) for a, n in rows}

    def tiers(self, account_ids: list[int]) -> dict[int, list[Row]]:
        """SaaS v2 (0040 §4): the live tier or trial of each company of these accounts, by account (the operator's
        view of the plan of a client; the 0038 reads above see only the legacy rows)."""
        if not account_ids:
            return {}
        s = AccountSubscription
        rows = self._s().execute(
            select(
                s.account_id,
                s.company_id,
                s.plan_code,
                s.plan_name_en,
                s.plan_name_fr,
                s.kind,
                s.status,
                s.current_period_end,
                Company.name.label("company_name"),
            )
            .join(Company, Company.id == s.company_id)
            .where(s.account_id.in_(account_ids), s.kind.in_(("tier", "trial")), s.status.in_(LIVE_TIER))
            .order_by(s.account_id, s.company_id)
        )
        out: dict[int, list[Row]] = {}
        for r in rows:
            out.setdefault(int(r.account_id), []).append(dict(r._mapping))
        return out

    def operator_accounts(self, account_ids: list[int]) -> set[int]:
        """The accounts of these that hold a platform operator (the platform's own account, not a client)."""
        if not account_ids:
            return set()
        return {
            int(a)
            for a in self._s().scalars(
                select(User.account_id).where(User.account_id.in_(account_ids), User.platform_role == "operator")
            )
        }

    def subscription(self, sub_id: int, lock: bool = False) -> Row | None:
        q = select(AccountSubscription.__table__).where(AccountSubscription.id == sub_id, LEGACY)
        if lock:
            q = q.with_for_update()
        row = self._s().execute(q).first()
        return dict(row._mapping) if row is not None else None

    def live_subscription(self, account_id: int, plan_id: int) -> Row | None:
        row = (
            self._s()
            .execute(
                select(AccountSubscription.__table__).where(
                    AccountSubscription.account_id == account_id,
                    AccountSubscription.plan_id == plan_id,
                    AccountSubscription.status.in_(LIVE),
                    LEGACY,
                )
            )
            .first()
        )
        return dict(row._mapping) if row is not None else None

    def insert_subscription(self, values: Row) -> int:
        return int(
            self._s()
            .execute(insert(AccountSubscription).values(**values).returning(AccountSubscription.id))
            .scalar_one()
        )

    def update_subscription(self, sub_id: int, values: Row) -> None:
        self._s().execute(
            update(AccountSubscription).where(AccountSubscription.id == sub_id).values(**values, updated_at=func.now())
        )

    def due(self, now: datetime, grace_days: int) -> list[Row]:
        """The live subscriptions whose write access ended (active past their period, past_due past the grace)."""
        from datetime import timedelta

        rows = _rows(
            self._s().execute(
                select(AccountSubscription.__table__)
                .where(
                    LEGACY,
                    AccountSubscription.status.in_(("active", "past_due")),
                    AccountSubscription.current_period_end.is_not(None),
                    AccountSubscription.current_period_end < now,
                )
                .order_by(AccountSubscription.id)
                .with_for_update(skip_locked=True)
            )
        )
        grace = timedelta(days=grace_days)
        return [r for r in rows if r["status"] == "active" or r["current_period_end"] + grace < now]

    def add_event(self, values: Row) -> None:
        self._s().execute(insert(SubscriptionEvent).values(**values))

    def events(self, account_id: int, limit: int = 200) -> list[Row]:
        return _rows(
            self._s().execute(
                select(SubscriptionEvent.__table__)
                .where(SubscriptionEvent.account_id == account_id, SubscriptionEvent.company_id.is_(None))
                .order_by(SubscriptionEvent.at.desc(), SubscriptionEvent.id.desc())
                .limit(limit)
            )
        )

    @staticmethod
    def money(value: Decimal | str) -> str:
        return f"{Decimal(str(value)):.2f}"
