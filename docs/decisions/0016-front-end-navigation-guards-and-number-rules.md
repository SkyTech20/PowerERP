# 0016 - Front-end: navigation guards, in-flight saves, routes.js as a leaf, the server's number rules

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator, frontend-developer

## Context
A review of `static/js` found that:
- an answer, error or debounce timer of a screen the user had left could draw over the new screen or rewrite its
  address (`history.replaceState`);
- a double click on Save or Delete sent the request twice;
- `num()` read thousands separators differently from the server (`"1,234.50"`, `"1 000,25"`), and `round2` / `money`
  did not round halves the way the server does;
- "today" came from `toISOString()`, which gives the UTC day, so in the evening in Quebec it was already tomorrow;
- the modules imported each other in cycles: menu.js <-> router.js, router -> screens -> router, and helpui -> menu ->
  router -> screens -> helpui.

## Decision
- **routes.js is the leaf module** for the menu entries, the routes and the permission helpers (`MENU`, `usable`,
  `menuItemOf`, `canOn`, `currentPath`, `ALIASES`, `routeOf`, `canOpen`, `activeMenuRoute`). It imports only
  `registry.js`, `state.js` and `views.js`. Screens and resources import these helpers from `routes.js`, never from
  `router.js` or `menu.js`; those two only re-export them for older code. `tests/js/imports.test.mjs` fails on any
  import cycle in `static/js`. It also checks that `core.js`, `state.js` and `registry.js` import nothing.
- **Navigation guards** live in `state.js`. `route()` calls `nextNav()`, which increments `navSeq`. A screen keeps
  `const live = navGuard()` from its creation, and once `live()` is false it does nothing: no render, no
  `history.replaceState`, no `location.hash`, no focus, no toast. `load()` returns false for a stale answer, a stale
  failure included. This applies the `seq` pattern of decision 0002 to every screen that reloads.
- Search boxes and other debounce timers use `debouncer(live)`, which is cancelled at the next navigation.
  `onLeave(fn)` stops anything else that outlives the screen, such as the IntersectionObserver of the Help screen.
  `route()` also ignores an error of a screen already left. `showLogin()` calls `nextNav()` and clears the view, the
  list state and the lookup caches.
- **Saves have an in-flight guard.** While a save or a delete is out, a `busy` flag disables the buttons, the render
  draws them disabled, and a second click or Enter does nothing. This covers the generic form, roles, lot status,
  traceability hold, replenishment, backups and settings. After a record is created, the flag stays on until its
  screen opens.
- In a form, edits typed while a recalculation is out are merged back into its answer (`mergeEdits`). If lines were
  added or removed meanwhile, the record is sent again.
- **Numbers follow decision 0004.** `decimalText()` in `core.js` is a port of the server's `decimal_text`, and `num()`
  reads typed numbers with it. `roundText(v, places)`, `roundHalfUp()` and `round2()` round half away from zero and
  never give `-0.00`. A typed text is rounded on its exact digits. A number is first rounded to 8 decimals from its
  shortest text, like `Decimal(repr(v))`. `money()` rounds this way before formatting. `supplierTaxes()` computes the
  TPS and TVQ (removed by 0023: purchase taxes come from the server).
- **Every "today" is `localDate()`** (`localDaysAgo(n)` for a day n days back), the day in the user's time zone.
  `toISOString().slice(0, 10)` is not used for a date.

## Rejected alternatives
- A guard inside each async handler only, with no shared counter: easy to forget, and the review found many such
  gaps.
- Blocking the form while a recalculation is out: the user loses their typing rhythm. Merging the edits keeps them.
- Moving `route()` into a leaf module: it needs every screen. Only the helpers moved, and the resources never call
  `route()`.
- Keeping the old `num()` (only the first comma made a decimal point): the client and the server read
  `"1,234.50"` differently.

## Consequences
- A new screen takes `navGuard()` and returns from `render()` when `live()` is false. Its search box uses
  `debouncer(live)`. Its save button gets an in-flight flag.
- A new import goes through `routes.js` for permissions and routes. `node --test tests/js/*.mjs` (`imports.test.mjs`)
  reports any cycle.
- Client-side amounts use `num` / `roundText` / `round2` / `money`. If decision 0004 changes, `tests/js/core.test.mjs`
  holds the server's expected values and must change with it.
- Dates shown or sent as "today" use `localDate()`.
