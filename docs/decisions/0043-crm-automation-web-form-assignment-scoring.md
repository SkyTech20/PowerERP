# 0043 - CRM automation as built: web form, assignment, scoring

- **Status:** Accepted (2026-12-23); Supersedes in part 0039 (sections 2.4, 2.7 and 2.8)
- **Date:** 2026-12-22
- **Decided by:** agent (powererp-developer, wave 6 review follow-ups); accepted by the user on 2026-12-23

## Context
Decision 0039 designed the CRM web-to-lead capture (2.4), the assignment rules (2.7) and a predictive lead scoring
(2.8) before the SaaS v2 plans (0040) and the API foundations (0042) existed. Wave 6 (task C of wave W2, feature
`crm.advanced`) built them differently, for reasons found while building, and the review of wave 6 asked for
security and privacy changes to the web form. This decision records what is built so later work follows it, not
0039's design. Code: `powererp/modules/crm/capture.py`, `assign.py`, `scoring.py`, `automation.py`,
`automation_repository.py`; tables in `powererp/models/crm_automation.py` (migrations 0061 and 0064).

## Decision

### 1. Web-to-lead (replaces 0039 §2.4)
- **One public route** `POST /api/v1/public/crm/web-leads` (open path, no session, never cookies). JSON, or a form
  post (multipart / urlencoded) so the snippet needs no CORS preflight. **CORS `*`**: the form is pasted on any site
  of the client, and nothing in the answer is private (no lead number, the same answer for a known e-mail or not).
- **Per-company token in the body** (`token` = `wf_<company id>_<secret>`, `crm_settings.web_token`), instead of an
  `X-Capture-Key` header hashed in `crm_capture_keys`: a plain HTML form cannot send a header, and the token is a
  public identifier (it is in the HTML of the client's site, like a publishable key). It is kept as is so the setup
  screen can show the snippet again; "New token" rotates it (the old snippet answers 404 at once). A wrong, disabled
  token, or a plan without `crm.advanced`: 404 `not_found` (one answer for all).
- **No signed timestamp** (`GET /public/crm/form-token` of 0039): a static snippet cannot fetch one without
  JavaScript before the post, and the captcha and the limits below cover what it was for.
- **Anti-abuse:** the honeypot `website_url` (filled: answered 201, nothing created, recorded `spam`); **Cloudflare
  Turnstile** when the platform has a site key (`core/captcha.py`, the same as the sign-up; 0039 had no captcha);
  a limit per company (`iRatePerHour`, 1 to 1,000, default 30) and per sender address (20 an hour); fields cut to
  their column length, HTML and control characters removed; an e-mail or a phone required.
- **Every post that passes the token counts toward a limit**, the refused ones too: a failed captcha or a refused
  field (422) is recorded with outcome `rejected` in its own transaction (`AutomationRepository.record_rejected`,
  `database.session_scope`), since the request's transaction is rolled back with the error. Without it a robot
  could make unlimited outbound Turnstile calls. A Turnstile outage (503 `captcha_unavailable`) is not recorded: the
  sender did nothing wrong. Over a limit: 429 `too_many_attempts`, before any Turnstile call.
  - **Trade-off (lockout vs. outbound calls):** the per-address limit (20 an hour) counts every post. The company's
    rate (`iRatePerHour`) counts only the posts that were taken (created, refused for the plan); the refused posts
    and the honeypot's spam have their own, higher company cap of `REJECTED_FACTOR` (10) times the rate. So whoever has the public token
    cannot shut the form with a few bad posts, and a robot spread over many addresses still makes at most 10 x rate
    Turnstile calls an hour; past that cap the form answers 429 to everyone until the hour passes (accepted: it
    takes a sustained distributed attack, and the alternative is unbounded calls).
  - `record_rejected` also deletes the company's rows older than 30 days in its transaction, so a form under attack
    (which creates no lead, the other purge point) never keeps address HMACs past the delay.
- **The sender's address** is stored only as an **HMAC-SHA256 of `company:ip` with the server's secret key**
  (`ERP_SECRET_KEY`, else the stored key: the Flask `SECRET_KEY` from `AuthService.secret_key`), never a plain hash
  (an IPv4 can be found back by trying them all). Migration 0064 cleared the plain hashes written before. Rows kept
  30 days (`KEEP_DAYS`), purged when a lead is created.
- **Idempotency:** `idempotencyKey` in the body or the `Idempotency-Key` header; one `created` row per key and company
  (partial unique index). A key sent by the form is stored as `k:<key>`, its own namespace: it can never equal the
  key made from the fields (`h:<hash>`), so sending that hash as a key is no shortcut past the captcha. A sent key
  is **looked up before the captcha**: a Turnstile token works once,
  so a genuine retry (network error after the lead was made) gets the first answer, 201, not 422 `captcha_failed`.
  Without a key, a hash of the fields and the day stands for it, looked up **only after** the captcha (so nobody can
  probe without a captcha whether some fields were sent today). The snippet keeps its key until a 201, then makes a
  new one and calls `turnstile.reset()` for the next submission.
- **Plan's contacts full:** 200 `{"ok": false}` with a neutral message, nothing created, recorded `refused`; the
  company's administrators are mailed once a day (outbox `crm.web_lead_refused`); the setup screen counts refusals.
- **The leads are written by `web`** (`cCreatedBy`), which is now a **reserved user name** (`core/security.py`
  `RESERVED_USERNAMES`): no user can be named `web`, so a privacy export or anonymization never mistakes the form's
  leads for a person's (decision 0034's rule for `system`, `api`, `agent`).

