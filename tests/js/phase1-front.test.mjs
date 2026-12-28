// Phase 1, shared front end (decision 0052): a changed form asks before it is left, the session that ends keeps the
// screen, two users on one record, and how errors are shown. The real screens on a small page (minidom.mjs).
// Run from the PowerERP folder: node --test tests/js/phase1-front.test.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test, { mock } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

import { fire, openPage, withHistory } from "./minidom.mjs";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = {};
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
const kept = new Map();
globalThis.sessionStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v), removeItem: (k) => kept.delete(k) };
const page = openPage();
page.doc.body.innerHTML = `<div class="layout"><aside id="sideNav"><nav id="sidebar"></nav></aside><div id="mainCol">
  <button data-lang="fr"></button><a id="userLink"><span id="userAvatar"></span><span id="userName"></span></a><button id="logoutBtn"></button><main id="view"></main></div></div>
  <div id="login" hidden><form id="loginForm"><input id="loginUser"><input id="loginPass" type="password"><p id="loginError" hidden></p></form></div><div id="toasts"></div>`;
const moves = withHistory(page, ["#/"]);
location.reload = () => { reloads += 1; };
let reloads = 0;
let on = () => null, sent = [];
globalThis.fetch = async (url, opts = {}) => {
  const method = opts.method || "GET", body = opts.body ? JSON.parse(opts.body) : undefined;
  const call = { url: String(url), method, body, headers: opts.headers };
  sent.push(call);
  let r = await on(call);
  if (r === "down") throw new TypeError("Failed to fetch");
  if (!r) r = call.url.includes("help/toc") ? [200, { screens: [] }] : call.url.includes("lookups/") ? [200, []] : [200, {}];
  const data = JSON.parse(JSON.stringify(r[1]));
  return { ok: r[0] < 400, status: r[0], json: async () => data };
};
const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "crm.js", "admin.js"]) await load("resources/" + f);
const core = await load("core.js");
const S = await load("state.js");
const { num } = core;
const { RES } = await load("registry.js");
const { route } = await load("router.js");
const L = await load("login.js");
const { changeTracker, differences, sameValue } = await load("changes.js");
page.win.addEventListener("hashchange", S.onMove(route)); // as main.js

const $ = (s) => page.doc.querySelector(s);
const settle = async () => { for (let i = 0; i < 15; i++) await new Promise((r) => setTimeout(r, 0)); };
const type = (s, v) => { const e = $(s); assert.ok(e, s); e.focus(); e.value = v; fire(e, e.localName === "select" ? "change" : "input"); fire(e, "change"); };
const click = async (s) => { const e = $(s); assert.ok(e, s); fire(e, "click"); await settle(); };
const go = async (hash) => { location.hash = hash; await settle(); };
const asks = () => { const d = $(".app-dialog"); return d ? d.querySelector("h2").textContent : null; };
const saves = () => sent.filter((c) => c.method !== "GET" && !c.url.includes("/calc"));
const ADMIN = { id: 1, username: "ana", name: "Ana", email: "ana@example.com", role: "admin", isAdmin: true, permissions: [] };

async function open(t, hash, answer, user = ADMIN) {
  on = answer || (() => null);
  S.setUser(user);
  S.clearLookups();
  await go("#/account");
  sent = [];
  await go(hash);
  t.after(async () => {
    S.letLeave();
    document.querySelectorAll(".app-dialog-host").forEach((d) => d.remove());
    document.querySelectorAll("[inert]").forEach((d) => d.removeAttribute("inert"));
    $("#toasts").innerHTML = "";
    on = () => null;
    S.setUser(ADMIN);
    await go("#/account");
    core.setApiContext(null);
    core.setLangValue("en");
  });
}
const CAT = { cCode: "C1", cDescFR: "Vis", cDescEN: "Screws", lActive: true };
const category = (rec = CAT, more = () => null) => (c) => more(c) || (/categories\/C1$/.test(c.url) ? [200, c.method === "PUT" ? c.body : rec] : /api\/categories\?/.test(c.url) ? [200, { items: [], total: 0, page: 1, size: 25 }] : null);
const FORM = "#/inv/categories/C1";
const INVOICE = {
  iNo: 5, iVersion: 3, cType: "invoice", cStatus: "draft", cCustomer: "CLI1", cCustomerName: "Client", dDate: "2026-12-01", cCustomerPO: "PO-1", cNotes: "", taxes: [],
  lines: [{ cProduct: "P1", cDescription: "Jam", dQty: "2.00", cUOM: "UN", dPrice: "5.00", dDiscountPct: "", dNetPrice: "5.00", dAmount: "10.00", cGL: "4000" }],
};
// The sales invoices of a server that checks the version, as powererp/modules/sales does
function invoices(more = () => null) {
  const db = { ...structuredClone(INVOICE) };
  const answer = (c) => {
    const own = more(c, db);
    if (own) return own;
    if (/sales-invoices\/5\/calc$/.test(c.url)) { const { iVersion, ...rest } = c.body; return [200, { ...rest, lines: rest.lines.map((l) => ({ ...l, dPrice: l.dPrice || "5.00" })) }]; }
    if (/sales-invoices\/5$/.test(c.url)) {
      if (c.method !== "PUT") return [200, db];
      if (c.body.iVersion !== undefined && c.body.iVersion !== db.iVersion) return [409, { error: "stale_version", field: "iVersion", detail: String(db.iVersion) }];
      Object.assign(db, c.body, { iVersion: db.iVersion + 1 });
      return [200, db];
    }
    return /sales-invoices\?/.test(c.url) ? [200, { items: [], total: 0, page: 1, size: 25 }] : null;
  };
  return { db, answer };
}
const BILL = "#/sales/invoices/5";

