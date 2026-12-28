// Phase 1, account and platform security (docs/decisions/0051): the closing card of My plan (the owner only, with the
// password; kept until the purge date), the operator's action on a closing account, the version the company form sends.
// Run from the PowerERP folder: node --test tests/js/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, removeEventListener() {}, scrollTo() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", textContent: "", value: "", dataset: {}, style: {}, className: "", isConnected: true, on: {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, addEventListener(type, fn) { this.on[type] = fn; }, setAttribute() {}, getAttribute() {},
    focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {}, querySelector: (s) => el(s), querySelectorAll: () => [], contains: () => true,
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {}, removeEventListener() {},
  body: fakeEl("body"), documentElement: { classList: { contains: () => false } }, activeElement: null, createElement: () => fakeEl("div"),
};
globalThis.location = { hash: "#/", href: "http://x/#/" };
globalThis.history = { replaceState() {} };
const calls = [];
globalThis.fetch = async (url, opts) => {
  calls.push([url, opts]);
  return /company$/.test(url) ? { ok: true, status: 200, json: async () => ({ cName: "Nord", iVersion: 7 }) } : { ok: false, status: 404, json: async () => ({ error: "not_found" }) };
};

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
const S = await load("state.js");
const plan = await load("screens/plan.js");
const accounts = await load("screens/platform-accounts.js");
const settings = await load("screens/settings.js");
const mail = readFileSync(join(STATIC, "js", "screens", "mail.js"), "utf-8");
const I18N = globalThis.window.ERP_I18N;

const user = (isAdmin) => S.setUser({ username: "m", isAdmin, permissions: [], account: { id: 2, name: "Nord", status: "active" } });
const trial = (isOwner) => ({ owner: { userId: 1, name: "Marie <b>" }, isOwner });

test("only the owner sees the closing form, with the password", () => {
  user(true);
  const html = plan.closeCard(trial(true), "active", null);
  assert.match(html, /<input type="password" id="closePassword"/);
  assert.match(html, /id="closeBtn"/);
  const other = plan.closeCard(trial(false), "active", null);
  assert.doesNotMatch(other, /closeBtn|closePassword/);
  assert.match(other, /Marie &lt;b&gt;/); // the owner's name, escaped
  assert.equal(plan.closeCard({}, "active", null), ""); // a single-client server
  user(false);
  assert.equal(plan.closeCard(trial(false), "active", null), "");
});

test("a closing account shows its date and is kept by its owner only", () => {
  user(true);
  const html = plan.closeCard(trial(true), "closing", "2027-01-26");
  assert.match(html, /id="keepBtn"/);
  assert.match(html, /2027/);
  assert.doesNotMatch(html, /closeBtn/);
  assert.doesNotMatch(plan.closeCard(trial(false), "closing", "2027-01-26"), /keepBtn/);
});

test("the operator cancels a closing, and nothing else on it", () => {
  assert.deepEqual(accounts.accountActions("closing"), ["cancel-closing"]);
  assert.deepEqual(accounts.accountActions("closed"), []);
  for (const l of ["en", "fr"]) for (const k of ["acct", "acctHelp", "acctDone"]) assert.ok(I18N[l][`pf.acct.${k}.cancel-closing`], `${l} ${k}`);
});

test("the company form sends the version it was read at", async () => {
  user(true);
  const view = settings.settingsView();
  await view.load();
  view.render();
  calls.length = 0;
  await el("#companyForm").on.submit({ preventDefault() {} });
  const [url, opts] = calls.find(([, o]) => o && o.method === "PUT");
  assert.match(url, /admin\/company$/);
  assert.equal(JSON.parse(opts.body).iVersion, 7);
});

test("the new refusals have a text in both languages", () => {
  for (const l of ["en", "fr"]) for (const k of ["err.agent_admin_protected", "err.mail_server_refused", "err.mail_server_refused.smtpPort", "err.stale_version", "err.platform_account"]) assert.ok(I18N[l][k], `${l} ${k}`);
  assert.match(mail, /err\.mail_server_refused\.smtpPort/);
});

test("the mail form sends the version it read", async () => {
  user(true);
  const { mailView } = await load("screens/mail.js");
  const before = globalThis.fetch;
  const puts = [];
  globalThis.fetch = async (url, opts = {}) => {
    if (opts.method === "PUT") puts.push(JSON.parse(opts.body));
    return { ok: true, status: 200, json: async () => ({ useOwn: false, iVersion: 4 + puts.length }) };
  };
  try {
    const v = mailView(1);
    await v.load(); v.render();
    await el("#mailForm").on.submit({ preventDefault() {} });
    await el("#mailForm").on.submit({ preventDefault() {} });
  } finally { globalThis.fetch = before; }
  assert.deepEqual(puts.map((b) => b.iVersion), [4, 5]);
});
