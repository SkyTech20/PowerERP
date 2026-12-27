// CRM screens (decisions 0039 T7-T9, 0041 §2): the pipeline (kanban and list), the lead form, the activities, the
// sales teams and the CRM setup (static/js/screens/pipeline.js, lead.js, activities.js, crm-common.js,
// resources/crm.js). The kanban refuses a move into / out of a won stage without crm.pipeline:close.
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

import { fire, openPage, withHistory } from "./minidom.mjs";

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
    sel, innerHTML: "", value: "", hidden: false, disabled: false, checked: false, isConnected: true, dataset: {}, style: {}, className: "", textContent: "",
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
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
globalThis.history = { replaceState(_, __, h) { location.hash = h; } };
globalThis.confirm = () => true;
globalThis.CSS = { escape: (v) => String(v).replace(/[^\w-]/g, "\\$&") };
const sent = [];
let answer = () => ({ status: 200, data: {} });
globalThis.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : undefined;
  const method = (opts && opts.method) || "GET";
  // the headers are beside: a comparison of { url, method, body } does not see them
  sent.push(Object.defineProperty({ url: String(url), method, body }, "headers", { value: (opts && opts.headers) || {}, enumerable: false }));
  // the help of the screens (helpui.js asks for the contents): none here
  const { status, data } = String(url).includes("help/toc") ? { status: 200, data: { screens: [] } } : await answer(String(url), method, body);
  return { ok: status < 400, status, json: async () => data };
};

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "crm.js", "admin.js"]) await load("resources/" + f);
const core = await load("core.js");
const S = await load("state.js");
const routes = await load("routes.js");
const { RES } = await load("registry.js");
const { TABSETS } = await load("views.js");
const U = await load("helpui.js");
const C = await load("screens/crm-common.js");
const P = await load("screens/pipeline.js");
const A = await load("screens/activities.js");
const V = await load("screens/crm-views.js");
const R = await load("screens/crm-report.js");
const Q = await load("screens/crm-quotes.js");
const RL = await load("screens/roles.js");
const { resolve } = await load("router.js");

const I = window.ERP_I18N;
const view = () => el("#view").innerHTML;
const ALL = ["crm.pipeline", "crm.activities", "crm.teams", "crm.setup"].flatMap((s) => ["view", "create", "edit", "delete", "convert", "close"].map((a) => `${s}:${a}`));
const REP = { username: "mbenali", name: "M", role: "REP", isAdmin: false, permissions: ALL.filter((p) => p !== "crm.pipeline:close") };
const MANAGER = { ...REP, username: "boss", permissions: ALL };

const STAGES = [
  { cCode: "NEW", cDescFR: "Nouveau", cDescEN: "New", lFold: false, lWon: false },
  { cCode: "PROPOSAL", cDescFR: "Proposition", cDescEN: "Proposal", lFold: false, lWon: false },
  { cCode: "ARCHIVE", cDescFR: "Dormant", cDescEN: "Dormant", lFold: true, lWon: false },
  { cCode: "WON", cDescFR: "Gagné", cDescEN: "Won", lFold: false, lWon: true },
];
const card = (no, stage, rev, cur = "CAD", prob = "10") => ({ iNo: no, cName: `Deal ${no}`, cPartnerName: "Usinage <Tremblay>", cCustomer: "", cSalesperson: "mbenali", cPriority: "2", iColor: 0,
  cStage: stage, dExpectedRevenue: rev, cCurrency: cur, dProbability: prob, dExpectedClose: "2027-02-15", tags: [] });
const BOARD = {
  team: "DIRECT", salesperson: "",
  stages: [
    { ...STAGES[0], count: 2, totals: [{ cCurrency: "CAD", dRevenue: "1000.00", dWeighted: "100.00" }, { cCurrency: "USD", dRevenue: "500.00", dWeighted: "50.00" }], cards: [card(1, "NEW", "1000"), card(2, "NEW", "500", "USD")] },
    { ...STAGES[1], count: 1, totals: [{ cCurrency: "CAD", dRevenue: "45000.00", dWeighted: "18000.00" }], cards: [card(3, "PROPOSAL", "45000", "CAD", "40")] },
    { ...STAGES[2], count: 0, totals: [], cards: [] },
    { ...STAGES[3], count: 0, totals: [], cards: [] },
  ],
};

// ------------------------------------------------------------------ texts
const NEW_FILES = ["screens/crm-common.js", "screens/crm-dialog.js", "screens/pipeline.js", "screens/lead.js", "screens/activities.js", "resources/crm.js",
  "screens/crm-views.js", "screens/crm-report.js", "screens/crm-quotes.js", "screens/crm-menu.js", "screens/crm-contacts.js"];
