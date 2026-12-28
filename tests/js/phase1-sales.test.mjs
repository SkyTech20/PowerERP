// Phase 1, sales (decision 0050): another customer on a draft invoice / quote on the screens, the currency of the totals,
// the Idempotency-Key of a new quote. fetch is mocked, as in quotes.test.mjs.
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

const SALES = await load("resources/sales.js");
const { RES } = await load("registry.js");
const CC = await load("screens/customer-change.js");
const CHANGE = {
  cFrom: "C1", cTo: "US-1", cCurrencyFrom: "CAD", cCurrencyTo: "USD", kept: [],
  lines: [
    { iLine: 1, cProduct: "P100", cAction: "repriced", before: { dPrice: "100.00", dDiscountPct: "10" }, after: { dPrice: "70.00", dDiscountPct: "0" } },
    { iLine: 2, cProduct: "P200", cAction: "no_price", before: { dPrice: "20.00", dDiscountPct: "0" }, after: { dPrice: "", dDiscountPct: "" } },
  ],
};

test("invoice: the calculation says whose prices the lines carry, and keeps the notice of a change of customer", async () => {
  S.setUser(MANAGER);
  const calls = [];
  answer = (url, method, body) => {
    calls.push(body);
    return { status: 200, data: { cStatus: "draft", cCustomer: body.cCustomer, cCurrency: body.cCustomer === "US-1" ? "USD" : "CAD", lines: body.lines, ...(body.cPricedFor && body.cPricedFor !== body.cCustomer ? { customerChange: CHANGE } : {}) } };
  };
  const recalc = RES.salesinvoices.recalc;
  let m = { cCustomer: "C1", cTermCode: "n30", lines: [{ cProduct: "P100", dPrice: "100", cPriceSource: "customer_list" }, { cProduct: "P200", dPrice: "20" }] };
  m = await recalc(m, { path: null, field: "dPrice", line: m.lines[1] });
  assert.equal(calls[0].cPricedFor, "C1");
  assert.equal(calls[0].lines[1].cPriceSource, "manual"); // typed by hand
  m.cCustomer = "US-1"; // picked on the form
  m = await recalc(m, { path: null, field: "cCustomer", line: null });
  assert.equal(calls[1].cPricedFor, "C1");
  assert.equal(calls[1].cTermCode, "");
  assert.equal(m.cPricedFor, "US-1");
  const panel = RES.salesinvoices.panels[0];
  assert.equal(panel.onNew, true);
  assert.ok(panel.html(m).includes("data-customer-change"));
  m = await recalc(m, { path: null, field: "dDate", line: null }); // the notice stays, and is not sent
  assert.equal(calls[2].cPricedFor, "US-1");
  assert.ok(!("customerChange" in calls[2]) && m.customerChange);
  m.lines = m.lines.slice(0, 1); // other lines: its line numbers would be wrong
  m = await recalc(m, { path: null, field: "dDate", line: null });
  assert.equal(panel.html(m), "");
});

test("invoice: another term takes its own text; the terms are the company's", () => {
  const m = SALES.prepareRecalc({ cCustomer: "C1", cTermCode: "EOM", cTermDesc: "net 30" }, "cTermCode", null);
  assert.equal(m.cTermDesc, "");
  const term = RES.salesinvoices.sections[0].fields.find((f) => f.f === "cTermCode");
  assert.equal(term.lookup, "payment_terms");
  assert.equal(term.recalc, true);
});

test("invoice: the totals and the list are in the currency of the invoice", () => {
  const html = RES.salesinvoices.lines.foot({ cCurrency: "USD", dSubTotal: "95", dTotal: "95", lines: [], taxes: [{ cTaxCode: "TVH", dRate: "13", dTax: "1" }] });
  assert.equal((html.match(/US\$/g) || []).length, 4);
  assert.ok(!/(^|[^S])\$\d/.test(html));
  const col = RES.salesinvoices.columns.find((c) => c.f === "dTotal");
  assert.ok(col.fmt("95", { cCurrency: "USD" }).includes("US$95.00"));
  assert.equal(col.fmt("95", { cCurrency: "" }), "$95.00");
});

test("the notice names each line: priced again, without a price, kept; escaped, in both languages", () => {
  const html = CC.customerChangeHtml({ ...CHANGE, lines: [...CHANGE.lines, { iLine: 3, cProduct: "<b>", cAction: "kept", before: { dPrice: "5" }, after: { dPrice: "5" } }] });
  assert.ok(html.includes("P100") && html.includes("P200") && html.includes("&lt;b&gt;") && !html.includes("<b>:"));
  assert.ok(html.includes("CAD") && html.includes("USD"));
  assert.equal(CC.customerChangeHtml(undefined), "");
  for (const k of ["title", "titleCurrency", "line", "repriced", "kept", "noPrice", "toast"]) for (const l of ["en", "fr"]) assert.ok(I[l]["sales.cc." + k], `${l} ${k}`);
});

test("quote: a new customer replaces the prices the server did not keep; a price typed since stays", () => {
  const m = Q.modelOf(QUOTE);
  assert.equal(Q.calcPayload(m).cPricedFor, "C1");
  m.lines.push({ ...Q.newLine(), cProduct: "P200", dPrice: "20.00", dDiscountPct: "0", _typedPrice: true });
  assert.equal(Q.linesPayload(m.lines)[1].cPriceSource, "manual");
  const answerLines = [{ dPrice: "70.00", dDiscountPct: "0", dNetPrice: "70.00", dAmount: "840.00", cPriceSource: "customer_list" }, { dPrice: "", dDiscountPct: "", dNetPrice: "", dAmount: "" }];
  Q.applyCalc(m, { ...CALC, cCurrency: "USD", lines: answerLines, customerChange: CHANGE }, Q.snapshotLines(m.lines));
  assert.equal(m.cCurrency, "USD");
  assert.deepEqual(m.lines.map((l) => l.dPrice), ["70.00", ""]);
  assert.equal(m.lines[0].dDiscountPct, "0");
  const n = Q.modelOf(QUOTE);
  const sentLines = Q.snapshotLines(n.lines);
  n.lines[0].dPrice = "88"; // typed while the calculation was out
  Q.applyCalc(n, { ...CALC, cCurrency: "USD", lines: answerLines, customerChange: CHANGE }, sentLines);
  assert.equal(n.lines[0].dPrice, "88");
});

