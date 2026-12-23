"""The tables of the sign-up (docs/decisions/0038 section 4, 0040 section 4): the requests waiting for their e-mail
link, and the rows a verification creates (account, company, main branch, roles, owner, membership, Free
subscription). Everything in the request's transaction (database.current())."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from powererp import database
from powererp.core.security import reserved_username
from powererp.models import (
    Account,
    AccountSubscription,
    Branch,
    Company,
    Plan,
    PlanVersion,
    SignupRequest,
    SubscriptionEvent,
    User,
    UserCompany,
)
from powererp.models.core import ADMIN_ROLE
from powererp.modules.auth.roles import create_account_roles

Row = dict[str, Any]
FREE_PLAN = "FREE"
LIVE = ("trialing", "active", "past_due", "unpaid")
USERNAME_CHARS = re.compile(r"[^a-z0-9._-]+")


def code_of(name: str) -> str:
    """The code of the sign-up's company (and of its main branch, as the Companies screen does): the letters and
    digits of its name, without accents, upper case, 10 at most ("Érablière Nord inc." -> "ERABLIEREN"); "CO" when
    none is left."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "", plain).upper()[:10] or "CO"


def username_of(email: str) -> str:
    """The user name of the owner: the local part of the e-mail, lower case, [a-z0-9._-] (its sign-in is the e-mail;
    the name only shows in the lists). "owner" when nothing is left or the name is reserved."""
    name = USERNAME_CHARS.sub("", email.split("@", 1)[0].lower())[:80]
    return "owner" if not name or reserved_username(name) else name