// ------------------------------------------------------------------ what counts as a change
test("changes: a value typed back, an empty one, another way to write the number are no change", () => {
  assert.ok(sameValue(null, "") && sameValue(undefined, false) && sameValue(1, "1") && sameValue("12.50", "12,5", true));
  assert.ok(!sameValue("1.0", "1") && !sameValue("", "0", true) && !sameValue("2026-12-01", "2026-12-02") && !sameValue([1], [2]));
  const c = changeTracker();
  const m = { a: "x", n: "12.50", lines: [{ q: "1.00", p: "" }] };
  c.start(m);
  m.total = "99"; m.lines[0].p = "5"; // calculated, filled: not the user
  assert.equal(c.dirty(m), false);
  m.a = "y"; c.field("a");
  assert.equal(c.dirty(m), true);
  m.a = "x";
  assert.equal(c.dirty(m), false);
  m.lines[0].q = "2"; c.cell(m.lines[0], "q", true);
  assert.equal(c.dirty(m), true);
  m.lines[0].q = "1"; // "1" is "1.00"
  assert.equal(c.dirty(m), false);
  const extra = {}; m.lines.push(extra); c.added(extra);
  assert.equal(c.dirty(m), false, "an empty line added holds nothing to lose");
  extra.q = "3"; c.cell(extra, "q", true);
  assert.equal(c.dirty(m), true);
  m.lines.pop(); c.removed("lines", extra);
  assert.equal(c.dirty(m), false);
  const res = { ...m, lines: [{ q: "7", p: "" }] }; // the server's answer: its lines are other objects
  m.lines[0].q = "7"; c.cell(m.lines[0], "q", true);
  c.carry({ lines: m.lines }, res);
  assert.equal(c.dirty(res), true, "a typed line is still changed after a calculation");
  c.start(res);
  c.removed("lines", res.lines.pop());
  assert.equal(c.dirty(res), true, "a line of the record removed");
});

test("differences: the fields and the cells that differ, or the number of lines", () => {
  const col = (f, numeric = false) => ({ f, l: f.toUpperCase(), numeric, show: (v) => String(v || "-") });
  const run = (a, b) => differences([col("x"), col("n", true)], [{ key: "lines", title: "Lines", cols: [col("q", true)] }], a, b, (n) => n + " lines");
  assert.deepEqual(run({ x: "a", n: "1.0", lines: [{ q: "1" }, { q: "2" }] }, { x: "", n: "1", lines: [{ q: "1.00" }, { q: "3" }] }),
    [{ label: "X", mine: "a", theirs: "-" }, { label: "Lines 2, Q", mine: "2", theirs: "3" }]);
  assert.deepEqual(run({ lines: [{}] }, { lines: [] }), [{ label: "Lines", mine: "1 lines", theirs: "0 lines" }]);
});

test("changes: a number field emptied (parseInt gives NaN) is empty", () => {
  assert.ok(sameValue(NaN, "") && sameValue(null, NaN, true) && !sameValue(NaN, "0", true));
});

test("changes: what is typed after the sending is still a change once saved", () => {
  const c = changeTracker();
  const m = { a: "x", b: "x", lines: [{ q: "1" }, { q: "2" }] };
  c.start(m);
  m.a = "y"; c.field("a");
  m.lines[0].q = "5"; c.cell(m.lines[0], "q", true);
  const extra = { q: "9" }; m.lines.push(extra); c.added(extra);
  const sending = c.sending(m);
  sending(m, null);
  assert.equal(c.dirty(m), false, "all of it was sent");
  for (const change of [() => { m.b = "z"; c.field("b"); }, () => { m.lines[0].q = "6"; }, () => c.removed("lines", m.lines.pop())]) {
    c.start(m);
    m.lines[0].q = "7"; c.cell(m.lines[0], "q", true);
    const sent = c.sending(m);
    change();
    sent(m, null);
    assert.equal(c.dirty(m), true, String(change));
  }
  const n = { lines: [] }; c.start(n);
  const ln = { q: "1" }; n.lines.push(ln); c.added(ln);
  const sent = c.sending(n);
  c.removed("lines", n.lines.pop());
  sent(n, null);
  assert.equal(c.dirty(n), true, "a new line sent, then removed");
});

