// Sales > Quotes (decision 0041 §4, wave W3 task Q4): the list and the editor (static/js/screens/quotes.js,
// quote-editor.js) against the API contract, with fetch mocked: the editor posts /quotes/calc and shows the server's
// totals (never computing a tax), a stale save (409 stale_version) offers a reload, Send answers 409
// approval_required ("held"), the Send dialog's body is the contract's, a manual acceptance needs its evidence.
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(ROOT, "static");
globalThis.window = { addEventListener() {}, removeEventListener() {}, scrollTo() {}, dispatchEvent() {}, confirm: () => true, open: () => ({}) };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const els = new Map();
function fakeEl(sel) {
  return {
    sel, innerHTML: "", value: "", hidden: false, disabled: false, checked: false, files: [], isConnected: true, dataset: {}, style: {}, className: "", textContent: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, firstElementChild: null,
    on: {}, addEventListener(type, fn) { this.on[type] = fn; }, setAttribute() {}, removeAttribute() {}, focus() {}, insertAdjacentHTML() {}, appendChild() {}, remove() {},
    querySelector: (s) => el(s), querySelectorAll: () => [], contains: () => true, setSelectionRange() {}, closest: () => null,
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
  const raw = opts && opts.body;
  const body = raw && typeof raw === "string" ? JSON.parse(raw) : raw;
  const method = (opts && opts.method) || "GET";
  const call = { url: String(url), method, body, headers: (opts && opts.headers) || {} };
  sent.push(call);
  const { status, data } = String(url).includes("help/toc") ? { status: 200, data: { screens: [] } } : answer(String(url), method, body, call);
  return { ok: status < 400, status, json: async () => data, blob: async () => new Blob(["%PDF"]) };
};

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js", "crm.js", "admin.js"]) await load("resources/" + f);
const S = await load("state.js");
const routes = await load("routes.js");
const Q = await load("screens/quotes.js");
const E = await load("screens/quote-editor.js");
const { resolve } = await load("router.js");
const I = window.ERP_I18N;
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));

const ACTIONS = ["view", "create", "edit", "delete", "send", "approve", "accept", "print"];
const REP = { username: "mbenali", name: "M", role: "REP", isAdmin: false, permissions: ACTIONS.filter((a) => a !== "approve").map((a) => `sales.quotes:${a}`) };
const MANAGER = { ...REP, username: "boss", permissions: ACTIONS.map((a) => `sales.quotes:${a}`) };

// The client's fixture (QA-06): 12 × 100.00 less 10 % = 1,080.00; GST 54.00, QST 107.73; total 1,241.73
const LINE = { id: 4410, iSeq: 1, cLineType: "product", cProduct: "P100", cDescription: "Widget", dQty: "12", cUOM: "UN", dPrice: "100.00", dDiscountPct: "10", dNetPrice: "90.00", dAmount: "1080.00", cTaxGroup: "QC",
  taxes: [{ cTaxCode: "GST", dRate: "5", dBase: "1080.00", dTax: "54.00" }, { cTaxCode: "QST", dRate: "9.975", dBase: "1080.00", dTax: "107.73" }] };
const QUOTE = {
  id: 7, cQuoteNo: "Q-00007", cCustomer: "C1", cContactUid: "U1", iOpportunity: 12, cSalesperson: "mbenali", cTeam: "", cCurrency: "CAD", cLang: "fr", iCurrentRevision: 1, cStatus: "draft", iVersion: 3,
  revision: { iRevision: 1, cStatus: "draft", cReference: "RFQ-1", dDate: "2026-12-20", dValidUntil: "2027-01-19", cBillTo: "", cShipTo: "", cDeliveryTerms: "", cTermCode: "N30", cPriceList: "", cNotes: "", cCustomerNotes: "", cTermsText: "",
    dSubTotal: "1080.00", dDiscountTotal: "120.00", dTaxTotal: "161.73", dTotal: "1241.73", dMaxDiscountPct: "10", cApprovalStatus: "not_required", lApprovalRequired: false, dApprovalThreshold: "15", iVersion: 3, lines: [LINE] },
  revisions: [{ iRevision: 1, cStatus: "draft", dTotal: "1241.73", dSent: null, hasPdf: false }],
};
const CUSTOMER = { cCode: "C1", cName: "Usinage Tremblay", cCurrency: "CAD", cLang: "fr", cPriceList: "", cTermCode: "N30",
  contacts: [{ cUid: "U1", cName: "Marie Tremblay", cEmail: "marie@tremblay.test", lPrimary: true, lBilling: true }, { cUid: "U2", cName: "No Mail", cEmail: "" }] };
