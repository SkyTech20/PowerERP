// Wave 8, UI report A (account, platform, shell): the operator's platform shell, My plan from the capabilities, the
// owner transfer, the app dialog, the login of the online service, the sign-up to-do of the operator, the policy gate's
// buttons, the time zones of the onboarding, the singular / plural of the counts. Run from the PowerERP folder:
// node --test tests/js/*.test.mjs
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
    sel, innerHTML: "", textContent: "", value: "", type: "text", hidden: false, disabled: false, isConnected: true, dataset: {}, style: {}, className: "",
    attrs: {}, classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, firstElementChild: null,
    on: {}, addEventListener(type, fn) { this.on[type] = fn; }, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {}, querySelector: (s) => el(s), querySelectorAll: () => [], contains: () => true,
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {}, removeEventListener() {},
  body: fakeEl("body"), documentElement: { classList: { contains: () => false } }, activeElement: null, createElement: () => fakeEl("div"),
};
globalThis.location = { hash: "#/", href: "http://x/#/" };
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({}) });

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "admin.js"]) await load("resources/" + f);
const I18N = globalThis.window.ERP_I18N;
const S = await load("state.js");
const routes = await load("routes.js");
const menu = await load("menu.js");
const plan = await load("screens/plan.js");
const plural = await load("plural.js");
const dialog = await load("dialog.js");
const signupLink = await load("signup-link.js");
const pfc = await load("screens/platform-common.js");
const accounts = await load("screens/platform-accounts.js");
const gate = await load("policygate.js");
const onb = await load("screens/onboarding.js");
const ctx = await load("context.js");

const OPERATOR = {
  username: "op", name: "Operator", role: "ADMIN", isAdmin: true, permissions: [], platform: true, tenancy: "saas",
  account: { id: 1, name: "Main company", status: "active" }, company: { id: 1, code: "MAIN", name: "Main company" },
  branch: { id: 1, code: "HQ", name: "Head office" }, companies: [{ id: 1, code: "MAIN", name: "Main company", branches: [{ id: 1, code: "HQ", name: "Head office" }] }],
  modules: [], readOnly: {},
};
const item = (k) => routes.MENU.flatMap((m) => m.items || []).find((i) => typeof i === "object" && i.k === k);
const top = (k) => routes.MENU.find((m) => m.k === k);

test("the operator of the online service gets the platform shell (A-01)", () => {
  S.setUser(OPERATOR);
  assert.equal(S.platformShell(), true);
  for (const k of ["sales.quotes", "admin.users", "gl.accounts", "crm.pipeline"]) assert.equal(routes.itemState(item(k)), "hidden", k);
  assert.equal(routes.itemState(item("platform.accounts")), "open");
  assert.equal(routes.topShown(top("dashboard")), false);
  assert.equal(routes.topShown(top("account.plan")), false);
  assert.equal(routes.topShown(top("help")), true);
  assert.equal(routes.platformRedirect("/"), S.PLATFORM_HOME);
  assert.equal(routes.platformRedirect("/account/plan"), S.PLATFORM_HOME);
  assert.equal(routes.platformRedirect("/sales/quotes"), S.PLATFORM_HOME);
  for (const p of ["/platform/settings", "/platform/accounts/4", "/account", "/help", "/help/account.plan"]) assert.equal(routes.platformRedirect(p), null, p);
  assert.equal(ctx.contextLabel(), ""); // no "Main company" in the top bar
  assert.equal(ctx.bannerOf(), null);
  // a single-client server's operator, and a client of the online service, keep the client shell
  S.setUser({ ...OPERATOR, tenancy: "single" });
  assert.equal(S.platformShell(), false);
  assert.equal(routes.platformRedirect("/"), null);
  S.setUser({ ...OPERATOR, platform: false });
  assert.equal(routes.platformRedirect("/"), null);
  assert.equal(routes.topShown(top("help")), true);
  S.setUser(null);
});