test("changes: an answer with another value of what is typed keeps the version read, until it is reloaded", () => {
  const c = changeTracker();
  const start = () => { const m = { iVersion: 3, a: "x", b: "1", lines: [{ q: "1" }] }; c.start(m); return m; };
  let m = start();
  m.a = "mine"; c.field("a");
  m = c.rebase({ ...m, a: "x", b: "2", iVersion: 4 }, m);
  assert.deepEqual([m.a, m.b, m.iVersion], ["mine", "2", 4], "another field: nothing of theirs is lost");
  m = c.rebase({ ...m, a: "theirs", iVersion: 5 }, m);
  assert.deepEqual([m.a, m.iVersion], ["mine", 4]);
  m = c.rebase({ ...m, a: "theirs", iVersion: 6 }, m);
  assert.equal(m.iVersion, 4, "also after a second action");
  m = start();
  m.lines[0].q = "8"; c.cell(m.lines[0], "q", true);
  m = c.rebase({ ...m, lines: [{ q: "1" }, { q: "2" }], iVersion: 4 }, m);
  assert.deepEqual([m.lines.length, m.iVersion], [1, 3], "a grid is kept whole");
});

// ------------------------------------------------------------------ 1. leaving a changed form
test("a changed form: a link asks; Stay keeps the values and the address, Leave goes on", async (t) => {
  await open(t, FORM, category());
  type("#f-cDescEN", "Bolts");
  await go("#/inv/warehouses");
  assert.equal(asks(), "Leave without saving?");
  assert.equal(location.hash, FORM);
  await click(".app-dialog [data-dlg-cancel]");
  assert.equal($("#f-cDescEN").value, "Bolts");
  assert.equal(location.hash, FORM);
  await go("#/inv/categories"); // Cancel is a link to the list
  fire($(".app-dialog"), "submit"); await settle();
  assert.equal(location.hash, "#/inv/categories");
  assert.equal($("#f-cDescEN"), null);
});

test("a changed form: browser Back asks and the history is as before; reloading the page asks too", async (t) => {
  await open(t, FORM, category());
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false, "untouched");
  type("#f-cDescEN", "Bolts");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, true);
  const at = moves.at();
  moves.back(); await settle();
  assert.ok(asks());
  assert.equal(moves.at(), at);
  await click(".app-dialog [data-dlg-cancel]");
  assert.equal($("#f-cDescEN").value, "Bolts");
});

test("a changed form: another branch and signing out ask before anything is sent", async (t) => {
  await open(t, FORM, category());
  type("#f-cDescEN", "Bolts");
  const leaving = S.mayLeave(); // what the company / branch panel calls first (context.js)
  await settle();
  assert.ok(asks());
  await click(".app-dialog [data-dlg-cancel]");
  assert.equal(await leaving, false);
  await click("#logoutBtn");
  assert.ok(asks());
  assert.equal(sent.some((c) => c.url.includes("auth/logout")), false);
  await click(".app-dialog [data-dlg-cancel]");
  assert.equal($("#f-cDescEN").value, "Bolts");
});

test("another language draws the changed form again with what is typed: nothing to ask, still a change", async (t) => {
  await open(t, FORM, category());
  type("#f-cDescEN", "Bolts");
  L.setLang("fr"); await settle();
  assert.match($("#saveBtn").textContent, /Enregistrer/);
  assert.equal($("#f-cDescEN").value, "Bolts");
  assert.equal(asks(), null);
  await go("#/inv/warehouses");
  assert.equal(asks(), "Quitter sans enregistrer?");
});

test("no question: an untouched form, a value typed back, a new form with its defaults, a saved one", async (t) => {
  await open(t, FORM, category());
  type("#f-cDescEN", "Bolts");
  type("#f-cDescEN", "Screws");
  await go("#/inv/categories");
  assert.equal(asks(), null);
  await go("#/sales/invoices/new");
  assert.ok($("#f-dDate").value, "a default");
  await go("#/inv/categories");
  assert.equal(asks(), null);
  await go(FORM);
  type("#f-cDescEN", "Bolts");
  await click("#saveBtn");
  assert.equal(asks(), null);
  assert.equal(location.hash, "#/inv/categories");
  assert.deepEqual(saves().map((c) => c.method), ["PUT"]);
});

