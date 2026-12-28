// Navigation and late answers (static/js/state.js, router.js, lookups.js, screens/form.js): a screen never draws an
// answer that arrives once the user has moved on, and a late, older answer never replaces a newer one.
// Runs with a tiny stand-in for the page (no browser). Run from the PowerERP folder: node --test tests/js/*.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test, { mock } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, scrollTo() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
const { icon } = await import(pathToFileURL(join(STATIC, "js", "icons.js")).href);
const reEsc = (x) => x.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&"); // an icon's svg inside a RegExp
const GEAR = reEsc(icon("settings", 16)), WARN = reEsc(icon("alert", 16)); // the ⚙ / ⚠ of a line
globalThis.localStorage = { getItem: () => "en", setItem() {} };

// ---- a stand-in for the page: one element per selector, all of them "on the page"
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", value: "", hidden: false, disabled: false, isConnected: true, dataset: {}, style: {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, firstElementChild: null, on: {},
    addEventListener(type, fn) { this.on[type] = fn; }, // the last handler of each event (a test can call it)
    setAttribute(k, v) { this.attrs = { ...(this.attrs || {}), [k]: String(v) }; },
    removeAttribute(k) { if (this.attrs) delete this.attrs[k]; }, remove() {},
    focus() {}, setSelectionRange() {}, insertAdjacentHTML() {}, scrollIntoView() {}, appendChild() {},
    querySelector: (s) => el(s), querySelectorAll: () => [],
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {},
  body: fakeEl("body"), documentElement: { classList: { contains: () => false } }, activeElement: null, createElement: () => ({ remove() {} }),
};
globalThis.location = { hash: "#/", href: "http://x/#/" };
globalThis.history = { replaceState() {} };

// ---- the server: each request waits until the test answers it (help pages are answered at once: none)
let calls = [];
globalThis.fetch = (url, opts) => new Promise((resolve) => {
  const reply = (status, data) => resolve({ ok: status < 400, status, json: async () => data });
  if (String(url).includes("help/")) { reply(200, { screens: [] }); return; }
  const method = (opts && opts.method) || "GET";
  calls.push({ url: String(url), method, ok: (data) => reply(200, data), fail: () => reply(500, { error: "boom" }), reply });
});
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
const take = (part) => {
  const i = calls.findIndex((c) => c.url.includes(part));
  assert.ok(i >= 0, `a request to ${part} (sent: ${calls.map((c) => c.url).join(", ")})`);
  return calls.splice(i, 1)[0];
};

const S = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
const { resolve: resolveRoute, route } = await import(pathToFileURL(join(STATIC, "js", "router.js")).href);
const { bindLookup } = await import(pathToFileURL(join(STATIC, "js", "lookups.js")).href);
const { afterSave, focusKey, focusSelector, formView, initialTab, mergeEdits } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
const { MENU, activeMenuEntry, redirectOf } = await import(pathToFileURL(join(STATIC, "js", "routes.js")).href);
const { listRoute } = await import(pathToFileURL(join(STATIC, "js", "views.js")).href);
const { RES } = await import(pathToFileURL(join(STATIC, "js", "registry.js")).href);
const { listView } = await import(pathToFileURL(join(STATIC, "js", "screens", "list.js")).href);
S.setUser({ username: "ana", name: "Ana", role: "admin", isAdmin: true, permissions: [] });

test("navGuard: a screen is live until the next navigation; onLeave runs once, then", () => {
  const live = S.navGuard();
  let left = 0;
  S.onLeave(() => { left += 1; });
  assert.equal(live(), true);
  S.nextNav();
  assert.equal(live(), false);
  assert.equal(left, 1);
  S.nextNav();
  assert.equal(left, 1); // not again
  assert.equal(S.navGuard()(), true);
});

test("debouncer: one call after the pause, none once the user has left the screen", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const live = S.navGuard();
    const debounce = S.debouncer(live);
    const seen = [];
    debounce(() => seen.push("a"), 250);
    mock.timers.tick(100);
    debounce(() => seen.push("ab"), 250);
    mock.timers.tick(250);
    assert.deepEqual(seen, ["ab"]);
    debounce(() => seen.push("abc"), 250);
    S.nextNav(); // the user moves to another screen while the search waits
    mock.timers.tick(1000);
    assert.deepEqual(seen, ["ab"]);
  } finally {
    mock.timers.reset();
  }
});

test("route: the answer of a screen the user has left is not drawn over the new one", async () => {
  calls = [];
  location.hash = "#/";
  route(); // the dashboard waits for api/summary
  await settle();
  const summary = take("summary");
  location.hash = "#/account";
  await route(); // My account has nothing to load: drawn at once
  const shown = el("#view").innerHTML;
  assert.match(shown, /pwForm/);
  summary.ok({ suppliers: 1, activeSuppliers: 1 });
  await settle();
  assert.equal(el("#view").innerHTML, shown, "the late dashboard answer is dropped");
});

test("route: a failure of a screen the user has left does not replace the new one with an error", async () => {
  calls = [];
  location.hash = "#/";
  route();
  await settle();
  const summary = take("summary");
  location.hash = "#/account";
  await route();
  const shown = el("#view").innerHTML;
  summary.fail();
  await settle();
  assert.equal(el("#view").innerHTML, shown);
});

test("list: an older answer that comes back after a newer one is dropped (seq)", async () => {
  calls = [];
  const v = listView("categories"); // resources/inventory.js, loaded by the screens
  const first = v.load();
  await settle();
  const a = take("categories?");
  const second = v.load();
  await settle();
  const b = take("categories?");
  b.ok({ items: [], total: 0, page: 1, size: 25 });
  assert.equal(await second, true);
  a.ok({ items: [{ cCode: "OLD" }], total: 1, page: 1, size: 25 });
  assert.equal(await first, false, "the older answer is stale");
  S.nextNav();
  const third = v.load();
  await settle();
  take("categories?").ok({ items: [], total: 0, page: 1, size: 25 });
  assert.equal(await third, false, "an answer for a screen the user has left");
});