test("the operator's sidebar draws the Platform group only; a company administrator's the client modules (A-01)", () => {
  const groups = (html) => [...html.matchAll(/data-group="([\w.]+)"/g)].map((m) => m[1]);
  try {
    S.setUser({ ...OPERATOR, modules: ["master", "sales", "crm"] }); // the platform's own company holds a plan (the UI test)
    assert.equal(S.noPlan(), false);
    menu.renderSidebar();
    const op = document.querySelector("#sidebar").innerHTML;
    assert.deepEqual(groups(op), ["platform"]); // no client module group, not even dimmed
    for (const gone of ['data-group="sales"', 'data-group="admin"', "nav-link disabled", 'class="nav-label"', "Main company", "#/admin/backups"]) {
      assert.ok(!op.includes(gone), gone);
    }
    for (const route of ["/platform/accounts", "/platform/plans", "/platform/settings", "/platform/backups", "/help"]) assert.match(op, new RegExp(`href="#${route}"`));
    assert.doesNotMatch(op, /href="#\/"/); // no dashboard
    assert.doesNotMatch(op, /href="#\/account\/plan"/); // no My plan
    // the company administrator of the same server: the client modules (some still to come, disabled), no Platform
    S.setUser({ ...OPERATOR, platform: false, modules: ["master", "sales"], account: { id: 2, name: "Client", status: "active" } });
    menu.renderSidebar();
    const admin = document.querySelector("#sidebar").innerHTML;
    const g = groups(admin);
    for (const k of ["sales", "admin"]) assert.ok(g.includes(k), k);
    assert.ok(!g.includes("platform"));
    assert.match(admin, /class="nav-label"/);
    assert.doesNotMatch(admin, /href="#\/admin\/backups"/); // the backups are the platform's in SaaS (decision 0044)
  } finally {
    S.setUser(null);
  }
});

test("the demo banner: a neutral text, never the removed restore, never in the operator's shell", () => {
  for (const l of ["en", "fr"]) {
    assert.doesNotMatch(I18N[l]["app.demoBanner"], /System settings|Paramètres système|restor/i, l);
    assert.ok(!("app.user" in I18N[l]), l); // unused
  }
  assert.equal(I18N.en["app.demoBanner"], "This company holds demo data.");
  assert.equal(ctx.demoBannerShown({ ...OPERATOR, platform: false, demoData: true }), true); // the onboarding's example data
  assert.equal(ctx.demoBannerShown({ ...OPERATOR, platform: false, demoData: false }), false);
  try {
    S.setUser({ ...OPERATOR, demoData: true });
    assert.equal(ctx.demoBannerShown(S.user), false); // the platform shell: no company, no banner
  } finally {
    S.setUser(null);
  }
});

test("the Modules heading is drawn only over a module group (A-19)", () => {
  const entries = [{ k: "dashboard", route: "/" }, { sep: true }, { k: "sales", items: [] }, { k: "platform", platform: true, items: [] }];
  const draw = (shown) => (m) => (m.sep ? "<label>" : shown.includes(m.k) ? `<${m.k}>` : "");
  assert.equal(menu.withModulesLabel(entries, draw(["dashboard", "sales"])), "<dashboard><label><sales>");
  assert.equal(menu.withModulesLabel(entries, draw(["dashboard"])), "<dashboard>"); // no module: no heading
  assert.equal(menu.withModulesLabel(entries, draw(["platform"])), "<platform>"); // the operator: the Platform group only
});

test("singular and plural of the counts (A-16)", () => {
  assert.equal(plural.countOf({ n: 1 }), 1);
  assert.equal(plural.countOf({ n: "1\u202f234" }), 1234);
  assert.equal(plural.countOf({ x: 1 }), null);
  assert.equal(plural.pluralKey(I18N, "en", "common.records", { n: 1 }), "common.records.one");
  assert.equal(plural.pluralKey(I18N, "en", "common.records", { n: 0 }), "common.records");
  assert.equal(plural.pluralKey(I18N, "en", "common.records", { n: "2" }), "common.records");
  assert.equal(plural.pluralKey(I18N, "fr", "common.records", { n: 0 }), "common.records.one"); // 0 enregistrement
  assert.equal(plural.pluralKey(I18N, "fr", "common.records", { n: 1 }), "common.records.one");
  assert.equal(plural.pluralKey(I18N, "fr", "common.records", { n: 2 }), "common.records");
  assert.equal(plural.pluralKey(I18N, "en", "plan.title", { n: 1 }), "plan.title"); // no singular form: the key
  assert.equal(I18N.en["common.records.one"], "{n} record");
  assert.equal(I18N.fr["trial.banner.one"], "Essai {plan} : il reste {n} jour, il prend fin le {d}.");
  // no lazy "(s)" left in the texts this wave owns
  for (const k of ["trial.banner", "trial.chooseSeats", "trial.chooseSeatsOwner", "onb.plan.seats", "onb.plan.extraSeats"]) {
    for (const l of ["en", "fr"]) assert.doesNotMatch(I18N[l][k], /\(s\)/, `${l} ${k}`);
  }
});

const CAPS = {
  subscription: { plan: "FREE", kind: "tier", status: "active" },
  screens: { "sales.customers": "write", "sales.quotes": "write", "sales.invoices": "write", "pur.po": "upgrade", "crm.pipeline": "read", "gl.accounts": "unavailable" },
  limits: { seats: { limit: 1, used: 1 }, warehouses: { limit: null, used: 2 } },
  usage: { ai_runs: { allowance: 1, used: 0 } },
  upgrade: { "module.13": ["BUSINESS", "INDUSTRY"] },
  plans: { BUSINESS: "Business", INDUSTRY: "Industry" },
};

