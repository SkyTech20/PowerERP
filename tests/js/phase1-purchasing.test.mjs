// Purchasing integrity, phase 1 (docs/decisions/0047), on the screens: the PO's currency and its remainder, a reception
// filled from its PO, the amount of an invoice line, the currency warning, and the texts in EN and FR.
// Run from the PowerERP folder: node --test tests/js/phase1-purchasing.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {} };
for (const f of ["i18n.js", "i18n-production.js"]) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => null, setItem() {} };
const I18N = globalThis.window.ERP_I18N;
const url = (...p) => pathToFileURL(join(STATIC, "js", ...p)).href;
const { invoiceLineAmount, invoiceTaxWarnings, matchText, recFill } = await import(url("resources", "erp.js"));
const { createdLabel, pickedTotal } = await import(url("screens", "replenishment.js"));
const { money } = await import(url("core.js"));
const { RES } = await import(url("registry.js"));

// The answers of the server, and the requests sent
async function withApi(answer, run) {
  const calls = [];
  const real = globalThis.fetch;
  globalThis.fetch = async (path, options = {}) => {
    calls.push({ path: String(path), method: options.method || "GET", body: options.body ? JSON.parse(options.body) : null });
    return answer ? { ok: true, status: 200, json: async () => answer } : { ok: false, status: 404, json: async () => ({ error: "not_found" }) };
  };
  try { return { res: await run(), calls }; } finally { globalThis.fetch = real; }
}

test("a line shows the amount of the invoice while its quantity and unit cost still give it", () => {
  // 100000 x 0.01234 = 1234.00; the form keeps 0.0123
  assert.equal(invoiceLineAmount({ dQuantite: "100000", dCoutUnitaire: "0.0123", dMontantCalc: "1234.00" }), 1234);
  assert.equal(invoiceLineAmount({ dQuantite: "100000", dCoutUnitaire: "0.0123", dMontant: "1234.00" }), 1234); // posted: no calculation
  assert.equal(invoiceLineAmount({ dQuantite: "2", dCoutUnitaire: "10", dMontantCalc: "1234.00" }), 20); // changed since
  assert.equal(invoiceLineAmount({ dQuantite: "2", dCoutUnitaire: "10" }), 20);
});

test("closing the remainder sends only its flag and the version", async () => {
  const action = (id) => RES.po.actions.find((a) => a.id === id);
  assert.equal(action("close").show({ lToReceive: true, lClosed: false }, false), true);
  assert.equal(action("close").show({ lToReceive: false, lClosed: false }, false), false); // all received
  assert.equal(action("close").show({ lToReceive: true }, true), false); // a new PO
  assert.equal(action("reopen").show({ lClosed: true }, false), true);
  const m = { cPO: "1", iVersion: 4, dFreight: "99", lines: [] };
  const { calls } = await withApi({}, () => action("close").run(m, { path: "purchase-orders/1" }));
  assert.deepEqual(calls[0].body, { lClosed: true, iVersion: 4 });
  assert.equal(calls[0].method, "PUT");
});

test("a reception takes the supplier, the currency and the lines of its PO", async () => {
  const po = { cSupplierCode: "PAPCEN", cSupplierName: "Papeterie", cDevise: "USD", lines: [{ cProductcode: "A", cProductDesc: "a", dQuantity: "10", dUnitCost: "8" }] };
  const { res } = await withApi(po, () => recFill("991001", { Devise: "CAD", lines: [] }));
  assert.deepEqual(res.values, { CodeFournisseur: "PAPCEN", Fournisseur: "Papeterie", Devise: "USD" });
  assert.deepEqual([res.lines[0].CodeArticle, res.lines[0].QuantiteRecue, res.lines[0].PrixUnitaire], ["A", "10", "8"]);
  // lines typed and the supplier are kept; a PO without a known currency changes nothing
  const kept = await withApi({ ...po, cDevise: "" }, () => recFill("991001", { CodeFournisseur: "X", lines: [{ CodeArticle: "Z" }] }));
  assert.deepEqual([kept.res.values, kept.res.lines], [{}, null]);
  assert.equal((await withApi(null, () => recFill("0", {}))).res, null); // unknown PO: the form as typed
});

