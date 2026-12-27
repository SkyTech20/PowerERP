"""The tables of the import, the duplicate candidates and the merge (docs/decisions/0041 §2.4, migration 0059).

ImportRepository: import_jobs and import_rows. DuplicateRepository: crm_duplicate_candidates and the searches of the
possible duplicates of a customer (same normalized e-mail, phone or NEQ / business number, or a normalized name with
a trigram similarity >= NAME_SIMILARITY) or of a lead (same e-mail or phone). MergeRepository: what a merge of
customers changes in one transaction: the merged customers archived with merged_into, their contacts and addresses
moved to the master (same rows: their ids and uids stay), and the leads, activities, messages, draft sales invoices and
open quotes that name them re-pointed. Issued invoices and quotes are never changed (decision 0017).

Every statement is filtered by the tenant's company (the child tables of customers have none: they are reached
through customers' ids read in the company).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    and_,
    bindparam,
    case,
    delete,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from powererp import database
from powererp.core import tenant
from powererp.models.crm import crm_duplicate_candidates, crm_leads, import_jobs, import_rows
from powererp.models.master import SPECS
from powererp.models.records import activities, record_messages
from powererp.models.sales_quotes import sales_quotes

Row = dict[str, Any]
# the record scope of a list of customers: (salesperson column, team column) -> conditions
ScopeWhere = Callable[[Any, Any], list[ColumnElement[bool]]]

NAME_SIMILARITY = 0.6  # docs/decisions/0041 §2.4 (QA-01)
CUSTOMER_MODEL = "customers"  # res_model of a customer's messages and activities
SCAN_LIMIT = 5000
# the quotes a merge re-points: their current revision was never sent (no snapshot, nothing issued to the buyer). A
# sent, accepted, declined, expired quote is an issued document: it keeps its customer (0041 §2.4, 0017)
OPEN_QUOTES = ("draft", "pending", "approved")


def _customers() -> Any:
    return SPECS["customers"].table


def _child(key: str) -> Any:
    return SPECS["customers"].child_tables[key]


def _invoices() -> Any:
    return SPECS["sales_invoices"].table


def _lead_branches(t: Any) -> list[ColumnElement[bool]]:
    """The leads of the caller's branches and those of no branch (the whole company's), as the CRM's lead list
    (0039 §1); [] when the caller may use every branch."""
    return tenant.branch_scope(t, shared=True)


def _lead_visible(t: Any, scope: ScopeWhere | None = None) -> ColumnElement[bool]:
    """True for a lead the caller's branches and record scope (`scope`, None: all) allow (a column of a query that also
    reads the others)."""
    conds = [*_lead_branches(t), *(scope(t.c.salesperson, t.c.team) if scope is not None else ())]
    return and_(*conds) if conds else literal(True)


# ---------------------------------------------------------------- import jobs and rows
class ImportRepository:
    jobs_t = import_jobs
    rows_t = import_rows

    @staticmethod
    def _job(m: Any) -> Row:
        return dict(m)

    def insert_job(self, kind: str, filename: str, columns: list[str], mapping: Mapping[str, str], by: str) -> int:
        q = (
            insert(self.jobs_t)
            .values(
                company_id=tenant.company_id(),
                kind=kind,
                filename=filename[:250],
                status="ready",
                dry_run=True,
                columns=list(columns),
                mapping=dict(mapping),
                created_by=by[:80],
            )
            .returning(self.jobs_t.c.id)
        )
        return int(database.current().execute(q).scalar_one())

    def insert_rows(self, job_id: int, rows: Iterable[tuple[int, Mapping[str, str]]]) -> None:
        cid = tenant.company_id()
        values = [{"company_id": cid, "job_id": job_id, "row_no": no, "data": dict(data)} for no, data in rows]
        for start in range(0, len(values), 1000):
            database.current().execute(insert(self.rows_t), values[start : start + 1000])

    def _by(self, by: str | None) -> list[ColumnElement[bool]]:
        """Only the imports made by this user (None: everyone's)."""
        return [] if by is None else [func.lower(self.jobs_t.c.created_by) == by[:80].lower()]

    def job(self, job_id: int, by: str | None = None, lock: bool = False) -> Row | None:
        q = select(self.jobs_t).where(*tenant.scope(self.jobs_t), self.jobs_t.c.id == job_id, *self._by(by))
        if lock:
            q = q.with_for_update()
        m = database.current().execute(q).mappings().first()
        return None if m is None else self._job(m)

    def jobs(self, by: str | None = None, limit: int = 20) -> list[Row]:
        t = self.jobs_t
        q = select(t).where(*tenant.scope(t), *self._by(by)).order_by(t.c.created_at.desc(), t.c.id.desc()).limit(limit)
        return [self._job(m) for m in database.current().execute(q).mappings()]

    def update_job(self, job_id: int, **values: Any) -> None:
        t = self.jobs_t
        database.current().execute(update(t).where(*tenant.scope(t), t.c.id == job_id).values(**values))

    def rows(self, job_id: int) -> list[Row]:
        t = self.rows_t
        q = select(t).where(*tenant.scope(t), t.c.job_id == job_id).order_by(t.c.row_no)
        return [dict(m) for m in database.current().execute(q).mappings()]

    def save_results(self, results: Sequence[Mapping[str, Any]]) -> None:
        """results: [{id, action, external_id, record_code, error, field, candidate}] of rows of the company."""
        if not results:
            return
        t = self.rows_t
        q = (
            update(t)
            .where(*tenant.scope(t), t.c.id == bindparam("row_id"))
            .values(
                action=bindparam("r_action"),
                external_id=bindparam("r_external_id"),
                record_code=bindparam("r_record_code"),
                error=bindparam("r_error"),
                field=bindparam("r_field"),
                candidate=bindparam("r_candidate"),
            )
        )
        params = [
            {
                "row_id": r["id"],
                **{
                    f"r_{k}": str(r.get(k) or "") for k in ("external_id", "record_code", "error", "field", "candidate")
                },
                "r_action": r["action"],
            }
            for r in results
        ]
        s = database.current()
        for start in range(0, len(params), 1000):
            s.connection().execute(q, params[start : start + 1000])

    def counts(self, job_id: int) -> dict[str, int]:
        t = self.rows_t
        q = select(t.c.action, func.count()).where(*tenant.scope(t), t.c.job_id == job_id).group_by(t.c.action)
        return {a: int(n) for a, n in database.current().execute(q).all()}

    def clear(self) -> None:
        """Every import of the company (a reset or a clear of the demo data; the rows go with their job)."""
        t = self.jobs_t
        database.current().execute(delete(t).where(*tenant.scope(t)))

    def count(self) -> int:
        t = self.jobs_t
        return int(database.current().scalar(select(func.count()).select_from(t).where(*tenant.scope(t))) or 0)

    def lead_by_external_id(self, external_id: str, scope: ScopeWhere | None = None) -> Row | None:
        """{id, no, status, visible} of the lead (not merged) with this external id (ignoring case), else None.
        visible: the caller's branches and record scope (`scope`) allow it (else its number must not be shown)."""
        t = crm_leads
        q = select(t.c.id, t.c.no, t.c.status, _lead_visible(t, scope).label("visible")).where(
            *tenant.scope(t), t.c.external_id_ci == external_id.lower(), t.c.merged_into == 0
        )
        m = database.current().execute(q.limit(1)).mappings().first()
        return None if m is None else dict(m)

    def lock_leads(self, nos: Sequence[int]) -> None:
        """Lock these leads, in id order (decision 0003), until the end of the transaction."""
        t = crm_leads
        q = select(t.c.id).where(*tenant.scope(t), t.c.no.in_(list(nos))).order_by(t.c.id).with_for_update()
        database.current().execute(q).all()

    def page(self, job_id: int, action: str, page: int, size: int) -> tuple[int, list[Row]]:
        t = self.rows_t
        conds = [*tenant.scope(t), t.c.job_id == job_id]
        if action:
            conds.append(t.c.action == action)
        s = database.current()
        total = int(s.scalar(select(func.count()).select_from(t).where(*conds)) or 0)
        q = select(t).where(*conds).order_by(t.c.row_no).offset((page - 1) * size).limit(size)
        return total, [dict(m) for m in s.execute(q).mappings()]


# ---------------------------------------------------------------- duplicate candidates
def _pair(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


class DuplicateRepository:
    t = crm_duplicate_candidates

    # ------------------------------------------------------------ the searches
    def customer_matches(
        self, email: str, name: str, phone: str, business_no: str, exclude_id: int | None = None, limit: int = 5
    ) -> list[Row]:
        """The customers (not merged) that may be the same as these normalized values: [{id, cCode, cName, reasons,
        score, salesperson, team}], best first. score: 1 for the same e-mail or NEQ / business number, 0.9 for the
        same phone, else the similarity of the names. Every customer of the company, whatever the caller's record
        scope (the pairs are for a manager's review): the service shows a code only when the scope allows it."""
        c = _customers()
        hits: list[tuple[str, ColumnElement[bool]]] = []
        if email:
            hits.append(("email", c.c.email_norm == email))
        if business_no:
            hits.append(("business_no", c.c.business_no_norm == business_no))
        if phone:
            hits.append(("phone", c.c.phone_norm == phone))
        similarity: Any = func.similarity(c.c.name_norm, name) if name else literal(0.0)
        if name:
            hits.append(("name", and_(c.c.name_norm.op("%")(name), similarity >= NAME_SIMILARITY)))
        if not hits:
            return []
        flags = [cond.label(f"hit_{key}") for key, cond in hits]
        q = select(c.c.id, c.c.code, c.c.name, c.c.salesperson, c.c.team, similarity.label("sim"), *flags).where(
            *tenant.scope(c), c.c.merged_into == "", or_(*(cond for _k, cond in hits))
        )
        if exclude_id is not None:
            q = q.where(c.c.id != exclude_id)
        out = []
        for r in database.current().execute(q.limit(50)).mappings():
            reasons = [key for key, _c in hits if r[f"hit_{key}"]]
            score = 1.0 if {"email", "business_no"} & set(reasons) else 0.9 if "phone" in reasons else 0.0
            score = max(score, float(r["sim"] or 0))
            out.append(
                {
                    "id": int(r["id"]),
                    "cCode": r["code"],
                    "cName": r["name"],
                    "reasons": reasons,
                    "score": score,
                    "salesperson": r["salesperson"],
                    "team": r["team"],
                }
            )
        out.sort(key=lambda x: (-x["score"], x["cCode"]))
        return out[:limit]

    def lead_matches(
        self, email: str, phone: str, exclude_id: int | None = None, limit: int = 5, scope: ScopeWhere | None = None
    ) -> list[Row]:
        """The leads (not merged) with the same normalized e-mail or phone: [{id, iNo, cName, reasons, score,
        visible}]. Every lead of the company (the pairs are for a manager's review); visible: the caller's branches
        and record scope (`scope`) allow it (else the service does not show its number)."""
        t = crm_leads
        hits: list[tuple[str, ColumnElement[bool]]] = []
        if email:
            hits.append(("email", t.c.email_norm == email))
        if phone:
            hits.append(("phone", t.c.phone_norm == phone))
        if not hits:
            return []
        flags = [cond.label(f"hit_{key}") for key, cond in hits]
        q = select(t.c.id, t.c.no, t.c.name, _lead_visible(t, scope).label("visible"), *flags).where(
            *tenant.scope(t), t.c.merged_into == 0, or_(*(cond for _k, cond in hits))
        )
        if exclude_id is not None:
            q = q.where(t.c.id != exclude_id)
        out = []
        for r in database.current().execute(q.order_by(t.c.no).limit(limit)).mappings():
            reasons = [key for key, _c in hits if r[f"hit_{key}"]]
            out.append(
                {
                    "id": int(r["id"]),
                    "iNo": int(r["no"]),
                    "cName": r["name"],
                    "reasons": reasons,
                    "score": 1.0 if "email" in reasons else 0.9,
                    "visible": bool(r["visible"]),
                }
            )
        return out

    def scan_customers(self, limit: int = SCAN_LIMIT) -> list[tuple[int, int, float, list[str]]]:
        """Every pair of customers (not merged) of the company that may be the same: [(id a, id b, score,
        reasons)], a < b."""
        c = _customers()
        a, b = aliased(c, name="a"), aliased(c, name="b")
        same = {
            "email": and_(a.c.email_norm != "", a.c.email_norm == b.c.email_norm),
            "business_no": and_(a.c.business_no_norm != "", a.c.business_no_norm == b.c.business_no_norm),
            "phone": and_(a.c.phone_norm != "", a.c.phone_norm == b.c.phone_norm),
        }
        sim = func.similarity(a.c.name_norm, b.c.name_norm)
        same["name"] = and_(a.c.name_norm != "", a.c.name_norm.op("%")(b.c.name_norm), sim >= NAME_SIMILARITY)
        q = (
            select(a.c.id.label("a"), b.c.id.label("b"), sim.label("sim"), *(v.label(k) for k, v in same.items()))
            .select_from(a.join(b, and_(a.c.company_id == b.c.company_id, a.c.id < b.c.id)))
            .where(
                *tenant.scope(a),
                *tenant.scope(b),
                a.c.merged_into == "",
                b.c.merged_into == "",
                or_(*same.values()),
            )
            .order_by(a.c.id, b.c.id)
            .limit(limit)
        )
        out = []
        for r in database.current().execute(q).mappings():
            reasons = [k for k in same if r[k]]
            score = 1.0 if {"email", "business_no"} & set(reasons) else 0.9 if "phone" in reasons else 0.0
            out.append((int(r["a"]), int(r["b"]), max(score, float(r["sim"] or 0)), reasons))
        return out

    # ------------------------------------------------------------ the candidates
    def flag(
        self, kind: str, a: int, b: int, score: float, reasons: list[str], source: str, job_id: int | None = None
    ) -> bool:
        """Keep a pair of possible duplicates (open); an existing pair (open, dismissed or merged) is left as it
        is. True when it is new."""
        first, second = _pair(a, b)
        q = (
            pg_insert(self.t)
            .values(
                company_id=tenant.company_id(),
                kind=kind,
                record_a=first,
                record_b=second,
                score=round(score, 3),
                reasons=reasons,
                status="open",
                source=source,
                job_id=job_id,
            )
            .on_conflict_do_nothing(index_elements=["company_id", "kind", "record_a", "record_b"])
            .returning(self.t.c.id)
        )
        return database.current().execute(q).first() is not None

    def clear(self) -> None:
        """Every pair of the company (a reset or a clear of the demo data: the records they name are gone)."""
        database.current().execute(delete(self.t).where(*tenant.scope(self.t)))

    def count(self) -> int:
        q = select(func.count()).select_from(self.t).where(*tenant.scope(self.t))
        return int(database.current().scalar(q) or 0)

    def get(self, cand_id: int, lock: bool = False) -> Row | None:
        q = select(self.t).where(*tenant.scope(self.t), self.t.c.id == cand_id)
        if lock:
            q = q.with_for_update()
        m = database.current().execute(q).mappings().first()
        return None if m is None else dict(m)

    def decide(self, cand_id: int, status: str, by: str, at: datetime) -> None:
        q = (
            update(self.t)
            .where(*tenant.scope(self.t), self.t.c.id == cand_id)
            .values(status=status, decided_by=by[:80], decided_at=at)
        )
        database.current().execute(q)

    def merged(self, kind: str, ids: Sequence[int], by: str, at: datetime) -> None:
        """The open pairs that name one of these records (merged away) are closed as merged."""
        t = self.t
        q = (
            update(t)
            .where(
                *tenant.scope(t),
                t.c.kind == kind,
                t.c.status == "open",
                or_(t.c.record_a.in_(list(ids)), t.c.record_b.in_(list(ids))),
            )
            .values(status="merged", decided_by=by[:80], decided_at=at)
        )
        database.current().execute(q)

    def page(self, kind: str, status: str, scope: ScopeWhere | None, page: int, size: int) -> tuple[int, list[Row]]:
        """(total, items) of the pairs of a kind and status, best first; each side as a short record. The pairs with
        a side outside the caller's record scope on that kind (`scope`), or a lead outside the caller's branches, are
        left out."""
        t = self.t
        conds: list[ColumnElement[bool]] = [*tenant.scope(t), t.c.kind == kind]
        if status:
            conds.append(t.c.status == status)
        if kind == "customer":
            r = _customers()
            a, b = aliased(r, name="a"), aliased(r, name="b")
            cols: tuple[str, ...] = (
                "code",
                "name",
                "email",
                "phone",
                "city",
                "status",
                "salesperson",
                "business_no",
                "version",
            )
        else:
            r = crm_leads
            a, b = aliased(r, name="a"), aliased(r, name="b")
            cols = ("no", "name", "partner_name", "email", "phone", "city", "status", "salesperson")
        joined = t.join(a, and_(a.c.id == t.c.record_a, a.c.company_id == t.c.company_id)).join(
            b, and_(b.c.id == t.c.record_b, b.c.company_id == t.c.company_id)
        )
        conds += [*tenant.scope(a), *tenant.scope(b)]
        if scope is not None:
            conds += [*scope(a.c.salesperson, a.c.team), *scope(b.c.salesperson, b.c.team)]
        if kind == "lead":
            conds += [*_lead_branches(a), *_lead_branches(b)]
        s = database.current()
        total = int(s.scalar(select(func.count()).select_from(joined).where(*conds)) or 0)
        q = (
            select(
                t,
                *(a.c[c].label(f"a_{c}") for c in cols),
                *(b.c[c].label(f"b_{c}") for c in cols),
            )
            .select_from(joined)
            .where(*conds)
            .order_by(t.c.score.desc(), t.c.id)
            .offset((page - 1) * size)
            .limit(size)
        )
        items = []
        for m in s.execute(q).mappings():
            row = {k: m[k] for k in t.c.keys()}
            row["a"] = {c: m[f"a_{c}"] for c in cols}
            row["b"] = {c: m[f"b_{c}"] for c in cols}
            items.append(row)
        return total, items

    def lead_pairs(self, no: int, scope: ScopeWhere | None = None) -> list[Row] | None:
        """The open pairs of a lead (by its number), as the other lead of each: [{iNo, cName, cEmail, dScore,
        reasons}], best first, only the leads the caller's branches and record scope (`scope`) allow; None when the
        lead is unknown or outside them."""
        t, leads = self.t, crm_leads
        s = database.current()
        scoped = scope or (lambda _salesperson, _team: [])
        lead_id = s.scalar(
            select(leads.c.id).where(
                *tenant.scope(leads),
                *_lead_branches(leads),
                *scoped(leads.c.salesperson, leads.c.team),
                leads.c.no == no,
            )
        )
        if lead_id is None:
            return None
        other = aliased(leads, name="o")
        other_id = case((t.c.record_a == lead_id, t.c.record_b), else_=t.c.record_a)
        q = (
            select(other.c.no, other.c.name, other.c.email, t.c.score, t.c.reasons)
            .select_from(t.join(other, and_(other.c.id == other_id, other.c.company_id == t.c.company_id)))
            .where(
                *tenant.scope(t),
                *tenant.scope(other),
                *_lead_branches(other),
                *scoped(other.c.salesperson, other.c.team),
                t.c.kind == "lead",
                t.c.status == "open",
                or_(t.c.record_a == lead_id, t.c.record_b == lead_id),
            )
            .order_by(t.c.score.desc(), other.c.no)
            .limit(50)
        )
        return [
            {
                "iNo": int(m["no"]),
                "cName": m["name"] or "",
                "cEmail": m["email"] or "",
                "dScore": f"{float(m['score'] or 0):.2f}",
                "reasons": list(m["reasons"] or []),
            }
            for m in s.execute(q).mappings()
        ]

    def lead_counts(self, ids: Sequence[int], scope: ScopeWhere | None = None) -> dict[int, int]:
        """{lead id: the number of its open pairs whose other lead the caller's branches and record scope (`scope`)
        allow} (the iDuplicates badge of the lead list and the kanban; the leads with none are left out)."""
        if not ids:
            return {}
        t, other = self.t, aliased(crm_leads, name="o")
        wanted = [int(i) for i in ids]
        counts: dict[int, int] = {}
        s = database.current()
        for mine, theirs in ((t.c.record_a, t.c.record_b), (t.c.record_b, t.c.record_a)):
            q = (
                select(mine, func.count())
                .select_from(t.join(other, and_(other.c.id == theirs, other.c.company_id == t.c.company_id)))
                .where(
                    *tenant.scope(t),
                    *tenant.scope(other),
                    *_lead_branches(other),
                    *(scope(other.c.salesperson, other.c.team) if scope is not None else ()),
                    t.c.kind == "lead",
                    t.c.status == "open",
                    mine.in_(wanted),
                )
                .group_by(mine)
            )
            for lead_id, n in s.execute(q).all():
                counts[int(lead_id)] = counts.get(int(lead_id), 0) + int(n)
        return counts

    def sides(self, kind: str, ids: Sequence[int]) -> dict[int, Row]:
        """{id: {code / no, salesperson, team}} of the records of a pair (leads: those the caller's branches allow)."""
        if kind == "customer":
            c = _customers()
            q = select(c.c.id, c.c.code, c.c.salesperson, c.c.team).where(*tenant.scope(c), c.c.id.in_(list(ids)))
            return {int(m["id"]): dict(m) for m in database.current().execute(q).mappings()}
        t = crm_leads
        q = select(t.c.id, t.c.no, t.c.salesperson, t.c.team).where(
            *tenant.scope(t), *_lead_branches(t), t.c.id.in_(list(ids))
        )
        return {int(m["id"]): dict(m) for m in database.current().execute(q).mappings()}


# ---------------------------------------------------------------- the merge of customers
class MergeRepository:
    def customer_ids(self, codes: Sequence[str]) -> dict[str, int]:
        """{code as typed in the table: id} of these codes (ignoring case)."""
        c = _customers()
        q = select(c.c.code, c.c.id).where(*tenant.scope(c), func.lower(c.c.code).in_([x.lower() for x in codes]))
        return {code: int(i) for code, i in database.current().execute(q).all()}

    def lock(self, codes: Sequence[str]) -> list[Row]:
        """The customers of these codes, locked in id order (decisions 0003, 0018): [{id, code, version,
        merged_into, salesperson, team, name, external_id}]."""
        c = _customers()
        q = (
            select(c.c.id, c.c.code, c.c.version, c.c.merged_into, c.c.salesperson, c.c.team, c.c.name, c.c.external_id)
            .where(*tenant.scope(c), func.lower(c.c.code).in_([x.lower() for x in codes]))
            .order_by(c.c.id)
            .with_for_update()
        )
        return [dict(m) for m in database.current().execute(q).mappings()]

    def merged_into(self, code: str) -> str:
        """The code a customer was merged into ("" when none)."""
        c = _customers()
        q = select(c.c.merged_into).where(*tenant.scope(c), func.lower(c.c.code) == code.lower())
        return str(database.current().scalar(q) or "")

    def counts(self, ids: Sequence[int], codes: Sequence[str]) -> dict[str, int]:
        """What a merge would move from these customers (and what stays: the issued invoices)."""
        s = database.current()
        lowered = [x.lower() for x in codes]
        contacts, addresses = _child("contacts"), _child("addresses")
        inv = _invoices()

        def count(q: Any) -> int:
            return int(s.scalar(q) or 0)

        def records(t: Any) -> int:
            return count(
                select(func.count())
                .select_from(t)
                .where(*tenant.scope(t), t.c.res_model == CUSTOMER_MODEL, t.c.res_id.in_(list(ids)))
            )

        quotes = sales_quotes
        by_customer = and_(*tenant.scope(inv), func.lower(inv.c.customer).in_(lowered))
        return {
            "contacts": count(select(func.count()).select_from(contacts).where(contacts.c.parent_id.in_(list(ids)))),
            "addresses": count(select(func.count()).select_from(addresses).where(addresses.c.parent_id.in_(list(ids)))),
            "leads": count(
                select(func.count())
                .select_from(crm_leads)
                .where(*tenant.scope(crm_leads), func.lower(crm_leads.c.customer).in_(lowered))
            ),
            "activities": records(activities),
            "messages": records(record_messages),
            "openQuotes": count(
                select(func.count())
                .select_from(quotes)
                .where(
                    *tenant.scope(quotes),
                    func.lower(quotes.c.customer).in_(lowered),
                    quotes.c.status.in_(OPEN_QUOTES),
                )
            ),
            "draftInvoices": count(select(func.count()).select_from(inv).where(by_customer, inv.c.status == "draft")),
            "issuedInvoices": count(select(func.count()).select_from(inv).where(by_customer, inv.c.status != "draft")),
        }

    def archive(self, ids: Sequence[int], master: str, clear_external_id: Sequence[int]) -> None:
        """The merged customers: archived, merged_into the master, version + 1; those whose external id the master
        takes lose it (it is unique)."""
        c = _customers()
        s = database.current()
        s.execute(
            update(c)
            .where(*tenant.scope(c), c.c.id.in_(list(ids)))
            .values(
                merged_into=master,
                status="archived",
                active=False,
                version=c.c.version + 1,
                external_id=case((c.c.id.in_(list(clear_external_id) or [0]), ""), else_=c.c.external_id),
            )
        )

    def move_children(self, ids: Sequence[int], master_id: int) -> None:
        """The contacts and the ship-to addresses of the merged customers go to the master (the same rows: ids and
        uids kept), after its own; they are never the default / primary one. An address whose code the master
        already has (or that an earlier merged customer brings) stays with the merged customer, unless a quote delivers
        there (CustomerStore.ship_to_place)."""
        s = database.current()
        for key, flag in (("contacts", "is_primary"), ("addresses", "is_default")):
            lt = _child(key)
            last = int(
                s.scalar(select(func.coalesce(func.max(lt.c.line_no), 0)).where(lt.c.parent_id == master_id)) or 0
            )
            conds: list[Any] = [lt.c.parent_id.in_(list(ids))]
            if key == "addresses":
                mine = select(func.lower(lt.c.code)).where(lt.c.parent_id == master_id).scalar_subquery()
                conds.append(func.lower(lt.c.code).not_in(mine))
                code = func.lower(lt.c.code)
                first = select(lt.c.id).where(lt.c.parent_id.in_(list(ids))).distinct(code)
                conds.append(lt.c.id.in_(first.order_by(code, lt.c.parent_id, lt.c.line_no)))
            # one statement: the new line numbers follow the master's, in the order of the merged customers
            ranked = (
                select(
                    lt.c.id,
                    func.row_number().over(order_by=(lt.c.parent_id, lt.c.line_no)).label("n"),
                )
                .where(*conds)
                .subquery()
            )
            s.execute(
                update(lt)
                .where(lt.c.id == ranked.c.id)
                .values(parent_id=master_id, line_no=last + ranked.c.n, **{flag: False})
            )

    def repoint(self, ids: Sequence[int], codes: Sequence[str], master_id: int, master: str, name: str) -> None:
        """The leads, the activities and messages, and the draft sales invoices of the merged customers name the
        master. Issued invoices keep their customer and snapshot (decision 0017)."""
        s = database.current()
        lowered = [x.lower() for x in codes]
        t = crm_leads
        s.execute(
            update(t)
            .where(*tenant.scope(t), func.lower(t.c.customer).in_(lowered))
            .values(customer=master, version=t.c.version + 1)  # a change of the lead: its iVersion (0045 C1)
        )
        for rt in (activities, record_messages):
            s.execute(
                update(rt)
                .where(*tenant.scope(rt), rt.c.res_model == CUSTOMER_MODEL, rt.c.res_id.in_(list(ids)))
                .values(res_id=master_id)
            )
        inv = _invoices()
        s.execute(
            update(inv)
            .where(*tenant.scope(inv), func.lower(inv.c.customer).in_(lowered), inv.c.status == "draft")
            .values(customer=master, customer_name=name)
        )


__all__ = ["DuplicateRepository", "ImportRepository", "MergeRepository", "NAME_SIMILARITY"]
