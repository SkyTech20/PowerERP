// Motion (docs/decisions/0046 D2): motion.js (busy, countUp, reducedMotion), the entrance of a screen (on a navigation
// only, never on a redraw), the module of the page head and of the menu, the variables both themes must have, and what
// styles.css may animate. Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test, { mock } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";
import { fire, openPage } from "./minidom.mjs";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, scrollTo() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
globalThis.history = { replaceState() {} };
const p = openPage();
const PAGE = p.doc.body.innerHTML;
p.doc.body.innerHTML = `${PAGE}<nav id="sidebar"></nav><div id="ctxBar"></div><form id="loginForm"></form><button id="logoutBtn"></button><div id="login"></div>`;
const $ = (s) => p.doc.querySelector(s);
const load = (f) => import(pathToFileURL(join(STATIC, "js", ...f.split("/"))).href);
const { busy, countUp, reducedMotion } = await load("motion.js");
const S = await load("state.js");
const views = await load("views.js");
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "crm.js", "admin.js"]) await load("resources/" + f);
const { MENU } = await load("routes.js");
const menu = await load("menu.js");
const { enterView, route } = await load("router.js");
const { resolve } = await load("router.js");
await load("login.js");
const { listView } = await load("screens/list.js");
const CSS = readFileSync(join(STATIC, "styles.css"), "utf-8").replace(/\r\n/g, "\n");
const admin = { username: "a", name: "A", isAdmin: true, permissions: [] };

test("busy: a spinner over the text, aria-busy, then a check for 900 ms", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    $("#view").innerHTML = '<button id="b" class="btn">Save</button>';
    const b = $("#b");
    const done = busy(b);
    assert.ok(b.classList.contains("is-busy"));
    assert.equal(b.getAttribute("aria-busy"), "true");
    assert.equal(b.textContent, "Save"); // the text stays: same width, same name
    assert.equal(b.querySelector(".btn-state").getAttribute("aria-hidden"), "true");
    assert.equal(b.disabled, false); // the guard is the screen's
    done(true);
    assert.ok(!b.classList.contains("is-busy") && b.classList.contains("is-done"));
    assert.equal(b.hasAttribute("aria-busy"), false);
    mock.timers.tick(899);
    assert.ok(b.classList.contains("is-done"));
    mock.timers.tick(1);
    assert.equal(b.outerHTML, '<button id="b" class="btn">Save</button>');
    done(true); // twice: nothing
    assert.ok(!b.classList.contains("is-done"));
  } finally { mock.timers.reset(); }
});

test("busy: a failure puts the button back at once; no button, a button gone, a newer request", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    $("#view").innerHTML = '<button id="b" class="btn">Save</button>';
    const b = $("#b");
    busy(b)();
    assert.equal(b.outerHTML, '<button id="b" class="btn">Save</button>');
    busy(null)(true);
    const first = busy(b);
    const second = busy(b);
    assert.equal(b.querySelectorAll(".btn-state").length, 1);
    first(true); // the older request ends: the newer one is still out
    assert.ok(b.classList.contains("is-busy"));
    second(true);
    const third = busy(b); // clicked again while the check shows: its timer does not stop the new spinner
    mock.timers.tick(1000);
    assert.ok(b.classList.contains("is-busy"));
    $("#view").innerHTML = "";
    third(true);
    assert.ok(!b.classList.contains("is-done"));
  } finally { mock.timers.reset(); }
});

test("countUp: the final text for a screen reader at once, put back as it was at the end", () => {
  const frames = [];
  globalThis.requestAnimationFrame = (fn) => frames.push(fn);
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    $("#view").innerHTML = '<div id="n">$1,000 <small>CAD</small></div>';
    const n = $("#n"), was = n.innerHTML;
    countUp(n, 1000, (v) => "$" + Math.round(v));
    assert.equal(n.innerHTML, was); // until the first frame
    frames.shift()(0);
    frames.shift()(350);
    assert.equal(n.querySelector(".sr-only").innerHTML, was);
    const shown = n.querySelector("[aria-hidden]").textContent;
    assert.match(shown, /^\$\d+$/);
    assert.ok(Number(shown.slice(1)) > 0 && Number(shown.slice(1)) < 1000);
    frames.shift()(700);
    assert.equal(n.innerHTML, was);
    assert.equal(frames.length, 0);
    // a tab in the background draws no more frames: the text comes back by the timer
    countUp(n, 1000, String);
    frames.shift()(0);
    assert.notEqual(n.innerHTML, was);
    mock.timers.tick(950);
    assert.equal(n.innerHTML, was);
    // drawn over meanwhile: the new content stays
    countUp(n, 1000, String);
    frames.pop()(0);
    n.innerHTML = "new";
    mock.timers.tick(950);
    assert.equal(n.innerHTML, "new");
    frames.length = 0;
    countUp(n, 0, String); countUp(n, "x", String); countUp(null, 5, String);
    assert.equal(frames.length, 0);
  } finally { mock.timers.reset(); delete globalThis.requestAnimationFrame; }
});

