// The global form and page layout (wave 8, task B: the two browser UI test reports A and B): the Save bar of a page and
// of a dialog, every input type styled, the list toolbars inline, the line columns wide enough for a number, the groups
// of choices, the app's own confirmation dialog in place of confirm(), and the screen fixes that go with them.
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(ROOT, "static");
globalThis.window = { addEventListener() {}, removeEventListener() {}, scrollTo() {}, dispatchEvent() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", value: "", hidden: false, disabled: false, checked: false, isConnected: true, dataset: {}, style: {}, className: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, on: {}, addEventListener(type, fn) { this.on[type] = fn; },
    setAttribute() {}, removeAttribute() {}, focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {}, querySelector: (s) => el(s), querySelectorAll: () => [],
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {}, removeEventListener() {},
  body: fakeEl("body"), head: fakeEl("head"), documentElement: { classList: { contains: () => false }, getAttribute: () => "light" }, activeElement: null,
  createElement: (tag) => fakeEl(tag),
};
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
let answer = () => ({ status: 200, data: {} });
globalThis.fetch = async (url, opts) => {
  const { status, data } = answer(String(url), (opts && opts.method) || "GET");
  return { ok: status < 400, status, json: async () => data };
};

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "admin.js"]) await load("resources/" + f);
const S = await load("state.js");
const settings = await load("screens/platform-settings.js");
const onb = await load("screens/onboarding.js");
const dialog = await load("dialog.js");
const I = window.ERP_I18N;
const CSS = readFileSync(join(STATIC, "styles.css"), "utf-8");
const src = (p) => readFileSync(join(STATIC, "js", ...p.split("/")), "utf-8");
// the declarations of the first rule whose selector is exactly `sel`
const rule = (sel) => {
  const i = CSS.indexOf("\n" + sel + " {");
  assert.ok(i >= 0, "no rule " + sel);
  return CSS.slice(CSS.indexOf("{", i) + 1, CSS.indexOf("}", i));
};

