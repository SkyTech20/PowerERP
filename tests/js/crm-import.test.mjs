// CRM import, duplicates and merge (decision 0041 §2.4, wave W2 task A): the pure helpers of
// static/js/screens/crm-import.js and crm-duplicates.js, and their rendering with a fake DOM.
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
const S = await load("state.js");
const M = await load("screens/crm-import.js");
const D = await load("screens/crm-duplicates.js");
const I = window.ERP_I18N;
const view = () => el("#view").innerHTML;
const perms = (...p) => ({ username: "boss", name: "B", role: "MGR", isAdmin: false, permissions: p });
const MANAGER = perms("crm.import:view", "crm.import:create", "crm.duplicates:view", "crm.duplicates:edit", "crm.duplicates:merge", "crm.pipeline:view");

test("the texts of the import and the duplicates are in English and French", () => {
  const mine = (lang) => Object.keys(I[lang]).filter((k) => /^crm\.(imp|dup)\./.test(k) || ["err.invalid_file", "err.same_customer", "menu.crm.import", "menu.crm.duplicates"].includes(k));
  assert.ok(mine("en").length > 150);
  assert.deepEqual(mine("en").sort(), mine("fr").sort());
  for (const k of [...M.IMPORT_KINDS.map((x) => "crm.imp.kind." + x), ...M.ACTIONS.map((a) => "crm.imp.action." + a)]) assert.ok(I.fr[k] && I.en[k], k);
});

test("the import helpers: the file, the base64, the mapping problems, a row's outcome, the limit text", () => {
  assert.equal(M.bytesToBase64(new TextEncoder().encode("Nom;Courriel\nÉté;a@b.c\n")), Buffer.from("Nom;Courriel\nÉté;a@b.c\n").toString("base64"));
  assert.equal(M.fileProblem(null), "required");
  assert.equal(M.fileProblem({ name: "x.pdf", size: 3 }), "type");
  assert.equal(M.fileProblem({ name: "x.csv", size: 0 }), "empty");
  assert.equal(M.fileProblem({ name: "x.XLSX", size: M.MAX_BYTES + 1 }), "too_large");
  assert.equal(M.fileProblem({ name: "clients.csv", size: 10 }), "");
  const fields = [{ cField: "cExternalId", lRequired: false }, { cField: "cName", lRequired: true }, { cField: "cEmail", lRequired: false }];
  assert.deepEqual(M.mappingProblems({ A: "cExternalId", B: "" }, fields), [{ code: "required", field: "cName" }]);
  assert.deepEqual(M.mappingProblems({ A: "cName", B: "cEmail", C: "cEmail" }, fields), [{ code: "duplicate", field: "cEmail" }]);
  assert.deepEqual(M.mappingProblems({ A: "cName" }, fields), []);
  assert.equal(M.writable({ create: 2, update: 1, flag: 1, error: 5 }), 4);
  assert.equal(M.writable(null), 0);
  assert.equal(M.rowOutcome({ cAction: "flag", cCandidate: "C0012" }), "Created and flagged: looks like C0012");
  assert.equal(M.rowOutcome({ cAction: "update", cRecord: "C0012" }), "Updates C0012");
  assert.equal(M.rowOutcome({ cAction: "error", cError: "required", cField: "cName" }), "This field is required. (Name)");
  assert.equal(M.mappingErrorText({ error: "required", detail: "cName" }), "The required field Name has no column.");
  assert.equal(M.mappingErrorText({ error: "invalid_value", detail: "Colonne X" }), "The column Colonne X is not in the file.");
  const e = { code: "limit_reached", info: { limit: 100, used: 95, adding: 8, fit: 5 } };
  assert.equal(M.limitText(e), "Nothing was imported: 8 more contacts would pass your plan's limit (95 / 100). 5 can still be added.");
  assert.equal(M.limitText({ code: "forbidden" }), "");
});

const JOB = {
  id: 7, cKind: "customers", cFileName: "clients.csv", cStatus: "ready", lDryRun: true, columns: ["ID externe", "Nom", "Divers"],
  mapping: { "ID externe": "cExternalId", Nom: "cName", Divers: "" }, mappingError: null,
  fields: [{ cField: "cExternalId", lRequired: false }, { cField: "cName", lRequired: true }],
  counts: { total: 3, create: 1, update: 1, flag: 1, error: 0, skip: 0 },
  rows: { total: 3, page: 1, size: 50, items: [
    { iRow: 2, cAction: "update", cExternalId: "C01", cRecord: "C0012", cError: "", cField: "", cCandidate: "", data: { "ID externe": "C01", Nom: "Boulangerie <BST>" } },
    { iRow: 3, cAction: "flag", cExternalId: "C99", cRecord: "", cError: "", cField: "", cCandidate: "C0012", data: { "ID externe": "C99", Nom: "Boulangerie Ste" } },
  ] },
};

