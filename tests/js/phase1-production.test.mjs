// Production, phase 1 (docs/decisions/0049): the shop floor asks before a report above the order, sends each report
// with one key, reverses a report, asks before completing without materials, and keeps the version of a draft it saved.
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

import { fire, openPage } from "./minidom.mjs";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, removeEventListener() {}, scrollTo() {}, dispatchEvent() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
// the requests, answered by the test: answer(url, body) -> [status, data], or an Error for a lost answer
let calls = [];
let answer = () => [200, {}];
globalThis.fetch = async (url, opts = {}) => {
  const c = { url: String(url), method: opts.method || "GET", headers: opts.headers || {}, body: opts.body ? JSON.parse(opts.body) : null };
  if (c.method === "GET") return { ok: true, status: 200, json: async () => [] };
  calls.push(c);
  const a = answer(c);
  if (a instanceof Error) throw a;
  return { ok: a[0] < 400, status: a[0], json: async () => a[1] };
};
const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js"]) await load("resources/" + f);
const { RES } = await load("registry.js");
const state = await load("state.js");
state.setUser({ username: "op", isAdmin: true, permissions: [] });
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)); };

const R = RES.prodorders;
const panels = [R.panel, ...R.panels];
const floor = panels.find((p) => String(p.html).includes("fl-guide"));
const lots = panels.find((p) => String(p.html).includes("prod.fl.lots.help"));
const actual = panels.find((p) => String(p.html).includes("prod.fl.actMat"));
const out = (iReport, dQty, more = {}) => ({ iReport, dQty, cUOM: "UN", cProduct: "BREAD", cKind: "main", cLot: "MO7", dDate: "2026-12-20", dUnitCost: "1", dValue: dQty, iMovement: 5, ...more });
const ORDER = { iNo: 7, cStatus: "in_progress", cProduct: "BREAD", cUOM: "UN", dQty: "100", dQtyDone: "90", dReleased: "2026-12-01T08:00", cWarehouse: "W1", materials: [], operations: [], coproducts: [], history: [], issues: [], outputs: [], iVersion: 3 };

function open(t, p, m) {
  const page = openPage();
  t.after(() => page.restore());
  calls = [];
  const seen = { reloaded: null, errors: [] };
  const ctx = { path: "production-orders/7", live: () => true, reload: (r) => { seen.reloaded = r; return true; }, error: (e) => seen.errors.push(e.code), action() {} };
  page.doc.querySelector("#view").innerHTML = p.html(m);
  p.bind(m, ctx);
  return { $: (s) => page.doc.querySelector(s), page, seen };
}
const dialog = async (page, button) => { await settle(); const b = page.doc.querySelector(button); assert.ok(b, "the dialog is open"); return b; };

test("a report above what is left is confirmed, then sent again as confirmed", async (t) => {
  const { $, page, seen } = open(t, floor, ORDER);
  answer = (c) => (c.body.lConfirmOver ? [200, { ...ORDER, dQtyDone: "105" }] : [409, { error: "over_production", field: "dQty", detail: "10" }]);
  $("#flQty").value = "15";
  fire($("#flReport"), "click");
  await dialog(page, "[data-dlg-ok]");
  assert.match(page.doc.querySelector(".app-dialog").textContent, /15 UN.*10 UN/);
  fire(page.doc.querySelector(".app-dialog"), "submit");
  await settle();
  assert.deepEqual(calls.map((c) => [c.body.dQty, c.body.lConfirmOver]), [["15", undefined], ["15", true]]);
  assert.equal(seen.reloaded.dQtyDone, "105");
});

test("a report above what is left and not confirmed sends nothing more", async (t) => {
  const { $, page, seen } = open(t, floor, ORDER);
  answer = () => [409, { error: "over_production", field: "dQty", detail: "10" }];
  $("#flQty").value = "15";
  fire($("#flReport"), "click");
  fire(await dialog(page, "button[data-dlg-cancel]"), "click");
  await settle();
  assert.equal(calls.length, 1);
  assert.equal(seen.reloaded, null);
  assert.equal($("#flReport").disabled, false);
});

test("the warnings of a report are said in words: materials not issued, the expiry date of the lot", async (t) => {
  const { $, page } = open(t, floor, ORDER);
  answer = () => [200, { ...ORDER, warnings: [{ code: "material_not_issued", cComponent: "FLOUR" },
    { code: "lot_expiry_kept", cProduct: "BREAD", cLot: "MO7", detail: "2027-01-01" }] }];
  $("#flQty").value = "5";
  fire($("#flReport"), "click");
  await settle();
  const said = page.doc.querySelector("#toasts").textContent;
  assert.match(said, /not issued.*\(FLOUR\)/);
  assert.match(said, /Lot MO7 of BREAD.*2027-01-01/);
});

