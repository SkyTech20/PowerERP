// The screen definitions (static/js/resources): checks that need no browser.
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");

// The translations, loaded as the page does (i18n.js first, then the module files)
globalThis.window = { addEventListener() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => null, setItem() {} };
const I18N = globalThis.window.ERP_I18N;

for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js"]) await import(pathToFileURL(join(STATIC, "js", "resources", f)).href);
const { RES } = await import(pathToFileURL(join(STATIC, "js", "registry.js")).href);

const fieldsOf = (R) => (R.sections || []).flatMap((s) => s.fields);
const gridsOf = (R) => [...(R.lines ? [{ key: "lines", ...R.lines }] : []), ...(R.grids || [])];
const defaultsOf = (R) => (typeof R.defaults === "function" ? R.defaults() : { ...(R.defaults || {}) });

test("a new line proposes no code that may not exist", () => {
  // e.g. the downtime reason "PM" of a new planned stop: refused on save once the demo data is cleared
  for (const [key, R] of Object.entries(RES)) {
    for (const G of gridsOf(R)) {
      if (!G.newLine) continue;
      const model = defaultsOf(R);
      model[G.key] = model[G.key] || [];
      const line = G.newLine(model);
      for (const c of G.cols.filter((x) => x.lookup)) {
        const v = line[c.f] == null ? "" : String(line[c.f]);
        assert.ok(v === "" || v === "*", `${key}.${G.key}.${c.f} = ${v}`);
      }
    }
  }
});

test("codes listed from the values already typed can be typed freely", () => {
  // the payment terms and buyers are the values used on other suppliers: an empty database has none to pick
  const typed = ["terms", "buyers"];
  for (const [key, R] of Object.entries(RES)) {
    for (const fd of fieldsOf(R).filter((x) => typed.includes(x.lookup))) assert.ok(fd.free, `${key}.${fd.f}`);
  }
});

test("every label, title and help of the forms has an English and a French text", () => {
  const missing = new Set();
  const need = (k) => { if (k && k.includes(".")) ["en", "fr"].forEach((l) => { if (!(k in I18N[l])) missing.add(`${l}: ${k}`); }); };
  for (const R of Object.values(RES)) {
    [R.title, R.sub, R.one, R.newTitle].forEach(need);
    (R.sections || []).forEach((s) => { need(s.t); need(s.help); s.fields.forEach((fd) => { need(fd.l); need(fd.help); if (fd.options && !fd.raw) fd.options.forEach(([, l]) => need(l)); }); });
    gridsOf(R).forEach((G) => { need(G.title); need(G.help); G.cols.forEach((c) => { need(c.l); if (c.options && !c.rawOpt) c.options.forEach(([, l]) => need(l)); }); });
    (R.columns || []).forEach((c) => need(c.l));
    (R.filters || []).forEach((f) => { need(f.l); (f.options || []).forEach(([, l]) => need(l)); });
    (R.formTabs || []).forEach(([, l]) => need(l));
    (R.actions || []).forEach((a) => { need(a.l); need(a.confirm); need(a.done); });
  }
  assert.deepEqual([...missing].sort(), []);
});

// The steps of a recipe: a panel with the fields of the kind of the selected step (instead of a grid of 23 columns)
const { stepSections, STEP_KINDS, STEP_DATA_TYPES } = await import(pathToFileURL(join(STATIC, "js", "resources", "production.js")).href);
const recipe = { operations: [{ iOpSeq: 10, cOperation: "MIX" }, { iOpSeq: 20, cOperation: "BAKE" }], materials: [{ iSeq: 10, cComponent: "FLOUR", dQtyPer: "0.5", cUOM: "KG", iOpSeq: 10 }, { iSeq: 20, cComponent: "SALT", dQtyPer: "0.01", cUOM: "KG", iOpSeq: 20 }] };
const step = (over) => ({ iOpSeq: 10, iStep: 10, cKind: "instruction", cDataType: "number", cFrequency: "once", lCritical: false, ...over });
const shown = (s) => stepSections(s, recipe).flatMap((x) => x.fields).map((f) => f.f);