const CALC = {
  dSubTotal: "1080.00", dDiscountTotal: "120.00", dTaxTotal: "161.73", dTotal: "1241.73",
  taxes: [{ cTaxCode: "GST", dRate: "5", dBase: "1080.00", dTax: "54.00" }, { cTaxCode: "QST", dRate: "9.975", dBase: "1080.00", dTax: "107.73" }],
  lines: [{ dNetPrice: "90.00", dAmount: "1080.00", dPrice: "100.00", dDiscountPct: "10", taxes: LINE.taxes }], warnings: [],
};
// The answers of the server: the quote, its customer, its events, the lookups; `extra` first
function server(extra, quote = QUOTE) {
  return (url, method, body, call) => {
    const x = extra ? extra(url, method, body, call) : null;
    if (x) return x;
    if (url.includes("api/lookups/")) return { status: 200, data: [] };
    if (url.endsWith("api/customers/C1")) return { status: 200, data: CUSTOMER };
    if (/api\/v1\/quotes\/7\/events$/.test(url)) return { status: 200, data: [{ id: 1, cKind: "approval_requested", cActor: "mbenali", dAt: "2026-12-20T10:00:00Z", iRevision: 1, detail: { maxDiscountPct: "20" }, recipients: [] }] };
    if (/api\/v1\/quotes\/7$/.test(url) && method === "GET") return { status: 200, data: quote };
    if (url.endsWith("api/v1/quotes/calc")) return { status: 200, data: CALC };
    return { status: 200, data: {} };
  };
}
async function openEditor(user = REP, extra, quote) {
  S.setUser(user);
  S.nextNav();
  answer = server(extra, quote);
  const v = E.quoteEditorView(7, new URLSearchParams(""));
  assert.equal(await v.load(), true);
  v.render();
  return v;
}
const callsTo = (re, method) => sent.filter((c) => re.test(c.url) && (!method || c.method === method));

// ------------------------------------------------------------------ the menu and the router
test("Sales > Quotes is a menu entry with its route; the router opens the list, a quote and a new one", () => {
  const sales = routes.MENU.find((m) => m.k === "sales");
  const item = sales.items.find((i) => typeof i === "object" && i.k === "sales.quotes");
  assert.equal(item.route, "/sales/quotes");
  assert.ok(!sales.items.includes("sales.quotes"), "the placeholder is gone");
  S.setUser(REP);
  assert.equal(routes.canOpen("/sales/quotes/7"), true);
  assert.equal(routes.activeMenuRoute("/sales/quotes/7"), "/sales/quotes");
  assert.equal(routes.activeMenuRoute("/sales/quotes/new"), "/sales/quotes");
  for (const p of ["/sales/quotes", "/sales/quotes/7", "/sales/quotes/new?customer=C1&opportunity=12"]) assert.equal(typeof resolve(p).load, "function", p);
  S.setUser({ ...REP, permissions: [] });
  assert.equal(routes.canOpen("/sales/quotes"), false);
});

// ------------------------------------------------------------------ live totals (QA-06)
test("the editor posts the quote to /quotes/calc and shows the server's totals, taxes and line amounts", async () => {
  const v = await openEditor(REP, (url) => (url.endsWith("api/v1/quotes/calc") ? { status: 200, data: { ...CALC, dTotal: "1241.73", warnings: [{ error: "no_price", field: "lines[0].dPrice" }] } } : null));
  sent.length = 0;
  v.setLine(0, "dQty", "12", "input");
  await tick(E.CALC_DELAY + 80); // debounced
  const calls = callsTo(/api\/v1\/quotes\/calc$/, "POST");
  assert.equal(calls.length, 1);
  const body = calls[0].body;
  assert.equal(body.cCustomer, "C1");
  // a new quantity asks the price of its tier again (the price was not typed): the server answers it
  assert.deepEqual(body.lines[0], { iSeq: 1, id: 4410, cLineType: "product", cProduct: "P100", cDescription: "Widget", dQty: "12", cUOM: "UN", dPrice: "", dDiscountPct: "10", cTaxGroup: "QC" });
  assert.equal(v.state().m.lines[0].dPrice, "100.00");
  const totals = el("#qtTotals").innerHTML;
  assert.match(totals, /\$1,080\.00/);
  assert.match(totals, /GST 5 %<\/td><td class="num">\$54\.00/);
  assert.match(totals, /QST 9\.975 %<\/td><td class="num">\$107\.73/);
  assert.match(totals, /data-total="total">\$1,241\.73/);
  assert.match(el("#qtWarn").innerHTML, /line 1, Price/); // the server's warning, on its line
  assert.equal(el("#ql_0_dAmount").textContent, "$1,080.00");
});

test("the totals shown are the server's, never computed in the browser", async () => {
  const v = await openEditor(REP, (url) => (url.endsWith("api/v1/quotes/calc") ? { status: 200, data: { ...CALC, dTaxTotal: "1.00", dTotal: "999.99", taxes: [{ cTaxCode: "GST", dRate: "5", dTax: "1.00" }] } } : null));
  await v.recalc();
  assert.match(el("#qtTotals").innerHTML, /data-total="total">\$999\.99/);
  assert.doesNotMatch(el("#qtTotals").innerHTML, /1,241\.73/);
});

