// The dashboard (decision 0046 D4, static/js/screens/dashboard.js): each block only when the server sent it, the main
// currency first and never a sum of two, no invented percentage, a failure of the sales route that leaves the rest,
// "Done" in one click, no motion on a redraw. Run from the PowerERP folder: node --test tests/js/*.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test, { afterEach, beforeEach } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

import { fire, openPage } from "./minidom.mjs";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, removeEventListener() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { hash: "#/" };
globalThis.history = { replaceState() {} };
const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "sales.js", "crm.js"]) await load("resources/" + f);
const core = await load("core.js");
const S = await load("state.js");
const D = await load("screens/dashboard.js");
const I = window.ERP_I18N;

const SCREENS = ["crm.pipeline:view", "crm.pipeline:create", "crm.activities:view", "crm.activities:edit", "sales.invoices:view", "sales.quotes:view", "sales.quotes:create"];
const REP = { username: "mbenali", name: "Mina <b>Benali</b>", isAdmin: false, permissions: SCREENS };
const act = (id, over = {}) => ({ id, cResModel: "crm_leads", iResId: 3, cType: "call", cSummary: `Call <${id}>`, dDeadline: "2026-12-24", cStatus: "open", cState: "overdue",
  record: { iNo: 3, cName: "Deal <3>", cType: "opportunity" }, ...over });
const stage = (cCode, over = {}) => ({ cCode, cDescFR: cCode + " fr", cDescEN: cCode, lWon: false, lActive: true, count: 0, totals: [], ...over });
const tot = (cCurrency, dRevenue, dWeighted = "0.00") => ({ cCurrency, dRevenue, dWeighted });
const MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"];
const months = (...byMonth) => MONTHS.map((cMonth, i) => ({ cMonth, totals: Object.entries(byMonth[i] || {}).map(([cCurrency, dAmount]) => ({ cCurrency, dAmount })) }));
const SALES = {
  pipeline: { count: 4, totals: [tot("CAD", "125000.00", "40000.00"), tot("USD", "9000.00", "900.00")],
    stages: [stage("NEW", { count: 3, totals: [tot("CAD", "100000.00"), tot("USD", "9000.00")] }), stage("PROPOSAL", { count: 1, totals: [tot("CAD", "25000.00")] }), stage("WON", { lWon: true })] },
  sales: { months: months({ CAD: "10.00" }, {}, { USD: "5.00" }, { CAD: "900.00" }, { CAD: "1000.00", USD: "50.00" }, { CAD: "1083.00", USD: "25.00" }) },
  myDay: { overdue: 1, today: 1, items: [act(1), act(2, { cState: "today", dDeadline: "2026-12-27" })] },
};
const SUMMARY = { suppliers: 6, activeSuppliers: 5, recentInvoices: [] };
const clone = (v) => JSON.parse(JSON.stringify(v));

let page, calls, answers, frames;
beforeEach(() => {
  page = openPage();
  frames = 0;
  page.win.requestAnimationFrame = globalThis.requestAnimationFrame = () => { frames += 1; return 1; };
  calls = [];
  answers = { "api/summary": () => [200, SUMMARY], "api/v1/dashboard/sales": () => [200, clone(SALES)] };
  globalThis.fetch = async (url, opts) => {
    calls.push(`${(opts && opts.method) || "GET"} ${url}`);
    const [status, data] = await (answers[url] || (() => [404, { error: "not_found" }]))();
    return { ok: status < 400, status, json: async () => data };
  };
  core.setLangValue("en");
  S.setUser(REP);
  S.nextNav();
});
afterEach(() => { page.restore(); S.setUser(null); });
const q = (s) => document.querySelector(s);
const qa = (s) => document.querySelectorAll(s);
const text = (s) => (q(s) ? q(s).textContent.replace(/[\s\u00a0\u202f]+/g, " ").trim() : null);
const open = async () => { const v = D.dashboardView(); await v.load(); v.render(); return v; };
const later = () => { let ok; const p = new Promise((r) => { ok = r; }); return { p, ok }; };
const settle = () => new Promise((r) => setTimeout(r, 5));

