"""The import of customers, contacts and leads from a CSV or Excel file (docs/decisions/0041 §2.4, QA-01).

    upload(kind, filename, content)   reads the file, proposes a mapping and plans every row: a job "ready"
    preview(job_id, mapping)          the mapping changed: every row planned again
    confirm(job_id)                   plans again on the data of now, then writes: the job is "done"
    job(job_id, args) / jobs()        a job with a page of its rows / the last ones

Nothing is written to the customers, contacts or leads before confirm (the job and its rows are). The plan of a row:
- update: its external id is a customer's (a lead's) -> that exact record is updated, never another one (a merged
  customer's id leads to the customer it was merged into); a customer code already used is updated too;
- flag: no known external id, but the normalized e-mail, phone or NEQ / business number is a customer's, or the
  normalized name is similar (trigram >= 0.6): created, and the pair is kept for review (crm_duplicate_candidates,
  open), never merged; for leads: the same e-mail or phone;
- create: otherwise; error: the row cannot be written (code / field, as the API's errors); skip: nothing to change.
A record outside the caller's record scope or branches is never told: its external id is an error row not_found without
its number, and a possible duplicate is flagged without its code. A user whose record scope is not `all` sees, changes
and confirms only its own imports (404 for the others): the rows hold personal data.
An empty cell never erases a value. A contact row names its customer by external id or code and is matched to one of
its contacts by e-mail, else by name (updated), else added.

Before writing, the contacts the import adds are checked against the plan's limit (Free: 100 active contacts, 0040
§6): over it, nothing is written and the answer is 409 limit_reached/contacts with detail {limit, used, plans, adding,
fit} (fit: how many more contacts the plan takes). Then every row is written in a savepoint of the request's
transaction through the services of customers and leads (their rules, limits and record scope apply): a row refused
by a rule is an error row, the others are written.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, cast

from powererp.core import clock
from powererp.core.errors import AppError, NotFound
from powererp.core.values import text
from powererp.modules.crm.service import MAX_TEXT, phone_norm
from powererp.modules.sales.normalize import (
    normalize_business_no,
    normalize_email,
    normalize_name,
    normalize_phone,
)

from . import parsing
from .repository import DuplicateRepository, ImportRepository, MergeRepository, ScopeWhere

Row = dict[str, Any]
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TRUE = frozenset({"1", "true", "yes", "y", "x", "oui", "o", "vrai"})
MAX_PAGE = 200
# the fields of a customers row that describe its contact (the others are the customer's)
CONTACT_FIELDS = {"cContactName": "cName", "cContactEmail": "cEmail", "cContactPhone": "cPhone"}
CONTACT_FLAGS = ("lBilling", "lPurchasing", "lPrimary")
MERGE_HOPS = 10  # a merged customer's id follows merged_into this far at most


@dataclass
class Plan:
    """What a row does (planned or done)."""

    id: int
    row_no: int
    values: dict[str, str]
    action: str = "create"
    record_code: str = ""
    error: str = ""
    error_field: str = ""
    candidate: str = ""
    adds: int = 0  # active contacts it adds (the plan's limit)
    target: Any = None  # the customer code / lead number it updates
    matches: list[Row] = field(default_factory=list)

    @property
    def external_id(self) -> str:
        return self.values.get("cExternalId") or self.values.get("cCustomerExternalId") or ""

    def fail(self, error: str, fld: str = "", detail: str = "") -> None:
        self.action, self.error, self.error_field, self.candidate = "error", error, fld, detail

    def result(self) -> Row:
        return {
            "id": self.id,
            "action": self.action,
            "external_id": self.external_id,
            "record_code": self.record_code,
            "error": self.error,
            "field": self.error_field,
            "candidate": self.candidate,
        }


def decode_content(value: Any) -> bytes:
    """The bytes of a file sent as base64 in JSON (the screen); 422 invalid_file/file when it is not."""
    raw = text(value)
    if "," in raw[:100] and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise AppError("invalid_file", "file", detail="unreadable") from None


class ImportService:
    def __init__(
        self,
        repo: ImportRepository,
        duplicates: DuplicateRepository,
        merges: MergeRepository,
        customers: Any,
        leads: Any,
        refs: Mapping[str, Callable[..., Any]],
    ) -> None:
        """customers: the CustomerService (find, get, create, update, scope, repo.external_id_owner); leads: the
        LeadService (create, update, find_unscoped, record_scope); refs: username() -> str, lead_by_external_id(id, scope) -> {no,
        status, visible} | None, and optionally contacts_limit(adding) (409 limit_reached over the plan's limit)."""
        self.repo = repo
        self.duplicates = duplicates
        self.merges = merges
        self.customers = customers
        self.leads = leads
        self.refs = refs

    # ------------------------------------------------------------ the job
    def upload(self, kind: str, filename: str, content: bytes) -> Row:
        if kind not in parsing.KINDS:
            raise AppError("invalid_choice", "kind")
        if not content:
            raise AppError("required", "file")
        headers, body = parsing.read_table(filename, content)
        mapping = parsing.auto_mapping(kind, headers)
        filename = parsing.CONTROL.sub("", text(filename)) or "import.csv"
        job_id = self.repo.insert_job(kind, filename, headers, mapping, self.refs["username"]())
        self.repo.insert_rows(job_id, [(no, dict(zip(headers, cells, strict=True))) for no, cells in body])
        job = self._job(job_id)
        if self._mapping_ok(kind, mapping, headers):
            self.repo.save_results([p.result() for p in self._plan(job)])
        return self.job(job_id)

    @staticmethod
    def _mapping_ok(kind: str, mapping: Mapping[str, str], headers: list[str]) -> bool:
        try:
            parsing.check_mapping(kind, mapping, headers)
        except AppError:
            return False
        return True

    def _only_by(self) -> str | None:
        """The user whose imports the caller is limited to: itself, None (every import) for the record scope `all`."""
        return None if self.customers.scope().is_all else text(self.refs["username"]())

    def _job(self, job_id: int, lock: bool = False) -> Row:
        job = self.repo.job(job_id, by=self._only_by(), lock=lock)
        if job is None:
            raise NotFound()
        return job

    def preview(self, job_id: int, mapping: Any) -> Row:
        """The rows planned again with this mapping ({column: field}); the job must still be ready."""
        job = self._job(job_id, lock=True)
        if job["status"] != "ready":
            raise AppError("invalid_status", "cStatus", status=409, detail=job["status"])
        job["mapping"] = parsing.check_mapping(job["kind"], mapping, list(job["columns"]))
        self.repo.update_job(job_id, mapping=job["mapping"])
        self.repo.save_results([p.result() for p in self._plan(job)])
        return self.job(job_id)

    def confirm(self, job_id: int) -> Row:
        """Write the rows of a ready job (planned again on the data of now); a done job is answered as it is (a
        second confirm writes nothing)."""
        job = self._job(job_id, lock=True)
        if job["status"] == "done":
            return self.job(job_id)
        if job["status"] != "ready":
            raise AppError("invalid_status", "cStatus", status=409, detail=job["status"])
        parsing.check_mapping(job["kind"], job["mapping"], list(job["columns"]))
        lock = self.refs.get("assignment_lock")
        if lock is not None and job["kind"] == "leads":
            lock()  # its new leads go to several teams: not at the same time as "Assign now" or another import
        plans = self._locked_plan(job)
        self._check_limit(sum(p.adds for p in plans if p.action in ("create", "flag", "update")))
        for p in plans:
            if p.action in ("create", "flag", "update"):
                self._write(job, p)
        self.repo.save_results([p.result() for p in plans])
        done = [p.action for p in plans]
        self.repo.update_job(
            job_id,
            status="done",
            dry_run=False,
            finished_at=clock.utcnow(),
            created=done.count("create") + done.count("flag"),
            updated=done.count("update"),
            flagged=done.count("flag"),
            errors=done.count("error"),
        )
        return self.job(job_id)

    def _locked_plan(self, job: Row) -> list[Plan]:
        """The plan on records nobody else changes: the ones it updates are locked in id order before the limit locks
        the company (a conversion, or a save of a customer, takes its record first too, or both dead lock), and planned
        again as they are then. A record that only the new plan updates (created or merged meanwhile) is locked too.
        """
        locked: set[Any] = set()
        while True:
            plans = self._plan(job)
            targets = {p.target for p in plans if p.target is not None and p.action != "error"} - locked
            if not targets:
                return plans
            if job["kind"] == "leads":
                self.repo.lock_leads(sorted(targets))
            else:
                self.merges.lock(sorted(targets))
            locked |= targets

    def _check_limit(self, adding: int) -> None:
        check = self.refs.get("contacts_limit")
        if check is None or adding <= 0:
            return
        try:
            check(adding)
        except AppError as e:
            if e.code != "limit_reached" or not isinstance(e.detail, Mapping):
                raise
            info = cast(Mapping[str, Any], e.detail)
            fit = max(0, int(info.get("limit") or 0) - int(info.get("used") or 0))
            raise AppError(
                "limit_reached", e.field, status=409, detail=cast(Any, {**info, "adding": adding, "fit": fit})
            ) from None

    # ------------------------------------------------------------ reads
    def jobs(self) -> list[Row]:
        return [self._view(j) for j in self.repo.jobs(by=self._only_by())]

    def job(self, job_id: int, args: Mapping[str, str] | None = None) -> Row:
        """The job with its counts, the fields of its kind and a page of its rows (?action=&page=&size=)."""
        args = args or {}
        job = self._job(job_id)
        try:
            page = max(1, int(args.get("page") or 1))
            size = max(1, min(int(args.get("size") or 50), MAX_PAGE))
        except ValueError:
            raise AppError("invalid_value", "page") from None
        action = text(args.get("action"))
        if action and action not in ("create", "update", "flag", "error", "skip"):
            raise AppError("invalid_choice", "action")
        total, rows = self.repo.page(job_id, action, page, size)
        out = self._view(job)
        out["fields"] = [
            {"cField": f, "lRequired": f in parsing.REQUIRED[job["kind"]]} for f in parsing.FIELDS[job["kind"]]
        ]
        out["mappingError"] = self._mapping_problem(job)
        out["rows"] = {
            "total": total,
            "page": page,
            "size": size,
            "items": [
                {
                    "iRow": r["row_no"],
                    "cAction": r["action"],
                    "cExternalId": r["external_id"],
                    "cRecord": r["record_code"],
                    "cError": r["error"],
                    "cField": r["field"],
                    "cCandidate": r["candidate"],
                    "data": r["data"],
                }
                for r in rows
            ],
        }
        return out

    @staticmethod
    def _mapping_problem(job: Row) -> Row | None:
        try:
            parsing.check_mapping(job["kind"], job["mapping"], list(job["columns"]))
        except AppError as e:
            return {"error": e.code, "field": e.field, "detail": e.detail}
        return None

    def _view(self, job: Row) -> Row:
        counts = self.repo.counts(job["id"])
        return {
            "id": job["id"],
            "cKind": job["kind"],
            "cFileName": job["filename"],
            "cStatus": job["status"],
            "lDryRun": bool(job["dry_run"]),
            "columns": list(job["columns"]),
            "mapping": dict(job["mapping"]),
            "counts": {
                "total": sum(counts.values()),
                **{a: counts.get(a, 0) for a in ("create", "update", "flag", "error", "skip")},
            },
            "cCreatedBy": job["created_by"],
            "dCreated": job["created_at"].isoformat() if job["created_at"] else "",
            "dFinished": job["finished_at"].isoformat() if job["finished_at"] else "",
        }

    # ------------------------------------------------------------ planning
    def _plan(self, job: Row) -> list[Plan]:
        kind, headers, mapping = job["kind"], list(job["columns"]), job["mapping"]
        plans = [
            Plan(r["id"], r["row_no"], parsing.mapped(mapping, headers, r["data"])) for r in self.repo.rows(job["id"])
        ]
        seen: dict[str, int] = {}  # external id / code (lower) -> the first row that has it
        for p in plans:
            try:
                self._check_values(kind, p)
                if p.action == "error":
                    continue
                key = (p.values.get("cExternalId") or "").lower()
                if key and key in seen:
                    p.fail("duplicate", "cExternalId", str(seen[key]))
                    continue
                if key:
                    seen[key] = p.row_no
                {"customers": self._plan_customer, "contacts": self._plan_contact, "leads": self._plan_lead}[kind](p)
            except AppError as e:
                p.fail(e.code, e.field or "", text(e.detail) if not isinstance(e.detail, dict) else "")
        return plans

    @staticmethod
    def _check_values(kind: str, p: Plan) -> None:
        for f in ("cEmail", "cContactEmail"):
            if p.values.get(f) and not EMAIL.match(p.values[f]):
                p.fail("invalid_email", f)
                return
        if kind == "contacts" and not (p.values.get("cCustomerExternalId") or p.values.get("cCustomer")):
            p.fail("required", "cCustomer")

    def _customer_by_external_id(self, external_id: str) -> str | None:
        """The code of the customer with this external id, following merged_into to the one it was merged into."""
        code = self.customers.repo.external_id_owner(external_id)
        for _ in range(MERGE_HOPS):
            if not code:
                break
            into = self.merges.merged_into(code)
            if not into:
                break
            code = into
        return code or None

    def _in_scope(self, customer: Row | None) -> bool:
        return customer is not None and self.customers.scope().allows(
            customer.get("cSalesperson"), customer.get("cTeam")
        )

    def _plan_customer(self, p: Plan) -> None:
        v = p.values
        code = self._customer_by_external_id(v["cExternalId"]) if v.get("cExternalId") else None
        if code is None and v.get("cCode"):
            found = self.customers.find(v["cCode"])
            if found is not None:
                if not self._in_scope(found):
                    p.fail("not_found")
                    return
                if v.get("cExternalId") and found.get("cExternalId"):  # another external id: not this customer
                    p.fail("duplicate", "cCode", found["cCode"])
                    return
                code = found["cCode"]
        if code is not None:
            current = self.customers.find(code)
            if not self._in_scope(current):
                p.fail("not_found")
                return
            p.action, p.target, p.record_code = "update", current["cCode"], current["cCode"]
            p.adds = self._contact_adds(current, self._contact_of(v))
            return
        if not v.get("cName"):
            p.fail("required", "cName")
            return
        p.matches = self.duplicates.customer_matches(
            normalize_email(v.get("cEmail")),
            normalize_name(v.get("cName")),
            normalize_phone(v.get("cPhone")),
            normalize_business_no(v.get("cBusinessNo")),
        )
        p.action = "flag" if p.matches else "create"
        p.candidate = self._candidate("customer", p.matches)
        p.record_code = (v.get("cCode") or "").upper()
        p.adds = 0 if (v.get("cStatus") or "").lower() == "archived" else 1

    def _plan_contact(self, p: Plan) -> None:
        v = p.values
        code = (self._customer_by_external_id(v["cCustomerExternalId"]) if v.get("cCustomerExternalId") else None) or (
            self.customers.find(v["cCustomer"]) or {}
        ).get("cCode")
        current = self.customers.find(code) if code else None
        if current is None:
            p.fail("unknown_ref", "cCustomer")
            return
        if not self._in_scope(current):
            p.fail("not_found")
            return
        if not v.get("cName"):
            p.fail("required", "cName")
            return
        p.target, p.record_code = current["cCode"], current["cCode"]
        existing = self._match_contact(current.get("contacts") or [], v.get("cName", ""), v.get("cEmail", ""))
        p.action = "update" if existing is not None else "create"
        p.adds = self._contact_adds(current, v)

    def _lead_scope(self) -> ScopeWhere | None:
        """The caller's record scope on the leads (the CRM's), None for `all`."""
        scope = self.leads.record_scope()
        return None if scope.is_all else scope.where

    def _plan_lead(self, p: Plan) -> None:
        v = p.values
        external_id = v.get("cExternalId")
        lead = self.refs["lead_by_external_id"](external_id, self._lead_scope()) if external_id else None
        if lead is not None:
            if not lead["visible"]:  # outside the caller's branches or record scope: its number does not leak
                p.fail("not_found")
                return
            if lead["status"] != "open":
                p.fail("invalid_status", "cStatus", lead["status"])
                return
            p.action, p.target, p.record_code = "update", int(lead["no"]), str(lead["no"])
        elif not v.get("cName"):
            p.fail("required", "cName")
            return
        for f, longest in MAX_TEXT.items():  # refused by the CRM when the row is written
            if len(v.get(f) or "") > longest:
                p.fail("out_of_range", f)
                return
        if lead is not None:
            return
        email = normalize_email(v.get("cEmail"))
        phone = phone_norm(v.get("cPhone") or v.get("cMobile") or "")
        p.matches = self.duplicates.lead_matches(email, phone, scope=self._lead_scope())
        p.action = "flag" if p.matches else "create"
        p.candidate = self._candidate("lead", p.matches)
        p.adds = 0 if v.get("cCustomer") else 1

    # ------------------------------------------------------------ contacts of a customer
    @staticmethod
    def _contact_of(values: Mapping[str, str]) -> dict[str, str]:
        return {to: values[f] for f, to in CONTACT_FIELDS.items() if values.get(f)}

    @staticmethod
    def _match_contact(contacts: list[Row], name: str, email: str) -> Row | None:
        if email:
            hit = next((c for c in contacts if text(c.get("cEmail")).lower() == email.lower()), None)
            if hit is not None:
                return hit
        if name:
            return next((c for c in contacts if text(c.get("cName")).lower() == name.lower()), None)
        return None

    def _contact_adds(self, customer: Row, contact: Mapping[str, str]) -> int:
        """1 when the contact is new to an active customer that already has one (its first contact takes the place
        the customer itself had), else 0."""
        if not contact.get("cName") and not contact.get("cEmail"):
            return 0
        contacts = customer.get("contacts") or []
        if self._match_contact(contacts, contact.get("cName", ""), contact.get("cEmail", "")) is not None:
            return 0
        return 1 if customer.get("lActive") and contacts else 0

    @classmethod
    def _with_contact(cls, contacts: list[Row], values: Mapping[str, str]) -> list[Row]:
        """The contacts with this one updated (matched by e-mail, else name; empty cells keep their value) or added."""
        out = [dict(c) for c in contacts]
        new = {k: v for k, v in values.items() if v}
        for flag in CONTACT_FLAGS:
            if flag in new:
                new[flag] = new[flag].strip().lower() in TRUE  # type: ignore[assignment]
        hit = cls._match_contact(out, values.get("cName", ""), values.get("cEmail", ""))
        if hit is None:
            out.append({"cName": "", "cEmail": "", "cPhone": "", **new})
        else:
            hit.update(new)
        return out

    # ------------------------------------------------------------ writing
    def _write(self, job: Row, p: Plan) -> None:
        """One row in a savepoint: refused by a rule, it becomes an error row and the others go on."""
        from powererp import database

        try:
            with database.current().begin_nested():
                {"customers": self._write_customer, "contacts": self._write_contact, "leads": self._write_lead}[
                    job["kind"]
                ](job, p)
        except AppError as e:
            p.fail(e.code, e.field or "", text(e.detail) if not isinstance(e.detail, dict) else "")

    def _customer_payload(self, values: Mapping[str, str]) -> Row:
        out: Row = {k: v for k, v in values.items() if v and k not in CONTACT_FIELDS}
        if "cLang" in out:
            out["cLang"] = out["cLang"].lower()[:2]
        if "cStatus" in out:
            out["cStatus"] = out["cStatus"].lower()
        return out

    def _write_customer(self, job: Row, p: Plan) -> None:
        contact = self._contact_of(p.values)
        if p.action == "update":
            current = self.customers.get(p.target)
            payload = {**current, **self._customer_payload(p.values)}
            if contact:
                payload["contacts"] = self._with_contact(current.get("contacts") or [], contact)
            saved = self.customers.update([p.target], payload)
            p.record_code = saved["cCode"]
            return
        payload = self._customer_payload(p.values)
        if contact:
            payload["contacts"] = self._with_contact([], contact)
        saved = self.customers.create(payload)
        p.record_code = saved["cCode"]
        new_id = self.merges.customer_ids([saved["cCode"]]).get(saved["cCode"])
        matches = self.duplicates.customer_matches(
            saved.get("cEmailNorm") or "",
            saved.get("cNameNorm") or "",
            saved.get("cPhoneNorm") or "",
            saved.get("cBusinessNoNorm") or "",
            exclude_id=new_id,
        )
        self._flag(job, p, "customer", new_id, matches)

    def _candidate(self, kind: str, matches: list[Row]) -> str:
        """The code (customer) or number (lead) of the best match the caller may see, else "": a record outside the
        caller's record scope (or branches, for a lead) is flagged for review but never named (its existence does not
        leak, as a 404 elsewhere)."""
        if kind == "customer":
            scope = self.customers.scope()
            hit = next((m for m in matches if scope.allows(m.get("salesperson"), m.get("team"))), None)
            return str(hit["cCode"]) if hit else ""
        hit = next((m for m in matches if m["visible"]), None)
        return str(hit["iNo"]) if hit else ""

    def _flag(self, job: Row, p: Plan, kind: str, new_id: int | None, matches: list[Row]) -> None:
        """The possible duplicates of a record just created: kept for review (never merged); the row is "flag"."""
        if new_id is None or not matches:
            p.action, p.candidate = "create", ""
            return
        for m in matches:
            self.duplicates.flag(kind, new_id, m["id"], m["score"], m["reasons"], "import", job["id"])
        p.action, p.candidate = "flag", self._candidate(kind, matches)

    def _write_contact(self, job: Row, p: Plan) -> None:
        current = self.customers.get(p.target)
        values = {k: v for k, v in p.values.items() if k not in ("cCustomer", "cCustomerExternalId")}
        payload = {**current, "contacts": self._with_contact(current.get("contacts") or [], values)}
        self.customers.update([p.target], payload)

    def _write_lead(self, job: Row, p: Plan) -> None:
        values: Row = {k: v for k, v in p.values.items() if v}
        if p.action == "update":
            self.leads.update(int(p.target), values)
            return
        saved = self.leads.create(values)
        p.record_code = str(saved["iNo"])
        # not through the caller's record scope: the import may give the lead to a colleague (0045 C2)
        new_id = int(self.leads.find_unscoped(saved["iNo"])["id"])
        matches = self.duplicates.lead_matches(
            saved.get("cEmailNorm") or "", saved.get("cPhoneNorm") or "", exclude_id=new_id, scope=self._lead_scope()
        )
        self._flag(job, p, "lead", new_id, matches)
