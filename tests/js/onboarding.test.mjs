// The onboarding of a new company (decision 0040 §10): screens/onboarding.js (the steps, the bodies of
// PUT api/account/onboarding/<step>, the resume at the server's step), its texts in English and French, the router's
// redirect while the step is set, and the mailed links of the public pages (signup.html#verify=…).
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
    sel, innerHTML: "", value: "", hidden: false, disabled: false, checked: false, dataset: {}, style: {}, className: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, on: {}, addEventListener(type, fn) { this.on[type] = fn; },
    setAttribute() {}, removeAttribute() {}, focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {}, querySelector: (s) => el(s), querySelectorAll: () => [],
  };
}
function el(sel) { if (!els.has(sel)) els.set(sel, fakeEl(sel)); return els.get(sel); }
globalThis.document = {
  querySelector: el, querySelectorAll: () => [], getElementById: (id) => el("#" + id), addEventListener() {}, removeEventListener() {},
  body: fakeEl("body"), head: fakeEl("head"), documentElement: { classList: { contains: () => false }, getAttribute: () => "light" },
  createElement: (tag) => fakeEl(tag),
};
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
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
const S = await load("state.js");
const onb = await load("screens/onboarding.js");
const router = await load("router.js");
const signup = await load("signup.js");
const I = window.ERP_I18N;

const STATE = {
  step: "needs",
  steps: ["company", "needs", "plan", "first_session", "maestro"],
  done: false,
  company: { name: "Érablière Nord", country: "CA", province: "QC", timezone: "America/Toronto", currency: "CAD", lang: "fr", industry: "", staffRange: "", needs: [], firstObjective: "" },
  firstSession: "",
  recommendation: null,
  choices: {
    provinces: ["QC", "ON"], timezones: ["America/Toronto", "America/Vancouver"], currencies: ["CAD", "USD"], langs: ["fr", "en"],
    industries: ["services", "food"], staffRanges: ["1", "2-5"], needs: ["quotes", "inventory", "online_store"], plans: ["free", "trial", "subscribe", "contact"],
    firstSessions: ["clean", "demo"],
  },
};