test("reduced motion: countUp leaves the text alone", () => {
  assert.equal(reducedMotion(), false);
  let asked = 0;
  globalThis.matchMedia = (q) => ({ matches: q.includes("prefers-reduced-motion: reduce") });
  globalThis.requestAnimationFrame = () => { asked += 1; };
  try {
    assert.equal(reducedMotion(), true);
    countUp($("#view"), 12, String);
    assert.equal(asked, 0);
  } finally { delete globalThis.matchMedia; delete globalThis.requestAnimationFrame; }
});

test("the entrance: 500 ms after a navigation, and a redraw meanwhile ends it", () => {
  let seen = null;
  globalThis.MutationObserver = class { constructor(fn) { this.fn = fn; } observe(el, o) { seen = this; this.on = [el, o]; } disconnect() { this.off = true; } };
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const view = $("#view");
    enterView(view);
    assert.ok(view.classList.contains("view-enter"));
    assert.deepEqual(seen.on, [view, { childList: true }]);
    mock.timers.tick(500);
    assert.ok(!view.classList.contains("view-enter"));
    assert.ok(seen.off);
    enterView(view);
    seen.fn(); // the screen draws itself again (a filter, a keystroke)
    assert.ok(!view.classList.contains("view-enter"));
    // a second navigation: the timer of the first does not cut its entrance short
    enterView(view);
    mock.timers.tick(300);
    enterView(view);
    mock.timers.tick(300);
    assert.ok(view.classList.contains("view-enter"));
    mock.timers.tick(200);
    assert.ok(!view.classList.contains("view-enter"));
  } finally { mock.timers.reset(); delete globalThis.MutationObserver; }
  // only the router starts it
  const walk = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((d) => (d.isDirectory() ? walk(join(dir, d.name)) : [join(dir, d.name)]));
  const users = walk(join(STATIC, "js")).filter((f) => /classList\.add\("view-enter"\)|enterView\(/.test(readFileSync(f, "utf-8")));
  assert.deepEqual(users.map((f) => f.split(/[\\/]/).pop()), ["router.js"]);
});

test("the module of a path: its key and icon; none for a path without an entry or one the user may not open", () => {
  S.setUser(admin);
  assert.equal(menu.moduleOfPath("/invoices").k, "ap");
  assert.equal(menu.moduleOfPath("/gl/projects").k, "gl");
  assert.equal(menu.moduleOfPath("/crm/pipeline/12?x=1").k, "crm");
  assert.equal(menu.moduleOfPath("/").k, "dashboard");
  assert.equal(menu.moduleOfPath("/account"), null);
  S.setUser({ username: "u", name: "U", isAdmin: false, permissions: ["ap.invoices:view"] });
  assert.equal(menu.moduleOfPath("/invoices").k, "ap");
  assert.equal(menu.moduleOfPath("/crm/pipeline"), null);
  S.setUser(null);
});

test("the page head draws the module's tile when there is one, and is unchanged without", () => {
  const plain = views.pageHead("Title", "Sub", "<a>x</a>");
  assert.doesNotMatch(plain, /head-tile|head-main/);
  views.setPageIcon("<svg></svg>");
  const html = views.pageHead("Title", "Sub", "<a>x</a>");
  assert.match(html, /^<div class="page-head"><div class="head-main"><span class="head-tile" aria-hidden="true"><svg><\/svg><\/span><div><h1>Title<\/h1>/);
  assert.equal((html.match(/<div/g) || []).length, (html.match(/<\/div>/g) || []).length);
  views.setPageIcon("");
});