test("an invoice in another currency than its receptions is told under the totals until it is posted", () => {
  const gap = { currencyGap: { cDevise: "CAD", cExpected: "USD" } };
  assert.equal(invoiceTaxWarnings(gap).length, 1);
  assert.match(invoiceTaxWarnings(gap)[0], /CAD.*USD/);
  assert.deepEqual(invoiceTaxWarnings({ ...gap, lPosted: true }), []);
  assert.deepEqual(invoiceTaxWarnings({ currencyGap: null }), []);
});

test("the match column is shown for an invoice of a reception without a PO", () => {
  const { show } = RES.invoices.lines.cols.find((c) => c.f === "match");
  assert.equal(show({ matchSummary: { iChecked: 1 } }), true);
  assert.equal(show({ matchSummary: null }), false);
});

test("the replenishment shows each currency, never added together", () => {
  const items = [
    { pick: true, dPurchaseQty: "10", dUnitCost: "4", cCurrency: "CAD" }, { pick: true, dPurchaseQty: "10", dUnitCost: "8", cCurrency: "USD" },
    { pick: true, dPurchaseQty: "1", dUnitCost: "2", cCurrency: "CAD" }, { pick: false, dPurchaseQty: "9", dUnitCost: "9", cCurrency: "EUR" },
  ];
  assert.equal(pickedTotal(items), `${money(42, "CAD")} + ${money(80, "USD")}`);
  assert.notEqual(money(80, "USD"), money(80, "CAD"));
  assert.equal(pickedTotal([]), money(0));
  assert.equal(createdLabel({ cPO: "9", cSupplierName: "S", dTotalAmount: "80", cDevise: "USD" }), `9 — S (${money(80, "USD")})`);
  const src = readFileSync(join(STATIC, "js", "screens", "replenishment.js"), "utf-8");
  assert.match(src, /money\(r\.dUnitCost, r\.cCurrency, 4\)/);
  assert.match(money("0.0123", "CAD", 4), /0\.0123/);
  assert.match(money("12.5", "CAD", 4), /12\.50$/);
  assert.match(src, /num\(r\.dUnitCost\), r\.cCurrency\)/);
});

test("the list of the POs shows and filters the remainder closed; the form says when the ERP closed it", () => {
  assert.ok(RES.po.columns.some((c) => c.f === "lClosed"));
  assert.ok(RES.po.filters.some((f) => f.f === "lClosed"));
  assert.notEqual(RES.po.badge({ lClosed: true, cClosedReason: "migration" }), RES.po.badge({ lClosed: true, cClosedReason: "user" }));
});

test("the warnings of the entry into the stock are shown on the reception", () => {
  const html = RES.receptions.panels[0].html({ lStockPosted: true, movements: [], warnings: [{ iLine: 1, cProduct: "P", code: "lot_expiry_kept", detail: "2027-03-31" }] });
  assert.match(html, /2027-03-31/);
  assert.doesNotMatch(html, /rec\.warn/);
  assert.doesNotMatch(RES.receptions.panels[0].html({ lStockPosted: true, movements: [] }), /class="alert"/);
});

test("a charge that is not checked is told on its line", () => {
  assert.equal(matchText({ ok: false, issues: [{ code: "not_checked" }] }), globalThis.window.ERP_I18N.en["inv.match.not_checked"]);
});

test("the new texts are in English and in French", () => {
  const keys = ["f.po.cDevise.help", "po.closed", "po.close", "po.close.confirm", "po.close.done", "po.reopen", "po.reopen.confirm",
    "po.reopen.done", "rec.warn.zero_price", "rec.warn.po_currency", "inv.currencyGap", "err.currency_mismatch", "err.po_in_use.cDevise", "err.negative", "po.closed.auto", "f.lClosed", "inv.match.not_checked", "rec.warn.lot_expiry_kept", "rec.warn.lot_expiry_earlier"];
  for (const lang of ["en", "fr"]) for (const k of keys) assert.ok(I18N[lang][k], `${lang}: ${k}`);
});