test("each step kind shows only the fields it uses", () => {
  const common = ["iOpSeq", "iStep", "cKind", "cTitleFR", "cTitleEN", "cInstructionFR", "cInstructionEN", "cAttachmentUrl", "cFrequency", "cCondition"];
  const own = (s) => shown(s).filter((f) => !common.includes(f));
  assert.deepEqual(own(step({ cKind: "instruction" })), ["lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "output" })), ["lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "material_add" })), ["iMaterialSeq", "lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "timer" })), ["dDurationMin", "lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "signature" })), ["cRequiredRole"]); // the second signature is the step itself
  assert.deepEqual(own(step({ cKind: "check" })), ["cParam", "lRequired", "lCritical", "lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "measure" })), ["cParam", "cDataType", "lRequired", "cUOM", "dMin", "dTarget", "dMax", "lCritical", "lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "parameter", cDataType: "list" })), ["cParam", "cDataType", "lRequired", "cOptions", "lCritical", "lSecondSignature"]);
  assert.deepEqual(own(step({ cKind: "measure", cDataType: "text", lCritical: true })), ["cParam", "cDataType", "lRequired", "lCritical", "cOnFail", "lSecondSignature"]);
  assert.ok(shown(step({ cFrequency: "every_n_units" })).includes("dFrequencyValue"));
  assert.ok(!shown(step({ cFrequency: "per_lot" })).includes("dFrequencyValue"));
});

test("every field of a step is shown for some kind", () => {
  const all = new Set();
  for (const cKind of STEP_KINDS) {
    for (const cDataType of STEP_DATA_TYPES) {
      for (const cFrequency of ["once", "every_n_min"]) shown(step({ cKind, cDataType, cFrequency, lCritical: true })).forEach((f) => all.add(f));
    }
  }
  const fields = ["iOpSeq", "iStep", "cKind", "cTitleFR", "cTitleEN", "cInstructionFR", "cInstructionEN", "cAttachmentUrl", "dDurationMin", "cParam", "cDataType", "cUOM",
    "dTarget", "dMin", "dMax", "cOptions", "lRequired", "lCritical", "cOnFail", "cFrequency", "dFrequencyValue", "iMaterialSeq", "cRequiredRole", "lSecondSignature", "cCondition"];
  assert.deepEqual(fields.filter((f) => !all.has(f)), []);
});

test("an added material lists the materials of the operation of the step", () => {
  const mat = (s) => stepSections(s, recipe).flatMap((x) => x.fields).find((f) => f.f === "iMaterialSeq").options.map(([v]) => v);
  assert.deepEqual(mat(step({ cKind: "material_add", iOpSeq: 10 })), ["0", "10"]);
  assert.deepEqual(mat(step({ cKind: "material_add", iOpSeq: 20 })), ["0", "20"]);
});

test("a step refused on save opens on its field", () => {
  const { detail } = RES.recipes.grids.find((G) => G.key === "steps");
  const rows = [step({ iOpSeq: 20, iStep: 10 }), step({ iOpSeq: 10, iStep: 20 })];
  assert.deepEqual(detail.errorAt("op 10 step 20: cParam", rows, "required"), { i: 1, f: "cParam" });
  assert.deepEqual(detail.errorAt("op 20 step 10", rows, "max_below_min"), { i: 0, f: "dMax" });
  assert.deepEqual(detail.errorAt("op 10 step 20: TEMP", rows, "invalid_condition"), { i: 1, f: "cCondition" });
  assert.deepEqual(detail.errorAt("op 10 step 20: material 30", rows, "unknown_ref"), { i: 1, f: "iMaterialSeq" });
  assert.deepEqual(detail.errorAt("op 10 step 20: TEMP", rows, "duplicate"), { i: 1, f: "cParam" });
  assert.equal(detail.errorAt("something else", rows, "required"), null);
  assert.deepEqual(detail.order(rows), [1, 0]);
});

test("the labels and helps of the step panel have an English and a French text", () => {
  const missing = new Set();
  for (const cKind of STEP_KINDS) {
    for (const cFrequency of ["once", "every_n_units", "every_n_min"]) {
      for (const s of stepSections(step({ cKind, cFrequency, cDataType: "list", lCritical: true }), recipe)) {
        const keys = [s.t, s.help, ...s.fields.flatMap((f) => [f.l, f.help, ...(f.options && !f.raw ? f.options.map(([, l]) => l) : [])])];
        keys.filter(Boolean).forEach((k) => ["en", "fr"].forEach((l) => { if (!(k in I18N[l])) missing.add(`${l}: ${k}`); }));
      }
    }
  }
  assert.deepEqual([...missing].sort(), []);
});