test("no question on a record that is only read", async (t) => {
  await open(t, FORM, category(), { ...ADMIN, isAdmin: false, permissions: ["inv.setup:view"] });
  assert.equal($("#saveBtn"), null, "read only");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false);
  await go("#/account");
  assert.equal(asks(), null);
});

test("a calculation of the server is no change; a line typed is one, also after the calculation", async (t) => {
  const s = invoices((c) => (/\/calc$/.test(c.url) ? [200, { ...c.body, cNotes: c.body.cNotes, dTotal: "11.50", lines: c.body.lines.map((l) => ({ ...l, dPrice: "5.75", dAmount: "11.50" })) }] : null));
  await open(t, BILL, s.answer);
  type("#f-dDate", "2026-12-02"); await settle(); // priced again
  type("#f-dDate", "2026-12-01"); await settle();
  assert.equal($('[data-lf="dPrice"]').value, "5.75");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false);
  type('[data-lf="dQty"]', "3"); await settle();
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, true);
});

// ------------------------------------------------------------------ 2. the session ends
const dead = { on: false };
const session = (inner) => (c) => (c.url.includes("auth/login") ? (dead.on = false, [200, dead.as || ADMIN]) : dead.on ? [401, { error: "unauthorized" }] : c.url.includes("auth/me") ? [200, dead.as || ADMIN] : inner(c));

test("the session ends on Save: the values stay under a sign-in box, nothing is sent again, Save works after", async (t) => {
  Object.assign(dead, { on: false, as: null });
  await open(t, FORM, session(category()));
  core.setApiContext({ companyId: 7, branchId: 8 });
  type("#f-cDescEN", "Bolts");
  dead.on = true;
  await click("#saveBtn");
  assert.equal(asks(), "Your session has ended");
  assert.equal($("#f-cDescEN").value, "Bolts");
  assert.ok($(".layout").hasAttribute("inert"), "the page behind is out of reach");
  assert.equal($("#login").hidden, true);
  assert.equal($("#againUser").value, "ana");
  const esc = fire($("#againPass"), "keydown", { key: "Escape" }).event;
  assert.ok(esc.defaultPrevented && asks(), "Esc does not close it");
  $("#againPass").value = "pw";
  fire($(".signin-again form"), "submit"); await settle();
  assert.equal(asks(), null);
  assert.ok(!$(".layout").hasAttribute("inert"));
  assert.equal($("#f-cDescEN").value, "Bolts");
  assert.equal(saves().filter((c) => c.method === "PUT").length, 1, "the refused save is not sent again");
  assert.equal(sent.find((c) => c.url.includes("auth/me")).headers["X-Branch"], "8", "the same branch");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, true, "still not saved");
  await click("#saveBtn");
  assert.equal(saves().filter((c) => c.method === "PUT").length, 2);
  assert.equal(location.hash, "#/inv/categories");
});

test("the session ends: a wrong password is said in the box; somebody else signing in reloads the page", async (t) => {
  Object.assign(dead, { on: false, as: null });
  let wrong = true;
  const inner = session(category());
  await open(t, FORM, (c) => (c.url.includes("auth/login") && wrong ? [401, { error: "bad_login" }] : inner(c)));
  core.setApiContext({ companyId: 7, branchId: 8 });
  type("#f-cDescEN", "Bolts");
  dead.on = true;
  await click("#saveBtn");
  $("#againPass").value = "no";
  fire($(".signin-again form"), "submit"); await settle();
  assert.match($("#againError").textContent, /Wrong username or password/);
  assert.equal(document.querySelectorAll(".signin-again").length, 1);
  wrong = false;
  dead.as = { ...ADMIN, id: 2, username: "bob" };
  $("#againUser").value = "bob"; $("#againPass").value = "pw";
  reloads = 0;
  fire($(".signin-again form"), "submit"); await settle();
  assert.equal(reloads, 1);
  assert.equal(location.hash, "#/");
  assert.equal(core.apiContext, null, "the company of the previous user is forgotten");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false, "the reload asks nothing");
  dead.as = null;
});

