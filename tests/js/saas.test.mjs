// Online service (decision 0038) in the screens: the company / branch of the tab sent with every call, the plans
// in the menu (locked, read only), canOn on a read-only module, My plan, the users of a company, and a server
// without any of it (single-tenant) that keeps the app as before. Run from the PowerERP folder: node --test tests/js/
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

const item = (k) => routes.MENU.flatMap((m) => m.items || []).find((i) => typeof i === "object" && i.k === k);
const SINGLE = { username: "ana", name: "Ana", role: "ADMIN", isAdmin: true, permissions: [] };
const SAAS = {
  ...SINGLE,
  account: { id: 12, name: "Érablière Nord", status: "active" },
  company: { id: 31, code: "MAIN", name: "Érablière Nord inc." },
  branch: { id: 44, code: "MTL", name: "Montréal" },
  companies: [
    { id: 31, code: "MAIN", name: "Érablière Nord inc.", branches: [{ id: 44, code: "MTL", name: "Montréal" }, { id: 45, code: "QC", name: "Québec" }] },
    { id: 32, code: "HOLD", name: "Gestion Nord", branches: [{ id: 46, code: "MAIN", name: "Siège" }] },
  ],
  modules: ["master", "inv", "pur"],
  readOnly: { prod: { until: "2027-12-01" } },
  locked: { ap: [{ code: "AP", name: "Payables" }] },
  limits: { max_branches: { limit: 3, used: 3 }, max_users: { limit: null, used: 4 } },
  allCompanies: true, platform: false, tenancy: "saas",
};

test("single-tenant server (no account / modules in me): the menu, the rights and the calls are as before", async () => {
  S.setUser({ ...SINGLE });
  ctx.syncContext();
  assert.equal(core.apiContext, null);
  assert.equal(routes.itemState(item("admin.companies")), "placeholder"); // as before: a module still to come
  assert.equal(routes.itemState(item("admin.branches")), "hidden");
  assert.equal(routes.itemState(item("admin.mail")), "hidden");
  assert.equal(routes.itemState(item("admin.backups")), "open");
  assert.equal(routes.itemState(item("platform.plans")), "hidden");
  assert.equal(routes.topShown(routes.MENU.find((m) => m.k === "account.plan")), false);
  assert.equal(routes.canOn(RES.recipes, "edit"), true);
  assert.equal(routes.lockedModuleOf("/invoices"), null);
  sent.length = 0;
  await core.api("summary");
  assert.equal(sent[0].headers["X-Company"], undefined);
  assert.equal(sent[0].headers["X-Branch"], undefined);
  assert.equal(S.can("prod.recipes", "create"), true);
});

test("the company and branch of the tab go with every call, from me; logout / none: no header", async () => {
  S.setUser({ ...SAAS });
  ctx.syncContext();
  assert.deepEqual(core.apiContext, { companyId: 31, branchId: 44 });
  assert.equal(JSON.parse(store.get("erp.context")).branchId, 44); // the tab keeps it
  sent.length = 0;
  await core.api("inv/items?page=1");
  await core.api("po", { method: "POST", body: {} });
  for (const s of sent) {
    assert.equal(s.headers["X-Company"], "31");
    assert.equal(s.headers["X-Branch"], "44");
    assert.equal(s.headers["X-Requested-With"], "PowerERP");
  }
  core.setApiContext(null);
  sent.length = 0;
  await core.api("auth/me");
  assert.equal(sent[0].headers["X-Company"], undefined);
  ctx.syncContext();
});

test("a refused context (403 context_forbidden) is forgotten and reported; nothing is retried", async () => {
  S.setUser({ ...SAAS });
  ctx.syncContext();
  let lost = 0;
  core.setContextLostHandler(() => { lost += 1; });
  answer = () => ({ status: 403, data: { error: "context_forbidden" } });
  sent.length = 0;
  await assert.rejects(core.api("po", { method: "POST", body: {} }), (e) => e.code === "context_forbidden");
  assert.equal(sent.length, 1);
  assert.equal(core.apiContext, null);
  assert.equal(store.has("erp.context"), false);
  assert.equal(lost, 1);
  answer = () => ({ status: 200, data: {} });
});