test("a calc answer fills only the cells the user left empty, and an older answer is dropped", () => {
  const m = { lines: [{ cProduct: "P1", dPrice: "", dDiscountPct: "5", cDescription: "" }] };
  const snap = Q.snapshotLines(m.lines);
  m.lines[0].dDiscountPct = "7"; // typed while the calc was out
  Q.applyCalc(m, { dTotal: "10.00", lines: [{ dPrice: "100.00", dDiscountPct: "5", cDescription: "Widget", dNetPrice: "95.00", dAmount: "95.00" }] }, snap);
  assert.equal(m.lines[0].dPrice, "100.00");
  assert.equal(m.lines[0].dDiscountPct, "7");
  assert.equal(m.lines[0].cDescription, "Widget");
  assert.equal(m.lines[0].dAmount, "95.00");
  assert.equal(m.totals.dTotal, "10.00");
});

test("a price typed for one product does not stick to the next one: a new qty asks the server's tier price again", async () => {
  const v = await openEditor(REP);
  v.setLine(0, "dPrice", "10.00", "input"); // typed by hand on P100
  v.setLine(0, "cProduct", "P200", "change"); // another product
  v.state().m.lines[0].dPrice = "80.00"; // the calc filled in P200's qty-1 price
  sent.length = 0;
  v.setLine(0, "dQty", "100", "input");
  await tick(E.CALC_DELAY + 80);
  const calls = callsTo(/api\/v1\/quotes\/calc$/, "POST");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.lines[0].cProduct, "P200");
  assert.equal(calls[0].body.lines[0].dPrice, "", "the server resolves the 100-unit tier price");
});

// ------------------------------------------------------------------ save
test("Save sends PUT /quotes/<id> with the header, the lines and iVersion", async () => {
  const v = await openEditor(REP, (url, method) => (method === "PUT" ? { status: 200, data: { ...QUOTE, iVersion: 4 } } : null));
  sent.length = 0;
  await v.save();
  const put = callsTo(/api\/v1\/quotes\/7$/, "PUT")[0];
  assert.equal(put.body.iVersion, 3);
  assert.equal(put.body.cCustomer, "C1");
  assert.equal(put.body.lines.length, 1);
  assert.equal(put.body.lines[0].iSeq, 1);
  assert.equal(v.state().m.iVersion, 4);
});

test("a stale save (409 stale_version) keeps what was typed and offers to reload the quote", async () => {
  let reloaded = false;
  const v = await openEditor(REP, (url, method) => {
    if (method === "PUT") return { status: 409, data: { error: "stale_version", detail: "5" } };
    if (/quotes\/7$/.test(url) && method === "GET" && reloaded) return { status: 200, data: { ...QUOTE, iVersion: 5, revision: { ...QUOTE.revision, cReference: "theirs" } } };
    return null;
  });
  v.setHeader("cReference", "mine", "input");
  await v.save();
  assert.match(el("#qtAlert").innerHTML, /data-stale/);
  assert.match(el("#qtAlert").innerHTML, /id="qtReload"/);
  assert.equal(v.state().m.cReference, "mine"); // the draft is kept
  reloaded = true;
  await el("#qtReload").on.click();
  assert.equal(v.state().m.iVersion, 5);
  assert.equal(v.state().m.cReference, "theirs");
  assert.equal(v.state().alertHtml, "");
});

test("a 422 on a line is shown on its cell (lines[0].dQty), the lines kept", async () => {
  const v = await openEditor(REP, (url, method) => (method === "PUT" ? { status: 422, data: { error: "positive", field: "lines[0].dQty" } } : null));
  v.setLine(0, "dQty", "0", "input");
  await v.save();
  assert.deepEqual(v.state().errors, { "lines.0.dQty": "positive" });
  assert.equal(v.state().m.lines[0].dQty, "0");
  const html = el("#view").innerHTML;
  assert.match(html, /<td class="w-xs num invalid"[^>]*><input[^>]*id="ql_0_dQty"[^>]*aria-invalid="true"/);
  assert.match(html, /Must be greater than zero\./);
  assert.equal(Q.quoteErrorText({ code: "positive", field: "lines[0].dQty" }), "Must be greater than zero. (line 1, Qty)");
});

test("an error of the form is read aloud once: by the toast, not by the text under its field too", async () => {
  const v = await openEditor(REP, (url, method) => (method === "PUT" ? { status: 422, data: { error: "positive", field: "lines[0].dQty" } } : null));
  const said = [];
  el("#toasts").appendChild = (n) => said.push(n.textContent);
  await v.save();
  assert.equal(said.length, 1);
  assert.match(el("#view").innerHTML, /class="err"[^>]*>Must be greater/);
  assert.doesNotMatch(el("#view").innerHTML, /role="alert"/);
  v.state().m.cCustomer = "";
  await v.save();
  assert.equal(said.length, 2);
  assert.match(el("#view").innerHTML, /class="err" id="qt_cCustomer_e">\w/);
  assert.doesNotMatch(el("#view").innerHTML, /role="alert"/);
});

