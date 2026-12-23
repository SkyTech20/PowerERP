// Online service (decision 0038), T10: the operator screens of the Platform menu (plans, accounts, legal policies,
// settings), the public pages (static/signup.html + js/signup.js), the legal texts in a sandboxed frame and the
// blocking "accept the new version" page (core.js callback on 403 policy_acceptance_required).
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(ROOT, "static");
const events = [];
globalThis.window = { addEventListener() {}, removeEventListener() {}, scrollTo() {}, dispatchEvent: (e) => events.push(e.type) };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", value: "", hidden: false, disabled: false, checked: false, isConnected: true, dataset: {}, style: {}, className: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, firstElementChild: null,
    on: {}, addEventListener(type, fn) { this.on[type] = fn; }, setAttribute() {}, removeAttribute() {}, focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {},
    querySelector: (s) => el(s), querySelectorAll: () => [], contains: () => true, setSelectionRange() {},
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {}, removeEventListener() {},
  body: fakeEl("body"), head: fakeEl("head"), documentElement: { classList: { contains: () => false }, getAttribute: () => "light" }, activeElement: null,
  createElement: (tag) => fakeEl(tag),
};
globalThis.getComputedStyle = () => ({ getPropertyValue: (n) => ({ "--text": "#0E141A", "--surface": "#FFFFFF", "--primary-text": "#086588", "--border": "red;}</style><script>" }[n] || "") });
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
globalThis.confirm = () => true;
const sent = [];
let answer = () => ({ status: 200, data: {} });
globalThis.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : undefined;
  sent.push({ url: String(url), method: (opts && opts.method) || "GET", body });
  const { status, data } = answer(String(url), (opts && opts.method) || "GET", body);
  return { ok: status < 400, status, json: async () => data };
};

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "admin.js"]) await load("resources/" + f);
const core = await load("core.js");
const S = await load("state.js");
const legal = await load("legal.js");
const gate = await load("policygate.js");
const platform = await load("screens/platform.js");
const plans = await load("screens/platform-plans.js");
const accounts = await load("screens/platform-accounts.js");
const policies = await load("screens/platform-policies.js");
const settings = await load("screens/platform-settings.js");
const signup = await load("signup.js");
const { resolve } = await load("router.js");

const OPERATOR = { username: "op", name: "Op", role: "ADMIN", isAdmin: true, permissions: [], platform: true, tenancy: "saas", modules: [], companies: [], account: { id: 1, name: "Plateforme", status: "active" } };

// ------------------------------------------------------------------ texts
const NEW_FILES = ["legal.js", "policygate.js", "signup.js", "screens/platform.js", "screens/platform-common.js", "screens/platform-plans.js",
  "screens/platform-accounts.js", "screens/platform-policies.js", "screens/platform-settings.js"];