test("quote: a new one is sent with an Idempotency-Key, the same one when it is sent again", async () => {
  S.setUser(MANAGER);
  S.nextNav();
  let n = 0;
  answer = server((url, method) => (method === "POST" && url.endsWith("api/v1/quotes") ? (n++ ? { status: 201, data: { id: 9 } } : { status: 500, data: { error: "generic" } }) : null));
  const v = E.quoteEditorView(null, new URLSearchParams("customer=C1"));
  assert.equal(await v.load(), true);
  v.render();
  const save = () => el("#qtSave").on.click({ preventDefault() {} });
  await save();
  await tick(5);
  await save();
  await tick(5);
  const keys = callsTo(/api\/v1\/quotes$/, "POST").map((c) => c.headers["Idempotency-Key"]);
  assert.equal(keys.length, 2);
  assert.ok(keys[0] && keys[0] === keys[1]);
});

// A saved draft as the server answers it: cPricedFor is the customer of its prices
const SAVED = () => ({ iNo: 5, cType: "invoice", cStatus: "draft", cCustomer: "C1", cPricedFor: "C1", cCurrency: "CAD", cTermCode: "n15", cLang: "fr", lines: [{ cProduct: "P", dQty: "1", dPrice: "15.75", cPriceSource: "base" }] });
const calc = (m, field, line = null) => SALES.recalcInvoice(m, { path: "sales-invoices/5", field, line });

test("invoice: another change while the change of customer is out still says whose prices are shown", async () => {
  const bodies = [];
  answer = (url, method, body) => { bodies.push(body); return { status: 200, data: { ...body } }; };
  for (const m of [SAVED(), { ...SAVED(), cPricedFor: undefined }]) { // without it: nothing is guessed, the server uses the stored customer
    bodies.length = 0;
    const known = m.cPricedFor;
    m.cCustomer = "US-1";
    const first = calc(m, "cCustomer");
    m.dDate = "2026-12-02";
    await Promise.all([first, calc(m, "dDate")]);
    assert.deepEqual(bodies.map((b) => [b.cCustomer, b.cPricedFor]), [["US-1", known], ["US-1", known]]);
  }
});

test("invoice: a price typed for the old customer stays the old customer's while the change is out", async () => {
  const bodies = [];
  answer = (url, method, body) => { bodies.push(body); return { status: 200, data: { ...body } }; };
  const m = SAVED();
  Object.assign(m.lines[0], { dPrice: "12.34", cPriceSource: "manual" });
  m.cCustomer = "US-1";
  const first = calc(m, "cCustomer");
  m.dDate = "2026-12-02";
  await Promise.all([first, calc(m, "dDate")]);
  assert.deepEqual(bodies.map((b) => [b.cPricedFor, b.lines[0].dPrice, b.lines[0].cPriceSource]), [["C1", "12.34", "manual"], ["C1", "12.34", "manual"]]);
});

test("invoice: a change after a refused change of customer still says whose prices are shown, and what the header held", async () => {
  for (const m of [SAVED(), { ...SAVED(), cPricedFor: undefined }]) {
    const known = m.cPricedFor;
    m.cCustomer = "US-1";
    answer = () => ({ status: 500, data: { error: "generic" } });
    await assert.rejects(calc(m, "cCustomer"));
    let body;
    answer = (url, method, b) => { body = b; return { status: 200, data: { ...b, cTermCode: "n60", cLang: "en", customerChange: { ...CHANGE, header: [] } } }; };
    const res = await calc(m, "dDate");
    assert.equal(body.cPricedFor, known);
    assert.ok(!("headerBefore" in body));
    assert.deepEqual(res.customerChange.header.map((h) => [h.cField, h.before, h.after]), [["cLang", "fr", "en"], ["cTermCode", "n15", "n60"]]);
    assert.equal(res.cPricedFor, "US-1");
  }
});

test("the notice names the header fields and the discounts that were replaced", () => {
  const html = CC.customerChangeHtml({ ...CHANGE, header: [{ cField: "cTermCode", before: "n15", after: "n45" }, { cField: "cContactUid", before: "uid-1", after: "" }] });
  assert.ok(html.includes("Payment term n15 → n45") && !html.includes("uid-1"));
  assert.ok(/Discounts replaced[^<]*<\/b> line 1 P100 10(\.00)? % → 0 %/.test(html), html);
});

test("a draft says its unknown payment term, and the amounts kept back a credit note gives back", () => {
  const html = SALES.draftNoticesHtml({ cStatus: "draft", cType: "credit", cCurrency: "USD", cTermCode: "ODD", warnings: ["unknown_ref: cTermCode (ODD)"], keptBack: [1], lines: [{ cProduct: "P1", dAmount: "20.00" }] });
  assert.ok(html.includes("data-term-unknown") && html.includes("ODD") && html.includes("data-kept-back") && html.includes("US$20.00"));
  assert.equal(SALES.draftNoticesHtml({ cStatus: "draft", lines: [] }), "");
  assert.equal(SALES.draftNoticesHtml({ cStatus: "posted", keptBack: [1], lines: [] }), "");
  assert.equal(RES.salesinvoices.idempotentCreate, true);
});