test("every screen opens from a menu entry (its permissions are the entry's)", async () => {
  const { menuItemOf } = await import(pathToFileURL(join(STATIC, "js", "menu.js")).href);
  for (const [key, R] of Object.entries(RES)) {
    const item = menuItemOf(R);
    assert.ok(item, `${key}: no menu entry for ${R.menu || R.route}`);
  }
  assert.equal(menuItemOf(RES.taxgroups).k, "admin.taxes");
  assert.equal(menuItemOf(RES.locations).k, "inv.warehouses");
  assert.equal(menuItemOf(RES.calexceptions).k, "prod.calendars");
  assert.equal(menuItemOf(RES.users).admin, true);
});

test("a production order: another product takes its own recipe and warehouse; every status has its texts", async () => {
  const P = await import(pathToFileURL(join(STATIC, "js", "resources", "production.js")).href);
  const m = { cProduct: "B", cRevision: "A", cWarehouse: "W1", dQty: "5" };
  assert.deepEqual(P.prepareOrderRecalc({ ...m }, "dQty"), m);
  assert.deepEqual(P.prepareOrderRecalc({ ...m }, "cProduct"), { ...m, cRevision: "", cWarehouse: "" });
  const keys = [...P.ORDER_STATUS.map((s) => "prod.ord.status." + s), ...["created", "release", "unrelease", "cancel", "start", "complete", "reopen", "close"].map((a) => "prod.ord.a." + a),
    ...["issue", "backflush", "return"].map((k) => "prod.fl.k." + k)];
  for (const l of ["en", "fr"]) assert.deepEqual(keys.filter((k) => !I18N[l][k]), [], l);
  assert.equal(RES.prodorders.locked({ cStatus: "draft" }, false), false);
  assert.equal(RES.prodorders.locked({ cStatus: "released" }, false), true);
});

test("Stock on hand: a line opens its stock card, which names each movement and links its document", async () => {
  const { stockCardLink } = await import(pathToFileURL(join(STATIC, "js", "resources", "inventory.js")).href);
  const { docOf, moveKind } = await import(pathToFileURL(join(STATIC, "js", "screens", "stockcard.js")).href);
  assert.equal(RES.stock.rowHref({ cProduct: "MAPLE SYRUP", cWarehouse: "PLANT", cLocation: "FG-06", cLot: "MO8", cSerial: "" }),
    "/inv/stock/card/MAPLE%20SYRUP/PLANT/FG-06/MO8/-");
  assert.equal(RES.stock.rowHref, stockCardLink);
  const { setUser } = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
  setUser({ permissions: ["inv.items:view", "inv.stock:view"] });
  assert.match(RES.stock.columns[0].fmt("P1", { cProduct: "P1" }), /href="#\/inv\/items\/P1"/); // the product: its own link
  setUser({ permissions: ["inv.stock:view"] });
  assert.equal(RES.stock.columns[0].fmt("P1", { cProduct: "P1" }), "P1"); // a role that may not open products: no link
  setUser(null);
  const m = (o) => ({ cType: "OUT", cDocType: "MAN", cDocNo: "", iDocId: "", dQtyIn: "", dQtyOut: "1", ...o });
  assert.equal(moveKind(m({ cType: "IN", cDocType: "REC" })), I18N.en["stc.k.reception"]);
  assert.equal(moveKind(m({ cDocType: "PROD" })), I18N.en["stc.k.used"]);
  assert.equal(moveKind(m({ cType: "ADJ", cDocType: "SO" })), I18N.en["stc.k.credit"]);
  assert.equal(moveKind(m({ cType: "TRF", dQtyIn: "2", cFrom: "PLANT / A" })), "Transfer from PLANT / A");
  assert.equal(docOf(m({ cDocType: "SO", cDocNo: "9", iDocId: 10 })).path, "/sales/invoices/10");
  assert.equal(docOf(m({ cDocType: "SO", cDocNo: "9" })).path, ""); // no invoice found: no link
  assert.equal(docOf(m({ cDocType: "PROD", cDocNo: "7" })).path, "/prod/orders/7");
  assert.equal(docOf(m({ cDocType: "REC", cDocNo: "900102" })).path, "/receptions/900102");
  assert.equal(docOf(m({ cDocType: "CNT", cDocNo: "3" })).path, "/inv/counts/3");
  assert.equal(docOf(m({})).label, "");
});

