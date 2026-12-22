# 0019 - Business dates are in one configured time zone

- **Status:** Accepted. Superseded in part by 0038 (the time zone is per company / branch in SaaS mode)
- **Date:** 2026-11-29
- **Decided by:** code review of production (orchestrator), powererp-developer

## Context
The server took "today" and "now" from its own clock (`date.today()`, `datetime.now()`): UTC in a container. The
screens send the user's local date (decision 0016). An order released at 20:30 in Toronto got `dReleased`
2026-11-30T01:30, so every evening post was refused as "before release", the next local day passed the "not in the
future" check, and lots expiring today were treated as expired a few hours early.

## Decision
- `ERP_TIMEZONE` (an IANA name, default `America/Toronto`; an unknown name falls back to the default) is the time
  zone of every business date. One set of helpers in `powererp/core/values.py` reads the clock:
  `today()` (YYYY-MM-DD), `today_date()`, `now()` (YYYY-MM-DDTHH:MM:SS, local wall time, no offset), `now_local()`.
  They read the instant from `values._clock()` (UTC), the one place tests freeze.
- Business dates and the times kept on documents (posting dates, expiry checks, `dReleased`, `dCompleted`, step
  records, recipe approvals, invoice / count / reception timestamps, PowerWARE dates) use these helpers. They are
  stored as local wall time, and compared with `today()`, which is local too.
- Audit, login, backup and settings timestamps stay UTC-aware (`datetime.now(UTC)`): they are instants, not business
  dates.
- `tzdata` is a requirement (Windows and slim images have no zone database). The Dockerfiles and compose files set
  `ERP_TIMEZONE` and `TZ` (the same zone, for the logs).

## Rejected alternatives
- Relying on `TZ` of the container: one forgotten variable and the dates move again; a laptop and a server disagree.
- Storing UTC with an offset on every document field: every comparison with a typed date (a day, no time) would
  have to convert; the documents have always kept local wall time.
- Taking the date from the browser on every call: the server must decide alone (scheduled jobs, SkyAI).

## Consequences
New code never calls `date.today()` / naive `datetime.now()` for a business date: use `powererp.core.values`.
A deployment in another province sets `ERP_TIMEZONE` (e.g. `America/Vancouver`).

Times written before this change stay as they were: the server's clock, UTC in a container. They cannot be told
apart from the new local times (both are naive), and the old server's zone is not known, so they are not converted.
Consequence: an order released in the evening before the upgrade may keep a `dReleased` one day ahead of its local
release day, and the shop floor refuses a post dated that day (`before_release`) until the next local day.
Workaround: post the next day, or, while nothing has moved yet, send it back to draft and release it again.
