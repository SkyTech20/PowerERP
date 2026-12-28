"""The companies, branches and mail settings of an account (docs/decisions/0038), in SQLAlchemy Core.

companies and branches are read across the companies of an account (they are not under row-level security, 0038
section 2): every query here is filtered by the account (a company) or by the account of the branch's company. The
mail settings are a company's (company_mail_settings, under row-level security): the service reads and writes them
inside tenant.use(<company>). Every call uses the session of the current request (powererp.database.current()).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, delete, exists, func, insert, select, update

from powererp import database
from powererp.core import tenant
from powererp.database import Base
from powererp.models import Account, Branch, Company, CompanyMailSettings

Row = dict[str, Any]
COMPANIES = cast(Table, Company.__table__)
BRANCHES = cast(Table, Branch.__table__)
MAIL_SETTINGS = cast(Table, CompanyMailSettings.__table__)

# Tables whose branch_id goes away with the branch (their FK cascades): not a use that blocks a delete
CASCADED = frozenset({"branches", "user_branches"})


def _row(r: Any) -> Row:
    return dict(r._mapping)


class CompanyRepository:
    # ---------------------------------------------------------- account
    def lock_account(self, account_id: int) -> None:
        """SELECT ... FOR UPDATE of the account until the end of the transaction: two creations at once are checked
        against the limits one after the other (docs/decisions/0038 section 5)."""
        database.current().execute(select(Account.id).where(Account.id == account_id).with_for_update())

    # ---------------------------------------------------------- companies
    def companies(self, account_id: int) -> list[Row]:
        t = COMPANIES
        q = select(t).where(t.c.account_id == account_id).order_by(func.lower(t.c.code), t.c.id)
        return [_row(r) for r in database.current().execute(q)]

    def company(self, account_id: int, company_id: int, lock: bool = False) -> Row | None:
        t = COMPANIES
        q = select(t).where(t.c.account_id == account_id, t.c.id == company_id)
        # NO KEY UPDATE: the documents of the company (their foreign key) do not wait for a save of its form
        r = database.current().execute(q.with_for_update(key_share=True) if lock else q).first()
        return _row(r) if r is not None else None

    def company_code_taken(self, account_id: int, code: str, exclude_id: int | None = None) -> bool:
        t = COMPANIES
        q = select(t.c.id).where(t.c.account_id == account_id, func.lower(t.c.code) == code.lower())
        if exclude_id is not None:
            q = q.where(t.c.id != exclude_id)
        return database.current().execute(q.limit(1)).first() is not None

    def insert_company(self, account_id: int, values: Mapping[str, Any]) -> int:
        t = COMPANIES
        q = insert(t).values(account_id=account_id, **values).returning(t.c.id)
        return int(database.current().execute(q).scalar_one())

    def update_company(self, company_id: int, values: Mapping[str, Any]) -> None:
        t = COMPANIES
        database.current().execute(update(t).where(t.c.id == company_id).values(**values))

    def count_active_companies(self, account_id: int) -> int:
        t = COMPANIES
        q = select(func.count()).select_from(t).where(t.c.account_id == account_id, t.c.active.is_(True))
        return int(database.current().scalar(q) or 0)

    # ---------------------------------------------------------- branches
    def _branches(self) -> Any:
        b, c = BRANCHES, COMPANIES
        return b, c, select(b).join(c, c.c.id == b.c.company_id)

    def branches(self, account_id: int, company_id: int | None = None, active: bool | None = None) -> list[Row]:
        """The branches of the account (of one of its companies), by company and code."""
        b, c, q = self._branches()
        q = q.where(c.c.account_id == account_id)
        if company_id is not None:
            q = q.where(b.c.company_id == company_id)
        if active is not None:
            q = q.where(b.c.active.is_(active))
        q = q.order_by(b.c.company_id, func.lower(b.c.code), b.c.id)
        return [_row(r) for r in database.current().execute(q)]

    def branch(self, account_id: int, branch_id: int, lock: bool = False) -> Row | None:
        """The branch when its company belongs to the account (another account's: None, a 404)."""
        b, c, q = self._branches()
        q = q.where(c.c.account_id == account_id, b.c.id == branch_id)
        r = database.current().execute(q.with_for_update(of=b) if lock else q).first()
        return _row(r) if r is not None else None

    def branch_code_taken(self, company_id: int, code: str, exclude_id: int | None = None) -> bool:
        b = BRANCHES
        q = select(b.c.id).where(b.c.company_id == company_id, func.lower(b.c.code) == code.lower())
        if exclude_id is not None:
            q = q.where(b.c.id != exclude_id)
        return database.current().execute(q.limit(1)).first() is not None

    def main_branch(self, company_id: int) -> Row | None:
        b = BRANCHES
        r = database.current().execute(select(b).where(b.c.company_id == company_id, b.c.is_main.is_(True))).first()
        return _row(r) if r is not None else None

    def insert_branch(self, company_id: int, values: Mapping[str, Any]) -> int:
        b = BRANCHES
        q = insert(b).values(company_id=company_id, **values).returning(b.c.id)
        return int(database.current().execute(q).scalar_one())

    def update_branch(self, branch_id: int, values: Mapping[str, Any]) -> None:
        b = BRANCHES
        database.current().execute(update(b).where(b.c.id == branch_id).values(**values))

    def clear_main(self, company_id: int) -> None:
        """The company's main branch is no longer main (another one becomes it: one main per company)."""
        b = BRANCHES
        s = database.current()
        main = update(b).where(b.c.company_id == company_id, b.c.is_main.is_(True))
        s.execute(main.values(is_main=False, version=b.c.version + 1))

    def delete_branch(self, branch_id: int) -> None:
        b = BRANCHES
        database.current().execute(delete(b).where(b.c.id == branch_id))

    def count_active_branches(self, account_id: int) -> int:
        b, c = BRANCHES, COMPANIES
        q = (
            select(func.count())
            .select_from(b.join(c, c.c.id == b.c.company_id))
            .where(c.c.account_id == account_id, b.c.active.is_(True))
        )
        return int(database.current().scalar(q) or 0)

    def branch_in_use(self, company_id: int, branch_id: int) -> bool:
        """A row of any table with a branch_id names the branch (documents, warehouses, movements, keys...; a new
        table with a branch_id is covered without a change here). The sub-user lists go with the branch. Read as the
        branch's company (tenant.use): the documents are under row-level security, and the branch may be of another
        company of the account than the one of the request."""
        s = database.current()
        with tenant.use(company_id):
            for table in _branch_tables():
                cond = [table.c.branch_id == branch_id]
                if "company_id" in table.c:  # the index of the composite FK, and the company of the branch only
                    cond.append(table.c.company_id == company_id)
                if s.execute(select(exists().where(*cond))).scalar():
                    return True
        return False

    def doc_prefix(self, branch_id: int) -> str:
        b = BRANCHES
        return str(database.current().scalar(select(b.c.doc_prefix).where(b.c.id == branch_id)) or "")

    # ---------------------------------------------------------- mail settings
    def mail_settings(self, company_id: int) -> Row | None:
        t = MAIL_SETTINGS
        r = database.current().execute(select(t).where(t.c.company_id == company_id)).first()
        return _row(r) if r is not None else None

    def save_mail_settings(self, company_id: int, values: Mapping[str, Any], by: str, at: datetime) -> None:
        t = MAIL_SETTINGS
        s = database.current()
        found = s.execute(select(t.c.company_id).where(t.c.company_id == company_id).with_for_update()).first()
        row = {**values, "updated_at": at, "updated_by": by}
        if found is None:
            s.execute(insert(t).values(company_id=company_id, **row))
        else:
            s.execute(update(t).where(t.c.company_id == company_id).values(**row))


def _branch_tables() -> list[Table]:
    return [
        t
        for t in Base.metadata.sorted_tables
        if "branch_id" in t.c
        and t.name not in CASCADED
        and any(fk.column.table.name == "branches" for fk in t.foreign_keys)
    ]