// ------------------------------------------------------------------ the rules
test("every text of the dashboard exists in French and English, with the same variables", () => {
  const src = readFileSync(join(STATIC, "js", "screens", "dashboard.js"), "utf-8");
  const keys = [...src.matchAll(/"((?:dash|crm|f|common|menu)\.[\w.]+)"/g)].map((m) => m[1]).filter((k) => !/^crm\.(pipeline|activities)$/.test(k));
  assert.ok(keys.length > 30);
  for (const k of keys) for (const l of ["en", "fr"]) assert.ok(k in I[l], `${l} ${k}`);
  const vars = (s) => [...s.matchAll(/\{\w+\}/g)].map(String).sort().join();
  for (const k of Object.keys(I.en).filter((x) => x.startsWith("dash."))) assert.equal(vars(I.fr[k] || ""), vars(I.en[k]), k);
});

test("a percentage only against a previous month above zero", () => {
  assert.equal(D.changeOf(110, 100), 0.1);
  assert.equal(D.changeOf(0, 100), -1);
  assert.equal(D.changeOf(100, 0), null);
  assert.equal(D.changeOf(100, -20), null); // more credit notes than sales
  assert.equal(D.pctText(0.083), "+8.3%");
  assert.equal(D.pctText(-0.5), "-50%");
  assert.equal(D.pctText(0.0001), "0%");
  core.setLangValue("fr");
  assert.match(D.pctText(0.083), /^\+8,3\s%$/);
});

test("the main currency comes first, the others stay in order, never added", () => {
  assert.equal(D.mainCurrency({}), "CAD");
  assert.equal(D.mainCurrency({ cCurrency: "EUR" }), "EUR");
  assert.deepEqual(D.mainFirst([tot("AUD", "1"), tot("CAD", "2"), tot("USD", "3")], "CAD").map((x) => x.cCurrency), ["CAD", "AUD", "USD"]);
  assert.deepEqual(D.seriesOf(SALES.sales.months, "CAD"), [{ cur: "CAD", values: [10, 0, 0, 900, 1000, 1083] }, { cur: "USD", values: [0, 0, 5, 0, 50, 25] }]);
  assert.deepEqual(D.seriesOf(months(), "CAD"), [{ cur: "CAD", values: [0, 0, 0, 0, 0, 0] }]);
  assert.deepEqual(D.seriesOf(months({ USD: "3.00" }), "CAD").map((s) => s.cur), ["USD"]); // no line of zeros nobody sold in
});

test("the line keeps zero in its scale, credit notes below it", () => {
  const up = D.linePoints([0, 50, 100]);
  assert.equal(up.points[0].y, up.zero);
  assert.ok(up.points[2].y < up.points[1].y && up.points[1].y < up.zero);
  const down = D.linePoints([100, -50]);
  assert.ok(down.points[1].y > down.zero);
  assert.ok(D.linePoints([0, 0]).points.every((p) => p.y === D.linePoints([0, 0]).zero && Number.isFinite(p.y)));
});

test("the funnel: one currency for the bars, the colors of the kanban, a won stage only with cards", () => {
  const f = D.funnelOf(SALES.pipeline.stages, "CAD");
  assert.equal(f.cur, "CAD");
  assert.deepEqual(f.rows.map((r) => [r.s.cCode, r.pct, r.color]), [["NEW", 100, "--stage-1"], ["PROPOSAL", 25, "--stage-2"]]);
  assert.deepEqual(f.rows[0].others.map((x) => x.cCurrency), ["USD"]);
  const seven = D.funnelOf([1, 2, 3, 4, 5, 6, 7].map((i) => stage("S" + i, { count: 1 })), "CAD");
  assert.equal(seven.cur, null); // no amount at all: the number of opportunities
  assert.equal(seven.rows[6].color, "--stage-1");
  assert.equal(seven.rows[6].pct, 100);
  assert.equal(D.funnelOf([stage("WON", { lWon: true, count: 1 })], "CAD").rows[0].color, "--success");
  assert.deepEqual(D.funnelOf([stage("OLD", { lActive: false })], "CAD").rows, []);
  assert.equal(D.funnelOf([stage("A", { count: 1, totals: [tot("USD", "10")] })], "CAD").cur, "USD");
});

