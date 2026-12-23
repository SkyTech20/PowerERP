"""The tables of the CRM automation (powererp/models/crm_automation.py, task C of wave W2): the company's settings, the
round robin cursors of the teams, the submissions of the public web form; and the few reads of other tables the
automation needs (the leads assigned to a member lately, the company's language, the account's administrators).

Every statement on a company table is filtered by the tenant's company (tenant.scope); the public web form works
inside tenant.use(<the company of its token>).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from powererp import database
from powererp.core import tenant
from powererp.models import Company, Role, User
from powererp.models.crm import crm_leads
from powererp.models.crm_automation import crm_assign_cursors, crm_settings, crm_web_submissions

Row = dict[str, Any]
SETTINGS_COLUMNS = (
    "assignment",
    "scoring",
    "web_enabled",
    "web_token",
    "web_team",
    "web_consent_fr",
    "web_consent_en",
    "web_rate_per_hour",
    "web_refused_notified_at",
    "updated_at",
    "updated_by",
)


# posts that are not real submissions: they count toward their own, higher cap, never the company's rate (0043)
REFUSED_OUTCOMES = ("rejected", "spam")


class AutomationRepository:
    # ------------------------------------------------------------ settings
    def settings(self, lock: bool = False) -> Row | None:
        """The company's row (None when it has none yet)."""
        t = crm_settings
        q = select(t).where(*tenant.scope(t))
        if lock:
            q = q.with_for_update()
        m = database.current().execute(q).mappings().first()
        return dict(m) if m is not None else None

    def settings_for_update(self) -> Row:
        """The company's row, created when missing, locked (the writes of the settings and the daily notice)."""
        t = crm_settings
        database.current().execute(
            pg_insert(t).values(company_id=tenant.company_id()).on_conflict_do_nothing(index_elements=[t.c.company_id])
        )
        row = self.settings(lock=True)
        assert row is not None
        return row

    def save_settings(self, values: Mapping[str, Any]) -> None:
        t = crm_settings
        clean = {k: v for k, v in values.items() if k in SETTINGS_COLUMNS}
        if clean:
            database.current().execute(update(t).where(*tenant.scope(t)).values(**clean))

    # ------------------------------------------------------------ round robin
    def cursor_for_update(self, team_ci: str) -> str:
        """The last member of the team who got a lead, its row locked until the end of the transaction (created when
        missing): two assignments to the same team at once take their turns one after the other."""
        t = crm_assign_cursors
        s = database.current()
        s.execute(
            pg_insert(t)
            .values(company_id=tenant.company_id(), team_ci=team_ci, last_user="")
            .on_conflict_do_nothing(index_elements=[t.c.company_id, t.c.team_ci])
        )
        q = select(t.c.last_user).where(*tenant.scope(t), t.c.team_ci == team_ci).with_for_update()
        return str(s.execute(q).scalar() or "")

    def set_cursor(self, team_ci: str, user: str, at: datetime) -> None:
        t = crm_assign_cursors
        database.current().execute(
            update(t).where(*tenant.scope(t), t.c.team_ci == team_ci).values(last_user=user, updated_at=at)
        )

    def assigned_since(self, users: Iterable[str], since: datetime) -> dict[str, int]:
        """{lower(user): leads assigned to the user since `since`} (the members' capacity)."""
        names = sorted({u.lower() for u in users if u})
        if not names:
            return {}
        t = crm_leads
        sp = func.lower(t.c.salesperson)
        q = (
            select(sp.label("u"), func.count(t.c.id).label("n"))
            .where(*tenant.scope(t), sp.in_(names), t.c.assigned_at >= since)
            .group_by(sp)
        )
        return {str(r["u"]): int(r["n"]) for r in database.current().execute(q).mappings()}

    def unassigned(self, team: str = "", limit: int = 500) -> list[int]:
        """The numbers of the open, active, unassigned leads (oldest first; one team, or all with "")."""
        t = crm_leads
        conds = [*tenant.scope(t), t.c.salesperson == "", t.c.status == "open", t.c.active.is_(True)]
        if team:
            conds.append(func.lower(t.c.team) == team.lower())
        q = select(t.c.no).where(*conds).order_by(t.c.created_at, t.c.id).limit(limit)
        return [int(n) for n in database.current().execute(q).scalars()]

    def set_scores(self, scores: Mapping[int, int]) -> None:
        """score of the leads (by id) whose score changed."""
        t = crm_leads
        s = database.current()
        for lead_id, score in scores.items():
            s.execute(update(t).where(*tenant.scope(t), t.c.id == lead_id).values(score=score))

    # ------------------------------------------------------------ web form submissions
    def created_with(self, key: str) -> Row | None:
        t = crm_web_submissions
        q = select(t).where(*tenant.scope(t), t.c.idem_key == key, t.c.outcome == "created")
        m = database.current().execute(q).mappings().first()
        return dict(m) if m is not None else None

    def claim(self, key: str, ip_hash: str, at: datetime) -> int | None:
        """Write a "created" submission for this key: its id, or None when one exists already (a retry; a retry sent
        at the same time waits for the first one's transaction, then finds it)."""
        t = crm_web_submissions
        q = (
            pg_insert(t)
            .values(company_id=tenant.company_id(), idem_key=key, ip_hash=ip_hash, outcome="created", created_at=at)
            .on_conflict_do_nothing(index_elements=[t.c.company_id, t.c.idem_key], index_where=t.c.outcome == "created")
            .returning(t.c.id)
        )
        found = database.current().execute(q).scalar()
        return int(found) if found is not None else None

    def record(self, key: str, ip_hash: str, outcome: str, at: datetime) -> None:
        """A submission that made no lead (spam): it counts for the rate limits."""
        t = crm_web_submissions
        database.current().execute(
            insert(t).values(
                company_id=tenant.company_id(), idem_key=key, ip_hash=ip_hash, outcome=outcome, created_at=at
            )
        )

    @staticmethod
    def record_rejected(key: str, ip_hash: str, at: datetime, purge_before: datetime) -> None:
        """A post refused by the captcha or the checks of its fields: written in its own transaction (the request's is
        rolled back with the error), so it counts for the rate limits. The company's rows older than purge_before go in
        the same transaction (a form under attack makes no lead, and its addresses must not stay past the delay)."""
        t = crm_web_submissions
        with database.session_scope() as own:
            own.execute(t.delete().where(*tenant.scope(t), t.c.created_at < purge_before))
            own.execute(
                insert(t).values(
                    company_id=tenant.company_id(), idem_key=key, ip_hash=ip_hash, outcome="rejected", created_at=at
                )
            )

    def finish(self, submission_id: int, outcome: str, lead_id: int | None = None) -> None:
        t = crm_web_submissions
        database.current().execute(
            update(t).where(*tenant.scope(t), t.c.id == submission_id).values(outcome=outcome, lead_id=lead_id)
        )

    def submissions_since(self, since: datetime, ip_hash: str | None = None, rejected: bool | None = None) -> int:
        """The submissions since `since` (of one address when ip_hash is given); rejected: True only the refused posts
        (captcha, fields) and the honeypot's spam, False all but them, None all."""
        t = crm_web_submissions
        conds = [*tenant.scope(t), t.c.created_at >= since]
        if ip_hash is not None:
            conds.append(t.c.ip_hash == ip_hash)
        if rejected is not None:
            refused = t.c.outcome.in_(REFUSED_OUTCOMES)
            conds.append(refused if rejected else ~refused)
        return int(database.current().scalar(select(func.count()).select_from(t).where(*conds)) or 0)

    def refused_since(self, since: datetime) -> tuple[int, datetime | None]:
        """(count, last) of the submissions refused since `since` (the plan's contacts full)."""
        t = crm_web_submissions
        q = select(func.count(t.c.id), func.max(t.c.created_at)).where(
            *tenant.scope(t), t.c.outcome == "refused", t.c.created_at >= since
        )
        n, last = database.current().execute(q).one()
        return int(n or 0), last

    def purge_submissions(self, before: datetime) -> None:
        t = crm_web_submissions
        database.current().execute(t.delete().where(*tenant.scope(t), t.c.created_at < before))

    # ------------------------------------------------------------ outside the CRM tables
    @staticmethod
    def company_active(company_id: int) -> bool:
        """The company exists and is active (the public form, before its tenant is set)."""
        q = select(Company.active).where(Company.id == company_id)
        return bool(database.current().execute(q).scalar())

    @staticmethod
    def company_lang() -> str:
        q = select(Company.lang).where(Company.id == tenant.company_id())
        return str(database.current().execute(q).scalar() or "fr")

    @staticmethod
    def user_lang(username: str) -> str:
        q = select(User.lang).where(
            User.account_id == tenant.account_id(),
            func.lower(User.username) == username.lower(),
            User.deleted_at.is_(None),
        )
        return str(database.current().execute(q).scalar() or "")

    @staticmethod
    def admin_contacts() -> list[Row]:
        """The active administrators of the company's account with an e-mail (the owner first)."""
        q = (
            select(User.email, User.lang)
            .join(Role, Role.id == User.role_id)
            .where(
                User.account_id == tenant.account_id(),
                User.active.is_(True),
                User.deleted_at.is_(None),
                Role.is_admin.is_(True),
                User.email != "",
            )
            .order_by(User.id)
        )
        return [dict(m) for m in database.current().execute(q).mappings()]