test("i18n-onboarding.js has the same keys in English and French, every text of the screen, and index.html loads it", () => {
  const src = readFileSync(join(STATIC, "i18n-onboarding.js"), "utf-8");
  const split = src.indexOf("Object.assign(I.fr, {");
  const keys = (s) => new Set([...s.matchAll(/^\s*"([\w.]+)":/gm)].map((m) => m[1]));
  assert.deepEqual([...keys(src.slice(0, split))].sort(), [...keys(src.slice(split))].sort());
  assert.match(readFileSync(join(STATIC, "index.html"), "utf-8"), /<script src="assets\/i18n-onboarding\.js"><\/script>/);
  const screen = readFileSync(join(STATIC, "js", "screens", "onboarding.js"), "utf-8");
  const used = [...screen.matchAll(/t\("(onb\.[\w.]+)"/g)].map((m) => m[1]).filter((k) => !k.endsWith(".")); // not the prefixes
  for (const step of onb.STEPS) used.push(`onb.step.${step}`, `onb.help.${step}`);
  for (const k of ["free", "trial", "subscribe", "contact"]) used.push(`onb.plan.choice.${k}`, `onb.plan.choice.${k}.help`);
  for (const k of ["clean", "demo"]) used.push(`onb.first.${k}`, `onb.first.${k}.help`);
  for (const k of used) for (const l of ["en", "fr"]) assert.ok(k in I[l], `${l} ${k}`);
  // the needs, industries and tiers the server answers (powererp/modules/account/recommend.py)
  const py = readFileSync(join(ROOT, "powererp", "modules", "account", "recommend.py"), "utf-8");
  const needs = [...py.slice(py.indexOf("NEEDS: dict"), py.indexOf("STAFF_RANGES")).matchAll(/^\s+"(\w+)": \(/gm)].map((m) => m[1]);
  assert.ok(needs.length >= 10);
  for (const n of needs) for (const l of ["en", "fr"]) assert.ok(`onb.need.${n}` in I[l], `${l} need ${n}`);
  for (const tier of ["FREE", "TEAM", "BUSINESS", "INDUSTRY"]) assert.ok(`onb.tier.${tier}` in I.fr);
});

test("the steps: order, reachable, the next one", () => {
  assert.deepEqual(onb.STEPS, ["company", "needs", "plan", "first_session", "maestro"]);
  assert.equal(onb.stepIndex("done"), 5);
  assert.ok(onb.reachable("company", "needs") && onb.reachable("needs", "needs"));
  assert.ok(!onb.reachable("plan", "needs") && !onb.reachable("nope", "done"));
  assert.ok(!onb.reachable("company", "maestro", "demo") && onb.reachable("needs", "maestro", "demo"));
  assert.ok(onb.reachable("company", "maestro", "clean"));
  assert.ok(!onb.stepsBar("maestro", "maestro", "demo").includes('data-step="company"'));
  assert.equal(onb.nextStep("first_session"), "maestro");
  assert.equal(onb.nextStep("maestro"), "done");
});

test("the bodies and the checks of each step", () => {
  assert.deepEqual(onb.bodyOf("company", { name: " Co ", province: "BC", timezone: "America/Vancouver", currency: "USD", lang: "en" }),
    { name: "Co", country: "CA", province: "BC", timezone: "America/Vancouver", currency: "USD", lang: "en" });
  assert.deepEqual(onb.bodyOf("needs", { industry: "food", staffRange: "2-5", needs: ["quotes", ""], firstObjective: "inventory" }),
    { industry: "food", staffRange: "2-5", needs: ["quotes"] }); // an objective that is not a need is left out
  assert.deepEqual(onb.bodyOf("plan", { choice: "trial" }), { choice: "trial" });
  assert.deepEqual(onb.bodyOf("maestro", {}), {});
  assert.deepEqual(onb.checkStep("company", { name: "", province: "QC", timezone: "x" }), ["required", "name"]);
  assert.deepEqual(onb.checkStep("needs", { industry: "food", staffRange: "1", needs: [] }), ["required", "needs"]);
  assert.deepEqual(onb.checkStep("first_session", {}), ["required", "choice"]);
  assert.equal(onb.checkStep("maestro", {}), null);
  assert.equal(onb.afterDone("subscribe"), "#/account/plan");
  assert.equal(onb.afterDone("free"), "#/");
});

test("the forms of the steps and the recommendation", () => {
  const html = onb.stepHtml("needs", STATE);
  assert.match(html, /name="onbNeed" value="quotes"/);
  assert.match(html, new RegExp(I.en["onb.need.online_store"]));
  assert.match(onb.stepHtml("company", STATE), /value="Érablière Nord"/);
  assert.match(onb.stepHtml("company", STATE), /<option value="America\/Toronto" selected>/);
  assert.match(onb.stepHtml("plan", STATE), new RegExp(I.en["onb.plan.noNeeds"]));
  const reco = onb.recommendationHtml({ plan: "BUSINESS", categories: ["sales", "supply"], seats: 10, extraSeats: 2, assisted: false, needs: {}, coming: ["online_store"] });
  assert.match(reco, /Business/);
  assert.match(reco, /2 extra user/);
  assert.match(reco, /Online store/);
  assert.match(reco, new RegExp(I.en["onb.plan.noPurchase"].slice(0, 20)));
  assert.match(onb.stepHtml("first_session", { ...STATE, firstSession: "demo" }), /value="demo" checked/);
  const bar = onb.stepsBar("plan", "needs");
  assert.match(bar, /<li class="done current"><a href="#\/onboarding\/needs"/);
  assert.match(bar, /<li class="todo"><span>4\./); // a step not reached is not a link
});

test("the wizard opens at the server's step, and an earlier one when asked", async () => {
  answer = (url) => (url.endsWith("api/account/onboarding") ? { status: 200, data: STATE } : { status: 200, data: {} });
  S.setUser({ username: "marie", isAdmin: true, onboarding: "needs", permissions: [] });
  let v = onb.onboardingView("");
  await v.load();
  v.render();
  assert.match(el("#view").innerHTML, /id="onbIndustry"/);
  v = onb.onboardingView("company");
  await v.load();
  v.render();
  assert.match(el("#view").innerHTML, /id="onbName"/);
  v = onb.onboardingView("maestro"); // not reached: the server's step
  await v.load();
  v.render();
  assert.match(el("#view").innerHTML, /id="onbIndustry"/);
});

test("the router sends an administrator of a new company to the wizard, not to the account area", () => {
  S.setUser({ username: "marie", isAdmin: true, onboarding: "company", permissions: [] });
  assert.equal(router.onboardingRedirect("/"), "/onboarding");
  assert.equal(router.onboardingRedirect("/sales/quotes?x=1"), "/onboarding");
  assert.equal(router.onboardingRedirect("/account/plan"), null);
  assert.equal(router.onboardingRedirect("/onboarding/needs"), null);
  assert.equal(router.onboardingRedirect("/help/x"), null);
  S.setUser({ username: "luc", isAdmin: false, onboarding: null, permissions: [] });
  assert.equal(router.onboardingRedirect("/"), null);
  S.setUser({ username: "marie", isAdmin: true, onboarding: null, permissions: [] });
  assert.equal(router.onboardingRedirect("/"), null);
});

test("the links the server mails open their page on signup.html, and the verification goes to the wizard", () => {
  assert.deepEqual(signup.pageOf("/signup.html", "", "#verify=abc"), { page: "verify", token: "abc", version: "" });
  assert.deepEqual(signup.pageOf("/signup.html", "", "#invite=i1"), { page: "invite", token: "i1", version: "" });
  assert.deepEqual(signup.pageOf("/erp/signup.html", "", "#reset=r1"), { page: "reset", token: "r1", version: "" });
  assert.deepEqual(signup.pageOf("/verify", "", "#token=t2"), { page: "verify", token: "t2", version: "" });
  assert.deepEqual(signup.pageOf("/signup.html", "", ""), { page: "signup", token: "", version: "" });
  assert.equal(signup.rootOf("/erp/signup.html"), "/erp/");
  assert.equal(signup.rootOf("/erp/verify"), "/erp/");
  assert.equal(signup.afterVerify({ onboarding: { step: "company" } }), "./#/onboarding");
  assert.equal(signup.afterVerify({ onboarding: { step: "done" } }), "./#/account/plan");
});
