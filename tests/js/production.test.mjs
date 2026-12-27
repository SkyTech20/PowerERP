// Production: an answer that comes once its form has been left, or after a newer one, changes nothing and raises
// nothing (static/js/resources/production.js: operation time, setup matrix, recipe needs, the product's tab).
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
// each request waits until the test answers it
let waiting = [];
globalThis.fetch = (url) => new Promise((ok) => waiting.push({ url: String(url), send: (data, status = 200) => ok({ ok: status < 400, status, json: async () => data }) }));
const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js"]) await load("resources/" + f);
const { RES } = await load("registry.js");
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)); };
const thrown = [];
process.on("unhandledRejection", (e) => thrown.push(e));

const panel = (res, id) => [RES[res].panel, ...(RES[res].panels || [])].filter(Boolean).find((p) => String(p.html).includes(`id="${id}"`));
const time = (n) => ({ dSetupMin: n, dRunMin: n, dTotalMin: n, dLaborMin: n });
const grid = (n) => ({ families: ["F" + n], cells: [[{ cRule: "matrix", dSetupMin: n }]] });
const needs = (n) => ({ warnings: [], materials: [], operations: [], outputs: [], iBatches: n, dTotalMin: 0, dMaterialCost: 0, dOperationCost: 0, dTotalCost: 0, dUnitCost: 0, cUOM: "KG" });
const CASES = [
  { res: "operations", out: "opTime", box: "opQty", m: { cCode: "MIX", cRunFormat: "min_per_unit" }, path: "/time?", body: time },
  { res: "setupmatrices", out: "smGrid", box: "smDefault", m: { cScope: "resource", cScopeCode: "R1" }, path: "/grid?", body: grid },
  { res: "recipes", out: "rcExplode", box: "rcQty", m: { cProduct: "P", cRevision: "A", cUOM: "KG", dBaseQty: "1" }, path: "/explode?", body: needs },
];

function open(t, p, m) {
  const page = openPage();
  t.after(() => page.restore());
  waiting = []; thrown.length = 0;
  page.doc.querySelector("#view").innerHTML = p.html(m);
  p.bind(m);
  return (s) => page.doc.querySelector(s);
}

for (const c of CASES) {
  test(`${c.res}: an answer after the form is left raises nothing`, async (t) => {
    for (const status of [200, 500]) {
      const $ = open(t, panel(c.res, c.out), c.m);
      $("#view").innerHTML = "another screen";
      waiting.forEach((w) => w.send(status === 200 ? c.body(3) : { error: "x" }, status));
      await settle();
      assert.deepEqual(thrown, []);
      assert.equal($("#view").textContent, "another screen");
    }
  });
  test(`${c.res}: the answer of the last quantity stays, also when an older one comes after it`, async (t) => {
    const $ = open(t, panel(c.res, c.out), c.m);
    $("#" + c.box).value = "7"; fire($("#" + c.box), "input");
    const [older, last] = waiting.filter((w) => w.url.includes(c.path));
    last.send(c.body(7)); await settle();
    const shown = $("#" + c.out).textContent;
    assert.match(shown, /7/);
    older.send(c.body(3)); await settle();
    assert.equal($("#" + c.out).textContent, shown);
    assert.deepEqual(thrown, []);
  });
}

test("the Manufacturing tab of a product: left before the answer, with or without a sheet", async (t) => {
  for (const status of [200, 404]) {
    const $ = open(t, panel("products", "pmSummary"), { cCode: "BOTTLE" });
    $("#view").innerHTML = "another screen";
    waiting.forEach((w) => w.send({ cMakeBuy: "make", cTraceLevel: "none", error: "x" }, status));
    await settle();
    assert.deepEqual(thrown, []);
  }
});