### 2. Assignment (replaces 0039 §2.7)
- **Round robin by member name** inside a team (`crm_assign_cursors`: the last member who got a lead; the row is
  locked while a lead is assigned, so two leads at the same time never go out of turn), skipping paused members and
  members at their capacity.
- **Rules instead of JSON domains:** an ordered list of territory (`cProvince` one of a list) and source (`cSource`
  one of a list) rules, the first that matches gives its user, else its team; then the default team. Validated by `assign.py`; no free domain language, so no SQL
  built from user input.
- **When:** on lead creation (the form, the API, the screen) and by **"Assign now"** (`POST /api/v1/crm/assign`) for
  the open unassigned leads. **No 15-minute scheduler:** a lead is assigned the moment it exists, and a background
  job per company would need the deployment lock and the entitlement checks of a scheduler for no gain.
- A manual reassignment is logged and notified, inside the caller's record scope.

### 3. Scoring (replaces 0039 §2.8)
- **Rule-based score 0 to 100** (`scoring.py`): rules of kind source, value (expected revenue at least), recency (last
  activity, else the creation, within N days), field (filled) and territory, each with points (negative allowed); the score is the sum
  of the rules that match, kept between 0 and 100. Stored in the lead's payload (`score`), recomputed on create and
  change and by "Recompute" on demand.
- **Not naive Bayes:** a new company has no closed leads to learn from (0039 itself fell back under 50), the result
  cannot be explained to a salesperson, and the frequency tables and their nightly job cost more than the value at
  the volumes of the clients. A learned score can come later as its own decision.

### 4. Note: the CRM merge writes other modules' tables
The customer merge (`powererp/modules/crm_data/repository.py`, `MergeRepository`, decision 0041 §2.4) moves the
merged customers' contacts and addresses to the master and re-points the leads, the activities and messages
(`records`) and the **draft** sales invoices, in one transaction, by updating those tables through their models
(`models.master` SPECS, `models.records`, the sales invoice table). This bends the rule "reach other modules through
their services": a merge must be one atomic statement set under the customers' locks, and the services have no bulk
"re-point" operation. Issued invoices are never changed (decision 0017). A module that adds a table naming a
customer must add it to `MergeRepository.repoint`, or offer a re-point operation the merge can call.

## Rejected alternatives
- **`X-Capture-Key` header and `crm_capture_keys` table (0039):** a pasted HTML form cannot send a header; the key
  would have had to live in JavaScript anyway, so it was no more secret than a body token.
- **CORS limited to `cAllowedOrigins`:** CORS does not stop a robot (it is a browser rule), and clients paste the form
  on several sites; the token, the captcha and the limits are the protection.
- **Plain sha256 of the IP:** reversible by brute force over the IPv4 space; an HMAC with a server secret is not.
- **Counting only accepted posts toward the limits:** each refused post with a captcha token costs an outbound call
  to Cloudflare; uncounted, a robot could make unlimited calls.
- **Counting refused posts in the company's normal rate:** anyone with the public token could shut the form with
  `iRatePerHour` bad posts an hour (default 30).
- **The 15-minute assignment scheduler and naive Bayes scoring of 0039:** see sections 2 and 3.

## Consequences
- 0039's status says "Superseded in part by 0043"; its sections 2.4, 2.7 and 2.8 describe the original
  design only.
- `crm_web_submissions.outcome` is one of `created`, `refused`, `spam`, `rejected` (migration 0064).
- `web` cannot be a user name; a new automatic writer of records must be added to `RESERVED_USERNAMES` too.
- Changing the secret key (`ERP_SECRET_KEY`) only resets the per-address limits of the last hour.
- A new table that names a customer joins `MergeRepository.repoint` (section 4).