test("the locations are a tab inside their warehouse; Generate locations counts its ranges", async () => {
  const { rangeCount, locationLink, warehouseLocationsPanel } = await import(pathToFileURL(join(STATIC, "js", "screens", "whlocations.js")).href);
  const { tabsHtml } = await import(pathToFileURL(join(STATIC, "js", "views.js")).href);
  assert.equal(RES.warehouses.panel, warehouseLocationsPanel);
  assert.deepEqual(RES.warehouses.formTabs.map(([k]) => k), ["general", "locations"]);
  assert.equal(warehouseLocationsPanel.tab, "locations");
  assert.equal(tabsHtml(RES.warehouses), ""); // the Locations tab of the list is gone: no tab bar with one tab
  assert.equal(RES.locations.parent({ cWarehouse: "MP 1" }), "/inv/warehouses/MP%201");
  assert.equal(RES.locations.parentTab, "locations");
  assert.equal(locationLink({ cWarehouse: "MP", cCode: "R-A-01-1" }), "/inv/locations/MP/R-A-01-1");
  assert.equal(rangeCount("A", "C"), 3);
  assert.equal(rangeCount("01", "12"), 12);
  assert.equal(rangeCount("1", ""), 1);
  assert.equal(rangeCount("", ""), 1);
  assert.equal(rangeCount("C", "A"), 0);
  assert.equal(rangeCount("A", "5"), 0);
  for (const k of ["wh.ftab.general", "wh.gen.title", "wh.gen.help", "wh.loc.none", "wh.loc.find", "err.bad_range", "err.too_many_locations"]) {
    assert.ok(I18N.en[k] && I18N.fr[k], k);
  }
});

// Decision 0023: the TPS / TVQ of a PO and of a reception are the server's (POST .../calc), never the browser's
test("PO and reception: taxes read only, asked to the server when what they depend on changes", () => {
  for (const [key, sup, date, freight, taxes, cols] of [
    ["po", "cSupplierCode", "dCreationDate", "dFreight", ["dGST", "dPST"], ["cProductcode", "dQuantity", "dUnitCost"]],
    ["receptions", "CodeFournisseur", "DateReception", "Transport", ["TPS", "TVQ"], ["CodeArticle", "QuantiteRecue", "PrixUnitaire"]],
  ]) {
    const R = RES[key];
    assert.equal(R.tax, undefined, key);
    assert.equal(typeof R.recalc, "function", key);
    assert.deepEqual(R.totals.readonly, taxes, key);
    assert.deepEqual(R.totals.recalc, [freight], key);
    assert.equal(R.totals.note, "common.taxAuto", key);
    assert.equal(R.lines.recalcOnRemove, true, key);
    assert.equal(R.totals.warnings, "taxWarnings", key);
    assert.equal(R.recalcOnOpen, true, key);
    const fields = R.sections.flatMap((s) => s.fields);
    for (const f of [sup, date]) assert.equal(fields.find((fd) => fd.f === f).recalc, true, key + " " + f);
    for (const f of cols) assert.equal(R.lines.cols.find((c) => c.f === f).recalc, true, key + " " + f);
  }
  assert.ok(I18N.en["common.taxWarnings"].includes("{list}") && I18N.fr["common.taxWarnings"].includes("{list}"));
  assert.ok(I18N.en["common.taxAuto"].includes("purchase tax group") && I18N.fr["common.taxAuto"].includes("groupe de taxes d'achat"));
});

