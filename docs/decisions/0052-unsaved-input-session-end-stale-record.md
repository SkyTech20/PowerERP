# 0052 - Unsaved input, a session that ends and two users on one record

- **Status:** Accepted. Extends 0016, 0022 and 0045 (C10); nothing of them is superseded.
- **Date:** 2026-12-27
- **Decided by:** user (phase 1 plan), frontend-developer

## Context
The end-to-end audit found three ways to lose work on the generic form (`static/js/screens/form.js`): leaving a changed
form asked nothing, a 401 replaced the screen by the sign-in page, and the last of two users to save silently
overwrote the other. Error messages also disappeared after 3 seconds, and a network failure read as an unknown error.

## Decision
1. **Leaving a changed form asks "Stay / Leave without saving"**: link, menu, browser Back, Cancel, company or branch,
   sign-out; `beforeunload` when the page is reloaded or closed. The guard is `guardLeave` in `static/js/leave.js`, used
   by the generic form and, with its own words, by the CRM record.
2. **Changed means typed by the user and different from what was read** (`static/js/changes.js`). Defaults, fills and
   calculated values do not count; a value typed back is no change. A form that is read only never asks. Saved or
   deleted: no question. Another language draws the form again with what is typed, so it does not ask.
3. **A session that ends while somebody works keeps the screen**: a sign-in box opens over it (`static/js/relogin.js`).
   The same user goes on in the same company and branch and presses Save again; a refused write is never sent again by
   the program. The sign-in is sent without the company and branch of the tab.
   Another user, a company or branch the user lost meanwhile, or "Leave without saving", starts over. With nobody signed in, and on the public pages,
   nothing changes.
4. **The form sends the `iVersion` it read** in the PUT, when the record has one. On `409 stale_version` (save, or an action such as
   Post) the values stay and a box lists up to 12 fields and line cells that differ, with "Reload (lose my changes)" and
   "Stay (copy my values)". Staying does not adopt the new version: saving again is refused again. Nothing is merged or forced.
5. An action whose answer comes while other values are typed and not saved keeps the typed values, also those typed after the action
   sent the form. When the answer brings another value of the same field or grid, the form keeps the old `iVersion`, so the next
   save is refused instead of overwriting it. When the answer closes the record (posted), the record is shown and a message says that
   the later typing was not saved, unless the answer holds it.
6. **Errors:** an error toast stays at least 8 s and has a close button; a refused input has `aria-invalid` and `aria-describedby`; a
   list or a screen that cannot load has a "Try again" button; no answer from the server is the code `network` (status 0),
   shown as "The server cannot be reached".
7. A resource with `idempotentCreate: true` sends an `Idempotency-Key` when it creates a record: the same key while the body is the
   same (no answer, session ended), another one when the body changes. The server route must accept the key (0042).

## Rejected alternatives
- Sending the refused write again after the sign-in: the user may be somebody else, and the write may have been made.
- A "Save anyway" button on a stale record: it is the silent overwrite again.
- Comparing the whole form with what was read: defaults and server calculations would ask for nothing.
- Keeping drafts in the browser's storage: personal data would stay on shared computers.

## Consequences
- A new screen with typed values uses `guardLeave({ dirty, stay })`.
- A record gets the check by answering `iVersion` in its GET, its PUT and its actions, and refusing an older one with
  `409 {"error": "stale_version", "field": "iVersion", "detail": "<current>"}`. The form needs no change.
- A PUT made by an action of `resources/*.js` must send the model it was given, `iVersion` included.
- Deleting does not check the version.
- If the first creation succeeded but its answer was lost, and the body is edited before the retry, a second record is created.