test("the stock card names a production report reversed", async () => {
  const { moveKind } = await load("screens/stockcard.js");
  assert.equal(moveKind({ cType: "ADJ", cDocType: "PROD", dQtyIn: "", dQtyOut: "5" }), "Production report reversed");
  assert.equal(moveKind({ cType: "ADJ", cDocType: "PROD", dQtyIn: "5", dQtyOut: "" }), "Returned from a production order");
});

test("a report sent again after a lost answer has the same key, the next one a new key", async (t) => {
  const { $ } = open(t, floor, ORDER);
  const click = async () => { fire($("#flReport"), "click"); await settle(); };
  $("#flQty").value = "5";
  answer = () => new Error("network");
  await click();
  answer = () => [200, ORDER];
  await click();
  $("#flReport").disabled = false;
  await click();
  const keys = calls.map((c) => c.headers["Idempotency-Key"]);
  assert.ok(keys[0] && keys[0] === keys[1] && keys[2] !== keys[1], keys.join());
});

test("a report is reversed from the lots made, once confirmed; not one already reversed, nor a cost adjustment", async (t) => {
  const m = { ...ORDER, outputs: [out(1, "40"), out(2, "50"), out(1, "-40"), out(0, "0", { dValue: "12.00", cLot: "", dUnitCost: "" })] };
  const { $, page, seen } = open(t, lots, m);
  const buttons = page.doc.querySelectorAll("[data-undo]");
  assert.deepEqual([...buttons].map((b) => b.dataset.undo), ["2"]);
  assert.match($("#view").textContent, /Reversed/);
  assert.match($("#view").textContent, /Cost adjustment/);
  answer = () => [200, { ...m, dQtyDone: "0" }];
  fire(buttons[0], "click");
  await dialog(page, "[data-dlg-ok]");
  assert.equal(calls.length, 0);
  fire(page.doc.querySelector(".app-dialog"), "submit");
  await settle();
  assert.match(calls[0].url, /api\/v1\/production-orders\/7\/report\/reverse$/);
  assert.deepEqual(calls[0].body, { iReport: 2 });
  assert.equal(seen.reloaded.dQtyDone, "0");
});

test("an order that left the shop floor has no Reverse button", (t) => {
  const { page } = open(t, lots, { ...ORDER, cStatus: "completed", outputs: [out(1, "40")] });
  assert.equal(page.doc.querySelectorAll("[data-undo]").length, 0);
});

const action = (id) => R.actions.find((a) => a.id === id);

test("completing without a material asks, naming it", async (t) => {
  for (const yes of [true, false]) {
    const { page } = open(t, lots, ORDER);
    answer = (c) => (c.body.lConfirm ? [200, { ...ORDER, cStatus: "completed" }] : [409, { error: "materials_never_issued", detail: "FLOUR" }]);
    const run = action("complete").run(ORDER, { path: "production-orders/7" }).then((r) => r.cStatus, (e) => e.code);
    await dialog(page, "[data-dlg-ok]");
    assert.match(page.doc.querySelector(".app-dialog").textContent, /FLOUR/);
    if (yes) fire(page.doc.querySelector(".app-dialog"), "submit"); else fire(page.doc.querySelector("button[data-dlg-cancel]"), "click");
    assert.equal(await run, yes ? "completed" : "materials_never_issued");
    assert.equal(calls.length, yes ? 2 : 1);
  }
});

test("a draft saved by an action refused afterwards keeps its new version: the next try is not stale", async () => {
  const m = { ...ORDER, cStatus: "draft" };
  calls = [];
  answer = (c) => (c.method === "PUT" ? [200, { ...m, iVersion: c.body.iVersion + 1 }] : [422, { error: "no_approved_recipe" }]);
  for (let i = 0; i < 2; i++) await assert.rejects(action("release").run(m, { path: "production-orders/7" }));
  assert.deepEqual(calls.filter((c) => c.method === "PUT").map((c) => c.body.iVersion), [3, 4]);
});

test("the cost not in the stock and the work in progress are shown apart from the estimate", () => {
  const html = actual.html({ ...ORDER, outputs: [out(1, "50")], dActCost: "1000", dEstVariance: "20", dVariance: "300", dWip: "200" });
  for (const text of ["Work in progress", "Cost not in the stock", "300", "200"]) assert.ok(html.includes(text), text);
});

test("a reversed report reads Annulée in French", () => {
  assert.equal(window.ERP_I18N.fr["prod.fl.reversed"], "Annulée");
});
