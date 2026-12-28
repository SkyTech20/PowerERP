"""The catalogue of the error codes of the API: {"error": code, "field"?: name, "detail"?: text} (decision 0033).

The screens translate each code (err.<code> in static/i18n*.js); a client reads the code, never a message. The status
here is the usual one; a route may answer a code with another status (its own list says so). A value or a rule that
refuses the request is 422; 400 is only for a request that cannot be read (`invalid_body`) and `mail_failed`
(decision 0042, superseding 0033 in part). tests/test_apidocs.py fails when the code raises an error code that is not
in this catalogue.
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
        "read-only window (`field` = the module, or the feature of the company's plan with `detail` = "
        '`{"reason": "trial_expired" | "payment_failed" | "downgraded" | "plan_ended"}`, decision 0040).',
    ),
    "upgrade_required": (
        403,
        "The company's plan does not include this feature (`field` = the feature, e.g. `sales.orders`; `detail` = "
        '`{"plans": ["TEAM"]}`, the cheapest plan that includes it): see My plan (decision 0040 §7; replaces '
        "`module_locked`, still answered for a company without a plan of decision 0040).",
    ),
    "feature_unavailable": (
        403,
        "The feature is not released yet (or is internal to the platform): no plan opens it (`field` = the feature).",
    ),
    "quota_exhausted": (
        409,
        "The meter of the company's plan is used up for the period (`field` = the meter: quotes, invoices, ai_runs; "
        '`detail` = `{"meter": "invoices", "limit": 5, "used": 5, "resetsAt": "2027-01-01T05:00:00Z", "plans": '
        '["TEAM"]}`): nothing was done (an invoice stays a draft); it comes back at `resetsAt`, or with a higher plan '
        "(see My plan; decision 0040 §6).",
    ),
    "account_suspended": (
        403,
        "The account is suspended or closing: only reads and the routes of one's own account answer (decision 0038).",
    ),
    "policy_acceptance_required": (
        403,
        "A newer version of the terms of service or the privacy policy must be accepted first (`detail`: the "
        "`[{policy, version}]` to accept; 422 with `field` `accepted` when an invitation does not accept them).",
    ),
    "agent_admin_protected": (
        403,
        "An Agent Key tried to create an administrator, to give the administrator role (`field` `role`), or to change "
        "the e-mail, the role or the active state of an administrator, invite, unlock or delete one: a signed-in "
        "administrator does it (decision 0051).",
    ),
    "agent_no_password": (403, "An Agent Key sent a `password` field: a key never sets or changes a password."),
    "self_approval": (
        403,
        "The person who submitted a recipe, or wrote a quote revision, cannot approve it (the account owner and the "
        "administrators may approve their own quotes).",
    ),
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
    "bad_password": (422, "The current password is wrong."),
    "bad_signature": (422, "The second signature (user and password of another person) is wrong."),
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
    # Idempotency-Key of the POST actions that take it (decision 0042)
    "idempotency_mismatch": (
        422,
        "The `Idempotency-Key` was already used with another request (another path or body): use a new key for a "
        "new request.",
    ),
    "idempotency_in_progress": (
        409,
        "The first request with this `Idempotency-Key` is still running: wait a moment and send it again.",
    ),
    # values of the fields (`field` names the field; for a line, the list: lines, materials...)
    "required": (422, "A required field (or query parameter) is empty."),
    "invalid_value": (422, "The value does not have the expected form (a code with characters not allowed...)."),
    "invalid_choice": (422, "The value is not one of the allowed values."),
    "invalid_date": (422, "Not a day `YYYY-MM-DD` (or a date out of the allowed range)."),
    "invalid_dates": (422, "The validity dates of the rates overlap or are in the wrong order."),
    "invalid_range": (422, "The end of a range is before its start."),
    "invalid_period": (422, "The period asked is not valid (end before start, too long)."),
    "invalid_time": (422, "Not a time `HH:MM`."),
    "invalid_weekday": (422, "Not a day of the week (1 Monday to 7 Sunday)."),
    "invalid_email": (422, "Not an e-mail address."),
    "invalid_code": (422, "The code has characters that are not allowed."),
    "invalid_ref": (422, "A record cannot refer to itself."),
    "invalid_param": (422, "A parameter of a step is not valid for its kind."),
    "invalid_condition": (422, "The condition of a step cannot be read."),
    "invalid_predecessors": (422, "The predecessors of an operation name unknown sequences."),
    "invalid_status": (409, "The document's status does not allow this action."),
    "invalid_transition": (409, "The status cannot go from the current one to the one asked."),
    "numeric": (422, "Not a number."),
    "positive": (422, "Must be more than zero."),
    "negative": (422, "Must not be negative."),
    "out_of_range": (422, "Out of the allowed range (a percentage over 100...)."),
    "max_below_min": (422, "The maximum is below the minimum."),
    "end_before_start": (422, "The end is before the start."),
    "duplicate": (409, "A record with this key already exists (or a value is repeated in a list)."),
    "unknown_ref": (422, "The value names a record that does not exist (a supplier, a product, a step...)."),
    "in_use": (409, "Other records use this record: it cannot be deleted."),
    # CRM import, duplicates and merge (decision 0041 §2.4)
    "invalid_file": (
        422,
        "The import file cannot be used (`field` = file; `detail` = type: not a CSV or Excel file, unreadable, empty, "
        "too_large: over 5 MB, too_many_rows: over 10,000 rows).",
    ),
    "same_customer": (422, "A customer cannot be merged into itself (`detail` = its code)."),
    # companies, branches, mail settings (decision 0038)
    "limit_reached": (
        409,
        "A limit of the account's plans is reached (`field` = the limit: max_companies, max_branches, max_users, "
        "max_agent_keys..., or of the company's plan (decision 0040): seats, warehouses, contacts, branches, "
        'companies; `detail` = `{"limit": 3, "used": 3}`): creating or reactivating one more is refused, '
        "what exists stays usable.",
    ),
    # usage meters of the company's plan (decision 0040 §6)
    "not_reserved": (409, "The request id has no unit reserved (never reserved, or released): reserve it again."),
    # the Business trial and the seats (decision 0040 §4-§5)
    "trial_used": (409, "The company already had its Business trial (one per company)."),
    "not_free": (
        409,
        "The trial starts only from the Free plan: the company is on a paid plan, in a trial, or has a checkout open.",
    ),
    "trial_unavailable": (409, "No plan offers a trial (the operator has not published one)."),
    "seat_suspended": (
        403,
        "The user's seat is suspended in every company of the account (over the plan's seats after a trial or a "
        "downgrade): the data is kept, the owner can give the seat back (My plan > Seats) or the company can pay.",
    ),
    "main_branch": (
        409,
        "The main branch of a company stays active, stays main (make another branch main instead) and cannot be "
        "deleted.",
    ),
    "bad_code": (422, "The code has characters that are not allowed."),
    "password_short": (422, "The password is too short (`detail`: the minimum length)."),
    "password_weak": (422, "The password is the user name, or one character repeated."),
    # users and roles
    "admin_role": (409, "The administrator role cannot be changed or deleted."),
    "last_admin": (409, "The last active administrator who can sign in cannot be removed, demoted or switched off."),
    "self_delete": (409, "A user cannot delete their own account."),
    "owner_protected": (
        409,
        "The owner of the account cannot be switched off, demoted or deleted, and only the owner changes its e-mail "
        "or password (online service): the owner hands the account to another administrator first "
        "(POST /api/account/owner).",
    ),
    "platform_account": (
        409,
        "The account of the platform operators (the ones who run the online service) cannot be closed (decision 0051).",
    ),
    "invalid_token": (422, "The link's token is unknown, used or expired (one answer for all): ask for a new link."),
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
    "captcha_failed": (422, "The captcha (Cloudflare Turnstile) token is missing or refused."),
    "captcha_unavailable": (503, "The captcha service did not answer: try again (fail closed)."),
    "pdf_unavailable": (
        503,
        "This server cannot make PDFs (WeasyPrint or its system libraries, Pango, are missing): the HTML print still "
        "works (decision 0041 §4.6).",
    ),
    # the sign-up, the onboarding and the account data (decisions 0038 §4-§5, 0040 §10)
    "signup_closed": (403, "The sign-up is closed: a single-client server, or `ERP_SIGNUP=0`."),
    "policies_not_published": (
        503,
        "The terms of service or the privacy policy has no version in effect yet: nobody can sign up before.",
    ),
    "step_not_reached": (409, "The onboarding has not reached this step yet (`detail`: the current step)."),
    "already_chosen": (409, "The first session was chosen already (`detail`: the choice made); it is chosen once."),
    "demo_needs_empty_company": (
        409,
        "The demo data goes only into a company that holds no business data yet (decision 0044): nothing was loaded.",
    ),
    "expired": (410, "The file is no longer kept (an export is kept 7 days): export again."),
    "mail_failed": (
        400,
        "The mail server refused the e-mail or could not be reached (`detail`: its answer, for the platform's sender "
        "only; the answer of a company's own server is in the server's log).",
    ),
    "mail_server_refused": (
        422,
        "The company's own mail server cannot be used: its name has no address or not a public one (`field` "
        "`smtpHost`), or the port is not a mail port (`smtpPort`, `detail`: the ports; decision 0051).",
    ),
    "already_revoked": (409, "The Agent Key is already revoked."),
    "already_verified": (
        409,
        "The user's e-mail is already verified: the invitation is not sent again (a forgotten password is a reset).",
    ),
    "password_set": (
        409,
        "Single-client deployment: the user already has a password (signs in with the user name); the invitation is "
        "sent again only to a user without one. Set a new password in the user's form instead.",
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
    "unknown_module": (422, "A module key that is not in the catalog (`detail` = the key; GET /api/platform/modules)."),
    "unknown_limit": (422, "A limit key that is not in the catalog (`detail` = the key; GET /api/platform/limits)."),
    "secrets_unavailable": (
        503,
        "A secret (password, access key) cannot be stored: the server has no `ERP_SECRETS_KEY` (or no encryption); "
        "`field` names the secret (`mail.password`, `mail.secretAccessKey`, `smtpPassword`, `imapPassword`). The one "
        "code for a missing key (decision 0038); nothing was written.",
    ),
    # personal data (Law 25)
    "user_active": (409, "Switch the user off before anonymizing them."),
    "already_anonymized": (409, "The person is already anonymized."),
    "cannot_anonymize_self": (409, "An administrator cannot anonymize their own account."),
    # backups and company
    "folder_not_allowed": (
        422,
        "The backup folder is not allowed (a network path, or inside the ERP folder other than its backups/).",
    ),
    "folder_not_writable": (422, "The backup folder cannot be written."),
    "backup_running": (409, "A backup is already running."),
    "backup_failed": (500, "The backup failed (see the backup status and the server log)."),
    "pg_dump_missing": (500, "The `pg_dump` program is not installed on the server."),
    "logo_invalid": (422, "The logo is not a PNG, JPEG, GIF or WebP image (data URL)."),
    "logo_too_big": (422, "The logo is too large."),
    # general ledger
    "unknown_gl": (422, "A line names a GL account that does not exist (or is inactive)."),
    "unknown_cc": (422, "A line names a cost center that does not exist."),
    "unknown_project": (422, "A line names a project that does not exist."),
    "cc_required": (422, "The GL account of a line needs a cost center."),
    "no_department": (422, "The department (cost center level 1) does not exist."),
    "has_sub_departments": (409, "A department with sub-departments cannot be deleted."),
    # purchasing and supplier invoices
    "po_in_use": (409, "The purchase order has receptions or invoices: its supplier or lines cannot change."),
    "posted": (409, "The document is posted: it cannot be changed or deleted."),
    "stale_version": (
        409,
        "The document was changed since the version sent (`If-Match` or `iVersion`; decision 0041): `detail` is its "
        "current version. Read it again, then send the change again.",
    ),
    "not_posted": (409, "The document is not posted yet."),
    # prices (decision 0041 §3)
    "price_overlap": (
        422,
        "Two lines of a price list for the same product, unit and minimum quantity are valid on a same day: `detail` "
        "names the lines.",
    ),
    "ambiguous_price": (
        422,
        "Two lines of one price list give a price for the same product, unit and minimum quantity on that day (saved "
        "before the overlap check): fix the list.",
    ),
    "invalid_state": (409, "The document is not in a status that allows this action: `detail` is its status."),
    "supplier_mismatch": (422, "The purchase order belongs to another supplier."),
    "unknown_reception": (422, "A line names a reception that does not exist."),
    "reception_supplier": (422, "The reception belongs to another supplier."),
    "reception_po": (422, "The reception belongs to another purchase order."),
    "reception_invoiced": (409, "The reception is already invoiced."),
    "match_failed": (409, "The invoice does not match its purchase order and receptions within the tolerance."),
    "currency_mismatch": (
        409,
        "The invoice is not in the currency of its receptions (or of its purchase order): `detail` names both.",
    ),
    # inventory
    "not_stocked": (422, "The product does not keep stock."),
    "insufficient_stock": (422, "Not enough stock at this place."),
    "insufficient_reserved": (422, "Not enough reserved stock to release."),
    "insufficient_released": (
        422,
        "Not enough released stock: lots on hold, in quarantine or rejected hold the rest back.",
    ),
    "location_mixed": (422, "The location takes one product only and holds another one."),
    "location_mixed_lots": (422, "The location already holds another lot of this product (`detail`: that lot)."),
    "no_lines": (422, "The document has no line to post."),
    "lot_required": (422, "The product is lot-controlled: a lot is required."),
    "serial_required": (422, "The product is serial-controlled: a serial number is required."),
    "serial_qty": (422, "A serial number moves a quantity of 1."),
    "same_location": (422, "The source and the destination are the same place."),
    "same_unit": (422, "A conversion between a unit and itself."),
    "conversion_exists": (422, "This conversion (or its inverse) already exists."),
    "no_conversion": (422, "No conversion between these units of measure."),
    "category_cycle": (422, "The parent category would make a loop."),
    "blocked_location": (422, "The location is blocked."),
    "wrong_location_type": (422, "The location is not of the type this field needs."),
    "stock_without_location": (409, "Stock without a location is left in the warehouse."),
    "count_changed": (
        409,
        "The stock changed since the count sheet was made; `detail` lists the lines. Refresh the sheet, or post again "
        "with `lConfirm: true` when the quantities were counted after those movements.",
    ),
    "unit_in_use": (
        409,
        "The stock unit cannot change: the product has stock movements in the current one (`detail`).",
    ),
    "stock_without_lot": (409, "Stock without a lot is left: lot control cannot be turned on."),
    "stock_without_serial": (409, "Stock without a serial number is left: serial control cannot be turned on."),
    "warehouse_default_location": (409, "The location is a default location of its warehouse."),
    "too_many_locations": (422, "The ranges would create too many locations at once."),
    "bad_range": (422, "A range of the location generator is not valid."),
    "before_count": (422, "The date is before the last posted stock count."),
    "nothing_counted": (422, "The stock count has no counted line."),
    "no_supplier": (422, "The product has no supplier to order from."),
    # sales
    "inactive": (
        422,
        "The customer is inactive, or the product of a new line is archived (inactive or discontinued: it stays on "
        "the documents made before, decision 0041 §3); also 409 for a branch or a user that is switched off.",
    ),
    "not_sellable": (422, "The product cannot be sold."),
    "below_min_price": (422, "The price is below the minimum price of the product."),
    "above_invoice_price": (422, "A credit note line is above the price of the invoice."),
    "before_invoice": (422, "The credit note is dated before its invoice."),
    "not_invoiced": (422, "The credit note names a product the invoice does not have."),
    "over_credit": (422, "The quantity credited is more than the quantity invoiced and not yet credited."),
    "over_credit_amount": (422, "The amount credited is more than what is left to credit on the invoice line."),
    "fully_credited": (409, "The invoice is fully credited already."),
    "no_tax_rate": (422, "A tax of the tax group has no rate on this date."),
    "one_default": (422, "Only one address can be the default one."),
    # customers v2 (decision 0041 section 2.2)
    "one_primary": (422, "Only one contact can be the primary one."),
    "currency_in_use": (
        409,
        "The customer's currency cannot change while it has an open document (`detail`: the current currency).",
    ),
    # production
    "not_made": (422, "The product is not a manufactured product."),
    "below_min_batch": (422, "The quantity is below the minimum batch of the recipe."),
    "no_approved_recipe": (422, "The product has no approved recipe (on this date)."),
    "recipe_not_valid": (422, "The recipe revision is not valid on this date."),
    "recipe_locked": (409, "The recipe is approved or obsolete: it cannot be changed (copy it to a new revision)."),
    "no_operations": (422, "The recipe has no operation."),
    "component_is_product": (422, "A material or output is the product of the recipe itself."),
    "cost_share_too_high": (422, "The cost shares of the outputs are 100% or more."),
    "predecessor_cycle": (422, "The predecessors of the operations make a loop."),
    "phantom_is_made": (422, "A phantom product cannot have its own production."),
    "lot_control_required": (422, "Lot traceability needs a lot-controlled product."),
    "serial_control_required": (422, "Serial traceability needs a serial-controlled product."),
    "work_center_or_capability": (422, "An operation needs a work center or a capability (one of them)."),
    "subcontract_only": (422, "A supplier is only for a subcontracting work center."),
    "subcontract_no_resources": (422, "A subcontracting work center has no resources."),
    "no_calendar": (422, "No calendar: neither the resource nor its work center has one."),
    "shift_overlap": (422, "Two shifts of the same day overlap."),
    "break_too_long": (422, "A break is longer than its shift."),
    "range_too_long": (422, "The period asked is too long."),
    "not_issued": (409, "Nothing was issued for this material: nothing to return."),
    "nothing_to_issue": (409, "Every material of the order is issued already."),
    "over_return": (409, "More returned than issued."),
    "material_used": (
        409,
        "The quantity made needed this material (`detail`: what can still be returned): reverse the report first.",
    ),
    "over_production": (
        409,
        "More than what is left to make (`detail`): send it again with `lConfirmOver` to confirm.",
    ),
    "over_production_limit": (422, "More than 25% above the quantity of the order (`detail`: the most to report)."),
    "report_reversed": (409, "The report is reversed already."),
    "report_not_on_hand": (409, "What the report made is no longer in its lot and location (`detail`)."),
    "materials_never_issued": (
        409,
        "Materials of the order were never issued (`detail`): send it again with `lConfirm` to complete anyway.",
    ),
    "materials_not_issued": (409, "The required materials are not issued yet."),
    "nothing_made": (409, "No quantity was reported: the order cannot be completed."),
    "steps_missing": (409, "Required steps of the order are not recorded yet."),
    "step_blocked": (409, "A step before this one blocks it."),
    "step_not_applicable": (422, "The step does not apply to this order."),
    "corrective_action": (422, "A value out of limits needs a corrective action in the comment."),
    "same_signer": (422, "The second signature must be another person."),
    "role_required": (422, "The step needs a person of a given role."),
    "before_release": (422, "The date is before the release of the order."),
    "future_date": (422, "The date is in the future."),
    "expiry_before_day": (422, "The expiry date is before the day of the report."),
    "expiry_after_shelf_life": (422, "The expiry date is after the shelf life of the product."),
    "target_out_of_limits": (422, "The target of a step is outside its limits."),
    "material_other_operation": (422, "The step names a material of another operation."),
    # legal policies (decision 0038 §4b)
    "not_current": (
        409,
        "The version accepted is not the one in effect (`detail`: the current version, null when none is published).",
    ),
    "draft_exists": (409, "The policy already has a draft: edit it (one draft per policy)."),
    "published": (409, "A published version is never changed nor deleted: create a new version."),
    "notice_too_short": (
        422,
        "A new version of a published policy takes effect after the notice delay (`detail`: the days, Platform > "
        "Settings).",
    ),
    "placeholders_left": (
        409,
        "The texts still have placeholders in brackets (`detail`: the list); publish again with "
        "`confirmPlaceholders: true` to keep them.",
    ),
    # quotes 09A (decision 0041 §4, wave W3)
    "approval_required": (
        409,
        "The revision has a discount above the approval threshold (`detail`: its largest discount %): submit it and "
        "have it approved before sending.",
    ),
    "approval_stale": (
        409,
        "The revision was approved, then its lines, prices, discounts, currency or terms changed: submit it again.",
    ),
    "revision_superseded": (
        409,
        "The revision is not the current one of the quote (`detail`: the current revision): it cannot be accepted, "
        "declined or changed.",
    ),
    "quote_expired": (409, "The validity of the revision is over (`detail`: its last valid day): revise the quote."),
    "already_accepted": (409, "Another revision of the quote is accepted already (`detail`: its number)."),
    "link_invalid": (404, "The quote link is unknown, revoked or no longer open (one answer for all)."),
    # CRM (decisions 0039 / 0041, wave V2)
    "stage_not_in_team": (
        422,
        "The stage is one of another sales team (`detail`: its team): a lead takes the stages of its team and the "
        "stages of every team.",
    ),
    # ---- wave W2 task B: saved views (decision 0041 §2.3)
    "invalid_filter": (
        422,
        "A saved view holds a filter, a sort or a column its screen does not accept, or a value not allowed for that "
        "filter (`field` = its name).",
    ),
    # ---- end task B
    # quality
    "unknown_lot": (404, "No such lot of this product."),
    "same_status": (422, "The lot already has this status."),
    "nc_closed": (409, "The nonconformance is closed."),
    "nc_holds_lot": (409, "The nonconformance holds its lot: close it (or release the lot) first."),
}

# Codes the guard and the handlers answer whatever the route (added to the operations by the builder).
COMMON = ("unauthorized", "invalid_key", "forbidden", "csrf", "rate_limited", "too_many_attempts", "too_large")


# The `detail` the real answer of a code carries, shown in its examples
EXAMPLE_DETAIL = {"password_short": str(MIN_PASSWORD)}


def status_of(code: str) -> int:
    return ERRORS[code][0] if code in ERRORS else 422


def catalogue() -> list[dict[str, object]]:
    """The catalogue in the order above: [{"code", "status", "meaning"}]."""
    return [{"code": c, "status": s, "meaning": m} for c, (s, m) in ERRORS.items()]