test("the sentence of the day, singular and plural", () => {
  assert.equal(D.daySentence({ overdue: 2, today: 1 }), "2 activities are overdue. 1 activity is due today.");
  assert.equal(D.daySentence({ overdue: 0, today: 0 }), "Nothing is overdue or due today.");
  core.setLangValue("fr");
  assert.equal(D.daySentence({ overdue: 1, today: 3 }), "1 activité est en retard. 3 activités sont à faire aujourd'hui.");
});

// ------------------------------------------------------------------ the screen
test("the two requests start together; the blocks come first, escaped", async () => {
  const wait = later();
  answers["api/summary"] = async () => { await wait.p; return [200, SUMMARY]; };
  const v = D.dashboardView(), loading = v.load();
  assert.deepEqual(calls.sort(), ["GET api/summary", "GET api/v1/dashboard/sales"]);
  wait.ok();
  await loading; v.render();
  assert.equal(text("h1"), "Hello Mina <b>Benali</b>");
  assert.equal(text("#dashSub"), "1 activity is overdue. 1 activity is due today.");
  assert.equal(text('[data-count="pipe"]'), "$125,000.00");
  assert.equal(text('[data-count="month"]'), "$1,083.00");
  assert.match(text(".dash-month"), /\+8\.3% vs the previous month \(November 2026: \$1,000\.00\)/);
  assert.match(text(".dash-month .dash-others"), /US\$25\.00 -50% vs/);
  assert.equal(qa(".dash-pt").length, 6);
  assert.equal(qa(".dash-amounts tbody tr").length, 6); // the chart as text
  assert.match(text(".dash-funnel"), /in CAD/);
  assert.equal(qa("#dashDay li").length, 2);
  assert.match(text("#dashDay"), /Call <1>/);
  assert.equal(q("#dashDay li a").getAttribute("href"), "#/crm/pipeline/3");
  const html = q("#view").innerHTML;
  assert.ok(html.indexOf("dashSales") < html.indexOf("dash-kpis"));
  assert.ok(q(".dash-kpis .mod-ap"));
  assert.doesNotMatch(text("#view"), /undefined|NaN|\{\w+\}/);
});

test("the previous month at zero: its amount, no percentage", async () => {
  answers["api/v1/dashboard/sales"] = () => [200, { sales: { months: months({}, {}, {}, { CAD: "10.00" }, {}, { CAD: "500.00" }) } }];
  await open();
  assert.match(text(".dash-month"), /Previous month \(November 2026\): \$0\.00/);
  assert.doesNotMatch(text(".dash-month"), /%/);
});

test("each block only when the server sent it", async () => {
  answers["api/v1/dashboard/sales"] = () => [200, { myDay: { overdue: 0, today: 0, items: [] } }];
  await open();
  assert.equal(q(".dash-top"), null);
  assert.equal(q(".dash-funnel"), null);
  assert.match(text("#dashDay"), /Nothing left to do today/);
  answers["api/v1/dashboard/sales"] = () => [200, { pipeline: { count: 0, totals: [], stages: [stage("NEW")] }, sales: { months: months() } }];
  await open();
  assert.equal(q("#dashDay"), null);
  assert.equal(text('[data-count="pipe"]'), "$0.00");
  assert.match(text(".dash-funnel"), /No open opportunity/);
  assert.match(text(".dash-month"), /No sale in the last 6 months/);
  assert.equal(q(".dash-plot"), null);
});

test("a user with none of the blocks sees the dashboard as before, and nothing is asked", async () => {
  S.setUser({ ...REP, permissions: ["ap.suppliers:view", "sales.quotes:create"] });
  await open();
  assert.deepEqual(calls, ["GET api/summary"]);
  assert.equal(text("h1"), "Dashboard");
  assert.equal(q("#dashSales"), null);
  assert.equal(text(".page-head .actions"), "");
  assert.equal(text('[data-count="suppliers"]'), "6");
  // the role may see them, the server sent none: the same
  S.setUser(REP);
  answers["api/v1/dashboard/sales"] = () => [200, {}];
  answers["api/summary"] = () => [200, {}];
  await open();
  assert.equal(text("h1"), "Dashboard");
  assert.match(text("#view"), new RegExp(I.en["dash.none"].slice(0, 20)));
});

test("the operator's platform shell asks nothing", async () => {
  S.setUser({ ...REP, isAdmin: true, platform: true, tenancy: "saas" });
  await open();
  assert.deepEqual(calls, []);
});