test("bindLookup: the list of older params that comes back late is not shown", async () => {
  calls = [];
  S.clearLookups();
  const sel = fakeEl("select");
  let wh = "A";
  const refresh = bindLookup(sel, "locations", null, () => ({ warehouse: wh }));
  await settle();
  const forA = take("warehouse=A");
  wh = "B";
  refresh();
  await settle();
  const forB = take("warehouse=B");
  forB.ok([{ code: "B-1", label: "" }]);
  await settle();
  assert.match(sel.innerHTML, /B-1/);
  forA.ok([{ code: "A-1", label: "" }]);
  await settle();
  assert.match(sel.innerHTML, /B-1/);
  assert.doesNotMatch(sel.innerHTML, /A-1/);
});

test("mergeEdits: what the user typed during a recalculation is put back into its answer", () => {
  const l0 = { cProduct: "P1", dQty: "2" }, l1 = { cProduct: "P2", dQty: "1" };
  const sent = { lines: [l0, l1] };
  const cur = { cCustomer: "C1", cNote: "typed meanwhile", lines: [l0, l1] };
  l1.dQty = "5"; // typed after the request was sent
  const res = { cCustomer: "C1", cNote: "", dTotal: "30.00", lines: [{ cProduct: "P1", dQty: "2", dPrice: "10.00" }, { cProduct: "P2", dQty: "1", dPrice: "10.00" }] };
  const out = mergeEdits(res, cur, { fields: new Set(["cNote"]), lines: [["lines", l1, "dQty"]] }, sent);
  assert.equal(out.cNote, "typed meanwhile");
  assert.equal(out.lines[1].dQty, "5");
  assert.equal(out.lines[1].dPrice, "10.00"); // what the server calculated is kept
  assert.equal(out.lines[0].dQty, "2");
  assert.equal(out.dTotal, "30.00");
  // a line that was not sent (added meanwhile) is not matched to the answer's lines
  const added = { cProduct: "P3", dQty: "9" };
  const out2 = mergeEdits({ lines: [{ dQty: "2" }] }, { lines: [l0, added] }, { fields: new Set(), lines: [["lines", added, "dQty"]] }, { lines: [l0] });
  assert.deepEqual(out2.lines, [{ dQty: "2" }]);
});

// ---- a resource with no tab of its own (hideTab: the locations, a tab inside each warehouse)
test("listRoute: a hideTab resource goes back to the first screen of its tab set; the others to their own list", () => {
  assert.equal(listRoute(RES.locations), "/inv/warehouses");
  assert.equal(listRoute(RES.warehouses), "/inv/warehouses");
  assert.equal(listRoute(RES.taxgroups), RES.taxgroups.route); // a tab of its own: its own list
  assert.equal(listRoute(RES.categories), RES.categories.route);
});

test("sidebar groups: only the group of the screen shown opens; the user's choices win until the next page load", async () => {
  const { arriveOnGroup, groupOf, userToggledGroup } = await import(pathToFileURL(join(STATIC, "js", "menu.js")).href);
  assert.equal(groupOf("/gl/projects"), "gl");
  assert.equal(groupOf("/po"), "pur");
  assert.equal(groupOf("/"), null); // the dashboard is a top entry
  const open = new Set(), user = new Set();
  arriveOnGroup(open, user, null, "pur"); // a page load on /po: only Purchasing
  assert.deepEqual([...open], ["pur"]);
  arriveOnGroup(open, user, "pur", "pur"); // another screen of the same group, or a redraw: nothing moves
  userToggledGroup(open, user, "pur", false); // the user closes it: it stays closed while they stay in the group
  arriveOnGroup(open, user, "pur", "pur");
  assert.deepEqual([...open], []);
  arriveOnGroup(open, user, "pur", "ap"); // to supplier invoices: Accounts payable opens
  assert.deepEqual([...open], ["ap"]);
  userToggledGroup(open, user, "gl", true); // the user opens General ledger
  arriveOnGroup(open, user, "ap", "inv"); // to inventory: AP (opened for the screen) closes, GL (the user's) stays
  assert.deepEqual([...open].sort(), ["gl", "inv"]);
  arriveOnGroup(open, user, "inv", null); // the dashboard: the groups stay as they are
  assert.deepEqual([...open].sort(), ["gl", "inv"]);
});

test("activeMenuEntry: one menu entry is marked; /gl/projects is Projects, not also GL Accounts (/gl)", () => {
  const routes = MENU.flatMap((m) => (m.route ? [m.route] : (m.items || []).filter((i) => typeof i === "object").map((i) => i.route)));
  assert.equal(activeMenuEntry("/gl/projects", routes), "/gl/projects");
  assert.equal(activeMenuEntry("/gl", routes), "/gl");
  assert.equal(activeMenuEntry("/", routes), "/");
  for (const r of routes) assert.equal(activeMenuEntry(r, routes), r, r); // every entry marks itself
});

// The API documentation (docs/decisions/0036): no menu entry, the address is typed by hand; administrators only
test("#/api-docs: in no menu entry, marks no entry, opens for an administrator only", () => {
  const entries = MENU.flatMap((m) => [m, ...(m.items || [])]).filter((i) => typeof i === "object");
  assert.deepEqual(entries.filter((i) => /api-?docs/i.test(`${i.k} ${i.route || ""}`)), []);
  const routes = entries.filter((i) => i.route).map((i) => i.route);
  assert.equal(activeMenuEntry("/api-docs", routes), null);
  assert.equal(activeMenuEntry("/api-docs/op/getPurchaseOrders", routes), null);
  assert.equal(redirectOf("/api-docs"), null);
  const view = (path) => { const v = resolveRoute(path); S.nextNav(); return v; };
  for (const path of ["/api-docs", "/api-docs/op/getPurchaseOrders", "/api-docs/tag/PowerWARE%20services"]) {
    assert.equal(typeof view(path).mainHtml, "function", path); // the documentation screen, not the dashboard
  }
  assert.equal(view("/admin/api-docs").mainHtml, undefined); // the old address is no screen any more
  S.setUser({ username: "bob", name: "Bob", role: "buyer", isAdmin: false, permissions: ["pur.po:view"] });
  try {
    assert.equal(view("/api-docs").mainHtml, undefined); // another user: the dashboard, as for the admin screens
  } finally {
    S.setUser({ username: "ana", name: "Ana", role: "admin", isAdmin: true, permissions: [] });
  }
});