test("errors: a limit of the plans is shown as used / limit; the policy gate calls its handler", async () => {
  assert.equal(core.detailText("limit_reached", { limit: 3, used: 3 }), "3 / 3");
  assert.equal(core.detailText("module_requires", { module: "ap", requires: "pur" }), "ap → pur");
  assert.equal(core.detailText("x", "12"), "12");
  answer = () => ({ status: 409, data: { error: "limit_reached", field: "max_branches", detail: { limit: 1, used: 1 } } });
  await assert.rejects(core.api("branches", { method: "POST", body: {} }), (e) => e.detail === core.t("plan.limit.max_branches") + ": 1 / 1" && e.info.limit === 1 && e.field === "max_branches");
  let got = null;
  core.setPolicyRequiredHandler((d) => { got = d; });
  answer = () => ({ status: 403, data: { error: "policy_acceptance_required", detail: [{ policy: "terms", version: 3 }] } });
  await assert.rejects(core.api("po"));
  assert.deepEqual(got, [{ policy: "terms", version: 3 }]);
  core.setPolicyRequiredHandler(() => {});
  answer = () => ({ status: 200, data: {} });
});

test("menu: open, read only (plan ended) and locked (Available in plan X) entries; new entries of the online service", () => {
  S.setUser({ ...SAAS });
  assert.equal(routes.itemState(item("inv.items")), "open"); // master
  assert.equal(routes.itemState(item("pur.po")), "open");
  assert.equal(routes.itemState(item("prod.recipes")), "read");
  assert.equal(routes.itemState(item("ap.invoices")), "locked");
  assert.equal(routes.itemState(item("ap.suppliers")), "open"); // master data, not AP
  assert.equal(routes.itemState(item("admin.users")), "open"); // the account area: no plan needed
  assert.equal(routes.itemState(item("admin.companies")), "open");
  assert.equal(routes.itemState(item("admin.branches")), "open");
  assert.equal(routes.itemState(item("admin.backups")), "hidden"); // platform-wide in SaaS
  assert.equal(routes.itemState(item("platform.plans")), "hidden");
  assert.equal(routes.topShown(routes.MENU.find((m) => m.k === "account.plan")), true);
  assert.equal(routes.usable(item("prod.recipes")), true);
  assert.equal(routes.usable(item("ap.invoices")), false);
  assert.equal(routes.lockedModuleOf("/invoices/INV-1"), "ap");
  assert.equal(routes.lockedModuleOf("/inv/items"), null);
  assert.equal(routes.planRoute("ap"), "/account/plan?module=ap");
  assert.deepEqual(S.plansFor("ap"), [{ code: "AP", name: "Payables" }]);
  S.setUser({ ...SAAS, platform: true });
  // the backups are the platform's in SaaS (decision 0044): the operator opens them under Platform, never under Administration
  assert.equal(routes.itemState(item("platform.backups")), "open");
  assert.equal(routes.itemState(item("admin.backups")), "hidden");
  assert.equal(routes.itemState(item("platform.plans")), "open");
});

test("menu: a `soon` entry (permissions on the server, page not built) is a disabled placeholder, never opened", () => {
  // the CRM screens were the last ones (decision 0039 T7-T9): a stand-in checks the rule
  const soon = [...routes.MENU.flatMap((m) => m.items || []).filter((i) => typeof i === "object" && i.soon), { k: "crm.pipeline", route: "/x/soon", soon: true }];
  assert.deepEqual(soon.map((i) => i.k), ["crm.pipeline"]);
  for (const modules of [["crm"], []]) {
    S.setUser({ ...SAAS, modules, readOnly: {}, locked: {} });
    for (const i of soon) {
      assert.equal(routes.itemState(i), "placeholder", i.k);
      assert.equal(routes.usable(i), false, i.k);
      assert.equal(routes.lockedModuleOf(i.route), null, i.k); // not sent to My plan either
    }
  }
  for (const i of soon) for (const l of ["en", "fr"]) assert.ok(`menu.${i.k}` in window.ERP_I18N[l], `${l} menu.${i.k}`);
});

test("canOn / can: on a read-only module only view; a locked one nothing; a role still needs its permission", () => {
  S.setUser({ ...SAAS });
  assert.equal(routes.canOn(RES.recipes, "view"), true);
  for (const a of ["create", "edit", "delete", "approve", "print"]) assert.equal(routes.canOn(RES.recipes, a), false, a);
  assert.equal(S.can("prod.recipes", "view"), true);
  assert.equal(S.can("prod.recipes", "edit"), false);
  assert.equal(routes.canOn(RES.po, "create"), true);
  assert.equal(S.can("ap.invoices"), false);
  S.setUser({ ...SAAS, isAdmin: false, permissions: ["pur.po:view"] });
  assert.equal(routes.canOn(RES.po, "view"), true);
  assert.equal(routes.canOn(RES.po, "create"), false); // the role
  assert.equal(routes.itemState(item("inv.items")), "denied");
});

