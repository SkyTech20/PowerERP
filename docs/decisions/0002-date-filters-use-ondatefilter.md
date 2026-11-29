# 0002 - Date filters of a screen are wired with onDateFilter, never a raw change listener

- **Status:** Accepted
- **Date:** 2026-11-28
- **Decided by:** user (bug report), orchestrator and powererp-developer (design), code-reviewer (approved)

## Context
The date filters of the Stock card, the Audit log and SCOR (`<input type="date">`) reloaded the screen on `change`.
Chrome fires `change` each time the segments form a valid date, so typing the year "2026" digit by digit gave the
years 0002, 0020 and 0202. Each one reloaded and re-rendered the view, and the input lost the focus before the year
was finished. Clearing a date with the keyboard (Backspace) fires a single event, with `badInput` set, and none after.

## Decision
A date filter is wired with `onDateFilter(el, fn, delay = 500)` from `static/js/core.js`:
- only a complete date (`dateComplete`: `YYYY-MM-DD` with a year of 1000 or more) or a cleared field is sent; a
  half-typed value (empty with `badInput`) is ignored while typing;
- the value is sent after `delay` ms with no further `change`, or at once on blur or Enter; leaving an emptied field
  whose applied date was not empty sends `""` once;
- nothing is sent once the input is no longer on the page (`isConnected`);
- `fn(value, { fromTimer })`: when `fromTimer` is true the screen reloads with `reloadKeepingFocus(id, load, render)`,
  which puts the focus back on the input only if the user was still in it (never steals it from another control).

A screen whose filters reload it keeps a `seq` counter in `load()`: `load()` returns false for a stale answer, a
stale failure included, and nothing is rendered for it, so a late, older answer never overwrites a newer one.
A re-render that does not reload (e.g. SCOR showing the applied date again after an empty value) goes through
`renderKeepingFocus(render, skipId)` so the control the user moved to keeps the focus.

## Rejected alternatives
- Raw `change` listener (the previous code): reloads mid-typing, which was the bug.
- Year check only, no pause: retyping the day or month of a full date still reloaded after the first digit.
- Reload only on blur: picking a date in the calendar would not filter until the user leaves the field.

## Consequences
Any new date filter on a screen uses `onDateFilter` (tests in `tests/js/dates.test.mjs`). Picking a date in the
calendar filters after about 0.5 s, or at once on blur or Enter. Known limit: the refocus puts the focus on the input,
not on the segment (day, month, year) being edited.