test("redirectOf: the bare /inv/locations (the old list) goes to the warehouses; its forms stay", () => {
  assert.equal(redirectOf("/inv/locations"), "/inv/warehouses");
  assert.equal(redirectOf("#/inv/locations/"), "/inv/warehouses");
  assert.equal(redirectOf("/inv/locations/ENT-01/REC-01"), null);
  assert.equal(redirectOf("/inv/locations/new"), null);
  assert.equal(redirectOf("/inv/warehouses"), null);
  assert.equal(redirectOf("/"), null);
});

test("route: #/inv/locations is replaced by #/inv/warehouses (no history entry) and shows the warehouses", async () => {
  calls = [];
  const replaced = [];
  const before = globalThis.history.replaceState;
  globalThis.history.replaceState = (st, title, url) => { replaced.push(url); location.hash = url; };
  try {
    location.hash = "#/inv/locations";
    route();
    await settle();
    assert.deepEqual(replaced, ["#/inv/warehouses"]);
    take("warehouses?"); // the list of the warehouses is loading
    assert.ok(!calls.some((c) => c.url.includes("api/locations?")), "the old list of the locations is not loaded");
  } finally {
    globalThis.history.replaceState = before;
    calls = [];
  }
});

test("form of a location: the first crumb and Back of 'not found' go to the warehouses, not the old list", async () => {
  calls = [];
  const query = document.querySelector;
  document.querySelector = (sel) => (sel === "#totals" ? null : el(sel)); // a location has no totals
  try {
    S.nextNav();
    const v = formView("locations", "ENT-01/REC-01");
    const loading = v.load();
    await settle();
    take("locations/ENT-01/REC-01").ok({ cWarehouse: "ENT-01", cCode: "REC-01", cType: "receiving", lActive: true });
    await loading;
    v.render();
    const html = el("#view").innerHTML;
    assert.match(html, /<div class="crumbs"><a href="#\/inv\/warehouses">/);
    assert.doesNotMatch(html, /href="#\/inv\/locations"/);
    calls = [];

    S.nextNav();
    const gone = formView("locations", "ENT-01/NOPE");
    const loadingGone = gone.load();
    await settle();
    take("locations/ENT-01/NOPE").reply(404, { error: "not_found" });
    await loadingGone;
    gone.render();
    assert.match(el("#view").innerHTML, /<a class="btn" href="#\/inv\/warehouses\/ENT-01" data-home>/); // its warehouse
  } finally {
    document.querySelector = query;
    calls = [];
  }
});

// ---- after Save (docs/decisions/0022): back to the list, except a new record whose next step needs it saved
test("afterSave: back to the list by default; stayAfterCreate opens the new record, an edit of it goes back", async () => {
  for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js"]) await import(pathToFileURL(join(STATIC, "js", "resources", f)).href);
  assert.equal(afterSave({}, true), "home");
  assert.equal(afterSave({}, false), "home");
  assert.equal(afterSave({ stayAfterCreate: true }, true), "record");
  assert.equal(afterSave({ stayAfterCreate: true }, false), "home");
  const flagged = Object.keys(RES).filter((k) => RES[k].stayAfterCreate).sort();
  assert.deepEqual(flagged, ["counts", "prodorders", "qanc", "receptions", "recipes", "salesinvoices", "warehouses"]);
});

// ---- save(): where the form goes once saved (docs/decisions/0022)
async function openForm(key, id, record) {
  S.nextNav();
  const v = formView(key, id);
  const loading = v.load();
  await settle();
  if (record) take(`${RES[key].api}/${id}`).ok(record);
  await loading;
  v.render();
  calls = []; // the lookups of the form: not answered
  return v;
}
async function clickSave(api, method, answer) {
  el("#saveBtn").disabled = false;
  el("#saveBtn").on.click();
  await settle();
  const c = take(api);
  assert.equal(c.method, method);
  c.ok(answer);
  await settle();
}

test("save: an edit goes back to the list; busy stays on while it opens (no second save)", async () => {
  const query = document.querySelector;
  document.querySelector = (sel) => (sel === "#totals" ? null : el(sel));
  try {
    location.hash = "#/inv/categories/CAT1";
    await openForm("categories", "CAT1", { cCode: "CAT1", cDescFR: "Vis" });
    await clickSave("categories/CAT1", "PUT", { cCode: "CAT1", cDescFR: "Vis" });
    assert.equal(location.hash, "#/inv/categories");
    assert.equal(el("#saveBtn").disabled, true, "busy stays on");
    el("#saveBtn").on.click(); // a second click while the list opens
    await settle();
    assert.equal(calls.length, 0, "nothing sent again");
  } finally {
    document.querySelector = query;
    calls = [];
  }
});

test("save: a location goes back to the Locations tab of its warehouse, new or edit", async () => {
  const query = document.querySelector;
  document.querySelector = (sel) => (sel === "#totals" ? null : el(sel));
  try {
    const loc = { cWarehouse: "ENT-01", cCode: "REC-01", cType: "receiving", lActive: true };
    await openForm("locations", "ENT-01/REC-01", loc);
    S.setFormTab(null);
    await clickSave("locations/ENT-01/REC-01", "PUT", loc);
    assert.equal(location.hash, "#/inv/warehouses/ENT-01");
    assert.equal(S.formTab, "locations");

    S.setPrefill({ key: "locations", values: { cWarehouse: "PLANT", cCode: "X-1" } });
    S.nextNav();
    const v = formView("locations", null);
    const loading = v.load();
    await settle();
    calls.filter((c) => c.url.includes("lookups/")).forEach((c) => c.ok([])); // the lookups of the defaults
    calls = [];
    await loading;
    v.render();
    calls = [];
    S.setFormTab(null);
    await clickSave("api/locations", "POST", { cWarehouse: "PLANT", cCode: "X-1" });
    assert.equal(location.hash, "#/inv/warehouses/PLANT");
    assert.equal(S.formTab, "locations");
  } finally {
    document.querySelector = query;
    calls = [];
  }
});

