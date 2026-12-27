"""CRM data: the import of customers, contacts and leads, the review of the possible duplicates and the merge of
customers (docs/decisions/0041 §2.4, wave W2 task A; QA-01). Plan feature crm.advanced (Team and up); screens
crm.import and crm.duplicates (static/js/screens/crm-import.js, crm-duplicates.js). Every route is under /api/v1.

Import (crm.import):
GET  /api/v1/imports                          the last imports of the company
POST /api/v1/imports                          multipart (kind, file) or JSON {kind, cFileName, cContent (base64)}:
                                              read, mapped and planned; nothing written to the records (201, ready)
GET  /api/v1/imports/<id>  ?action=&page=&size=   the job, its counts, the fields of its kind, a page of its rows
POST /api/v1/imports/<id>/preview {mapping}   the mapping changed ({column: field}): planned again
POST /api/v1/imports/<id>/confirm             written (Idempotency-Key; a second confirm writes nothing)
Duplicates and merge (crm.duplicates):
GET  /api/v1/crm/duplicates ?kind=customer|lead&status=open|dismissed|merged|all&page=&size=
GET  /api/v1/crm/leads/<no>/duplicates        the open possible duplicates of a lead (the lead form, crm.pipeline)
POST /api/v1/crm/duplicates/scan              flag the possible duplicates among the customers
POST /api/v1/crm/duplicates/<id>/dismiss      not the same
GET  /api/v1/customers/<code>/merge-preview?others=a,b
POST /api/v1/customers/merge {master, others[], fields{field: code}, versions{code: iVersion}}  (Idempotency-Key)

Other modules are reached through the container: customers (CustomerService), crm (LeadService), records (the
chatter), usage (the contacts limit), audit.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from flask import Blueprint, Flask, jsonify, request

from powererp import config
from powererp.container import Container
from powererp.core import capabilities, tenant
from powererp.core.errors import AppError
from powererp.core.http import json_payload
from powererp.core.idempotency import idempotent
from powererp.core.security import current_username
from powererp.core.values import text

from .duplicates import DuplicateService, MergeService
from .imports import ImportService, decode_content
from .repository import DuplicateRepository, ImportRepository, MergeRepository

__all__ = ["DuplicateService", "ImportService", "MergeService", "register"]

FEATURE = "crm.advanced"  # the plan feature of the duplicates (decision 0041 §12.1)


def _upload() -> tuple[str, str, bytes]:
    """(kind, file name, bytes) of an import request: multipart (kind, file), or JSON with the file in base64."""
    sent = request.files.get("file")
    if sent is not None:
        return text(request.form.get("kind")), text(sent.filename), sent.read()
    if request.mimetype == "multipart/form-data":
        raise AppError("required", "file")
    body = json_payload()
    if not text(body.get("cContent")):
        raise AppError("required", "file")
    return text(body.get("kind")), text(body.get("cFileName")), decode_content(body.get("cContent"))


def register(app: Flask, c: Container) -> None:
    imports_repo, dup_repo, merge_repo = ImportRepository(), DuplicateRepository(), MergeRepository()
    customers = c.get("customers")
    refs: dict[str, Any] = {"username": current_username, "lead_by_external_id": imports_repo.lead_by_external_id}
    if "usage" in c:  # the plan's limit of active contacts (decision 0040 §6)
        refs["contacts_limit"] = lambda n: c.get("usage").check_limit(tenant.company_id(), "contacts", n)
    if "crm_assignment" in c:
        refs["assignment_lock"] = c.get("crm_assignment").lock
    imports = c.register(
        "crm_imports", ImportService(imports_repo, dup_repo, merge_repo, customers, c.get("crm"), refs)
    )
    crm = c.get("crm")
    duplicates = c.register(
        "crm_duplicates",
        DuplicateService(dup_repo, customers, current_username, lead_scope=lambda: crm.record_scope()),
    )

    def lead_duplicate_counts(ids: Sequence[int]) -> dict[int, int]:
        """The iDuplicates of the CRM's lead list and kanban: only with the plan's crm.advanced (always in single
        tenant mode), counted inside the caller's record scope like the lead form's list."""
        if config.is_saas() and not capabilities.allows(tenant.company_id(), FEATURE, "view"):
            return {}
        return duplicates.lead_counts(ids)

    crm.duplicate_counts = lead_duplicate_counts

    def audit(event: str, record: str, before: dict, after: dict) -> None:
        c.get("audit").record(
            "change",
            event,
            current_username(),
            screen="crm.duplicates",
            method="POST",
            path=request.path,
            record=record,
            before=before,
            after=after,
            own_transaction=False,  # kept only with the merge it describes
        )

    merges = c.register(
        "customer_merge",
        MergeService(
            merge_repo,
            dup_repo,
            customers,
            c.get("records"),
            {
                "username": current_username,
                "quotes_merged": lambda codes, master: c.get("quotes").customers_merged(codes, master),
                **({"audit": audit} if "audit" in c else {}),
            },
        ),
    )

    bp = Blueprint("crm_data", __name__)

    @bp.route("/api/v1/imports", methods=["GET"])
    def imports_list():
        return jsonify({"items": imports.jobs()})

    @bp.route("/api/v1/imports", methods=["POST"])
    @idempotent
    def import_create():
        kind, filename, content = _upload()
        return jsonify(imports.upload(kind, filename, content)), 201

    @bp.route("/api/v1/imports/<int:job_id>")
    def import_item(job_id):
        return jsonify(imports.job(job_id, request.args))

    @bp.route("/api/v1/imports/<int:job_id>/preview", methods=["POST"])
    def import_preview(job_id):
        return jsonify(imports.preview(job_id, json_payload().get("mapping")))

    @bp.route("/api/v1/imports/<int:job_id>/confirm", methods=["POST"])
    @idempotent
    def import_confirm(job_id):
        return jsonify(imports.confirm(job_id))

    @bp.route("/api/v1/crm/duplicates")
    def duplicates_list():
        return jsonify(duplicates.page(request.args))

    @bp.route("/api/v1/crm/leads/<int:no>/duplicates")
    def lead_duplicates(no):
        return jsonify(duplicates.of_lead(no))

    @bp.route("/api/v1/crm/duplicates/scan", methods=["POST"])
    @idempotent
    def duplicates_scan():
        return jsonify(duplicates.scan())

    @bp.route("/api/v1/crm/duplicates/<int:cand_id>/dismiss", methods=["POST"])
    @idempotent
    def duplicate_dismiss(cand_id):
        return jsonify(duplicates.dismiss(cand_id))

    @bp.route("/api/v1/customers/<code>/merge-preview")
    def merge_preview(code):
        others = [x for x in text(request.args.get("others")).split(",") if x.strip()]
        return jsonify(merges.preview(code, others))

    @bp.route("/api/v1/customers/merge", methods=["POST"])
    @idempotent
    def customers_merge():
        return jsonify(merges.merge(json_payload()))

    app.register_blueprint(bp)

    def clear() -> None:
        imports_repo.clear()
        dup_repo.clear()

    # the imports and the pairs name records by id: emptied by a reset of the demo data and by a clear
    c.get("lifecycle").add_dataset(
        {"import_jobs": []}, lambda _data: clear(), clear, lambda: imports_repo.count() + dup_repo.count() > 0
    )