test("a new quote: the first save uses the plan's quota; 409 quota_exhausted links to My plan", async () => {
  S.setUser(REP);
  S.nextNav();
  answer = server((url, method) => (url.endsWith("api/v1/quotes") && method === "POST" ? { status: 409, data: { error: "quota_exhausted", field: "quotes", detail: { used: 10, limit: 10 } } } : null));
  const v = E.quoteEditorView(null, new URLSearchParams("customer=C1&opportunity=12"));
  await v.load();
  v.render();
  // QA-02: the quote made from a lead takes its customer, the customer's currency and the opportunity
  assert.equal(v.state().m.cCustomer, "C1");
  assert.equal(v.state().m.cCurrency, "CAD");
  assert.equal(v.state().m.iOpportunity, 12);
  assert.equal(v.state().m.cContactUid, "U1");
  sent.length = 0;
  await v.save();
  const post = callsTo(/api\/v1\/quotes$/, "POST")[0];
  assert.equal(post.body.iOpportunity, 12);
  assert.equal("iVersion" in post.body, false);
  assert.match(el("#qtAlert").innerHTML, /data-plan-code="quota_exhausted"/);
  assert.match(el("#qtAlert").innerHTML, /href="#\/account\/plan\?feature=sales\.quotes"/);
  assert.match(el("#qtAlert").innerHTML, /10 \/ 10/);
});

test("403 upgrade_required: an upgrade prompt with the plans' link, on the list too", async () => {
  const notice = Q.planNoticeHtml({ code: "upgrade_required", field: "approvals", detail: "team,business" });
  assert.match(notice, /href="#\/account\/plan\?feature=sales\.quotes"/);
  assert.match(Q.planNoticeHtml({ code: "upgrade_required", field: "sales.orders" }), /feature=sales\.orders/);
  assert.equal(Q.planNoticeHtml({ code: "not_found" }), "");
  S.setUser(REP);
  S.nextNav();
  answer = (url) => (url.includes("api/v1/quotes?") ? { status: 403, data: { error: "upgrade_required", field: "sales.quotes" } } : { status: 200, data: { items: [] } });
  const v = Q.quotesListView();
  await v.load();
  v.render();
  assert.match(el("#view").innerHTML, /data-plan-code="upgrade_required"/);
});

// ------------------------------------------------------------------ approval (QA-07)
test("Send answers 409 approval_required: the quote is held (discount above 15 %) and offers Submit", async () => {
  const v = await openEditor(REP, (url) => (url.endsWith("/send") ? { status: 409, data: { error: "approval_required", field: "revision", detail: "20" } } : null));
  const done = v.send();
  await tick();
  el("#crmd_c_U1").checked = true;
  el("#crmd_emails").value = "";
  el("#crmd_templateCode").value = "quote_send";
  el("#crmd_message").value = "";
  el("#crmd_manual").checked = false;
  await el("form").on.submit({ preventDefault() {} });
  await done;
  assert.equal(v.state().held, true);
  assert.match(el("#qtAlert").innerHTML, /Held: a discount is above 15%/);
  assert.match(el("#qtAlert").innerHTML, /id="qtSubmitHeld"/);
  assert.match(el("#view").innerHTML, /id="qtSubmit"/); // the approval panel offers Submit
  assert.doesNotMatch(el("#view").innerHTML, /id="qtSend"/);
});

test("submit / approve: POST with the revision, iVersion and an Idempotency-Key; approve only for a manager", async () => {
  const pending = { ...QUOTE, cStatus: "pending", revision: { ...QUOTE.revision, cStatus: "pending", cApprovalStatus: "pending" } };
  let v = await openEditor(REP, null, pending);
  assert.doesNotMatch(el("#view").innerHTML, /id="qtApprove"/);
  v = await openEditor(MANAGER, null, pending);
  assert.match(el("#view").innerHTML, /id="qtApprove"/);
  assert.match(el("#view").innerHTML, /id="qtReject"/);
  sent.length = 0;
  await v.action("approve");
  const call = callsTo(/api\/v1\/quotes\/7\/approve$/, "POST")[0];
  assert.deepEqual(call.body, { revision: 1, iVersion: 3 });
  assert.match(call.headers["Idempotency-Key"], /^[0-9a-f-]{36}$/);
});