test("a suspended account reads its modules, writes nothing; no plan at all leaves only the account area", () => {
  S.setUser({ ...SAAS, account: { ...SAAS.account, status: "suspended" } });
  assert.equal(routes.itemState(item("inv.items")), "read");
  assert.equal(routes.canOn(RES.po, "create"), false);
  assert.equal(ctx.bannerOf().text, core.t("ctx.account.suspended"));
  S.setUser({ ...SAAS, modules: [], readOnly: {}, locked: {} });
  assert.equal(S.noPlan(), true);
  assert.equal(routes.itemState(item("inv.items")), "hidden");
  assert.equal(routes.itemState(item("admin.users")), "open");
  assert.equal(routes.topShown(routes.MENU.find((m) => m.k === "dashboard")), false);
  assert.ok(ctx.bannerOf());
});

test("the switcher offers only the user's companies and branches; its label", () => {
  S.setUser({ ...SAAS, allCompanies: false, companies: [SAAS.companies[0]] });
  assert.equal(ctx.hasChoice(), true); // two branches
  assert.equal(ctx.contextLabel(), "Montréal");
  assert.deepEqual(ctx.branchesOf(31).map((b) => b.id), [44, 45]);
  assert.deepEqual(ctx.branchesOf(32), []); // not the user's
  S.setUser({ ...SAAS });
  assert.equal(ctx.contextLabel(), "Érablière Nord inc. · Montréal");
  S.setUser({ ...SAAS, companies: [{ ...SAAS.companies[0], branches: [SAAS.companies[0].branches[0]] }] });
  assert.equal(ctx.hasChoice(), false);
});

test("router: My plan opens on a module, and is the home page without a plan", () => {
  S.setUser({ ...SAAS });
  assert.equal(typeof resolve("/account/plan?module=ap").load, "function");
  S.setUser({ ...SAAS, modules: [], readOnly: {} });
  assert.ok(resolve("/")); // My plan as the home page (no dashboard)
});

test("My plan: prices, limits, the plans that open the module asked first", () => {
  assert.equal(plan.intervalText({ unit: "month", count: 1 }), "per month");
  assert.equal(plan.intervalText({ unit: "month", count: 3 }), "every 3 months");
  assert.equal(plan.limitText({ limit: 3, used: 2 }), "2 / 3");
  assert.equal(plan.limitText({ limit: null, used: 4 }), "4 / unlimited");
  const av = [{ code: "A", modules: ["master", "inv"] }, { code: "CRM", modules: ["master", "crm"] }];
  assert.deepEqual(plan.sortForModule(av, "crm").map((p) => p.code), ["CRM", "A"]);
  assert.deepEqual([...plan.subscribedCodes([{ planCode: "A", status: "active" }, { planCode: "B", status: "expired" }])], ["A"]);
  assert.match(plan.priceText({ label: "Mensuel", amount: "99.00", currency: "CAD", interval: { unit: "month", count: 1 } }), /^Mensuel — /);
  for (const k of plan.MODULES) assert.notEqual(core.t("mod." + k), "mod." + k, k);
});

test("users: the companies and branches of a sub-user", () => {
  S.setUser({ ...SAAS });
  const m = { allCompanies: false, companies: [] };
  admin.setCompany(m, "31", true);
  admin.setBranch(m, "31", "45", true);
  admin.setCompany(m, 32, true);
  assert.deepEqual(m.companies, [{ companyId: 31, branchIds: [45] }, { companyId: 32, branchIds: [] }]);
  admin.setBranch(m, 31, 45, false);
  admin.setCompany(m, 32, false);
  assert.deepEqual(m.companies, [{ companyId: 31, branchIds: [] }]);
  const html = admin.userCompaniesHtml(m);
  assert.match(html, /data-uc="31" checked/);
  assert.match(html, /data-uc="32" >/);
  assert.match(html, /data-ub="45"/);
  assert.doesNotMatch(html, /data-ub="46"/); // branches of a company not checked are not offered
  assert.equal(admin.userCompaniesHtml({ allCompanies: true }), "");
  S.setUser({ ...SINGLE });
  assert.equal(admin.userCompaniesHtml(m), "");
  assert.equal(RES.users.columns.some((c) => c.f === "allCompanies"), false); // single-tenant: as before
  S.setUser({ ...SAAS });
  assert.equal(RES.users.columns.some((c) => c.f === "allCompanies"), true);
  const pw = RES.users.sections.flatMap((s) => s.fields).find((f) => f.f === "password");
  assert.equal(pw.show({}, true), false); // SaaS: invited, no password
  assert.equal(pw.show({}, false), true);
});

