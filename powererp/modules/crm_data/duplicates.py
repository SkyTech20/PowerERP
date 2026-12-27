"""The review of the possible duplicates and the merge of customers (docs/decisions/0041 §2.4, QA-01).

DuplicateService:
    page(args)          the pairs flagged for review (?kind=customer|lead&status=open|dismissed|merged|all)
    dismiss(id)         "not the same": the pair is closed (it is never flagged again)
    scan()              looks for the pairs of customers of the company (same e-mail, NEQ / business number or phone,
                        similar name) and flags the new ones; nothing is merged
MergeService (customers only; a manager's action, crm.duplicates:merge):
    preview(master, others)                       per field the master's value, the others' and the one kept, and
                                                  what moves (contacts, addresses, leads, activities, messages, open
                                                  quotes, draft invoices) or stays (issued invoices)
    merge(master, others, fields, versions)       in one transaction: the customers locked in id order, the iVersion
                                                  of each checked (409 stale_version), the fields chosen written on
                                                  the master (its code and id are kept), the children moved, the
                                                  others archived with cMergedInto = the master and a system message;
                                                  audited. Cannot be undone. Merging again the same customers into the
                                                  same master changes nothing and answers the same (idempotent).
A customer (or a lead) outside the caller's record scope is 404 (its existence does not leak); a customer already merged into
another one is 409 invalid_status (detail merged).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from html import escape
from typing import Any

from powererp import schemas as S
from powererp.core import clock
from powererp.core.errors import AppError, NotFound
from powererp.core.record_scope import EVERYTHING, RecordScope
from powererp.core.values import text

from .repository import CUSTOMER_MODEL, DuplicateRepository, MergeRepository, ScopeWhere

Row = dict[str, Any]
KINDS = ("customer", "lead")
STATUSES = ("open", "dismissed", "merged")
MAX_PAGE = 200
MAX_OTHERS = 10
# the fields a merge lets the user choose (the code, the status and what is computed stay the master's)
MERGE_FIELDS = tuple(f for f in S.CUSTOMER if f not in ("cCode", "lActive", "cStatus"))
SIDE_KEYS = {
    "code": "cCode",
    "no": "iNo",
    "name": "cName",
    "partner_name": "cPartnerName",
    "email": "cEmail",
    "phone": "cPhone",
    "city": "cCity",
    "status": "cStatus",
    "salesperson": "cSalesperson",
    "business_no": "cBusinessNo",
    "version": "iVersion",
}


def _shown(value: Any) -> Any:
    return "" if value is None else value


class DuplicateService:
    def __init__(
        self,
        repo: DuplicateRepository,
        customers: Any,
        username: Callable[[], str],
        lead_scope: Callable[[], RecordScope] | None = None,
    ) -> None:
        """customers: the CustomerService (its record scope); lead_scope: the caller's record scope on the leads (the
        CRM's LeadService.record_scope; none: every lead of the caller's branches)."""
        self.repo = repo
        self.customers = customers
        self.username = username
        self.lead_scope = lead_scope or (lambda: EVERYTHING)

    def _scope(self, kind: str) -> RecordScope:
        return self.lead_scope() if kind == "lead" else self.customers.scope()

    def _where(self, kind: str) -> ScopeWhere | None:
        scope = self._scope(kind)
        return None if scope.is_all else scope.where

    def lead_counts(self, ids: Iterable[int]) -> dict[int, int]:
        """The iDuplicates badge of the lead list and kanban: the open pairs whose other lead is inside the caller's
        record scope (the same pairs the lead form's list shows, of_lead)."""
        return self.repo.lead_counts(list(ids), self._where("lead"))

    def page(self, args: Mapping[str, str]) -> Row:
        kind = text(args.get("kind")) or "customer"
        if kind not in KINDS:
            raise AppError("invalid_choice", "kind")
        status = text(args.get("status")) or "open"
        if status not in (*STATUSES, "all"):
            raise AppError("invalid_choice", "status")
        try:
            page = max(1, int(args.get("page") or 1))
            size = max(1, min(int(args.get("size") or 25), MAX_PAGE))
        except ValueError:
            raise AppError("invalid_value", "page") from None
        total, rows = self.repo.page(kind, "" if status == "all" else status, self._where(kind), page, size)
        return {"total": total, "page": page, "size": size, "items": [self._view(r) for r in rows]}

    @staticmethod
    def _view(r: Row) -> Row:
        def side(s: Row) -> Row:
            return {SIDE_KEYS[k]: _shown(v) for k, v in s.items() if k in SIDE_KEYS}

        return {
            "id": r["id"],
            "cKind": r["kind"],
            "a": side(r["a"]),
            "b": side(r["b"]),
            "dScore": f"{float(r['score'] or 0):.2f}",
            "reasons": list(r["reasons"] or []),
            "cStatus": r["status"],
            "cSource": r["source"],
            "iJob": r["job_id"],
            "dCreated": r["created_at"].isoformat() if r["created_at"] else "",
            "cDecidedBy": r["decided_by"],
            "dDecided": r["decided_at"].isoformat() if r["decided_at"] else "",
        }

    def _visible(self, cand: Row | None) -> Row:
        """The pair, 404 when unknown, when one side of it is outside the caller's record scope or when a lead of it
        is outside the caller's branches (the pairs of the list, and of the lead form)."""
        if cand is None:
            raise NotFound()
        kind = cand["kind"]
        scope = self._scope(kind)
        sides = self.repo.sides(kind, [cand["record_a"], cand["record_b"]])
        if kind == "lead" and len(sides) < 2:
            raise NotFound()
        if not all(scope.allows(s.get("salesperson"), s.get("team")) for s in sides.values()):
            raise NotFound()
        return cand

    def of_lead(self, no: int) -> Row:
        """The open possible duplicates of a lead (the lead form's list, wave 6): {items: [{iNo, cName, cEmail,
        dScore, reasons}]}; 404 when the lead is unknown or outside the caller's branches or record scope; the other
        leads outside that scope are left out (the badge, lead_counts, counts the same pairs)."""
        items = self.repo.lead_pairs(no, self._where("lead"))
        if items is None:
            raise NotFound()
        return {"items": items}

    def dismiss(self, cand_id: int) -> Row:
        cand = self._visible(self.repo.get(cand_id, lock=True))
        if cand["status"] == "merged":
            raise AppError("invalid_status", "cStatus", status=409, detail="merged")
        if cand["status"] == "open":
            self.repo.decide(cand_id, "dismissed", self.username(), clock.utcnow())
        return {"id": cand_id, "cStatus": "dismissed"}

    def scan(self) -> Row:
        """Flag the pairs of customers of the company that may be duplicates (new ones only; a dismissed pair stays
        dismissed). {"found", "flagged"}: only the pairs the caller may see (as the list)."""
        pairs = self.repo.scan_customers()
        new = {(a, b) for a, b, score, why in pairs if self.repo.flag("customer", a, b, score, why, "scan")}
        found = [(a, b) for a, b, _score, _why in pairs]
        scope = self._scope("customer")
        if not scope.is_all:
            sides = self.repo.sides("customer", sorted({i for pair in found for i in pair}))
            seen = {i for i, s in sides.items() if scope.allows(s.get("salesperson"), s.get("team"))}
            found = [pair for pair in found if seen.issuperset(pair)]
        return {"found": len(found), "flagged": len(new.intersection(found))}


class MergeService:
    def __init__(
        self,
        repo: MergeRepository,
        duplicates: DuplicateRepository,
        customers: Any,
        records: Any,
        refs: Mapping[str, Callable[..., Any]],
    ) -> None:
        """customers: the CustomerService; records: the RecordLog (the system messages); refs: username() -> str,
        quotes_merged(codes, master) (QuoteService.customers_merged: the open quotes), optionally audit(event, record, before, after) (the audit log, in the request's transaction).
        """
        self.repo = repo
        self.duplicates = duplicates
        self.customers = customers
        self.records = records
        self.refs = refs

    # ------------------------------------------------------------ checks
    @staticmethod
    def _codes(master: str, others: Iterable[str]) -> tuple[str, list[str]]:
        master = text(master).strip()
        if not master:
            raise AppError("required", "master")
        out: list[str] = []
        for code in others:
            code = text(code).strip()
            if code and code.lower() not in (c.lower() for c in out):
                out.append(code)
        if not out:
            raise AppError("required", "others")
        if len(out) > MAX_OTHERS:
            raise AppError("out_of_range", "others", detail=str(MAX_OTHERS))
        if master.lower() in (c.lower() for c in out):
            raise AppError("same_customer", "others", detail=master)
        return master, out

    def _customer(self, code: str) -> Row:
        """The customer (404 unknown or outside the caller's record scope)."""
        return dict(self.customers.get(code))

    # ------------------------------------------------------------ preview
    def preview(self, master_code: str, others_codes: Iterable[str]) -> Row:
        master_code, codes = self._codes(master_code, others_codes)
        master = self._customer(master_code)
        others = [self._customer(c) for c in codes]
        for row in (master, *others):
            if row.get("cMergedInto"):
                raise AppError("invalid_status", "cMergedInto", status=409, detail="merged")
        ids = self.repo.customer_ids([r["cCode"] for r in others])
        fields = []
        for f in MERGE_FIELDS:
            values = {r["cCode"]: _shown(r.get(f)) for r in others}
            source = self._default_source(f, master, others)
            kept = master.get(f) if source == master["cCode"] else values[source]
            fields.append(
                {
                    "cField": f,
                    "master": _shown(master.get(f)),
                    "values": values,
                    "cSource": source,
                    "kept": _shown(kept),
                    "lDiffers": any(text(v) != text(master.get(f)) for v in values.values()),
                }
            )
        moves = self.repo.counts(list(ids.values()), [r["cCode"] for r in others])
        stays = {"issuedInvoices": moves.pop("issuedInvoices")}
        return {
            "master": self._summary(master),
            "others": [self._summary(r) for r in others],
            "fields": fields,
            "moves": moves,
            "stays": stays,
            "versions": {r["cCode"]: int(r.get("iVersion") or 0) for r in (master, *others)},
        }

    @staticmethod
    def _summary(r: Row) -> Row:
        keys = ("cCode", "cName", "cEmail", "cPhone", "cCity", "cStatus", "cExternalId", "cSalesperson", "iVersion")
        return {**{k: _shown(r.get(k)) for k in keys}, "iContacts": len(r.get("contacts") or [])}

    @staticmethod
    def _default_source(field: str, master: Row, others: list[Row]) -> str:
        """The record whose value is kept by default: the master's when it has one, else the first other that has
        one (a boolean or a number: the master's)."""
        if text(master.get(field)) or field.startswith(("l", "d")):
            return str(master["cCode"])
        hit = next((r for r in others if text(r.get(field))), None)
        return str((hit or master)["cCode"])

    # ------------------------------------------------------------ merge
    def merge(self, payload: Mapping[str, Any]) -> Row:
        others_in = payload.get("others")
        if not isinstance(others_in, list):
            raise AppError("required", "others")
        master_code, codes = self._codes(text(payload.get("master")), [text(c) for c in others_in])
        choices = payload.get("fields") or {}
        if not isinstance(choices, Mapping):
            raise AppError("invalid_value", "fields")
        versions = payload.get("versions")
        locked = {r["code"].lower(): r for r in self.repo.lock([master_code, *codes])}  # in id order
        master_lock = locked.get(master_code.lower())
        if master_lock is None or any(c.lower() not in locked for c in codes):
            raise NotFound()
        master = self._customer(master_lock["code"])  # read after the lock; 404 outside the record scope
        others = [self._customer(locked[c.lower()]["code"]) for c in codes]
        if all(text(r.get("cMergedInto")).lower() == master["cCode"].lower() for r in others):
            return self._answer(master, others, replayed=True)  # done before: nothing changes
        if master.get("cMergedInto"):
            raise AppError("invalid_status", "cMergedInto", status=409, detail="merged")
        for r in others:
            if r.get("cMergedInto"):
                raise AppError("invalid_status", "cMergedInto", status=409, detail="merged")
        self._check_versions(versions, [master, *others])
        unknown = [f for f in choices if f not in MERGE_FIELDS]
        if unknown:
            raise AppError("invalid_choice", "fields", detail=str(unknown[0]))
        sources = {r["cCode"].lower(): r for r in (master, *others)}
        chosen: Row = {}
        for f in MERGE_FIELDS:  # {field: the code of the customer whose value is kept}
            source = text(choices.get(f)) if f in choices else self._default_source(f, master, others)
            row = sources.get(source.lower())
            if row is None:
                raise AppError("invalid_value", "fields", detail=f)
            chosen[f] = row.get(f)
        before = {r["cCode"]: self._summary(r) for r in (master, *others)}
        other_ids = [int(locked[c.lower()]["id"]) for c in codes]
        master_id = int(master_lock["id"])
        # the external id the master takes leaves the merged customer first (it is unique)
        taken = text(chosen.get("cExternalId")).lower()
        clear = [
            i
            for c, i in zip(codes, other_ids, strict=True)
            if taken and text(locked[c.lower()]["external_id"]).lower() == taken
        ]
        other_codes = [r["cCode"] for r in others]
        self.repo.archive(other_ids, master["cCode"], clear)
        saved = self.customers.update([master["cCode"]], {**master, **chosen, "iVersion": master.get("iVersion")})
        self.repo.move_children(other_ids, master_id)
        self.repo.repoint(other_ids, other_codes, master_id, master["cCode"], text(saved.get("cName")))
        self.refs["quotes_merged"](other_codes, master["cCode"])
        who, now = self.refs["username"](), clock.utcnow()
        self.duplicates.merged("customer", other_ids, who, now)
        for code, oid in zip(other_codes, other_ids, strict=True):
            body = escape(f"{code} → {master['cCode']}")
            self.records.log(CUSTOMER_MODEL, oid, "system", subject="customer_merged", body_html=body)
        self.records.log(
            CUSTOMER_MODEL,
            master_id,
            "system",
            subject="customer_merged",
            body_html=escape(f"{', '.join(other_codes)} → {master['cCode']}"),
        )
        audit = self.refs.get("audit")
        if audit is not None:
            after = {
                master["cCode"]: self._summary(saved),
                **{c: {"cMergedInto": master["cCode"]} for c in other_codes},
            }
            audit("customer_merge", master["cCode"], before, after)
        return self._answer(self._customer(master["cCode"]), [self._customer(c) for c in other_codes], replayed=False)

    @staticmethod
    def _check_versions(versions: Any, rows: list[Row]) -> None:
        """versions: {code: iVersion} of every customer of the merge (as the preview gave them)."""
        if not isinstance(versions, Mapping):
            raise AppError("required", "versions")
        sent = {text(k).lower(): v for k, v in versions.items()}
        for r in rows:
            if r["cCode"].lower() not in sent:
                raise AppError("required", "versions", detail=r["cCode"])
            try:
                version = int(text(sent[r["cCode"].lower()]))
            except ValueError:
                raise AppError("invalid_value", "versions", detail=r["cCode"]) from None
            current = int(r.get("iVersion") or 0)
            if version != current:
                raise AppError("stale_version", "versions", status=409, detail=f"{r['cCode']}:{current}")

    def _answer(self, master: Row, others: list[Row], replayed: bool) -> Row:
        return {
            "master": self.customers.view(master),
            "merged": [r["cCode"] for r in others],
            "lReplayed": replayed,
        }
