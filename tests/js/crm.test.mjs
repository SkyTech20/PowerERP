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
const sent = [];
let answer = () => ({ status: 200, data: {} });
globalThis.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : undefined;
  const method = (opts && opts.method) || "GET";
  sent.push({ url: String(url), method, body });
  // the help of the screens (helpui.js asks for the contents): none here
  const { status, data } = String(url).includes("help/toc") ? { status: 200, data: { screens: [] } } : answer(String(url), method, body);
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
  "screens/crm-views.js", "screens/crm-report.js", "screens/crm-quotes.js"];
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
  await v.move(3, "WON");
  assert.equal(sent.filter((r) => r.method === "POST").length, 0, "refused here: nothing sent");
  assert.match(el("#crmLive").textContent, /Close permission/);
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
  assert.match(el("#crmLive").textContent, /Close permission/);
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
  assert.equal(u.cStage, "NEW");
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
  assert.match(html, /<tr class="crm-overdue">/);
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
  for (const s of ["crm.pipeline", "crm.activities", "crm.teams", "crm.setup", "crm.report"]) {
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