test("the menu: a group carries its module; its entries slide in only when it opens", () => {
  S.setUser(admin);
  const at = (hash) => { location.hash = hash; menu.renderSidebar(); };
  const open = () => $("#sidebar").querySelectorAll("details").filter((d) => d.classList.contains("opening")).map((d) => d.dataset.group);
  menu.resetNavGroups();
  at("#/invoices"); // the page loads
  assert.ok($('[data-group="ap"]').classList.contains("mod-ap"));
  assert.deepEqual(open(), []);
  at("#/inv/items"); // another module
  assert.deepEqual(open(), ["inv"]);
  at("#/inv/stock"); // the same one
  assert.deepEqual(open(), []);
  // the keyboard stays on the entry it was on
  $("#sidebar").querySelectorAll("a").find((a) => a.getAttribute("href") === "#/inv/stock").focus();
  menu.renderSidebar();
  assert.equal(p.doc.activeElement.getAttribute("href"), "#/inv/stock");
  S.setUser(null);
  location.hash = "#/";
});

test("a list that loads: its head and rows of bars, said once to a screen reader", () => {
  S.setUser(admin);
  const html = listView("categories").loading();
  assert.match(html, /<p class="sr-only" role="status">Loading…<\/p>/);
  assert.match(html, /<div class="card" aria-hidden="true">/);
  assert.equal((html.match(/<tr>/g) || []).length, 8);
  assert.doesNotMatch(html, /style=/);
  S.setUser(null);
});

test("styles.css: every module of the menu and the six stages have their colors in both themes", () => {
  const block = (start) => { const i = CSS.indexOf(start); return CSS.slice(i, CSS.indexOf("\n}", i)); };
  const themes = [block(":root {"), block('html[data-theme="dark"] {')];
  const keys = MENU.filter((m) => m.items && !m.platform).map((m) => m.k);
  assert.equal(keys.length, 14);
  const lum = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((a, c, i) => a + c * [0.2126, 0.7152, 0.0722][i], 0);
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  for (const css of themes) {
    const v = (name) => { const m = css.match(new RegExp(`${name}: (#[0-9A-F]{6});`)); assert.ok(m, name); return m[1]; };
    for (const k of keys) {
      assert.ok(CSS.includes(`.mod-${k} { --mc: var(--mod-${k}); --ms: var(--mod-${k}-soft); }`), k);
      for (const on of [`--mod-${k}-soft`, "--surface", "--bg"]) assert.ok(ratio(v(`--mod-${k}`), v(on)) >= 4.5, `${k} on ${on}`);
    }
    for (let i = 1; i <= 6; i++) assert.ok(ratio(v(`--stage-${i}`), v("--surface")) >= 3, `stage ${i}`);
  }
  for (const v of ["--ease: cubic-bezier(.2, .8, .2, 1);", "--t-fast: 140ms;", "--t-mid: 240ms;"]) assert.ok(themes[0].includes(v), v);
});

test("styles.css: reduced motion in one block; the keyframes move only transform, opacity and colors", () => {
  assert.match(CSS, /@media \(prefers-reduced-motion: reduce\) \{\n\s+\*, \*::before, \*::after, ::backdrop \{ animation: none !important; transition: none !important;/);
  const allowed = new Set(["transform", "opacity", "background", "background-color", "color", "box-shadow", "stroke-dashoffset"]);
  const frames = CSS.match(/@keyframes [\w-]+ \{(?:[^{}]*\{[^{}]*\})+\s*\}/g);
  assert.ok(frames.length >= 10);
  for (const f of frames) for (const [, prop] of f.matchAll(/([\w-]+):/g)) assert.ok(allowed.has(prop), `${f.slice(0, 40)}: ${prop}`);
  for (const [, list] of CSS.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/\btransition:\s*([^;}]+)/g)) {
    for (const part of list.replace(/\([^)]*\)/g, "").split(",")) {
      assert.match(part.trim(), /^(transform|opacity|visibility|background-color|background|color|border-color|outline-color|box-shadow|none)\b/, list);
    }
  }
});

// ------------------------------------------------------------------ on a screen
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)); };
const rest = (ms) => new Promise((r) => setTimeout(r, ms));
// fetch: on(url, method) gives [status, data] (or a promise of it)
function serve(t, on) {
  const was = globalThis.fetch;
  globalThis.fetch = async (url, o) => {
    const [status, data] = (await on(String(url), (o && o.method) || "GET")) || [200, String(url).includes("help/toc") ? { screens: [] } : String(url).includes("lookups/") ? [] : { total: 0, items: [], page: 1, size: 25 }];
    return { ok: status < 400, status, json: async () => data };
  };
  t.after(() => { S.nextNav(); globalThis.fetch = was; S.setUser(null); location.hash = "#/"; $("#view").innerHTML = ""; $("#view").className = ""; });
}