test("companies: the formats of the legal numbers; mail: a password left empty is kept, removed on request", () => {
  assert.deepEqual(admin.badFormats({ bn: "123 456 789", gstNumber: "123456789 RT 0001", qstNumber: "1234567890TQ0001", neq: "1234567890" }), {});
  assert.deepEqual(Object.keys(admin.badFormats({ bn: "12345", gstNumber: "123456789TQ0001", docPrefix: "mtl-1" })).sort(), ["bn", "docPrefix", "gstNumber"]);
  assert.deepEqual(mailBody({ useOwn: true, smtpHost: "h", smtpPort: "587", smtpPassword: "", imapPassword: "x", imapPort: "" }, { smtpPassword: false }),
    { useOwn: true, smtpHost: "h", smtpPort: 587, imapPort: null, imapPassword: "x" });
  assert.deepEqual(mailBody({ smtpPassword: "" }, { smtpPassword: true }), { smtpPassword: "" });
});

test("every text of the online service is in English and French", () => {
  const I = window.ERP_I18N;
  const prefixes = ["ctx.", "plan.", "mod.", "prov.", "co.", "br.", "mail.", "menu.platform", "menu.account", "menu.admin.branches", "menu.admin.mail"];
  const keys = Object.keys(I.en).filter((k) => prefixes.some((p) => k.startsWith(p)));
  assert.ok(keys.length > 150);
  assert.deepEqual(keys.filter((k) => !I.fr[k]), []);
  const frKeys = Object.keys(I.fr).filter((k) => prefixes.some((p) => k.startsWith(p)));
  assert.deepEqual(frKeys.filter((k) => !I.en[k]), []);
});

test("a user left with no branch (403 no_branch): only the account area, and the banner says why", () => {
  S.setUser({ ...SAAS, branch: null });
  assert.equal(S.noBranch(), true);
  assert.equal(routes.itemState(item("inv.items")), "hidden");
  assert.equal(routes.itemState(item("admin.users")), "open");
  assert.equal(routes.topShown(routes.MENU.find((m) => m.k === "dashboard")), false);
  assert.equal(ctx.bannerOf().text, core.t("err.no_branch"));
  S.setUser({ ...SINGLE });
  assert.equal(S.noBranch(), false);
});

test("a switch from the top-bar panel: the bar shows the new branch at once (a list draws it before the panel is gone)", async () => {
  S.setUser({ ...SAAS });
  ctx.syncContext();
  ctx.setContextChangedHandler(() => ctx.renderContextBar()); // route() of a list reaches renderContextBar() at once
  try {
    ctx.renderContextBar();
    assert.match(el("#ctxBar").innerHTML, /Montréal/);
    el("#ctxBtn").on.click(); // opens the panel
    el("#ctxCompany").value = "31";
    el("#ctxBranch").value = "45";
    el("#ctxRemember").checked = false;
    answer = (url) => (url.includes("auth/context") ? { status: 200, data: { ...SAAS, branch: { id: 45, code: "QC", name: "Québec" } } } : { status: 200, data: {} });
    await el("#ctxApply").on.click();
    assert.match(el("#ctxBar").innerHTML, /Québec/);
    assert.doesNotMatch(el("#ctxBar").innerHTML, /Montréal/);
    assert.equal(core.apiContext.branchId, 45);
  } finally {
    answer = () => ({ status: 200, data: {} });
    ctx.setContextChangedHandler(() => {});
    S.setUser({ ...SINGLE });
    ctx.syncContext();
  }
});

test("every screen of a module, swept: read-only lets only view, locked nothing, written as the role says; account screens stay open", () => {
  const MODULES = ["master", "gl", "ap", "pur", "ar", "sales", "quotes", "inv", "prod", "qa", "hr", "fa", "proj", "crm", "rep"];
  const ACTIONS = ["create", "edit", "delete", "approve", "print", "post"];
  const gated = Object.values(RES).filter((R) => { const i = routes.menuItemOf(R); return i && routes.planOf(i); });
  const account = Object.values(RES).filter((R) => { const i = routes.menuItemOf(R); return i && !routes.planOf(i); });
  assert.ok(gated.length > 30, `${gated.length} screens of a module`);
  const readOnly = Object.fromEntries(MODULES.map((m) => [m, { until: "2027-12-01" }]));
  S.setUser({ ...SAAS, modules: [], readOnly, locked: {} });
  for (const R of gated) {
    assert.equal(routes.canOn(R, "view"), true, R.route);
    for (const a of ACTIONS) assert.equal(routes.canOn(R, a), false, `${R.route} ${a}`);
  }
  S.setUser({ ...SAAS, modules: ["master"], readOnly: {}, locked: {} });
  for (const R of gated.filter((R) => routes.planOf(routes.menuItemOf(R)) !== "master")) {
    assert.equal(routes.canOn(R, "view"), false, R.route);
  }
  S.setUser({ ...SAAS, modules: MODULES, readOnly: {}, locked: {} });
  for (const R of gated) for (const a of ["view", ...ACTIONS]) assert.equal(routes.canOn(R, a), true, `${R.route} ${a}`);
  for (const modules of [[], ["master"]]) {
    S.setUser({ ...SAAS, modules, readOnly: {}, locked: {} });
    for (const R of account) assert.equal(routes.canOn(R, "view"), true, R.route); // no plan needed
  }
});

