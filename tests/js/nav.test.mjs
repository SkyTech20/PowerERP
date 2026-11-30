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
globalThis.localStorage = { getItem: () => "en", setItem() {} };

// ---- a stand-in for the page: one element per selector, all of them "on the page"
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", value: "", hidden: false, disabled: false, isConnected: true, dataset: {}, style: {},
    classList: { add() {}, remove() {}, toggle() {} }, firstElementChild: null,
    addEventListener() {}, focus() {}, setSelectionRange() {}, insertAdjacentHTML() {}, scrollIntoView() {},
    querySelector: (s) => el(s), querySelectorAll: () => [],
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {},
  body: fakeEl("body"), documentElement: {}, activeElement: null,
};
globalThis.location = { hash: "#/", href: "http://x/#/" };
globalThis.history = { replaceState() {} };

// ---- the server: each request waits until the test answers it (help pages are answered at once: none)
let calls = [];
globalThis.fetch = (url) => new Promise((resolve) => {
  const reply = (status, data) => resolve({ ok: status < 400, status, json: async () => data });
  if (String(url).includes("help/")) { reply(200, { screens: [] }); return; }
  calls.push({ url: String(url), ok: (data) => reply(200, data), fail: () => reply(500, { error: "boom" }) });
});
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
const take = (part) => {
  const i = calls.findIndex((c) => c.url.includes(part));
  assert.ok(i >= 0, `a request to ${part} (sent: ${calls.map((c) => c.url).join(", ")})`);
  return calls.splice(i, 1)[0];
};

const S = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
const { route } = await import(pathToFileURL(join(STATIC, "js", "router.js")).href);
const { bindLookup } = await import(pathToFileURL(join(STATIC, "js", "lookups.js")).href);
const { mergeEdits } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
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