test("the quick actions follow the role", async () => {
  await open();
  assert.deepEqual(qa(".actions a").map((a) => a.getAttribute("href")), ["#/sales/quotes/new", "#/crm/pipeline/new?type=opportunity"]);
  S.setUser({ ...REP, permissions: ["crm.pipeline:view", "crm.activities:view"] });
  await open();
  assert.equal(qa(".actions a").length, 0);
  assert.equal(qa("[data-done]").length, 0); // no crm.activities:edit
});

test("a failure of the sales route leaves the rest; trying again brings the figures", async () => {
  answers["api/v1/dashboard/sales"] = () => [500, { error: "server_error" }];
  await open();
  assert.equal(text('[data-count="suppliers"]'), "6");
  assert.match(text("#dashRetryBox"), /could not be loaded/);
  q("#dashRetry").focus();
  await fire(q("#dashRetry"), "click");
  assert.ok(q("#dashRetry"), "still there after a second failure");
  assert.equal(q("#dashRetry").disabled, false);
  answers["api/v1/dashboard/sales"] = () => [200, clone(SALES)];
  frames = 0;
  await fire(q("#dashRetry"), "click");
  assert.equal(q("#dashRetryBox"), null);
  assert.equal(text('[data-count="pipe"]'), "$125,000.00");
  assert.equal(frames, 0, "not a navigation: no figure counts up");
  assert.equal(document.activeElement.id, "dashSales");
});

test("the figures count up on the first drawing only, the final text already there", async () => {
  const v = await open();
  assert.ok(frames > 0);
  assert.equal(text('[data-count="pipe"]'), "$125,000.00");
  frames = 0;
  core.setLangValue("fr");
  v.render(); // the language changed
  assert.equal(frames, 0);
  assert.match(text("h1"), /^Bonjour /);
  assert.match(text(".dash-month"), /\+8,3 % par rapport au mois précédent \(novembre 2026 : 1 000,00 \$\)/);
});

test("Done in one click: sent once, the day drawn again, the focus on the block, never on the next Done", async () => {
  await open();
  const done = later();
  answers["api/v1/activities/1/done"] = async () => { await done.p; return [200, {}]; };
  answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: { overdue: 0, today: 1, items: [SALES.myDay.items[1]] } }];
  const b = q('[data-done="1"]');
  b.focus();
  const clicked = fire(b, "click");
  b.disabled = false;
  const again = fire(b, "click"); // a second click while the first one is on its way
  done.ok();
  await Promise.all([clicked, again]);
  assert.equal(calls.filter((c) => c === "POST api/v1/activities/1/done").length, 1);
  assert.equal(qa("#dashDay li").length, 1);
  assert.equal(text("#dashSub"), "1 activity is due today.");
  assert.equal(document.activeElement.id, "dashDay");
  assert.match(text("#toasts"), /Activity done/);
});

test("Done, then the figures cannot be read again: the activity goes, nothing else is lost", async () => {
  await open();
  answers["api/v1/activities/1/done"] = () => [200, {}];
  answers["api/v1/dashboard/sales"] = () => [500, { error: "server_error" }];
  await fire(q('[data-done="1"]'), "click");
  assert.deepEqual(qa("#dashDay [data-done]").map((x) => x.dataset.done), ["2"]);
  assert.equal(text('[data-count="pipe"]'), "$125,000.00");
  assert.equal(text("#dashSub"), "1 activity is due today.");
});

test("Done refused: the reason is said and the button works again; two at once do not bring one back", async () => {
  await open();
  answers["api/v1/activities/1/done"] = () => [403, { error: "forbidden" }];
  await fire(q('[data-done="1"]'), "click");
  assert.equal(q('[data-done="1"]').disabled, false);
  assert.notEqual(text("#toasts"), "");
  // 1 and 2 at once: the answer asked after the 1st, read before the 2nd was written, still holds the 2nd
  const second = later();
  answers["api/v1/activities/1/done"] = () => [200, {}];
  answers["api/v1/activities/2/done"] = async () => { await second.p; return [200, {}]; };
  answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: { overdue: 0, today: 1, items: [SALES.myDay.items[1]] } }];
  const two = fire(q('[data-done="2"]'), "click");
  await fire(q('[data-done="1"]'), "click");
  assert.equal(q('[data-done="2"]').disabled, true, "its button stays busy when the block is drawn again");
  second.ok();
  await two;
  assert.equal(qa("#dashDay li").length, 0);
  assert.equal(text("#dashSub"), "Nothing is overdue or due today.");
});

