"""The customers table (a Store) with what customers v2 adds (docs/decisions/0041 section 2.2, migration 0056):

- the contacts keep their uid: a contact that comes back on save (same cUid) is updated in place (its row id, which the
  personal-data screens name, stays), the others are deleted, the new ones inserted with a new UUID;
- the alias lInvoices of lBilling (one release): a row that still says lInvoices (an older JSON, a demo dataset)
  is read as lBilling;
- the rows loaded as they are (replace_all: the demo data, an older JSON) get what a save computes: the status from
  lActive when they have none, the currency of the company when they have none, the normalized e-mail and name;
- the duplicate candidates of an e-mail / name: the same normalized e-mail (the customer's or one of its contacts'),
  or a normalized name with a trigram similarity >= NAME_SIMILARITY (pg_trgm, the GIN index ix_customers_name_trgm).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import and_, delete, exists, false, func, insert, literal, or_, select, update

from powererp import database
from powererp.store import Store, Where, ci

from .normalize import normalize_business_no, normalize_email, normalize_name, normalize_phone

Row = dict[str, Any]

NAME_SIMILARITY = 0.6  # docs/decisions/0041 section 2.4 (QA-01)
CONTACTS = "contacts"


def new_uid() -> str:
    return str(uuid.uuid4())


def upgrade_contact(line: Row) -> Row:
    """A contact line with lBilling read from its alias lInvoices when it has no lBilling (one release)."""
    if "lBilling" not in line and "lInvoices" in line:
        return {**line, "lBilling": line["lInvoices"]}
    return line


class CustomerStore(Store):
    def __init__(self, company_currency: Callable[[], str] | None = None) -> None:
        super().__init__("customers")
        self.company_currency = company_currency or (lambda: "CAD")

    def _line_values(self, key, ln):
        if key == CONTACTS:
            ln = upgrade_contact(ln)
            if not str(ln.get("cUid") or "").strip():
                ln = {**ln, "cUid": new_uid()}
        return super()._line_values(key, ln)

    def _write_lines(self, s, parent_id, row, replace=True):
        if not replace or CONTACTS not in row:
            super()._write_lines(s, parent_id, row, replace)
            return
        # every other child list as before; the contacts matched by uid
        super()._write_lines(s, parent_id, {k: v for k, v in row.items() if k != CONTACTS}, replace)
        lt, cols, _schema = self.children[CONTACTS]
        current = {u: i for i, u in s.execute(select(lt.c.id, cols["cUid"]).where(lt.c.parent_id == parent_id))}
        lines = [{**upgrade_contact(ln)} for ln in row.get(CONTACTS) or []]
        kept = {current[ln["cUid"]] for ln in lines if ln.get("cUid") in current}
        gone = [i for i in current.values() if i not in kept]
        if gone:
            s.execute(delete(lt).where(lt.c.id.in_(gone)))
        seen: set[str] = set()
        for no, ln in enumerate(lines, 1):
            uid = str(ln.get("cUid") or "")
            values = {"line_no": no, **self._line_values(CONTACTS, ln)}
            if uid in current and uid not in seen:
                seen.add(uid)
                s.execute(update(lt).where(lt.c.id == current[uid]).values(**values))
            else:
                if uid in seen:  # the same uid twice in one list: the second one is a new contact
                    values[cols["cUid"].name] = new_uid()
                s.execute(insert(lt).values(parent_id=parent_id, **values))

    def replace_all(self, rows):
        rows = list(rows or [])
        currency = (self.company_currency() or "CAD").upper() if rows else "CAD"
        super().replace_all(
            [
                {
                    **r,
                    "cStatus": r.get("cStatus") or ("active" if r.get("lActive", True) else "archived"),
                    "cCurrency": r.get("cCurrency") or currency,
                    "cEmailNorm": normalize_email(r.get("cEmail")),
                    "cNameNorm": normalize_name(r.get("cName")),
                    "cPhoneNorm": normalize_phone(r.get("cPhone")),
                    "cBusinessNoNorm": normalize_business_no(r.get("cBusinessNo")),
                    CONTACTS: [upgrade_contact(c) for c in r.get(CONTACTS) or []],
                }
                for r in rows
            ]
        )

    def uid_owner(self, uid: str) -> str | None:
        """The code of the customer (of the company) a contact uid belongs to, else None."""
        lt, cols, _schema = self.children[CONTACTS]
        q = (
            select(self.cols["cCode"])
            .select_from(self.t.join(lt, lt.c.parent_id == self.t.c.id))
            .where(*self._scope(), cols["cUid"] == uid)
        )
        return database.current().scalar(q)

    def duplicates(
        self, email_norm: str, name_norm: str, exclude: str = "", scope: Where | None = None, limit: int = 20
    ) -> list[Row]:
        """The customers (not merged) with this normalized e-mail (theirs or a contact's) or a similar name:
        [{cCode, cName, cEmail, cStatus, cSalesperson, lEmail, lName, dScore}], best first."""
        t, c = self.t, self.cols
        lt, lcols, _schema = self.children[CONTACTS]
        email_hit: Any = false()
        if email_norm:
            contact = exists().where(lt.c.parent_id == t.c.id, func.lower(lcols["cEmail"]) == email_norm)
            email_hit = or_(c["cEmailNorm"] == email_norm, contact)
        score: Any = func.similarity(c["cNameNorm"], name_norm) if name_norm else literal(0.0)
        name_hit: Any = and_(c["cNameNorm"].op("%")(name_norm), score >= NAME_SIMILARITY) if name_norm else false()
        by_email, by_score = email_hit.label("email_hit"), score.label("score")
        q = select(
            c["cCode"],
            c["cName"],
            c["cEmail"],
            c["cStatus"],
            c["cSalesperson"],
            by_email,
            name_hit.label("name_hit"),
            by_score,
        ).where(*self._scope(), or_(email_hit, name_hit), c["cMergedInto"] == "")
        if exclude:
            q = q.where(ci(c["cCode"]) != exclude.lower())
        if scope is not None:
            q = q.where(*scope(c))
        q = q.order_by(by_email.desc(), by_score.desc(), c["cCode"]).limit(limit)  # by label: never a constant
        return [
            {
                "cCode": r.code,
                "cName": r.name,
                "cEmail": r.email,
                "cStatus": r.status,
                "cSalesperson": r.salesperson,
                "lEmail": bool(r.email_hit),
                "lName": bool(r.name_hit),
                "dScore": f"{float(r.score or 0):.2f}",
            }
            for r in database.current().execute(q)
        ]

    def external_id_owner(self, external_id: str) -> str | None:
        """The code of the customer with this external id (ignoring case), else None."""
        q = select(self.cols["cCode"]).where(*self._scope(), ci(self.cols["cExternalId"]) == external_id.lower())
        return database.current().scalar(q.limit(1))

    def active_contacts(self) -> int:
        """What the Free plan's limit `limit.contacts` counts of the customers that are not archived, in the company:
        each one's contacts, and 1 for a customer without contact (the customer itself counts: client answer, 0040
        wave 5 notes); with the open leads that have no customer (docs/decisions/0041 section 2.2)."""
        lt = self.children[CONTACTS][0]
        per = select(lt.c.parent_id, func.count().label("n")).group_by(lt.c.parent_id).subquery()
        q = (
            select(func.coalesce(func.sum(func.greatest(1, func.coalesce(per.c.n, 0))), 0))
            .select_from(self.t.outerjoin(per, per.c.parent_id == self.t.c.id))
            .where(*self._scope(), self.cols["lActive"].is_(True))
        )
        return int(database.current().scalar(q) or 0)