test("the Save bar of a page: at the bottom of the window over the cards' width, never over the sidebar gap; in a dialog, its footer", () => {
  const page = rule("#view .form-bar");
  assert.match(page, /position: fixed;/);
  assert.match(page, /left: calc\(var\(--nav-gap\) \+ var\(--nav-w\) \+ var\(--page-x\)\); right: var\(--page-x\);/); // the cards' edges
  assert.match(page, /bottom: 0;/);
  const base = rule(".form-bar");
  assert.match(base, /position: sticky; bottom: 0;/);
  assert.match(base, /margin: 0;/);
  assert.doesNotMatch(CSS, /calc\(-1 \* var\(--page-x\)\)/); // no negative margins left: never wider than its box (policy gate, dialogs)
  assert.match(CSS, /#view:has\(\.form-bar\) \{ padding-bottom: var\(--form-bar-h\); \}/); // room under the last card
  assert.match(CSS, /#view \.form-bar \{ left: 0; right: 0;[^}]*border-radius: 0; \}/); // a phone: the window's width
  // a dialog mounted inside #view (the production dialogs): its bar stays its own footer, never fixed to the window,
  // and the phone rule (same #view .form-bar, less specific) neither widens it nor squares its corners
  const modal = rule("#view .modal .form-bar");
  assert.match(modal, /position: sticky; left: auto; right: auto;/);
  assert.match(modal, /padding-left: 18px; padding-right: 18px;/);
  assert.match(modal, /border-radius: 0 0 var\(--radius-card\) var\(--radius-card\);/);
  assert.ok(CSS.indexOf("\n#view .modal .form-bar {") > CSS.indexOf("\n#view .form-bar {"));
  assert.doesNotMatch(CSS, /negative margins/); // the comment of --page-x is not stale any more
  // the operator console's settings and the policy gate keep one bar at the end of their form / box
  assert.match(src("policygate.js"), /<div class="card-actions pg-bar">/); // a .card-actions bar inside the box (A-11)
});

test("every text-like input type has the theme's look, as tall as a select", () => {
  const i = CSS.indexOf("input:not([type]), input[type=text]");
  assert.ok(i >= 0);
  const sel = CSS.slice(i, CSS.indexOf("{", i));
  for (const ty of ["text", "password", "email", "search", "number", "tel", "url", "date", "time", "datetime-local", "month", "week"]) {
    assert.ok(sel.includes(`input[type=${ty}]`), ty);
  }
  assert.match(sel, /select, textarea/);
  assert.match(CSS, /\[type=tel\], \[type=url\]\), select \{ min-height: 37px; \}/);
  assert.match(CSS, /\.lines :is\(input, select\), \.totals input \{ min-height: 0; \}/); // the compact grids keep their height
  // the onboarding inputs had no type: they have one now, and the Country label points at its input
  const company = onb.stepHtml("company", STATE);
  assert.doesNotMatch(company, /<input (?![^>]*\btype=)/);
  assert.match(company, /<label for="onbCountry">[\s\S]*<input type="text" id="onbCountry"/);
});

const STATE = {
  step: "needs", steps: ["company", "needs", "plan", "first_session", "maestro"], done: false,
  company: { name: "Érablière Nord", country: "CA", province: "QC", timezone: "America/Toronto", currency: "CAD", lang: "fr", industry: "", staffRange: "", needs: [], firstObjective: "" },
  firstSession: "", recommendation: null,
  choices: { provinces: ["QC"], timezones: ["America/Toronto"], currencies: ["CAD"], langs: ["fr", "en"], industries: ["food"], staffRanges: ["1"], needs: ["quotes", "crm"], plans: ["free", "trial"], firstSessions: ["clean", "demo"] },
};

test("a group of choices: no browser frame, its legend reads as a label, a red asterisk anywhere", () => {
  assert.match(rule("fieldset"), /border: 0;/);
  assert.match(CSS, /\.choice-group > legend, fieldset\.field > legend \{ font-size: 12px; font-weight: 600;/);
  assert.match(rule(".req"), /color: var\(--danger\);/);
  for (const step of ["needs", "plan", "first_session"]) assert.match(onb.stepHtml(step, STATE), /<fieldset class="choice-group/, step);
  // the first objective sits on the grid like the fields above it
  assert.match(onb.stepHtml("needs", STATE), /<div class="form-grid"><div class="field span-2"><label for="onbObjective">/);
  // a checkbox alone on its row, in a group or in a table cell has no 20 px offset (dialogs, merge preview)
  assert.match(CSS, /\.field\.span-4 > \.check, fieldset > \.check, table\.grid td > \.check \{ padding-top: 0; \}/);
  assert.match(CSS, /\.field > \.err:empty, \.field > \.help:empty \{ display: none; \}/);
});

test("list toolbars: filters inline at desktop, full width on a phone; the search boxes with their icon", () => {
  assert.match(rule(".toolbar > select"), /width: auto; max-width: 240px;/);
  assert.match(CSS, /\.toolbar \.search-box \{ width: auto; flex: 1 1 320px; min-width: 220px; max-width: 460px; \}/);
  assert.match(CSS, /\.toolbar > select, \.toolbar > input:not\(\[type=checkbox\]\):not\(\[type=radio\]\) \{ width: 100%; max-width: none; \}/);
  for (const [file, id] of [["screens/quotes.js", "qtQ"], ["screens/pipeline.js", "crmQ"]]) {
    assert.match(src(file), new RegExp(`<div class="search-box">\\$\\{icon\\("search", 16\\)\\}<input type="search" id="${id}"`), file);
  }
});

test("a number in an extra-small line column (quantity, discount %) is wide enough to read", () => {
  assert.match(CSS, /\.lines \.w-xs\.num \{ width: 84px; \}/);
  assert.match(CSS, /\.lines td\.w-xs\.num > input:not\(\[type=checkbox\]\) \{ min-width: 66px; \}/);
  assert.match(CSS, /\.qt-moves \.link-btn \{ color: var\(--muted\); \}/); // the move arrows are not red
});

test("Platform settings, Delays: one column each (Array.map's index is not a span)", async () => {
  S.setUser({ username: "op", name: "Op", role: "ADMIN", isAdmin: true, permissions: [], platform: true, tenancy: "saas", modules: [], companies: [] });
  answer = (url) => (url.includes("platform/settings")
    ? { status: 200, data: { readonlyDays: 365, purgeDays: 365, billingGraceDays: 7, policyNoticeDays: 30, mailDailyCap: 2000, mail: { provider: "ses" } } }
    : { status: 200, data: { screens: [] } });
  const v = settings.platformSettingsView();
  await v.load();
  v.render();
  const html = el("#view").innerHTML;
  for (const k of ["readonlyDays", "purgeDays", "billingGraceDays", "policyNoticeDays"]) {
    assert.match(html, new RegExp(`<div class="field"><label for="ps_${k}">`), k);
  }
  assert.match(html, /<div class="field span-2"><label for="ps_mailDailyCap">/); // the cap shares the mail card's half grid
});

test("the app's confirmation dialog replaces confirm() in the generic forms (delete, the record's actions)", () => {
  // one dialog for the whole app (static/js/dialog.js, shared with the account screens of A-14)
  const html = dialog.dialogHtml({ id: "cd", title: "Delete", text: "Delete this record?", ok: "Delete", danger: true });
  assert.match(html, /role="alertdialog" aria-modal="true" aria-labelledby="cd_t" aria-describedby="cd_d"/);
  assert.match(html, /<button type="button" id="cd_cancel" class="btn" data-dlg-cancel>Cancel<\/button>/);
  assert.match(html, /<button type="submit" id="cd_ok" class="btn danger" data-dlg-ok>Delete<\/button>/);
  const plain = dialog.dialogHtml({ id: "cd", title: "Post" });
  assert.match(plain, /class="btn primary" data-dlg-ok>Confirm</); // no ok given: "Confirm"
  assert.doesNotMatch(plain, /aria-describedby|card-body/); // no text: no description
  assert.doesNotMatch(dialog.dialogHtml({ id: "cd", title: "<b>" }), /<b>/); // escaped
  const form = src("screens/form.js");
  assert.doesNotMatch(form, /!confirm\(t\("common\.confirmDelete"\)\)/);
  assert.doesNotMatch(form, /!confirm\(t\(a\.confirm\)\)/);
  assert.match(form, /await confirmDialog\(\{ title: t\("common\.delete"\), text: t\("common\.confirmDelete"\), ok: t\("common\.delete"\), danger: true \}\)/);
  for (const k of ["common.cancel", "common.confirm", "common.delete", "common.confirmDelete"]) assert.ok(I.en[k] && I.fr[k], k);
});

test("spacing between blocks: a notice between cards, a grid of cards after a card, a card's description, a card head's help", () => {
  assert.match(CSS, /:is\(\.card, #form\) \+ \.alert \{ margin-top: 16px; margin-bottom: 16px; \}/);
  assert.match(CSS, /\.card \+ :is\(\.kpis, \.dash-cols, \.rl-layout, \.ad-layout, \.crm-layout\) \{ margin-top: 16px; \}/);
  assert.match(CSS, /\.rl-layout > \.card \+ \.card \{ margin-top: 0; \}/);
  assert.match(CSS, /\.card-body > p\.help \+ :is\(\.form-grid, \.field\) \{ margin-top: 16px; \}/);
  assert.match(CSS, /\.card-head:has\(> \.btn, > span > \.btn\) > \.help:not\(\.warn\) \{ order: 10; flex: 1 1 100%;/);
  assert.match(CSS, /\.card \+ p\.help \{/);
  assert.match(CSS, /\.pub-card > \.btn:not\(\.login-submit\), \.pub-form > \.btn:not\(\.login-submit\) \{ align-self: flex-start;/);
  // the plan form: two fields a row
  assert.match(src("screens/platform-plans.js"), /field\("pf_code", t\("pf\.code"\), p\.code, 2,/);
});
