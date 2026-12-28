"""The tables of the Business trial, the seats of a company and the inactivity purge clock (docs/decisions/0040
sections 4, 5 and 8), in SQLAlchemy Core, in the session of the request or of the job (powererp.database.current()).

account_subscriptions and subscription_events are account tables (not under row-level security); trial_history,
usage_buckets, checkout_sessions and subscription_items are company tables (under row-level security): every query
on them names the company. The jobs read the running trials and the accounts across every company on purpose (they
run as the owner of the tables, core/jobs.py).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, and_, func, insert, or_, select, update

from powererp import database
from powererp.models import (
    Account,
    AccountSubscription,
    CheckoutSession,
    Company,
    MailLog,
    Plan,
    PlanFeature,
    PlanVersion,
    Role,
    SubscriptionEvent,
    SubscriptionItem,
    TrialHistory,
    UsageBucket,
    User,
    UserCompany,
)
from powererp.models.billing import LIVE_TIER_STATUSES
from powererp.modules.auth.service import NO_PASSWORD

Row = dict[str, Any]
SUBS = cast(Table, AccountSubscription.__table__)
TRIALS = cast(Table, TrialHistory.__table__)
BUCKETS = cast(Table, UsageBucket.__table__)
MEMBERS = cast(Table, UserCompany.__table__)
LIVE_TIER = and_(SUBS.c.kind.in_(("tier", "trial")), SUBS.c.status.in_(LIVE_TIER_STATUSES))


def _row(r: Any) -> Row:
    return dict(r._mapping)


class TrialRepository:
    @staticmethod
    def _s() -> Any:
        return database.current()

    # ------------------------------------------------------------ companies and accounts
    def lock_company(self, account_id: int, company_id: int) -> Row | None:
        """The company row, locked until the end of the transaction (two trial starts run one after the other)."""
        q = (
            select(Company.id, Company.account_id, Company.name, Company.code)
            .where(Company.id == company_id, Company.account_id == account_id)
            .with_for_update()
        )
        r = self._s().execute(q).first()
        return _row(r) if r is not None else None

    def company(self, company_id: int) -> Row | None:
        r = (
            self._s()
            .execute(select(Company.id, Company.account_id, Company.name, Company.code).where(Company.id == company_id))
            .first()
        )
        return _row(r) if r is not None else None

    def account(self, account_id: int) -> Row | None:
        r = (
            self._s()
            .execute(
                select(
                    Account.id, Account.name, Account.status, Account.lang, Account.created_at, Account.purge_after
                ).where(Account.id == account_id)
            )
            .first()
        )
        return _row(r) if r is not None else None

    # ------------------------------------------------------------ plans
    def trial_plan(self) -> Row | None:
        """The tier the trial gives (trial_eligible, trial_days > 0, active) with its published version."""
        q = (
            select(
                Plan.id,
                Plan.code,
                Plan.name_en,
                Plan.name_fr,
                Plan.trial_days,
                PlanVersion.id.label("version_id"),
            )
            .join(PlanVersion, and_(PlanVersion.plan_id == Plan.id, PlanVersion.status == "published"))
            .where(Plan.kind == "tier", Plan.trial_eligible.is_(True), Plan.trial_days > 0, Plan.active.is_(True))
            .order_by(Plan.tier_rank, Plan.id)
            .limit(1)
        )
        r = self._s().execute(q).first()
        return _row(r) if r is not None else None

    def free_plan(self) -> Row | None:
        """The Free tier (tier_rank 0) with its published version (version_id None when it has none)."""
        q = (
            select(
                Plan.id,
                Plan.code,
                Plan.name_en,
                Plan.name_fr,
                PlanVersion.id.label("version_id"),
            )
            .outerjoin(PlanVersion, and_(PlanVersion.plan_id == Plan.id, PlanVersion.status == "published"))
            .where(Plan.kind == "tier", Plan.tier_rank == 0)
            .order_by(Plan.id)
            .limit(1)
        )
        r = self._s().execute(q).first()
        return _row(r) if r is not None else None

    def plan(self, plan_id: int) -> Row | None:
        r = (
            self._s()
            .execute(select(Plan.id, Plan.code, Plan.name_en, Plan.name_fr, Plan.tier_rank).where(Plan.id == plan_id))
            .first()
        )
        return _row(r) if r is not None else None

    def published_version(self, plan_id: int) -> int | None:
        return cast(
            "int | None",
            self._s().scalar(
                select(PlanVersion.id).where(PlanVersion.plan_id == plan_id, PlanVersion.status == "published")
            ),
        )

    def version_features(self, version_id: int | None) -> dict[str, int | None]:
        if version_id is None:
            return {}
        rows = self._s().execute(
            select(PlanFeature.feature_key, PlanFeature.value).where(PlanFeature.plan_version_id == version_id)
        )
        return {r.feature_key: r.value for r in rows}

    # ------------------------------------------------------------ subscriptions
    def live_tier(self, company_id: int, lock: bool = False) -> Row | None:
        """The live tier / trial subscription of the company (one at most) with its plan's rank."""
        q = (
            select(SUBS, Plan.tier_rank.label("tier_rank"))
            .join(Plan, Plan.id == SUBS.c.plan_id)
            .where(SUBS.c.company_id == company_id, LIVE_TIER)
        )
        if lock:
            q = q.with_for_update(of=SUBS)
        r = self._s().execute(q).first()
        return _row(r) if r is not None else None

    def subscription(self, sub_id: int) -> Row | None:
        r = self._s().execute(select(SUBS).where(SUBS.c.id == sub_id)).first()
        return _row(r) if r is not None else None

    def trial_subscription(self, company_id: int, lock: bool = False) -> Row | None:
        """The latest trial subscription of the company (any status)."""
        q = (
            select(SUBS)
            .where(SUBS.c.company_id == company_id, SUBS.c.kind == "trial")
            .order_by(SUBS.c.id.desc())
            .limit(1)
        )
        r = self._s().execute(q.with_for_update() if lock else q).first()
        return _row(r) if r is not None else None

    def add_subscription(self, values: Row) -> int:
        return int(self._s().execute(insert(SUBS).values(**values).returning(SUBS.c.id)).scalar_one())

    def end_subscription(self, sub_id: int, status: str, ended_at: datetime, now: datetime) -> None:
        self._s().execute(
            update(SUBS).where(SUBS.c.id == sub_id).values(status=status, ended_at=ended_at, updated_at=now)
        )

    def add_event(self, values: Row) -> None:
        self._s().execute(insert(SubscriptionEvent).values(**values))

    def seat_items(self, company_id: int, sub_id: int) -> int:
        """The extra seats bought with the subscription (its seat item)."""
        return int(
            self._s().scalar(
                select(func.coalesce(func.sum(SubscriptionItem.quantity), 0)).where(
                    SubscriptionItem.company_id == company_id,
                    SubscriptionItem.subscription_id == sub_id,
                    SubscriptionItem.purpose == "seat",
                )
            )
            or 0
        )

    def open_checkout(self, company_id: int, now: datetime) -> bool:
        q = select(CheckoutSession.id).where(
            CheckoutSession.company_id == company_id,
            CheckoutSession.status == "open",
            or_(CheckoutSession.expires_at.is_(None), CheckoutSession.expires_at > now),
        )
        return self._s().execute(q.limit(1)).first() is not None

    # ------------------------------------------------------------ trial history and buckets
    def trial(self, company_id: int, lock: bool = False) -> Row | None:
        q = select(TRIALS).where(TRIALS.c.company_id == company_id)
        r = self._s().execute(q.with_for_update() if lock else q).first()
        return _row(r) if r is not None else None

    def add_trial(self, values: Row) -> None:
        self._s().execute(insert(TRIALS).values(**values))

    def set_trial(self, company_id: int, values: Row) -> None:
        self._s().execute(update(TRIALS).where(TRIALS.c.company_id == company_id).values(**values))

    def running_trials(self) -> list[Row]:
        """Every trial not ended yet, across the companies (the job, as the owner)."""
        q = select(TRIALS.c.company_id, TRIALS.c.account_id, TRIALS.c.ends_at).where(TRIALS.c.ended_at.is_(None))
        return [_row(r) for r in self._s().execute(q.order_by(TRIALS.c.ends_at, TRIALS.c.company_id))]

    def add_bucket(self, values: Row) -> None:
        self._s().execute(insert(BUCKETS).values(**values))

    def bucket(self, company_id: int, meter: str, source: str, period_start: datetime) -> Row | None:
        q = select(BUCKETS).where(
            BUCKETS.c.company_id == company_id,
            BUCKETS.c.meter == meter,
            BUCKETS.c.source == source,
            BUCKETS.c.period_start == period_start,
        )
        r = self._s().execute(q).first()
        return _row(r) if r is not None else None

    # ------------------------------------------------------------ seats
    def owner_id(self, account_id: int) -> int | None:
        """The owner of the account (0040 §16, wave 6): accounts.owner_user_id while it is an active user of the
        account with an active administrator role; else (not stored yet, or that user is gone) its oldest active user
        with an administrator role (the one who signed up), as before the column."""
        admin = (
            select(User.id)
            .join(Role, Role.id == User.role_id)
            .where(
                User.account_id == account_id,
                User.active.is_(True),
                User.deleted_at.is_(None),
                Role.is_admin.is_(True),
                Role.active.is_(True),
            )
        )
        stored = admin.join(Account, Account.owner_user_id == User.id).where(Account.id == account_id)
        found = self._s().scalar(stored)
        if found is not None:
            return int(found)
        return cast("int | None", self._s().scalar(admin.order_by(User.id).limit(1)))

    def lock_account(self, account_id: int) -> bool:
        """The account row, locked until the end of the transaction (two owner transfers run one after the other)."""
        q = select(Account.id).where(Account.id == account_id).with_for_update()
        return self._s().execute(q).first() is not None

    def owner_candidate(self, account_id: int, user_id: int) -> Row | None:
        """A user of the account (None: another account's, deleted or unknown) with whether it may own the account:
        active, an active administrator role, and a password it signs in with (not an invitation still open)."""
        q = (
            select(
                User.id,
                User.username,
                User.name,
                User.active,
                User.password_hash,
                Role.is_admin,
                Role.active.label("role_active"),
            )
            .join(Role, Role.id == User.role_id)
            .where(User.id == user_id, User.account_id == account_id, User.deleted_at.is_(None))
        )
        r = self._s().execute(q).first()
        if r is None:
            return None
        row = _row(r)
        pw = str(row.pop("password_hash") or "")
        row["eligible"] = bool(
            row["active"] and row.pop("is_admin") and row.pop("role_active") and pw and not pw.startswith(NO_PASSWORD)
        )
        return row

    def set_owner(self, account_id: int, user_id: int) -> None:
        self._s().execute(update(Account).where(Account.id == account_id).values(owner_user_id=user_id))

    def user_brief(self, user_id: int | None) -> Row | None:
        """{userId, name} of a user (the owner shown on My plan), None when there is none."""
        if user_id is None:
            return None
        r = self._s().execute(select(User.id, User.name, User.username).where(User.id == user_id)).first()
        return {"userId": int(r.id), "name": r.name or r.username} if r is not None else None

    def members(self, account_id: int, company_id: int) -> list[Row]:
        """The internal members of the company: active users of the account that work in every company or have a row
        of user_companies for it, with their seat (a user of every company without a row: an active seat)."""
        m = MEMBERS.alias("m")
        q = (
            select(
                User.id.label("user_id"),
                User.username,
                User.name,
                User.email,
                User.last_login,
                User.all_companies,
                m.c.kind,
                m.c.seat_state,
                m.c.suspended_reason,
            )
            .select_from(User)
            .outerjoin(m, and_(m.c.user_id == User.id, m.c.company_id == company_id))
            .where(
                User.account_id == account_id,
                User.active.is_(True),
                User.deleted_at.is_(None),
                or_(User.all_companies.is_(True), m.c.user_id.is_not(None)),
                or_(m.c.kind.is_(None), m.c.kind == "internal"),
            )
        )
        out = []
        for r in self._s().execute(q):
            row = _row(r)
            row["seat_state"] = row["seat_state"] or "active"
            row["suspended_reason"] = row["suspended_reason"] or ""
            out.append(row)
        return out

    def set_seats(
        self, account_id: int, company_id: int, user_ids: Iterable[int], state: str, reason: str, every: set[int]
    ) -> None:
        """The seat of these users in the company: `state` (suspended with its reason, or active). A user of every
        company (`every`) without a row gets one (all branches): its seat is kept there."""
        ids = list(user_ids)
        if not ids:
            return
        s = self._s()
        have = set(
            s.scalars(select(MEMBERS.c.user_id).where(MEMBERS.c.company_id == company_id, MEMBERS.c.user_id.in_(ids)))
        )
        new = [u for u in ids if u not in have and u in every]
        if new:
            s.execute(
                insert(MEMBERS),
                [{"account_id": account_id, "user_id": u, "company_id": company_id, "all_branches": True} for u in new],
            )
        s.execute(
            update(MEMBERS)
            .where(MEMBERS.c.company_id == company_id, MEMBERS.c.user_id.in_(ids))
            .values(seat_state=state, suspended_reason=reason if state == "suspended" else "")
        )

    def end_sessions(self, user_ids: Iterable[int]) -> None:
        """Every session of these users ends (a suspended seat signs out at its next request)."""
        ids = list(user_ids)
        if ids:
            self._s().execute(update(User).where(User.id.in_(ids)).values(session_version=User.session_version + 1))

    def admin_contacts(self, account_id: int) -> list[Row]:
        """The active administrators of the account with an e-mail (owner first): who gets the account notices."""
        q = (
            select(User.id, User.email, User.lang)
            .join(Role, Role.id == User.role_id)
            .where(
                User.account_id == account_id,
                User.active.is_(True),
                User.deleted_at.is_(None),
                Role.is_admin.is_(True),
                User.email != "",
            )
            .order_by(User.id)
        )
        return [_row(r) for r in self._s().execute(q)]

    # ------------------------------------------------------------ the inactivity purge clock
    def account_activity(self) -> list[Row]:
        """Every account in use (not closing nor closed, not the demo) with its last member login (null: none yet),
        its creation and its purge day. A closing account keeps the purge day of its closure (0038)."""
        last = (
            select(func.max(User.last_login))
            .where(User.account_id == Account.id, User.deleted_at.is_(None))
            .correlate(Account)
            .scalar_subquery()
        )
        q = select(
            Account.id, Account.name, Account.lang, Account.created_at, Account.purge_after, last.label("last_login")
        ).where(Account.status.notin_(("closing", "closed")), Account.is_demo.is_(False))
        return [_row(r) for r in self._s().execute(q.order_by(Account.id))]

    def set_purge_after(self, account_id: int, day: Any) -> None:
        """The inactivity purge day. Never of an account closing or closed (its date is the closing's), also when it was
        closed after the job read it."""
        q = update(Account).where(Account.id == account_id, Account.status.notin_(("closing", "closed")))
        self._s().execute(q.values(purge_after=day))

    def notices_sent(self, account_id: int, kind: str, since: datetime) -> int:
        """Mails of this kind sent to the account since then (mail_log: kept 90 days)."""
        return int(
            self._s().scalar(
                select(func.count())
                .select_from(MailLog)
                .where(
                    MailLog.account_id == account_id,
                    MailLog.kind == kind,
                    MailLog.status == "sent",
                    MailLog.at >= since,
                )
            )
            or 0
        )