test("every text of the new screens and pages exists in English and French", () => {
  const I = window.ERP_I18N;
  const missing = [];
  for (const f of NEW_FILES) {
    const src = readFileSync(join(STATIC, "js", ...f.split("/")), "utf-8");
    for (const m of src.matchAll(/\bt\("([a-zA-Z][\w]*(?:\.[\w]+)+)"/g)) {
      for (const l of ["en", "fr"]) if (!(m[1] in I[l])) missing.push(`${l} ${m[1]} (${f})`);
    }
  }
  const html = readFileSync(join(STATIC, "signup.html"), "utf-8");
  for (const m of html.matchAll(/data-i18n="([\w.]+)"/g)) for (const l of ["en", "fr"]) if (!(m[1] in I[l])) missing.push(`${l} ${m[1]} (signup.html)`);
  // the keys built from a value: each value has its text
  const dyn = [
    ...["terms", "privacy"].flatMap((p) => [`legal.${p}`, `legal.accept.${p}`, `pub.accept.${p}`]),
    ...["day", "week", "month", "year"].map((u) => `pf.unit.${u}`),
    ...accounts.ACCOUNT_STATUSES.map((s) => `pf.acct.status.${s}`),
    ...["renew", "suspend", "resume", "cancel"].flatMap((a) => [`pf.acct.act.${a}`, `pf.acct.actHelp.${a}`, `pf.acct.done.${a}`]),
    ...["suspend", "resume"].flatMap((a) => [`pf.acct.acct.${a}`, `pf.acct.acctHelp.${a}`, `pf.acct.acctDone.${a}`]),
    ...["requested", "activated", "renewed", "suspended", "resumed", "cancelled", "expired", "stripe"].map((e) => `pf.acct.ev.${e}`),
    ...settings.NUMBERS.flatMap(([k]) => [`pf.set.${k}`, `pf.set.${k}.help`]),
    ...settings.PROVIDERS.map((p) => `pf.mail.provider.${p}`),
    ...[...Object.values(settings.PROVIDER_FIELDS).flat().filter((k) => k !== "security"), ...Object.values(settings.SECRET_OF), "fromAddress", "fromName"].map((k) => `pf.mail.${k}`),
    ...signup.PAGES.filter((p) => !["terms", "privacy"].includes(p)).concat("legal").map((p) => `pub.title.${p}`),
    ...legal.LOCALES.flatMap((l) => [`pf.pol.locale.${l}`, `pub.lang.${l}`]),
    ...signup.PROVINCES.map((p) => `prov.${p}`),
  ];
  for (const k of dyn) for (const l of ["en", "fr"]) if (!(k in I[l])) missing.push(`${l} ${k}`);
  assert.deepEqual(missing, []);
});

test("i18n-platform.js has the same keys in English and French, and index.html and signup.html load it", () => {
  const src = readFileSync(join(STATIC, "i18n-platform.js"), "utf-8");
  const split = src.indexOf("Object.assign(I.fr, {");
  const keys = (s) => new Set([...s.matchAll(/^\s*"([\w.]+)":/gm)].map((m) => m[1]));
  assert.deepEqual([...keys(src.slice(0, split))].sort(), [...keys(src.slice(split))].sort());
  for (const page of ["index.html", "signup.html"]) assert.match(readFileSync(join(STATIC, page), "utf-8"), /<script src="assets\/i18n-platform\.js"><\/script>/, page);
});

test("the public pages have a text for every error code of their routes, with only i18n.js and i18n-platform.js loaded", () => {
  // signup.html loads these two files only: each code section 7 of decision 0038 lists for sign-up, resend, verify,
  // password reset and invitation (and the ones signup.js raises itself) needs pub.err.<code> or err.<code> there.
  const box = { window: {} };
  vm.createContext(box);
  for (const f of ["i18n.js", "i18n-platform.js"]) vm.runInContext(readFileSync(join(STATIC, f), "utf-8"), box, { filename: f });
  const P = box.window.ERP_I18N;
  const codes = ["required", "invalid_value", "invalid_choice", "password_short", "password_weak", "password_mismatch", "policy_acceptance_required",
    "captcha_failed", "captcha_unavailable", "signup_closed", "too_many_attempts", "policies_not_published", "mail_not_configured", "invalid_token",
    "duplicate", "not_found", "generic"];
  const missing = [];
  for (const c of codes) for (const l of ["en", "fr"]) if (!(`pub.err.${c}` in P[l]) && !(`err.${c}` in P[l])) missing.push(`${l} ${c}`);
  assert.deepEqual(missing, []);
  const I = window.ERP_I18N;
  // the public wording wins over the in-app one (index.html loads both; the login's "failed attempts" does not fit here)
  assert.equal(signup.errText("too_many_attempts"), I.en["pub.err.too_many_attempts"]);
  assert.notEqual(I.en["err.too_many_attempts"], I.en["pub.err.too_many_attempts"]);
  assert.equal(signup.errText("password_short", 10), `${I.en["err.password_short"]} (10)`);
  assert.equal(signup.errText("no_such_code"), I.en["err.generic"]);
});

test("the operator screens open the help pages written for them", () => {
  for (const [file, screen] of [["platform-plans.js", "platform.plans"], ["platform-accounts.js", "platform.accounts"], ["platform-policies.js", "platform.policies"], ["platform-settings.js", "platform.settings"]]) {
    assert.match(readFileSync(join(STATIC, "js", "screens", file), "utf-8"), new RegExp(`const SCREEN = "${screen.replace(".", "\\.")}"`), file);
    for (const l of ["en", "fr"]) assert.ok(existsSync(join(ROOT, "help", l, `${screen}.md`)), `${l}/${screen}`);
  }
});

// ------------------------------------------------------------------ routes
test("the addresses of the Platform menu open their screen", () => {
  const of = platform.platformScreenOf;
  assert.deepEqual(of("plans", []), ["plans", []]);
  assert.deepEqual(of("plans", ["new"]), ["plan", ["new"]]);
  assert.deepEqual(of("plans", ["3"]), ["plan", ["3"]]);
  assert.deepEqual(of("accounts", []), ["accounts", []]);
  assert.deepEqual(of("accounts", ["12"]), ["account", ["12"]]);
  assert.deepEqual(of("policies", []), ["policies", []]);
  assert.deepEqual(of("policies", ["terms", "3"]), ["policy", ["terms", "3"]]);
  assert.deepEqual(of("policies", ["cookies", "1"]), ["policies", []]); // not a policy of the server
  assert.deepEqual(of("settings", []), ["settings", []]);
  assert.deepEqual(of("", []), ["plans", []]);
});

test("the router loads the operator screens only for an operator, and draws them", async () => {
  S.setUser({ ...OPERATOR });
  answer = (url) => (url.includes("platform/plans") ? { status: 200, data: [{ id: 3, code: "CRM", nameFr: "GRC", nameEn: "CRM", modules: ["master", "crm"], public: true, active: true, prices: [{ id: 7, amount: "49.00", currency: "CAD", interval: { unit: "month", count: 1 }, active: true }] }] } : { status: 200, data: { screens: [] } });
  const v = resolve("/platform/plans");
  await v.load();
  v.render();
  const html = el("#view").innerHTML;
  assert.match(html, /<h1>Plans<\/h1>/);
  assert.match(html, /<b>CRM<\/b>/);
  assert.match(html, /href="#\/platform\/plans\/new"/);
  S.setUser({ ...OPERATOR, platform: false });
  sent.length = 0;
  await resolve("/platform/plans").load().catch(() => {}); // a non-operator gets the dashboard
  assert.ok(!sent.some((s) => s.url.includes("api/platform/")));
});

test("a company administrator of the online service opening #/admin/backups gets the dashboard, not a 403", async () => {
  const backupCalls = () => sent.filter((s) => s.url.includes("api/admin/backup"));
  answer = () => ({ status: 200, data: {} });
  try {
    for (const path of ["/admin/backups", "/platform/backups"]) {
      S.setUser({ ...OPERATOR, platform: false }); // a company administrator (isAdmin), SaaS
      sent.length = 0;
      await resolve(path).load().catch(() => {});
      assert.deepEqual(backupCalls(), [], path); // the dashboard: GET summary, never the backups
      assert.ok(sent.some((s) => s.url.includes("api/summary")), path);
    }
    // the platform operator opens them under Platform; a single-client server's administrator under Administration
    S.setUser({ ...OPERATOR });
    sent.length = 0;
    await resolve("/platform/backups").load().catch(() => {});
    assert.equal(backupCalls().length, 1);
    S.setUser({ ...OPERATOR, platform: false, tenancy: "single" });
    sent.length = 0;
    await resolve("/admin/backups").load().catch(() => {});
    assert.equal(backupCalls().length, 1);
  } finally {
    S.setUser(null);
  }
});

// ------------------------------------------------------------------ plans
test("planBody: codes in capitals, money with 2 decimals, a saved price keeps its id, limits typed only", () => {
  const body = plans.planBody({
    code: " crm ", nameFr: "GRC ", nameEn: "CRM", descFr: "", descEn: "", public: true, active: 1, sort: "20",
    modules: ["master", "crm"], limits: { max_users: "5", max_branches: "", max_companies: "-1", max_agent_keys: "x" },
    prices: [
      { id: 7, labelFr: "Mensuel", labelEn: "Monthly", interval: { unit: "month", count: "1" }, amount: "49", currency: "CAD", active: true, sort: "1", stripePriceId: "" },
      { id: null, labelFr: "Annuel", labelEn: "Yearly", interval: { unit: "year", count: 1 }, amount: "490,5", active: true, sort: "" },
      { labelFr: "", labelEn: "", interval: { unit: "week", count: 2 }, amount: "", active: false, sort: 3 },
    ],
  });
  assert.equal(body.code, "CRM");
  assert.equal(body.nameFr, "GRC");
  assert.equal(body.active, true);
  assert.equal(body.sort, 20);
  assert.deepEqual(body.limits, { max_users: 5, max_companies: -1, max_agent_keys: "x" }); // empty: the default
  assert.deepEqual(body.prices[0], { id: 7, labelFr: "Mensuel", labelEn: "Monthly", interval: { unit: "month", count: 1 }, amount: "49.00", currency: "CAD", active: true, sort: 1, stripePriceId: "" });
  assert.ok(!("id" in body.prices[1])); // a new price
  assert.equal(body.prices[1].amount, "490.50");
  assert.equal(body.prices[1].sort, 2);
  assert.equal(body.prices[2].amount, ""); // the server says it is required
});

// ------------------------------------------------------------------ accounts
test("accounts: the actions of each status and the body of an activation", () => {
  assert.deepEqual(accounts.subscriptionActions("active"), ["renew", "suspend", "cancel"]);
  assert.deepEqual(accounts.subscriptionActions("suspended"), ["resume", "cancel"]);
  assert.deepEqual(accounts.subscriptionActions("expired"), []);
  assert.deepEqual(accounts.accountActions("active"), ["suspend"]);
  assert.deepEqual(accounts.accountActions("closed"), []);
  assert.deepEqual(accounts.activationBody({ planCode: "CRM", priceId: "8", periodStart: "", periodEnd: "2027-12-01", notes: " paid by cheque " }),
    { planCode: "CRM", priceId: 8, periodEnd: "2027-12-01", notes: "paid by cheque" });
});

// ------------------------------------------------------------------ settings
test("settingsBody: numbers, the secret of the provider only when typed, \"\" to remove it, never the other one", () => {
  const v = { readonlyDays: "365", purgeDays: "400", billingGraceDays: "7", policyNoticeDays: "30", mailDailyCap: "2000", turnstileSiteKey: " 0x4AAA ",
    mail: { provider: "smtp", host: "smtp.example.com", port: "587", security: "starttls", username: "u", password: "", fromAddress: "no-reply@example.com", fromName: "PowerERP" } };
  let b = settings.settingsBody(v);
  assert.equal(b.readonlyDays, 365);
  assert.equal(b.purgeDays, 400);
  assert.equal(b.turnstileSiteKey, "0x4AAA");
  assert.equal(b.mail.port, 587);
  assert.ok(!("password" in b.mail) && !("secretAccessKey" in b.mail)); // kept
  b = settings.settingsBody(v, true);
  assert.equal(b.mail.password, ""); // removed
  b = settings.settingsBody({ ...v, mail: { ...v.mail, password: "s3cret" } }, true);
  assert.equal(b.mail.password, "s3cret");
  b = settings.settingsBody({ ...v, readonlyDays: "1 year", mail: { provider: "ses", region: "ca-central-1", accessKeyId: "AKIA", secretAccessKey: "k", port: "" } });
  assert.equal(b.readonlyDays, "1 year"); // the server answers invalid_value/readonlyDays
  assert.equal(b.mail.secretAccessKey, "k");
  assert.equal(b.mail.port, null);
  assert.ok(!("password" in b.mail));
});

// ------------------------------------------------------------------ legal texts
test("placeholders: every text in brackets but [EFFECTIVE DATE], once; filled in each language with its own value, escaped", () => {
  const fr = "<p>[LEGAL NAME], NEQ [NEQ]. En vigueur le [EFFECTIVE DATE]. [LEGAL NAME]</p>";
  const en = "<p>[LEGAL NAME] at [ADDRESS]</p>";
  assert.deepEqual(legal.placeholdersOf(fr), ["[LEGAL NAME]", "[NEQ]"]);
  const r = policies.placeholderReport({ fr, en });
  assert.deepEqual(r.all, ["[LEGAL NAME]", "[NEQ]", "[ADDRESS]"]);
  const out = policies.fillBoth({ fr, en }, "[LEGAL NAME]", { fr: "Érablière & fils inc.", en: "" });
  assert.equal(out.fr, "<p>Érablière &amp; fils inc., NEQ [NEQ]. En vigueur le [EFFECTIVE DATE]. Érablière &amp; fils inc.</p>");
  assert.equal(out.en, en); // no English value: unchanged
  assert.equal(legal.fillPlaceholder("a [X] b", "[X]", "$&"), "a $& b");
});

test("a legal text is drawn in a sandboxed frame that can run nothing", () => {
  const html = legal.legalFrame('<p>Texte</p><script>alert(1)</script>', "Conditions");
  const sandbox = /sandbox="([^"]*)"/.exec(html)[1];
  assert.ok(!sandbox.includes("allow-scripts") && !sandbox.includes("allow-same-origin"));
  assert.doesNotMatch(html, /<script>/); // the document is inside the srcdoc attribute, escaped
  assert.match(html, /srcdoc="&lt;!DOCTYPE html&gt;/);
  const doc = legal.legalDoc("<p>x</p>", { text: "red;}</style><script>", bg: "#fff" });
  assert.doesNotMatch(doc, /<script>/); // a color that is not one is not used
  assert.match(doc, /<base target="_blank">/);
});