// ------------------------------------------------------------------ send (decision 0041 §4.5)
test("the Send dialog's body matches the contract: revision, recipients, templateCode, message, manual", async () => {
  const v = await openEditor(REP, (url) => (url.endsWith("/send") ? { status: 200, data: { ok: true } } : null));
  sent.length = 0;
  const done = v.send();
  await tick();
  el("#crmd_c_U1").checked = true;
  el("#crmd_emails").value = "buyer@client.test, achat@client.test";
  el("#crmd_templateCode").value = "quote_send";
  el("#crmd_message").value = "Voici notre soumission.";
  el("#crmd_manual").checked = false;
  await el("form").on.submit({ preventDefault() {} });
  await done;
  const call = callsTo(/api\/v1\/quotes\/7\/send$/, "POST")[0];
  assert.deepEqual(call.body, {
    revision: 1, iVersion: 3, templateCode: "quote_send", message: "Voici notre soumission.", manual: false,
    recipients: [{ contactUid: "U1" }, { email: "buyer@client.test" }, { email: "achat@client.test" }],
  });
  assert.ok(call.headers["Idempotency-Key"]);
  // "mark as sent without e-mail": no recipient, manual
  assert.deepEqual(Q.sendPayload({ iCurrentRevision: 2, iVersion: 9 }, { manual: true, c_U1: true, emails: "x@y.z", message: "m" }, CUSTOMER.contacts),
    { revision: 2, iVersion: 9, recipients: [], templateCode: "", message: "", manual: true });
  assert.deepEqual(Q.sendProblem({ emails: "" }, CUSTOMER.contacts), { code: "no_recipient", field: "emails" });
  assert.equal(Q.sendProblem({ emails: "not-an-email" }, CUSTOMER.contacts).code, "bad_email");
  assert.equal(Q.sendProblem({ manual: true }, CUSTOMER.contacts), null);
});

test("one Idempotency-Key per dialog opened: a retry in the same dialog sends the same key", async () => {
  const keys = [];
  let k = 0;
  const v = await openEditor(REP, (url, method, body, call) => {
    if (!url.endsWith("/send")) return null;
    keys.push(call.headers["Idempotency-Key"]);
    return ++k === 1 ? { status: 500, data: { error: "generic" } } : { status: 200, data: {} };
  });
  const done = v.send();
  await tick();
  el("#crmd_manual").checked = true;
  await el("form").on.submit({ preventDefault() {} }); // refused: the dialog stays open
  await el("form").on.submit({ preventDefault() {} });
  await done;
  assert.equal(keys.length, 2);
  assert.equal(keys[0], keys[1]);
  // another dialog: another key
  const again = v.send();
  await tick();
  el("#crmd_manual").checked = true;
  await el("form").on.submit({ preventDefault() {} });
  await again;
  assert.notEqual(keys[2], keys[0]);
});

// ------------------------------------------------------------------ manual acceptance (QA-18 evidence)
test("a manual acceptance needs its evidence: a file (uploaded first) or a note", async () => {
  assert.deepEqual(Q.acceptProblem({ acceptedBy: "Marie", acceptedAt: "2026-12-20", evidenceNote: "" }, null), { field: "evidenceNote", code: "evidence_required" });
  assert.deepEqual(Q.acceptProblem({ acceptedBy: "", acceptedAt: "2026-12-20", evidenceNote: "ok" }, null), { field: "acceptedBy", code: "required" });
  assert.equal(Q.acceptProblem({ acceptedBy: "Marie", acceptedAt: "2026-12-20", evidenceNote: "" }, { name: "po.pdf" }), null);

  const sentQuote = { ...QUOTE, cStatus: "sent", revision: { ...QUOTE.revision, cStatus: "sent", dSent: "2026-12-20" }, revisions: [{ iRevision: 1, cStatus: "sent", dSent: "2026-12-20", hasPdf: true }] };
  const v = await openEditor(REP, (url) => {
    if (url.endsWith("api/v1/quotes/7/attachments")) return { status: 201, data: { id: 55, cFilename: "po.pdf" } };
    if (url.endsWith("/accept")) return { status: 200, data: {} };
    return null;
  }, sentQuote);
  assert.match(el("#view").innerHTML, /id="qtAccept"/);
  assert.match(el("#view").innerHTML, /data-pdf="1"/); // the stored PDF of R1
  // no file, no note: refused in the dialog, nothing sent
  sent.length = 0;
  let done = v.accept();
  await tick();
  el("#crmd_acceptedBy").value = "Marie Tremblay";
  el("#crmd_acceptedAt").value = "2026-12-21";
  el("#crmd_evidenceFile").files = [];
  el("#crmd_evidenceNote").value = "";
  await el("form").on.submit({ preventDefault() {} });
  assert.equal(callsTo(/\/accept$/).length, 0);
  assert.equal(el("#crmd_evidenceNote_e").textContent, I.en["err.evidence_required"]);
  // with a note
  el("#crmd_evidenceNote").value = "Accord verbal au téléphone";
  await el("form").on.submit({ preventDefault() {} });
  await done;
  let call = callsTo(/api\/v1\/quotes\/7\/accept$/, "POST")[0];
  assert.deepEqual(call.body, { revision: 1, acceptedBy: "Marie Tremblay", acceptedAt: "2026-12-21", evidenceNote: "Accord verbal au téléphone" });
  assert.ok(call.headers["Idempotency-Key"]);
  // with a file: uploaded through the attachments API, then its id sent
  sent.length = 0;
  done = v.accept();
  await tick();
  el("#crmd_acceptedBy").value = "Marie Tremblay";
  el("#crmd_acceptedAt").value = "2026-12-21";
  el("#crmd_evidenceFile").files = [new File(["%PDF"], "po.pdf", { type: "application/pdf" })];
  el("#crmd_evidenceNote").value = "";
  await el("form").on.submit({ preventDefault() {} });
  await done;
  const up = callsTo(/api\/v1\/quotes\/7\/attachments$/, "POST")[0];
  assert.ok(up.body instanceof FormData);
  call = callsTo(/api\/v1\/quotes\/7\/accept$/, "POST")[0];
  assert.deepEqual(call.body, { revision: 1, acceptedBy: "Marie Tremblay", acceptedAt: "2026-12-21", evidenceAttachmentId: 55 });
});

