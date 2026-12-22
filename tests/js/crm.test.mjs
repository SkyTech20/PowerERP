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
const NEW_FILES = ["screens/crm-common.js", "screens/crm-dialog.js", "screens/pipeline.js", "screens/lead.js", "screens/activities.js", "resources/crm.js"];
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
    if (url.includes("leads/12/timeline")) return { status: 200, data: { items: [{ type: "message", cKind: "tracking", cAuthor: "boss", dCreated: "2026-12-02T10:00:00-05:00", cBody: "", changes: [{ cField: "cStatus", cLabelKey: "crm.lead.cStatus", cOld: "open", cNew: "lost" }] }, { type: "message", cKind: "note", cAuthor: "boss", dCreated: "2026-12-01T10:00:00-05:00", cBody: "a &lt;b&gt;<br>line 2", changes: [] }], next: "x" } };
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
  assert.deepEqual(TABSETS.crmsetup.map(([k]) => k), ["crmtags", "crmlost", "utmsources", "utmmediums", "utmcampaigns", "acttypes"]);
  const api = Object.fromEntries([...TABSETS.crmteams, ...TABSETS.crmsetup].map(([k]) => [k, RES[k].api]));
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
  for (const s of ["crm.pipeline", "crm.activities", "crm.teams", "crm.setup"]) {
    const codes = (l) => [...readFileSync(join(ROOT, "help", l, s + ".md"), "utf-8").matchAll(/\{#([^}\s]+)\}\s*$/gm)].map((m) => m[1]);
    assert.deepEqual(codes("fr"), codes("en"), s);
    assert.ok(codes("en").includes("crm.pipeline.close") || s !== "crm.pipeline");
  }
});