class SignupRepository:
    @staticmethod
    def _s() -> Session:
        return database.current()

    # ---------------------------------------------------------------- requests
    def add_request(self, row: Row) -> int:
        req = SignupRequest(**row)
        s = self._s()
        s.add(req)
        s.flush()
        return int(req.id)

    def links_since(self, email: str, since: datetime) -> int:
        """The links mailed to this address since then (requests and resends: one row each)."""
        return int(
            self._s().scalar(
                select(func.count())
                .select_from(SignupRequest)
                .where(func.lower(SignupRequest.email) == email.lower(), SignupRequest.created_at >= since)
            )
            or 0
        )

    def latest_pending(self, email: str, now: datetime) -> SignupRequest | None:
        """The newest request of this address that is neither used nor expired."""
        return self._s().scalar(
            select(SignupRequest)
            .where(
                func.lower(SignupRequest.email) == email.lower(),
                SignupRequest.used_at.is_(None),
                SignupRequest.expires_at > now,
            )
            .order_by(SignupRequest.id.desc())
            .limit(1)
        )

    def by_token(self, digest: str) -> SignupRequest | None:
        """The request of this token, locked: two verifications of one link wait for each other."""
        return self._s().scalar(select(SignupRequest).where(SignupRequest.token_hash == digest).with_for_update())

    def spend_others(self, email: str, keep_id: int, now: datetime) -> None:
        """The other open links of this address stop working once one is verified."""
        s = self._s()
        for r in s.scalars(
            select(SignupRequest).where(
                func.lower(SignupRequest.email) == email.lower(),
                SignupRequest.id != keep_id,
                SignupRequest.used_at.is_(None),
            )
        ):
            r.used_at = now

    @staticmethod
    def purge(before: datetime) -> int:
        """Requests created before then (7 days: decision 0038 §4), in their own transaction."""
        with database.session_scope() as s:
            return int(s.execute(delete(SignupRequest).where(SignupRequest.created_at < before)).rowcount or 0)

    # ---------------------------------------------------------------- users
    def verified_user(self, email: str) -> User | None:
        """The user who signs in with this e-mail (verified, not deleted), of any account."""
        return self._s().scalar(
            select(User)
            .where(
                func.lower(User.email) == email.lower(),
                User.email_verified_at.is_not(None),
                User.deleted_at.is_(None),
            )
            .limit(1)
        )

    def user(self, user_id: int) -> User | None:
        return self._s().get(User, user_id)

    def result(self, user_id: int) -> Row | None:
        """{account, company, branch, user} of an owner made by a verification: its account, the first company of the
        account (the sign-up's) and that company's main branch."""
        s = self._s()
        u = s.get(User, user_id)
        if u is None or u.deleted_at is not None:
            return None
        a = s.get(Account, u.account_id)
        c = s.scalar(select(Company).where(Company.account_id == u.account_id).order_by(Company.id).limit(1))
        if a is None or c is None:
            return None
        b = s.scalar(select(Branch).where(Branch.company_id == c.id, Branch.is_main.is_(True)))
        return {
            "account": {"id": int(a.id), "name": a.name, "status": a.status},
            "company": {"id": int(c.id), "code": c.code, "name": c.name},
            "branch": {"id": int(b.id), "code": b.code, "name": b.name} if b is not None else None,
            "user": {"id": int(u.id), "username": u.username, "name": u.name, "email": u.email},
            "onboarding": {"step": c.onboarding_step},
            "_session_version": int(u.session_version or 0),
            "_active": bool(u.active),
        }

    # ---------------------------------------------------------------- the verification
    def create_owner(self, req: SignupRequest, values: Row, now: datetime) -> Row:
        """Account, company (onboarding at its first step), main branch, roles ADMIN / USER, the owner (verified,
        every company, membership with an active seat, stored as accounts.owner_user_id) and the company's Free subscription with its event
        free_started. Returns {account_id, company_id, branch_id, user_id}. values: company_name, province, timezone,
        lang, branch_name, name, email, marketing (bool)."""
        s = self._s()
        account = Account(name=values["company_name"], lang=values["lang"], billing_email=values["email"])
        s.add(account)
        s.flush()
        company = Company(
            account_id=account.id,
            code=code_of(values["company_name"]),
            name=values["company_name"],
            province=values["province"],
            currency="CAD",
            timezone=values["timezone"],
            country="CA",
            lang=values["lang"],
            onboarding_step="company",
            billing_email=values["email"],
        )
        s.add(company)
        s.flush()
        branch = Branch(
            company_id=company.id,
            code=company.code,
            name=values["branch_name"],
            province=values["province"],
            is_main=True,
        )
        s.add(branch)
        s.flush()
        roles = create_account_roles(s, int(account.id), by="signup")
        user = User(
            account_id=account.id,
            username=username_of(values["email"]),
            name=values["name"],
            email=values["email"],
            role_id=roles[ADMIN_ROLE],
            all_companies=True,
            lang=values["lang"],
            active=True,
            password_hash=req.password_hash,
            email_verified_at=now,
            marketing_consent_at=now if values["marketing"] else None,
            default_branch_id=branch.id,
        )
        s.add(user)
        s.flush()
        account.owner_user_id = user.id  # the stored owner (0040 §16, wave 6): trial, seats, owner transfer
        s.add(
            UserCompany(
                account_id=account.id,
                user_id=user.id,
                company_id=company.id,
                all_branches=True,
                kind="internal",
                seat_state="active",
            )
        )
        self.start_free(int(account.id), int(company.id), user.username, now)
        return {
            "account_id": int(account.id),
            "company_id": int(company.id),
            "branch_id": int(branch.id),
            "user_id": int(user.id),
        }

    def start_free(self, account_id: int, company_id: int, by: str, now: datetime) -> int:
        """The Free subscription of a company (decision 0040 §4), unless it already has a live tier or trial (one per
        company: the same row on a repeat). Pinned to the published FREE version of the registry seed
        (powererp/seed/registry.py), as the seed pins the rows of the 0052 backfill; unpinned (plan_version_id null:
        it follows the published version) only when none is published. Returns its id."""
        s = self._s()
        found = s.scalar(
            select(AccountSubscription.id).where(
                AccountSubscription.company_id == company_id,
                AccountSubscription.kind.in_(("tier", "trial")),
                AccountSubscription.status.in_(LIVE),
            )
        )
        if found is not None:
            return int(found)
        plan = s.scalar(select(Plan).where(Plan.code == FREE_PLAN, Plan.kind == "tier"))
        if plan is None:
            raise RuntimeError("PowerERP: no FREE plan (migration 0052 creates it)")
        version = s.scalar(
            select(PlanVersion.id).where(PlanVersion.plan_id == plan.id, PlanVersion.status == "published").limit(1)
        )
        sub = AccountSubscription(
            account_id=account_id,
            company_id=company_id,
            plan_id=plan.id,
            plan_version_id=version,
            plan_price_id=None,
            plan_code=plan.code,
            plan_name_en=plan.name_en,
            plan_name_fr=plan.name_fr,
            modules=[],
            limits={},
            interval_unit="month",
            interval_count=1,
            amount=0,
            currency="CAD",
            status="active",
            source="free",
            kind="tier",
            current_period_start=now,
            created_by=by[:80],
            created_at=now,
            updated_at=now,
        )
        s.add(sub)
        s.flush()
        s.add(
            SubscriptionEvent(
                subscription_id=sub.id,
                account_id=account_id,
                company_id=company_id,
                at=now,
                event="free_started",
                to_status="active",
                by=by[:80],
                details={"source": "signup"},
            )
        )
        s.flush()
        return int(sub.id)


__all__ = ["FREE_PLAN", "SignupRepository", "code_of", "username_of"]