// ------------------------------------------------------------------ states, revisions, events
test("what each status allows (decision 0041 §4.2)", () => {
  S.setUser(MANAGER);
  const at = (s, extra = {}) => Q.actionsOf({ id: 7, cStatus: s, revisions: [{ iRevision: 1 }], revision: {}, approval: { required: false }, ...extra });
  assert.equal(at("draft").edit, true);
  assert.equal(at("draft").send, true);
  assert.equal(at("draft", { approval: { required: true } }).send, false);
  assert.equal(at("draft", { approval: { required: true } }).submit, true);
  assert.equal(at("approved").edit, true);
  assert.equal(at("approved").send, true);
  assert.equal(at("sent").edit, false);
  assert.equal(at("sent").accept, true);
  assert.equal(at("sent").revise, true);
  assert.equal(at("accepted").revise, false);
  assert.equal(at("accepted").edit, false);
  assert.equal(at("draft").delete, true);
  assert.equal(at("draft", { revisions: [{ iRevision: 1, dSent: "2026-12-01" }] }).delete, false);
});

test("the revision bar, the events and the line moves", () => {
  const m = Q.modelOf({ ...QUOTE, iCurrentRevision: 2, revisions: [{ iRevision: 1, cStatus: "superseded", hasPdf: true, dSent: "2026-12-01", dTotal: "1241.73" }, { iRevision: 2, cStatus: "draft", hasPdf: false }] });
  const bar = Q.revisionsBarHtml(m);
  assert.match(bar, /<b>R1<\/b> <span class="badge qt-superseded">Superseded/);
  assert.match(bar, /data-pdf="1"/);
  assert.doesNotMatch(bar, /data-pdf="2"/);
  assert.match(bar, /aria-current="true"><b>R2/);
  const ev = Q.eventsHtml([
    { cKind: "sent", cActor: "m", recipients: [{ email: "a@b.c" }], dAt: "2026-12-02T09:00:00Z", iRevision: 1, detail: { pdfSha256: "ab" } },
    { cKind: "viewed", dAt: "2026-12-03T09:00:00Z", detail: {} },
    { cKind: "declined", dAt: "2026-12-04T09:00:00Z", detail: { reason: "Too dear" } },
  ]);
  assert.ok(ev.indexOf("Viewed") < ev.indexOf("Sent"), "newest first");
  assert.match(ev, /To: a@b\.c/);
  assert.match(ev, /Too dear/);
  assert.doesNotMatch(ev, /object Object|pdfSha256/);
  assert.deepEqual(Q.moveLine(["a", "b", "c"], 0, 2), ["b", "c", "a"]);
  assert.deepEqual(Q.moveLine(["a", "b"], 0, 5), ["a", "b"]);
  assert.deepEqual(Q.fieldPath("lines[3].dPrice"), { line: 3, f: "dPrice" });
  assert.deepEqual(Q.fieldPath("cCustomer"), { line: null, f: "cCustomer" });
});

test("the list: filters in the query, a row per quote, the saved views of screen sales.quotes", async () => {
  S.setUser(REP);
  S.nextNav();
  Object.assign(Q.listFilters, { status: "sent", customer: "C1", salesperson: "", q: "", sort: "-dCreated", page: 1, size: 25 });
  assert.equal(Q.listQuery(), "status=sent&customer=C1&sort=-dCreated&page=1&size=25");
  answer = (url) => {
    if (url.includes("saved-views")) return { status: 200, data: { items: [] } };
    if (url.includes("api/v1/quotes?")) return { status: 200, data: { items: [{ id: 7, cQuoteNo: "Q-00007", iCurrentRevision: 2, cCustomer: "C1", cCustomerName: "Usinage <Tremblay>", cStatus: "sent", dTotal: "1241.73", cCurrency: "CAD" }], total: 1 } };
    return { status: 200, data: [] };
  };
  const v = Q.quotesListView();
  await v.load();
  v.render();
  const html = el("#view").innerHTML;
  assert.match(html, /href="#\/sales\/quotes\/7">Q-00007-R2</);
  assert.match(html, /Usinage &lt;Tremblay&gt;/);
  assert.match(html, /\$1,241\.73/);
  assert.match(html, /badge qt-sent/);
  assert.deepEqual(Q.viewBody({ name: " Mine ", isDefault: true }), { screen: "sales.quotes", name: "Mine", isDefault: true, filters: { mode: "list", status: "sent", customer: "C1" }, sort: "-dCreated", columns: [] });
});

