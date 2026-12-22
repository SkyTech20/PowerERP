// The menu built from the company's capabilities (decision 0040 §7, task T4): a screen outside the plan is drawn
// locked ("Upgrade needed", a link to My plan on its feature), a feature not released never usable, read / export
// mode read only, the 0038 plans still opening their modules; a single-tenant server is unchanged (no capabilities).
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, scrollTo() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
const store = new Map();
globalThis.sessionStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", value: "", hidden: false, disabled: false, isConnected: true, dataset: {}, style: {}, className: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, firstElementChild: null,
    on: {}, addEventListener(type, fn) { this.on[type] = fn; }, setAttribute() {}, focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {},
    querySelector: (s) => el(s), querySelectorAll: () => [], contains: () => true,
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {}, removeEventListener() {},
  body: fakeEl("body"), documentElement: { classList: { contains: () => false } }, activeElement: null, createElement: () => ({ remove() {} }),
};
globalThis.location = { hash: "#/", href: "http://x/#/" };
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
const sent = [];
let answer = () => ({ status: 200, data: {} });
globalThis.fetch = async (url, opts) => {
  sent.push({ url: String(url), headers: (opts && opts.headers) || {} });
  const { status, data } = answer(String(url));
  return { ok: status < 400, status, json: async () => data };
};

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "admin.js"]) await load("resources/" + f);
const core = await load("core.js");
const S = await load("state.js");
const routes = await load("routes.js");
const { RES } = await load("registry.js");
const ctx = await load("context.js");
const plan = await load("screens/plan.js");
const admin = await load("resources/admin.js");
const { mailBody } = await load("screens/mail.js");
const { resolve } = await load("router.js");
const menu = await load("menu.js");

const item = (k) => routes.MENU.flatMap((m) => m.items || []).find((i) => typeof i === "object" && i.k === k);
const SAAS = {
  username: "ana", name: "Ana", role: "ADMIN", isAdmin: true, permissions: [],
  account: { id: 12, name: "Érablière Nord", status: "active" },
  company: { id: 31, code: "MAIN", name: "Érablière Nord inc." },
  branch: { id: 44, code: "MTL", name: "Montréal" },
  companies: [{ id: 31, code: "MAIN", name: "Érablière Nord inc.", branches: [{ id: 44, code: "MTL", name: "Montréal" }] }],
  modules: [], readOnly: {}, locked: {},
  limits: {}, allCompanies: true, platform: false, tenancy: "saas",
};
// a Free company (QA-41): Sales only, purchasing needs Business, production Industry
const FREE = {
  company: { id: 31, name: "Érablière Nord inc." },
  subscription: { plan: "FREE", kind: "tier", status: "active", interval: null, trialAvailable: true, readOnlyReason: null },
  features: { "sales.invoices": "write", "sales.orders": "upgrade", "module.13": "upgrade", "module.37": "unavailable" },
  upgrade: { "sales.orders": ["TEAM"], "module.13": ["BUSINESS"], "module.29": ["INDUSTRY"] },
  screens: {
    "sales.invoices": "write", "sales.customers": "write", "inv.items": "write", "pur.po": "upgrade", "prod.orders": "upgrade",
    "qa.lots": "unavailable", "admin.companies": "write", "inv.count": "read",
  },
  screenFeatures: {
    "sales.invoices": "sales.invoices", "sales.customers": "sales.contacts", "inv.items": "sales.catalog", "pur.po": "module.13",
    "prod.orders": "module.29", "qa.lots": "module.30", "admin.companies": "module.01", "inv.count": "module.14",
  },
  plans: { FREE: "Gratuit", TEAM: "Équipe", BUSINESS: "Opérations", INDUSTRY: "Industrie" },
  limits: {}, usage: {},
};