test("My plan says what the plan opens and its limits from the capabilities only (A-02)", () => {
  const acc = plan.capsAccess(CAPS);
  assert.deepEqual(acc.write, [["sales", ["sales.customers", "sales.quotes", "sales.invoices"]]]);
  assert.deepEqual(acc.read, [["crm", ["crm.pipeline"]]]);
  assert.deepEqual(plan.capsLimits(CAPS), [["seats", { limit: 1, used: 1 }], ["warehouses", { limit: null, used: 2 }]]);
  assert.equal(plan.limitText(CAPS.limits.seats), "1 / 1");
  assert.equal(plan.limitText(CAPS.limits.warehouses), "2 / unlimited");
  assert.match(plan.upgradeNote(CAPS, "module.13"), /Upgrade needed: Business, Industry/);
  assert.equal(plan.upgradeNote(CAPS, "module.99"), "");
  assert.equal(plan.upgradeNote(null, "module.13"), "");
  for (const l of ["en", "fr"]) for (const k of ["seats", "warehouses", "contacts", "branches"]) assert.ok(I18N[l]["plan.limit." + k], `${l} plan.limit.${k}`);
});

test("the owner hands the account over to an active administrator who signs in (A-08)", () => {
  const users = [
    { id: 1, name: "Alice", isAdmin: true, active: true, hasPassword: true },
    { id: 2, name: "Bob", isAdmin: true, active: true, hasPassword: true },
    { id: 3, name: "Carl", isAdmin: false, active: true, hasPassword: true },
    { id: 4, name: "Dina", isAdmin: true, active: false, hasPassword: true },
    { id: 5, name: "Eve", isAdmin: true, active: true, hasPassword: false },
  ];
  assert.deepEqual(plan.ownerCandidates(users, 1).map((u) => u.id), [2]);
  assert.equal(plan.sameName("  UI Test   A inc. ", "ui test a INC."), true);
  assert.equal(plan.sameName("UI Test", "UI Test A"), false);
});

