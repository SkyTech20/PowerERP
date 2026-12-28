// CRM > Contacts (decision 0046 §D3 and §D4): the list, its search, sort and pages, the links, the empty, error and
// loading states, the menu entry (static/js/screens/crm-contacts.js, routes.js, router.js).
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
let answer = () => ({ status: 200, data: {} });
globalThis.fetch = async (url) => {
  sent.push(String(url));
  const { status, data } = String(url).includes("help/toc") ? { status: 200, data: { screens: [] } } : await answer(new URL(String(url), "http://x/"));
  return { ok: status < 400, status, json: async () => data };
};
const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "crm.js", "admin.js"]) await load("resources/" + f);
const S = await load("state.js");
const routes = await load("routes.js");
const K = await load("screens/crm-contacts.js");
const { resolve } = await load("router.js");
const I = window.ERP_I18N;

const REP = { username: "vera", isAdmin: false, permissions: ["crm.contacts:view", "sales.customers:view"] };
const ANN = { cUid: "u1", cContact: "Ann <Roy>", cTitle: "Buyer", cPhone: "514 555-0101", cEmail: "ann@example.com", cCustomer: "C/1", cCustomerName: "Usinage <T>", lBilling: true };
const BOB = { cUid: "u2", cContact: "Bob", cTitle: "", cPhone: "ask Ann", cEmail: "a@b.ca?bcc=c@d.ca", cCustomer: "C2", cCustomerName: "", lBilling: false };
const page = (items, total = items.length) => ({ status: 200, data: { total, page: 1, size: 25, items } });
const contacts = (fn) => { answer = (u) => (u.pathname.endsWith("/crm/contacts") ? fn(u.searchParams) : { status: 200, data: [] }); };
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)); };
const rest = (ms) => new Promise((r) => setTimeout(r, ms));
async function open(t, route = "/crm/contacts", user = REP) {
  const p = openPage();
  sent.length = 0;
  Object.assign(K.contactFilters, { q: "", customer: "", sort: "cContact", page: 1 });
  S.setUser(user);
  location.hash = "#" + route;
  t.after(() => { S.nextNav(); p.restore(); });
  const v = resolve(route);
  await v.load(); v.render(); await settle();
  const $ = (s) => p.doc.querySelector(s);
  return { ...p, v, $, $$: (s) => p.doc.querySelectorAll(s), text: () => $("#view").textContent, click: async (s) => { $(s).focus(); fire($(s), "click"); await settle(); } };
}
const asked = () => new URL(sent.filter((u) => u.includes("/crm/contacts?")).at(-1), "http://x/").searchParams;

test("the texts of the contacts are in English and French", () => {
  const mine = (l) => Object.keys(I[l]).filter((k) => k.startsWith("crm.ct.")).sort();
  assert.ok(mine("en").length > 12);
  assert.deepEqual(mine("en"), mine("fr"));
  for (const k of ["menu.crm.contacts", ...K.COLUMNS.map(([, l]) => l)]) assert.ok(I.en[k] && I.fr[k], k);
});

test("a row: escaped, the phone and the e-mail as links only when they are plain, the customer opens its form", async (t) => {
  contacts(() => page([ANN, BOB]));
  const p = await open(t);
  assert.match(p.text(), /Ann <Roy>/);
  assert.equal(p.$("roy"), null);
  assert.deepEqual(p.$$(".crm-contacts a").map((a) => a.getAttribute("href")), ["#/sales/customers/C%2F1", "tel:5145550101", "mailto:ann@example.com", "#/sales/customers/C2"]);
  assert.match(p.text(), /ask Ann/);
  assert.match(p.text(), /a@b\.ca\?bcc=c@d\.ca/);
  assert.match(p.text(), /Billing/);
  assert.match(p.$("#ctCount").textContent, /2/);
  assert.ok(p.$$("td").every((td) => td.getAttribute("data-label")), "each cell has its column's name on a phone");
});

test("who may not open the customers has their name as a text", async (t) => {
  contacts(() => page([ANN]));
  const p = await open(t, "/crm/contacts", { ...REP, permissions: ["crm.contacts:view"] });
  assert.equal(p.$$(".crm-contacts a").some((a) => a.getAttribute("href").includes("customers")), false);
  assert.match(p.text(), /Usinage <T>/);
});

test("the sort is done by the server, both ways; the header says it and keeps the focus", async (t) => {
  contacts(() => page([ANN]));
  const p = await open(t);
  assert.equal(asked().get("sort"), "cContact");
  assert.equal(p.$("th[aria-sort]").getAttribute("aria-sort"), "ascending");
  await p.click("#ctSort_cCustomerName");
  assert.equal(asked().get("sort"), "cCustomerName");
  assert.equal(p.doc.activeElement.id, "ctSort_cCustomerName");
  await p.click("#ctSort_cCustomerName");
  assert.equal(asked().get("sort"), "-cCustomerName");
  assert.equal(p.$("th[aria-sort]").getAttribute("aria-sort"), "descending");
  assert.equal(K.nextSort("-cContact", "cContact"), "cContact");
});