test("save: stayAfterCreate opens the new record (a warehouse); an edit of it goes back to the list", async () => {
  const query = document.querySelector;
  document.querySelector = (sel) => (sel === "#totals" ? null : el(sel));
  try {
    S.setPrefill({ key: "warehouses", values: { cCode: "W9", cNameFR: "Neuf" } });
    await openForm("warehouses", null);
    await clickSave("api/warehouses", "POST", { cCode: "W9", cNameFR: "Neuf" });
    assert.equal(location.hash, "#/inv/warehouses/W9");

    await openForm("warehouses", "W9", { cCode: "W9", cNameFR: "Neuf" });
    await clickSave("warehouses/W9", "PUT", { cCode: "W9", cNameFR: "Neuf" });
    assert.equal(location.hash, "#/inv/warehouses");
  } finally {
    document.querySelector = query;
    calls = [];
  }
});

test("roles: Save of an edit goes back to the list of the roles", async () => {
  const { roleFormView } = await import(pathToFileURL(join(STATIC, "js", "screens", "roles.js")).href);
  try {
    S.nextNav();
    const v = roleFormView("BUYER");
    const loading = v.load();
    await settle();
    take("api/permissions").ok([{ cModule: "inv", cScreen: "inv.items", actions: ["view", "edit"] }]);
    await settle();
    take("roles/BUYER").ok({ cCode: "BUYER", cDescFR: "Acheteur", cDescEN: "", lActive: true, lAdmin: false, permissions: [], users: [] });
    await loading;
    v.render();
    calls = [];
    el("#rlSave").on.click();
    await settle();
    const c = take("roles/BUYER");
    assert.equal(c.method, "PUT");
    c.ok({ cCode: "BUYER", permissions: [] });
    await settle();
    assert.equal(location.hash, "#/admin/roles");
  } finally {
    calls = [];
  }
});

// A recalculation redraws the form: the field the user tabbed to gets the focus back (focusKey -> focusSelector)
test("focus kept across a redraw: a line cell, a detail panel, a field, a total, an id", () => {
  // a minimal element: its data-*, id, selection and the ancestors closest() finds
  const el = (dataset, ancestors = {}, extra = {}) => ({ dataset, id: extra.id || "", selectionStart: extra.start, selectionEnd: extra.end, closest: (sel) => ancestors[sel] || null });
  const grid = { dataset: { grid: "lines" } };
  const cell = el({ lf: "dUnitCost" }, { "[data-grid]": grid, "tr[data-line]": { dataset: { line: "2" } } }, { start: 1, end: 3 });
  const k = focusKey(cell);
  assert.deepEqual(k, { grid: "lines", line: "2", lf: "dUnitCost", start: 1, end: 3 });
  assert.equal(focusSelector(k), '[data-grid="lines"] tr[data-line="2"] [data-lf="dUnitCost"]');
  const panel = el({ lf: "dQty" }, { "[data-grid]": { dataset: { grid: "steps" } }, "[data-panel]": {} });
  assert.equal(focusSelector(focusKey(panel)), '[data-grid="steps"] [data-panel] [data-lf="dQty"]');
  assert.equal(focusSelector(focusKey(el({ f: "dCreationDate" }))), '#form [data-f="dCreationDate"]');
  const total = focusKey(el({ f: "dFreight" }, { "#totals": {} }, { start: 4, end: 4 }));
  assert.deepEqual(total, { f: "dFreight", totals: true, start: 4, end: 4 });
  assert.equal(focusSelector(total), '#totals [data-f="dFreight"]');
  assert.equal(focusSelector(focusKey(el({}, {}, { id: 'saveBtn"x' }))), '[id="saveBtn\\"x"]');
  // a select has no selection; nothing to find again: null
  assert.deepEqual(focusKey(el({ f: "cSupplierCode" })), { f: "cSupplierCode", totals: false, start: null, end: null });
  assert.equal(focusKey(el({})), null);
  assert.equal(focusKey(el({ lf: "x" })), null); // a line cell outside a grid
  assert.equal(focusKey(null), null);
  assert.equal(focusSelector(null), null);
});

// ---- the tab a form opens on (R.defaultTab), kept across a reload; a panel runs an action of the resource
test("initialTab: the tab asked by the opener, else the record's own (R.defaultTab), else the first", () => {
  const R = { formTabs: [["order", "x"], ["floor", "y"]], defaultTab: (m) => (m.cStatus === "released" ? "floor" : "order") };
  assert.equal(initialTab({}, "floor", {}), null); // no tabs
  assert.equal(initialTab(R, null, null), "order"); // before the record is read
  assert.equal(initialTab(R, null, { cStatus: "released" }), "floor");
  assert.equal(initialTab(R, null, { cStatus: "draft" }), "order");
  assert.equal(initialTab(R, "order", { cStatus: "released" }), "order"); // the opener asked for it
  assert.equal(initialTab(R, "nope", { cStatus: "released" }), "floor"); // not a tab of this form
  assert.equal(initialTab({ ...R, defaultTab: () => "nope" }, null, {}), "order");
  assert.equal(initialTab({ formTabs: R.formTabs }, null, { cStatus: "released" }), "order"); // no defaultTab: as before
});

