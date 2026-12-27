// The Personal data screen (Law 25): what the dialog says before anonymizing, and the places the person can still be
// read afterwards, for one person and for the retention rule. Run from the PowerERP folder:
// node --test tests/js/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(ROOT, "static");
globalThis.window = { addEventListener() {}, scrollTo() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.document = {
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null, addEventListener() {}, removeEventListener() {},
  documentElement: { classList: { contains: () => false } }, createElement: () => ({}),
};
globalThis.location = { hash: "#/", href: "http://x/#/" };
globalThis.history = { replaceState() {} };

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
const { anonymizeText, leftHtml } = await load("screens/privacy.js");
const I18N = globalThis.window.ERP_I18N;

test("nothing left: no message", () => {
  assert.equal(leftHtml([]), "");
  assert.equal(leftHtml(undefined), "");
});

test("the places left, with their number", () => {
  const html = leftHtml([{ table: "import_rows", count: 2 }, { table: "stock_movements", count: 1234 }]);
  assert.match(html, /id="pvLeft"/);
  assert.equal(html.match(/<li>/g).length, 2);
  assert.match(html, /<li>Import rows : 2<\/li><li>Stock movements : 1.?234<\/li>/);
  assert.ok(!html.includes("pv.left"), "a text is missing");
});

test("every place the server searches has its text, EN and FR", () => {
  const source = readFileSync(join(ROOT, "powererp", "modules", "privacy", "service.py"), "utf-8");
  const tables = source.match(/LEFT_TABLES = \(([^)]*)\)/)[1].match(/\w+/g);
  assert.ok(tables.length > 20);
  for (const lang of ["en", "fr"]) assert.deepEqual(tables.filter((x) => !I18N[lang]["pv.left." + x]), [], lang);
});

test("a place without its text cannot write HTML", () => {
  assert.ok(!leftHtml([{ table: "<img>", count: 1 }]).includes("<img>"));
});

test("the dialog names the person; of a prospect, also the lead", () => {
  const contact = anonymizeText({ kind: "contact", ref: "7", name: "Zoe Zed", where: "C1 Acme" });
  const lead = anonymizeText({ kind: "lead", ref: "12", name: "Zoe Zed", where: "#12 Deck" });
  assert.ok(contact.includes("Zoe Zed") && lead.includes("Zoe Zed") && lead.includes("#12 Deck"));
  assert.notEqual(contact, lead);
  assert.ok(anonymizeText({ kind: "lead", ref: "12", name: "", where: "#12" }).includes("12"), "no name: its number");
  for (const s of [contact, lead]) assert.ok(!/[{}]/.test(s), s);
});
