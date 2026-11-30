# 0022 - Save goes back to the list; stayAfterCreate for the records whose next step needs them saved

- **Status:** Accepted
- **Date:** 2026-11-30
- **Decided by:** user, orchestrator

## Context
On the generic form (`static/js/screens/form.js`), Save of a new record opened its own form and Save of an edit
stayed on the form, while Cancel and Delete went back to the list (or to the parent of a child record, such as a
location -> the Locations tab of its warehouse). Users expected Save to close the form too.

## Decision
- After a successful Save, new or edit, the form goes to `home()`, the same place as Cancel and Delete (with
  `setFormTab(R.parentTab)` for a child). The toast stays. `busy` stays on while the next screen opens (no second
  create). If the user already left the screen (`!live()`), nothing happens.
- A resource whose next step exists only once the record is created sets `stayAfterCreate: true`: after Create its
  form opens (as before); Save of an edit goes back to the list. The rule is the pure `afterSave(R, isNew)` in
  `form.js` (`"record"` or `"home"`). Flagged: `receptions` (check, put in stock), `counts` (sheet, post),
  `recipes` (submit, approve), `prodorders` (release), `qanc` (close), `salesinvoices` (print), `warehouses`
  (its Locations tab).
- Hand-written screens: Roles (`screens/roles.js`) follows the same rule: a new role opens (its users and history
  tabs exist once it is saved, and a role copied from another is usually adjusted next), an edit goes back to the
  list of the roles. Settings, backups and privacy are single pages with no list: they stay.
- A form opened from another screen goes back there, not to its list: the opener calls
  `setReturnTo({ key, route, tab })` (`state.js`) just before it navigates, and the next form of that resource
  takes it as its `home()` and tab (read once; the router clears it after every navigation, and a reload
  loses it: the form then returns to its list). Used by the Manufacturing tab of a product: the manufacturing data
  (`productmfg`) opened from it, new or existing, returns to the product on that tab. Opened from the menu, it
  returns to its list as before.

## Rejected alternatives
- A hard-coded list of resources in `form.js`: a new resource would have to change the generic form.
- Staying on the form after every Save: the user then clicks Cancel to leave, and Cancel looks like it drops
  what was saved.
- Going back to the list after every Create: for a reception, a count or an order the next action (post, release)
  is on the record, so the user would have to open it again at once.

## Consequences
- A new resource whose actions, panels or tabs need the record saved sets `stayAfterCreate: true` (with a comment
  saying why). Panels that are only previews or calculators (tax simulator, availability, time calculator, setup
  grid, price check) do not need it: the record can be opened from the list.
- `tests/js/nav.test.mjs` lists the flagged resources; change it with the flag.
