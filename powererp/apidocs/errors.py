"""The catalogue of the error codes of the API: {"error": code, "field"?: name, "detail"?: text} (decision 0033).

The screens translate each code (err.<code> in static/i18n*.js); a client reads the code, never a message. The status
here is the usual one; a route may answer a code with another status (its own list says so). tests/test_apidocs.py
fails when the code raises an error code that is not in this catalogue.
"""

from __future__ import annotations

from powererp.modules.auth.service import MIN_PASSWORD

# code -> (usual HTTP status, meaning)
ERRORS: dict[str, tuple[int, str]] = {
    # access (the guard of every request, decisions 0005, 0014, 0034)
    "unauthorized": (
        401,
        "No session cookie, no valid `X-API-Key` and no `Authorization: Bearer` header; or a route "
        "of a person's own account called without a person (an API key or an Agent Key).",
    ),
    "invalid_key": (401, "The Agent Key is unknown, revoked, expired or malformed (one answer for all)."),
    "forbidden": (
        403,
        "The caller may not call this route: the role lacks the permission, the route is for "
        "administrators (refused to `ERP_API_KEY`), or for a signed-in administrator only (refused to an "
        "Agent Key and to `ERP_API_KEY`).",
    ),
    "csrf": (
        403,
        "A change (POST, PUT, PATCH, DELETE) sent with the session cookie without the header "
        "`X-Requested-With: PowerERP` (or an `Origin` / `Referer` of the ERP's own address).",
    ),
    "context_forbidden": (
        403,
        "The `X-Company` / `X-Branch` header (or the company / branch asked) is not one the caller may use: another "
        "account's, a company or branch not listed for a sub-user, a branch of another company, or an inactive branch "
        "(decision 0038).",
    ),
    "no_branch": (
        403,
        "The user has no active branch left that it may use: only the account routes answer (decision 0038).",
    ),
    "module_locked": (
        403,
        "No plan of the account opens this module (`field` = the module): see My plan (decision 0038, SaaS mode).",
    ),
    "module_read_only": (
        403,
        "The plan of this module ended: its data can be read and exported, not changed, until the end of the "
        "read-only window (`field` = the module).",
    ),
    "account_suspended": (
        403,
        "The account is suspended or closing: only reads and the routes of one's own account answer (decision 0038).",
    ),
    "policy_acceptance_required": (
        403,
        "A newer version of the terms of service or the privacy policy must be accepted first (`detail`: the "
        "`[{policy, version}]` to accept; 400 with `field` `accepted` when an invitation does not accept them).",
    ),
    "agent_no_password": (403, "An Agent Key sent a `password` field: a key never sets or changes a password."),
    "self_approval": (403, "The person who submitted a recipe cannot approve it."),
    "too_many_attempts": (
        429,
        "Too many failed sign-ins (or wrong Agent Keys) from this address: wait `ERP_LOGIN_IP_MINUTES` minutes "
        "(no `Retry-After` header).",
    ),
    "rate_limited": (
        429,
        "The Agent Key made more than `ERP_AGENT_RATE_LIMIT` calls this minute; the `Retry-After` "
        "header gives the seconds to wait.",
    ),
    "locked": (423, "The account is locked after too many wrong passwords."),
    "bad_login": (401, "Unknown user, wrong password, inactive user or user without a password (one answer for all)."),
    "bad_password": (400, "The current password is wrong."),
    "bad_signature": (400, "The second signature (user and password of another person) is wrong."),
    # the request itself
    "invalid_body": (400, "The body is not a JSON object (or a part of it has the wrong shape, see `field`)."),
    "too_large": (413, "The body is larger than `ERP_MAX_CONTENT_LENGTH` (10 MB by default)."),
    "not_found": (404, "No record with this key, or no such route (also an unknown action in the path)."),
    "method_not_allowed": (
        405,
        "The route does not take this HTTP method; the `Allow` header lists the ones it takes.",
    ),
    "conflict": (
        409,
        "Another request changed or holds the same rows (unique violation, lock, deadlock): read the "
        "record again and retry.",
    ),
    "server_error": (500, "An unexpected error; the cause is in the server log, never in the answer."),
    # values of the fields (`field` names the field; for a line, the list: lines, materials...)
    "required": (400, "A required field (or query parameter) is empty."),
    "invalid_value": (400, "The value does not have the expected form (a code with characters not allowed...)."),
    "invalid_choice": (400, "The value is not one of the allowed values."),
    "invalid_date": (400, "Not a day `YYYY-MM-DD` (or a date out of the allowed range)."),
    "invalid_dates": (400, "The validity dates of the rates overlap or are in the wrong order."),
    "invalid_range": (400, "The end of a range is before its start."),
    "invalid_period": (400, "The period asked is not valid (end before start, too long)."),
    "invalid_time": (400, "Not a time `HH:MM`."),
    "invalid_weekday": (400, "Not a day of the week (1 Monday to 7 Sunday)."),
    "invalid_email": (400, "Not an e-mail address."),
    "invalid_code": (400, "The code has characters that are not allowed."),
    "invalid_ref": (400, "A record cannot refer to itself."),
    "invalid_param": (400, "A parameter of a step is not valid for its kind."),
    "invalid_condition": (400, "The condition of a step cannot be read."),
    "invalid_predecessors": (400, "The predecessors of an operation name unknown sequences."),
    "invalid_status": (409, "The document's status does not allow this action."),
    "invalid_transition": (409, "The status cannot go from the current one to the one asked."),
    "numeric": (400, "Not a number."),
    "positive": (400, "Must be more than zero."),
    "negative": (400, "Must not be negative."),
    "out_of_range": (400, "Out of the allowed range (a percentage over 100...)."),
    "max_below_min": (400, "The maximum is below the minimum."),
    "end_before_start": (400, "The end is before the start."),
    "duplicate": (409, "A record with this key already exists (or a value is repeated in a list)."),
    "unknown_ref": (400, "The value names a record that does not exist (a supplier, a product, a step...)."),
    "in_use": (409, "Other records use this record: it cannot be deleted."),
    # companies, branches, mail settings (decision 0038)
    "limit_reached": (
        409,
        "A limit of the account's plans is reached (`field` = the limit: max_companies, max_branches, max_users, "
        'max_agent_keys...; `detail` = `{"limit": 3, "used": 3}`): creating or reactivating one more is refused, '
        "what exists stays usable.",
    ),
    "main_branch": (
        409,
        "The main branch of a company stays active, stays main (make another branch main instead) and cannot be "
        "deleted.",
    ),
    "bad_code": (400, "The code has characters that are not allowed."),
    "password_short": (400, "The password is too short (`detail`: the minimum length)."),
    "password_weak": (400, "The password is the user name, or one character repeated."),
    # users and roles
    "admin_role": (409, "The administrator role cannot be changed or deleted."),
    "last_admin": (409, "The last active administrator who can sign in cannot be removed, demoted or switched off."),
    "self_delete": (409, "A user cannot delete their own account."),
    "invalid_token": (400, "The link's token is unknown, used or expired (one answer for all): ask for a new link."),
    # e-mail (decision 0038)
    "mail_not_configured": (
        503,
        "No mail sender is configured (the platform sender, the company's server, or `ERP_PUBLIC_URL` for the links; "
        "`detail` names a missing server setting); nothing was written.",
    ),
    "mail_cap_reached": (
        429,
        "The company sent its daily number of business e-mails through the platform sender (`detail`: the cap).",
    ),
    "captcha_failed": (400, "The captcha (Cloudflare Turnstile) token is missing or refused."),
    "captcha_unavailable": (503, "The captcha service did not answer: try again (fail closed)."),
    "mail_failed": (400, "The mail server refused the e-mail or could not be reached (`detail`: its answer)."),
    "already_revoked": (409, "The Agent Key is already revoked."),
    "already_verified": (
        409,
        "The user's e-mail is already verified: the invitation is not sent again (a forgotten password is a reset).",
    ),
    # plans, subscriptions and limits (decision 0038)
    "already_subscribed": (
        409,
        "The account already has a live subscription (active, past due, suspended) to this plan.",
    ),
    "module_requires": (
        409,
        'A module of the plans needs another one the account does not have (`detail` = `{"module", "requires"}`).',
    ),
    "unknown_module": (400, "A module key that is not in the catalog (`detail` = the key; GET /api/platform/modules)."),
    "unknown_limit": (400, "A limit key that is not in the catalog (`detail` = the key; GET /api/platform/limits)."),
    "secrets_unavailable": (
        503,
        "A secret (password, access key) cannot be stored: the server has no `ERP_SECRETS_KEY` (or no encryption).",
    ),
    # personal data (Law 25)
    "user_active": (409, "Switch the user off before anonymizing them."),
    "already_anonymized": (409, "The person is already anonymized."),
    "cannot_anonymize_self": (409, "An administrator cannot anonymize their own account."),
    # backups and company
    "folder_not_allowed": (
        400,
        "The backup folder is not allowed (a network path, or inside the ERP folder other than its backups/).",
    ),
    "folder_not_writable": (400, "The backup folder cannot be written."),
    "backup_running": (409, "A backup is already running."),
    "backup_failed": (500, "The backup failed (see the backup status and the server log)."),
    "pg_dump_missing": (500, "The `pg_dump` program is not installed on the server."),
    "logo_invalid": (400, "The logo is not a PNG, JPEG, GIF or WebP image (data URL)."),
    "logo_too_big": (400, "The logo is too large."),
    # general ledger
    "unknown_gl": (400, "A line names a GL account that does not exist (or is inactive)."),
    "unknown_cc": (400, "A line names a cost center that does not exist."),
    "unknown_project": (400, "A line names a project that does not exist."),
    "cc_required": (400, "The GL account of a line needs a cost center."),
    "no_department": (400, "The department (cost center level 1) does not exist."),
    "has_sub_departments": (409, "A department with sub-departments cannot be deleted."),
    # purchasing and supplier invoices
    "po_in_use": (409, "The purchase order has receptions or invoices: its supplier or lines cannot change."),
    "posted": (409, "The document is posted: it cannot be changed or deleted."),
    "not_posted": (409, "The document is not posted yet."),
    "supplier_mismatch": (400, "The purchase order belongs to another supplier."),
    "unknown_reception": (400, "A line names a reception that does not exist."),
    "reception_supplier": (400, "The reception belongs to another supplier."),
    "reception_po": (400, "The reception belongs to another purchase order."),
    "reception_invoiced": (409, "The reception is already invoiced."),
    "match_failed": (409, "The invoice does not match its purchase order and receptions within the tolerance."),
    # inventory
    "not_stocked": (400, "The product does not keep stock."),
    "insufficient_stock": (400, "Not enough stock at this place."),
    "insufficient_reserved": (400, "Not enough reserved stock to release."),
    "insufficient_released": (
        400,
        "Not enough released stock: lots on hold, in quarantine or rejected hold the rest back.",
    ),
    "location_mixed": (400, "The location takes one product only and holds another one."),
    "location_mixed_lots": (400, "The location already holds another lot of this product (`detail`: that lot)."),
    "no_lines": (400, "The document has no line to post."),
    "lot_required": (400, "The product is lot-controlled: a lot is required."),
    "serial_required": (400, "The product is serial-controlled: a serial number is required."),
    "serial_qty": (400, "A serial number moves a quantity of 1."),
    "same_location": (400, "The source and the destination are the same place."),
    "same_unit": (400, "A conversion between a unit and itself."),
    "conversion_exists": (400, "This conversion (or its inverse) already exists."),
    "no_conversion": (400, "No conversion between these units of measure."),
    "category_cycle": (400, "The parent category would make a loop."),
    "blocked_location": (400, "The location is blocked."),
    "wrong_location_type": (400, "The location is not of the type this field needs."),
    "stock_without_location": (409, "Stock without a location is left in the warehouse."),
    "warehouse_default_location": (409, "The location is a default location of its warehouse."),
    "too_many_locations": (400, "The ranges would create too many locations at once."),
    "bad_range": (400, "A range of the location generator is not valid."),
    "before_count": (400, "The date is before the last posted stock count."),
    "nothing_counted": (400, "The stock count has no counted line."),
    "no_supplier": (400, "The product has no supplier to order from."),
    # sales
    "inactive": (
        400,
        "The customer is inactive (also 409 for a branch or a user that is switched off, see the route).",
    ),
    "not_sellable": (400, "The product cannot be sold."),
    "below_min_price": (400, "The price is below the minimum price of the product."),
    "above_invoice_price": (400, "A credit note line is above the price of the invoice."),
    "before_invoice": (400, "The credit note is dated before its invoice."),
    "not_invoiced": (400, "The credit note names a product the invoice does not have."),
    "over_credit": (400, "The quantity credited is more than the quantity invoiced and not yet credited."),
    "fully_credited": (409, "The invoice is fully credited already."),
    "no_tax_rate": (400, "A tax of the tax group has no rate on this date."),
    "one_default": (400, "Only one address can be the default one."),
    # production
    "not_made": (400, "The product is not a manufactured product."),
    "below_min_batch": (400, "The quantity is below the minimum batch of the recipe."),
    "no_approved_recipe": (400, "The product has no approved recipe (on this date)."),
    "recipe_not_valid": (400, "The recipe revision is not valid on this date."),
    "recipe_locked": (409, "The recipe is approved or obsolete: it cannot be changed (copy it to a new revision)."),
    "no_operations": (400, "The recipe has no operation."),
    "component_is_product": (400, "A material or output is the product of the recipe itself."),
    "cost_share_too_high": (400, "The cost shares of the outputs are over 100%."),
    "predecessor_cycle": (400, "The predecessors of the operations make a loop."),
    "phantom_is_made": (400, "A phantom product cannot have its own production."),
    "lot_control_required": (400, "Lot traceability needs a lot-controlled product."),
    "serial_control_required": (400, "Serial traceability needs a serial-controlled product."),
    "work_center_or_capability": (400, "An operation needs a work center or a capability (one of them)."),
    "subcontract_only": (400, "A supplier is only for a subcontracting work center."),
    "subcontract_no_resources": (400, "A subcontracting work center has no resources."),
    "no_calendar": (400, "No calendar: neither the resource nor its work center has one."),
    "shift_overlap": (400, "Two shifts of the same day overlap."),
    "break_too_long": (400, "A break is longer than its shift."),
    "range_too_long": (400, "The period asked is too long."),
    "not_issued": (409, "Nothing was issued for this material: nothing to return."),
    "nothing_to_issue": (409, "Every material of the order is issued already."),
    "over_return": (409, "More returned than issued."),
    "materials_not_issued": (409, "The required materials are not issued yet."),
    "nothing_made": (409, "No quantity was reported: the order cannot be completed."),
    "steps_missing": (409, "Required steps of the order are not recorded yet."),
    "step_blocked": (409, "A step before this one blocks it."),
    "step_not_applicable": (400, "The step does not apply to this order."),
    "corrective_action": (400, "A value out of limits needs a corrective action in the comment."),
    "same_signer": (400, "The second signature must be another person."),
    "role_required": (400, "The step needs a person of a given role."),
    "before_release": (400, "The date is before the release of the order."),
    "future_date": (400, "The date is in the future."),
    "expiry_before_day": (400, "The expiry date is before the day of the report."),
    "expiry_after_shelf_life": (400, "The expiry date is after the shelf life of the product."),
    "target_out_of_limits": (400, "The target of a step is outside its limits."),
    "material_other_operation": (400, "The step names a material of another operation."),
    # quality
    "unknown_lot": (404, "No such lot of this product."),
    "same_status": (400, "The lot already has this status."),
    "nc_closed": (409, "The nonconformance is closed."),
    "nc_holds_lot": (409, "The nonconformance holds its lot: close it (or release the lot) first."),
}

# Codes the guard and the handlers answer whatever the route (added to the operations by the builder).
COMMON = ("unauthorized", "invalid_key", "forbidden", "csrf", "rate_limited", "too_many_attempts", "too_large")


# The `detail` the real answer of a code carries, shown in its examples
EXAMPLE_DETAIL = {"password_short": str(MIN_PASSWORD)}


def status_of(code: str) -> int:
    return ERRORS[code][0] if code in ERRORS else 400


def catalogue() -> list[dict[str, object]]:
    """The catalogue in the order above: [{"code", "status", "meaning"}]."""
    return [{"code": c, "status": s, "meaning": m} for c, (s, m) in ERRORS.items()]