test("a Free company: Sales open, the rest locked with a link to My plan on its feature, never 'no plan'", () => {
  S.setUser({ ...SAAS, capabilities: FREE });
  assert.equal(S.noPlan(), false); // the 0038 modules are empty, but the company is on Free
  assert.equal(routes.itemState(item("sales.invoices")), "open");
  assert.equal(routes.itemState(item("sales.customers")), "open");
  assert.equal(routes.itemState(item("inv.items")), "open");
  assert.equal(routes.itemState(item("admin.companies")), "open");
  assert.equal(routes.itemState(item("admin.users")), "open"); // the account area
  assert.equal(routes.itemState(item("pur.po")), "locked");
  assert.equal(routes.itemState(item("prod.orders")), "locked");
  assert.equal(routes.lockTarget(item("pur.po")), "module.13");
  assert.equal(routes.planRoute(routes.lockTarget(item("pur.po"))), "/account/plan?feature=module.13");
  assert.equal(routes.planRoute("crm"), "/account/plan?module=crm"); // a 0038 module
  assert.equal(routes.lockedModuleOf("/po/500301"), "module.13");
  assert.equal(routes.lockedModuleOf("/sales/invoices"), null);
  assert.deepEqual(S.upgradePlansOf("pur.po"), [{ code: "BUSINESS", name: "Opérations" }]);
  assert.equal(menu.lockedTextOf(item("pur.po")), core.t("plan.upgradeNeeded", { plans: "Opérations" }));
  assert.equal(S.can("sales.invoices", "post"), true);
  assert.equal(S.can("pur.po", "view"), false);
  assert.equal(routes.canOn(RES.po, "view"), false);
});

test("a feature not released is never usable; read / export mode is read only", () => {
  S.setUser({ ...SAAS, capabilities: FREE });
  assert.equal(routes.itemState(item("qa.lots")), "placeholder");
  assert.equal(routes.usable(item("qa.lots")), false);
  assert.equal(routes.lockedModuleOf("/qa/lots"), null); // not sent to My plan either
  assert.equal(S.can("qa.lots", "view"), false);
  assert.equal(routes.itemState(item("inv.count")), "read");
  assert.equal(S.can("inv.count", "view"), true);
  assert.equal(S.can("inv.count", "edit"), false);
  S.setUser({ ...SAAS, account: { ...SAAS.account, status: "suspended" }, capabilities: FREE });
  assert.equal(routes.itemState(item("sales.invoices")), "read"); // a suspended account: read only
  assert.equal(S.can("sales.invoices", "create"), false);
});

test("the sidebar draws a locked entry as a link to My plan with the plan that opens it", () => {
  S.setUser({ ...SAAS, capabilities: FREE });
  menu.renderSidebar();
  const html = el("#sidebar").innerHTML;
  assert.match(html, /class="nav-link locked" href="#\/account\/plan\?feature=module\.13"/);
  assert.match(html, new RegExp(core.t("plan.upgradeNeeded", { plans: "Opérations" })));
  assert.doesNotMatch(html, /href="#\/qa\/lots"/); // unreleased: never a link
});

test("without capabilities (single-tenant, or a server before decision 0040) the 0038 rules stay", () => {
  S.setUser({ ...SAAS, modules: ["master", "inv"], readOnly: {}, locked: { pur: [{ code: "BUY", name: "Achats" }] } });
  assert.equal(routes.itemState(item("inv.items")), "open");
  assert.equal(routes.itemState(item("pur.po")), "locked");
  assert.equal(routes.lockTarget(item("pur.po")), "pur");
  assert.equal(menu.lockedTextOf(item("pur.po")), core.t("plan.availableIn", { plans: "Achats" }));
  S.setUser({ username: "ana", name: "Ana", role: "ADMIN", isAdmin: true, permissions: [] });
  assert.equal(routes.itemState(item("pur.po")), "open");
  assert.equal(routes.itemState(item("qa.lots")), "open");
});

test("errors of the plans: the plans of an upgrade, used / allowed of a quota, the reason of a read-only mode", () => {
  assert.equal(core.detailText("upgrade_required", { plans: ["TEAM"] }), "TEAM");
  assert.equal(core.detailText("quota_exhausted", { meter: "quotes", limit: 10, used: 10, resetsAt: null }), "10 / 10");
  assert.equal(core.detailText("module_read_only", { reason: "trial_expired" }), core.t("plan.reason.trial_expired"));
  for (const l of ["en", "fr"]) {
    for (const k of ["err.upgrade_required", "err.feature_unavailable", "err.quota_exhausted", "plan.upgradeNeeded", "plan.reason.payment_failed"]) {
      assert.ok(k in window.ERP_I18N[l], `${l} ${k}`);
    }
  }
});
