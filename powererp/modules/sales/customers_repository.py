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
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import and_, delete, exists, false, func, insert, literal, or_, select, update

from powererp import database
from powererp.core.record_scope import RecordScope
from powererp.store import Store, Where, ci

from .normalize import normalize_business_no, normalize_email, normalize_name, normalize_phone

Row = dict[str, Any]

NAME_SIMILARITY = 0.6  # docs/decisions/0041 section 2.4 (QA-01)
CONTACTS = "contacts"
CONTACT_SORTS = ("cContact", "cTitle", "cPhone", "cEmail", "cCustomer", "cCustomerName")
PLACE = ("cName", "cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry")  # where an address is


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

    def ship_to_place(
        self, master: str, others: Sequence[str], place: Row, tax_group: str = "", own: Row | None = None
    ) -> str:
        """The code, among the ship-to addresses of the customer `master`, of the place a quote delivers to (`place`:
        its snapshot, with its cCode), for the quotes of the customers merged into it (`others`). The place never
        changes with a merge: an address with the same code and another place is not it. Else the address that stayed
        with a merged customer moves here, else it is written again from the snapshot (tax_group: its own taxes),
        under a free code ("SHIP-2"). own: the master's row; its first ship-to address would become the default one of
        its other documents, so its main address is written before it (HQ, the default)."""
        s = database.current()
        t, code = self.t, self.cols["cCode"]
        lt, cols, _schema = self.children["addresses"]
        names = [master.lower(), *(o.lower() for o in others)]
        ids = {c.lower(): i for c, i in s.execute(select(code, t.c.id).where(*self._scope(), ci(code).in_(names)))}
        master_id = ids[master.lower()]
        q = select(lt.c.id, lt.c.parent_id, lt.c.line_no, *(c.label(k) for k, c in cols.items()))
        rows = [
            dict(m)
            for m in s.execute(q.where(lt.c.parent_id.in_(list(ids.values()))).order_by(lt.c.line_no)).mappings()
        ]
        wanted = str(place.get("cCode") or "")

        def there(a: Row) -> bool:
            return all(str(a[k] or "") == str(place.get(k) or "") for k in PLACE)

        def by_code(found: list[Row]) -> list[Row]:
            return sorted(found, key=lambda a: a["cCode"].lower() != wanted.lower())

        here = [a for a in rows if a["parent_id"] == master_id]
        same = by_code([a for a in here if there(a)])
        left = by_code([a for a in rows if a["parent_id"] != master_id and there(a)])
        if same:
            return str(same[0]["cCode"])
        taken = {a["cCode"].lower() for a in here}
        last = max((a["line_no"] for a in here), default=0)
        if not here and own and own.get("cAddress1"):
            main: Row = {cols[k].name: str(own.get(k) or "") for k in PLACE}
            main |= {"line_no": 1, cols["lDefault"].name: True, cols["cCode"].name: "HQ"}
            s.execute(insert(lt).values(parent_id=master_id, **main))
            taken, last = {"hq"}, 1
        free, n = wanted, 2
        while free.lower() in taken:
            free, n = f"{wanted}-{n}", n + 1
        line = {"line_no": last + 1, cols["lDefault"].name: False}
        if left:
            values = {**line, "parent_id": master_id, cols["cCode"].name: free}
            s.execute(update(lt).where(lt.c.id == left[0]["id"]).values(**values))
        else:
            values = {cols[k].name: str(place.get(k) or "") for k in PLACE}
            values |= {**line, cols["cCode"].name: free, cols["cTaxGroup"].name: tax_group}
            s.execute(insert(lt).values(parent_id=master_id, **values))
        # a form open on the master would write its addresses back without this one
        s.execute(update(t).where(*self._scope(), t.c.id == master_id).values(version=t.c.version + 1))
        return free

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

    def contacts_page(
        self, q: str, customer: str, page: int, size: int, sort: str, scope: RecordScope
    ) -> tuple[int, list[Row]]:
        """(total, rows of the page) of the contacts of the customers that are neither archived nor merged, in the
        record scope (0046 D3). q: in the name, title, phones, e-mail, customer code or name; customer: its code;
        sort: one of CONTACT_SORTS, "-" in front: descending."""
        t, c = self.t, self.cols
        lt, lc, _schema = self.children[CONTACTS]
        shown = {
            "cUid": lc["cUid"],
            "cContact": lc["cName"],
            "cTitle": lc["cTitle"],
            "cPhone": lc["cPhone"],
            "cMobile": lc["cMobile"],
            "cEmail": lc["cEmail"],
            "cCustomer": c["cCode"],
            "cCustomerName": c["cName"],
            "lBilling": lc["lBilling"],
        }
        conds: list[Any] = [
            *self._scope(),
            *scope.where(c["cSalesperson"], c["cTeam"]),
            c["lActive"].is_(True),
            c["cMergedInto"] == "",
        ]
        if customer:
            conds.append(ci(c["cCode"]) == customer.lower())
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            fields = ("cContact", "cTitle", "cPhone", "cMobile", "cEmail", "cCustomer", "cCustomerName")
            conds.append(or_(*(shown[f].ilike(like, escape="\\") for f in fields)))
        source = t.join(lt, lt.c.parent_id == t.c.id)
        s = database.current()
        total = int(s.scalar(select(func.count()).select_from(source).where(*conds)) or 0)
        by = func.lower(shown[sort.lstrip("-")])
        order = (by.desc(), lt.c.id.desc()) if sort.startswith("-") else (by, lt.c.id)
        rows = s.execute(
            select(*(col.label(f) for f, col in shown.items()))
            .select_from(source)
            .where(*conds)
            .order_by(*order)
            .limit(size)
            .offset((page - 1) * size)
        )
        return total, [dict(r) for r in rows.mappings()]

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
