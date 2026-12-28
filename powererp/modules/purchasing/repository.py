"""Purchase orders, receptions and supplier invoices in the tables of powererp.models.purchasing.

The ERP routes and the PowerERP web services keep working on the PowerWARE-format records, so this module reads and
writes them in that shape:
  purchase order  det = {"COMPANY", "cPO", "ttPOheader": {...}, "ttPOdetail": [...]}   (or None)
                  unb = {"COMPANY", "cPO", "dCreationDate", "cSupplierCode", "cSupplierName", "lBlanketOrder"} (or None)
  reception       det = {"NoReception", "COMPANY", ..., "Articles": [...]}             (or None)
                  unb = {"NoReception", "COMPANY", "MontantRecu", "StatutFacturation", ...}  (or None)
  invoice         {"id", "cNoFourn", "cNoFacture", ..., "lines": [...], "lineCount"}
Every call uses the session of the current request (powererp.database.current()).

Scope (docs/decisions/0038): every document is the tenant's company's; it is written in the branch of the work being
done (branch_id). The reads and writes of the documents a user works on (the lists, a document, its lock) are also
limited to the caller's branches (_mine: no filter when the caller may use every branch, as Store does); what must see
the whole company stays on the company only: the uniqueness checks (po_exists, rec_exists, po_numbers, and the row a
put writes, found by its number in the company: a number is unique in the company, uq_*_key), the references that block
a delete, the totals of the replenishment, the seed / reset.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, case, delete, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from powererp import database
from powererp.core import tenant
from powererp.core.tenant import company_id
from powererp.models import DocSequence
from powererp.models import purchasing as m
from powererp.store import ci, lock_row

# ------------------------------------------------------------------ value conversion


def _to_db(kind, v):
    if v is None:
        return None
    if kind == "d":
        sv = str(v).strip()
        if sv == "":
            return None
        try:
            return Decimal(sv)
        except InvalidOperation:
            raise ValueError(f"not a number: {v!r}") from None
    if kind == "date":
        sv = str(v).strip()[:10]
        return date.fromisoformat(sv) if sv else None
    if kind == "b":
        return v in (True, "true", "True", 1, "1", "on", "yes")
    if kind == "ts":
        sv = str(v).strip()
        return datetime.fromisoformat(sv) if sv else None
    return str(v)


def _from_db(kind, v):
    if kind == "d":
        return format(v, "f")
    if kind == "date":
        return v.isoformat()
    if kind == "ts":
        return v.isoformat(timespec="seconds")
    return v


def _split(doc, fmap, skip=()):
    """(column values, extra) of a record: mapped keys to columns, the rest to extra."""
    cols, extra = {}, {}
    for k, v in (doc or {}).items():
        if k in skip:
            continue
        if k in fmap:
            col, kind = fmap[k]
            try:
                cols[col] = _to_db(kind, v)
            except ValueError:
                # Not a number / date (e.g. a date sent as 10/01/2026): kept as sent rather than refused.
                cols[col] = None
                extra[k] = v
        else:
            extra[k] = v
    return cols, extra


def _join(row, fmap, extra=None):
    """The record of a row: keys whose column is not NULL, plus the extra keys."""
    out = {}
    for k, (col, kind) in fmap.items():
        v = row[col]
        if v is not None:
            out[k] = _from_db(kind, v)
    out.update(extra or {})
    return out


def _all_cols(*maps):
    return {col for fm in maps for col, _k in fm.values()}


def _session():
    return database.current()


def _mine(t):
    """The tenant's company and the caller's branches (none when it may use every branch of the company)."""
    return [*tenant.scope(t), *tenant.branch_scope(t)]


def _owner():
    """The scope columns of a new document: the company and the branch of the work being done."""
    t = tenant.current()
    return {"company_id": t.company_id, "branch_id": t.branch_id}


def _lines_of(s, table, parent_ids):
    out: dict[int, list] = {pid: [] for pid in parent_ids}
    if parent_ids:
        q = select(table).where(table.c.parent_id.in_(list(parent_ids))).order_by(table.c.parent_id, table.c.line_no)
        for r in s.execute(q).mappings():
            out[r["parent_id"]].append(r)
    return out


def _write_lines(s, table, fmap, parent_id, lines):
    s.execute(delete(table).where(table.c.parent_id == parent_id))
    rows = []
    for i, ln in enumerate(lines or [], 1):
        cols, extra = _split(ln, fmap)
        rows.append({"parent_id": parent_id, "line_no": i, **{c: cols.get(c) for c in _all_cols(fmap)}, "extra": extra})
    if rows:
        s.execute(insert(table).values(rows))


def _bulk_insert(table, key_col, docs, line_table, line_map):
    """Insert many documents in a few statements: docs = [(key, values, lines)]."""
    if not docs:
        return
    s = _session()
    owner = _owner()
    ids = {}
    for i in range(0, len(docs), 300):
        part = docs[i : i + 300]
        q = insert(table).values([{**owner, key_col: str(k), **vals} for k, vals, _l in part])
        for r in s.execute(q.returning(table.c.id, table.c[key_col])):
            ids[r[1]] = r[0]
    cols = _all_cols(line_map)
    rows = []
    for k, _vals, lines in docs:
        for n, ln in enumerate(lines or [], 1):
            lc, extra = _split(ln, line_map)
            rows.append({"parent_id": ids[str(k)], "line_no": n, **{c: lc.get(c) for c in cols}, "extra": extra})
    for i in range(0, len(rows), 500):
        s.execute(insert(line_table).values(rows[i : i + 500]))


# ------------------------------------------------------------------ purchase orders

_PO_COLS = _all_cols(m.PO_DOC, m.PO_HEADER, m.PO_UNBILLED)


def _po_records(r, lines):
    extra = r["extra"] or {}
    det = unb = None
    if r["has_detail"]:
        det = {
            **_join(r, m.PO_DOC, extra.get("doc")),
            "cPO": r["po_no"],
            "ttPOheader": _join(r, m.PO_HEADER, extra.get("header")),
            "ttPOdetail": [_join(ln, m.PO_LINE, ln["extra"]) for ln in lines],
        }
    if r["unbilled"]:
        unb = {**_join(r, m.PO_UNBILLED, extra.get("unbilled")), "cPO": r["po_no"]}
    return det, unb


def po_all():
    """[(cPO, det, unb)] of every purchase order, in creation order."""
    s = _session()
    t = m.purchase_orders
    # PowerWARE order: the POs with a detail first (in creation order), then the unbilled-only ones
    rows = s.execute(select(t).where(*_mine(t)).order_by(t.c.has_detail.desc(), t.c.id)).mappings().all()
    lines = _lines_of(s, m.purchase_order_lines, [r["id"] for r in rows])
    return [(r["po_no"], *_po_records(r, lines[r["id"]])) for r in rows]


def po_get(cpo):
    """(det, unb) of a purchase order; (None, None) when it does not exist."""
    s = _session()
    t = m.purchase_orders
    r = s.execute(select(t).where(*_mine(t), t.c.po_no == str(cpo))).mappings().first()
    if r is None:
        return None, None
    return _po_records(r, _lines_of(s, m.purchase_order_lines, [r["id"]])[r["id"]])


def _version_of(table, key_col, key) -> int:
    q = select(table.c.version).where(table.c.company_id == company_id(), table.c[key_col] == str(key))
    return int(_session().scalar(q) or 0)


def po_version(cpo) -> int:
    """The version of a purchase order (its iVersion: + 1 at each po_put of an existing one; decision 0047)."""
    return _version_of(m.purchase_orders, "po_no", cpo)


def rec_version(no) -> int:
    """The version of a reception (+ 1 at each rec_put of an existing one)."""
    return _version_of(m.receptions, "reception_no", no)


def po_exists(cpo) -> bool:
    """A purchase order with that number in the company, whatever its branch (the number is the company's)."""
    t = m.purchase_orders
    return _exists(t, t.c.po_no == str(cpo))


def po_numbers() -> list:
    """The number of every purchase order of the company, whatever its branch (the series is the company's)."""
    t = m.purchase_orders
    return list(_session().scalars(select(t.c.po_no).where(t.c.company_id == company_id())))


def _po_values(det, unb):
    doc_cols, doc_extra = _split(det or {}, m.PO_DOC, skip=("cPO", "ttPOheader", "ttPOdetail"))
    hdr_cols, hdr_extra = _split((det or {}).get("ttPOheader"), m.PO_HEADER)
    unb_cols, unb_extra = _split(unb or {}, m.PO_UNBILLED, skip=("cPO",))
    vals: dict[str, Any] = {c: None for c in _PO_COLS}
    vals.update({**doc_cols, **hdr_cols, **unb_cols})
    vals.update(
        has_detail=det is not None,
        unbilled=unb is not None,
        extra={k: v for k, v in (("doc", doc_extra), ("header", hdr_extra), ("unbilled", unb_extra)) if v},
    )
    return vals


def po_put(cpo, det, unb):
    """Write a purchase order from its two PowerWARE records (both None = delete it)."""
    s = _session()
    t = m.purchase_orders
    # by its number in the company: the number is unique there (the services check the caller may use the row)
    mine = tenant.scope(t)
    pid = s.scalar(select(t.c.id).where(*mine, t.c.po_no == str(cpo)))
    if det is None and unb is None:
        if pid is not None:
            s.execute(delete(t).where(*mine, t.c.id == pid))
        return
    vals = _po_values(det, unb)
    vals["unbilled_order"] = _unbilled_order(s, t, "po_no", cpo, unb is not None)
    if pid is None:
        pid = s.execute(insert(t).values(**_owner(), po_no=str(cpo), **vals).returning(t.c.id)).scalar()
    else:
        s.execute(update(t).where(*mine, t.c.id == pid).values(version=t.c.version + 1, **vals))
    _write_lines(s, m.purchase_order_lines, m.PO_LINE, pid, (det or {}).get("ttPOdetail"))


def po_replace_all(po_details, unbilled_po):
    """Empty the purchase orders and load the two PowerWARE lists (seed, reset, older JSON data)."""
    po_clear()
    unb = {p["cPO"]: p for p in unbilled_po}
    order = {p["cPO"]: i for i, p in enumerate(unbilled_po, 1)}
    docs, seen = [], set()
    for det in po_details:
        if det["cPO"] not in seen:
            seen.add(det["cPO"])
            docs.append(
                (
                    det["cPO"],
                    {**_po_values(det, unb.get(det["cPO"])), "unbilled_order": order.get(det["cPO"])},
                    det.get("ttPOdetail"),
                )
            )
    for p in unbilled_po:
        if p["cPO"] not in seen:
            seen.add(p["cPO"])
            docs.append((p["cPO"], {**_po_values(None, p), "unbilled_order": order[p["cPO"]]}, []))
    _bulk_insert(m.purchase_orders, "po_no", docs, m.purchase_order_lines, m.PO_LINE)


def po_clear():
    _session().execute(delete(m.purchase_orders).where(m.purchase_orders.c.company_id == company_id()))


def _unbilled_order(s, table, key_col, key, unbilled):
    """Keep the position of a record that stays unbilled; a record that becomes unbilled goes last."""
    if not unbilled:
        return None
    cid = company_id()
    cur = s.scalar(select(table.c.unbilled_order).where(table.c.company_id == cid, table.c[key_col] == str(key)))
    if cur is not None:
        return cur
    return (s.scalar(select(func.max(table.c.unbilled_order)).where(table.c.company_id == cid)) or 0) + 1


def _unbilled_rows(table, key_col):
    s = _session()
    q = (
        select(table.c[key_col])
        .where(*_mine(table), table.c.unbilled.is_(True))
        .order_by(table.c.unbilled_order, table.c.id)
    )
    return [r[0] for r in s.execute(q)]


def po_details_list():
    return [det for _no, det, _unb in po_all() if det is not None]


def unbilled_po_list():
    """The unbilled records, in the order they became unbilled (getUnbilledPO.p)."""
    by_no = {no: unb for no, _det, unb in po_all() if unb is not None}
    return [by_no[no] for no in _unbilled_rows(m.purchase_orders, "po_no")]


# ------------------------------------------------------------------ receptions

_REC_COLS = _all_cols(m.REC_DOC, m.REC_UNBILLED)


def _rec_records(r, lines):
    extra = r["extra"] or {}
    det = unb = None
    if r["has_detail"]:
        det = {
            "NoReception": r["reception_no"],
            **_join(r, m.REC_DOC, extra.get("doc")),
            "Articles": [_join(ln, m.REC_LINE, ln["extra"]) for ln in lines],
        }
    if r["unbilled"]:
        unb = {"NoReception": r["reception_no"], **_join(r, m.REC_UNBILLED, extra.get("unbilled"))}
    return det, unb


def rec_all():
    """[(NoReception, det, unb)] of every reception, in creation order."""
    s = _session()
    t = m.receptions
    rows = s.execute(select(t).where(*_mine(t)).order_by(t.c.has_detail.desc(), t.c.id)).mappings().all()
    lines = _lines_of(s, m.reception_lines, [r["id"] for r in rows])
    return [(r["reception_no"], *_rec_records(r, lines[r["id"]])) for r in rows]


def rec_get(no):
    s = _session()
    t = m.receptions
    r = s.execute(select(t).where(*_mine(t), t.c.reception_no == str(no))).mappings().first()
    if r is None:
        return None, None
    return _rec_records(r, _lines_of(s, m.reception_lines, [r["id"]])[r["id"]])


def rec_exists(no) -> bool:
    """A reception with that number in the company, whatever its branch (the number is the company's)."""
    t = m.receptions
    return _exists(t, t.c.reception_no == str(no))


def _rec_values(det, unb):
    doc_cols, doc_extra = _split(det or {}, m.REC_DOC, skip=("NoReception", "Articles"))
    unb_cols, unb_extra = _split(unb or {}, m.REC_UNBILLED, skip=("NoReception",))
    vals: dict[str, Any] = {c: None for c in _REC_COLS}
    vals.update({**doc_cols, **unb_cols})
    vals.update(
        has_detail=det is not None,
        unbilled=unb is not None,
        extra={k: v for k, v in (("doc", doc_extra), ("unbilled", unb_extra)) if v},
    )
    return vals


def rec_put(no, det, unb):
    """Write a reception from its two PowerWARE records (both None = delete it)."""
    s = _session()
    t = m.receptions
    # by its number in the company: the number is unique there (the services check the caller may use the row)
    mine = tenant.scope(t)
    rid = s.scalar(select(t.c.id).where(*mine, t.c.reception_no == str(no)))
    if det is None and unb is None:
        if rid is not None:
            s.execute(delete(t).where(*mine, t.c.id == rid))
        return
    vals = _rec_values(det, unb)
    vals["unbilled_order"] = _unbilled_order(s, t, "reception_no", no, unb is not None)
    if rid is None:
        rid = s.execute(insert(t).values(**_owner(), reception_no=str(no), **vals).returning(t.c.id)).scalar()
    else:
        s.execute(update(t).where(*mine, t.c.id == rid).values(version=t.c.version + 1, **vals))
    _write_lines(s, m.reception_lines, m.REC_LINE, rid, (det or {}).get("Articles"))


def rec_set_billed(numbers):
    """The receptions invoiced: they leave the unbilled list (their detail stays)."""
    if not numbers:
        return
    s = _session()
    t = m.receptions
    cid = company_id()
    nums = [str(n) for n in numbers]
    s.execute(
        update(t)
        .where(t.c.company_id == cid, t.c.reception_no.in_(nums))
        .values(unbilled=False, unbilled_order=None, **{c: None for c in _all_cols(m.REC_UNBILLED)})
    )
    s.execute(delete(t).where(t.c.company_id == cid, t.c.reception_no.in_(nums), t.c.has_detail.is_(False)))


def po_set_billed(numbers):
    """The purchase orders fully invoiced: they leave the unbilled list."""
    if not numbers:
        return
    s = _session()
    t = m.purchase_orders
    cid = company_id()
    nums = [str(n) for n in numbers]
    s.execute(
        update(t)
        .where(t.c.company_id == cid, t.c.po_no.in_(nums))
        .values(
            unbilled=False,
            unbilled_order=None,
            **{c: None for c in _all_cols(m.PO_UNBILLED) if c != "blanket_order"},  # kept for po_set_unbilled
        )
    )
    s.execute(delete(t).where(t.c.company_id == cid, t.c.po_no.in_(nums), t.c.has_detail.is_(False)))


# These lists do not say what went into the stock. An order of which nothing did, already invoiced or received in full, is
# supposed received: it is closed, like migration 0069 does (without its limit of 90 days: the dates of a data set are
# fixed). It opens again when one of its receptions changes (PurchaseOrderService.reopen_auto, decision 0047).
_CLOSE_RECEIVED = """
UPDATE purchase_orders SET closed = true, closed_reason = 'import'
WHERE has_detail AND closed IS NULL AND id IN (
  WITH rec AS (
    SELECT company_id, po_no, bool_or(stock_posted IS TRUE) AS posted
    FROM receptions WHERE po_no IS NOT NULL AND company_id = :company GROUP BY 1, 2),
  got AS (
    SELECT r.company_id, r.po_no, upper(l.item_code) AS product, sum(l.qty_received) AS qty
    FROM reception_lines l JOIN receptions r ON r.id = l.parent_id AND r.company_id = :company GROUP BY 1, 2, 3),
  want AS (
    SELECT p.id, p.company_id, p.po_no, upper(l.product_code) AS product, sum(l.quantity) AS qty
    FROM purchase_order_lines l JOIN purchase_orders p ON p.id = l.parent_id
    WHERE l.product_code <> '' AND p.company_id = :company GROUP BY 1, 2, 3, 4),
  short AS (
    SELECT DISTINCT w.id FROM want w
    LEFT JOIN got g ON g.company_id = w.company_id AND g.po_no = w.po_no AND g.product = w.product
    WHERE w.qty > coalesce(g.qty, 0))
  SELECT p.id FROM purchase_orders p
  LEFT JOIN rec ON rec.company_id = p.company_id AND rec.po_no = p.po_no
  LEFT JOIN short ON short.id = p.id
  WHERE rec.posted IS NOT TRUE AND (NOT p.unbilled OR (rec.po_no IS NOT NULL AND short.id IS NULL)) AND p.company_id = :company)
"""


def rec_replace_all(receiving_details, unbilled_receiving):
    """Empty the receptions and load the two PowerWARE lists (after the purchase orders they receive)."""
    rec_clear()
    unb = {r["NoReception"]: r for r in unbilled_receiving}
    order = {r["NoReception"]: i for i, r in enumerate(unbilled_receiving, 1)}
    docs, seen = [], set()
    for det in receiving_details:
        no = det["NoReception"]
        if no not in seen:
            seen.add(no)
            docs.append((no, {**_rec_values(det, unb.get(no)), "unbilled_order": order.get(no)}, det.get("Articles")))
    for r in unbilled_receiving:
        no = r["NoReception"]
        if no not in seen:
            seen.add(no)
            docs.append((no, {**_rec_values(None, r), "unbilled_order": order[no]}, []))
    _bulk_insert(m.receptions, "reception_no", docs, m.reception_lines, m.REC_LINE)
    _session().execute(text(_CLOSE_RECEIVED), {"company": company_id()})


def rec_clear():
    _session().execute(delete(m.receptions).where(m.receptions.c.company_id == company_id()))


def receiving_details_list():
    return [det for _no, det, _unb in rec_all() if det is not None]


def unbilled_receiving_list():
    """The unbilled records, in the order they became unbilled (getUnbilledReceiving.p)."""
    by_no = {no: unb for no, _det, unb in rec_all() if unb is not None}
    return [by_no[no] for no in _unbilled_rows(m.receptions, "reception_no")]


# ------------------------------------------------------------------ supplier invoices

_INV_SKIP = ("id", "lines", "iVersion")


def _inv_record(r, lines):
    out = {"id": r["invoice_no"], "iVersion": r["version"], **_join(r, m.INV_DOC, r["extra"])}
    out["lines"] = [_join(ln, m.INV_LINE, ln["extra"]) for ln in lines]
    return out


def inv_all():
    s = _session()
    t = m.ap_invoices
    rows = s.execute(select(t).where(*_mine(t)).order_by(t.c.invoice_no)).mappings().all()
    lines = _lines_of(s, m.ap_invoice_lines, [r["id"] for r in rows])
    return [_inv_record(r, lines[r["id"]]) for r in rows]


def inv_get(no):
    s = _session()
    t = m.ap_invoices
    r = s.execute(select(t).where(*_mine(t), t.c.invoice_no == int(no))).mappings().first()
    if r is None:
        return None
    return _inv_record(r, _lines_of(s, m.ap_invoice_lines, [r["id"]])[r["id"]])


def inv_duplicate(supplier, number, exclude_no=None):
    """Another invoice with the same supplier and number (ignoring case)?"""
    t = m.ap_invoices
    q = select(t.c.id).where(
        t.c.company_id == company_id(),
        ci(t.c.supplier_code) == str(supplier).lower(),
        ci(t.c.invoice_number) == str(number).lower(),
    )
    if exclude_no is not None:
        q = q.where(t.c.invoice_no != int(exclude_no))
    return _session().execute(q.limit(1)).first() is not None


def next_number(doc_type, start=1, minimum=None):
    """Next number of a document type for the company (row locked until the end of the transaction)."""
    s = _session()
    cid = company_id()
    s.execute(
        pg_insert(DocSequence).values(company_id=cid, doc_type=doc_type, next_value=start).on_conflict_do_nothing()
    )
    seq = s.execute(
        select(DocSequence).where(DocSequence.company_id == cid, DocSequence.doc_type == doc_type).with_for_update()
    ).scalar_one()
    value = max(seq.next_value, minimum or 0)
    seq.next_value = value + 1
    s.flush()
    return value


def peek_number(doc_type: str, start: int = 1) -> int:
    """The number next_number() would give now, without taking it (no lock: a preview)."""
    value = _session().scalar(
        select(DocSequence.next_value).where(DocSequence.company_id == company_id(), DocSequence.doc_type == doc_type)
    )
    return int(value) if value is not None else start


def set_next_number(doc_type, value):
    s = _session()
    cid = company_id()
    s.execute(
        pg_insert(DocSequence)
        .values(company_id=cid, doc_type=doc_type, next_value=value)
        .on_conflict_do_update(index_elements=["company_id", "doc_type"], set_={"next_value": value})
    )


def _inv_values(inv):
    cols, extra = _split(inv, m.INV_DOC, skip=_INV_SKIP)
    version = int(inv.get("iVersion") or 1)
    return {**{c: cols.get(c) for c in _all_cols(m.INV_DOC)}, "extra": extra, "version": version}


def inv_put(inv):
    """Insert or replace an invoice (by its "id", the ERP invoice number)."""
    s = _session()
    t = m.ap_invoices
    vals = _inv_values(inv)
    # by its number in the company: the number is unique there (the services check the caller may use the row)
    mine = tenant.scope(t)
    rid = s.scalar(select(t.c.id).where(*mine, t.c.invoice_no == int(inv["id"])))
    if rid is None:
        rid = s.execute(insert(t).values(**_owner(), invoice_no=int(inv["id"]), **vals).returning(t.c.id)).scalar()
    else:
        s.execute(update(t).where(*mine, t.c.id == rid).values(**vals))
    _write_lines(s, m.ap_invoice_lines, m.INV_LINE, rid, inv.get("lines"))
    return inv


def inv_delete(no):
    t = m.ap_invoices
    _session().execute(delete(t).where(*_mine(t), t.c.invoice_no == int(no)))


def has_documents() -> bool:
    """True when the company has a purchase order, a reception or a supplier invoice."""
    s = _session()
    cid = company_id()
    return any(
        s.execute(select(t.c.id).where(t.c.company_id == cid).limit(1)).first() is not None
        for t in (m.purchase_orders, m.receptions, m.ap_invoices)
    )


def inv_count(statuses=None):
    t = m.ap_invoices
    q = select(func.count()).select_from(t).where(*_mine(t))
    if statuses:
        q = q.where(t.c.status.in_(list(statuses)))
    return _session().scalar(q)


def inv_replace_all(invoices):
    inv_clear()
    docs = [(str(int(i["id"])), _inv_values(i), i.get("lines")) for i in invoices]
    if docs:
        s = _session()
        owner = _owner()
        t = m.ap_invoices
        ids = {}
        for i in range(0, len(docs), 300):
            part = docs[i : i + 300]
            q = insert(t).values([{**owner, "invoice_no": int(k), **v} for k, v, _l in part])
            for r in s.execute(q.returning(t.c.id, t.c.invoice_no)):
                ids[str(r[1])] = r[0]
        cols = _all_cols(m.INV_LINE)
        rows = []
        for k, _v, lines in docs:
            for n, ln in enumerate(lines or [], 1):
                lc, extra = _split(ln, m.INV_LINE)
                rows.append({"parent_id": ids[k], "line_no": n, **{c: lc.get(c) for c in cols}, "extra": extra})
        for i in range(0, len(rows), 500):
            s.execute(insert(m.ap_invoice_lines).values(rows[i : i + 500]))
    set_next_number("AP_INVOICE", max((int(i["id"]) for i in invoices), default=0) + 1)


def inv_clear():
    _session().execute(
        delete(m.purchase_price_variances).where(m.purchase_price_variances.c.company_id == company_id())
    )
    _session().execute(delete(m.ap_invoices).where(m.ap_invoices.c.company_id == company_id()))
    set_next_number("AP_INVOICE", 1)


# ------------------------------------------------------------------ locks and uses (decision 0003, references)


def _lock(table, key_col, key):
    t = table
    return lock_row(t, *_mine(t), t.c[key_col] == str(key))


def po_lock(cpo) -> bool:
    """Lock the purchase order row until the end of the transaction; False when it does not exist."""
    return _lock(m.purchase_orders, "po_no", cpo) is not None


def rec_lock(no) -> bool:
    """Lock the reception row until the end of the transaction (post, edit, delete); False when it does not exist."""
    return _lock(m.receptions, "reception_no", no) is not None


def inv_lock(no) -> bool:
    """Lock the supplier invoice row until the end of the transaction; False when it does not exist."""
    t = m.ap_invoices
    return lock_row(t, *_mine(t), t.c.invoice_no == int(no)) is not None


def invoice_naming(reception_no, statuses) -> str | None:
    """The supplier's number of an invoice of the company in one of these statuses whose line names the reception."""
    t, ln = m.ap_invoices, m.ap_invoice_lines
    q = (
        select(t.c.invoice_number)
        .select_from(ln.join(t, ln.c.parent_id == t.c.id))
        .where(t.c.company_id == company_id(), t.c.status.in_(list(statuses)), ln.c.reception_no == str(reception_no))
        .order_by(t.c.invoice_no)
        .limit(1)
    )
    row = _session().execute(q).first()
    return None if row is None else str(row[0] or "")


def billed_of_reception(reception_no, statuses) -> dict:
    """{PRODUCT: quantity} the invoices of the company in one of these statuses bill on the lines naming the reception."""
    t, ln = m.ap_invoices, m.ap_invoice_lines
    code = func.upper(ln.c.product_code)
    q = (
        select(code, func.coalesce(func.sum(ln.c.quantity), 0))
        .select_from(ln.join(t, ln.c.parent_id == t.c.id))
        .where(t.c.company_id == company_id(), t.c.status.in_(list(statuses)), ln.c.reception_no == str(reception_no))
        .group_by(code)
    )
    return {r[0]: Decimal(r[1]) for r in _session().execute(q)}


def _exists(table, *where) -> bool:
    q = select(table.c.id).where(table.c.company_id == company_id(), *where).limit(1)
    return _session().execute(q).first() is not None


def po_referenced(cpo) -> bool:
    """A reception or a supplier invoice refers to the purchase order."""
    r, i = m.receptions, m.ap_invoices
    return _exists(r, or_(r.c.po_no == str(cpo), r.c.unb_po_no == str(cpo))) or _exists(i, i.c.po_no == str(cpo))


def supplier_used(code) -> bool:
    """A purchase order, a reception or a supplier invoice of the supplier (ignoring case)."""
    c = str(code).lower()
    po, r, i = m.purchase_orders, m.receptions, m.ap_invoices
    return (
        _exists(po, or_(func.lower(po.c.supplier_code) == c, func.lower(po.c.unb_supplier_code) == c))
        or _exists(r, or_(func.lower(r.c.supplier_code) == c, func.lower(r.c.unb_supplier_code) == c))
        or _exists(i, ci(i.c.supplier_code) == c)
    )


def receptions_of_po(cpo, exclude=None):
    """[(NoReception, det, unb)] of the receptions of a purchase order (detail or unbilled record)."""
    s = _session()
    t = m.receptions
    q = select(t).where(t.c.company_id == company_id(), or_(t.c.po_no == str(cpo), t.c.unb_po_no == str(cpo)))
    if exclude is not None:
        q = q.where(t.c.reception_no != str(exclude))
    rows = s.execute(q.order_by(t.c.id)).mappings().all()
    lines = _lines_of(s, m.reception_lines, [r["id"] for r in rows])
    return [(r["reception_no"], *_rec_records(r, lines[r["id"]])) for r in rows]


def receptions_of_pos(pos):
    """[(NoReception, cPO, det, unb)] of the receptions of several purchase orders, in creation order."""
    pos = sorted({str(p) for p in pos if p})
    if not pos:
        return []
    s = _session()
    t = m.receptions
    q = select(t).where(t.c.company_id == company_id(), or_(t.c.po_no.in_(pos), t.c.unb_po_no.in_(pos)))
    rows = s.execute(q.order_by(t.c.id)).mappings().all()
    lines = _lines_of(s, m.reception_lines, [r["id"] for r in rows])
    return [(r["reception_no"], r["po_no"] or r["unb_po_no"] or "", *_rec_records(r, lines[r["id"]])) for r in rows]


def on_order(product=None, cpo=None) -> dict:
    """{PRODUCT: quantity} still to receive on the purchase orders not closed: ordered less what their receptions put in
    the stock, never below 0 for a product of a PO (an over-delivery on one does not hide another). One query;
    `product` / `cpo`: only that product (ignoring case) / that PO."""
    p, pl, r, rl = m.purchase_orders, m.purchase_order_lines, m.receptions, m.reception_lines
    cid = company_id()
    ordered_code, received_code = func.upper(pl.c.product_code), func.upper(rl.c.item_code)
    ordered = (
        select(p.c.po_no, ordered_code.label("product"), func.sum(pl.c.quantity).label("qty"))
        .select_from(pl.join(p, pl.c.parent_id == p.c.id))
        .where(p.c.company_id == cid, p.c.has_detail.is_(True), p.c.closed.is_not(True), pl.c.product_code != "")
        .group_by(p.c.po_no, ordered_code)
    )
    received = (
        select(r.c.po_no, received_code.label("product"), func.sum(rl.c.qty_received).label("qty"))
        .select_from(rl.join(r, rl.c.parent_id == r.c.id))
        .where(r.c.company_id == cid, r.c.stock_posted.is_(True))
        .group_by(r.c.po_no, received_code)
    )
    if product is not None:
        ordered = ordered.where(ordered_code == str(product).upper())
        received = received.where(received_code == str(product).upper())
    if cpo is not None:
        ordered = ordered.where(p.c.po_no == str(cpo))
        received = received.where(r.c.po_no == str(cpo))
    o, g = ordered.subquery(), received.subquery()
    left = func.greatest(func.coalesce(o.c.qty, 0) - func.coalesce(g.c.qty, 0), 0)
    q = (
        select(o.c.product, func.sum(left))
        .select_from(o.outerjoin(g, and_(g.c.po_no == o.c.po_no, g.c.product == o.c.product)))
        .group_by(o.c.product)
    )
    return {row[0]: Decimal(row[1] or 0) for row in _session().execute(q)}


def _set_unbilled(table, key_col, key, fmap, record, skip):
    """Only the unbilled columns of a document (and its "unbilled" extra keys): the detail of the document (status,
    stock posted, lines...) is not rewritten, so a change made by another request is not lost."""
    s = _session()
    t = table
    cid = company_id()
    row = s.execute(select(t.c.extra).where(t.c.company_id == cid, t.c[key_col] == str(key))).first()
    if row is None:
        return
    cols, unb_extra = _split(record, fmap, skip=skip)
    extra = dict(row[0] or {})
    if unb_extra:
        extra["unbilled"] = unb_extra
    else:
        extra.pop("unbilled", None)
    s.execute(
        update(t)
        .where(t.c.company_id == cid, t.c[key_col] == str(key))
        .values(
            unbilled=True,
            unbilled_order=_unbilled_order(s, t, key_col, key, True),
            extra=extra,
            **{c: cols.get(c) for c in _all_cols(fmap)},
        )
    )


def rec_set_unbilled(no, record) -> None:
    """The reception waits for an invoice again (its invoice was deleted): its unbilled record, nothing else."""
    _set_unbilled(m.receptions, "reception_no", no, m.REC_UNBILLED, record, ("NoReception",))


def po_set_unbilled(cpo, record) -> None:
    """The PO waits for an invoice again; its blanket-order flag is the one it had (kept while it was billed)."""
    t = m.purchase_orders
    blanket = _session().scalar(select(t.c.blanket_order).where(t.c.company_id == company_id(), t.c.po_no == str(cpo)))
    _set_unbilled(t, "po_no", cpo, m.PO_UNBILLED, {**record, "lBlanketOrder": bool(blanket)}, ("cPO",))


def po_of_receptions(numbers) -> dict:
    """{NoReception: its PO number} of these receptions (detail, else unbilled record), in one query."""
    nums = [str(n) for n in numbers]
    if not nums:
        return {}
    t = m.receptions
    q = select(t.c.reception_no, func.coalesce(t.c.po_no, t.c.unb_po_no)).where(
        t.c.company_id == company_id(), t.c.reception_no.in_(nums)
    )
    return {r[0]: r[1] or "" for r in _session().execute(q)}


def reception_details(supplier="", po=""):
    """[(NoReception, det)] of the receptions with a detail, of a supplier (ignoring case) and / or a PO, filtered in
    the query (the receptions an invoice line may name)."""
    s = _session()
    t = m.receptions
    q = select(t).where(*_mine(t), t.c.has_detail.is_(True))
    if supplier:
        q = q.where(func.lower(t.c.supplier_code) == str(supplier).lower())
    if po:
        q = q.where(t.c.po_no == str(po))
    rows = s.execute(q.order_by(t.c.id)).mappings().all()
    lines = _lines_of(s, m.reception_lines, [r["id"] for r in rows])
    return [(r["reception_no"], _rec_records(r, lines[r["id"]])[0]) for r in rows]


def _other_invoices(exclude_invoice):
    i = m.ap_invoices
    where = [i.c.company_id == company_id()]
    if exclude_invoice is not None:
        where.append(i.c.invoice_no != int(exclude_invoice))
    return where


def billed_lines(numbers, pos, exclude_invoice=None) -> list:
    """What the invoices (all but `exclude_invoice`) bill of these receptions and purchase orders: their lines naming one
    of the receptions, and the lines without a reception number of the invoices of these POs (decision 0047):
    [{"reception" ("" for none), "po" (of the invoice), "product", "qty", "unit", "amount"}], oldest invoice first. One
    query."""
    nums, pos = sorted({str(n) for n in numbers}), sorted({str(p) for p in pos if p})
    if not nums and not pos:
        return []
    i, lt = m.ap_invoices, m.ap_invoice_lines
    blank = or_(lt.c.reception_no.is_(None), lt.c.reception_no.in_(["", "0"]))
    q = (
        select(
            case((blank, ""), else_=lt.c.reception_no).label("reception"),
            func.coalesce(i.c.po_no, "").label("po"),
            func.coalesce(lt.c.product_code, "").label("product"),
            func.coalesce(lt.c.quantity, 1).label("qty"),
            func.coalesce(lt.c.unit_cost, 0).label("unit"),
            func.coalesce(lt.c.amount, 0).label("amount"),
        )
        .select_from(lt.join(i, lt.c.parent_id == i.c.id))
        .where(*_other_invoices(exclude_invoice), or_(lt.c.reception_no.in_(nums), and_(blank, i.c.po_no.in_(pos))))
        .order_by(i.c.invoice_no, lt.c.line_no)
    )
    return [dict(r) for r in _session().execute(q).mappings()]


# ------------------------------------------------------------------ purchase price variance (decision 0025)

PPV_COLUMNS = tuple(c.name for c in m.purchase_price_variances.c if c.name not in ("id", "company_id", "invoice_id"))


def posted_invoices_naming(no, statuses=("Posted", "Paid")) -> list:
    """The invoices in `statuses` with a line naming the reception `no`, by ERP number (the receptions put in the stock
    after their invoice was posted)."""
    i, lt = m.ap_invoices, m.ap_invoice_lines
    q = (
        select(i.c.invoice_no)
        .where(
            i.c.company_id == company_id(),
            i.c.status.in_(list(statuses)),
            select(lt.c.id).where(lt.c.parent_id == i.c.id, lt.c.reception_no == str(no)).exists(),
        )
        .order_by(i.c.invoice_no)
    )
    return [inv for n in _session().scalars(q) if (inv := inv_get(n)) is not None]


def savepoint():
    """A savepoint in the request's transaction (begin_nested): commit() keeps what was written since, rollback()
    undoes only that."""
    return _session().begin_nested()


def ppv_insert(invoice_no, rows) -> None:
    """Add the variance rows of an invoice (column names of purchase_price_variances, without the ids)."""
    if not rows:
        return
    s = _session()
    cid = company_id()
    t = m.ap_invoices
    inv_id = s.scalar(select(t.c.id).where(t.c.company_id == cid, t.c.invoice_no == int(invoice_no)))
    if inv_id is None:
        raise ValueError(f"no supplier invoice {invoice_no}")
    values = [{"company_id": cid, "invoice_id": inv_id, **{c: r.get(c) for c in PPV_COLUMNS if c in r}} for r in rows]
    s.execute(insert(m.purchase_price_variances).values(values))


def ppv_adjusted(numbers) -> dict:
    """{(NoReception, line): quantity} already adjusted by the posted invoices on these receptions' lines."""
    nums = sorted({str(n) for n in numbers if n})
    if not nums:
        return {}
    t = m.purchase_price_variances
    q = (
        select(t.c.reception_no, t.c.reception_line, func.sum(t.c.qty))
        .where(t.c.company_id == company_id(), t.c.reception_no.in_(nums))
        .group_by(t.c.reception_no, t.c.reception_line)
    )
    return {(r[0], int(r[1])): Decimal(r[2] or 0) for r in _session().execute(q)}


def _ppv_rows(q) -> list:
    return [dict(r) for r in _session().execute(q).mappings()]


def ppv_of_invoice(invoice_no) -> list:
    """The variance rows of an invoice (by its ERP number), in the order of its lines."""
    t = m.purchase_price_variances
    q = (
        select(t)
        .where(t.c.company_id == company_id(), t.c.invoice_no == int(invoice_no))
        .order_by(t.c.invoice_line, t.c.reception_no, t.c.reception_line, t.c.id)
    )
    return _ppv_rows(q)


def ppv_report(date_from=None, date_to=None, supplier="") -> list:
    """The variance rows with a difference (total_diff <> 0: absorbed by the stock and / or variance) of a period
    (invoice date) and / or a supplier (ignoring case), by invoice date and number."""
    t = m.purchase_price_variances
    q = select(t).where(t.c.company_id == company_id(), t.c.total_diff != 0)
    if date_from:
        q = q.where(t.c.invoice_date >= date_from)
    if date_to:
        q = q.where(t.c.invoice_date <= date_to)
    if supplier:
        q = q.where(ci(t.c.supplier_code) == str(supplier).lower())
    q = q.order_by(t.c.invoice_date, t.c.invoice_no, t.c.invoice_line, t.c.reception_no, t.c.reception_line, t.c.id)
    return _ppv_rows(q)