// Decision 0024: the supplier invoice is filled from its PO / a reception, matched and taxed by the server
test("supplier invoice: filled from the PO or a reception, matched, taxes proposed and editable", async () => {
  const R = RES.invoices;
  const fields = R.sections.flatMap((s) => s.fields);
  const fd = (f) => fields.find((x) => x.f === f);
  assert.equal(typeof fd("cNoCommAch").onPick, "function");
  assert.equal(typeof fd("cFromReception").onPick, "function");
  assert.equal(fd("cFromReception").lookup, "billable_receptions");
  assert.deepEqual(fd("cFromReception").lookupParams({ cNoFourn: "PAPCEN", cNoCommAch: "990501", id: 7 }), { supplier: "PAPCEN", po: "990501", inv: 7 });
  for (const f of ["cNoFourn", "dDateFacture"]) assert.equal(fd(f).recalc, true, f);
  const col = (f) => R.lines.cols.find((c) => c.f === f);
  for (const f of ["cCodeProduit", "dQuantite", "dCoutUnitaire", "iNoReception"]) assert.equal(col(f).recalc, true, f);
  assert.equal(col("iNoReception").lookup, "billable_receptions");
  assert.equal(col("match").show({}), false); // no PO: no match column
  assert.equal(col("match").show({ cNoCommAch: "1" }), true);
  assert.equal(R.totals.readonly, undefined); // the taxes stay editable
  assert.deepEqual(R.totals.recalc, ["dTransport", "dTotalTPS", "dTotalTVP"]);
  assert.equal(typeof R.recalc, "function");
  // a Draft / Approved invoice is calculated when it opens; a Posted / Paid one shows what was saved (calc not asked)
  for (const [s, on] of [["Draft", true], ["Approved", true], ["Posted", false], ["Paid", false]]) assert.equal(R.recalcOnOpen({ cStatut: s }), on, s);
  assert.equal(R.locked, undefined); // Posted -> Paid stays possible from the form
  assert.deepEqual(R.lines.typed, ["cCodeProduit", "cDescription", "dCoutUnitaire", "iNoReception"]);
  // a new invoice line (quantity 1) is not "typed": a fill replaces it without asking
  const { hasTyped } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  assert.equal(hasTyped(R.defaults().lines, R.lines.typed), false);
  assert.equal(hasTyped([{ dQuantite: "1" }, { cDescription: " x " }], R.lines.typed), true);
  assert.equal(hasTyped([{ cGL: "  " }], ["cGL"]), false);
  assert.equal(hasTyped(undefined, R.lines.typed), false);
  // the receptions' "Not invoiced yet" is set by the invoices: read only
  for (const key of ["receptions", "po"]) assert.equal(RES[key].sections[0].fields.find((x) => x.f === "lUnbilled").readonly, true, key);
  for (const k of ["common.replaceLines", "f.inv.cFromReception", "f.inv.cFromReception.help", "f.inv.match", "f.rec.lUnbilled.help", "f.po.lUnbilled.help", "inv.nothingLeft",
    "inv.taxNote", "inv.taxDiff", "inv.match.qty", "inv.match.price", "inv.match.priceZero", "inv.match.not_on_po", "inv.match.rec_price",
    "inv.match.allOk", "inv.match.summary", "err.unknown_reception", "err.reception_supplier", "err.reception_po", "err.reception_invoiced",
    "err.match_failed", "sys.company.dMatchTolerancePct"]) {
    assert.ok(I18N.en[k] && I18N.fr[k], k);
  }
});

test("supplier invoice: the match and tax texts of the server's answer", async () => {
  const { matchText, matchSummaryText, invoiceTaxWarnings } = await import(pathToFileURL(join(STATIC, "js", "resources", "erp.js")).href);
  const { t } = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);
  assert.equal(matchText(null), "");
  assert.equal(matchText({ ok: true, issues: [] }), "✓");
  const text = matchText({ ok: false, issues: [{ code: "qty", dOpen: "3" }, { code: "price", dPct: "7.14" }, { code: "not_on_po" }] });
  assert.equal(text, [t("inv.match.qty", { d: "3" }), t("inv.match.price", { d: "+7.14" }), t("inv.match.not_on_po")].join(" · "));
  assert.ok(matchText({ ok: false, issues: [{ code: "price", dPct: "-3.00" }] }).includes("-3.00"));
  assert.equal(matchText({ ok: false, issues: [{ code: "price", dPct: "" }] }), t("inv.match.priceZero"));
  assert.equal(matchSummaryText({}), "");
  assert.equal(matchSummaryText({ matchSummary: { iChecked: 0, iOk: 0, iBlocking: 0, dTolerance: "2" } }), "");
  assert.equal(matchSummaryText({ matchSummary: { iChecked: 2, iOk: 2, iBlocking: 0, dTolerance: "2" } }), t("inv.match.allOk", { n: 2, tol: "2" }));
  assert.equal(matchSummaryText({ matchSummary: { iChecked: 3, iOk: 1, iBlocking: 2, dTolerance: "5" } }), t("inv.match.summary", { ok: 1, n: 3, b: 2, tol: "5" }));
  assert.deepEqual(invoiceTaxWarnings({}), []);
  const w = invoiceTaxWarnings({ cDevise: "CAD", taxDiff: [{ f: "dTotalTPS", dCalc: "15.00" }], taxWarnings: ["QC: QST 2026-11-30"] });
  assert.equal(w.length, 2);
  assert.ok(w[0].startsWith(t("f.dTotalTPS")) && w[0].includes("15"));
  assert.ok(w[1].includes("QC: QST 2026-11-30"));
});