// ------------------------------------------------------------------ public pages
test("the public pages: their addresses, the root of the app, and the same rule in signup.html", () => {
  const cases = {
    "/signup": "/", "/signup/verify": "/", "/invite": "/", "/reset-password": "/", "/legal/terms": "/", "/legal/privacy": "/",
    "/erp/legal/terms": "/erp/", "/erp/assets/signup.html": "/erp/", "/assets/signup.html": "/", "/erp/other": "/erp/",
  };
  const html = readFileSync(join(STATIC, "signup.html"), "utf-8");
  const inline = /<script>\s*(\/\* The root of the app[\s\S]*?)<\/script>/.exec(html)[1];
  for (const [path, root] of Object.entries(cases)) {
    assert.equal(signup.rootOf(path), root, path);
    const base = {};
    vm.runInNewContext(inline, { location: { pathname: path }, document: { createElement: () => base, head: { appendChild() {} } } });
    assert.equal(base.href, root, "signup.html " + path);
  }
  assert.deepEqual(signup.pageOf("/signup", "", ""), { page: "signup", token: "", version: "" });
  assert.deepEqual(signup.pageOf("/signup/verify", "", "#token=abc"), { page: "verify", token: "abc", version: "" });
  assert.deepEqual(signup.pageOf("/invite", "?token=t1", ""), { page: "invite", token: "t1", version: "" });
  assert.equal(signup.pageOf("/reset-password", "", "").page, "reset");
  assert.deepEqual(signup.pageOf("/legal/privacy", "?version=2", ""), { page: "legal", policy: "privacy", token: "", version: "2" });
  assert.deepEqual(signup.pageOf("/assets/signup.html", "?page=terms", ""), { page: "legal", policy: "terms", token: "", version: "" });
  assert.equal(signup.pageOf("/assets/signup.html", "?page=nope", "").page, "signup");
  assert.match(html, /<body class="[^"]*public-page/); // signup.js starts only there
});