test("the app dialog replaces window.confirm (A-14): its buttons stay inside it", () => {
  const html = dialog.dialogHtml({ id: "d1", title: "Close", text: "Sure?", ok: "Close the account", danger: true, field: { label: "Name" } });
  assert.match(html, /role="alertdialog"/);
  assert.match(html, /class="card-actions"/);
  assert.doesNotMatch(html, /form-bar/);
  assert.match(html, /<label for="d1_v">Name<\/label>/);
  assert.match(html, /class="btn danger" data-dlg-ok>Close the account/);
  for (const f of ["screens/plan.js", "screens/plan-trial.js"]) {
    assert.doesNotMatch(readFileSync(join(STATIC, "js", ...f.split("/")), "utf-8"), /[^.\w]confirm\(/, f);
  }
});

test("no screen asks with the browser's confirm() any more: every question is the app dialog", () => {
  const jsFiles = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    (e.isDirectory() ? (e.name === "vendor" ? [] : jsFiles(join(dir, e.name))) : e.name.endsWith(".js") ? [join(dir, e.name)] : []));
  const found = [];
  for (const f of jsFiles(join(STATIC, "js"))) {
    readFileSync(f, "utf-8").split(/\r?\n/).forEach((line, n) => {
      const code = /^\s*(\/\*|\*)/.test(line) ? "" : line.replace(/\/\/.*$/, ""); // a comment may name confirm()
      if (/(^|[^.\w])confirm\(|window\.confirm\(/.test(code)) found.push(`${f.slice(STATIC.length)}:${n + 1}`);
    });
  }
  assert.deepEqual(found, []);
  for (const f of ["screens/agentkeys.js", "screens/platform-plans.js", "screens/platform-policies.js", "screens/privacy.js",
    "screens/replenishment.js", "screens/roles.js", "screens/settings.js", "screens/form.js"]) {
    assert.match(readFileSync(join(STATIC, "js", ...f.split("/")), "utf-8"), /import \{ confirmDialog \} from "\.\.\/dialog\.js";/, f);
  }
  for (const l of ["en", "fr"]) assert.ok(I18N[l]["common.replaceLinesTitle"], l);
});

test("the policy gate's buttons sit inside the dialog (A-11)", () => {
  const html = gate.gateHtml([{ policy: "terms", version: 2 }], {});
  assert.match(html, /class="card-actions pg-bar"/);
  assert.doesNotMatch(html, /form-bar/);
});

test("the login of the online service asks the e-mail and offers the reset link (A-03)", async () => {
  assert.equal(signupLink.loginKind({ login: "email" }), "email");
  assert.equal(signupLink.loginKind({ signup: false }), "username");
  assert.equal(signupLink.signupOpen({ signup: true, signupReady: false }), false); // policies not published yet
  assert.equal(signupLink.signupOpen({ signup: true, signupReady: true }), true);
  await signupLink.showSignupLink(async () => ({ signup: true, signupReady: true, login: "email" }));
  assert.equal(document.querySelector("#loginUser").type, "email");
  assert.equal(document.querySelector('label[for="loginUser"]').textContent, "E-mail");
  assert.equal(document.querySelector("#loginForgot").hidden, false);
  assert.equal(document.querySelector(".login-tagline").textContent, "Hosted in Canada");
  assert.equal(signupLink.currentLoginKind(), "email");
  await signupLink.showSignupLink(async () => ({ signup: false, login: "username" }));
  assert.equal(document.querySelector("#loginUser").type, "text");
  assert.equal(document.querySelector("#loginForgot").hidden, true);
  const html = readFileSync(join(STATIC, "index.html"), "utf-8");
  assert.match(html, /<a href="reset-password" data-i18n="auth.forgot">/);
});

test("the operator console says to publish the policies while the sign-up waits for them", () => {
  const none = [{ policy: "terms", current: null }, { policy: "privacy", current: null }];
  const html = pfc.signupTodoHtml(none);
  assert.match(html, /sign-up stays closed until the terms of service, privacy policy are published/);
  assert.match(html, /href="#\/platform\/policies"/);
  assert.equal(pfc.signupTodoHtml([{ policy: "terms", current: { version: 1 } }, { policy: "privacy", current: { version: 1 } }]), "");
  assert.deepEqual(pfc.unpublishedPolicies([{ policy: "terms", current: { version: 1 } }, { policy: "privacy", current: null }]), ["privacy"]);
});

test("Platform > Accounts shows the plan of each company and the trial (A-09)", () => {
  assert.equal(accounts.tierText({ planCode: "BUSINESS", planNameEn: "Business", planNameFr: "Opérations", kind: "trial", status: "trialing", endsAt: "2027-01-21" }), "Business · trial until 2027-01-21".replace("2027-01-21", plan.fmtDay("2027-01-21")));
  assert.equal(accounts.tierText({ planCode: "FREE", planNameEn: "Free", planNameFr: "Gratuit", kind: "tier", status: "active" }), "Free");
  assert.equal(accounts.tierText(null), "");
  for (const l of ["en", "fr"]) assert.notEqual(I18N[l]["pf.acct.subs"], I18N[l]["plan.subscriptions"], l); // not the client's "My subscriptions"
});

test("the onboarding shows time zones by name, never the raw IANA code (A-31)", () => {
  const label = onb.tzLabel("America/St_Johns");
  assert.match(label, /St\. John's$/);
  assert.doesNotMatch(label, /America\//);
  const html = onb.stepHtml("company", {
    company: { name: "Co", province: "QC", timezone: "America/Toronto", currency: "CAD", lang: "en", needs: [] },
    choices: { provinces: ["QC"], timezones: ["America/Toronto"], currencies: ["CAD"], langs: ["en"] },
  });
  assert.match(html, /<input type="text" id="onbName"/);
  assert.match(html, /<label for="onbCountry">/);
  assert.doesNotMatch(html, />America\/Toronto</);
});

test("texts of the wave exist in EN and FR (A-10, A-12, A-17)", () => {
  for (const k of ["menu.account", "auth.email", "auth.forgot", "acc.passwordHelp", "common.confirm", "common.filterAll", "plan.owner.title", "pf.todo.publish", "onb.err.forbidden", "app.taglineOnline"]) {
    for (const l of ["en", "fr"]) assert.ok(I18N[l][k], `${l} ${k}`);
  }
  assert.equal(I18N.fr["menu.admin.companies"], "Entreprises");
  assert.match(I18N.fr["pub.signup.sub"], /hébergée au Canada/);
  assert.equal(I18N.fr["pub.password2"], "Confirmez le mot de passe");
  assert.equal(I18N.fr["pub.invite.submit"], "Rejoindre l'équipe");
  assert.equal(I18N.fr["common.filterAll"], "{f} : Tous");
  for (const l of ["en", "fr"]) assert.doesNotMatch(I18N[l]["auth.welcome"], /Power ERP/);
  for (const l of ["en", "fr"]) assert.match(I18N[l]["trial.offer"], /\{plan\}/); // the server's name of the trial plan
});