test("form: a record opens on its own tab, stays on it after a panel's reload; ctx.action runs a shown action only", async () => {
  const query = document.querySelector;
  document.querySelector = (sel) => (sel === "#totals" ? null : el(sel));
  let ctx = null;
  const ran = [];
  const to = (cStatus) => async (m) => { ran.push(cStatus); return { ...m, cStatus }; };
  RES.tabtest = {
    api: "tabtest", route: "/tabtest", title: "common.save", one: "common.save", newTitle: "common.save", id: (r) => r.iNo, label: (r) => String(r.iNo),
    formTabs: [["order", "common.save"], ["floor", "common.cancel"]], defaultTab: (m) => (["released", "started"].includes(m.cStatus) ? "floor" : "order"),
    sections: [{ tab: "order", t: "common.save", fields: [{ f: "cName", l: "common.save" }] }],
    panels: [{ tab: "floor", html: () => "<p>floor</p>", bind: (m, c) => { ctx = c; } }],
    actions: [
      { id: "go", l: "common.save", show: (m) => m.cStatus === "released", run: async (m) => { ran.push("go"); return { ...m, lDone: true }; } },
      { id: "hidden", l: "common.save", show: () => false, run: async () => { ran.push("hidden"); return null; } },
      { id: "release", l: "common.save", run: to("released") },
      { id: "start", l: "common.save", run: to("started") },
      { id: "complete", l: "common.save", run: to("completed") },
      { id: "cancel", l: "common.save", run: to("cancelled") },
    ],
  };
  const active = () => (el("#view").innerHTML.match(/data-ftab="(\w+)" class="active"/) || [])[1];
  try {
    await openForm("tabtest", "1", { iNo: 1, cName: "A", cStatus: "released" });
    assert.equal(active(), "floor");
    assert.equal(ctx.live(), true);
    assert.equal(ctx.reload({ iNo: 1, cName: "B", cStatus: "completed" }), true, "drawn");
    assert.equal(active(), "floor", "a panel's reload keeps the tab, even when the status changed");
    ctx.reload({ iNo: 1, cName: "B", cStatus: "released" });
    await ctx.action("hidden");
    await ctx.action("unknown");
    assert.deepEqual(ran, []);
    await ctx.action("go"); // the status does not change: the tab stays
    assert.deepEqual(ran, ["go"]);
    assert.equal(active(), "floor");
    await ctx.action("start"); // another status with the same tab of its own: the tab stays
    assert.equal(active(), "floor");
    await ctx.action("complete"); // the status changed and its own tab is another one: that tab opens
    assert.equal(active(), "order");
    await openForm("tabtest", "2", { iNo: 2, cName: "C", cStatus: "draft" });
    assert.equal(active(), "order");
    await ctx.action("release"); // Release: the shop floor
    assert.equal(active(), "floor");
    await ctx.action("cancel");
    assert.equal(active(), "order");
    S.setFormTab("order"); // asked by the screen that opens the form
    await openForm("tabtest", "3", { iNo: 3, cName: "D", cStatus: "released" });
    assert.equal(active(), "order");
    // an answer that comes once the user moved to another screen: nothing drawn, reload says so (decision 0016)
    const before = el("#view").innerHTML;
    S.nextNav();
    assert.equal(ctx.live(), false);
    assert.equal(ctx.reload({ iNo: 3, cName: "late", cStatus: "completed" }), false);
    assert.equal(el("#view").innerHTML, before);
  } finally {
    delete RES.tabtest;
    document.querySelector = query;
    calls = [];
  }
});

// ---- the lines of a document: the accounting in a row under each line (closed), the calculated values as text
const salesInvoice = (over = {}) => ({
  iNo: 5, cType: "invoice", cStatus: "draft", cCustomer: "C1", cCustomerName: "Client", dDate: "2026-12-01", taxes: [], dSubTotal: "15.00", dTotal: "15.00",
  lines: [
    { cProduct: "CONF-FRAISE-250", cDescription: "Strawberry jam 250 g", dQty: "2", cUOM: "UN", dPrice: "5.00", dDiscountPct: "", dNetPrice: "5.00", dAmount: "10.00", cTaxGroup: "ZERO", cGL: "4000", cCC1: "200", cCC2: "", cProject: "" },
    { cProduct: "TUBE-T8", cDescription: "Tube", dQty: "1", cUOM: "UN", dPrice: "5.00", dDiscountPct: "", dNetPrice: "5.00", dAmount: "5.00", cTaxGroup: "ZERO", cGL: "", cCC1: "", cCC2: "", cProject: "" },
    { cProduct: "", cDescription: "", dQty: "1", cUOM: "", dPrice: "", dDiscountPct: "", dNetPrice: "", dAmount: "", cTaxGroup: "", cGL: "" }, // just added
  ],
  ...over,
});
const view = () => el("#view").innerHTML;
const subRow = (i) => (view().match(new RegExp(`<tr class="sub-row" data-sub="${i}" id="sub-lines-${i}" ?(hidden)?>`)) || [])[0];
// the stand-in page has every element: #totals only for a form with R.totals (the sales invoice draws its own)
const realQuery = document.querySelector;
const totalsOf = (key) => { document.querySelector = (sel) => (sel === "#totals" && !(RES[key] && RES[key].totals) ? null : el(sel)); };
const clickOn = (card, attr, value) => el(card).on.click({ target: { closest: (sel) => (sel === `[${attr}]` ? { dataset: value } : null) } });

