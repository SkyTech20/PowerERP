# 0046 - Motion, module colors, sales dashboard and contacts

- **Status:** Accepted. Extends 0032 and 0035 (nothing of them is superseded: the brand blue, the surface-card sidebar
  and the "variables only" rule stay).
- **Date:** 2026-12-27
- **Decided by:** user (chose "Bleu signature" on an animated mockup, over an indigo and an emerald palette)

## Context
The interface was clean but uniform: grey and blue everywhere, almost nothing moving. The user asked for a more
innovative look, with animated buttons and good colors, that still reads as a professional ERP. A walk through the CRM
as a salesperson also showed: the kanban cards hide a late activity, the dashboard shows nothing of the sales, the
buttons of an activity pile up on three lines, the owner report has no chart, and Contacts is a locked menu entry.

## Decision

### D1. Color
- `--primary` and the status colors do not change. Each module has one color, a pair of variables per theme:
  `--mod-<key>` (icon, thin line) and `--mod-<key>-soft` (icon tile), keys of `MENU`: `gl ap pur ar sales inv prod qa hr
  fa proj crm rep admin`. `.mod-<key>` sets `--mc` / `--ms` from them; a component uses `var(--mc, var(--primary))` and
  `var(--ms, var(--primary-soft))`.
- A module color marks an icon, a tile, a thin line or a chart series. It is never a text on its own, a large surface
  or a status, and never the only carrier of a meaning. `--mod-x` on `--mod-x-soft` and on `--surface`: 4.5:1 or more.
- The stages of the pipeline take `--stage-1` ... `--stage-6` in order (they wrap), `--success` for a won stage. The order is
  `iPos`, sent with each stage: its position from 0 among all the stages of the company, so a stage keeps its color everywhere.

### D2. Motion
- Variables: `--ease: cubic-bezier(.2, .8, .2, 1)`, `--t-fast: 140ms`, `--t-mid: 240ms`. Nothing lasts more than 400 ms,
  except a loading indicator, a chart or a figure drawn once (700 ms at most), the toast's timer line and the highlight of a field reached from the help (2.5 s).
- Only `transform`, `opacity`, colors and shadows move, never a size or a position that shifts the page's layout.
- **An entrance plays on a navigation only, never on a redraw.** The screens rebuild their HTML on each filter or
  keystroke: `router.js` puts `view-enter` on `#view` after the first render of a route and removes it after 500 ms.
  Every entrance is written under `.view-enter`.
- Motion never delays an input: no action waits for an animation, a field is focusable at once.
- `prefers-reduced-motion: reduce` turns all of it off, in one block of `styles.css` and in `motion.js`.
- `static/js/motion.js` is a leaf module (it imports nothing): `reducedMotion()`, `busy(button)` (returns
  `done(ok)`; spinner, `aria-busy`, same width, a check for 900 ms when ok and the button is still there),
  `countUp(el, value, format)` (the final text is in the HTML from the start; screen readers get it only).
- A button: lifts 1 px on hover, presses to .97; its icon may move (`plus` turns, an arrow slides). Tables stay dense.
- A list that loads shows skeleton rows after 150 ms, with `role="status"` text for screen readers.

### D3. API (all under /api/v1, permissions and record scope as the screens they come from)
- `GET /crm/pipeline`: each card gets `nextActivity`: `null` or `{id, cType, cSummary, dDeadline, cState}` (the earliest
  open activity of the lead, whoever it is assigned to; `cState` overdue / today / planned, on the business day).
  One query for the whole board, no query per card. The rows of `GET /crm/leads` get the same field.
- `GET /crm/reports/funnel ?team=&salesperson=` (screen `crm.report`): `{"stages": [{cCode, cDescFR, cDescEN, iPos, lWon,
  lActive, count, totals: [{cCurrency, dRevenue, dWeighted}]}]}`: the open opportunities per stage, aggregated in SQL,
  same columns and order as the kanban.
- `GET /dashboard/sales`: open to a signed-in user, it holds only the blocks the role and the plan may see, and only
  those are computed:
  - `cCurrency` (always there): the main currency of the company, shown first by the screen
  - `pipeline` (`crm.pipeline:view`): `{count, totals: [{cCurrency, dRevenue, dWeighted}], stages: [as the funnel]}`
  - `sales` (`sales.invoices:view`): `{months: [{cMonth: "2026-12", totals: [{cCurrency, dAmount}]}]}`: the last 6 business
    months, oldest first, a month without a sale included; posted invoices less credit notes, before taxes, by
    invoice date. An invoice has no salesperson: it follows the record scope through its customer, so a salesperson may see
    less here than in the invoices screen, which is limited by branch only; a merged customer: the scope of the one it was merged into
  - `myDay` (`crm.activities:view`): `{overdue, today, items: [up to 6 open activities of the user due today or
    before, oldest first, the shape of GET /activities]}`
- `GET /crm/contacts ?q=&customer=&page=&size=&sort=` (new screen `crm.contacts`, action `view` only, feature
  `sales.contacts`): `{total, page, size, items: [{cUid, cContact, cTitle, cPhone, cMobile, cEmail, cCustomer, cCustomerName,
  lBilling}]}`: the contacts of the active customers in the caller's record scope, SQL paging. The names of the fields are
  those of `CUSTOMER_CONTACT`; one it does not have is left out here and in the screen. Editing stays in the customer's
  form: a contact has one place to be written.
- Migration `0068`: `crm.contacts:view` to every role that has `sales.customers:view` (nobody gains a customer they
  could not already open).
- Amounts of different currencies are never added.
- The kanban still sends every open card: under 1 s with 5,000 of them, 2.6 s with 20,000. A limit per column is a later
  change of the contract.

### D4. Screens
- Kanban card: the next activity on one line (icon, summary, day), in the danger color with the word "late" when overdue;
  "nothing planned" in muted text when there is none.
- An activity row: "Done" and one "..." menu (edit, cancel, delete) that works by keyboard; one line high.
- Dashboard: the sales figures and "My day" first, then the figures that were there; a user with none of the new
  blocks sees the dashboard as before. A failure of the new route never empties the page.
- Owner report: the funnel and one bar per owner above the table, which stays (the chart is never the only source).
  One chart per currency.

## Rejected alternatives
- An animation library or a bundler: 0032, no build step; CSS is enough.
- An indigo or emerald main color: shown to the user, away from the brand's blue.
- Sales figures inside `/api/summary`: it computes every figure for everybody, then filters.
- Editing a contact in the contacts screen: two writers of the customer's child list, and its version.

## Consequences
- A new module adds its two color variables in both themes; a new entrance goes under `.view-enter`.
- An animation outside these rules is a review finding.