// ------------------------------------------------------------------ texts and help
test("i18n-quotes.js has the same keys in both languages, and every key the screens use", () => {
  assert.deepEqual(Object.keys(I.fr).filter((k) => k.startsWith("qt.")).sort(), Object.keys(I.en).filter((k) => k.startsWith("qt.")).sort());
  const src = ["screens/quotes.js", "screens/quote-editor.js"].map((f) => readFileSync(join(STATIC, "js", f), "utf-8")).join("\n");
  const used = [...src.matchAll(/t\("(qt\.[A-Za-z0-9_.-]+[A-Za-z0-9_])"/g)].map((m) => m[1]);
  const dyn = [
    ...Q.STATUSES.map((s) => "qt.status." + s), ...Q.LINE_TYPES.map((x) => "qt.type." + x), ...Q.SORTS.map((s) => "qt.sort." + s),
    ...["cLineType", "cProduct", "cDescription", "dQty", "cUOM", "dPrice", "dDiscountPct", "cTaxGroup", "dNetPrice", "dAmount"].map((f) => "qt.l." + f),
    ...["submit", "approve", "reject", "send", "accept", "decline", "revise"].map((a) => "qt.done." + a), "qt.lang.fr", "qt.lang.en",
    ...Q.TEMPLATES.map((c) => "qt.send.tpl." + c), ...["manual", "link", "portal"].map((x) => "qt.out.method." + x),
    ...["not_required", "pending", "approved", "rejected"].map((x) => "qt.appr." + x),
    ...["no_recipient", "bad_email", "evidence_required", "approval_required"].map((c) => "err." + c),
  ];
  const missing = [...new Set([...used, ...dyn])].filter((k) => !I.en[k] || !I.fr[k]);
  assert.deepEqual(missing, []);
});

test("every input of the quote screens is documented in help/en|fr/sales.quotes.md", () => {
  const codesOf = (lang) => new Set([...readFileSync(join(ROOT, "help", lang, "sales.quotes.md"), "utf-8").matchAll(/\{#([^}\s]+)\}\s*$/gm)].map((m) => m[1]));
  const en = codesOf("en"), fr = codesOf("fr");
  assert.deepEqual([...en].sort(), [...fr].sort());
  const src = ["screens/quotes.js", "screens/quote-editor.js"].map((f) => readFileSync(join(STATIC, "js", f), "utf-8")).join("\n");
  const helpF = [...src.matchAll(/data-help-f="([A-Za-z.]+)"/g)].map((m) => `sales.quotes.${m[1]}`);
  const header = [...src.matchAll(/inputAttrs\("(\w+)"\)/g)].map((m) => `sales.quotes.${m[1]}`);
  const cols = ["cLineType", "cProduct", "cDescription", "dQty", "cUOM", "dPrice", "dDiscountPct", "cTaxGroup", "dNetPrice", "dAmount"].map((f) => `sales.quotes.lines.${f}`);
  const missing = [...new Set([...helpF, ...header, ...cols])].filter((c) => !en.has(c));
  assert.deepEqual(missing, []);
});

test("layout: the Save bar is the last block of the editor, after every card", async () => {
  await openEditor(REP);
  const html = el("#view").innerHTML;
  const bar = html.lastIndexOf('<div class="form-bar">');
  assert.ok(bar > html.lastIndexOf('<div class="card'), "no card after the Save bar");
  assert.ok(html.indexOf('id="qtSave"') > bar);
  assert.equal((html.match(/class="form-bar"/g) || []).length, 1);
  // the form fields sit on the 4-column grid: spans 1, 2 or 4 only
  for (const m of html.matchAll(/class="field ([^"]*)"/g)) assert.match(m[1].trim() || "span-1", /^(span-1|span-2|span-4)?\s*(invalid)?$/);
});

// ------------------------------------------------------------------ wave 8 (UI report B)
const coreQ = await load("core.js");
const ST = await load("stamp.js");
const inLang = async (l, fn) => { const was = coreQ.lang; coreQ.setLangValue(l); try { return await fn(); } finally { coreQ.setLangValue(was); } };

test("B-08: the taxes are named and their rates written in the UI's language", async () => {
  const m = Q.modelOf({ ...QUOTE, revision: { ...QUOTE.revision, taxes: [{ cTaxCode: "TPS", cLabelFR: "TPS", cLabelEN: "GST", dRate: "5", dTax: "54.00" }, { cTaxCode: "TVQ", dRate: "9.975", dTax: "107.73" }] } });
  const en = Q.totalsHtml(m);
  assert.match(en, /GST 5 %<\/td>/);
  assert.match(en, /QST 9\.975 %<\/td>/, "no label from the server: the short name of its code");
  assert.doesNotMatch(en, /TPS|TVQ/);
  await inLang("fr", () => {
    const fr = Q.totalsHtml(m);
    assert.match(fr, /TPS 5\u00a0%<\/td>/);
    assert.match(fr, /TVQ 9,975\u00a0%<\/td>/);
    assert.doesNotMatch(fr, /GST|QST/);
  });
  assert.equal(Q.taxName({ code: "ECO", label: "Eco fee" }), "Eco fee");
  assert.equal(Q.rateText("abc"), "abc");
});

test("B-06: one formatter for every date-time, in the company's wall clock whatever the offset", async () => {
  const at = "2026-12-23T06:18:00-05:00";
  const en = ST.fmtStamp(at);
  assert.match(en, /2026-12-23/);
  assert.match(en, /6:18/);
  assert.equal(ST.fmtStamp("2026-12-23T06:18:00+09:00"), en, "never moved to another zone");
  assert.equal(ST.fmtStamp(""), "—");
  assert.equal(ST.fmtStamp("not a date"), "not a date");
  assert.equal(ST.fmtStamp("2026-12-23"), "2026-12-23");
  await inLang("fr", () => assert.match(ST.fmtStamp(at), /06\sh\s18/));
  // the quote's events and the approval show it the same way
  assert.ok(Q.eventsHtml([{ cKind: "sent", dAt: at, cActor: "x" }]).includes(en));
  assert.ok(Q.approvalHtml({ revision: { cApprovalStatus: "approved", cApprovedBy: "boss", dApproved: at } }).includes(en));
});

test("B-12: the list filter and the header write the colon of the UI's language", async () => {
  assert.equal(Q.colon(), ":");
  await inLang("fr", () => assert.equal(Q.colon(), "\u00a0:"));
  await openEditor(REP);
  assert.match(el("#view").innerHTML, /Salesperson: <b>mbenali<\/b>/);
});

test("B-15: an empty line is left out at the save instead of refusing the quote", async () => {
  assert.equal(Q.isBlankLine(Q.newLine()), true);
  assert.equal(Q.isBlankLine(Q.newLine("section")), true);
  assert.equal(Q.isBlankLine({ ...Q.newLine(), cProduct: "P1" }), false);
  assert.equal(Q.isBlankLine({ ...Q.newLine(), dQty: "3" }), false, "a quantity typed: kept, the server says what is missing");
  assert.equal(Q.isBlankLine({ ...Q.newLine("note"), cDescription: "Fragile" }), false);
  const v = await openEditor(REP, (url, method) => (method === "PUT" ? { status: 200, data: { ...QUOTE, iVersion: 4 } } : null));
  v.state().m.lines.unshift(Q.newLine());
  v.state().m.lines.push(Q.newLine());
  sent.length = 0;
  await v.save();
  const put = callsTo(/api\/v1\/quotes\/7$/, "PUT")[0];
  assert.equal(put.body.lines.length, 1);
  assert.equal(put.body.lines[0].cProduct, "P100");
});

test("B-11: the payment terms of the select: the company's first, each code once, the quote's own code selected", () => {
  const rows = Q.termRows([{ code: "N30", label: "Net 30 days" }, { code: "DUE", label: "Due on receipt" }, { code: "n30", label: "net 30 jours" }, { code: "X9", label: "Special" }], "n30");
  assert.deepEqual(rows.map((r) => [r.code, r.label]), [["n30", "Net 30 days"], ["DUE", "Due on receipt"], ["X9", "Special"]]);
});

test("B-14: Revise and Delete ask in the app's dialog, never the browser's confirm()", async () => {
  const native = globalThis.confirm, nativeW = window.confirm;
  globalThis.confirm = window.confirm = () => { throw new Error("native confirm"); };
  try {
    const v = await openEditor(REP, null, { ...QUOTE, cStatus: "sent", revision: { ...QUOTE.revision, cStatus: "sent" } });
    sent.length = 0;
    const running = v.action("revise");
    await tick();
    assert.equal(callsTo(/revise$/, "POST").length, 0, "nothing sent before the answer");
    await el("form").on.submit({ preventDefault() {} });
    await running;
    assert.equal(callsTo(/revise$/, "POST").length, 1);
  } finally {
    globalThis.confirm = native; window.confirm = nativeW;
  }
});
