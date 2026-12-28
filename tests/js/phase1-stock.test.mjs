// Phase 1 of the improvement plan, stock (docs/decisions/0048): the stock value variances on the Purchase price
// variance screen, the warning of the expiry date of a lot before saving a movement, the texts in EN and FR.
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
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
const sent = [];
let answer = () => ({});
globalThis.fetch = async (url) => {
  sent.push(String(url));
  const data = String(url).includes("help/toc") ? { screens: [] } : answer(new URL(String(url), "http://x/"));
  return { ok: true, status: 200, json: async () => data };
};
const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "crm.js", "admin.js"]) await load("resources/" + f);
const S = await load("state.js");
await load("routes.js");
const V = await load("screens/ppv.js");
const { movementWarnings, postCount } = await load("resources/inventory.js");
const { t } = await load("core.js");
const I = window.ERP_I18N;

const BUYER = { username: "ann", isAdmin: false, permissions: ["ap.ppv:view", "inv.items:view", "inv.movements:view"] };
const ROW = {
  dDate: "2026-12-01", cKind: "standard_price", cProduct: "P<1>", cDocType: "REC", cDocNo: "990", iMovement: "12", dQty: "100",
  dUnitCost: "8.00", dStockUnitCost: "5.00", dMovementValue: "800.00", dStockChange: "500.00", dVariance: "300.00",
};
const CHANGE = { ...ROW, cKind: "standard_change", cProduct: "P2", cDocType: "", cDocNo: "", iMovement: "", dMovementValue: "0.00", dVariance: "-100.00" };
const PPV = { items: [], total: 0, dTotalDiff: "0.00", dTotalStockAmount: "0.00", dTotalAmount: "0.00" };
const report = (items) => ({ items, total: items.length, dTotalMovementValue: "800.00", dTotalStockChange: "1100.00", dTotalVariance: "200.00" });
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)); };

async function open(ctx, items) {
  const p = openPage();
  sent.length = 0;
  answer = (u) => (u.pathname.endsWith("/value-variances") ? report(items) : u.pathname.endsWith("/price-variances") ? PPV : []);
  S.setUser(BUYER);
  ctx.after(() => { S.nextNav(); p.restore(); });
  const v = V.ppvView();
  await v.load(); v.render(); await settle();
  return { ...p, $: (s) => p.doc.querySelector(s), $$: (s) => p.doc.querySelectorAll(s) };
}
const asked = () => new URL(sent.filter((u) => u.includes("value-variances?")).at(-1), "http://x/").searchParams;

test("the stock value variances are a second table with their totals", async (ctx) => {
  const p = await open(ctx, [ROW, CHANGE]);
  const text = p.$("#svv").textContent;
  for (const s of ["P<1>", t("svv.kind.standard_price"), t("svv.kind.standard_change"), "990", "300.00", "200.00"]) assert.ok(text.includes(s), s);
  assert.equal(p.$("#svv").querySelectorAll("tbody tr").length >= 2, true);
  const links = p.$("#svv").querySelectorAll("a").map((a) => a.getAttribute("href"));
  assert.ok(links.includes("#/inv/items/P%3C1%3E") && links.includes("#/inv/movements/12"));
  assert.equal(links.filter((h) => h.startsWith("#/inv/movements/")).length, 1); // a change has no movement to open
  assert.ok(links.some((h) => h.startsWith("api/v1/inventory/value-variances/export?") && h.includes("lang=en")));
});

test("the unit costs have a decimal comma in French", async (ctx) => {
  const { setLangValue } = await load("core.js");
  ctx.after(() => setLangValue("en"));
  setLangValue("fr");
  const text = (await open(ctx, [ROW])).$("#svv").textContent;
  assert.ok(text.includes("8,00") && text.includes("5,00") && !text.includes("8.00"), text);
});