test("lines: the accounting is not a column; each line has its row under it, closed, opened by ⚙ (⚠ without a GL)", async () => {
  totalsOf("salesinvoices");
  try {
    await openForm("salesinvoices", "5", salesInvoice());
    const html = view();
    for (const f of ["cGL", "cCC1", "cCC2", "cProject"]) assert.doesNotMatch(html, new RegExp(`<th[^>]*data-col="${f}"`), f);
    for (const f of ["cProduct", "dQty", "cUOM", "dNetPrice", "dAmount", "cTaxGroup"]) assert.match(html, new RegExp(`<th[^>]*data-col="${f}"`), f);
    assert.match(subRow(0), /hidden/);
    assert.match(subRow(1), /hidden/);
    // the fields of the row: labelled, the lookups of the accounting
    assert.match(html, /<label for="sl-lines-0-cGL">GL<\/label><select data-lf="cGL" data-lookup="gl"\s+id="sl-lines-0-cGL"/);
    assert.match(html, /<label for="sl-lines-1-cProject">/);
    // line 1 has its GL: ⚙ "Accounting"; line 2 has none: ⚠ "No GL account"
    assert.match(html, new RegExp(String.raw`class="sub-btn" data-sub-toggle="0" aria-expanded="false" aria-controls="sub-lines-0"\s+title="Accounting" aria-label="Accounting">` + GEAR + "<"));
    assert.match(html, new RegExp(String.raw`class="sub-btn warn" data-sub-toggle="1" aria-expanded="false" aria-controls="sub-lines-1"\s+title="No GL account" aria-label="Accounting — No GL account">` + WARN + "<"));
    // a new empty line (no product yet) has no ⚠: only the lines the totals list
    assert.match(html, new RegExp(`class="sub-btn" data-sub-toggle="2"[^>]*>${GEAR}<`));
    assert.match(html, /data-sub-all aria-pressed="false" style="margin-left:auto">Show accounting</);
    // the titles over the ⚙ and ✕ columns
    assert.match(html, /<th class="sub-col btn-col">Accounting<\/th><th class="del-col btn-col">Delete<\/th><\/tr><\/thead>/);
    // the calculated values are text (no grey input), the numbers right-aligned in their cell
    for (const f of ["dNetPrice", "dAmount", "cTaxGroup"]) {
      assert.match(html, new RegExp(`<span class="cell-ro" data-ro="${f}">`), f);
      assert.doesNotMatch(html, new RegExp(`data-lf="${f}"`), f);
    }
    // a phone shows each line as a card: every cell carries its column title (data-label)
    assert.match(html, /<td class="sub-col" data-label="Accounting">/);
    assert.match(html, /<td class="w-sm num " data-label="Amount"><span class="cell-ro" data-ro="dAmount">10.00<\/span>/);
    assert.match(html, /<span class="cell-ro" data-ro="cTaxGroup">ZERO<\/span>/);
    // the product and the unit: their code in the select (short); no name under the product (Description has it)
    assert.match(html, /<td class="w-prod  " data-label="Product"><select data-lf="cProduct" data-lookup="sellable_products" data-short="1" aria-label="Product"><option value=""><\/option><option value="CONF-FRAISE-250" selected>CONF-FRAISE-250<\/option><\/select><\/td>/);
    assert.doesNotMatch(html, /cell-name|data-name|aria-describedby/);
    assert.match(html, /<td class="w-code  " data-label="Unit"><select data-lf="cUOM" data-lookup="product_uoms" data-short="1"/);
    // the header has the cells' width classes
    assert.match(html, /<th class="w-prod " data-col="cProduct">/);
    assert.match(html, /<th class="w-code " data-col="cUOM">/);
    // the totals at the bottom of the lines card, not a card of their own; the line without a GL listed beside them
    assert.match(html, /data-grid="lines"[\s\S]*<div class="totals" data-sales-totals>[\s\S]*Lines without a GL account: 2/);
    assert.doesNotMatch(html, /<h2>Totals<\/h2>/);
    // no fixed minimum width over the screen: the grid of 9 columns fits 1280 px
    const min = +(html.match(/<table class="grid lines" style="min-width:(\d+)px"/) || [])[1];
    assert.ok(min > 0 && min <= 952, String(min));
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

test("lines: a row opened stays open across a redraw (a recalculation); Show accounting opens all, then hides all", async () => {
  totalsOf("salesinvoices");
  try {
    const v = await openForm("salesinvoices", "5", salesInvoice());
    clickOn('[data-grid="lines"]', "data-sub-toggle", { subToggle: "1" });
    v.render(); // what a recalculation does
    assert.doesNotMatch(subRow(1), /hidden/);
    assert.match(subRow(0), /hidden/);
    assert.match(view(), /data-sub-toggle="1" aria-expanded="true"/);
    v.render();
    assert.doesNotMatch(subRow(1), /hidden/, "still open");
    clickOn('[data-grid="lines"]', "data-sub-all", {});
    v.render();
    assert.doesNotMatch(subRow(0), /hidden/);
    assert.doesNotMatch(subRow(1), /hidden/);
    assert.match(view(), /data-sub-all aria-pressed="true" style="margin-left:auto">Hide accounting</);
    clickOn('[data-grid="lines"]', "data-sub-all", {});
    v.render();
    assert.match(subRow(0), /hidden/);
    assert.match(subRow(1), /hidden/);
    clickOn('[data-grid="lines"]', "data-sub-toggle", { subToggle: "0" });
    clickOn('[data-grid="lines"]', "data-sub-toggle", { subToggle: "0" }); // closed again
    v.render();
    assert.match(subRow(0), /hidden/);
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

test("lines: a save refused on a field of the accounting opens that line's row on the field", async () => {
  totalsOf("salesinvoices");
  try {
    const v = await openForm("salesinvoices", "5", salesInvoice());
    el("#saveBtn").disabled = false;
    el("#saveBtn").on.click();
    await settle();
    take("sales-invoices/5").reply(400, { error: "unknown_cc", field: "lines", detail: "1: 999" });
    await settle();
    assert.doesNotMatch(subRow(0), /hidden/);
    assert.match(subRow(1), /hidden/);
    assert.match(view(), /<tr data-line="0" class=" invalid">/);
    assert.match(view(), /<div class="field invalid"><label for="sl-lines-0-cCC1">/);
    assert.match(view(), /<span class="err" id="sl-lines-0-[^"]+-err">/); // its id: the input is described by it (decision 0052)
    // closed again by the user: its ⚙ keeps the warn style while the error is there
    clickOn('[data-grid="lines"]', "data-sub-toggle", { subToggle: "0" });
    v.render();
    assert.match(subRow(0), /hidden/);
    assert.match(view(), new RegExp(`class="sub-btn warn" data-sub-toggle="0"[^>]*>${GEAR}<`));
    // an error no column claims (a tax group of a line): the toast only, no line marked, nothing opened
    el("#saveBtn").disabled = false;
    el("#saveBtn").on.click();
    await settle();
    take("sales-invoices/5").reply(400, { error: "no_tax_rate", field: "lines", detail: "2: unknown tax group" });
    await settle();
    assert.doesNotMatch(view(), /class=" invalid"/);
    assert.match(subRow(1), /hidden/);
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

// The stand-in page finds nothing with querySelectorAll: here the card gives line 2 (index 1), its row the GL select,
// and the line its Description input, as a page would
test("lines: a GL picked in the row turns ⚠ into ⚙ in place", async () => {
  totalsOf("salesinvoices");
  const card = el('[data-grid="lines"]');
  const subTr = el('tr[data-sub="1"]');
  const was = [card.querySelectorAll, subTr.querySelectorAll];
  const gl = { ...fakeEl("gl"), tagName: "SELECT", type: "select-one", value: "", options: [], dataset: { lf: "cGL", lookup: "gl" } };
  const desc = { ...fakeEl("desc"), tagName: "INPUT", type: "text", value: "Tube", dataset: { lf: "cDescription" } };
  const tr = { ...fakeEl("tr1"), dataset: { line: "1" }, querySelectorAll: (s) => (s === "[data-lf]" ? [desc] : []) };
  card.querySelectorAll = (s) => (s === "tr[data-line]" ? [tr] : []);
  subTr.querySelectorAll = (s) => (s === "[data-lf]" ? [gl] : []);
  try {
    await openForm("salesinvoices", "5", salesInvoice());
    const btn = el('[data-sub-toggle="1"]');
    gl.value = "4000";
    gl.on.change(); // bindLookup: the GL picked
    assert.equal(btn.innerHTML, icon("settings", 16));
    assert.equal(btn.className, "sub-btn");
    assert.equal(btn.title, "Accounting");
    assert.equal(btn.attrs["aria-label"], "Accounting");
    gl.value = "";
    gl.on.change(); // cleared: ⚠ again
    assert.deepEqual([btn.innerHTML, btn.className, btn.title, btn.attrs["aria-label"]], [icon("alert", 16), "sub-btn warn", "No GL account", "Accounting — No GL account"]);
    desc.value = "Fluorescent tube T8";
    desc.on.input(); // a Description typed: nothing drawn under the product
    assert.ok(!els.has('[data-name="cProduct"]'));
  } finally {
    [card.querySelectorAll, subTr.querySelectorAll] = was;
    document.querySelector = realQuery;
    calls = [];
  }
});

test("form: Delete, Cancel and Save are in the bar under the form, not in the page head; a locked record has no bar", async () => {
  const query = document.querySelector;
  document.querySelector = (sel) => (sel === "#totals" ? null : el(sel));
  try {
    await openForm("categories", "CAT1", { cCode: "CAT1", cDescFR: "Vis" });
    const html = el("#view").innerHTML;
    const head = html.slice(0, html.indexOf('<form id="form"'));
    const bar = html.slice(html.indexOf('<div class="form-bar">'));
    assert.ok(html.includes('<div class="form-bar">'), "the bar is drawn");
    for (const id of ['id="deleteBtn"', 'id="saveBtn"', "data-home>Cancel</a>"]) {
      assert.ok(bar.includes(id), id + " in the bar");
      assert.ok(!head.includes(id), id + " not in the page head");
    }
  } finally {
    document.querySelector = query;
    calls = [];
  }
  totalsOf("salesinvoices");
  try {
    await openForm("salesinvoices", "5", salesInvoice({ cStatus: "posted" }));
    assert.doesNotMatch(view(), /class="form-bar"/);
    assert.doesNotMatch(view(), /id="saveBtn"/);
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

test("lines: a posted invoice shows its accounting read only, closed until opened", async () => {
  totalsOf("salesinvoices");
  try {
    const v = await openForm("salesinvoices", "5", salesInvoice({ cStatus: "posted" }));
    assert.match(subRow(0), /hidden/);
    assert.doesNotMatch(view(), /data-remove=/);
    clickOn('[data-grid="lines"]', "data-sub-toggle", { subToggle: "0" });
    v.render();
    assert.doesNotMatch(subRow(0), /hidden/);
    assert.match(view(), /<input type="text" data-lf="cGL" value="4000"\s+readonly id="sl-lines-0-cGL"/);
    assert.doesNotMatch(view(), /<select data-lf="cGL"/);
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

test("lines: the PO, the reception and the supplier invoice have the same row; their totals beside the warnings", async () => {
  const records = {
    po: ["PO-1", { cPO: "PO-1", cSupplierCode: "S1", cSupplierName: "Sup", dFreight: "0", dGST: "0", dPST: "0", lines: [{ cUnique: "1", cProductcode: "A", cProductDesc: "Item A", dQuantity: "1", dUnitCost: "2", cGL: "" }] }],
    receptions: ["700001", { NoReception: "700001", NoBonCommande: "PO-1", Transport: "0", TPS: "0", TVQ: "0", lStockPosted: false, lines: [{ CodeArticle: "A", Description: "Item A", QuantiteRecue: "1", PrixUnitaire: "2", cGL: "5100" }] }],
    invoices: ["7", { id: 7, cNoFacture: "F-1", cNoFourn: "S1", cStatut: "Draft", cDevise: "CAD", dTransport: "0", dTotalTPS: "0", dTotalTVP: "0", lines: [{ cCodeProduit: "A", cDescription: "Item A", dQuantite: "1", dCoutUnitaire: "2", cGL: "" }] }],
  };
  try {
    for (const [key, [id, rec]] of Object.entries(records)) {
      totalsOf(key);
      await openForm(key, id, rec);
      const html = view();
      for (const f of ["cGL", "cCC1", "cCC2", "cProject"]) assert.doesNotMatch(html, new RegExp(`<th[^>]*data-col="${f}"`), `${key} ${f}`);
      assert.match(subRow(0), /hidden/, key);
      assert.match(html, /<label for="sl-lines-0-cCC2">/, key);
      assert.match(html, new RegExp(`data-sub-toggle="0"[^>]*>${rec.lines[0].cGL ? GEAR : WARN}<`), key);
      assert.match(html, /<div class="totals" id="totals">/, key);
      // the totals: the warnings and the note on the left of the table
      const totals = el("#totals").innerHTML;
      assert.ok(totals.indexOf('class="totals-side"') >= 0 && totals.indexOf('class="totals-side"') < totals.indexOf("<table>"), key);
      if (!rec.lines[0].cGL) assert.match(totals, /Lines without a GL account: 1/, key);
    }
    // the reception's grid is no longer 2000 px wide
    await openForm("receptions", "700001", records.receptions[1]);
    assert.doesNotMatch(view(), /min-width:2000px/);
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

test("every form with lines or grids still draws (new record), and only the accounting is moved out", async () => {
  let drawn = 0;
  try {
    for (const [key, R] of Object.entries(RES)) {
      if (!R.sections || (!R.lines && !R.grids)) continue;
      totalsOf(key);
      S.nextNav();
      const v = formView(key, null);
      const loading = v.load();
      await settle();
      calls.filter((c) => c.url.includes("lookups/")).forEach((c) => c.ok([]));
      await loading;
      assert.doesNotThrow(() => v.render(), key);
      drawn += 1;
      const html = view();
      const subs = [...(R.lines ? R.lines.cols : []), ...(R.grids || []).flatMap((G) => G.cols)].filter((c) => c.sub);
      assert.equal(/data-sub-toggle/.test(html), subs.length > 0 && /<tr data-line=/.test(html) && !!R.lines && !R.lines.detail, key);
      // every header drawn has its cells' width class: the columns are the same with no line as with lines
      for (const G of [R.lines, ...(R.grids || [])].filter((x) => x && !x.detail)) {
        for (const c of G.cols.filter((x) => x.w && !x.sub)) {
          if (html.includes(`data-col="${c.f}"`)) assert.match(html, new RegExp(`<th class="${c.w} [^"]*" data-col="${c.f}">`), `${key} ${c.f}`);
        }
      }
      calls = [];
    }
    assert.ok(drawn >= 15, String(drawn)); // 15 forms today
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

// ---- the sales invoice without its customer: nothing is calculated, the lines card says why
test("lines: an empty grid has the same header widths as one with lines", async () => {
  totalsOf("salesinvoices");
  try {
    await openForm("salesinvoices", "5", salesInvoice({ lines: [] }));
    const html = view();
    assert.doesNotMatch(html, /<tr data-line=/);
    for (const [f, w] of [["cProduct", "w-prod"], ["cDescription", "w-desc"], ["dQty", "w-xs"], ["cUOM", "w-code"], ["dPrice", "w-sm"], ["dNetPrice", "w-sm"], ["cTaxGroup", "w-xs"]]) {
      assert.match(html, new RegExp(`<th class="${w} [^"]*" data-col="${f}">`), f);
    }
    assert.match(html, /<th class="sub-col btn-col">Accounting<\/th><th class="del-col btn-col">Delete<\/th>/);
  } finally {
    document.querySelector = realQuery;
    calls = [];
  }
});

test("lines: a line added or a product picked without the customer says to pick it first; the customer picked clears it", async () => {
  totalsOf("salesinvoices");
  const msg = "Pick the customer first: the price, discount, taxes and description come from it.";
  const card = el('[data-grid="lines"]');
  const was = card.querySelectorAll;
  const cust = el('[data-f="cCustomer"]');
  const prod = { ...fakeEl("prod"), tagName: "SELECT", type: "select-one", value: "", options: [], dataset: { lf: "cProduct", lookup: "sellable_products" } };
  const tr = { ...fakeEl("tr0"), dataset: { line: "0" }, querySelectorAll: (s) => (s === "[data-lf]" ? [prod] : []) };
  try {
    // a product picked on a line (the stand-in page gives the line its product select)
    card.querySelectorAll = (s) => (s === "tr[data-line]" ? [tr] : []);
    await openForm("salesinvoices", "5", salesInvoice({ cCustomer: "", lines: [{ cProduct: "", cDescription: "", dQty: "1", cUOM: "", cGL: "" }] }));
    assert.doesNotMatch(view(), /data-needs-first/);
    prod.value = "TUBE-T8";
    prod.on.change();
    await settle();
    assert.ok(view().includes(`<span class="help warn" data-needs-first role="status">${msg}</span>`));
    assert.match(view(), /<div class="field span-2 invalid"><label for="f-cCustomer">/);
    assert.ok(!calls.some((c) => c.url.includes("/calc")), "nothing asked to the server without a customer");
    card.querySelectorAll = was;

    // a line added
    cust.tagName = "SELECT";
    await openForm("salesinvoices", "5", salesInvoice({ cCustomer: "", lines: [] }));
    assert.doesNotMatch(view(), /data-needs-first/);
    el("[data-add]").on.click();
    assert.ok(view().includes(msg));
    assert.match(view(), /<div class="field span-2 invalid"><label for="f-cCustomer">/);
    // the customer picked: the message goes, the lines are calculated with it
    cust.value = "C1";
    cust.on.change();
    await settle();
    const c = take("sales-invoices/5/calc");
    assert.equal(c.method, "POST");
    c.ok(salesInvoice({ cCustomer: "C1", lines: [{ cProduct: "", cDescription: "", dQty: "1", cUOM: "", cGL: "" }] }));
    await settle();
    assert.doesNotMatch(view(), /data-needs-first/);
    assert.doesNotMatch(view(), /<div class="field span-2 invalid"><label for="f-cCustomer">/);
    // a customer already there: no message when a line is added
    el("[data-add]").on.click();
    assert.doesNotMatch(view(), /data-needs-first/);
  } finally {
    card.querySelectorAll = was;
    delete cust.tagName;
    cust.value = "";
    document.querySelector = realQuery;
    calls = [];
  }
});

test("list cards: every cardFields / cardTitle names a column of its list, the title is never a field", async () => {
  const { cardLayout } = await import(pathToFileURL(join(STATIC, "js", "cards.js")).href);
  const withCards = Object.keys(RES).filter((k) => RES[k].cardFields || RES[k].cardTitle);
  assert.ok(withCards.length >= 15, withCards.join(" "));
  for (const k of withCards) {
    const cols = RES[k].columns.map((c) => c.f);
    for (const f of [...(RES[k].cardFields || []), RES[k].cardTitle, RES[k].cardTitleOr].filter(Boolean)) assert.ok(cols.includes(f), `${k}: ${f} is no column`);
    const { title, fields } = cardLayout(RES[k]);
    assert.ok(!fields.includes(title), k);
    assert.ok(fields.length <= 4, k);
    if (RES[k].cardFields) assert.deepEqual(fields, RES[k].cardFields, k);
  }
});

test("list: an export that ends after the user left and came back gives the list's new button its state again", async () => {
  calls = [];
  S.nextNav();
  const v = listView("categories");
  const loaded = v.load();
  await settle();
  take("categories?").ok({ items: [{ cCode: "A", cDescFR: "A" }], total: 1, page: 1, size: 25 });
  await loaded;
  v.render();
  const btn = el("#exportCsv");
  btn.dataset.list = "categories";
  btn.disabled = false;
  const running = btn.on.click({ currentTarget: btn });
  await settle();
  const exp = take("size=500");
  S.nextNav(); // the user leaves, then comes back to the list while the export runs
  const v2 = listView("categories");
  const again = v2.load();
  await settle();
  take("categories?").ok({ items: [{ cCode: "A", cDescFR: "A" }], total: 1, page: 1, size: 25 });
  await again;
  v2.render();
  assert.match(el("#view").innerHTML, /id="exportCsv" data-list="categories" disabled>/, "drawn disabled while the export runs");
  btn.disabled = true;
  exp.ok({ items: [{ cCode: "A" }], total: 1, page: 1, size: 500 });
  await running;
  assert.equal(btn.disabled, false, "enabled again once the export is over");
  v2.render();
  assert.match(el("#view").innerHTML, /id="exportCsv" data-list="categories" >/, "and drawn enabled");
});