test("the import screen: the upload step, the preview (nothing written), the confirm and the limit refusal", async () => {
  S.setUser(MANAGER);
  answer = (url) => (url.endsWith("v1/imports") ? { status: 200, data: { items: [{ ...JOB, cStatus: "done", dCreated: "2026-12-20T10:00:00-05:00" }] } } : { status: 200, data: {} });
  const v = M.crmImportView();
  await v.load(); v.render();
  let html = view();
  assert.match(html, /id="impKind"/);
  assert.match(html, /type="file" id="impFile"/);
  assert.match(html, /id="impUpload"/);
  assert.match(html, /data-job="7"/);
  // a file refused before sending
  el("#impFile").files = [{ name: "x.pdf", size: 3 }];
  el("#impUpload").on.click();
  assert.equal(el("#impFile_e").textContent, "A CSV or Excel file (.csv, .txt, .xlsx).");
  // the upload: JSON with the file in base64; the preview of the job: the mapping, the figures, the rows (escaped)
  el("#impFile").files = [{ name: "clients.csv", size: 9, arrayBuffer: async () => new TextEncoder().encode("Nom\nAlpha\n").buffer }];
  answer = (url, method) => (url.endsWith("v1/imports") && method === "POST" ? { status: 201, data: JOB } : { status: 200, data: JOB });
  sent.length = 0;
  el("#impUpload").on.click();
  await new Promise((r) => setTimeout(r, 20));
  const up = sent.find((x) => x.method === "POST");
  assert.equal(up.url, "api/v1/imports");
  assert.deepEqual(up.body, { kind: "customers", cFileName: "clients.csv", cContent: Buffer.from("Nom\nAlpha\n").toString("base64") });
  html = view();
  assert.match(html, /Preview: nothing is written yet/);
  assert.match(html, /<select id="impMap0" data-col="ID externe"/);
  assert.match(html, /<option value="cName" selected>Name \*<\/option>/);
  assert.match(html, /Boulangerie &lt;BST&gt;/);
  // the preview says what will happen (B-19), and step 1 keeps its title
  assert.match(html, /Will be created and flagged: looks like C0012/);
  assert.doesNotMatch(html, /Created and flagged/);
  assert.match(html, /<h2>1\. The file<\/h2>/);
  assert.match(html, /id="impConfirm" >/, "3 rows to write: the confirm is open");
  assert.match(html, /Import 3 rows/);
  // the confirm refused by the plan's limit: nothing written, how many fit
  answer = () => ({ status: 409, data: { error: "limit_reached", field: "contacts", detail: { limit: 100, used: 99, adding: 3, fit: 1, plans: ["TEAM"] } } });
  el("#impConfirm").on.click();
  await new Promise((r) => setTimeout(r, 20));
  assert.match(view(), /Nothing was imported: 3 more contacts would pass your plan&#39;s limit \(99 \/ 100\)\. 1 can still be added\./);
  // the confirm: done, the link to the review of the possible duplicates
  answer = () => ({ status: 200, data: { ...JOB, cStatus: "done", lDryRun: false } });
  el("#impConfirm").on.click();
  await new Promise((r) => setTimeout(r, 20));
  html = view();
  assert.match(html, /Import done: 3 rows written, 0 with an error\./);
  assert.match(html, /href="#\/crm\/duplicates">Review the 1 possible duplicates/);
  assert.doesNotMatch(html, /id="impConfirm"/);
  // a mapping without the name: the problem shown, the confirm closed
  answer = () => ({ status: 200, data: { ...JOB, mapping: { "ID externe": "cExternalId", Nom: "", Divers: "" }, mappingError: { error: "required", field: "mapping", detail: "cName" } } });
  const v3 = M.crmImportView();
  answer = (url, method) => (method === "POST" ? { status: 201, data: { ...JOB, mapping: { "ID externe": "cExternalId", Nom: "", Divers: "" }, mappingError: { error: "required", field: "mapping", detail: "cName" } } } : { status: 200, data: { items: [] } });
  await v3.load(); v3.render();
  el("#impUpload").on.click();
  await new Promise((r) => setTimeout(r, 20));
  html = view();
  assert.match(html, /The required field Name has no column\./);
  assert.match(html, /id="impConfirm" disabled/);
  // a viewer: the list only
  S.setUser(perms("crm.import:view"));
  answer = () => ({ status: 200, data: { items: [] } });
  const ro = M.crmImportView();
  await ro.load(); ro.render();
  assert.doesNotMatch(view(), /id="impUpload"/);
  assert.match(view(), /You can see the imports, not make one/);
});

test("the duplicates helpers: the query, the reasons, the default choices and the merge request", () => {
  Object.assign(D.dupFilters, { kind: "customer", status: "open", page: 1, size: 25 });
  assert.equal(D.pairQuery(), "kind=customer&status=open&page=1&size=25");
  assert.equal(D.reasonsText(["name", "business_no"]), "name, NEQ");
  const preview = {
    master: { cCode: "C1" }, others: [{ cCode: "C2" }], versions: { C1: 3, C2: 0 },
    fields: [
      { cField: "cName", master: "Alpha", values: { C2: "Alpha inc." }, cSource: "C1", kept: "Alpha", lDiffers: true },
      { cField: "cEmail", master: "", values: { C2: "a@x.ca" }, cSource: "C2", kept: "a@x.ca", lDiffers: true },
    ],
    moves: { contacts: 2, addresses: 0, leads: 1 }, stays: { issuedInvoices: 1 },
  };
  const choices = D.defaultChoices(preview);
  assert.deepEqual(choices, { cName: "C1", cEmail: "C2" });
  assert.deepEqual(D.mergePayload(preview, choices), { master: "C1", others: ["C2"], fields: { cEmail: "C2" }, versions: { C1: 3, C2: 0 } });
  assert.deepEqual(D.mergePayload(preview, { ...choices, cName: "C2" }).fields, { cName: "C2", cEmail: "C2" });
  assert.equal(D.keptValue(preview.fields[0], { cName: "C2" }, "C1"), "Alpha inc.");
  assert.equal(D.keptValue(preview.fields[1], {}, "C1"), "a@x.ca");
  assert.equal(D.movesText(preview.moves), "2 contacts, 1 leads");
  assert.equal(D.mergeFieldLabel("cBusinessNo"), "NEQ / business number");
  assert.equal(D.mergeFieldLabel("cTaxExemptNo"), I.en["sales.f.cTaxExemptNo"]);
});

const PAIR = { id: 5, cKind: "customer", a: { cCode: "C1", cName: "Alpha <inc>", cEmail: "a@x.ca" }, b: { cCode: "C2", cName: "Alpha" }, reasons: ["name"], cStatus: "open", cSource: "import", cDecidedBy: "" };

test("the duplicates screen: the list, the actions by permission, the merge preview, the errors", async () => {
  S.setUser(MANAGER);
  answer = (url) => (url.includes("v1/crm/duplicates?") ? { status: 200, data: { total: 1, page: 1, size: 25, items: [PAIR] } } : { status: 200, data: {} });
  const v = D.crmDuplicatesView();
  await v.load(); v.render();
  let html = view();
  assert.match(html, /Alpha &lt;inc&gt;/);
  assert.match(html, /data-merge="5"/);
  assert.match(html, /data-dismiss="5"/);
  assert.match(html, /id="dupScan"/);
  // a viewer: no merge, no dismiss, no scan
  S.setUser(perms("crm.duplicates:view"));
  v.render();
  html = view();
  assert.doesNotMatch(html, /data-merge=|data-dismiss=|id="dupScan"/);
  // the merge preview: the fields that differ with a choice, what moves, what stays
  S.setUser(MANAGER);
  const preview = {
    master: { cCode: "C1", cName: "Alpha <inc>" }, others: [{ cCode: "C2", cName: "Alpha" }], versions: { C1: 0, C2: 0 },
    fields: [{ cField: "cName", master: "Alpha <inc>", values: { C2: "Alpha" }, cSource: "C1", kept: "Alpha <inc>", lDiffers: true },
      { cField: "cCity", master: "Laval", values: { C2: "Laval" }, cSource: "C1", kept: "Laval", lDiffers: false }],
    moves: { contacts: 1, addresses: 0, leads: 0, activities: 0, messages: 2, draftInvoices: 0 }, stays: { issuedInvoices: 3 },
  };
  answer = (url) => (url.includes("merge-preview") ? { status: 200, data: preview } : { status: 200, data: { total: 1, page: 1, size: 25, items: [PAIR] } });
  sent.length = 0;
  await v.openMerge(PAIR, "C1");
  html = view();
  assert.ok(sent.some((s) => s.url === "api/v1/customers/C1/merge-preview?others=C2"));
  assert.match(html, /id="dupMerge"/);
  assert.match(html, /name="dupF_cName" value="C2"/);
  assert.doesNotMatch(html, /dupF_cCity/, "only the fields that differ");
  assert.match(html, /1 contacts, 2 messages/);
  assert.match(html, /3 issued invoices stay/);
  assert.match(html, /id="dupDoMerge"/);
  // a refused preview: the error, a way back
  answer = (url) => (url.includes("merge-preview") ? { status: 409, data: { error: "invalid_status", field: "cMergedInto", detail: "merged" } } : { status: 200, data: { total: 0, page: 1, size: 25, items: [] } });
  await v.openMerge(PAIR, "C2");
  assert.match(view(), /id="dupCancel"/);
  assert.match(view(), /role="alert"/);
  // an error of the list: the retry
  answer = () => ({ status: 500, data: { error: "generic" } });
  await v.load(); v.render();
  assert.match(view(), /id="dupRetry"/);
});