test("the session ends: the sign-in is sent without the company of the tab; a company lost meanwhile starts over", async (t) => {
  Object.assign(dead, { on: false, as: null });
  let lost = false;
  const inner = session(category());
  await open(t, FORM, (c) => (lost && c.headers["X-Company"] ? [403, { error: "context_forbidden" }] : inner(c)));
  core.setApiContext({ companyId: 7, branchId: 8 });
  type("#f-cDescEN", "Bolts");
  dead.on = true;
  await click("#saveBtn");
  lost = true;
  reloads = 0;
  $("#againPass").value = "pw";
  fire($(".signin-again form"), "submit"); await settle();
  const login = sent.find((c) => c.url.includes("auth/login"));
  assert.equal(login.headers["X-Company"], undefined);
  assert.equal(login.headers["X-Branch"], undefined);
  assert.equal(asks(), null, "signed in");
  assert.equal(reloads, 1);
  assert.equal(core.apiContext, null);
  assert.equal(location.hash, "#/");
  assert.equal(sent.filter((c) => c.url.includes("auth/me")).length, 1, "the screen behind is not switched");
});

test("the session ends while a list opens: signed in again, the list is read again", async (t) => {
  Object.assign(dead, { on: false, as: null });
  await open(t, "#/account", session(category()));
  dead.on = true;
  await go("#/inv/categories");
  assert.equal(asks(), "Your session has ended");
  $("#againPass").value = "pw";
  fire($(".signin-again form"), "submit"); await settle();
  assert.ok($("#q"), "the list");
});

test("a 401 of a call sent before the sign-in does not open the box again; nobody signed in: the sign-in page", async (t) => {
  await open(t, "#/account");
  let late;
  on = () => new Promise((r) => { late = () => r([401, { error: "unauthorized" }]); });
  const call = core.api("x").catch((e) => e);
  core.newSession();
  late();
  assert.equal((await call).status, 401);
  assert.equal(asks(), null);
  S.setUser(null);
  on = () => [401, { error: "unauthorized" }];
  await core.api("x").catch(() => {}); await settle();
  assert.equal(asks(), null);
  assert.equal($("#login").hidden, false);
  $("#login").hidden = true;
  S.setView(null);
});

test("a creation sends an Idempotency-Key when the resource asks: the same for the same body, also signed in again", async (t) => {
  Object.assign(dead, { on: false, as: null });
  t.after(() => { delete RES.categories.idempotentCreate; });
  let answer = "down";
  const create = (c) => (c.method === "POST" && /api\/categories$/.test(c.url) ? answer || [201, c.body] : null);
  await open(t, "#/inv/categories/new", session(category(CAT, create)));
  const keys = () => sent.filter((c) => c.method === "POST" && /api\/categories$/.test(c.url)).map((c) => c.headers["Idempotency-Key"]);
  type("#f-cCode", "C1");
  type("#f-cDescFR", "Vis");
  type("#f-cDescEN", "Screws");
  await click("#saveBtn");
  assert.deepEqual(keys(), [undefined], "only a resource that declares it");
  RES.categories.idempotentCreate = true;
  await click("#saveBtn"); // no answer
  dead.on = true;
  await click("#saveBtn"); // the session ended
  $("#againPass").value = "pw";
  fire($(".signin-again form"), "submit"); await settle();
  await click("#saveBtn");
  const [, a, b, d] = keys();
  assert.match(a, /^[0-9a-f-]{36}$/);
  assert.deepEqual([b, d], [a, a]);
  type("#f-cDescEN", "Bolts");
  answer = null;
  await click("#saveBtn");
  const last = keys().at(-1);
  assert.ok(last && last !== a, "another body, another key");
  await go("#/inv/categories/new");
  type("#f-cCode", "C1");
  type("#f-cDescFR", "Vis");
  type("#f-cDescEN", "Bolts");
  await click("#saveBtn");
  assert.equal(new Set(keys().slice(1)).size, 3, "another record, another key");
});

// ------------------------------------------------------------------ 3. two users on one record
test("a save sends the version read; refused, the box lists what differs; Stay keeps the values, Reload takes theirs", async (t) => {
  const s = invoices();
  await open(t, BILL, s.answer);
  type("#f-cNotes", "mine");
  type('[data-lf="dQty"]', "3"); await settle();
  Object.assign(s.db, { iVersion: 4, cNotes: "theirs <b>" });
  await click("#saveBtn");
  const put = saves().find((c) => c.method === "PUT");
  assert.equal(put.body.iVersion, 3, "also after a calculation that does not answer the version");
  assert.equal(asks(), "Someone else changed this record");
  const rows = $(".stale-diff tbody").querySelectorAll("tr").map((r) => [...r.children].map((c) => c.textContent));
  assert.deepEqual(rows, [["Notes", "mine", "theirs <b>"], ["Lines 1, Quantity", "3.00", "2.00"]]);
  await click(".app-dialog [data-dlg-cancel]");
  assert.equal($("#f-cNotes").value, "mine");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, true);
  await click("#saveBtn");
  assert.ok(asks(), "saving again overwrites nothing");
  assert.equal(s.db.cNotes, "theirs <b>");
  fire($(".app-dialog"), "submit"); await settle();
  assert.equal($("#f-cNotes").value, "theirs <b>");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false);
  type("#f-cNotes", "mine again");
  await click("#saveBtn");
  assert.equal(s.db.cNotes, "mine again");
  assert.equal(asks(), null);
});