test("an answer that arrives once the user has left draws nothing", async () => {
  await open();
  const late = later();
  answers["api/v1/activities/1/done"] = async () => { await late.p; return [200, {}]; };
  const b = fire(q('[data-done="1"]'), "click");
  S.nextNav();
  q("#view").innerHTML = "<p>another screen</p>";
  late.ok();
  await b; await settle();
  assert.equal(q("#view").innerHTML, "<p>another screen</p>");
  assert.equal(text("#toasts"), "");
});

test("the styles of the dashboard: variables only, every entrance under .view-enter", () => {
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8").replace(/\r/g, "");
  const block = css.slice(css.indexOf("/* ---- Dashboard, decision 0046 ---- */"), css.indexOf("/* ---- end dashboard ---- */")).replace(/\/\*[\s\S]*?\*\//g, "");
  assert.ok(block.length > 1000);
  assert.deepEqual(block.match(/#[0-9a-f]{3,8}\b(?=[;\s,)}])|rgba?\(/gi) || [], []);
  for (const l of block.split("\n").filter((x) => /\banimation:/.test(x))) assert.match(l, /^\.view-enter /);
});

const ONLY2 = { overdue: 0, today: 1, items: [SALES.myDay.items[1]] };
const rest = (ms) => new Promise((r) => setTimeout(r, ms));
const slowDone = (id, status = 200) => { const w = later(); answers[`api/v1/activities/${id}/done`] = async () => { await w.p; return [status, status < 400 ? {} : { error: status === 404 ? "not_found" : "conflict" }]; }; return w; };
const sentDone = (id) => calls.filter((c) => c === `POST api/v1/activities/${id}/done`).length;
const reads = () => calls.filter((c) => c === "GET api/v1/dashboard/sales").length;

test("while a Done is on its way the focus stays where the user has gone: the same link, the same button", async () => {
  for (const pick of [(row) => row.querySelector("a"), (row) => row.querySelector("[data-done]"), () => qa("#dashDay a").filter((a) => !a.closest("[data-act]"))[0]]) {
    answers["api/v1/dashboard/sales"] = () => [200, clone(SALES)];
    await open();
    const w = slowDone(1);
    q('[data-done="1"]').focus();
    const clicked = fire(q('[data-done="1"]'), "click");
    const was = pick(q('#dashDay [data-act="2"]'));
    was.focus();
    assert.ok(document.activeElement === was);
    answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: ONLY2 }];
    w.ok(); await clicked;
    const now = document.activeElement;
    assert.ok(now !== was, "drawn again");
    assert.equal(now.getAttribute("href"), was.getAttribute("href"));
    assert.equal(now.dataset.done, was.dataset.done);
  }
});

test("a link of the row that has gone: the focus goes to the block", async () => {
  await open();
  const w = slowDone(1);
  const clicked = fire(q('[data-done="1"]'), "click");
  q('#dashDay [data-act="1"] a').focus();
  answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: ONLY2 }];
  w.ok(); await clicked;
  assert.equal(document.activeElement.id, "dashDay");
});

test("a slow double click or Enter held down finishes one activity, not the one that takes its place", async () => {
  await open();
  answers["api/v1/activities/1/done"] = answers["api/v1/activities/2/done"] = () => [200, {}];
  answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: ONLY2 }];
  const held = (repeat) => fire(q("#dashDay [data-done]"), "keydown", { key: "Enter", repeat }).event.defaultPrevented;
  assert.equal(held(false), false);
  assert.equal(held(true), true, "the browser makes no click of a repeated Enter");
  await fire(q('[data-done="1"]'), "click");
  await fire(q('[data-done="2"]'), "click"); // the second click lands on the row that came under the pointer
  assert.equal(sentDone(2), 0);
  await rest(520);
  await fire(q('[data-done="2"]'), "click");
  assert.equal(sentDone(2), 1, "a moment later it is a click for that row");
});