// ------------------------------------------------------------------ wave 6 (task E): login link, demo banner, layout
test("the login page links to the sign-up only when the online service's sign-up is open", async () => {
  const SL = await load("signup-link.js");
  assert.equal(SL.signupOpen({ signup: true }), true);
  for (const cfg of [{ signup: false }, {}, null, { signup: "true" }]) assert.equal(SL.signupOpen(cfg), false);
  const link = el("#loginSignup");
  link.hidden = true;
  assert.equal(await SL.showSignupLink(async () => ({ signup: true, turnstileSiteKey: "", langs: ["fr", "en"] })), true);
  assert.equal(link.hidden, false);
  assert.equal(await SL.showSignupLink(async () => ({ signup: false })), false); // a single-client server
  assert.equal(link.hidden, true);
  assert.equal(await SL.showSignupLink(async () => { throw new Error("offline"); }), false);
  assert.equal(link.hidden, true);
  // the default asks GET api/public/config, without the login redirect of a 401
  sent.length = 0;
  answer = (url) => (url.includes("public/config") ? { status: 200, data: { signup: true } } : { status: 200, data: {} });
  assert.equal(await SL.showSignupLink(), true);
  assert.ok(sent.some((x) => x.url.endsWith("api/public/config")));
  answer = () => ({ status: 200, data: {} });
  const html = readFileSync(join(STATIC, "index.html"), "utf-8");
  assert.match(html, /<p class="login-signup" id="loginSignup" hidden>.*href="signup" data-i18n="auth.createAccount"/);
  for (const l of ["en", "fr"]) for (const k of ["auth.noAccount", "auth.createAccount"]) assert.ok(window.ERP_I18N[l][k], `${l} ${k}`);
});

test("the Demo ERP banner shows only while the current company holds the demo dataset", () => {
  assert.equal(ctx.demoBannerShown(null), false); // logged out
  assert.equal(ctx.demoBannerShown(SINGLE), true); // a server that does not say: as before
  assert.equal(ctx.demoBannerShown({ ...SAAS, demoData: true }), true);
  assert.equal(ctx.demoBannerShown({ ...SAAS, demoData: false }), false); // a customer's data, the operator's company
  const banner = el(".demo-banner");
  try {
    S.setUser({ ...SAAS, demoData: false });
    ctx.renderContextBar();
    assert.equal(banner.hidden, true);
    S.setUser({ ...SAAS, demoData: true });
    ctx.renderContextBar();
    assert.equal(banner.hidden, false);
  } finally {
    S.setUser(SINGLE);
  }
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8");
  assert.match(css, /\.demo-banner\[hidden\] \{ display: none; \}/); // display: flex would win over the attribute
  assert.match(readFileSync(join(STATIC, "index.html"), "utf-8"), /<div class="demo-banner" hidden>/); // no flash
});

test("every form: a button after the fields gets a gap, a pill keeps its width, no empty band atop a card", () => {
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8");
  assert.match(css, /:is\(\.form-grid, \.field, \.table-wrap\) \+ :is\(\.btn, \.form-actions\) \{ margin-top: 16px; \}/);
  assert.match(css, /\.form-actions \{[^}]*margin-top: 16px;/);
  assert.match(css, /\.field > \.badge \{ align-self: flex-start; \}/);
  assert.match(css, /\.card-body > :first-child \{ margin-top: 0; \}/);
});

test("Administration > Mail: the test card is inside the form, Save at its end (no Save bar between cards)", () => {
  const src = readFileSync(join(STATIC, "js", "screens", "mail.js"), "utf-8");
  const card = src.indexOf('id="mailTestCard"');
  const save = src.indexOf('id="mailSave"');
  const end = src.indexOf("</form>");
  assert.ok(card > 0 && card < save && save < end, "test card, then Save, then the end of the form");
  assert.match(src, /\$\("#mailTo"\)\.addEventListener\("keydown"/);
});