test("a search starts at the first page and keeps the focus in its box; the pages", async (t) => {
  contacts((q) => page(q.get("q") ? [ANN] : [ANN, BOB], q.get("q") ? 1 : 60));
  const p = await open(t);
  await p.click('[data-page="2"]');
  assert.equal(asked().get("page"), "2");
  const box = p.$("#ctQ");
  box.focus(); box.value = " ann "; fire(box, "input");
  await rest(380); await settle();
  assert.equal(asked().get("q"), "ann");
  assert.equal(asked().get("page"), "1");
  assert.equal(p.doc.activeElement.id, "ctQ");
});

test("an answer that comes after a newer one is dropped", async (t) => {
  let slow = null;
  contacts((q) => (q.get("sort") === "cTitle" ? new Promise((r) => { slow = () => r(page([BOB])); }) : page([ANN])));
  const p = await open(t);
  fire(p.$("#ctSort_cTitle"), "click"); await settle();
  fire(p.$("#ctSort_cContact"), "click"); await settle();
  slow(); await settle();
  assert.match(p.text(), /Ann <Roy>/);
  assert.doesNotMatch(p.text(), /ask Ann/);
});

test("empty, nothing found, an error with a retry", async (t) => {
  let mode = "empty";
  contacts(() => (mode === "error" ? { status: 500, data: { error: "generic" } } : page(mode === "ok" ? [ANN] : [])));
  const p = await open(t);
  assert.match(p.text(), /No contact yet/);
  assert.ok(p.$('a[href="#/sales/customers"]'));
  K.contactFilters.q = "zz";
  await p.v.load(); p.v.render();
  assert.match(p.text(), /No contact matches/);
  mode = "error";
  await p.v.load(); p.v.render();
  assert.ok(p.$('.crm-error[role="alert"]') && p.$("#ctQ"));
  mode = "ok";
  await p.click("#crmRetry");
  assert.match(p.text(), /Ann <Roy>/);
});

test("the page left behind the last one goes to the last; ?customer= asks for one customer", async (t) => {
  contacts((q) => page(q.get("page") === "1" ? [ANN] : [], 1));
  const p = await open(t, "/crm/contacts?customer=C2");
  assert.equal(asked().get("customer"), "C2");
  assert.ok(p.$("#ctAll"));
  K.contactFilters.page = 4;
  await p.v.load(); p.v.render();
  assert.equal(K.contactFilters.page, 1);
  assert.match(p.text(), /Ann <Roy>/);
});

test("the menu entry is a screen: open with the role and the plan of the customers, refused without the role", () => {
  const item = routes.MENU.flatMap((m) => m.items || []).find((i) => i.k === K.CONTACTS);
  assert.equal(item.route, "/crm/contacts");
  assert.ok(!item.soon);
  const SAAS = { ...REP, tenancy: "saas", companies: [{ id: 1 }], company: { id: 1 }, branch: { id: 1 }, account: { status: "active" }, readOnly: {}, locked: {} };
  S.setUser({ ...SAAS, modules: ["master"] });
  assert.equal(routes.itemState(item), "open", "the Free plan has the contacts");
  S.setUser(REP);
  assert.equal(routes.canOpen("/crm/contacts"), true);
  assert.equal(routes.activeMenuRoute("/crm/contacts"), "/crm/contacts");
  S.setUser({ ...REP, permissions: ["crm.pipeline:view"] });
  assert.equal(routes.canOpen("/crm/contacts"), false);
});

test("0046 D3: a contact with a mobile only has a number; both are shown when there are two", () => {
  const only = K.contactsTableHtml([{ ...ANN, cPhone: "", cMobile: "438 555-0177" }]);
  assert.match(only, /href="tel:4385550177"/);
  const both = K.contactsTableHtml([{ ...ANN, cMobile: "438 555-0177" }]);
  assert.match(both, /tel:5145550101.*<br>.*tel:4385550177/);
});

test("while the list is read again it says so, and what is typed meanwhile stays in the search box", async (t) => {
  let hold = null;
  // any other search answers ANN alone: on a slow computer the search for "ann r" may already run at the checks below
  contacts((q) => (q.get("q") === "an" ? new Promise((r) => { hold = () => r(page([ANN])); }) : page(q.get("q") ? [ANN] : [ANN, BOB])));
  const p = await open(t);
  assert.equal(p.$("#ctList").hasAttribute("aria-busy"), false);
  const box = p.$("#ctQ");
  box.focus(); box.value = "an"; fire(box, "input");
  for (let i = 0; !hold && i < 100; i++) await rest(50); // the search starts after a pause in the typing
  assert.equal(p.$("#ctList").getAttribute("aria-busy"), "true");
  assert.match(p.$("#ctCount").textContent, /Loading/);
  assert.match(p.text(), /Bob/, "the rows stay meanwhile");
  box.value = "ann r"; fire(box, "input");
  hold(); await settle();
  assert.equal(p.$("#ctList").hasAttribute("aria-busy"), false);
  assert.doesNotMatch(p.text(), /Bob/);
  assert.equal(p.$("#ctQ").value, "ann r");
  assert.equal(p.doc.activeElement.id, "ctQ");
  for (let i = 0; asked().get("q") !== "ann r" && i < 100; i++) await rest(50);
  assert.equal(asked().get("q"), "ann r", "and is searched");
});