test("Done: the name says the visible word; the button is busy meanwhile, then checked, or as before when refused", async () => {
  await open();
  const b = q('[data-done="1"]');
  for (const l of ["en", "fr"]) assert.ok(I[l]["crm.act.doneOne"].startsWith(I[l]["crm.act.done"]) || I[l]["crm.act.doneOne"].includes(I[l]["crm.act.done"]), l);
  assert.equal(b.getAttribute("aria-label"), "Done: Call <1>");
  assert.ok(b.getAttribute("aria-label").includes(b.textContent.trim()));
  let w = slowDone(1, 403);
  let clicked = fire(b, "click");
  assert.ok(b.classList.contains("is-busy"));
  w.ok(); await clicked;
  assert.ok(!b.classList.contains("is-busy") && !b.classList.contains("is-done"), "refused: no check");
  assert.equal(reads(), 1, "403: nothing to read again");
  // accepted: the check is there while the figures are read again
  w = slowDone(1);
  const slow = later();
  answers["api/v1/dashboard/sales"] = async () => { await slow.p; return [200, { ...clone(SALES), myDay: ONLY2 }]; };
  clicked = fire(b, "click");
  w.ok(); await settle();
  assert.ok(b.classList.contains("is-done"));
  slow.ok(); await clicked;
});

test("Done of an activity that somebody else has finished (404, 409): said, and the day is read again", async () => {
  for (const status of [404, 409]) {
    answers["api/v1/dashboard/sales"] = () => [200, clone(SALES)];
    await open();
    const before = reads();
    answers["api/v1/activities/1/done"] = () => [status, { error: status === 404 ? "not_found" : "conflict" }];
    answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: ONLY2 }];
    await fire(q('[data-done="1"]'), "click");
    assert.equal(reads(), before + 1, String(status));
    assert.deepEqual(qa("#dashDay [data-done]").map((x) => x.dataset.done), ["2"]);
    assert.notEqual(text("#toasts"), "");
  }
});

test("the color of a stage is its place among all the stages (iPos, from 0), not its place in the answer; none is neutral", () => {
  const f = D.funnelOf([stage("A", { iPos: 0, count: 1 }), stage("D", { iPos: 3, count: 1 }), stage("H", { iPos: 7, count: 1 }), stage("", { iPos: 8, count: 1 })], "CAD");
  assert.deepEqual(f.rows.map((r) => r.color), ["--stage-1", "--stage-4", "--stage-2", "--neutral"]);
});

test("the funnel with a total of 0 per currency, or no total at all: the same bars, by the number of opportunities", () => {
  const rows = (totals) => D.funnelOf([stage("A", { count: 4, totals }), stage("B", { count: 1, totals })], "CAD").rows.map((r) => [r.s.cCode, r.pct]);
  assert.deepEqual(rows([tot("CAD", "0.00")]), [["A", 100], ["B", 25]]);
  assert.deepEqual(rows([]), rows([tot("CAD", "0.00")]));
});

test("two Done out together, the second refused after the first has redrawn the list: its button can be used again", async () => {
  answers["api/v1/dashboard/sales"] = () => [200, clone(SALES)];
  await open();
  const first = slowDone(1), second = slowDone(2, 500);
  const a = fire(q('[data-done="1"]'), "click"), b = fire(q('[data-done="2"]'), "click");
  answers["api/v1/dashboard/sales"] = () => [200, { ...clone(SALES), myDay: ONLY2 }];
  first.ok(); await a;
  assert.equal(q('[data-done="2"]').disabled, true, "still out");
  second.ok(); await b;
  assert.equal(q('[data-done="2"]').disabled, false);
});

test("two Done, then the figures cannot be read again: both rows leave, not only the last one", async () => {
  answers["api/v1/dashboard/sales"] = () => [200, clone(SALES)];
  await open();
  const first = slowDone(1), second = slowDone(2);
  const a = fire(q('[data-done="1"]'), "click"), b = fire(q('[data-done="2"]'), "click");
  const read = later();
  answers["api/v1/dashboard/sales"] = async () => { await read.p; return [500, { error: "x" }]; };
  first.ok(); await settle(); second.ok(); await settle();
  read.ok(); await Promise.all([a, b]);
  assert.equal(qa("#dashDay [data-act]").length, 0);
});