test("an action refused for the version asks the same; one refused after its own save does not block the next save", async (t) => {
  const s = invoices((c) => (/\/5\/post$/.test(c.url) ? [422, { error: "no_stock", field: "lines" }] : null));
  await open(t, BILL, s.answer);
  type("#f-cNotes", "mine");
  await click('[data-action="post"]');
  fire($(".app-dialog"), "submit"); await settle(); // "Post": saved (version 4), then refused
  assert.equal(s.db.iVersion, 4);
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false, "saved by the action");
  type("#f-cNotes", "mine 2");
  s.db.iVersion = 9;
  await click('[data-action="check"]');
  assert.equal(asks(), "Someone else changed this record");
  await click(".app-dialog [data-dlg-cancel]");
  s.db.iVersion = 4;
  await click("#saveBtn");
  assert.equal(asks(), null, "the version of the action's own save was taken");
  assert.equal(s.db.cNotes, "mine 2");
});

test("an action that does not save the form keeps what is typed over its answer", async (t) => {
  const who = { id: 4, username: "bob", name: "Bob", email: "b@example.com", role: "admin", active: true, locked: true, hasPassword: true };
  await open(t, "#/admin/users/4", (c) => (/users\/4\/unlock$/.test(c.url) ? [200, { ...who, locked: false }] : /users\/4$/.test(c.url) ? [200, who] : null));
  type("#f-name", "Robert");
  await click('[data-action="unlock"]');
  assert.equal($('[data-action="unlock"]'), null, "the answer is taken");
  assert.equal($("#f-name").value, "Robert");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, true);
});

// the answer of a call is held until release()
const held = () => { let release; const gate = new Promise((r) => { release = r; }); return { gate, release }; };
const COUNT = { iNo: 3, cStatus: "Draft", cWarehouse: "W1", dDate: "2026-12-01", cDescription: "", lines: [{ cProduct: "P1", cLocation: "A", dQtyExpected: "2", dQtyCounted: "2", dDiff: "0" }] };

test("typed while an action saves then posts: kept over the answer, still a change; a stock count has no version", async (t) => {
  let db = structuredClone(COUNT);
  const put = held(), post = held();
  let refused = false;
  await open(t, "#/inv/counts/3", (c) => {
    if (c.method === "PUT") { db = { ...db, ...c.body }; return put.gate.then(() => [200, db]); }
    if (/generate$/.test(c.url)) return refused ? [422, { error: "no_stock" }] : post.gate.then(() => [200, db]);
    return /counts\/3$/.test(c.url) ? [200, db] : null;
  });
  type("#f-cDescription", "sent");
  await click('[data-action="generate"]');
  fire($(".app-dialog"), "submit"); await settle();
  type("#f-cDescription", "later");
  put.release(); await settle();
  type('[data-lf="dQtyCounted"]', "5");
  post.release(); await settle();
  assert.equal(db.cDescription, "sent");
  assert.equal($("#f-cDescription").value, "later");
  assert.equal(num($('[data-lf="dQtyCounted"]').value), 5);
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, true);
  refused = true;
  await click('[data-action="generate"]');
  fire($(".app-dialog"), "submit"); await settle();
  assert.equal(db.cDescription, "later");
  assert.equal(fire(page.win, "beforeunload").event.defaultPrevented, false, "saved, then refused: nothing left to save");
});

test("typed while the record is being posted: the posted record is shown, and the user is told", async (t) => {
  const post = held();
  const s = invoices((c, db) => (/\/5\/post$/.test(c.url) ? post.gate.then(() => [200, Object.assign(db, { cStatus: "posted", iVersion: 5 })]) : null));
  await open(t, BILL, s.answer);
  await click('[data-action="post"]');
  fire($(".app-dialog"), "submit"); await settle();
  type("#f-cNotes", "too late");
  post.release(); await settle();
  assert.equal($("#saveBtn"), null);
  assert.ok(!$("#view").innerHTML.includes("too late"));
  assert.match($("#toasts").textContent, /what you typed in the meantime was not saved/);
});