test("every text of the CRM screens exists in French and English", () => {
  const missing = [];
  for (const f of NEW_FILES) {
    const src = readFileSync(join(STATIC, "js", ...f.split("/")), "utf-8");
    for (const m of src.matchAll(/\bt\("([a-zA-Z][\w-]*(?:\.[\w-]+)+)"/g)) for (const l of ["fr", "en"]) if (!(m[1] in I[l])) missing.push(`${l} ${m[1]} (${f})`);
    // the labels of the list / form definitions
    for (const m of src.matchAll(/\b(?:l|t|title|sub|one|help|newTitle):\s*"((?:crm|f|opt|common)\.[\w.]+)"/g)) for (const l of ["fr", "en"]) if (!(m[1] in I[l])) missing.push(`${l} ${m[1]} (${f})`);
  }
  // the keys built from a value
  const dyn = [
    ...C.STATUSES.map((s) => `crm.status.${s}`), ...C.TYPES.map((v) => `crm.type.${v}`), ...C.CONSENTS.map((v) => `crm.consent.${v}`),
    ...["overdue", "today", "planned", "done", "cancelled"].map((d) => `crm.due.${d}`),
    ...P.SORTS.map((s) => `crm.sort.${s}`), ...C.LEAD_FIELDS.map((f) => `crm.lead.${f}`),
    ...["general", "customer", "money", "source", "consent", "notes"].map((s) => `crm.lead.sec.${s}`),
    ...["convert", "win", "lose", "restore", "delete"].flatMap((a) => [`crm.act.${a}`, `crm.act.${a}.ok`]),
    ...["open", "done", "cancelled", "all"].map((s) => `crm.acts.status.${s}`), ...["overdue", "today", "planned"].map((d) => `crm.acts.kpi.${d}`),
    ...["note", "tracking", "activity_done", "message"].map((k) => `crm.tl.${k}`), ...["fr", "en"].map((l) => `crm.lang.${l}`),
    ...["todo", "call", "meeting", "email", "deadline", "upload"].map((c) => `crm.cat.${c}`), "crm.delayFrom.today", "crm.delayFrom.previous_deadline",
    ...["crm.tag", "crm.lost", "crm.source", "crm.medium", "crm.campaign", "crm.actType", "crm.team", "crm.stage"].flatMap((k) => [`${k}.one`, `${k}.new`]),
    ...Object.values(TABSETS.crmteams).concat(Object.values(TABSETS.crmsetup)).map(([, l]) => l),
    // the labels of the fields a change is tracked for (powererp/modules/crm/service.py TRACKED)
    ...["cType", "cStage", "cStatus", "cTeam", "cSalesperson", "cCustomer", "dExpectedRevenue", "dProbability", "dExpectedClose", "cLostReason"].map((f) => `crm.lead.${f}`),
    // wave W2 task B: the saved views, the history, the owner report
    ...V.LIST_COLUMNS.map(([, l]) => l), ...["mine", "team", "company"].map((g) => `crm.views.group.${g}`),
    ...["create", "edit", "delete", "stage", "convert", "win", "lose", "restore", "close"].map((o) => `crm.hist.op.${o}`),
    ...["draft", "posted"].map((s) => `crm.hist.doc.status.${s}`), ...["own", "team"].map((s) => `crm.report.scope.${s}`),
    ...["owner", "currency", "openCount", "dOpen", "dWeighted", "wonCount", "dWon", "lostCount", "dLost", "overdue"].map((c) => `crm.report.col.${c}`),
    "menu.crm.report", "rl.act.edit_shared_views",
    // wave 7 task D: the statuses of a quote in the related panel
    ...["draft", "pending_approval", "approved", "sent", "accepted", "declined", "expired", "superseded"].map((st) => `crm.quote.st.${st}`),
  ];
  for (const k of dyn) for (const l of ["fr", "en"]) if (!(k in I[l])) missing.push(`${l} ${k}`);
  assert.deepEqual(missing, []);
  // i18n-crm.js has the same keys in both languages
  const src = readFileSync(join(STATIC, "i18n-crm.js"), "utf-8");
  const [fr, en] = src.split("Object.assign(I.en").map((part) => [...part.matchAll(/^\s+"(crm\.[^"]+)":/gm)].map((m) => m[1]).sort());
  assert.deepEqual(fr, en);
  assert.ok(src.indexOf("I.fr") < src.indexOf("I.en"), "French first");
});

// ------------------------------------------------------------------ the move rule
test("a move into or out of a won stage needs crm.pipeline:close; the same stage is no move", () => {
  const [nu, prop, , won] = STAGES;
  assert.equal(C.moveCheck(nu, prop, { canEdit: true, canClose: false }), null);
  assert.equal(C.moveCheck(nu, won, { canEdit: true, canClose: false }), "close_required");
  assert.equal(C.moveCheck(won, prop, { canEdit: true, canClose: false }), "close_required");
  assert.equal(C.moveCheck(nu, won, { canEdit: true, canClose: true }), null);
  assert.equal(C.moveCheck(won, prop, { canEdit: true, canClose: true }), null);
  assert.equal(C.moveCheck(won, { ...won, cCode: "WON2" }, { canEdit: true, canClose: false }), null); // won to won: not a close
  assert.equal(C.moveCheck(nu, nu, { canEdit: true, canClose: true }), "same");
  assert.equal(C.moveCheck(nu, prop, { canEdit: false, canClose: true }), "no_edit");
  assert.match(C.moveRefusalText("close_required"), /Close permission/);
  // the server's refusal (403 forbidden, detail close_required) has the same message, not "only administrators"
  const err = Object.assign(new Error("forbidden"), { code: "forbidden", field: "cStage", status: 403, info: "close_required", detail: "close_required" });
  assert.equal(C.crmErrorText(err), C.moveRefusalText("close_required"));
  core.setLangValue("fr");
  assert.match(C.crmErrorText(err), /permission « Fermer »/);
  core.setLangValue("en");
});

test("the keyboard moves a card to the neighbour stage; nothing past the ends", () => {
  assert.equal(C.neighbourStage(STAGES, "NEW", 1).cCode, "PROPOSAL");
  assert.equal(C.neighbourStage(STAGES, "PROPOSAL", -1).cCode, "NEW");
  assert.equal(C.neighbourStage(STAGES, "NEW", -1), null);
  assert.equal(C.neighbourStage(STAGES, "WON", 1), null);
  assert.equal(C.neighbourStage(STAGES, "NOPE", 1), null);
});

test("an optimistic move recomputes the counts and the totals per currency; a won card leaves the board", () => {
  const b = C.moveCard(BOARD, 2, "PROPOSAL");
  assert.deepEqual(b.stages.map((s) => s.count), [1, 2, 0, 0]);
  assert.deepEqual(b.stages[1].totals, [{ cCurrency: "CAD", dRevenue: "45000.00", dWeighted: "18000.00" }, { cCurrency: "USD", dRevenue: "500.00", dWeighted: "50.00" }]);
  assert.equal(b.stages[1].cards[1].cStage, "PROPOSAL");
  assert.equal(BOARD.stages[0].count, 2, "the answer itself is not changed");
  const w = C.moveCard(BOARD, 3, "WON");
  assert.deepEqual(w.stages.map((s) => s.count), [2, 0, 0, 0]);
  assert.equal(C.moveCard(BOARD, 99, "WON"), BOARD);
  assert.equal(C.totalsText(BOARD.stages[0].totals), "$1,000.00 · US$500.00");
});

// ------------------------------------------------------------------ the kanban
test("the kanban: a column per stage with its count and totals per currency, folded stages narrow, escaped cards", async () => {
  S.setUser(REP);
  answer = (url) => (url.includes("lookups/crm_teams") ? { status: 200, data: [{ code: "DIRECT", label: "Direct sales" }] }
    : url.includes("v1/crm/pipeline") ? { status: 200, data: BOARD } : { status: 200, data: {} });
  P.boardState.team = null;
  const v = resolve("/crm/pipeline");
  assert.ok(await v.load());
  v.render();
  const html = view();
  assert.ok(sent.some((r) => r.url.endsWith("api/v1/crm/pipeline?team=DIRECT&salesperson=")), "the first team by default");
  assert.equal((html.match(/class="crm-col /g) || []).length, 4);
  assert.match(html, /2 opp\./);
  assert.match(html, /\$1,000\.00 · US\$500\.00/);
  assert.match(html, /class="crm-col folded /); // Dormant: folded, no cards, no "+"
  assert.match(html, /data-fold="ARCHIVE" aria-expanded="false"/);
  assert.match(html, /Usinage &lt;Tremblay&gt;/);
  assert.doesNotMatch(html, /<Tremblay>/);
  assert.match(html, /draggable="true"/);
  assert.match(html, /aria-describedby="crmMoveHint"/);
  assert.match(html, /Shift \+ left or right arrow/);
  assert.match(html, /href="#\/crm\/pipeline\/new\?type=opportunity&team=DIRECT&stage=NEW"/);
  assert.match(html, /role="img" aria-label="Priority: 2 of 3"/);
  // the stars are icons, not glyphs (tests/js/icons.test.mjs)
  assert.doesNotMatch(html, /★/);
  P.boardState.unfolded.add("ARCHIVE");
  v.render();
  assert.match(view(), /data-fold="ARCHIVE" aria-expanded="true"/);
  P.boardState.unfolded.delete("ARCHIVE");
});

test("the kanban refuses a move into the won stage without the close permission, and asks the server with it", async () => {
  S.setUser(REP);
  answer = (url) => (url.includes("lookups/crm_teams") ? { status: 200, data: [{ code: "DIRECT", label: "Direct sales" }] }
    : url.includes("v1/crm/pipeline") ? { status: 200, data: BOARD } : { status: 200, data: {} });
  P.boardState.team = "DIRECT";
  let v = resolve("/crm/pipeline");
  await v.load(); v.render();
  sent.length = 0;
  const said = [];
  el("#toasts").appendChild = (n) => said.push(n.textContent);
  await v.move(3, "WON");
  assert.equal(sent.filter((r) => r.method === "POST").length, 0, "refused here: nothing sent");
  assert.match(said.pop(), /Close permission/);
  // a plain move goes to the server
  await v.move(1, "PROPOSAL");
  assert.deepEqual(sent.find((r) => r.method === "POST"), { url: "api/v1/crm/leads/1/stage", method: "POST", body: { cStage: "PROPOSAL" } });
  // with the permission: sent; the server's refusal puts the card back and says why
  S.setUser(MANAGER);
  v = resolve("/crm/pipeline");
  await v.load(); v.render();
  answer = (url, method) => (method === "POST" ? { status: 403, data: { error: "forbidden", field: "cStage", detail: "close_required" } }
    : url.includes("lookups/crm_teams") ? { status: 200, data: [{ code: "DIRECT", label: "Direct sales" }] } : { status: 200, data: BOARD });
  sent.length = 0;
  await v.move(3, "WON");
  assert.deepEqual(sent.find((r) => r.method === "POST").url, "api/v1/crm/leads/3/stage");
  assert.match(said.pop(), /Close permission/);
  assert.doesNotMatch(el("#crmLive").textContent, /Close permission/, "the toast alone says it");
  assert.match(view(), /data-card="3" data-stage="PROPOSAL"/, "put back");
});

test("the kanban: an error with a retry, an empty pipeline, a role without edit drags nothing", async () => {
  S.setUser(REP);
  answer = (url) => (url.includes("v1/crm/pipeline") ? { status: 500, data: { error: "generic" } } : { status: 200, data: [] });
  P.boardState.team = "";
  const v = resolve("/crm/pipeline");
  assert.ok(await v.load());
  v.render();
  assert.match(view(), /role="alert"/);
  assert.match(view(), /id="crmRetry"/);
  answer = (url) => (url.includes("v1/crm/pipeline") ? { status: 200, data: { team: "", salesperson: "", stages: [] } } : { status: 200, data: [] });
  await v.load(); v.render();
  assert.match(view(), /No stage is defined/);
  S.setUser({ ...REP, permissions: ["crm.pipeline:view"] });
  answer = (url) => (url.includes("v1/crm/pipeline") ? { status: 200, data: BOARD } : { status: 200, data: [] });
  const ro = resolve("/crm/pipeline");
  await ro.load(); ro.render();
  assert.match(view(), /draggable="false"/);
  assert.doesNotMatch(view(), /\/crm\/pipeline\/new/);
  assert.match(view(), /Enter opens the opportunity\./);
});

// ------------------------------------------------------------------ the list
test("the list: the filters make the query, the rows link to the lead, the empty and filtered states differ", async () => {
  S.setUser(REP);
  Object.assign(P.listFilters, { type: "opportunity", team: "DIRECT", status: "", q: "plant", page: 2 });
  assert.equal(P.listQuery(), "type=opportunity&team=DIRECT&active=true&q=plant&sort=-iNo&page=2&size=25");
  const items = [{ iNo: 7, cName: "ERP", cPartnerName: "", cType: "lead", cStage: "", cSalesperson: "", dExpectedRevenue: "", cCurrency: "CAD", dProbability: "", dExpectedClose: "", cPriority: "0", cStatus: "lost", lActive: false }];
  answer = (url) => (url.includes("v1/crm/leads?") ? { status: 200, data: { total: 26, page: 2, size: 25, items } } : { status: 200, data: [] });
  const v = resolve("/crm/pipeline?view=list");
  await v.load(); v.render();
  assert.match(view(), /href="#\/crm\/pipeline\/7"/);
  assert.match(view(), /data-label="Status"><span class="badge crm-lost">Lost<\/span> <span class="badge off">Archived/);
  assert.match(view(), /aria-current="page">2</);
  answer = () => ({ status: 200, data: { total: 0, page: 1, size: 25, items: [] } });
  await v.load(); v.render();
  assert.match(view(), /No lead matches these filters/);
  Object.assign(P.listFilters, { type: "", team: "", q: "", page: 1 });
  await v.load(); v.render();
  assert.match(view(), /Create the first lead/);
});

// ------------------------------------------------------------------ the lead
test("a lead: the payload of a save, the checks, the actions by status and permission", () => {
  const m = { cName: "ERP", cType: "lead", cStage: "NEW", dProbability: "", tags: [{ cTag: "BIG" }, "VIP"], cCurrency: "", dExpectedClose: null };
  const p = C.leadPayload(m, true);
  assert.equal(p.cType, "lead");
  assert.ok(!("cStage" in p), "a lead never sends a stage");
  assert.deepEqual(p.tags, [{ cTag: "BIG" }, { cTag: "VIP" }]);
  assert.equal(p.dExpectedClose, "");
  const u = C.leadPayload({ ...m, cType: "opportunity", lProbabilityManual: false, dProbability: "70" }, false);
  assert.ok(!("cType" in u), "an update never sends its type");
  assert.ok(!("cStage" in u), "an update never sends its stage: it has its own route (decision 0045 C1)");
  assert.ok(!("iVersion" in u));
  assert.equal(C.leadPayload({ ...m, iVersion: 3 }, false).iVersion, 3);
  assert.equal(C.leadPayload({ ...m, cType: "opportunity" }, true).cStage, "NEW", "a new opportunity does");
  assert.equal(u.dProbability, "70");
  assert.ok(!("lProbabilityManual" in u), "a typed probability is not reset by the server's flag");
  const typedManual = C.leadPayload({ ...m, cType: "opportunity", lProbabilityManual: true, dProbability: "70" }, false);
  assert.ok(!("lProbabilityManual" in typedManual));
  const back = C.leadPayload({ ...m, cType: "opportunity", lProbabilityManual: true, dProbability: "20", _probAuto: true }, false);
  assert.equal(back.lProbabilityManual, false, "sent only after \"back to automatic\"");
  assert.ok(!("_probAuto" in back));
  assert.deepEqual(C.leadProblems({ cName: " ", dProbability: "120", dExpectedRevenue: "-5", cCurrency: "CA" }).map((x) => x.field), ["cName", "dProbability", "dExpectedRevenue", "cCurrency"]);
  assert.deepEqual(C.leadProblems({ cName: "x", dProbability: "40,5", dExpectedRevenue: "45 000", cCurrency: "usd" }), []);
  const all = () => true, none = (a) => a === "view";
  assert.deepEqual(C.leadActions({ iNo: 1, cType: "lead", cStatus: "open" }, all), ["convert", "win", "lose", "delete"]);
  assert.deepEqual(C.leadActions({ iNo: 1, cType: "opportunity", cStatus: "lost" }, all), ["restore", "delete"]);
  assert.deepEqual(C.leadActions({ iNo: 1, cType: "opportunity", cStatus: "won", iWonOrder: 5 }, all), []);
  assert.deepEqual(C.leadActions({ iNo: 1, cType: "lead", cStatus: "open" }, none), []);
  assert.deepEqual(C.leadActions(null, all), []);
});

test("the lead form: read only once lost, the loss reason shown, the next action and an overdue follow-up of mine highlighted", async () => {
  S.setUser(MANAGER);
  const lead = { iNo: 12, cType: "opportunity", cName: "ERP <3 plants>", cStatus: "lost", lActive: false, cTeam: "DIRECT", cStage: "PROPOSAL", cSalesperson: "boss", cPriority: "1",
    cLostReason: "PRICE", cCloseNote: "too high", tags: [], dProbability: "0", lProbabilityManual: false, dAutoProbability: "40", iWonOrder: 0, cCurrency: "CAD",
    nextActivity: { id: 5, cType: "CALL", dDeadline: "2026-12-01", cState: "overdue" } };
  const acts = [{ id: 5, cType: "CALL", cSummary: "Call back", cAssignedUser: "boss", dDeadline: "2026-12-01", cState: "overdue", cStatus: "open", dRemindAt: "", cFeedback: "" }];
  answer = (url) => {
    if (url.includes("lookups/crm_lost_reasons")) return { status: 200, data: [{ code: "PRICE", label: "Price" }] };
    if (url.includes("lookups/")) return { status: 200, data: [] };
    if (url.endsWith("api/v1/crm/leads/12")) return { status: 200, data: lead };
    if (url.includes("leads/12/activities")) return { status: 200, data: { items: acts } };
    if (url.includes("leads/12/history")) return { status: 200, data: { items: [{ type: "message", cKind: "tracking", cAuthor: "boss", dCreated: "2026-12-02T10:00:00-05:00", cBody: "", changes: [{ cField: "cStatus", cLabelKey: "crm.lead.cStatus", cOld: "open", cNew: "lost" }] }, { type: "message", cKind: "note", cAuthor: "boss", dCreated: "2026-12-01T10:00:00-05:00", cBody: "a &lt;b&gt;<br>line 2", changes: [] }], next: "x" } };
    if (url.includes("v1/crm/pipeline")) return { status: 200, data: { stages: STAGES } };
    return { status: 200, data: {} };
  };
  const v = resolve("/crm/pipeline/12");
  assert.ok(await v.load());
  v.render();
  const html = view();
  assert.match(html, /<h1>ERP &lt;3 plants&gt;<\/h1>/);
  assert.match(html, /Lost: Price — too high/);
  assert.match(html, /data-act="restore"/);
  assert.doesNotMatch(html, /data-act="win"/);
  assert.match(html, /id="f_cName" data-f="cName" value="ERP &lt;3 plants&gt;"[^>]*readonly/);
  assert.doesNotMatch(html, /id="crmSave"/);
  assert.match(html, /data-stage-to="WON"[^>]*disabled/, "a lost one does not move");
  assert.match(html, /<li class="crm-overdue">/);
  assert.match(html, /Status: Open → <b>Lost<\/b>/);
  assert.match(html, /a &lt;b&gt;\nline 2/, "a note is text, never HTML");
  assert.match(html, /id="crmTlMore"/);
});

test("a new opportunity from a column: its team and stage, the stage list of its team; a lead has no stage", async () => {
  S.setUser(MANAGER);
  answer = (url) => (url.includes("v1/crm/pipeline") ? { status: 200, data: BOARD } : { status: 200, data: [] });
  const v = resolve("/crm/pipeline/new?type=opportunity&team=DIRECT&stage=PROPOSAL");
  await v.load(); v.render();
  assert.match(view(), /<h1>New opportunity<\/h1>/);
  assert.match(view(), /<option value="PROPOSAL" selected>Proposal<\/option>/);
  assert.ok(sent.some((r) => r.url.includes("v1/crm/pipeline?team=DIRECT")));
  const l = resolve("/crm/pipeline/new");
  await l.load(); l.render();
  assert.match(view(), /<h1>New lead<\/h1>/);
  assert.doesNotMatch(view(), /id="f_cStage"/);
  S.setUser({ ...REP, permissions: ["crm.pipeline:view"] });
  const fb = resolve("/crm/pipeline/new"); // no create permission: the pipeline instead
  await fb.load(); fb.render();
  assert.match(view(), /<h1>Pipeline<\/h1>/);
});

test("the lead form: not found, and an error with a retry", async () => {
  S.setUser(MANAGER);
  answer = (url) => (url.includes("leads/404") ? { status: 404, data: { error: "not_found" } } : url.includes("leads/500") ? { status: 500, data: { error: "generic" } } : { status: 200, data: [] });
  let v = resolve("/crm/pipeline/404");
  await v.load(); v.render();
  assert.match(view(), /out of your scope/);
  assert.doesNotMatch(view(), /crmRetry/);
  v = resolve("/crm/pipeline/500");
  await v.load(); v.render();
  assert.match(view(), /id="crmRetry"/);
});

test("the chatter shows a message as text; a tracked change with its label and values", () => {
  assert.equal(C.messageText("Tom &amp; Jerry &lt;script&gt;<br/>ok &#39;x&#x27;"), "Tom & Jerry <script>\nok 'x'");
  assert.deepEqual(C.changeText({ cField: "cType", cLabelKey: "crm.lead.cType", cOld: "lead", cNew: "opportunity" }), { label: "Type", from: "Lead", to: "Opportunity" });
  assert.deepEqual(C.changeText({ cField: "cStage", cLabelKey: "crm.lead.cStage", cOld: "", cNew: "NEW" }), { label: "Stage", from: "—", to: "NEW" });
});

// ------------------------------------------------------------------ the activities
test("the activities: the query, the record link, the overdue ones of the user highlighted, the KPI figures", async () => {
  Object.assign(A.actFilters, { who: "me", status: "open", due: "", page: 1 });
  assert.equal(A.activityQuery(), "status=open&page=1&size=25");
  assert.equal(A.activityQuery({ who: "all", status: "done", due: "", page: 2, size: 25 }), "status=done&page=2&size=25&user=*");
  assert.equal(A.activityQuery({ who: "user", user: "a b", status: "open", due: "overdue", page: 1, size: 25 }), "status=open&page=1&size=25&user=a%20b&due=overdue");
  assert.equal(A.recordRoute({ cResModel: "crm_leads", record: { iNo: 4 } }), "/crm/pipeline/4");
  assert.equal(A.recordRoute({ cResModel: "customers", record: null }), "");
  assert.equal(C.isMineOverdue({ cState: "overdue", cAssignedUser: "MBenali" }, "mbenali"), true);
  assert.equal(C.isMineOverdue({ cState: "overdue", cAssignedUser: "other" }, "mbenali"), false);
  assert.equal(C.isMineOverdue({ cState: "today", cAssignedUser: "mbenali" }, "mbenali"), false);
  assert.equal(C.localDateTime("2026-12-22T09:30:00-05:00"), "2026-12-22T09:30");
  S.setUser(REP);
  const items = [
    { id: 1, cResModel: "crm_leads", iResId: 9, record: { iNo: 4, cName: "ERP", cType: "lead" }, cType: "CALL", cSummary: "Call <back>", cAssignedUser: "mbenali", dDeadline: "2026-12-01", cState: "overdue", cStatus: "open", dRemindAt: "2026-12-01T09:00:00-05:00", dReminded: "2026-12-01T09:00:05-05:00", cFeedback: "" },
    { id: 2, cResModel: "crm_leads", iResId: 9, record: { iNo: 4, cName: "ERP", cType: "lead" }, cType: "EMAIL", cSummary: "Mail", cAssignedUser: "mbenali", dDeadline: "2026-11-01", cState: "done", cStatus: "done", dRemindAt: "", dDone: "2026-11-02T10:00:00-05:00", cDoneBy: "mbenali", cFeedback: "Sent" },
  ];
  answer = (url) => (url.includes("v1/activities?") ? { status: 200, data: { total: 2, page: 1, size: 25, items, counts: { overdue: 3, today: 1, planned: 7 } } }
    : url.includes("lookups/activity_types") ? { status: 200, data: [{ code: "CALL", label: "Call" }] } : { status: 200, data: [] });
  const v = resolve("/crm/activities");
  await v.load(); v.render();
  const html = view();
  assert.match(html, /<tr class="crm-overdue" data-row="1">/);
  assert.equal((html.match(/crm-overdue"/g) || []).length, 1);
  assert.match(html, /href="#\/crm\/pipeline\/4">4 · ERP</);
  assert.match(html, /Call &lt;back&gt;/);
  assert.match(html, /data-done="1"/);
  assert.doesNotMatch(html, /data-done="2"/, "a done one is history");
  assert.match(html, /<div class="value">3<\/div>/);
  assert.match(html, /Reminder sent/);
  answer = () => ({ status: 500, data: { error: "generic" } });
  await v.load(); v.render();
  assert.match(view(), /id="crmRetry"/);
});

// ------------------------------------------------------------------ menu, routes, generic screens
test("the four CRM entries are screens now: open with the crm module, locked without, refused without the role", () => {
  const item = (k) => routes.MENU.flatMap((m) => m.items || []).find((i) => typeof i === "object" && i.k === k);
  const SAAS = { username: "u", isAdmin: false, permissions: ALL, tenancy: "saas", companies: [{ id: 1 }], company: { id: 1 }, branch: { id: 1 }, account: { status: "active" }, readOnly: {}, locked: {} };
  for (const k of ["crm.pipeline", "crm.activities", "crm.teams", "crm.setup"]) {
    assert.ok(!item(k).soon, k);
    S.setUser({ ...SAAS, modules: ["crm"] });
    assert.equal(routes.itemState(item(k)), "open", k);
    S.setUser({ ...SAAS, modules: ["master"] });
    assert.equal(routes.itemState(item(k)), "locked", k);
    assert.equal(routes.lockedModuleOf(item(k).route), "crm", k);
  }
  assert.equal(routes.lockedModuleOf("/crm/pipeline/12"), "crm");
  S.setUser(REP); // single tenancy: no plan gate
  assert.equal(routes.canOpen("/crm/pipeline/12"), true);
  assert.equal(routes.canOpen("/crm/activities"), true);
  assert.equal(routes.activeMenuRoute("/crm/pipeline/new"), "/crm/pipeline");
  assert.equal(routes.activeMenuRoute("/crm/setup/lost-reasons"), "/crm/setup");
  assert.equal(routes.activeMenuRoute("/crm/stages/NEW"), "/crm/teams");
  S.setUser({ ...REP, permissions: ["crm.teams:view"] });
  assert.equal(routes.canOpen("/crm/pipeline/12"), false);
  assert.equal(routes.canOpen("/crm/stages"), true);
  assert.equal(routes.canOpen("/crm/setup/tags"), false);
});

test("sales teams and CRM setup are tab sets of generic lists on the /api/v1 masters", () => {
  assert.deepEqual(TABSETS.crmteams.map(([k]) => k), ["crmteams", "crmstages"]);
  // the last three tabs are the hand-written settings of task C (wave W2): no list, see the test below
  assert.deepEqual(TABSETS.crmsetup.map(([k]) => k), ["crmtags", "crmlost", "utmsources", "utmmediums", "utmcampaigns", "acttypes", "crmassign", "crmscoring", "crmwebform"]);
  const api = Object.fromEntries([...TABSETS.crmteams, ...TABSETS.crmsetup].filter(([k]) => !RES[k].screen).map(([k]) => [k, RES[k].api]));
  assert.deepEqual(api, { crmteams: "v1/crm/teams", crmstages: "v1/crm/stages", crmtags: "v1/crm/tags", crmlost: "v1/crm/lost-reasons", utmsources: "v1/utm/sources",
    utmmediums: "v1/utm/mediums", utmcampaigns: "v1/utm/campaigns", acttypes: "v1/activity-types" });
  assert.equal(U.screenOf(RES.crmstages), "crm.teams");
  assert.equal(U.screenOf(RES.acttypes), "crm.setup");
  assert.equal(U.helpBase(RES.crmteams), "crm.teams");
  assert.equal(U.helpBase(RES.crmlost), "crm.setup.crmlost");
  assert.equal(routes.routeOf("/crm/setup").key, "crmtags");
  assert.equal(RES.crmtags.newTitle, "crm.tag.new");
  assert.deepEqual(RES.crmteams.defaults(), { lActive: true, lUseLeads: true, iSeq: 10, members: [] });
});

test("the CRM help pages exist in both languages with the same codes", () => {
  for (const s of ["crm.pipeline", "crm.activities", "crm.contacts", "crm.teams", "crm.setup", "crm.report"]) {
    const codes = (l) => [...readFileSync(join(ROOT, "help", l, s + ".md"), "utf-8").matchAll(/\{#([^}\s]+)\}\s*$/gm)].map((m) => m[1]);
    assert.deepEqual(codes("fr"), codes("en"), s);
    assert.ok(codes("en").includes("crm.pipeline.close") || s !== "crm.pipeline");
  }
});

// ------------------------------------------------------------------ wave W2 task B: saved views, history, related, report
test("a saved view keeps the list's filters, sort and columns, or the kanban's team and owner, and puts them back", () => {
  const lf = { type: "opportunity", team: "DIRECT", stage: "", salesperson: "", status: "open", active: "true", tag: "", q: "plant", sort: "-dExpectedRevenue", page: 3, size: 25 };
  const body = V.viewBody("list", lf, { team: "X", salesperson: "" }, ["cStage", "bogus", "dExpectedRevenue"]);
  assert.deepEqual(body, { filters: { mode: "list", type: "opportunity", team: "DIRECT", status: "open", active: "true", q: "plant" }, sort: "-dExpectedRevenue",
    columns: ["iNo", "cName", "cStage", "dExpectedRevenue"] });
  assert.deepEqual(V.viewBody("board", lf, { team: "DIRECT", salesperson: "mbenali" }, []), { filters: { mode: "board", team: "DIRECT", salesperson: "mbenali" }, sort: "", columns: [] });
  const into = { type: "lead", team: "", stage: "NEW", salesperson: "x", status: "", active: "false", tag: "T", q: "old", sort: "iNo", page: 4 };
  assert.equal(V.applyView({ filters: { mode: "list", team: "DIRECT", q: "plant" }, sort: "cName" }, into, {}), "list");
  assert.deepEqual(into, { type: "", team: "DIRECT", stage: "", salesperson: "", status: "", active: "true", tag: "", q: "plant", sort: "cName", page: 1 });
  const board = { team: "A", salesperson: "x" };
  assert.equal(V.applyView({ filters: { mode: "board", team: "DIRECT" } }, into, board), "board");
  assert.deepEqual(board, { team: "DIRECT", salesperson: "" });
  assert.deepEqual(V.viewColumns([]), V.DEFAULT_COLUMNS);
  // the dialog's values make the body; a user without the sharing right sends no shared / team
  const fields = V.viewDialogFields({ mode: "list", columns: ["cStage"] });
  assert.ok(!fields.some((f) => f.id === "shared"));
  assert.equal(fields.find((f) => f.id === "col_cStage").value, true);
  assert.equal(fields.find((f) => f.id === "col_cType").value, false);
  assert.ok(V.viewDialogFields({ mode: "board", canShare: true, teams: [{ code: "DIRECT" }] }).some((f) => f.id === "team"));
  assert.ok(!V.viewDialogFields({ mode: "board" }).some((f) => f.id.startsWith("col_")));
  const p = V.viewPayload({ name: " Big ", isDefault: true, shared: true, team: "DIRECT", col_cStage: true }, "list", lf, {});
  assert.equal(p.name, "Big");
  assert.equal(p.screen, "crm.pipeline");
  assert.deepEqual(p.columns, ["iNo", "cName", "cStage"]);
  assert.equal(p.team, "DIRECT");
  assert.equal(V.viewPayload({ name: "x", shared: false, team: "DIRECT" }, "list", lf, {}).team, "");
});

test("the views selector: grouped mine / team / company, the default one, the buttons by right, the error with a retry", () => {
  const views = [
    { id: 1, name: "Mine", mine: true, shared: false, team: "", isDefault: false, filters: { mode: "list" } },
    { id: 2, name: "Team <A>", mine: false, shared: true, team: "DIRECT", isDefault: true, filters: { mode: "list" } },
    { id: 3, name: "All", mine: false, shared: true, team: "", isDefault: true, filters: { mode: "list" } },
    { id: 4, name: "Board", mine: true, shared: false, team: "", isDefault: false, filters: { mode: "board" } },
  ];
  assert.equal(V.defaultView(views).id, 2, "the team's default before the company's");
  assert.equal(V.defaultView([{ ...views[0], isDefault: true }, views[1]]).id, 1, "mine first");
  assert.equal(V.defaultView([]), null);
  const g = V.groupViews(views, "list");
  assert.deepEqual([g.mine.map((v) => v.id), g.team.map((v) => v.id), g.company.map((v) => v.id)], [[1], [2], [3]]);
  let html = V.viewsBarHtml({ views, mode: "list", current: views[1], canShare: false });
  assert.match(html, /<optgroup label="My views"><option value="1" >Mine<\/option>/);
  assert.match(html, /<option value="2" selected>Team &lt;A&gt; \(default\)/);
  assert.doesNotMatch(html, /value="4"/, "a kanban view is not offered in the list");
  assert.doesNotMatch(html, /crmViewUpdate/, "a shared view without the right: no update / delete");
  html = V.viewsBarHtml({ views, mode: "list", current: views[1], canShare: true });
  assert.match(html, /id="crmViewDelete" aria-label="Delete the view Team &lt;A&gt;"/);
  assert.match(V.viewsBarHtml({ views, mode: "list", current: views[0] }), /id="crmViewUpdate"/);
  assert.match(V.viewsBarHtml({ views: null, mode: "list" }), /Loading/);
  assert.match(V.viewsBarHtml({ views: [], mode: "list", error: { code: "generic" } }), /id="crmViewsRetry"/);
});

test("the list draws the columns of the saved view, and the score and duplicate badges only when the lead has them", async () => {
  S.setUser(REP);
  P.viewState.columns = ["iNo", "cName", "cSource"];
  Object.assign(P.listFilters, { type: "", team: "", stage: "", salesperson: "", status: "", tag: "", q: "", page: 1 });
  const items = [{ iNo: 9, cName: "Deal", cPartnerName: "", cType: "lead", cSource: "WEB", iScore: 82, iDuplicates: 2, cStatus: "open", lActive: true },
    { iNo: 10, cName: "Other", cPartnerName: "", cType: "lead", cSource: "", cStatus: "open", lActive: true }];
  answer = (url) => (url.includes("v1/crm/leads?") ? { status: 200, data: { total: 2, page: 1, size: 25, items } } : { status: 200, data: { items: [] } });
  const v = resolve("/crm/pipeline?view=list");
  await v.load(); v.render();
  const html = view();
  assert.match(html, /<th class="" scope="col">Source<\/th>/);
  assert.doesNotMatch(html, /scope="col">Stage</);
  assert.match(html, /crm-score-high"[^>]*>Score 82</);
  assert.match(html, /crm-dup">2 possible duplicate\(s\)</);
  assert.equal((html.match(/class="badge crm-score /g) || []).length, 1, "no badge on a lead without a score");
  P.viewState.columns = null;
  assert.equal(V.scoreOf({ dScore: "41.5" }), 41.5);
  assert.equal(V.scoreBadge({}), "");
  assert.equal(V.duplicatesOf({ duplicates: [{}, {}] }), 2);
  assert.equal(V.duplicateBadge(0), "");
  assert.match(V.duplicatesHtml([{ iNo: 4, cName: "Twin <co>", cEmail: "a@b.c" }]), /href="#\/crm\/pipeline\/4">Twin &lt;co&gt;<\/a>/);
  assert.deepEqual(V.duplicateItems({ items: [1] }), [1]);
  assert.deepEqual(V.duplicateItems(null), []);
});

test("the lead form: the history's audit and document items, the related panel, the duplicates; the panel's error has a retry", async () => {
  S.setUser({ ...MANAGER, permissions: [...ALL, "sales.invoices:view"] });
  const lead = { iNo: 21, cType: "opportunity", cName: "Plant", cStatus: "open", lActive: true, cTeam: "DIRECT", cStage: "NEW", cSalesperson: "boss", cPriority: "1",
    tags: [], dProbability: "10", lProbabilityManual: false, dAutoProbability: "10", iWonOrder: 0, cCurrency: "CAD", iScore: 35, nextActivity: null };
  const related = {
    customer: { cCode: "LAURIER", cName: "Hôtel Laurier", cEmail: "info@laurier.ca", cPhone: "418", lCreditHold: false },
    contacts: [{ cName: "Ann <A>", cEmail: "ann@laurier.ca", cPhone: "", cMobile: "", cTitle: "Buyer", lPrimary: true }],
    opportunities: { count: 1, byCurrency: [{ cCurrency: "CAD", dRevenue: "1000.00", dWeighted: "100.00" }], items: [{ iNo: 22, cName: "Second", dExpectedRevenue: "1000", cCurrency: "CAD", cSalesperson: "boss" }] },
    activities: { open: 2, overdue: 1 },
    invoices: { count: 1, byCurrency: [{ cCurrency: "CAD", posted: 1, drafts: 0, dInvoiced: "500.00" }], items: [{ iNo: 3, cInvoiceNo: "F-1", cDocType: "invoice", cStatus: "posted", dTotal: "500", cCurrency: "CAD" }] },
  };
  let relFails = false;
  answer = (url) => {
    if (url.includes("lookups/")) return { status: 200, data: [] };
    if (url.endsWith("api/v1/crm/leads/21")) return { status: 200, data: lead };
    if (url.includes("leads/21/activities")) return { status: 200, data: { items: [] } };
    if (url.includes("leads/21/history")) return { status: 200, data: { items: [
      { type: "audit", cOp: "win", cEvent: "close", cAuthor: "boss", dCreated: "2026-12-03T10:00:00-05:00" },
      { type: "document", iNo: 3, cInvoiceNo: "F-1", cDocType: "invoice", cStatus: "posted", dTotal: "500", cCurrency: "CAD", dCreated: "2026-12-02T10:00:00-05:00" },
    ], next: "" } };
    if (url.includes("leads/21/related")) return relFails ? { status: 500, data: { error: "generic" } } : { status: 200, data: related };
    if (url.includes("leads/21/duplicates")) return { status: 200, data: { items: [{ iNo: 21, cName: "Plant" }, { iNo: 30, cName: "Plant bis" }] } };
    if (url.includes("v1/crm/pipeline")) return { status: 200, data: { stages: STAGES } };
    return { status: 200, data: {} };
  };
  let v = resolve("/crm/pipeline/21");
  assert.ok(await v.load());
  v.render();
  let html = view();
  assert.match(html, /Marked won/);
  assert.match(html, /href="#\/sales\/invoices\/3">Invoice F-1 · posted/);
  assert.match(html, /data-help-f="related"/);
  assert.match(html, /Hôtel Laurier/);
  assert.match(html, /<b>Ann &lt;A&gt;<\/b> <span class="badge">Primary/);
  assert.match(html, /href="mailto:ann@laurier.ca"/);
  assert.match(html, /href="#\/crm\/pipeline\/22">Second/);
  assert.match(html, /1 overdue/);
  assert.match(html, /crm-score-low"[^>]*>Score 35/);
  assert.match(html, /1 possible duplicate\(s\)/, "the lead itself is not its own duplicate");
  assert.match(html, /href="#\/crm\/pipeline\/30">Plant bis/);
  relFails = true;
  v = resolve("/crm/pipeline/21");
  await v.load(); v.render();
  assert.match(view(), /id="crmRelRetry"/);
  // a prospect: the opportunities of the same e-mail; no invoices block without the right
  const p = V.relatedHtml({ customer: null, contacts: [], opportunities: { count: 0, items: [], byCurrency: [] }, activities: { open: 0, overdue: 0 } });
  assert.match(p, /A prospect/);
  assert.match(p, /same e-mail/);
  assert.doesNotMatch(p, /Invoices/);
});

test("the owner report: one row per owner and currency, the totals, the empty state, the query and the error", async () => {
  const report = {
    from: "2026-10-01", to: "2026-12-31", scope: "own",
    owners: [
      { cSalesperson: "boss", overdue: 2, byCurrency: [
        { cCurrency: "CAD", openCount: 2, dOpen: "3000.00", dWeighted: "900.00", wonCount: 1, dWon: "500.00", lostCount: 0, dLost: "0.00" },
        { cCurrency: "USD", openCount: 1, dOpen: "100.00", dWeighted: "10.00", wonCount: 0, dWon: "0.00", lostCount: 1, dLost: "40.00" }] },
      { cSalesperson: "", overdue: 0, byCurrency: [{ cCurrency: "CAD", openCount: 1, dOpen: "10.00", dWeighted: "1.00", wonCount: 0, dWon: "0.00", lostCount: 0, dLost: "0.00" }] },
    ],
    totals: [{ cCurrency: "CAD", openCount: 3, dOpen: "3010.00", dWeighted: "901.00", wonCount: 1, dWon: "500.00", lostCount: 0, dLost: "0.00" },
      { cCurrency: "USD", openCount: 1, dOpen: "100.00", dWeighted: "10.00", wonCount: 0, dWon: "0.00", lostCount: 1, dLost: "40.00" }],
  };
  const rows = V.reportRows(report);
  assert.deepEqual(rows.map((r) => [r.owner, r.first, r.line.cCurrency]), [["boss", true, "CAD"], ["boss", false, "USD"], ["", true, "CAD"]]);
  const html = R.reportTableHtml(report);
  assert.match(html, /data-owner="boss">boss<\/a>/);
  assert.match(html, /\(no owner\)/);
  assert.match(html, /<tfoot>.*Total/s);
  assert.match(html, /data-label="Overdue activities"><span class="badge crm-due-overdue">2</);
  assert.match(R.reportTableHtml({ owners: [], totals: [] }), /No lead for these filters/);
  assert.match(R.reportKpisHtml(report), /Open pipeline \(USD\)/);
  assert.equal(R.reportKpisHtml({ totals: [] }), "");
  assert.equal(V.reportQuery({ from: "2026-10-01", to: "", team: "A B", salesperson: "" }), "from=2026-10-01&team=A%20B");
  assert.deepEqual(R.quarterOf(new Date(2026, 10, 15)), { from: "2026-10-01", to: "2026-12-31" });
  assert.deepEqual(R.quarterOf(new Date(2027, 1, 2)), { from: "2027-01-01", to: "2027-03-31" });
  S.setUser({ ...MANAGER, permissions: [...ALL, "crm.report:view"] });
  answer = (url) => (url.includes("reports/owners") ? { status: 200, data: report } : { status: 200, data: [] });
  const v = R.crmReportView();
  await v.load(); v.render();
  assert.match(view(), /<h1>Pipeline by owner<\/h1>/);
  assert.match(view(), /You see your leads and the leads nobody owns/);
  assert.match(view(), /for="crmRepFrom"/);
  assert.ok(sent.some((s) => s.url.includes("v1/crm/reports/owners?from=")));
  answer = () => ({ status: 500, data: { error: "generic" } });
  await v.load(); v.render();
  assert.match(view(), /id="crmRetry"/);
});

// ------------------------------------------------------------------ assignment, scoring, web form (wave W2 task C)
test("the assignment, scoring and web form tabs of the CRM setup are hand-written screens of crm.setup", async () => {
  const A = await load("screens/crm-setup.js");
  for (const [k, route] of [["crmassign", "/crm/setup/assignment"], ["crmscoring", "/crm/setup/scoring"], ["crmwebform", "/crm/setup/web-form"]]) {
    assert.equal(RES[k].route, route);
    assert.equal(RES[k].screen, "crm-automation");
    assert.equal(routes.routeOf(route).key, k);
    assert.equal(U.screenOf(RES[k]), "crm.setup");
    assert.equal(U.helpBase(RES[k]), "crm.setup." + k);
  }
  assert.equal(routes.activeMenuRoute("/crm/setup/web-form"), "/crm/setup");
  assert.equal(A.FEATURE, "crm.advanced");
  assert.ok(A.PLAN_CODES.includes("upgrade_required"));
});

test("the rules of the CRM setup: move, change kind, the highest score, the body sent", async () => {
  const A = await load("screens/crm-setup.js");
  const rows = [{ n: 1 }, { n: 2 }, { n: 3 }];
  assert.deepEqual(A.moveRow(rows, 0, 1).map((r) => r.n), [2, 1, 3]);
  assert.deepEqual(A.moveRow(rows, 2, -1).map((r) => r.n), [1, 3, 2]);
  assert.equal(A.moveRow(rows, 0, -1), rows); // already first: unchanged
  assert.equal(A.moveRow(rows, 2, 1), rows);
  assert.deepEqual(A.rekind({ cKind: "field", cField: "cEmail", iPoints: 15 }, "recency"), { cKind: "recency", iDays: 7, iPoints: 15 });
  assert.deepEqual(A.blankScoreRule("value"), { cKind: "value", iPoints: 10, dMin: "10000" });
  assert.deepEqual(A.blankScoreRule("source"), { cKind: "source", iPoints: 10, cValue: "" });
  assert.deepEqual(A.blankAssignRule(), { cKind: "territory", cValue: "", cTeam: "", cUser: "" });
  assert.equal(A.maxScore([{ iPoints: 60 }, { iPoints: "70" }, { iPoints: -20 }]), 100); // negative points never raise it; kept at 100
  assert.equal(A.maxScore([{ iPoints: 10 }, { iPoints: "15" }]), 25);
  assert.equal(A.maxScore([]), 0);
  assert.equal(A.clampScore(-5), 0);
  assert.deepEqual(A.scoreRulesOut([
    { cKind: "recency", iDays: "14", iPoints: "20", cField: "cEmail" },
    { cKind: "value", dMin: 5000, iPoints: "5" },
    { cKind: "field", cField: "cPhone", iPoints: "10", cValue: "x" },
    { cKind: "territory", cValue: "QC,ON", iPoints: "-5" },
  ]), [
    { cKind: "recency", iPoints: 20, iDays: 14 },
    { cKind: "value", iPoints: 5, dMin: "5000" },
    { cKind: "field", iPoints: 10, cField: "cPhone" },
    { cKind: "territory", iPoints: -5, cValue: "QC,ON" },
  ]);
  assert.match(A.ruleText({ cKind: "recency", iDays: 7 }), /7/);
  assert.match(A.ruleText({ cKind: "value", dMin: "1000" }), /≥ 1000/);
});

test("the texts of the CRM automation screen exist in both languages", () => {
  const src = readFileSync(join(STATIC, "js", "screens", "crm-setup.js"), "utf-8");
  const keys = new Set([...src.matchAll(/t\("((?:crm\.auto|crm\.tab)\.[A-Za-z.]*[A-Za-z])"/g)].map((m) => m[1]));
  for (const k of ["territory", "source", "value", "recency", "field"]) keys.add("crm.auto.kind." + k);
  for (const k of ["cValue.source", "cValue.territory", "web.snippetFR", "web.snippetEN", "web.newTokenDone", "saved"]) keys.add("crm.auto." + k);
  for (const k of ["crm.tab.assign", "crm.tab.scoring", "crm.tab.webForm"]) keys.add(k);
  const missing = [...keys].flatMap((k) => ["fr", "en"].filter((l) => !(k in window.ERP_I18N[l])).map((l) => `${l} ${k}`));
  assert.deepEqual(missing, []);
  assert.ok(keys.size > 40);
});

test("CRM setup read-only roles still copy the snippet; the error field is escaped; the CRM dialog uses card-actions", () => {
  const src = readFileSync(join(STATIC, "js", "screens", "crm-setup.js"), "utf-8");
  const copy = src.indexOf('$$("[data-copy]")');
  const roReturn = src.indexOf("if (ro) return;");
  assert.ok(copy > 0 && roReturn > 0 && copy < roReturn, "Copy is wired before the read-only return");
  assert.match(src, /CSS\.escape\(String\(err\.field\)\)/);
  const dialog = readFileSync(join(STATIC, "js", "screens", "crm-dialog.js"), "utf-8");
  assert.doesNotMatch(dialog, /form-bar/);
  assert.match(dialog, /class="card-actions"/);
});

// ------------------------------------------------------------------ wave 7 task D: quotes of an opportunity, roles
test("a quote from an opportunity: the body, the button by status and permission, the list of the related panel", () => {
  const opp = { iNo: 40, cType: "opportunity", cStatus: "open", cCustomer: "LAURIER" };
  assert.deepEqual(Q.quoteBody(opp), { iOpportunity: 40, cCustomer: "LAURIER" });
  const all = () => true;
  assert.equal(Q.canCreateQuote(opp, all), true);
  assert.equal(Q.canCreateQuote({ ...opp, cType: "lead" }, all), false, "a lead is qualified first");
  assert.equal(Q.canCreateQuote({ ...opp, cStatus: "won" }, all), false);
  assert.equal(Q.canCreateQuote(opp, (s, a) => !(s === "sales.quotes" && a === "create")), false, "a role without sales.quotes:create");
  assert.equal(Q.quoteHref(7), "#/sales/quotes/7");
  assert.deepEqual(Q.quoteItems({ items: [{ id: 1 }] }), [{ id: 1 }]);
  assert.deepEqual(Q.quoteItems([{ id: 2 }]), [{ id: 2 }]);
  assert.deepEqual(Q.quoteItems(null), []);
  const html = Q.quotesListHtml([{ id: 7, cQuoteNo: "Q-<7>", cStatus: "sent", iCurrentRevision: 2, dTotal: "1241.73", cCurrency: "CAD" }]);
  assert.match(html, /href="#\/sales\/quotes\/7">Q-&lt;7&gt;<\/a>/);
  assert.match(html, /rev\. 2/);
  assert.match(html, />Sent</);
  assert.match(html, /\$1,241\.73/);
  assert.match(Q.quotesListHtml([]), /No quote for this opportunity yet/);
  assert.equal(Q.quotesBlockHtml({ hidden: true, items: [] }), "", "hidden when the route or the role has none");
  assert.match(Q.quotesBlockHtml({ hidden: false, items: null, error: { code: "generic" } }), /id="crmQuotesRetry"/);
  assert.match(Q.quotesBlockHtml({ hidden: false, items: null, error: null }), /Loading/);
});

test("the lead form: Create quote posts the opportunity and opens the quote editor; the quotes list; hidden on 404", async () => {
  S.setUser({ ...MANAGER, permissions: [...ALL, "sales.quotes:view", "sales.quotes:create"] });
  const lead = { iNo: 40, cType: "opportunity", cName: "Plant", cStatus: "open", lActive: true, cTeam: "DIRECT", cStage: "NEW", cSalesperson: "boss", cPriority: "1",
    cCustomer: "LAURIER", tags: [], dProbability: "10", lProbabilityManual: false, dAutoProbability: "10", iWonOrder: 0, cCurrency: "CAD", nextActivity: null };
  let quotesAnswer = { status: 200, data: { items: [{ id: 7, cQuoteNo: "S-0007", cStatus: "draft", iCurrentRevision: 1, dTotal: "1241.73", cCurrency: "CAD" }] } };
  let created = { status: 201, data: { id: 9, cQuoteNo: "S-0009" } };
  answer = (url, method) => {
    if (url.includes("lookups/")) return { status: 200, data: [] };
    if (url.endsWith("api/v1/crm/leads/40")) return { status: 200, data: lead };
    if (url.includes("leads/40/activities")) return { status: 200, data: { items: [] } };
    if (url.includes("leads/40/history")) return { status: 200, data: { items: [], next: "" } };
    if (url.includes("leads/40/related")) return { status: 200, data: { customer: null, contacts: [], opportunities: { count: 0, items: [], byCurrency: [] }, activities: { open: 0, overdue: 0 } } };
    if (url.includes("leads/40/duplicates")) return { status: 200, data: { items: [] } };
    if (url.includes("leads/40/quotes")) return quotesAnswer;
    if (url.endsWith("api/v1/quotes") && method === "POST") return created;
    if (url.includes("v1/crm/pipeline")) return { status: 200, data: { stages: STAGES } };
    return { status: 200, data: {} };
  };
  let v = resolve("/crm/pipeline/40");
  assert.ok(await v.load());
  v.render();
  let html = view();
  assert.match(html, /id="crmQuote"[^>]*>.*Create quote/);
  assert.match(html, /data-help-f="quotes"/);
  assert.match(html, /href="#\/sales\/quotes\/7">S-0007<\/a>/);
  assert.match(html, />Draft</);
  // Create quote: POST /api/v1/quotes {iOpportunity, cCustomer}, then the editor of the new quote
  sent.length = 0;
  location.hash = "#/crm/pipeline/40";
  await v.quote();
  const post = sent.find((x) => x.method === "POST");
  assert.ok(post.url === "api/v1/quotes", post.url);
  assert.deepEqual(post.body, { iOpportunity: 40, cCustomer: "LAURIER" });
  assert.equal(location.hash, "#/sales/quotes/9");
  // refused (the Free plan's quota): no navigation, the button is usable again
  created = { status: 409, data: { error: "quota_exhausted" } };
  location.hash = "#/crm/pipeline/40";
  await v.quote();
  assert.equal(location.hash, "#/crm/pipeline/40");
  // no customer saved yet: nothing is sent
  v = resolve("/crm/pipeline/40");
  lead.cCustomer = "";
  await v.load(); v.render();
  sent.length = 0;
  await v.quote();
  assert.equal(sent.filter((x) => x.method === "POST").length, 0);
  lead.cCustomer = "LAURIER";
  // the quotes route is not there (404) or refused (403): no block, no error; a 500 has a retry
  for (const status of [404, 403]) {
    quotesAnswer = { status, data: { error: status === 404 ? "not_found" : "forbidden" } };
    v = resolve("/crm/pipeline/40");
    await v.load(); v.render();
    assert.doesNotMatch(view(), /crm-rel-quotes/, String(status));
    assert.doesNotMatch(view(), /id="crmQuotesRetry"/);
  }
  quotesAnswer = { status: 500, data: { error: "generic" } };
  v = resolve("/crm/pipeline/40");
  await v.load(); v.render();
  assert.match(view(), /id="crmQuotesRetry"/);
  // a role without the quotes: no button, no list, the route is not even asked
  S.setUser(MANAGER);
  sent.length = 0;
  v = resolve("/crm/pipeline/40");
  await v.load(); v.render();
  html = view();
  assert.doesNotMatch(html, /id="crmQuote"/);
  assert.doesNotMatch(html, /crm-rel-quotes/);
  assert.ok(!sent.some((x) => x.url.includes("/quotes")));
});

test("roles: a preset fills the permissions, the scope and the descriptions; the save sends the scope and the preset", async () => {
  const preset = { cPreset: "rep", cDescFR: "Représentant des ventes", cDescEN: "Sales representative", cRecordScope: "own",
    permissions: ["crm.pipeline:view", "crm.pipeline:edit", "sales.quotes:view", "sales.quotes:send"] };
  const r = RL.applyPreset({ cCode: "REP", cDescFR: "", cDescEN: "Mine", cCopyFrom: "USER", cRecordScope: "all" }, preset);
  assert.equal(r.role.cPreset, "rep");
  assert.equal(r.role.cCopyFrom, "", "a preset or a role, not both");
  assert.equal(r.role.cRecordScope, "own");
  assert.equal(r.role.cDescFR, "Représentant des ventes");
  assert.equal(r.role.cDescEN, "Mine", "a typed description stays");
  assert.deepEqual(r.map["sales.quotes"].sort(), ["send", "view"]);
  assert.equal(RL.applyPreset({ cPreset: "rep" }, undefined).role.cPreset, "");
  assert.deepEqual(RL.roleBody({ cCode: "REP", cDescFR: "x", cDescEN: "", lActive: true, cRecordScope: "team", cPreset: "rep" }, ["crm.pipeline:view"], true),
    { cDescFR: "x", cDescEN: "", lActive: true, cRecordScope: "team", permissions: ["crm.pipeline:view"], cCode: "REP", cPreset: "rep" });
  assert.deepEqual(RL.roleBody({ cCode: "B", cDescFR: "x", lActive: true, cCopyFrom: "USER" }, [], true).cCopyFrom, "USER");
  assert.ok(!("cCode" in RL.roleBody({ cCode: "B", cDescFR: "x", lActive: true }, [], false)));
  assert.equal(RL.roleBody({ cDescFR: "x" }, [], false).cRecordScope, "own");
  // the screen: the preset and the scope fields, with their labels; the new quote actions have labels in both languages
  answer = (url) => {
    if (url === "api/permissions") return { status: 200, data: [{ cScreen: "sales.quotes", cModule: "sales", actions: ["view", "create", "edit", "approve", "send", "accept", "revise"] }] };
    if (url === "api/roles") return { status: 200, data: { items: [] } };
    if (url === "api/v1/roles/presets") return { status: 200, data: [preset] };
    return { status: 200, data: {} };
  };
  const v = RL.roleFormView("");
  await v.load(); v.render();
  const html = view();
  assert.match(html, /id="rlPreset"[\s\S]*Sales representative/);
  assert.match(html, /id="rlScope"[\s\S]*Own \(theirs and unassigned\)[\s\S]*Team[\s\S]*All/);
  for (const a of ["merge", "send", "accept", "revise", "reprice", "approve"]) for (const l of ["fr", "en"]) assert.ok(`rl.act.${a}` in I[l], `${l} rl.act.${a}`);
  for (const k of ["rl.scope", "rl.scope.own", "rl.scope.team", "rl.scope.all", "rl.scope.help", "rl.preset", "rl.presetNone", "rl.presetHelp"]) for (const l of ["fr", "en"]) assert.ok(k in I[l], `${l} ${k}`);
});

// ------------------------------------------------------------------ wave 8 (UI report B)
const ST8 = await load("stamp.js");
const D8 = await load("screens/crm-dialog.js");
const inLang8 = async (l, fn) => { const was = core.lang; core.setLangValue(l); try { return await fn(); } finally { core.setLangValue(was); } };

test("B-07: a probability is written in the UI's language, never raw", async () => {
  assert.equal(C.probText("10.00"), "10 %");
  assert.equal(C.probText("12.5"), "12.5 %");
  assert.equal(C.probText(""), "");
  await inLang8("fr", () => {
    assert.equal(C.probText("10.00"), "10\u00a0%");
    assert.equal(C.probText("12.5"), "12,5\u00a0%");
  });
  // the history: "Probability (%): — → 10", not "10.00"
  assert.equal(C.changeText({ cField: "dProbability", cLabelKey: "crm.lead.dProbability", cOld: "", cNew: "10.00" }).to, "10");
  const stage = RES.crmstages.columns.find((c) => c.f === "dDefaultProbability");
  assert.equal(stage.fmt("30.00"), "30 %");
});

test("B-21: the history names the stage (and the other codes of a master) when the screen knows it", () => {
  const names = { cStage: (v) => ({ NEW: "New", QUAL: "Qualified" })[v] || "" };
  assert.deepEqual(C.changeText({ cField: "cStage", cLabelKey: "crm.lead.cStage", cOld: "NEW", cNew: "QUAL" }, names), { label: "Stage", from: "New", to: "Qualified" });
  assert.equal(C.changeText({ cField: "cStage", cLabelKey: "crm.lead.cStage", cOld: "", cNew: "GONE" }, names).to, "GONE", "an unknown code stays");
});

test("B-06: the CRM history shows a moment as the quotes do (the company's wall clock)", () => {
  const at = "2026-12-23T06:18:00-05:00";
  const html = V.historyItemHtml({ type: "audit", cOp: "create", dCreated: at, cAuthor: "ui-b" });
  assert.ok(html.includes(ST8.fmtStamp(at)), html);
  assert.ok(!html.includes(core.fmtDateTime(at)) || core.fmtDateTime(at) === ST8.fmtStamp(at));
});

test("B-12: the filters of the pipeline list and the history write the colon of the UI's language", async () => {
  assert.equal(C.colon(), ":");
  await inLang8("fr", () => assert.equal(C.colon(), "\u00a0:"));
});

test("B-18: in the Save view dialog, 'Shared with' is enabled only while the view is shared", async () => {
  const fields = V.viewDialogFields({ mode: "board", canShare: true, teams: [{ code: "EAST", label: "East team" }] });
  assert.equal(fields.find((f) => f.id === "team").enabledBy, "shared");
  const shared = el("#crmd_shared"), team = el("#crmd_team");
  shared.checked = false;
  team.disabled = false;
  const open = D8.formDialog({ title: "t", fields });
  assert.equal(team.disabled, true);
  shared.checked = true;
  shared.on.change();
  assert.equal(team.disabled, false);
  el("#crmd_name").value = "Mine";
  el("form").on.submit({ preventDefault() {} });
  await open;
});

test("B-14: confirmDialog answers true on OK and false on cancel, without the browser's confirm()", async () => {
  const ok = D8.confirmDialog({ title: "Delete", text: "Sure?" });
  await el("form").on.submit({ preventDefault() {} });
  assert.equal(await ok, true);
});

test("confirmDialog closes as cancelled when the user leaves the screen (no action on a screen left behind)", async () => {
  const listeners = {};
  const add = globalThis.window.addEventListener;
  const remove = globalThis.window.removeEventListener;
  globalThis.window.addEventListener = (type, fn) => { listeners[type] = fn; };
  globalThis.window.removeEventListener = (type, fn) => { if (listeners[type] === fn) delete listeners[type]; };
  try {
    const answer = D8.confirmDialog({ title: "Delete", text: "Sure?", danger: true });
    assert.equal(typeof listeners.hashchange, "function");
    listeners.hashchange();
    assert.equal(await answer, false);
    assert.equal(listeners.hashchange, undefined);
  } finally {
    globalThis.window.addEventListener = add;
    globalThis.window.removeEventListener = remove;
  }
});

// ------------------------------------------------------------------ decision 0045: the screens on a real tree
// These drive the screen as a user does (type, click, drag, press a key) on tests/js/minidom.mjs: what is drawn again,
// what is kept, where the focus is and what is sent.
const LEAD = {
  iNo: 12, iVersion: 4, cType: "opportunity", cName: "ERP for 3 plants", cStatus: "open", lActive: true, cTeam: "DIRECT", cStage: "NEW", cSalesperson: "mbenali", cPriority: "1",
  cCustomer: "", cPartnerName: "Usinage Tremblay", cContactName: "Ann", cTitle: "", cFunction: "", cLang: "fr", cEmail: "ann@example.com", cPhone: "", cMobile: "", cWebsite: "",
  cAddress1: "", cAddress2: "", cCity: "", cProvince: "QC", cZipCode: "", cCountry: "CA", dExpectedRevenue: "1000", cCurrency: "CAD", dProbability: "10", lProbabilityManual: false,
  dAutoProbability: "10", dExpectedClose: "2027-02-15", cSource: "", cMedium: "", cCampaign: "", cReferredBy: "", cConsent: "none", dConsentDate: "", lOptOut: false, cNotes: "", tags: [], iWonOrder: 0,
};
const ACT = { id: 5, cType: "CALL", cSummary: "Call back", cAssignedUser: "mbenali", dDeadline: "2026-12-01", cState: "overdue", cStatus: "open", dRemindAt: "", cFeedback: "", cNote: "",
  cResModel: "crm_leads", iResId: 12, record: { iNo: 12, cName: "ERP for 3 plants" } };
const PEOPLE = [{ code: "amorin", label: "Alice Morin" }, { code: "MBenali", label: "M. Benali" }];
// A server: `db` is what it holds, `on(url, method, body)` answers first when it returns something
function server(db = {}, on = () => null) {
  const s = { lead: { ...LEAD }, acts: [{ ...ACT }], people: PEOPLE, customers: [], stages: STAGES, ...db,
    history: [{ type: "message", cKind: "note", cAuthor: "boss", dCreated: "2026-12-01T10:00:00-05:00", cBody: "older", changes: [] }] };
  answer = (url, method, body) => {
    const own = on(url, method, body, s);
    if (own) return own;
    const ok = (data) => ({ status: 200, data: JSON.parse(JSON.stringify(data)) }); // an answer is a copy
    if (url.includes("lookups/salespersons")) return s.people ? ok(s.people) : { status: 403, data: { error: "forbidden" } };
    if (url.includes("lookups/customers")) return ok(s.customers);
    if (url.includes("lookups/crm_teams")) return ok([{ code: "DIRECT", label: "Direct sales" }]);
    if (url.includes("lookups/crm_stages")) return ok(STAGES.concat(s.stages).map((x) => ({ code: x.cCode, label: x.cDescEN })));
    if (url.includes("lookups/crm_lost_reasons")) return ok([{ code: "PRICE", label: "Price" }]);
    if (url.includes("lookups/crm_tags")) return ok([{ code: "BIG", label: "Large account" }]);
    if (url.includes("lookups/")) return ok([]);
    if (url.includes("v1/crm/pipeline")) return ok({ stages: s.stages.map((x) => ({ count: 0, totals: [], cards: [], ...x })) });
    if (/leads\/12$/.test(url) && method === "GET") return ok(s.lead);
    if (/leads\/12\/stage$/.test(url)) return ok(Object.assign(s.lead, { cStage: body.cStage, iVersion: s.lead.iVersion + 1 }));
    if (/leads\/12\/lose$/.test(url)) return ok(Object.assign(s.lead, { cStatus: "lost", iVersion: s.lead.iVersion + 1 }));
    if (/leads\/12$/.test(url) && method === "PUT") return ok(Object.assign(s.lead, body, { iVersion: s.lead.iVersion + 1 }));
    if (/leads\/12\/activities$/.test(url)) return method === "GET" ? ok({ items: s.acts }) : ok({ id: 9 });
    if (url.includes("leads/12/history")) return ok({ items: s.history, next: "x" });
    if (url.includes("leads/12/related") || url.includes("leads/12/duplicates")) return { status: 404, data: { error: "not_found" } };
    if (/activities\/5\/cancel$/.test(url)) { s.acts = []; return ok({}); }
    if (url.includes("activities/reminders")) return ok({ items: [] });
    return ok({});
  };
  return s;
}
const tick = () => new Promise((r) => setTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 12; i++) await tick(); };
// Opens a screen on a fresh page; the page is put back and the screen left after the test
async function openOn(t, route, user = REP) {
  const page = openPage();
  sent.length = 0;
  S.clearLookups();
  S.setUser(user);
  location.hash = "#" + route;
  const routed = []; // what the router draws: its listener is the first one of the window, as in main.js
  page.win.addEventListener("hashchange", S.onMove(() => { routed.push(location.hash); S.nextNav(); }));
  t.after(() => { S.nextNav(); S.clearLookups(); page.restore(); core.setLangValue("en"); });
  const v = resolve(route);
  await v.load();
  v.render();
  await settle();
  const $ = (s) => page.doc.querySelector(s);
  const type = (s, value) => { const e = $(s); assert.ok(e, s + " is on the screen"); e.focus(); e.value = value; return fire(e, e.localName === "select" ? "change" : "input"); };
  const click = async (s) => { const e = $(s); assert.ok(e, s + " is on the screen"); e.focus(); fire(e, "click"); await settle(); };
  // what the browser does when the address changes: the event on the window
  const go = async (hash) => { location.hash = hash; const e = fire(page.win, "hashchange").event; await settle(); return e; };
  return { ...page, v, routed, $, $$: (s) => page.doc.querySelectorAll(s), type, click, go, active: () => page.doc.activeElement };
}
const posts = (re) => sent.filter((r) => r.method !== "GET" && re.test(r.url));

test("0045 C10: a note, older history, an activity, a stage click, a refusal: what is typed and not saved stays", async (t) => {
  const s = server({}, (url, method) => (url.endsWith("/win") && method === "POST" ? { status: 422, data: { error: "required", field: "cStage" } } : null));
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cName", "ERP for 4 plants");
  p.type("#f_cNotes", "Budget <confirmed>");
  p.$('[data-tag="BIG"]').checked = true;
  p.type("#crmNote", "first note");
  const kept = (why) => {
    assert.equal(p.$("#f_cName").value, "ERP for 4 plants", why);
    assert.equal(p.$("#f_cNotes").value, "Budget <confirmed>", why);
    assert.equal(p.$('[data-tag="BIG"]').checked, true, why);
  };
  await fire(p.$("#crmNoteForm"), "submit"); await settle();
  assert.deepEqual(posts(/messages$/)[0].body, { cBody: "first note" });
  kept("after a note");
  assert.equal(p.$("#crmNote").value, "", "the note posted is gone from its box");
  assert.equal(p.active().id, "crmNote");
  p.type("#crmNote", "half a note");
  await p.click("#crmTlMore");
  kept("after Older");
  assert.equal(p.$("#crmNote").value, "half a note");
  // somebody else changed the phone meanwhile: it is taken, with the new version
  Object.assign(s.lead, { cPhone: "418 555-0100", iVersion: 7 });
  await p.click("[data-done]");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.equal(posts(/activities\/5\/done$/).length, 1);
  kept("after a finished activity");
  assert.equal(p.$("#f_cPhone").value, "418 555-0100");
  await p.click('[data-stage-to="PROPOSAL"]');
  kept("after a stage click");
  assert.match(p.$("#crmLive").textContent, /Proposal/);
  assert.equal(p.active().dataset.stageTo, "PROPOSAL", "the focus stays on the stage clicked");
  await p.click('[data-act="win"]');
  kept("after a refusal");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  const put = posts(/leads\/12$/)[0].body;
  assert.equal(put.iVersion, 8);
  assert.ok(!("cStage" in put) && !("cType" in put), "a save sends neither the stage nor the type");
  assert.equal(put.cPhone, "418 555-0100");
  assert.equal(put.cName, "ERP for 4 plants");
  assert.deepEqual(put.tags, [{ cTag: "BIG" }]);
  assert.equal(p.$("#crmNote").value, "half a note", "the note is not saved by Save, and not lost");
});

test("0045 C10: a field changed here and by somebody else keeps the typed value and says so; lost keeps it too", async (t) => {
  const s = server();
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cName", "Mine");
  Object.assign(s.lead, { cName: "Theirs", iVersion: 5 });
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.equal(p.$("#f_cName").value, "Mine");
  assert.match(p.$("#crmFormNotice").textContent, /Also changed on the server: Title/);
  await p.click('[data-act="lose"]');
  p.type("#crmd_cLostReason", "PRICE");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.equal(p.$("#f_cName").value, "Mine");
  assert.ok(p.$("#f_cName").hasAttribute("readonly"));
  assert.match(p.$("#crmFormNotice").textContent, /not saved/);
});

test("0045 C1: a stale save says so, keeps the typed values, and Reload takes the server's", async (t) => {
  const s = server({}, (url, method, body, db) => (method === "PUT" && body.iVersion !== db.lead.iVersion ? { status: 409, data: { error: "stale_version", detail: "9" } } : null));
  const p = await openOn(t, "/crm/pipeline/12");
  p.type("#f_cName", "Mine");
  Object.assign(s.lead, { cName: "Theirs", iVersion: 9 });
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(posts(/leads\/12$/)[0].body.iVersion, 4);
  assert.match(p.$("#crmFormError").textContent, /Somebody else saved this lead/);
  assert.equal(p.$("#f_cName").value, "Mine");
  assert.equal(p.active().id, "crmReload");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(p.$("#f_cName").value, "Mine", "sending again overwrites nothing and loses nothing");
  p.type("#crmNote", "to keep");
  await p.click("#crmReload");
  assert.equal(p.$("#f_cName").value, "Theirs");
  assert.equal(p.$("#crmNote").value, "to keep");
  assert.equal(p.$("#crmFormError"), null);
  p.type("#f_cName", "Mine again");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(posts(/leads\/12$/).at(-1).body.iVersion, 9);
  assert.equal(p.$("#crmFormError"), null);
});

test("0045 C10: leaving a changed form asks first; not once it is saved or untouched", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12");
  let after = 0;
  p.win.addEventListener("hashchange", () => { after += 1; }); // the help panel, a dialog
  p.type("#f_cName", "Typed");
  const unload = fire(p.win, "beforeunload").event;
  assert.equal(unload.defaultPrevented, true, "closing the page asks");
  await p.go("#/crm/activities");
  assert.equal(after, 0, "nor do the other listeners see it");
  assert.deepEqual(p.routed, [], "the router does not draw the other screen");
  assert.equal(location.hash, "#/crm/pipeline/12");
  assert.match(p.$(".app-dialog-host").textContent, /Leave without saving\?/);
  await p.click(".app-dialog-host [data-dlg-cancel]");
  assert.equal(p.$("#f_cName").value, "Typed");
  assert.equal(location.hash, "#/crm/pipeline/12");
  await p.go("#/crm/activities");
  await fire(p.$(".app-dialog-host form"), "submit"); await settle();
  assert.equal(location.hash, "#/crm/activities");
  await p.go("#/crm/activities");
  assert.deepEqual(p.routed, ["#/crm/activities"], "answered once");
});

test("0045 C10: an untouched form is left without a question", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12");
  await p.go("#/crm/activities");
  assert.equal(p.$(".app-dialog-host"), null);
  assert.deepEqual(p.routed, ["#/crm/activities"]);
});

test("0045 C10: a saved lead leaves without a question; a note half written asks", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12");
  p.type("#f_cName", "Typed");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(fire(p.win, "beforeunload").event.defaultPrevented, false);
  p.type("#crmNote", "half");
  assert.equal(fire(p.win, "beforeunload").event.defaultPrevented, true);
});

test("0045 C2: a lead handed over out of the user's scope goes back to the pipeline with a message", async (t) => {
  let handed = false;
  server({}, (url, method, body, db) => {
    if (method === "PUT") { handed = true; return { status: 200, data: { ...db.lead, ...body, iVersion: 5 } }; }
    return handed && url.includes("leads/12") ? { status: 404, data: { error: "not_found" } } : null;
  });
  const p = await openOn(t, "/crm/pipeline/12");
  p.type("#f_cSalesperson", "amorin");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(posts(/leads\/12$/)[0].body.cSalesperson, "amorin");
  assert.equal(location.hash, "#/crm/pipeline");
  assert.match(p.$("#toasts").textContent, /no longer have access/);
});

test("0045 C4: the pipeline's edit is enough to finish, edit and cancel an activity on its lead", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12", { ...REP, permissions: ["crm.pipeline:view", "crm.pipeline:edit"] });
  assert.ok(p.$('[data-done="5"]') && p.$('[data-more="5"]'));
  await p.click('[data-more="5"]');
  assert.ok(p.$('.crm-menu [data-edit-act="5"]'));
  await p.click('[data-cancel-act="5"]');
  await fire(p.$(".app-dialog-host form"), "submit"); await settle();
  assert.equal(posts(/v1\/activities\/5\/cancel$/).length, 1);
  assert.equal(p.active().id, "crmActsCard", "the focus is not lost with the button");
});

test("0045 C4: without edit on either screen an activity is only read", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12", { ...REP, permissions: ["crm.pipeline:view", "crm.activities:view"] });
  assert.match(p.$("#crmActsCard").textContent, /Call back/);
  assert.equal(p.$("[data-done]"), null);
});

test("0045 C5: users are chosen in a list; an unknown one is kept; a text field when the list cannot be read", async (t) => {
  const s = server();
  const p = await openOn(t, "/crm/pipeline/12");
  const sel = p.$("#f_cSalesperson");
  assert.equal(sel.localName, "select");
  assert.equal(sel.value, "mbenali", "the stored case is kept: nothing looks changed");
  assert.deepEqual(sel.options.map((o) => o.value), ["", "amorin", "mbenali"]);
  assert.equal(p.v.dirty(), false);
  await p.click("#crmPlan");
  assert.equal(p.$("#crmd_cAssignedUser").localName, "select");
  assert.equal(p.$("#crmd_cAssignedUser").value, "mbenali");
  await fire(p.doc.body, "keydown", { key: "Escape" }); await settle();
  assert.equal(p.$(".crm-dialog"), null, "Escape closes the dialog");
  assert.equal(p.active().id, "crmPlan", "the focus goes back to the button");
  assert.deepEqual(C.userOptions(PEOPLE, "gone").map(([v]) => v), ["", "gone", "amorin", "MBenali"]);
  s.people = null; // 403
  S.clearLookups();
  await p.v.load(); p.v.render();
  assert.equal(p.$("#f_cSalesperson").localName, "input");
  assert.equal(p.$("#f_cSalesperson").value, "mbenali");
});

test("0045 C5: the filters of the list, the activities and the owner report choose a salesperson", async (t) => {
  server({}, (url) => (/v1\/(crm\/leads|activities)\?/.test(url) ? { status: 200, data: { total: 0, page: 1, size: 25, items: [], counts: {} } }
    : url.includes("reports/owners") ? { status: 200, data: { rows: [], totals: [], overdue: [], scope: "all" } } : null));
  const p = await openOn(t, "/crm/pipeline?view=list");
  assert.equal(p.$("#crmFSales").localName, "select");
  p.type("#crmFSales", "amorin"); await settle();
  assert.ok(sent.some((r) => /crm\/leads\?.*salesperson=amorin/.test(r.url)));
  assert.equal(p.active().id, "crmFSales", "the focus stays on the filter");
  P.listFilters.salesperson = "";
  const a = resolve("/crm/activities");
  await a.load(); a.render();
  p.type("#caWho", "user"); await settle();
  assert.equal(p.active().id, "caUser");
  p.type("#caUser", "amorin"); await settle();
  assert.ok(sent.some((r) => /v1\/activities\?.*user=amorin/.test(r.url)));
  Object.assign(A.actFilters, { who: "me", user: "", page: 1 });
  const r = R.crmReportView();
  await r.load(); r.render();
  assert.equal(p.$("#crmRepOwner").localName, "select");
});

test("0045 C5, C10: the team leader and the members are chosen in the list; the fields without effect are gone", () => {
  const all = (x) => JSON.stringify(x, (k, v) => (typeof v === "function" ? String(v) : v));
  const teams = all(RES.crmteams), stages = all(RES.crmstages), tags = all(RES.crmtags);
  for (const f of ["dMonthlyTarget", "cAlias"]) assert.ok(!teams.includes(f), f);
  assert.ok(!stages.includes("cRequirements"));
  assert.ok(!tags.includes("iColor"));
  assert.equal((teams.match(/"lookup":"salespersons","orText":true|"orText":true[^}]*"lookup":"salespersons"/g) || []).length, 2, "the leader and the members");
  for (const f of ["lAssignEnabled", "iCapacity", "lPaused"]) assert.ok(teams.includes(f), f + " is used by the assignment (0043)");
});

test("0045 C10: saving a team keeps the values of the hidden fields; the leader is typed when there is no list", async (t) => {
  const team = { cCode: "DIRECT", cDescFR: "Ventes directes", cDescEN: "Direct sales", iSeq: 10, lActive: true, lUseLeads: true, lAssignEnabled: false, cLeader: "boss",
    dMonthlyTarget: "50000.00", cAlias: "ventes", members: [{ iLineNo: 1, cUser: "gone", iCapacity: 0, lPaused: false, lActive: true }] };
  server({ people: null }, (url, method) => (/teams\/DIRECT$/.test(url) ? { status: 200, data: team } : null));
  const p = await openOn(t, "/crm/teams/DIRECT", MANAGER);
  const leader = p.$$("[data-f]").find((e) => e.dataset.f === "cLeader");
  assert.equal(leader.localName, "input");
  assert.equal(leader.value, "boss");
  const save = p.$$("button").find((b) => b.textContent.trim() === "Save");
  await fire(save, "click"); await settle();
  const put = sent.find((r) => r.method === "PUT");
  assert.ok(put, "the team is sent");
  for (const f of ["dMonthlyTarget", "cAlias"]) assert.ok(!(f in put.body) || put.body[f] === team[f], f + " is not erased");
  assert.equal(put.body.members[0].cUser, "gone");
});

const CLOSED_BOARD = { team: "DIRECT", salesperson: "", stages: [
  { ...STAGES[0], lActive: true, count: 1, totals: [{ cCurrency: "CAD", dRevenue: "1000.00", dWeighted: "100.00" }], cards: [card(1, "NEW", "1000")] },
  { cCode: "OLD", cDescFR: "Ancienne", cDescEN: "Old", lActive: false, count: 1, totals: [{ cCurrency: "CAD", dRevenue: "20.00", dWeighted: "2.00" }], cards: [card(2, "OLD", "20")] },
  { ...STAGES[1], lActive: true, count: 0, totals: [], cards: [] },
  { ...STAGES[3], lActive: true, count: 0, totals: [], cards: [] },
  { cCode: "", cDescFR: "", cDescEN: "", lActive: true, count: 1, totals: [{ cCurrency: "CAD", dRevenue: "30.00", dWeighted: "3.00" }], cards: [card(9, "", "30")] }] };
async function openBoard(t, on = () => null, board = CLOSED_BOARD, user = REP) {
  server({}, (url, method, body, db) => on(url, method, body, db) || (url.includes("v1/crm/pipeline") ? { status: 200, data: board } : url.endsWith("/views") ? { status: 200, data: [] } : null));
  Object.assign(P.boardState, { team: "DIRECT", salesperson: "" });
  return openOn(t, "/crm/pipeline", user);
}
async function drag(p, no, to) {
  const from = p.$(`[data-card="${no}"]`), col = p.$(`[data-col="${to}"]`);
  const dataTransfer = { setData() {} };
  fire(from, "dragstart", { dataTransfer });
  const refused = col.classList.contains("drop-no");
  fire(col, "dragover", { dataTransfer });
  fire(col, "drop", { dataTransfer });
  await settle();
  return { refused, dropEffect: dataTransfer.dropEffect };
}

test("0045 C6: an inactive stage and the cards without a stage are shown, marked, and take no card by mouse", async (t) => {
  const p = await openBoard(t);
  const old = p.$('[data-col="OLD"]'), none = p.$('[data-col=""]');
  assert.match(old.querySelector("h2").textContent, /Old\s+Inactive/);
  assert.match(none.querySelector("h2").textContent, /No stage/);
  assert.match(none.textContent, /can no longer be used/);
  assert.equal(old.querySelector(".crm-add") || none.querySelector(".crm-add"), null, "no + in them");
  for (const to of ["OLD", ""]) {
    assert.deepEqual(await drag(p, 1, to), { refused: true, dropEffect: "none" });
    assert.match(p.$("#toasts").textContent, /takes no more cards/);
    assert.equal(p.$("#crmLive").textContent, "", "said once: by the toast");
  }
  assert.equal(posts(/stage$/).length, 0, "nothing sent");
  assert.equal((await drag(p, 9, "PROPOSAL")).refused, false);
  assert.deepEqual(posts(/leads\/9\/stage$/)[0].body, { cStage: "PROPOSAL" }, "a card leaves the column");
});

test("0045 C6: the keyboard skips an inactive stage, takes a card out of one, and the focus follows the card", async (t) => {
  const moved = { ...CLOSED_BOARD, stages: CLOSED_BOARD.stages.filter((s) => s.cCode !== "OLD").map((s) => (s.cCode === "PROPOSAL" ? { ...s, count: 1, cards: [card(2, "PROPOSAL", "20")] } : s)) };
  let now = CLOSED_BOARD;
  const p = await openBoard(t, (url, method) => {
    if (method === "POST") { now = moved; return { status: 200, data: {} }; }
    return url.includes("v1/crm/pipeline") ? { status: 200, data: now } : null;
  });
  const c1 = p.$('[data-card="1"]');
  c1.focus();
  assert.equal(C.neighbourStage(CLOSED_BOARD.stages, "NEW", 1).cCode, "PROPOSAL");
  assert.equal(C.neighbourStage(CLOSED_BOARD.stages, "WON", 1), null, "the column without a stage is not a target");
  assert.equal(C.neighbourStage(CLOSED_BOARD.stages, "", -1).cCode, "WON");
  const c2 = p.$('[data-card="2"]');
  c2.focus();
  fire(c2, "keydown", { key: "ArrowRight", shiftKey: true }); await settle();
  assert.deepEqual(posts(/leads\/2\/stage$/)[0].body, { cStage: "PROPOSAL" });
  assert.equal(p.active().dataset.card, "2");
  assert.equal(p.$('[data-col="OLD"]'), null, "the emptied column is gone");
  assert.match(p.$("#crmLive").textContent, /Proposal/, "the move is announced");
});

test("0045 C6: a refused move puts the card and the totals back and says why", async (t) => {
  const p = await openBoard(t, (url, method) => (method === "POST" ? { status: 422, data: { error: "unknown_ref", field: "cStage" } } : null));
  const c = p.$('[data-card="2"]');
  c.focus();
  fire(c, "keydown", { key: "ArrowRight", shiftKey: true }); await settle();
  assert.equal(p.$('[data-card="2"]').dataset.stage, "OLD");
  assert.match(p.$('[data-col="OLD"]').textContent, /\$20\.00/);
  assert.equal(p.active().dataset.card, "2");
  assert.ok(p.$("#toasts").textContent.length > 0);
  assert.equal(p.$("#crmLive").textContent, "", "said once: by the toast");
});

test("0045 C6: the stage bar shows an inactive stage and no stage, and offers the active ones", async (t) => {
  const s = server({ lead: { ...LEAD, cStage: "" }, stages: CLOSED_BOARD.stages.map((x) => ({ ...x, cards: [], count: 0, totals: [] })) });
  const p = await openOn(t, "/crm/pipeline/12");
  assert.match(p.$(".crm-stage-now").textContent, /No stage/);
  assert.equal(p.$('[data-stage-to=""]'), null);
  assert.equal(p.$('[data-stage-to="OLD"]'), null, "an inactive stage is not offered");
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.equal(s.lead.cStage, "PROPOSAL");
  assert.equal(p.$(".crm-stage-now"), null);
});

test("0045 C7: optimistic totals are exact, half up, with the currency's decimals", () => {
  const c = (no, rev, cur, prob) => card(no, "NEW", rev, cur, prob);
  const b = { stages: [
    { ...STAGES[0], count: 4, totals: [], cards: [c(1, "0.10", "CAD", "50"), c(2, "0.20", "CAD", "50"), c(3, "100.5", "JPY", "50"), c(4, "1.0005", "BHD", "100")] },
    { ...STAGES[1], count: 1, totals: [{ cCurrency: "USD", dRevenue: "1.0000", dWeighted: "1.0000" }], cards: [card(5, "PROPOSAL", "1", "USD", "100")] }] };
  const after = [1, 2, 3, 4].reduce((x, no) => C.moveCard(x, no, "PROPOSAL"), b);
  assert.deepEqual(after.stages[1].totals, [
    { cCurrency: "BHD", dRevenue: "1.001", dWeighted: "1.001" }, { cCurrency: "CAD", dRevenue: "0.30", dWeighted: "0.15" },
    { cCurrency: "JPY", dRevenue: "101", dWeighted: "50" }, { cCurrency: "USD", dRevenue: "1.0000", dWeighted: "1.0000" }]);
  assert.equal(C.moveCard({ stages: [{ ...STAGES[0], cards: [c(1, "5", "", "10")], totals: [] }, { ...STAGES[1], cards: [], totals: [] }] }, 1, "PROPOSAL").stages[1].totals[0].cCurrency, "", "no currency: none is guessed");
});

// ---- converting (C8)
const PROSPECT = { ...LEAD, cType: "lead", cStage: "" };
const CONVERTER = { ...MANAGER, permissions: [...ALL, "sales.customers:view", "sales.customers:create"] };
const converted = (url, method, body, db) => (url.endsWith("/convert") ? { status: 200, data: { ...Object.assign(db.lead, { cType: "opportunity", cStage: "NEW", iVersion: 5 }) } } : null);
const DUPS = [{ cCode: "C77", cName: "Usinage <T>", cEmail: "ann@example.com", lEmail: true, lName: false }];

test("0045 C8: converting creates, links or does nothing; a customer that looks alike can be linked instead", async (t) => {
  server({ lead: { ...PROSPECT }, customers: [{ code: "C1", label: "One" }] }, (...a) => (a[0].includes("customers/duplicates") ? { status: 200, data: DUPS } : converted(...a)));
  const p = await openOn(t, "/crm/pipeline/12", CONVERTER);
  p.type("#f_cPhone", "not saved");
  await p.click('[data-act="convert"]');
  assert.match(p.$(".crm-dialog").textContent, /unsaved changes/);
  assert.equal(p.$("#crmd_action").value, "none");
  assert.equal(p.$("#crmd_cCustomer_w").hidden, true);
  assert.equal(p.$("#crmd_action_n").textContent, "", "no warning while no customer is created");
  assert.ok(sent.some((r) => r.url.endsWith("customers/duplicates?email=ann%40example.com&name=Usinage%20Tremblay")));
  await p.type("#crmd_action", "create");
  assert.match(p.$("#crmd_action_n").textContent, /similar customer may already exist/);
  assert.match(p.$("#crmd_action_n").textContent, /Usinage <T>/);
  assert.equal(p.$("#crmd_action_n").getAttribute("aria-live"), "polite");
  await p.click('[data-conv-link="C77"]');
  assert.equal(p.$("#crmd_action").value, "link");
  assert.equal(p.$("#crmd_cCustomer").value, "C77", "a customer that is not in the list is added to it");
  assert.equal(p.active().id, "crmd_cCustomer");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.deepEqual(posts(/convert$/)[0].body, { action: "link", cTeam: "DIRECT", cSalesperson: "mbenali", cCustomer: "C77" });
  assert.equal(p.$(".crm-dialog"), null);
  assert.equal(p.$("#f_cPhone").value, "not saved");
});

test("0045 C8: creating the customer; an error is under its field and the dialog keeps its values", async (t) => {
  let refuse = { status: 422, data: { error: "required", field: "cPartnerName" } };
  server({ lead: { ...PROSPECT } }, (...a) => (a[0].endsWith("/convert") && refuse ? refuse : a[0].includes("customers/duplicates") ? { status: 500, data: {} } : converted(...a)));
  const p = await openOn(t, "/crm/pipeline/12", CONVERTER);
  await p.click('[data-act="convert"]');
  await p.type("#crmd_cSalesperson", "amorin");
  await p.type("#crmd_action", "link");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.equal(posts(/convert$/).length, 0, "a customer to link is required");
  assert.equal(p.$("#crmd_cCustomer").getAttribute("aria-invalid"), "true");
  await p.type("#crmd_action", "create");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.match(p.$("#crmd_action_e").textContent, /Company/);
  assert.equal(p.$("#crmd_action").value, "create");
  assert.equal(p.$("#crmd_cSalesperson").value, "amorin");
  refuse = { status: 409, data: { error: "limit_reached", detail: "customers" } };
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.equal(p.$("#crmdError").hidden, false);
  refuse = null;
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.deepEqual(posts(/convert$/).at(-1).body, { action: "create", cTeam: "DIRECT", cSalesperson: "amorin" });
  assert.equal(p.$(".crm-dialog"), null);
});

test("0045 C8: creating is offered only with the permission and without a customer already", async (t) => {
  const s = server({ lead: { ...PROSPECT, cCustomer: "C1" }, customers: [{ code: "C1", label: "One" }] }, converted);
  const p = await openOn(t, "/crm/pipeline/12", CONVERTER);
  await p.click('[data-act="convert"]');
  assert.deepEqual(p.$("#crmd_action").options.map((o) => o.value), ["none", "link"]);
  assert.match(p.$("#crmd_action").options[0].textContent, /Keep One/);
  await fire(p.doc.body, "keydown", { key: "Escape" });
  s.lead.cCustomer = "";
  S.setUser(MANAGER);
  await p.v.load(); p.v.render();
  await p.click('[data-act="convert"]');
  assert.deepEqual(p.$("#crmd_action").options.map((o) => o.value), ["none", "link"]);
});

test("the CRM dialog keeps the focus inside, past the fields that do not apply", async (t) => {
  server({ lead: { ...PROSPECT } }, converted);
  const p = await openOn(t, "/crm/pipeline/12", CONVERTER);
  await p.click('[data-act="convert"]');
  assert.equal(p.active().id, "crmd_cTeam");
  const back = fire(p.active(), "keydown", { key: "Tab", shiftKey: true }).event;
  assert.equal(back.defaultPrevented, true);
  assert.equal(p.active().id, "crmdOk");
  fire(p.active(), "keydown", { key: "Tab" });
  assert.equal(p.active().id, "crmd_cTeam");
  assert.equal(p.$("#crmd_cCustomer").disabled, true, "out of the Tab order while it does not apply");
});

// ---- my activities
test("0045 C10: My reminders: loading, the items, empty, an error with a retry; finished from there", async (t) => {
  let rem = { status: 200, data: { items: [{ ...ACT, dRemindAt: "2026-12-01T09:00:00-05:00", dReminded: "2026-12-01T09:03:00-05:00", cSummary: "Call <Ann>" }] } };
  server({}, (url) => (/v1\/activities\/reminders$/.test(url) ? rem : url.includes("v1/activities?") ? { status: 200, data: { total: 1, page: 1, size: 25, items: [{ ...ACT }], counts: { overdue: 3, today: 1, planned: 0 } } } : null));
  assert.match(A.remindersHtml({ items: null, error: null }, [], true), /Loading/);
  const p = await openOn(t, "/crm/activities");
  const box = p.$("#caReminders");
  assert.match(box.textContent, /My reminders/);
  assert.match(box.textContent, /Call <Ann>/);
  assert.match(box.textContent, /Dec 1, 2026|Dec\. 1, 2026/);
  assert.ok(box.querySelector('a[href="#/crm/pipeline/12"]'));
  await p.click("#caRemDone5");
  rem = { status: 200, data: { items: [] } };
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.equal(posts(/v1\/activities\/5\/done$/).length, 1);
  assert.match(p.$("#caReminders").textContent, /No reminder for now/);
  rem = { status: 500, data: { error: "generic" } };
  await p.v.loadReminders();
  assert.ok(p.$('#caReminders [role="alert"]'));
  assert.match(p.$("#caList").textContent, /Call back/, "the list does not depend on the reminders");
  rem = { status: 200, data: { items: [{ ...ACT }] } };
  await p.click("#caRemRetry");
  assert.ok(p.$("#caRemMore5"));
  assert.ok(p.active() !== p.doc.body, "the focus is kept in the block");
});

test("0045 C3: the three figures are the user's own whatever the filter, and open the user's own", async (t) => {
  server({}, (url) => (url.includes("v1/activities?") ? { status: 200, data: { total: 0, page: 1, size: 25, items: [], counts: { overdue: 3, today: 1, planned: 2 } } } : null));
  Object.assign(A.actFilters, { who: "all", status: "done", due: "", page: 1 });
  t.after(() => Object.assign(A.actFilters, { who: "me", user: "", status: "open", due: "", page: 1 }));
  const p = await openOn(t, "/crm/activities");
  assert.deepEqual(p.$$("[data-due] .value").map((e) => e.textContent), ["3", "1", "2"]);
  await p.click('[data-due="overdue"]');
  assert.equal(p.$("#caWho").value, "me");
  assert.ok(sent.at(-1) && sent.some((r) => /activities\?status=open.*due=overdue/.test(r.url) && !r.url.includes("user=")));
  assert.equal(p.active().dataset.due, "overdue", "the focus stays on the figure");
});

// ---- dates, amounts
test("days, percentages and amounts are in the user's language, with the currency's decimals; a day never moves", (t) => {
  t.after(() => core.setLangValue("en"));
  const tz = process.env.TZ;
  for (const zone of ["America/Vancouver", "Pacific/Auckland"]) {
    process.env.TZ = zone;
    assert.match(C.dayText("2026-12-01"), /^Dec\.? 1, 2026$/, zone);
  }
  if (tz === undefined) delete process.env.TZ; else process.env.TZ = tz;
  assert.equal(C.dayText(""), "");
  assert.equal(C.crmMoney("1234.5", "JPY").replace(/[^\d,.]/g, ""), "1,235");
  assert.equal(C.crmMoney("1.0005", "KWD").replace(/[^\d,.]/g, ""), "1.001");
  assert.equal(C.crmMoney("1.005", "CAD"), "$1.01", "half up, not the binary 1.00");
  core.setLangValue("fr");
  assert.match(C.dayText("2026-12-01"), /^1 déc\. 2026$/);
  assert.match(C.crmMoney("1234.5", "CAD"), /^1\s234,50\s\$$/);
  assert.equal(C.probText("12.5"), "12,5\u00a0%");
});

// ---- the styles
test("the CRM styles use the theme's colours and give a phone targets of 40 px", () => {
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8").replace(/\r/g, "").replace(/\/\*[\s\S]*?\*\//g, "");
  const crm = css.split("\n").filter((l) => /\.crm-/.test(l)).join("\n");
  assert.deepEqual(crm.match(/#[0-9a-f]{3,8}\b(?=[;\s}])|rgba?\(/gi) || [], [], "only variables");
  assert.match(css, /\.crm-col\.closed/);
  assert.match(css, /\.crm-stagebar button \{[^}]*min-height: 40px/);
  assert.match(css, /@media \(max-width: 760px\), \(pointer: coarse\) \{\s*\.crm-switch \.btn[\s\S]*?min-height: 40px/);
});

test("the duplicates to review: the focus stays in the list after a dismissal, and comes back when a merge is cancelled", async (t) => {
  const pair = (id) => ({ id, cKind: "customer", cStatus: "open", dScore: "0.9", a: { cCode: "A" + id, cName: "A" }, b: { cCode: "B" + id, cName: "B" }, lEmail: true });
  let items = [pair(1), pair(2)];
  server({}, (url, method) => {
    if (url.endsWith("/dismiss")) { items = items.slice(1); return { status: 200, data: {} }; }
    if (url.includes("merge-preview")) return { status: 409, data: { error: "generic" } };
    return url.includes("crm/duplicates?") && method === "GET" ? { status: 200, data: { total: items.length, page: 1, size: 25, items } } : null;
  });
  const p = await openOn(t, "/crm/duplicates", { ...MANAGER, permissions: ["crm.duplicates:view", "crm.duplicates:edit", "crm.duplicates:merge", "sales.customers:view"] });
  await p.click('[data-dismiss="1"]');
  assert.equal(p.$('[data-dismiss="1"]'), null);
  assert.equal(p.active().dataset.merge || p.active().dataset.dismiss, "2");
  await p.click('[data-merge="2"]');
  assert.equal(p.active().id, "dupCancel");
  await p.click("#dupCancel");
  assert.equal(p.active().dataset.merge, "2");
});

test("the import: a file is asked for on its field, which is marked and has the focus", async (t) => {
  server({}, (url) => (url.includes("import") ? { status: 200, data: { items: [], total: 0, fields: {} } } : null));
  const p = await openOn(t, "/crm/import", { ...MANAGER, permissions: ["crm.import:view", "crm.import:create"] });
  const form = p.$("#impFile").closest("form") || p.$("#impUpload");
  await fire(form, form.localName === "form" ? "submit" : "click"); await settle();
  assert.equal(p.$("#impFile").getAttribute("aria-invalid"), "true");
  assert.equal(p.active().id, "impFile");
  assert.ok(p.$("#impFile_e").textContent);
});

// ------------------------------------------------------------------ slow and crossed answers, stacked dialogs, history
const later = (ms, r) => new Promise((done) => setTimeout(() => done(r), ms));
const rest = (ms) => new Promise((done) => setTimeout(done, ms));
const created = (extra = {}) => ({ ...LEAD, iNo: 77, iVersion: 1, ...extra });

test("a new lead clicked twice is created once, until the screen is left; what is typed meanwhile cannot be lost", async (t) => {
  server({}, (url, method) => (method === "POST" && /crm\/leads$/.test(url) ? later(40, { status: 201, data: created() }) : /leads\/77$/.test(url) ? later(60, { status: 200, data: created() }) : null));
  const p = await openOn(t, "/crm/pipeline/new", MANAGER);
  p.type("#f_cName", "New one");
  fire(p.$("#crmLeadForm"), "submit");
  fire(p.$("#crmLeadForm"), "submit");
  await settle();
  assert.ok(p.$("#crmLeadForm").hasAttribute("inert"), "nothing can be typed while it is created");
  p.$("#f_cPhone").focus();
  assert.notEqual(p.active().id, "f_cPhone");
  assert.match(p.$("#crmLive").textContent, /Creating/);
  await rest(60); // created; the read that follows is on its way
  fire(p.$("#crmLeadForm"), "submit");
  await rest(100);
  assert.equal(posts(/crm\/leads$/).length, 1);
  assert.equal(location.hash, "#/crm/pipeline/77");
  assert.ok(p.$("#crmLeadForm").hasAttribute("inert"), "still inert until the lead's own screen is drawn");
});

test("a creation refused or unanswered can be sent again: always with the same Idempotency-Key", async (t) => {
  let n = 0;
  server({}, (url, method) => {
    if (method !== "POST" || !/crm\/leads$/.test(url)) return /leads\/77$/.test(url) ? { status: 200, data: created() } : null;
    n += 1;
    if (n === 1) throw new TypeError("Failed to fetch"); // the answer never came
    return n === 2 ? { status: 422, data: { error: "invalid_value", field: "cEmail" } } : { status: 201, data: created() };
  });
  const p = await openOn(t, "/crm/pipeline/new", MANAGER);
  p.type("#f_cName", "New one");
  const submit = async () => { await fire(p.$("#crmLeadForm"), "submit"); await settle(); };
  await submit();
  assert.equal(p.$("#crmLeadForm").hasAttribute("inert"), false, "the form is given back");
  assert.equal(p.$("#f_cName").value, "New one");
  await submit();
  assert.equal(p.active().id, "f_cEmail");
  p.type("#f_cEmail", "ann@example.com");
  await submit();
  const keys = posts(/crm\/leads$/).map((r) => r.headers["Idempotency-Key"]);
  assert.ok(keys[0]);
  assert.deepEqual(keys, [keys[0], keys[0], keys[0]], "a refusal frees the key: the corrected form is taken with it");
  assert.equal(location.hash, "#/crm/pipeline/77");
});

// A server that keeps versions as the real one: a PUT on another version is a 409; its answers take `slow` ms
function versioned(slow = () => 0) {
  const calls = { now: 0, most: 0 };
  return { calls, on: (url, method, body, db) => {
    if (method === "GET" || !/leads\/12/.test(url)) return null;
    calls.now += 1;
    calls.most = Math.max(calls.most, calls.now);
    let r;
    const next = (x) => { Object.assign(db.lead, x, { iVersion: db.lead.iVersion + 1 }); return { status: 200, data: JSON.parse(JSON.stringify(db.lead)) }; };
    if (method === "PUT") r = body.iVersion === db.lead.iVersion ? next({ ...body, iVersion: 0 }) : { status: 409, data: { error: "stale_version" } };
    else if (url.endsWith("/stage")) r = next({ cStage: body.cStage, dProbability: body.cStage === "NEW" ? "10" : "40" });
    else if (url.endsWith("/win")) r = db.lead.cStatus === "open" ? next({ cStatus: "won", cStage: "WON", dProbability: "100" }) : { status: 409, data: { error: "invalid_status" } };
    else r = { status: 200, data: { id: 9 } };
    return later(slow(url, method, body), r).then((x) => { calls.now -= 1; return x; });
  } };
}

test("a save, stage clicks and an activity at once: one after the other, the last state shown, no conflict and no 409", async (t) => {
  const v = versioned((url, method) => (method === "PUT" ? 900 : url.endsWith("/stage") ? 100 : 0)); // the first asked answers last
  const s = server({}, v.on);
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cPhone", "slow");
  p.type("#f_dProbability", "55");
  fire(p.$("#crmLeadForm"), "submit"); await tick();
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.match(p.$("#toasts").textContent, /still in progress/, "a click that waits says so");
  assert.doesNotMatch(p.$("#crmLive").textContent, /still in progress/, "once");
  p.type("#f_cName", "typed while it saves");
  p.type("#f_dProbability", "60");
  await p.click("#crmPlan");
  fire(p.$(".crm-dialog form"), "submit");
  await rest(1500);
  assert.equal(p.$(".crm-dialog"), null);
  assert.equal(v.calls.most, 1, "never two at once");
  assert.deepEqual(posts(/leads\/12/).map((r) => r.method + r.url.split("leads/12")[1]), ["PUT", "POST/stage", "POST/activities"]);
  assert.match(p.$(".crm-stagebar .on").textContent, /Proposal/);
  assert.equal(p.$("#f_cName").value, "typed while it saves");
  assert.equal(p.$("#f_dProbability").value, "60", "typed: the stage's own probability does not replace it");
  assert.equal(p.$("#crmFormNotice"), null, "the user's own stage click is not somebody else's change");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(p.$("#crmFormError"), null);
  assert.equal(s.lead.cName, "typed while it saves");
  assert.equal(p.$("#f_cPhone").value, "slow");
});

test("won or Save clicked twice is sent once; the second click finds it done", async (t) => {
  const v = versioned(() => 20);
  server({}, v.on);
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cName", "once");
  fire(p.$("#crmLeadForm"), "submit"); fire(p.$("#crmLeadForm"), "submit");
  await rest(120);
  assert.equal(posts(/leads\/12$/).length, 1);
  fire(p.$('[data-act="win"]'), "click"); fire(p.$('[data-act="win"]'), "click");
  await rest(120);
  assert.equal(posts(/win$/).length, 1);
  assert.doesNotMatch(p.$("#toasts").textContent, /status/i);
});

test("an answer older than the lead shown never replaces it", async (t) => {
  let old = null;
  const s = server({}, (url, method) => (old && method === "GET" && /leads\/12$/.test(url) ? { status: 200, data: old } : null));
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  old = { ...s.lead };
  await p.click('[data-stage-to="PROPOSAL"]');
  p.type("#f_cName", "Mine");
  await p.click('[data-more="5"]');
  await p.click('[data-cancel-act="5"]');
  await fire(p.$(".app-dialog-host form"), "submit"); await settle(); // reads the lead again: a late copy answers
  assert.match(p.$(".crm-stagebar .on").textContent, /Proposal/);
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(posts(/leads\/12$/).at(-1).body.iVersion, 5);
});

test("the conflict stays named until the field is saved, reloaded or equal again", async (t) => {
  const s = server();
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  const notice = () => (p.$("#crmFormNotice") ? p.$("#crmFormNotice").textContent : "");
  const theirs = (x) => Object.assign(s.lead, x, { iVersion: s.lead.iVersion + 1 });
  p.type("#f_cName", "Mine");
  p.type("#f_cPhone", "1");
  theirs({ cName: "Theirs" });
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.match(notice(), /Title/);
  theirs({ cPhone: "2" });
  await p.click('[data-stage-to="NEW"]');
  assert.match(notice(), /Title, Phone/, "the first one is still there");
  await p.click("#crmTlMore");
  assert.match(notice(), /Title, Phone/);
  p.type("#f_cPhone", "2");
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.match(notice(), /Title/);
  assert.doesNotMatch(notice(), /Phone/, "equal again");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(notice(), "", "saved");
  assert.equal(s.lead.cName, "Mine");
});

test("a customer created by the conversion is in the list of the form at once, and in the next forms", async (t) => {
  const customers = [{ code: "C1", label: "One" }];
  server({ lead: { ...PROSPECT } }, (url, method, body, db) => {
    if (url.includes("lookups/customers")) return { status: 200, data: [...customers] };
    if (!url.endsWith("/convert")) return null;
    customers.push({ code: "C9", label: "Usinage Tremblay" });
    return later(20, { status: 200, data: { ...Object.assign(db.lead, { cType: "opportunity", cStage: "NEW", cCustomer: "C9", iVersion: 5 }) } });
  });
  const p = await openOn(t, "/crm/pipeline/12", CONVERTER);
  await p.click('[data-act="convert"]');
  await p.type("#crmd_action", "create");
  await fire(p.$(".crm-dialog form"), "submit"); await rest(60);
  const o = p.$("#f_cCustomer").options.find((x) => x.value === "C9");
  assert.match(o.textContent, /Usinage Tremblay/);
  assert.equal(p.$("#f_cCustomer").value, "C9");
  const L = await load("lookups.js");
  assert.ok((await L.lookupRows("customers")).some((r) => r.code === "C9"));
});

test("a move refused after another team was chosen leaves that team's board", async (t) => {
  const other = { ...CLOSED_BOARD, team: "", stages: [{ ...STAGES[0], lActive: true, count: 1, totals: [], cards: [card(50, "NEW", "5")] }, { ...STAGES[1], lActive: true, count: 0, totals: [], cards: [] }] };
  const p = await openBoard(t, (url, method) => (method === "POST" ? later(700, { status: 422, data: { error: "unknown_ref", field: "cStage" } })
    : url.includes("v1/crm/pipeline?team=&") ? { status: 200, data: other } : null));
  await drag(p, 1, "PROPOSAL");
  p.type("#crmTeam", ""); await settle();
  assert.ok(p.$('[data-card="50"]'));
  await rest(900);
  assert.ok(p.$('[data-card="50"]'), "the board of the team chosen");
  assert.equal(p.$('[data-card="1"]'), null);
  assert.ok(p.$("#toasts").textContent.length > 0, "the refusal is still said");
});

test("the leave question over another dialog has the keyboard: Tab reaches its buttons, Escape closes it alone", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cName", "Typed");
  await p.click("#crmPlan");
  p.type("#crmd_cSummary", "Call");
  await p.go("#/crm/activities");
  const ok = p.$(".app-dialog-host [data-dlg-ok]");
  const seen = [0, 1].map(() => { fire(p.active(), "keydown", { key: "Tab" }); return p.active().id; });
  assert.ok(seen.includes(ok.id), seen.join());
  assert.ok(p.active().closest(".app-dialog-host"));
  fire(p.active(), "keydown", { key: "Escape" }); await settle();
  assert.equal(p.$(".app-dialog-host"), null);
  assert.equal(p.$("#crmd_cSummary").value, "Call", "the dialog under it is still open, with its value");
  assert.ok(p.active().closest(".crm-dialog"), "and has the focus again");
  fire(p.active(), "keydown", { key: "Escape" }); await settle();
  assert.equal(p.$(".crm-dialog"), null);
});

for (const navigation of [true, false]) {
  test(`Back then Stay or Leave keeps the history as it was (${navigation ? "with" : "without"} the Navigation API)`, async (t) => {
    server();
    const page = openPage();
    const h = withHistory(page, ["#/a", "#/crm/pipeline", "#/crm/pipeline/12"], { navigation });
    sent.length = 0; S.clearLookups(); S.setUser(MANAGER);
    t.after(() => { S.nextNav(); S.clearLookups(); page.restore(); });
    const drawn = []; // what the router would draw
    page.win.addEventListener("hashchange", S.onMove(() => { drawn.push(location.hash); S.nextNav(); })); // first, as in main.js
    const v = resolve("/crm/pipeline/12");
    await v.load(); v.render();
    const $ = (s) => page.doc.querySelector(s);
    const URLS = ["#/a", "#/crm/pipeline", "#/crm/pipeline/12"];
    $("#f_cName").value = "Typed";
    const answerLeave = async (yes) => { await rest(600); if (yes) fire($(".app-dialog-host form"), "submit"); else fire($(".app-dialog-host [data-dlg-cancel]"), "click"); await rest(50); };
    h.back();
    await answerLeave(false);
    assert.deepEqual([h.urls(), h.at()], [URLS, 2], "Stay: nothing is overwritten");
    assert.equal($("#f_cName").value, "Typed");
    location.hash = "#/crm/activities"; // a link
    await answerLeave(false);
    assert.equal(location.hash, "#/crm/pipeline/12");
    assert.deepEqual(h.urls().slice(0, 3), URLS);
    assert.deepEqual(drawn, [], "the router drew nothing");
    if (navigation) { h.back(); await answerLeave(true); assert.deepEqual([h.urls().slice(0, 3), h.at()], [URLS, 1], "Leave: the entry before"); assert.deepEqual(drawn, ["#/crm/pipeline"]); return; }
    location.hash = "#/crm/teams";
    await answerLeave(true);
    assert.deepEqual([h.urls(), h.at()], [[...URLS, "#/crm/teams"], 3], "Leave by a link: one entry more");
    assert.deepEqual(drawn, ["#/crm/teams"]);
  });
}

test("another branch and signing out ask first when something typed is not saved; nothing is sent before the answer", async (t) => {
  const branches = [{ id: 44, code: "MTL", name: "Montréal" }, { id: 45, code: "QC", name: "Québec" }];
  const co = { id: 31, code: "ERA", name: "Érablière", branches };
  const me = { ...MANAGER, tenancy: "saas", company: co, branch: branches[0], companies: [co], modules: undefined };
  server({}, (url) => (url.endsWith("auth/context") ? { status: 200, data: { ...me, branch: branches[1] } } : null));
  const p = await openOn(t, "/crm/pipeline/12", me);
  const ctx = await load("context.js"), router = await load("router.js");
  assert.ok(router);
  t.after(() => core.setApiContext(null));
  p.doc.body.insertAdjacentHTML("beforeend", '<div id="ctxBar"></div><button id="logoutBtn"></button><form id="loginForm"></form><input id="loginUser"><input id="loginPass"><p id="loginError"></p><div id="login"></div><p id="signupLink"></p>'
    + '<nav id="sideNav"><div id="sidebar"></div></nav><div id="mainCol"></div><div id="menu"></div>');
  p.type("#f_cName", "Typed");
  ctx.renderContextBar();
  await p.click("#ctxBtn");
  p.type("#ctxBranch", "45");
  await p.click("#ctxApply");
  assert.equal(posts(/auth\/context$/).length, 0);
  await p.click(".app-dialog-host [data-dlg-cancel]");
  assert.equal(posts(/auth\/context$/).length, 0, "Stay: the branch is the same");
  assert.equal(p.$("#f_cName").value, "Typed");
  // signing out
  await load("login.js");
  await p.click("#logoutBtn");
  assert.ok(p.$(".app-dialog-host"));
  assert.equal(posts(/auth\/logout$/).length, 0);
  await p.click(".app-dialog-host [data-dlg-cancel]");
  assert.equal(posts(/auth\/logout$/).length, 0);
  assert.equal(p.$("#f_cName").value, "Typed");
  // Leave: asked once, then the branch changes
  await p.click("#ctxApply");
  await fire(p.$(".app-dialog-host form"), "submit"); await settle();
  assert.equal(posts(/auth\/context$/).length, 1);
  assert.equal(p.$(".app-dialog-host"), null, "not asked again by the change itself");
  assert.equal(S.currentBranch().id, 45);
});

test("a screen without typed values is left without a question", async () => {
  S.nextNav();
  assert.equal(await S.mayLeave(), true);
});

test("what the user's own stage click changes is no conflict, alone or with somebody else's change beside it", async (t) => {
  const s = server({}, (url, method, body, db) => {
    if (!url.endsWith("/stage")) return null;
    Object.assign(db.lead, { cStage: body.cStage, dProbability: "40", cReferredBy: "set by the move", iVersion: db.lead.iVersion + 1 });
    return { status: 200, data: { ...db.lead } };
  });
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_dProbability", "55");
  p.type("#f_cReferredBy", "Bob");
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.equal(p.$("#crmFormNotice"), null, "one version more: the user's own");
  p.type("#f_cName", "Mine");
  Object.assign(s.lead, { cName: "Theirs", dProbability: "10", iVersion: s.lead.iVersion + 1 });
  await p.click('[data-stage-to="NEW"]');
  assert.match(p.$("#crmFormNotice").textContent, /Title/);
  assert.doesNotMatch(p.$("#crmFormNotice").textContent, /Probability/, "the stage sets the probability");
  assert.equal(p.$("#f_dProbability").value, "55");
});

// ------------------------------------------------------------------ answers that never come, turns, the address
const never = () => new Promise(() => {});
// A shorter wait for the server, for one test
async function patience(t, ms) {
  const { limits } = await load("screens/lead.js");
  const was = limits.answer;
  limits.answer = ms;
  t.after(() => { limits.answer = was; });
}
// POST /leads with the rules of powererp/core/idempotency.py: an answer is kept with its key, a refusal frees the key,
// the same key with another body is 422 idempotency_mismatch. lost(n): the answer of the nth call never comes.
function keyed(lost, refuse = () => null) {
  const kept = new Map(), leads = [];
  let n = 0;
  return { leads, on: (url, method, body) => {
    const read = /leads\/(7\d)$/.exec(url);
    if (read && method === "GET") return { status: 200, data: leads.find((x) => x.iNo === Number(read[1])) };
    if (method !== "POST" || !/crm\/leads$/.test(url)) return null;
    n += 1;
    const key = posts(/crm\/leads$/).at(-1).headers["Idempotency-Key"], text = JSON.stringify(body);
    let r = kept.get(key);
    if (r && r.text !== text) return { status: 422, data: { error: "idempotency_mismatch", field: "Idempotency-Key" } };
    if (!r) {
      if (refuse(body)) return { status: 422, data: refuse(body) };
      leads.push({ ...LEAD, ...body, iNo: 71 + leads.length, iVersion: 1 });
      r = { text, data: leads.at(-1) };
      kept.set(key, r);
    }
    return lost(n) ? never() : { status: 201, data: r.data };
  } };
}

test("the app's own hashchange listener asks the guard, and comes before any other one", () => {
  const src = readFileSync(join(STATIC, "js/main.js"), "utf8");
  assert.match(src, /addEventListener\("hashchange", onMove\(route\)\)/);
  assert.ok(src.indexOf('"hashchange"') < src.indexOf("bindHelpUi();"));
});

test("a new lead changed after a lost answer is not created twice: the first one opens with the changes, not saved", async (t) => {
  await patience(t, 30);
  const k = keyed((n) => n === 1);
  server({}, k.on);
  const p = await openOn(t, "/crm/pipeline/new", MANAGER);
  p.type("#f_cName", "First");
  await fire(p.$("#crmLeadForm"), "submit"); await rest(60);
  assert.match(p.$("#crmFormError").textContent, /may have been created/);
  p.type("#f_cName", "Second");
  p.type("#f_cPhone", "555");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(k.leads.length, 1);
  assert.equal(location.hash, "#/crm/pipeline/71");
  fire(p.win, "hashchange");
  const v = resolve("/crm/pipeline/71");
  await v.load(); v.render();
  assert.equal(p.$("#f_cName").value, "Second");
  assert.equal(p.$("#f_cPhone").value, "555");
  assert.match(p.$("#crmFormNotice").textContent, /already been created.*not saved/);
  assert.equal(await Promise.race([S.mayLeave(), tick().then(() => "asks")]), "asks", "they are not saved");
  await p.click(".app-dialog-host [data-dlg-cancel]");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  const put = posts(/leads\/71$/).at(-1);
  assert.deepEqual([put.method, put.body.cName, put.body.iVersion], ["PUT", "Second", 1]);
});

test("a creation that never reached the server is made with the changed content; a refusal in between changes nothing to that", async (t) => {
  await patience(t, 30);
  let n = 0;
  const k = keyed(() => false, (b) => (b.cPhone === "bad" ? { error: "invalid_value", field: "cPhone" } : null));
  server({}, (url, method, body) => (method === "POST" && /crm\/leads$/.test(url) && ++n === 1 ? never() : k.on(url, method, body)));
  const p = await openOn(t, "/crm/pipeline/new", MANAGER);
  p.type("#f_cName", "First");
  await fire(p.$("#crmLeadForm"), "submit"); await rest(60);
  p.type("#f_cPhone", "bad");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(p.active().id, "f_cPhone");
  p.type("#f_cPhone", "555");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.deepEqual(k.leads.map((x) => x.cPhone), ["555"]);
  assert.equal(new Set(posts(/crm\/leads$/).map((r) => r.headers["Idempotency-Key"])).size, 1);
  assert.equal(location.hash, "#/crm/pipeline/71");
});

for (const [how, act] of [
  ["closed with Escape", async (p) => { fire(p.active(), "keydown", { key: "Escape" }); await settle(); }],
  ["left with its screen", async (p) => { await p.go("#/crm/activities"); }],
]) {
  test(`what waits for its turn is not sent when it is ${how} meanwhile`, async (t) => {
    const v = versioned((url) => (url.endsWith("/stage") ? 900 : 0));
    server({}, v.on);
    const p = await openOn(t, "/crm/pipeline/12", MANAGER);
    fire(p.$('[data-stage-to="PROPOSAL"]'), "click");
    if (how.startsWith("left")) fire(p.$('[data-act="win"]'), "click"); // no dialog of its own
    await p.click('[data-act="lose"]');
    p.type("#crmd_cLostReason", "PRICE");
    fire(p.$(".crm-dialog form"), "submit"); await settle();
    await act(p);
    assert.equal(p.$(".crm-dialog"), null, "it can be cancelled while it waits");
    await rest(1100);
    assert.deepEqual(posts(/leads\/12/).map((r) => r.url.split("leads/12")[1]), ["/stage"]);
  });
}

test("a side panel that never answers holds nothing back: the next action is sent, the dialog closes", async (t) => {
  let hang = false;
  const v = versioned();
  server({}, (url, method, body, db) => (hang && method === "GET" && /history|related|activities/.test(url) ? never() : v.on(url, method, body, db)));
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  hang = true;
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.match(p.$(".crm-stagebar .on").textContent, /Proposal/, "drawn from the lead's own answer");
  await p.click("#crmPlan");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.equal(p.$(".crm-dialog"), null);
  await p.click('[data-stage-to="NEW"]');
  assert.deepEqual(posts(/leads\/12/).map((r) => r.url.split("leads/12")[1]), ["/stage", "/activities", "/stage"]);
});

test("a change without an answer: said, its turn is given back, and the lead is read before the next change", async (t) => {
  await patience(t, 150);
  let lost = true;
  const s = server({}, (url, method, body, db) => {
    if (!lost || !url.endsWith("/stage")) return null;
    lost = false;
    Object.assign(db.lead, { cStage: body.cStage, cReferredBy: "read again", iVersion: 5 }); // made, but the answer is lost
    return never();
  });
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cPhone", "555");
  const from = sent.length;
  fire(p.$('[data-stage-to="PROPOSAL"]'), "click"); await tick();
  fire(p.$("#crmLeadForm"), "submit");
  await rest(500);
  assert.match(p.$("#toasts").textContent, /may have been done/);
  const lead = sent.slice(from).filter((r) => /leads\/12(\/stage)?$/.test(r.url)).map((r) => r.method);
  assert.deepEqual(lead.slice(0, 3), ["POST", "GET", "PUT"]);
  assert.equal(posts(/leads\/12$/)[0].body.iVersion, 5, "on the version read again");
  assert.equal(p.$("#crmFormError"), null);
  assert.deepEqual([s.lead.cStage, s.lead.cPhone], ["PROPOSAL", "555"]);
});

test("a save without an answer that had been made is found when the lead is read again: no conflict, nothing left to save", async (t) => {
  await patience(t, 60);
  server({}, (url, method, body, db) => {
    if (method !== "PUT") return null;
    Object.assign(db.lead, body, { iVersion: 5 });
    return never();
  });
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cName", "Kept");
  fire(p.$("#crmLeadForm"), "submit");
  await rest(300);
  assert.equal(p.$("#crmFormError"), null);
  assert.equal(p.$("#crmFormNotice"), null);
  assert.match(p.$("#toasts").textContent, /Saved/i);
  assert.equal(await S.mayLeave(), true);
});

test("a save without an answer that was not made: said on the form, the values kept, and it can be sent again", async (t) => {
  await patience(t, 60);
  let n = 0;
  const s = server({}, (url, method) => (method === "PUT" && ++n === 1 ? never() : null));
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.type("#f_cName", "Kept");
  fire(p.$("#crmLeadForm"), "submit");
  await rest(300);
  assert.match(p.$("#crmFormError").textContent, /did not answer the save/);
  assert.equal(p.$("#f_cName").value, "Kept");
  await fire(p.$("#crmLeadForm"), "submit"); await settle();
  assert.equal(s.lead.cName, "Kept");
  assert.equal(p.$("#crmFormError"), null);
});

const QUOTER = { ...MANAGER, permissions: [...ALL, "sales.quotes:view", "sales.quotes:create"] };
for (const [what, start, sends] of [
  ["a stage click", async (p) => { await p.click('[data-stage-to="PROPOSAL"]'); }, /stage$/],
  ["a deletion", async (p) => { await p.click('[data-act="delete"]'); fire(p.$(".app-dialog-host form"), "submit"); await settle(); }, /leads\/12$/],
  ["a quote", async (p) => { await p.click("#crmQuote"); }, /v1\/quotes$/],
]) {
  test(`${what} behind "Won" is not sent once the lead is won, and it is said`, async (t) => {
    const v = versioned((url) => (url.endsWith("/win") ? 900 : 0));
    const s = server({ lead: { ...LEAD, cCustomer: "C1" }, customers: [{ code: "C1", label: "One" }] }, v.on);
    const p = await openOn(t, "/crm/pipeline/12", QUOTER);
    fire(p.$('[data-act="win"]'), "click"); await tick();
    await start(p);
    await rest(1100);
    assert.equal(posts(sends).length, 0);
    assert.equal(s.lead.cStatus, "won");
    assert.match(p.$("#toasts").textContent, /changed in the meantime: nothing was done/);
    assert.doesNotMatch(p.$("#crmLive").textContent, /changed in the meantime/, "once");
    assert.equal(location.hash, "#/crm/pipeline/12");
  });
}

test("an action that ends while a dialog is open leaves the focus in it; it goes back to the screen when it closes", async (t) => {
  const v = versioned((url, method) => (method === "PUT" ? 700 : 0));
  server({}, (url, method, body, db) => (method === "PUT" && body.cPhone === "bad" ? later(700, { status: 422, data: { error: "invalid_value", field: "cPhone" } }) : v.on(url, method, body, db)));
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  for (const phone of ["555", "bad"]) { // answered, refused
    p.type("#f_cPhone", phone);
    p.$("#crmSave").focus();
    fire(p.$("#crmLeadForm"), "submit"); await tick();
    await p.click("#crmPlan");
    p.$("#crmd_cSummary").focus();
    await rest(900);
    assert.equal(p.active().id, "crmd_cSummary", phone);
    fire(p.active(), "keydown", { key: "Escape" }); await settle();
    assert.equal(p.active().id, "crmPlan", "its button was drawn again meanwhile");
  }
});

test("a stage move that ends while a dialog is open does not take the focus to the stage bar", async (t) => {
  const v = versioned(() => 700);
  server({}, v.on);
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  fire(p.$('[data-stage-to="PROPOSAL"]'), "click");
  await p.click("#crmPlan");
  p.$("#crmd_cSummary").focus();
  await rest(900);
  assert.match(p.$(".crm-stagebar .on").textContent, /Proposal/);
  assert.equal(p.active().id, "crmd_cSummary");
});

test("another context: a lost one asks nothing and the next move is free; a refused change keeps the guard and the values", async (t) => {
  const branches = [{ id: 44, code: "MTL", name: "Montréal" }, { id: 45, code: "QC", name: "Québec" }];
  const co = { id: 31, code: "ERA", name: "Érablière", branches };
  const me = { ...MANAGER, tenancy: "saas", company: co, branch: branches[0], companies: [co], modules: undefined };
  server({}, (url) => (url.endsWith("auth/context") ? { status: 422, data: { error: "invalid_value" } } : null));
  const p = await openOn(t, "/crm/pipeline/12", me);
  const ctx = await load("context.js");
  const { route } = await load("router.js");
  t.after(() => { core.setApiContext(null); ctx.setContextChangedHandler(route); });
  p.doc.body.insertAdjacentHTML("beforeend", '<div id="ctxBar"></div><nav id="sideNav"><div id="sidebar"></div></nav><div id="mainCol"></div><div id="menu"></div>');
  const asks = () => p.$(".app-dialog-host");
  p.type("#f_cName", "Typed");
  ctx.renderContextBar();
  await p.click("#ctxBtn");
  p.type("#ctxBranch", "45");
  await p.click("#ctxApply");
  await fire(asks().querySelector("form"), "submit"); await settle();
  assert.equal(posts(/auth\/context$/).length, 1);
  assert.equal(p.$("#f_cName").value, "Typed", "refused after Leave: the screen stays");
  await p.go("#/crm/activities");
  assert.ok(asks(), "and still asks");
  await p.click(".app-dialog-host [data-dlg-cancel]");
  assert.deepEqual(p.routed, []);
  // the context is taken away: a form goes back to its list by a move of the address (router.js)
  ctx.setContextChangedHandler(() => p.go("#/crm/pipeline"));
  ctx.applyContext({ ...me, branch: branches[1] }); await settle();
  assert.equal(asks(), null);
  assert.deepEqual(p.routed, ["#/crm/pipeline"], "the move is made");
  await p.go("#/crm/teams");
  assert.equal(asks(), null, "the screen after it has no guard left");
  assert.deepEqual(p.routed, ["#/crm/pipeline", "#/crm/teams"]);
  assert.equal(await S.mayLeave(), true);
});

test("the end of the session closes the dialogs of the screen", async (t) => {
  server();
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  p.doc.body.insertAdjacentHTML("beforeend", '<button id="logoutBtn"></button><form id="loginForm"></form><input id="loginUser"><input id="loginPass"><p id="loginError"></p><div id="login"></div><p id="signupLink"></p>'
    + '<nav id="sideNav"><div id="sidebar"></div></nav><div id="mainCol"></div><div id="menu"></div>');
  const login = await load("login.js");
  await p.click("#crmPlan");
  p.type("#f_cName", "Typed");
  await p.go("#/crm/activities"); // the question over the dialog
  assert.equal(p.$$(".crm-dialog, .app-dialog-host").length, 2);
  login.showLogin(); await settle();
  assert.equal(p.$$(".crm-dialog, .app-dialog-host").length, 0);
  assert.equal(p.active().id, "loginUser");
});

// ------------------------------------------------------------------ CRM setup: what is wrong with the settings, "Assign now" (0045 C11)
const SETUP = { ...MANAGER, permissions: [...ALL, "crm.setup:view", "crm.setup:edit"] };
const ASSIGN = { lEnabled: true, lNotify: true, cDefaultTeam: "", rules: [] };
const WEBFORM = { lEnabled: true, cTeam: "OLD", iRatePerHour: 30, cConsentFR: "", cConsentEN: "", cToken: "", refused: { count: 0 } };

test("the warnings of the web form and of the assignment are said in plain words on their section; none, no notice", async (t) => {
  let warnings = [{ error: "unknown_ref", field: "cTeam", detail: "OLD<b>" }];
  server({}, (url) => (url.endsWith("settings/web-form") ? { status: 200, data: { ...WEBFORM, warnings } }
    : url.endsWith("settings/assignment") ? { status: 200, data: { ...ASSIGN, warnings } } : null));
  const p = await openOn(t, "/crm/setup/web-form", SETUP);
  const said = () => p.$$(".crm-auto-warn").map((x) => x.textContent.trim());
  const again = async (v, w) => { warnings = w; await v.load(); v.render(); };
  assert.match(said().join(), /^The team OLD<b> is no longer active: the leads of the form/);
  assert.ok(p.$(".crm-auto-warn").closest(".card").querySelector("#web_team"), "on the section of the team");
  await again(p.v, [{ error: "required", field: "cStage", detail: "OLD" }]);
  assert.match(said().join(), /The team OLD has no open stage/);
  for (const none of [undefined, []]) { await again(p.v, none); assert.deepEqual(said(), []); }
  const v = resolve("/crm/setup/assignment");
  await again(v, [{ error: "unknown_ref", field: "cTeam", detail: "OLD" }, { error: "unknown_ref", field: "cUser", detail: "bob" }, { error: "unknown_ref", field: "cSalesperson", detail: "ann" }, { error: "unknown_ref", field: "cNew" }]);
  assert.equal(said().length, 4);
  assert.match(said()[0], /default team or in the rules/);
  assert.match(said()[1], /The user bob, named in a rule, is no longer active/);
  assert.match(said()[2], /The user ann/);
  assert.ok(said()[3] && !said()[3].includes("crm."), "one it does not know: the text of its error");
});

test("Assign now shows its counts; Continue goes on after the last lead read, for the same team, and adds up", async (t) => {
  const answers = [{ assigned: 500, left: 3, failed: 1, iNext: 812 }, null, { assigned: 20, left: 0, failed: 2, iNext: 0 }, { assigned: 4, left: 1 }];
  server({}, (url) => {
    if (url.endsWith("settings/assignment")) return { status: 200, data: ASSIGN };
    if (!url.endsWith("crm/assign")) return null;
    const a = answers.shift();
    return a ? { status: 200, data: a } : { status: 500, data: { error: "generic" } };
  });
  const p = await openOn(t, "/crm/setup/assignment", SETUP);
  const text = () => p.$("#runText").textContent, more = () => !p.$("#runMore").hidden;
  assert.equal(text(), "");
  assert.equal(more(), false);
  p.$("#as_notify").checked = false; // not saved
  p.type("#run_team", "DIRECT");
  await p.click("#autoRun");
  assert.match(text(), /^500 lead\(s\) assigned, 3 with no salesperson available, 1 not assigned.*more leads/);
  assert.equal(more(), true);
  await p.click("#autoContinue"); // refused: nothing is lost
  assert.match(text(), /^500 /);
  assert.equal(more(), true);
  await p.click("#autoContinue");
  assert.match(text(), /^520 lead\(s\) assigned, 3 with no salesperson available, 3 not assigned because of an error\.$/);
  assert.equal(more(), false);
  assert.equal(p.active().id, "autoRun");
  assert.equal(p.$("#as_notify").checked, false, "what is not saved stays");
  p.type("#run_team", "");
  assert.equal(text(), "");
  await p.click("#autoRun"); // a server that answers two counts only
  assert.equal(text(), "4 lead(s) assigned, 1 with no salesperson available.");
  assert.equal(more(), false);
  assert.deepEqual(posts(/crm\/assign$/).map((r) => r.body), [{ team: "DIRECT" }, { team: "DIRECT", after: 812 }, { team: "DIRECT", after: 812 }, { team: "" }]);
});

// ------------------------------------------------------------------ decision 0046: the card, the menu of a row, the progress line, the charts
const NEXT = { id: 3, cType: "CALL", cSummary: "Call <Ann>", dDeadline: "2026-12-01", cState: "overdue" };
const parsed = (html) => { const box = document.createElement("div"); box.innerHTML = html; return box; };

test("0046 D4: a card says its next activity (late in words), its owner by the full name, its probability in figures", (t) => {
  const page = openPage(); t.after(() => page.restore());
  const draw = (over, opts) => parsed(P.cardHtml({ ...card(1, "NEW", "1000"), ...over }, STAGES[0], opts)).firstElementChild;
  let c = draw({ nextActivity: NEXT }, { people: PEOPLE });
  assert.ok(c.querySelector(".crm-card-next.late svg"));
  assert.match(c.querySelector(".crm-card-next").textContent, /^Late\s*Call <Ann>/);
  assert.match(c.getAttribute("aria-label"), /Late, Call <Ann>, .*Owner: M\. Benali$/);
  assert.equal(c.querySelector(".crm-owner").textContent, "MB");
  assert.equal(c.querySelector(".crm-owner").getAttribute("title"), "Owner: M. Benali");
  assert.equal(c.querySelector(".crm-prob i").getAttribute("style"), "--p:0.1");
  assert.match(c.querySelector(".crm-card-prob").textContent, /10/);
  c = draw({ nextActivity: null });
  assert.match(c.querySelector(".crm-card-next.none").textContent, /Nothing planned/);
  assert.equal(draw({}).querySelector(".crm-card-next"), null, "a server that does not send it: nothing is claimed");
  assert.match(draw({ nextActivity: { ...NEXT, cState: "today" } }).querySelector(".crm-card-next.today").textContent, /Today/);
  assert.equal(draw({ dProbability: "250" }).querySelector(".crm-prob i").getAttribute("style"), "--p:1");
});

test("0046: initials, a short day, the colours by position in the answer, a won stage apart", () => {
  assert.deepEqual(["Vera Vente", "m.benali", "admin", "", "Élise de la Rue", "7up", "Sam <O'Neil>"].map(C.initials), ["VV", "MB", "AD", "", "ÉR", "7U", "SO"]);
  assert.doesNotMatch(C.dayShort("2026-12-01", "2026-06-01"), /2026/);
  assert.match(C.dayShort("2027-12-01", "2026-06-01"), /2027/);
  const st = (cCode, over) => ({ cCode, ...over });
  assert.deepEqual(C.stageColors([st("A"), st("B", { lActive: false }), st("C"), st("W", { lWon: true }), st("D"), st("E"), st("F")]),
    { A: "crm-stage-1", B: "crm-stage-2", C: "crm-stage-3", W: "crm-stage-won", D: "crm-stage-5", E: "crm-stage-6", F: "crm-stage-1" });
});

test("0046: tel: and mailto: only for a plain valid value", () => {
  assert.equal(C.mailHref(" ann@example.com "), "mailto:ann@example.com");
  for (const v of ["a@b.ca?bcc=x@y.ca", "a@b.ca, c@d.ca", "javascript:alert(1)", "ann", "a b@c.ca", 'a"@b.ca', "", null]) assert.equal(C.mailHref(v), "", String(v));
  assert.equal(C.telHref("(514) 555-0101"), "tel:5145550101");
  assert.equal(C.telHref("+1 514 555-0101 poste 23"), "tel:+15145550101;ext=23");
  for (const v of ["call Ann", "123", "514 555-0101 / 0102", "javascript:1234567", "", null]) assert.equal(C.telHref(v), "", String(v));
  assert.equal(C.mailLink('<b>"x"</b>'), "&lt;b&gt;&quot;x&quot;&lt;/b&gt;");
});

test("0046 D4: a card that has just moved lands once, in its new column", async (t) => {
  const moved = JSON.parse(JSON.stringify(CLOSED_BOARD));
  moved.stages[2].cards = [{ ...moved.stages[0].cards[0], cStage: "PROPOSAL" }]; moved.stages[0].cards = [];
  let now = CLOSED_BOARD;
  const p = await openBoard(t, (url, method) => {
    if (method === "POST") { now = moved; return { status: 200, data: {} }; }
    return url.includes("v1/crm/pipeline") ? { status: 200, data: now } : null;
  });
  assert.equal(p.$(".crm-land"), null);
  assert.match(p.$('[data-col="OLD"]').getAttribute("class") + p.$('[data-col="OLD"]').innerHTML, /closed/);
  await drag(p, 1, "PROPOSAL");
  const c = p.$('[data-card="1"]');
  assert.equal(c.dataset.stage, "PROPOSAL");
  assert.ok(c.classList.contains("crm-land"));
  assert.match(c.getAttribute("style"), /--since:-\d+ms/, "the second drawing goes on from where the first one was");
  assert.equal(p.$$(".crm-land").length, 1);
  await rest(340);
  await p.v.load(); p.v.render();
  assert.equal(p.$(".crm-land"), null, "a later drawing does not play it again");
});

async function openActs(t, items, on = () => null, user = MANAGER) {
  server({}, (url, method, body) => on(url, method, body) || (url.includes("v1/activities?") ? { status: 200, data: { total: items().length, page: 1, size: 25, items: items(), counts: { overdue: items().length, today: 0, planned: 0 } } } : null));
  Object.assign(A.actFilters, { who: "me", user: "", status: "open", due: "", page: 1 });
  return openOn(t, "/crm/activities", user);
}
const key = (p, k) => fire(p.active() === p.doc.body ? p.doc.body : p.active(), "keydown", { key: k }).event;

test('0046 D4: the "..." menu by keyboard: arrows round, Home, End, a letter, Escape and Tab give the focus back', async (t) => {
  const p = await openActs(t, () => [{ ...ACT }]);
  const b = p.$("#caMore5");
  assert.equal(b.getAttribute("aria-haspopup"), "menu");
  assert.match(b.getAttribute("aria-label"), /Call back/);
  b.focus();
  assert.equal(key(p, "ArrowDown").defaultPrevented, true);
  const menu = p.$('[role="menu"]');
  assert.equal(menu.parentNode, p.doc.body, "out of the scroll box of the table");
  assert.equal(b.getAttribute("aria-expanded"), "true");
  assert.equal(b.getAttribute("aria-controls"), menu.id);
  const at = () => p.active().textContent.trim();
  assert.deepEqual(menu.querySelectorAll('[role="menuitem"]').map((x) => x.textContent.trim()), ["Edit", "Cancel activity", "Delete"]);
  assert.equal(at(), "Edit");
  key(p, "ArrowUp"); assert.equal(at(), "Delete");
  key(p, "ArrowDown"); assert.equal(at(), "Edit");
  key(p, "End"); assert.equal(at(), "Delete");
  key(p, "Home"); assert.equal(at(), "Edit");
  key(p, "c"); assert.equal(at(), "Cancel activity");
  key(p, "Escape");
  assert.ok(!p.$('[role="menu"]'));
  assert.equal(p.active().id, "caMore5");
  assert.equal(b.getAttribute("aria-expanded"), "false");
  key(p, "ArrowUp"); assert.equal(at(), "Delete", "up arrow opens it on the last action");
  assert.equal(key(p, "Tab").defaultPrevented, false, "the browser goes on from the button");
  assert.equal(p.active().id, "caMore5");
  await p.click("#caMore5"); assert.ok(p.$('[role="menu"]'));
  await p.click("#caMore5"); assert.ok(!p.$('[role="menu"]'), "a second press closes it");
  await p.click("#caMore5");
  fire(p.$("#caStatus"), "pointerdown");
  assert.ok(!p.$('[role="menu"]'), "a press elsewhere closes it");
  await p.click("#caMore5");
  await p.click('.crm-menu [data-del="5"]');
  assert.ok(p.$(".app-dialog-host form"), "the action runs");
  assert.equal(posts(/activities\/5/).length, 0, "and asks first");
});

test('0046 D4: the "..." menu holds only what the role may do; leaving the screen closes it', async (t) => {
  const p = await openActs(t, () => [{ ...ACT }], undefined, { ...REP, permissions: ["crm.pipeline:view", "crm.activities:view", "crm.activities:edit"] });
  await p.click("#caMore5");
  assert.deepEqual(p.$$('[role="menuitem"]').map((x) => x.textContent.trim()), ["Edit", "Cancel activity"]);
  await p.go("#/crm/pipeline");
  assert.ok(!p.$('[role="menu"]'));
  const q = await openActs(t, () => [{ ...ACT }], undefined, { ...REP, permissions: ["crm.activities:view"] });
  assert.equal(q.$("[data-more]"), null);
});

test("0046: the place of the menu: under its button, above when there is no room, always in the window", async () => {
  const { menuPlace } = await load("screens/crm-menu.js");
  const win = { width: 390, height: 600 }, menu = { width: 180, height: 120 };
  assert.deepEqual(menuPlace({ top: 100, bottom: 132, right: 380 }, menu, win), { top: 136, left: 200 });
  assert.deepEqual(menuPlace({ top: 560, bottom: 592, right: 380 }, menu, win), { top: 436, left: 200 });
  assert.deepEqual(menuPlace({ top: 100, bottom: 132, right: 60 }, menu, win), { top: 136, left: 8 });
  const { outOfSight } = await load("screens/crm-menu.js");
  assert.equal(outOfSight({ top: 100, bottom: 132, left: 40, right: 60 }, win), false);
  assert.equal(outOfSight({ top: -40, bottom: -8, left: 40, right: 60 }, win), true);
});

test("0046 D4: a finished activity leaves softly, then the list and the figures are the new ones", async (t) => {
  let items = [{ ...ACT }, { ...ACT, id: 6, cSummary: "Other" }];
  const p = await openActs(t, () => items, (url) => (url.endsWith("/activities/5/done") ? ((items = items.slice(1)), { status: 200, data: {} }) : null));
  await p.click("#caDone5");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.ok(p.$('[data-row="5"]').classList.contains("crm-leaving"));
  assert.equal(p.$('[data-row="6"]').classList.contains("crm-leaving"), false);
  await rest(230);
  assert.equal(p.$('[data-row="5"]'), null);
  assert.ok(p.$('[data-row="6"]'));
  assert.equal(p.$('[data-due="overdue"] .value').textContent, "1");
  assert.ok(p.$('[data-due="overdue"]').classList.contains("crm-changed"));
  assert.equal(p.$('[data-due="today"]').classList.contains("crm-changed"), false);
  assert.ok(p.active() !== p.doc.body);
});

test("0046 D4: with reduced motion the finished row does not wait", async (t) => {
  let items = [{ ...ACT }];
  const p = await openActs(t, () => items, (url) => (url.endsWith("/done") ? ((items = []), { status: 200, data: {} }) : null));
  const old = globalThis.matchMedia;
  globalThis.matchMedia = () => ({ matches: true, addEventListener() {} });
  t.after(() => { globalThis.matchMedia = old; });
  await p.click("#caDone5");
  await fire(p.$(".crm-dialog form"), "submit"); await settle();
  assert.ok(!p.$('[data-row="5"]'));
});

test("0046 D1: the color of a stage follows iPos, whatever the stages left out of the answer", () => {
  assert.deepEqual(C.stageColors([{ cCode: "A", iPos: 0 }, { cCode: "D", iPos: 3 }, { cCode: "H", iPos: 7 }]), { A: "crm-stage-1", D: "crm-stage-4", H: "crm-stage-2" });
});

test("0046 D4: the stages of a lead as a progress line; the next action in words; won says so once", async (t) => {
  server({ lead: { ...LEAD, cStage: "PROPOSAL", nextActivity: { id: 5, cType: "CALL", dDeadline: "2026-12-01", cState: "overdue" } } },
    (url, method, body, db) => (url.endsWith("/win") ? { status: 200, data: Object.assign(db.lead, { cStatus: "won", cStage: "WON", iVersion: 5 }) } : null));
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  const steps = p.$$(".crm-stagebar li");
  assert.ok(steps[0].classList.contains("passed") && steps[0].querySelector(".crm-step svg"));
  assert.ok(steps[1].classList.contains("now") && steps[1].querySelector('button[aria-current="step"]'));
  assert.equal(steps[1].querySelector(".crm-step").textContent, "2");
  assert.ok(steps[0].classList.contains("crm-stage-1") && steps[1].classList.contains("crm-stage-2"));
  assert.match(p.$(".crm-next.crm-next-overdue").textContent, /Overdue\s+Call back/, "the summary comes from the lead's activities");
  assert.equal(p.$(".just-won"), null);
  await p.click('[data-act="win"]');
  assert.ok(p.$(".crm-status.just-won") && p.$(".crm-stagebar button.just-won"));
  await rest(420);
  p.v.render();
  assert.equal(p.$(".just-won"), null);
});

const FUNNEL = { stages: [
  { ...STAGES[0], lActive: true, count: 2, totals: [{ cCurrency: "CAD", dRevenue: "1000.00", dWeighted: "100.00" }, { cCurrency: "USD", dRevenue: "500.00", dWeighted: "50.00" }] },
  { ...STAGES[1], lActive: true, count: 1, totals: [{ cCurrency: "CAD", dRevenue: "4000.00", dWeighted: "2000.00" }] },
  { ...STAGES[3], lActive: true, count: 0, totals: [] }] };

test("0046 D4: the funnel: one group per currency, never added; the values written; the bars hidden from a screen reader", (t) => {
  const page = openPage(); t.after(() => page.restore());
  const groups = R.funnelGroups(FUNNEL);
  assert.deepEqual(groups.map((g) => [g.cur, g.rows.map((r) => [r.name, r.open, r.note, r.color])]), [
    ["CAD", [["New", "1000.00", "", "crm-stage-1"], ["Proposal", "4000.00", "1 opp.", "crm-stage-2"]]],
    ["USD", [["New", "500.00", "", "crm-stage-1"], ["Proposal", "0", "", "crm-stage-2"]]]]);
  const box = parsed(R.chartHtml(groups, "none"));
  assert.equal(box.querySelectorAll(".crm-bar-group").length, 2);
  assert.ok(box.querySelectorAll(".crm-bar").every((b) => b.getAttribute("aria-hidden") === "true"));
  assert.deepEqual(box.querySelectorAll(".crm-bar i").slice(0, 4).map((i) => i.getAttribute("style")), ["--p:0.25", "--p:0.025", "--p:1", "--p:0.5"]);
  assert.match(box.querySelector("li").textContent, /1,000\.00.*weighted .*100\.00/s);
  assert.match(R.chartHtml([], "No <data>"), /No &lt;data&gt;/);
  assert.deepEqual(R.funnelGroups({ stages: [] }), []);
  const owners = R.ownerGroups({ owners: Array.from({ length: 12 }, (_, i) => ({ cSalesperson: "u" + i, byCurrency: [{ cCurrency: "CAD", openCount: 1, dOpen: String(100 + i), dWeighted: "1" }] })), totals: [{ cCurrency: "CAD" }, { cCurrency: "USD" }] }, [{ code: "U11", label: "Una" }]);
  assert.equal(owners.length, 1, "a currency without an open value has no group");
  assert.equal(owners[0].rows.length, R.MAX_BARS);
  assert.equal(owners[0].rows[0].name, "Una");
  assert.equal(owners[0].more, 2);
});

test("0046 D4: a funnel that fails leaves the table and can be asked again", async (t) => {
  let fails = true;
  const report = { scope: "all", totals: [{ cCurrency: "CAD", openCount: 1, dOpen: "10.00", dWeighted: "1.00", wonCount: 0, dWon: "0", lostCount: 0, dLost: "0" }],
    owners: [{ cSalesperson: "amorin", overdue: 0, byCurrency: [{ cCurrency: "CAD", openCount: 1, dOpen: "10.00", dWeighted: "1.00", wonCount: 0, dWon: "0", lostCount: 0, dLost: "0" }] }] };
  server({}, (url) => (url.includes("reports/funnel") ? (fails ? { status: 500, data: { error: "generic" } } : { status: 200, data: FUNNEL }) : url.includes("reports/owners") ? { status: 200, data: report } : null));
  const p = await openOn(t, "/crm/report", { ...MANAGER, permissions: [...ALL, "crm.report:view"] });
  assert.ok(p.$('#crmFunnel [role="alert"]'));
  assert.ok(p.$(".crm-report-table"), "the table is there");
  assert.match(p.$("#crmOwners").textContent, /Alice Morin/);
  fails = false;
  await p.click("#crmFunnelRetry");
  assert.match(p.$("#crmFunnel").textContent, /Proposal/);
  assert.ok(p.active() !== p.doc.body, "the focus is kept");
});

test("0046 D2: no entrance outside .view-enter, every animation of the CRM block asks for motion, none over 400 ms", () => {
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8").replace(/\r/g, "");
  const from = css.indexOf("/* ---- CRM screens, decision 0046 ---- */"), next = css.indexOf("/* ---- Dashboard, decision 0046 ---- */", from);
  const block = css.slice(from, next < 0 ? undefined : next);
  assert.ok(block.length > 1000);
  const [before, motion] = block.split("@media (prefers-reduced-motion: no-preference)");
  assert.doesNotMatch(before.replace(/\.crm-card \{[^}]*\}/, ""), /animation:|transition:/);
  for (const m of motion.matchAll(/(\d+)ms/g)) assert.ok(Number(m[1]) <= 400, m[0]);
  assert.match(motion, /\.view-enter \.crm-bar i \{ animation/);
  assert.doesNotMatch(block, /#[0-9a-f]{3,8}\b(?=[;, )])|rgba?\(/i);
});

// ------------------------------------------------------------------ the review of decision 0046
test("tel: one number only, never two, never an extension dialed as part of the number", () => {
  const ok = {
    "514 555-0101": "tel:5145550101", "514.555.0101": "tel:5145550101", "555-0101": "tel:5550101", "1 514 555 0101": "tel:15145550101", "1-(514)-555-0101": "tel:15145550101",
    "514-555-0101 x23": "tel:5145550101;ext=23", "514 555-0101, ext. 4": "tel:5145550101;ext=4", "+33 1 42 68 53 00": "tel:+33142685300", "+44 (0)20 7946 0958": "tel:+442079460958",
    "011 33 1 42 68 53 00": "tel:01133142685300", "01133142685300": "tel:01133142685300", "+15145550101": "tel:+15145550101",
  };
  for (const [v, href] of Object.entries(ok)) assert.equal(C.telHref(v), href, v);
  for (const v of ["514 555-0101 / 0102", "555-0101 / 555-0102", "514 555-0101/514 555-0102", "514 555-0101 (0102)", "514 555-0101 - 0102", "+1 514 555-0101 - 0102", "514 555-0101 0102", "514 555-0101 514 555-0102",
    "514 555-0101 23", "555-0101 222", "33 1 42 68 53 00 11", "51455501012", "+1 514 555", "+123", "+33 1 42 68 53 00 (12)", "+33 1 42 68 53 00 - 12", "514 555-0101; 0102", "514 555-0101 #23", "+1234567890123456", "(514) (555) 0101", "1".repeat(5000), "1 ".repeat(5000)]) {
    assert.equal(C.telHref(v), "", v.slice(0, 40));
  }
  assert.match(C.telLink("514 555-0101 / 0102"), /514 555-0101 \/ 0102/, "the text stays");
  assert.doesNotMatch(C.telLink("514 555-0101 / 0102"), /href/);
});

test("the owners with open opportunities and no expected revenue keep their row: the bar at 0, the amount written", (t) => {
  const page = openPage(); t.after(() => page.restore());
  const cur = (openCount, dOpen) => [{ cCurrency: "CAD", openCount, dOpen, dWeighted: "0.00" }];
  const groups = R.ownerGroups({ totals: [{ cCurrency: "CAD" }], owners: [{ cSalesperson: "amorin", byCurrency: cur(3, "0.00") }, { cSalesperson: "boss", byCurrency: cur(0, "0.00") }] }, PEOPLE);
  assert.deepEqual(groups.map((g) => g.rows.map((r) => [r.name, r.note, r.open])), [[["Alice Morin", "3 opp.", "0.00"]]]);
  const html = parsed(R.chartHtml(groups, "nothing"));
  assert.doesNotMatch(html.textContent, /nothing/);
  assert.match(html.querySelector("li").textContent, /\$0\.00/);
  assert.equal(html.querySelector(".crm-bar i").getAttribute("style"), "--p:0");
});

test("the funnel: a total of 0 per currency or no total at all, the stages with opportunities are written", (t) => {
  const page = openPage(); t.after(() => page.restore());
  const st = (totals, zero = totals) => ({ stages: [{ ...STAGES[0], iPos: 0, count: 2, totals }, { ...STAGES[1], iPos: 4, count: 0, totals: zero }] });
  const zero = [{ cCurrency: "CAD", dRevenue: "0.00", dWeighted: "0.00" }];
  for (const f of [st(zero, []), st([])]) {
    const groups = R.funnelGroups(f);
    assert.equal(groups.length, 1);
    assert.deepEqual([groups[0].rows[0].note, groups[0].rows[0].color, groups[0].rows[1].color], ["2 opp.", "crm-stage-1", "crm-stage-5"]);
    const html = parsed(R.chartHtml(groups, "nothing"));
    assert.doesNotMatch(html.textContent, /nothing|NaN|undefined/);
    assert.ok(!html.querySelector('[aria-label=""]'));
  }
  assert.deepEqual(R.funnelGroups({ stages: [{ ...STAGES[0], count: 0, totals: [] }] }), [], "no opportunity: the empty text");
});

test("the cards without a stage have a neutral colour, on the kanban too; its variable shows in both themes", async (t) => {
  assert.deepEqual(C.stageColors([{ cCode: "A", iPos: 0 }, { cCode: "", iPos: 1 }]), { A: "crm-stage-1", "": "crm-stage-none" });
  const p = await openBoard(t);
  assert.ok(p.$('[data-col=""]').classList.contains("crm-stage-none"));
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8").replace(/\r/g, "");
  assert.match(css, /\.crm-stage-none \{ --sc: var\(--neutral\); \}/);
  const lum = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((a, c, i) => a + c * [0.2126, 0.7152, 0.0722][i], 0);
  for (const start of [":root {", 'html[data-theme="dark"] {']) {
    const i = css.indexOf(start), theme = css.slice(i, css.indexOf("\n}", i)), v = (n) => lum(theme.match(new RegExp(`${n}: (#[0-9A-Fa-f]{6});`))[1]);
    const [hi, lo] = [v("--neutral"), v("--surface")].sort((a, b) => b - a);
    assert.ok((hi + 0.05) / (lo + 0.05) >= 3, start);
  }
});

test("a card that rises keeps the pointer on its bottom edge: a strip under it, that nothing cuts", () => {
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8").replace(/\r/g, "").replace(/\/\*[\s\S]*?\*\//g, "");
  const lifted = [...css.matchAll(/^\s*([^{}\n]*:hover)[^{}\n]*\{[^}]*translateY\(-(\d+)px\)/gm)].filter((m) => !/\.btn/.test(m[1]));
  assert.deepEqual(lifted.map((m) => m[1].trim()).sort(), [".crm-card:hover", ".help-card:hover", ":is(a, button).kpi:hover"]);
  const strip = css.match(/:is\(:is\(a, button\)\.kpi, \.help-card, \.crm-card\):hover::after \{([^}]*)\}/)[1];
  assert.match(strip, /content: "";.*position: absolute;.*top: 100%/);
  assert.ok(Number(strip.match(/height: (\d+)px/)[1]) > Math.max(...lifted.map((m) => Number(m[2]))), "the lift and the border");
  for (const c of ["\\.crm-card", "\\.help-card", ":is\\(a, button\\)\\.kpi"]) {
    const rules = [...css.matchAll(new RegExp(`^${c} \\{([^}]*)\\}`, "gm"))].map((m) => m[1]).join(";");
    assert.match(rules, /position: relative/, c);
    assert.doesNotMatch(rules, /overflow: hidden/, c);
  }
});

test("the stage bar brings the current stage into view, from the places on the screen", async (t) => {
  const page = openPage(), El = Object.getPrototypeOf(page.doc.body), was = El.getBoundingClientRect;
  page.restore();
  // the bar: 300 px wide, 260 px from the left of the page; the stages 200 px each, the third one is the current one
  El.getBoundingClientRect = function rect() {
    const bar = this.closest(".crm-stagebar");
    if (!bar) return was.call(this);
    if (this === bar) return { left: 260, right: 560, width: 300, top: 0, bottom: 40, height: 40 };
    const li = this.closest("li"), i = li ? li.parentElement.children.indexOf(li) : 0, left = 260 + 200 * i - bar.scrollLeft;
    return { left, right: left + 200, width: 200, top: 0, bottom: 40, height: 40 };
  };
  for (const [k, v] of [["scrollWidth", 800], ["clientWidth", 300]]) Object.defineProperty(El, k, { configurable: true, get() { return v; } });
  Object.defineProperty(El, "offsetLeft", { configurable: true, get() { return this.getBoundingClientRect().left; } });
  Object.defineProperty(El, "offsetWidth", { configurable: true, get() { return this.getBoundingClientRect().width; } });
  t.after(() => { El.getBoundingClientRect = was; ["scrollWidth", "clientWidth", "offsetLeft", "offsetWidth"].forEach((k) => delete El[k]); });
  server({ lead: { ...LEAD, cStage: "S3" }, stages: ["S1", "S2", "S3", "S4"].map((c) => ({ cCode: c, cDescEN: c, cDescFR: c, lActive: true })) });
  const p = await openOn(t, "/crm/pipeline/12", MANAGER);
  const bar = p.$(".crm-stagebar"), now = p.$(".crm-stagebar .on").closest("li").getBoundingClientRect();
  assert.equal(bar.scrollLeft, 350, "400 px in, less the 50 px that centre it");
  assert.ok(now.left >= 260 && now.right <= 560);
});

test("a lead: what a toast says is not in #crmLive too; a move, that has no toast, is", async (t) => {
  server({ lead: { ...LEAD } }, (url, m, b, db) => (url.endsWith("/win") ? { status: 200, data: Object.assign(db.lead, { cStatus: "won", cStage: "WON", iVersion: 9 }) } : null));
  const p = await openOn(t, "/crm/pipeline/12", QUOTER);
  await p.click("#crmQuote"); // the lead has no customer
  assert.notEqual(p.$("#toasts").textContent, "");
  assert.equal(p.$("#crmLive").textContent, "");
  p.$("#toasts").innerHTML = "";
  await p.click('[data-stage-to="PROPOSAL"]');
  assert.match(p.$("#crmLive").textContent, /Proposal/);
  assert.equal(p.$("#toasts").textContent, "");
  await p.click('[data-stage-to="WON"]');
  assert.notEqual(p.$("#toasts").textContent, "");
  assert.equal(p.$("#crmLive").textContent, "", "won: the toast says it");
});

test("a card won on the board is said by its toast alone", async (t) => {
  const p = await openBoard(t, (url, m) => (m === "POST" ? { status: 200, data: {} } : null), CLOSED_BOARD, MANAGER);
  await drag(p, 1, "WON");
  assert.notEqual(p.$("#toasts").textContent, "");
  assert.equal(p.$("#crmLive").textContent, "");
});

test("the board drawn again keeps how far down each column was", async (t) => {
  const p = await openBoard(t, (url, m) => (m === "POST" ? { status: 200, data: {} } : null));
  p.$('[data-drop="NEW"]').scrollTop = 120;
  p.$('[data-drop="OLD"]').scrollTop = 40;
  await drag(p, 9, "PROPOSAL");
  assert.equal(p.$('[data-drop="NEW"]').scrollTop, 120);
  assert.equal(p.$('[data-drop="OLD"]').scrollTop, 40);
  assert.ok(!p.$('[data-drop="PROPOSAL"]').scrollTop);
});

const REMIND = (items) => (url) => (url.includes("activities/reminders") ? { status: 200, data: { items: items() } } : null);
const finish = async (p, id) => { await p.click(`#caDone${id}`); await fire(p.$(".crm-dialog form"), "submit"); await settle(); };

test("a finished reminder does not come back while the reminders are read again", async (t) => {
  let left = [{ ...ACT }, { ...ACT, id: 6, cSummary: "Other" }], slow = false;
  const p = await openActs(t, () => left, (url) => (url.endsWith("/activities/5/done") ? ((left = left.filter((a) => a.id !== 5)), (slow = true), { status: 200, data: {} })
    : slow && url.includes("activities/reminders") ? never() : REMIND(() => left)(url)));
  assert.match(p.$("#caReminders").textContent, /Call back/);
  await finish(p, 5);
  await rest(260);
  assert.ok(!p.$('#caList [data-row="5"]'), "the list is the new one");
  assert.doesNotMatch(p.$("#caReminders").textContent, /Call back/);
  assert.match(p.$("#caReminders").textContent, /Other/);
});

test("the figure that changed is marked once: the next drawing is an ordinary one", async (t) => {
  let items = [{ ...ACT }, { ...ACT, id: 6 }];
  const p = await openActs(t, () => items, (url) => (url.endsWith("/activities/5/done") ? ((items = items.slice(1)), { status: 200, data: {} }) : null));
  await finish(p, 5);
  await rest(230);
  assert.ok(p.$(".crm-changed"));
  p.v.render();
  assert.ok(!p.$(".crm-changed"));
});

test("the screen left while the finished row leaves: the activities are not drawn over the next one", async (t) => {
  let items = [{ ...ACT }];
  const p = await openActs(t, () => items, (url) => (url.endsWith("/done") ? ((items = []), { status: 200, data: {} }) : null));
  await finish(p, 5);
  await rest(40);
  S.nextNav();
  p.$("#view").innerHTML = "<p>another screen</p>";
  await rest(260);
  assert.equal(p.$("#view").innerHTML, "<p>another screen</p>");
});

test("a menu or a button whose activity has gone does nothing, without an error", async (t) => {
  let items = [{ ...ACT }, { ...ACT, id: 6, cSummary: "Other" }];
  const p = await openActs(t, () => items);
  const done = p.$("#caDone5"), more = p.$("#caMore5");
  await p.click("#caMore5");
  const actions = p.$$('[role="menuitem"]');
  assert.equal(actions.length, 3);
  items = items.slice(1);
  await p.v.load();
  for (const b of [done, ...actions]) { fire(b, "click"); await settle(); } // a rejected action fails here
  assert.ok(!p.$(".crm-dialog, .app-dialog-host"));
  assert.equal(posts(/activities/).length, 0);
  assert.ok(more);
  // the same on a lead: the activities read again without it
  const s = server({});
  const q = await openOn(t, "/crm/pipeline/12", MANAGER);
  const old = q.$('#crmActsCard [data-done="5"]');
  await q.click('#crmActsCard [data-more="5"]');
  const olds = q.$$('[role="menuitem"]');
  assert.ok(old && olds.length);
  s.acts = [];
  await q.click('[data-stage-to="PROPOSAL"]');
  await q.v.load(); q.v.render(); await settle();
  assert.ok(!q.$('#crmActsCard [data-done="5"]'));
  sent.length = 0;
  for (const b of [old, ...olds]) { fire(b, "click"); await settle(); }
  assert.ok(!q.$(".crm-dialog, .app-dialog-host"));
  assert.equal(posts(/activities/).length, 0);
});

test("the menu when the screen is drawn again under it: held by the new button, or closed when the row has gone", async (t) => {
  let items = [{ ...ACT }, { ...ACT, id: 6, cSummary: "Other" }];
  const p = await openActs(t, () => items);
  await p.click("#caMore5");
  const first = p.$("#caMore5");
  p.v.render();
  const now = p.$("#caMore5");
  assert.ok(now !== first);
  assert.ok(p.$('[role="menu"]'));
  assert.equal(now.getAttribute("aria-expanded"), "true");
  assert.equal(now.getAttribute("aria-controls"), "crmRowMenu");
  fire(now, "pointerdown"); // its own press does not count as one elsewhere, or the click would open it again
  assert.ok(p.$('[role="menu"]'));
  await p.click("#caMore5");
  assert.ok(!p.$('[role="menu"]'), "the new button closes it");
  assert.equal(p.$("#caMore5").getAttribute("aria-expanded"), "false");
  await p.click("#caMore5");
  items = items.slice(1);
  await p.v.load(); p.v.render();
  assert.ok(!p.$('[role="menu"]'), "the row has gone");
});

test("a dialog closes the menu and gives the focus back to its button: the leaving question, a dialog of the CRM, of the app", async (t) => {
  const D = await load("dialog.js"), M = await load("screens/crm-menu.js");
  const p = await openActs(t, () => [{ ...ACT }]);
  const calls = [() => D.confirmDialog({ title: "Sure?" }), () => D8.formDialog({ title: "Form", fields: [], submit: async () => ({}) })];
  for (const ask of calls) {
    await p.click("#caMore5");
    assert.ok(p.$('[role="menu"]'));
    const said = ask(); await tick();
    assert.ok(!p.$('[role="menu"]'));
    assert.ok(p.$(".crm-dialog, .app-dialog-host").contains(p.active()));
    fire(p.active(), "keydown", { key: "Escape" });
    await said; await settle();
    assert.equal(p.active().id, "caMore5", "back on the button, not lost with the menu");
  }
  assert.ok(M);
  // the question of a form that is not saved
  server({});
  const q = await openOn(t, "/crm/pipeline/12", MANAGER);
  q.type("#f_cName", "Typed");
  await q.click("#crmActsCard [data-more]");
  assert.ok(q.$('[role="menu"]'));
  await q.go("#/crm/activities");
  assert.ok(q.$(".app-dialog-host"));
  assert.ok(!q.$('[role="menu"]'));
});

test("the menu follows its button when something scrolls, and closes once it is out of sight or the screen is left", async (t) => {
  const p = await openActs(t, () => [{ ...ACT }]);
  Object.assign(p.win, { innerWidth: 800, innerHeight: 600 });
  const at = (top) => { p.$("#caMore5").getBoundingClientRect = () => ({ top, bottom: top + 30, left: 700, right: 740, width: 40, height: 30 }); };
  at(100);
  await p.click("#caMore5");
  const menu = () => p.$('[role="menu"]');
  assert.equal(menu().style.top, "134px");
  at(60); fire(p.win, "scroll");
  assert.equal(menu().style.top, "94px");
  at(200); fire(p.win, "resize");
  assert.equal(menu().style.top, "234px");
  at(-80); fire(p.win, "scroll");
  assert.ok(!menu());
  const idle = p.win.listeners.filter((l) => l.type === "scroll").length;
  at(100); await p.click("#caMore5");
  assert.equal(p.win.listeners.filter((l) => l.type === "scroll").length, idle + 1);
  S.nextNav();
  assert.ok(!menu());
  assert.equal(p.win.listeners.filter((l) => l.type === "scroll").length, idle, "no listener left behind");
});

test("the funnel: an older answer never replaces a newer one, and nothing is drawn once the screen is left", async (t) => {
  const wait = [];
  const report = { scope: "all", totals: [{ cCurrency: "CAD", openCount: 1, dOpen: "10.00", dWeighted: "1.00", wonCount: 0, dWon: "0", lostCount: 0, dLost: "0" }], owners: [] };
  const only = (name) => ({ status: 200, data: { stages: [{ cCode: name, cDescEN: name, cDescFR: name, lActive: true, count: 1, totals: [{ cCurrency: "CAD", dRevenue: "5.00", dWeighted: "1.00" }] }] } });
  server({}, (url) => (url.includes("reports/funnel") ? new Promise((r) => wait.push(r)) : url.includes("reports/owners") ? { status: 200, data: report } : null));
  const p = await openOn(t, "/crm/report", { ...MANAGER, permissions: [...ALL, "crm.report:view"] });
  const again = p.v.loadFunnel();
  assert.equal(wait.length, 2);
  wait[1](only("Newer")); await again;
  assert.match(p.$("#crmFunnel").textContent, /Newer/);
  wait[0](only("Older")); await settle();
  assert.match(p.$("#crmFunnel").textContent, /Newer/);
  const late = p.v.loadFunnel();
  S.nextNav();
  p.$("#view").innerHTML = '<div id="crmFunnel">another screen</div>';
  wait[2](only("Late")); await late;
  assert.equal(p.$("#crmFunnel").textContent, "another screen");
});

test("signing out, another user or another company: the filters of the CRM are as on the first day, in the same objects", async () => {
  const K = await load("screens/crm-contacts.js"), Views = await load("views.js");
  const kept = [K.contactFilters, A.actFilters, P.boardState, P.listFilters, P.viewState, R.reportFilters];
  Views.clearListState();
  const fresh = kept.map((o) => structuredClone(o));
  assert.deepEqual([fresh[0].q, fresh[1].who, fresh[2].team, fresh[3].sort, fresh[4].applied, fresh[5].from], ["", "me", null, "-iNo", false, ""]);
  const dirty = () => {
    Object.assign(K.contactFilters, { q: "secret", customer: "C1", page: 4 });
    Object.assign(A.actFilters, { who: "user", user: "amorin", status: "done", extra: 1 });
    Object.assign(P.boardState, { team: "DIRECT", salesperson: "amorin" }); P.boardState.unfolded.add("NEW");
    Object.assign(P.listFilters, { q: "secret", page: 3 });
    Object.assign(P.viewState, { views: [{ id: 1 }], current: 1, applied: true });
    Object.assign(R.reportFilters, { from: "2026-01-01", salesperson: "amorin" });
  };
  dirty();
  Views.clearListState();
  assert.deepEqual(kept.map((o) => structuredClone(o)), fresh);
  P.boardState.unfolded.add("NEW");
  Views.clearListState();
  assert.equal(P.boardState.unfolded.size, 0, "a new set each time");
  // the two places that call it
  for (const f of ["login.js", "context.js"]) assert.match(readFileSync(join(STATIC, "js", f), "utf-8"), /^\s+clearListState\(\);/m, f);
});

test("signing out clears the filters of the quotes and of the duplicates too", async () => {
  const D = await load("screens/crm-duplicates.js"), L = await load("screens/quotes.js"), Views = await load("views.js");
  Object.assign(D.dupFilters, { kind: "lead", page: 3 });
  Object.assign(L.listFilters, { q: "secret", customer: "C1" });
  Object.assign(L.viewState, { views: [{ id: 1 }], current: 1 });
  Views.clearListState();
  assert.deepEqual([D.dupFilters.kind, D.dupFilters.page, L.listFilters.q, L.listFilters.customer, L.viewState.views, L.viewState.current], ["customer", 1, "", "", null, null]);
});

test("no text of an activity is left that no screen writes", () => {
  for (const l of ["fr", "en"]) for (const k of ["crm.act.editOne", "crm.act.deleteOne"]) assert.equal(k in I[l], false, k);
});