test("sign-up: checked before sending, both policies required, marketing consent never assumed", () => {
  const versions = { terms: { version: 2 }, privacy: { version: 1 } };
  const v = { companyName: "Érablière Nord", province: "QC", name: "Marie", email: "marie@example.com", password: "Long-enough-1", password2: "Long-enough-1", lang: "fr", accept: { terms: true, privacy: true } };
  assert.equal(signup.checkSignup(v, versions), null);
  assert.deepEqual(signup.checkSignup({ ...v, companyName: " " }, versions), ["required", "companyName"]);
  assert.deepEqual(signup.checkSignup({ ...v, email: "marie" }, versions), ["invalid_value", "email"]);
  assert.deepEqual(signup.checkSignup({ ...v, password: "short", password2: "short" }, versions), ["password_short", "password"]);
  assert.deepEqual(signup.checkSignup({ ...v, password2: "other-password" }, versions), ["password_mismatch", "password2"]);
  assert.deepEqual(signup.checkSignup({ ...v, accept: { terms: true } }, versions), ["policy_acceptance_required", "accepted"]);
  assert.deepEqual(signup.checkSignup(v, { terms: { version: 2 } }), ["policy_acceptance_required", "accepted"]); // privacy not published
  const body = signup.signupBody(v, versions, "", "fr");
  assert.deepEqual(body, { companyName: "Érablière Nord", province: "QC", name: "Marie", email: "marie@example.com", password: "Long-enough-1", lang: "fr",
    accepted: [{ policy: "terms", version: 2 }, { policy: "privacy", version: 1 }], locale: "fr", marketingConsent: false });
  assert.equal(signup.signupBody({ ...v, marketingConsent: true }, versions, "tok", "fr").captcha, "tok");
  assert.equal(signup.signupBody({ ...v, marketingConsent: true }, versions, "tok", "fr").marketingConsent, true);
  // the marketing box is never checked by default (CASL)
  assert.doesNotMatch(readFileSync(join(STATIC, "js", "signup.js"), "utf-8"), /su_marketingConsent" checked/);
});

// ------------------------------------------------------------------ the "accept the new version" page
test("normalizePending: each policy once, its highest version, terms first, unknown ones dropped", () => {
  assert.deepEqual(gate.normalizePending([{ policy: "privacy", version: 2 }, { policy: "terms", version: 2 }, { policy: "terms", version: "3" }, { policy: "x", version: 9 }]),
    [{ policy: "terms", version: 3 }, { policy: "privacy", version: 2 }]);
  assert.deepEqual(gate.normalizePending(null), []);
});

test("a 403 policy_acceptance_required shows the page; accepting sends each version, then the screen is drawn again", async () => {
  S.setUser({ ...OPERATOR, platform: false });
  sent.length = 0;
  const accepted = [];
  answer = (url, method, body) => {
    if (url.endsWith("api/summary")) return { status: 403, data: { error: "policy_acceptance_required", detail: [{ policy: "terms", version: 3 }, { policy: "privacy", version: 2 }] } };
    if (url.includes("api/legal/terms?")) return { status: 200, data: { policy: "terms", version: 3, locale: "en", effectiveAt: "2027-03-01T05:00:00Z", content: "<p>Terms</p>" } };
    if (url.includes("api/legal/privacy?")) return { status: 200, data: { policy: "privacy", version: 2, locale: "en", effectiveAt: "2027-03-01T05:00:00Z", content: "<p>Privacy</p>" } };
    if (url.endsWith("api/legal/accept")) { accepted.push(body); return { status: 204, data: null }; }
    return { status: 200, data: {} };
  };
  let again = 0;
  gate.setAfterAccept(() => { again += 1; });
  await assert.rejects(core.api("summary"), (e) => e.code === "policy_acceptance_required");
  await new Promise((r) => setTimeout(r, 0));
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(gate.isGateOpen(), true);
  assert.ok(sent.some((s) => s.url.endsWith("api/legal/terms?locale=en&version=3")));
  assert.ok(sent.some((s) => s.url.endsWith("api/legal/privacy?locale=en&version=2")));
  const html = el("#policyGate").innerHTML;
  assert.match(html, /role="dialog" aria-modal="true"/);
  assert.match(html, /sandbox="allow-popups allow-popups-to-escape-sandbox"/);
  assert.match(html, /data-pg-accept="terms"/);
  assert.match(html, /data-pg-accept="privacy"/);
  await gate.acceptAll();
  assert.deepEqual(accepted, [{ policy: "terms", version: 3, locale: "en" }, { policy: "privacy", version: 2, locale: "en" }]);
  assert.equal(gate.isGateOpen(), false);
  assert.equal(again, 1);
});

test("a version published while the page is open (409 not_current): the page asks again", async () => {
  let pendingCalls = 0;
  answer = (url) => {
    if (url.endsWith("api/legal/accept")) return { status: 409, data: { error: "not_current", detail: 4 } };
    if (url.endsWith("api/legal/pending")) { pendingCalls += 1; return { status: 200, data: [{ policy: "terms", version: 4, effectiveAt: "2027-04-01T05:00:00Z" }] }; }
    if (url.includes("api/legal/terms?")) return { status: 200, data: { policy: "terms", version: 4, locale: "en", content: "<p>v4</p>" } };
    return { status: 200, data: {} };
  };
  await gate.showPolicyGate([{ policy: "terms", version: 3 }]);
  await gate.acceptAll();
  assert.equal(pendingCalls, 1);
  assert.equal(gate.isGateOpen(), true);
  assert.match(el("#policyGate").innerHTML, /Version 4/);
  assert.match(el("#policyGate").innerHTML, /not the current version/);
});