test("the router starts the entrance and puts the color of the module on the screen", async (t) => {
  serve(t, () => null);
  S.setUser(admin);
  const view = $("#view"), mods = () => view.className.split(/\s+/).filter((c) => c.startsWith("mod-"));
  location.hash = "#/invoices";
  await route();
  assert.ok(view.classList.contains("view-enter"));
  assert.deepEqual(mods(), ["mod-ap"]);
  location.hash = "#/inv/items";
  await route();
  assert.ok(view.classList.contains("view-enter"));
  assert.deepEqual(mods(), ["mod-inv"], "the previous one is gone");
  await rest(520);
  assert.ok(!view.classList.contains("view-enter"));
  assert.deepEqual(mods(), ["mod-inv"]);
  location.hash = "#/account"; // no module of the menu
  await route();
  assert.deepEqual(mods(), []);
});

test("two reloads of a list: the older one that ends does not say that the rows are up to date", async (t) => {
  const wait = [];
  let slow = false;
  serve(t, (url) => (slow && url.includes("categories") ? new Promise((r) => wait.push(() => r([200, { total: 0, items: [], page: 1, size: 25 }]))) : null));
  S.setUser(admin);
  const v = listView("categories");
  await v.load(); v.render();
  slow = true;
  const wrap = $("#view .table-wrap"), box = $("#q"), type = async (s) => { box.value = s; fire(box, "input"); await rest(270); };
  await type("a");
  await type("ab");
  assert.equal(wait.length, 2);
  await rest(170);
  assert.ok(wrap.classList.contains("is-loading"));
  wait[0](); await settle();
  assert.ok(wrap.classList.contains("is-loading"), "the newer one is still out");
  assert.equal(wrap.getAttribute("aria-busy"), "true");
  wait[1](); await settle();
  assert.ok(!wrap.classList.contains("is-loading") && !wrap.hasAttribute("aria-busy"));
});

test("a form that is refused: its Save button is as before, ready for another try", async (t) => {
  let tries = 0, go = null;
  serve(t, (url, method) => (method === "POST" ? ((tries += 1), new Promise((r) => { go = () => r([500, { error: "generic" }]); })) : null));
  S.setUser(admin);
  location.hash = "#/inv/categories/new";
  const v = resolve("/inv/categories/new");
  await v.load(); v.render(); await settle();
  for (const i of $("#view").querySelectorAll("input")) if (i.type === "text") { i.value = "X"; fire(i, "input"); fire(i, "change"); }
  const b = $("#saveBtn"), was = b.outerHTML;
  fire(b, "click"); await settle();
  assert.equal(tries, 1);
  assert.ok(b.classList.contains("is-busy") && b.disabled);
  go(); await settle();
  const now = $("#saveBtn");
  assert.ok(!now.classList.contains("is-busy") && !now.classList.contains("is-done") && !now.disabled);
  assert.equal(b.outerHTML, was, "the button of the request too");
});

test("signing in: one request at a time, and another try after a refusal", async (t) => {
  let tries = 0, go = null;
  serve(t, (url, method) => (method === "POST" && url.includes("auth/login") ? ((tries += 1), new Promise((r) => { go = () => r([401, { error: "bad_login" }]); })) : null));
  const form = $("#loginForm");
  form.innerHTML = '<input id="loginUser" value="u"><input id="loginPass" type="password" value="p"><p id="loginError" hidden></p><button type="submit" class="login-submit">Go</button>';
  $("#loginPass").select = () => {};
  t.after(() => { form.innerHTML = ""; });
  const first = fire(form, "submit");
  fire(form, "submit"); // Enter, twice
  await settle();
  assert.equal(tries, 1);
  const b = $(".login-submit");
  assert.ok(b.classList.contains("is-busy"));
  go(); await first;
  assert.equal($("#loginError").hidden, false);
  assert.ok(!b.classList.contains("is-busy"));
  const second = fire(form, "submit"); await settle();
  assert.equal(tries, 2);
  go(); await second;
});