test("closing a nonconformance sends what is typed: it is saved, no message; typed meanwhile, the message", async (t) => {
  let db = { iNo: 2, cStatus: "open", dDate: "2026-12-01", cSource: "internal", cSeverity: "minor", cDisposition: "rework", cDescription: "Broken", cCause: "", dQty: "1", history: [] };
  let gate = null;
  await open(t, "#/qa/nonconformances/2", (c) => {
    if (/\/2\/close$/.test(c.url)) { db = { ...db, ...c.body, dQty: "2.0000", cStatus: "closed" }; return gate ? gate.then(() => [200, db]) : [200, db]; }
    return /nonconformances\/2$/.test(c.url) ? [200, db] : null;
  });
  const close = async () => { await click('[data-action="close"]'); fire($(".app-dialog"), "submit"); await settle(); };
  type("#f-cCause", "Bad seal");
  type("#f-dQty", "2");
  await close();
  assert.equal(db.cCause, "Bad seal");
  assert.equal($("#saveBtn"), null, "closed");
  assert.doesNotMatch($("#toasts").textContent, /not saved/);
  db = { ...db, cStatus: "open" };
  await go("#/account");
  await go("#/qa/nonconformances/2");
  const h = held(); gate = h.gate;
  type("#f-cCause", "Sent");
  await close();
  type("#f-cCause", "Later");
  h.release(); await settle();
  assert.match($("#toasts").textContent, /what you typed in the meantime was not saved/);
});

test("changes: what an answer does not hold, line by line", () => {
  const c = changeTracker();
  const m = { lines: [{ q: "1", amt: "1" }] };
  c.start(m);
  m.lines[0].q = "2"; c.cell(m.lines[0], "q", true);
  const extra = {}; m.lines.push(extra); c.added(extra);
  assert.equal(c.missing(m, { lines: [{ q: "2.00", amt: "9" }] }), false, "an amount calculated, an empty line left out");
  assert.equal(c.missing(m, { lines: [{ q: "1", amt: "1" }] }), true);
  assert.equal(c.missing(m, { lines: [] }), true);
});

test("an action answers another value of the field being typed: the next save is refused, theirs is not lost", async (t) => {
  let db = { id: 4, iVersion: 3, username: "bob", name: "Bob", email: "b@example.com", role: "admin", active: true, locked: true, hasPassword: true };
  await open(t, "#/admin/users/4", (c) => {
    if (/users\/4\/unlock$/.test(c.url)) return [200, (db = { ...db, locked: false, name: "Theirs", iVersion: 5 })];
    if (!/users\/4$/.test(c.url)) return null;
    if (c.method !== "PUT") return [200, db];
    return c.body.iVersion === db.iVersion ? [200, (db = { ...db, ...c.body })] : [409, { error: "stale_version", field: "iVersion", detail: "5" }];
  });
  type("#f-name", "Robert");
  await click('[data-action="unlock"]');
  assert.equal($("#f-name").value, "Robert");
  await click("#saveBtn");
  assert.equal(asks(), "Someone else changed this record");
  assert.equal(db.name, "Theirs");
});

// ------------------------------------------------------------------ 4. errors
test("a refused field: its input is marked and described by the error, until it is right", async (t) => {
  await open(t, FORM, category(CAT, (c) => (c.method === "PUT" ? [422, { error: "too_long", field: "cDescEN" }] : null)));
  assert.equal($("#f-cDescEN").hasAttribute("aria-invalid"), false);
  type("#f-cDescEN", "Bolts");
  await click("#saveBtn");
  const el = $("#f-cDescEN");
  assert.equal(el.getAttribute("aria-invalid"), "true");
  assert.ok($("#" + el.getAttribute("aria-describedby")).textContent.length > 3);
  assert.equal(el.value, "Bolts");
});

test("a toast of an error stays 8 s and can be closed; the others are as before", async (t) => {
  t.after(() => { mock.timers.reset(); $("#toasts").innerHTML = ""; });
  $("#toasts").innerHTML = "";
  mock.timers.enable({ apis: ["setTimeout"] });
  core.toast("Bad", "error");
  core.toast("Good", "success");
  mock.timers.tick(3300);
  assert.equal($("#toasts").textContent, "Bad");
  mock.timers.tick(4600);
  assert.equal($("#toasts").textContent, "Bad");
  mock.timers.tick(200);
  assert.equal($("#toasts").children.length, 0);
  core.toast("Bad", "error");
  assert.equal($(".toast-close").getAttribute("aria-label"), "Close");
  fire($(".toast-close"), "click");
  assert.equal($("#toasts").children.length, 0);
});

test("a list that cannot load says why and can be asked again, when it opens and while it is filtered", async (t) => {
  let down = true;
  await open(t, "#/inv/categories", (c) => (c.url.includes("api/categories?") && down ? "down" : category()(c)));
  assert.match($("#view").textContent, /server cannot be reached/);
  down = false;
  await click("[data-retry]");
  assert.ok($("#listSort") || $("#q"));
  down = true;
  fire($("th[data-sort]") || $("#q"), $("th[data-sort]") ? "click" : "input");
  await new Promise((r) => setTimeout(r, 300)); await settle();
  assert.match($(".table-wrap").textContent, /server cannot be reached/);
  assert.ok($("#q"), "the search stays");
  down = false;
  await click("[data-retry]");
  assert.equal($("[data-retry]"), null);
});