test("the reason filters the second table only, on the period of the screen", async (ctx) => {
  const p = await open(ctx, []);
  assert.ok(p.$("#svv").textContent.includes(t("svv.none")));
  assert.ok(asked().get("from") && asked().get("to") && !asked().has("kind"));
  p.$("#svvKind").value = "negative_stock";
  fire(p.$("#svvKind"), "change");
  await settle();
  assert.equal(asked().get("kind"), "negative_stock");
  assert.ok(sent.filter((u) => u.includes("price-variances?")).every((u) => !u.includes("kind=")));
  assert.equal(V.svvQuery({ from: "a", to: "", supplier: "S1", kind: "" }), "from=a"); // a movement has no supplier
});

test("the form says which expiry date the lot keeps, before saving", async () => {
  const m = { cType: "IN", cProduct: "P", cWarehouse: "W", cLocation: "A", cLot: "L1", dExpiry: "2027-01-06" };
  answer = () => ({ ok: true, warnings: [{ code: "lot_expiry_kept", detail: "2026-12-01" }] });
  sent.length = 0;
  assert.deepEqual(await movementWarnings(m), { dExpiry: t("mv.warn.lot_expiry_kept", { d: "2026-12-01", n: "2027-01-06" }) });
  assert.ok(sent[0].endsWith("&lot=L1&expiry=2027-01-06"));
  // a warehouse without locations: asked for the date alone
  assert.ok("dExpiry" in (await movementWarnings({ ...m, cLocation: "" })));
  // stock that goes out or is transferred brings no date
  sent.length = 0;
  await movementWarnings({ ...m, cType: "TRF", cWhTo: "W", cLocTo: "B" });
  assert.ok(!sent[0].includes("expiry"));
});

test("a count whose sheet changed: the lines are shown, posted only when confirmed", async (ctx) => {
  const p = openPage();
  ctx.after(() => p.restore());
  const before = globalThis.fetch;
  ctx.after(() => { globalThis.fetch = before; });
  const line = { iLine: 1, cProduct: "P1", cLocation: "A-1", cLot: "", cSerial: "", dQtyExpected: "100", dQtyNow: "70" };
  const bodies = [];
  globalThis.fetch = async (_url, o) => {
    const body = o.body ? JSON.parse(o.body) : {};
    bodies.push(body);
    return body.lConfirm ? { ok: true, status: 200, json: async () => ({ cStatus: "Posted" }) }
      : { ok: false, status: 409, json: async () => ({ error: "count_changed", field: "lines", detail: [line] }) };
  };
  const asked = [];
  const answer = (v) => async (o) => { asked.push(o); return v; };
  assert.equal(await postCount("stock-counts/1", answer(false)), null);
  assert.deepEqual(bodies, [{}]); // not confirmed: nothing sent again
  assert.ok(asked[0].text.includes(t("cnt.changedLine", { p: "P1 / A-1", a: "100", b: "70" })));
  assert.deepEqual(await postCount("stock-counts/1", answer(true)), { cStatus: "Posted" });
  assert.deepEqual(bodies.slice(1), [{}, { lConfirm: true }]);
  globalThis.fetch = async () => ({ ok: false, status: 422, json: async () => ({ error: "before_count", field: "dDate" }) });
  await assert.rejects(postCount("stock-counts/1", answer(true)), (e) => e.code === "before_count");
});

test("the texts are in English and French", () => {
  const keys = [
    ...V.VARIANCE_KINDS.map((k) => "svv.kind." + k), "svv.title", "svv.subtitle", "svv.note", "err.unit_in_use", "err.stock_without_lot",
    "err.stock_without_serial", "mv.warn.lot_expiry_kept", "mv.warn.lot_expiry_earlier",
    "err.count_changed", "cnt.changedTitle", "cnt.changedText", "cnt.changedLine", "cnt.changedOk", "cnt.changedNot",
  ];
  for (const k of keys) assert.ok(I.en[k] && I.fr[k] && I.en[k] !== I.fr[k], k);
});