test("no network on Save: said so, the values stay", async (t) => {
  await open(t, FORM, category(CAT, (c) => (c.method === "PUT" ? "down" : null)));
  type("#f-cDescEN", "Bolts");
  await click("#saveBtn");
  assert.match($("#toasts").textContent, /server cannot be reached/);
  assert.equal($("#f-cDescEN").value, "Bolts");
  assert.equal($("#saveBtn").disabled, false);
});

test("the errors of the last attempt are cleared when an action starts", async (t) => {
  let refuse = true;
  const s = invoices((c, db) => (/\/5\/post$/.test(c.url) ? (refuse ? [422, { error: "invalid_value", field: "cNotes", detail: "line 1: dPrice" }] : [200, { ...db, cStatus: "posted" }]) : null));
  await open(t, BILL, s.answer);
  const post = async () => { await click('[data-action="post"]'); fire($(".app-dialog"), "submit"); await settle(); };
  await post();
  assert.ok($("#f-cNotes-err"));
  assert.match($("#toasts").textContent, /\(line 1: Unit price\)/);
  refuse = false;
  await post();
  assert.equal($("#f-cNotes-err"), null);
});

test("a credit note posted says so; an invoice says invoice", () => {
  const post = RES.salesinvoices.actions.find((a) => a.id === "post");
  assert.equal(window.ERP_I18N.fr[post.doneOf({ cType: "credit" })], "Note de crédit comptabilisée");
  assert.equal(post.doneOf({ cType: "invoice" }), post.done);
  assert.ok(window.ERP_I18N.en["sales.post.doneCredit"]);
});

test("the details of the errors are in words, in both languages", () => {
  const { detailWords } = core;
  try {
    core.setLangValue("fr");
    assert.equal(detailWords("line 1: dPrice"), "ligne 1 : Prix unitaire");
    assert.equal(detailWords("line 2: qty 1 > 0"), "ligne 2 : quantité 1, reste 0 à facturer");
    assert.equal(detailWords("line 1: price / PO 0.0012 (8.33 %); line 2: qty 1.5 > 0"), "ligne 1 : prix différent du bon de commande (0,0012) : 8,33 %; ligne 2 : quantité 1,5, reste 0 à facturer");
    assert.equal(detailWords("line 3: dDiscountPct 0-100"), "ligne 3 : Escompte % de 0 à 100");
    assert.equal(detailWords("line 1: P-1 10 > 5"), "ligne 1 : P-1 10, maximum 5");
    core.setLangValue("en");
    assert.equal(detailWords("line 1: dPrice"), "line 1: Unit price");
    assert.equal(detailWords("line 2: qty 1 > 0"), "line 2: quantity 1, 0 left to invoice");
    // what is not known stays as it was sent
    for (const s of ["PAPCEN", "990", "2026-12-01", "line 1: 700101 (SUP)"]) assert.equal(detailWords(s), s);
  } finally { core.setLangValue("en"); }
});

test("the count of one line agreeing is singular", () => {
  try {
    core.setLangValue("fr");
    assert.match(core.t("inv.match.allOk", { n: 1, tol: "2" }), /la ligne concorde/);
    assert.match(core.t("inv.match.allOk", { n: 2, tol: "2" }), /les 2 lignes/);
    assert.match(core.t("inv.match.summary", { n: 1, ok: 0, b: 1, tol: "2" }), /la ligne ne concorde pas/);
  } finally { core.setLangValue("en"); }
});

test("the reason written by the ERP on a lot is in the user's language", async () => {
  const { lotReason } = await load("screens/lots.js");
  try {
    core.setLangValue("fr");
    for (const [code, words] of [["use_as_is", "use as is"], ["rework", "rework"], ["scrap", "scrap"], ["return_supplier", "return to supplier"]]) {
      assert.ok(window.ERP_I18N.fr["qa.nc.disp." + code], code);
      assert.equal(lotReason(`NC 4 closed: ${words}`), `NC 4 fermée : ${window.ERP_I18N.fr["qa.nc.disp." + code]}`);
    }
    assert.equal(lotReason("NC 4 closed: use as is; held for NC 5"), `NC 4 fermée : ${window.ERP_I18N.fr["qa.nc.disp.use_as_is"]}; retenu pour la NC 5`);
    assert.equal(lotReason("NC 4 closed: my own words"), "NC 4 closed: my own words");
    assert.equal(lotReason(""), "");
  } finally { core.setLangValue("en"); }
});
