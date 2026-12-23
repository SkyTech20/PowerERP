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
const { icon } = await import(pathToFileURL(join(STATIC, "js", "icons.js")).href);
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&"); // an icon's svg inside a RegExp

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

test("a material line of a recipe has its warehouse after the issue method (decision 0028)", () => {
  const G = RES.recipes.grids.find((x) => x.key === "materials");
  const at = G.cols.findIndex((c) => c.f === "cWarehouse");
  assert.equal(G.cols[at - 1].f, "cIssueMethod");
  assert.deepEqual([G.cols[at].l, G.cols[at].lookup], ["f.inv.cWarehouse", "warehouses"]);
  assert.equal(G.newLine({ materials: [], operations: [] }).cWarehouse, ""); // empty: the component's default warehouse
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

test("every lookup of a screen is open to the view of that screen (LOOKUP_SCREENS of permissions.py)", async () => {
  // the server answers /api/lookups/<kind> only to the screens listed for that kind: a lookup a form reads but its
  // screen is not listed for would leave the select empty (lookupRows drops the 403)
  const { menuItemOf } = await import(pathToFileURL(join(STATIC, "js", "menu.js")).href);
  const py = readFileSync(join(STATIC, "..", "powererp", "core", "permissions.py"), "utf-8");
  const block = py.slice(py.indexOf("LOOKUP_SCREENS:"), py.indexOf("\n}\n", py.indexOf("LOOKUP_SCREENS:"))).replace(/#.*$/gm, "");
  const allowed = {};
  for (const [, kind, list] of block.matchAll(/"([a-z_0-9]+)":\s*\(([^)]*)\)/g)) allowed[kind] = [...list.matchAll(/"([\w.]+)"/g)].map((m) => m[1]);
  assert.ok(Object.keys(allowed).length > 30, "LOOKUP_SCREENS not found in permissions.py");
  const kindsOf = (o, found, depth = 0) => {
    if (!o || typeof o !== "object" || depth > 8) return found;
    if (Array.isArray(o)) { o.forEach((x) => kindsOf(x, found, depth + 1)); return found; }
    for (const [k, v] of Object.entries(o)) {
      if (k === "lookup" && typeof v === "string") found.add(v);
      else if (typeof v === "object") kindsOf(v, found, depth + 1);
    }
    return found;
  };
  // the hand-written parts of a resource (panel, panels, bind, html...): the lookups their code reads
  const CALL = /(?:lookups\/|lookupRows\(")([a-z_0-9]+)/g;
  const calledBy = (o, found, seen, depth = 0) => {
    if (o == null || depth > 8 || seen.has(o)) return found;
    if (typeof o === "function") {
      seen.add(o);
      for (const m of o.toString().matchAll(CALL)) found.add(m[1]);
      return found;
    }
    if (typeof o !== "object") return found;
    seen.add(o);
    for (const v of Object.values(o)) calledBy(v, found, seen, depth + 1);
    return found;
  };
  const missing = [];
  const reached = new Set();
  for (const [key, R] of Object.entries(RES)) {
    const item = menuItemOf(R);
    const called = calledBy(R, new Set(), new Set());
    called.forEach((k) => reached.add(k));
    if (!item || item.admin) continue; // an administrator reads every lookup
    for (const kind of new Set([...kindsOf(R, new Set()), ...called])) {
      if (!(allowed[kind] || []).includes(item.k)) missing.push(`${kind}: ${item.k} (${key})`);
    }
  }
  assert.deepEqual(missing.sort(), []);
  // a call written in resources/*.js that no resource reaches (a helper outside it) could not be checked above
  for (const f of readdirSync(join(STATIC, "js", "resources"))) {
    for (const m of readFileSync(join(STATIC, "js", "resources", f), "utf-8").matchAll(CALL)) {
      assert.ok(reached.has(m[1]), `${f}: lookups/${m[1]} is read outside the functions of a resource`);
    }
  }
  assert.ok(reached.has("sellable_products") && reached.has("locations"), "the panels' lookups were not found");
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

// The production order in tabs; the shop floor tab is a guide in steps (progress, values of the report)
test("a production order: its tabs, the tab it opens on, and every panel in a tab", async () => {
  const P = await import(pathToFileURL(join(STATIC, "js", "resources", "production.js")).href);
  const R = RES.prodorders;
  assert.deepEqual(R.formTabs.map(([k]) => k), ["order", "floor", "lots", "history"]);
  assert.equal(R.defaultTab, P.orderDefaultTab);
  assert.deepEqual(["draft", "released", "in_progress", "completed", "closed", "cancelled"].map((s) => P.orderDefaultTab({ cStatus: s })),
    ["order", "floor", "floor", "order", "order", "order"]);
  const tabs = new Set(R.formTabs.map(([k]) => k));
  for (const x of [...R.sections, R.panel, ...R.panels]) assert.ok(tabs.has(x.tab), `a part of the order without a known tab: ${x.t || x.tab}`);
  // the shop floor is drawn only while the order is on the floor
  const floor = R.panels.find((x) => x.tab === "floor");
  assert.equal(floor.html({ cStatus: "draft", materials: [] }), "");
  assert.equal(floor.html({ cStatus: "completed", materials: [] }), "");
});

test("the shop floor: where the order stands, and what is missing before completing", async () => {
  const P = await import(pathToFileURL(join(STATIC, "js", "resources", "production.js")).href);
  const mat = (iSeq, req, issued, method = "manual") => ({ iSeq, cComponent: "M" + iSeq, cIssueMethod: method, dQtyRequired: req, dQtyIssued: issued, cUOM: "KG" });
  const order = (over) => ({ cStatus: "in_progress", iNo: 125, dQty: "100", dQtyDone: "60", cUOM: "KG", materials: [mat(10, "5", "5"), mat(20, "2", "0.5"), mat(30, "3", "0", "backflush")], ...over });
  let p = P.floorProgress(order());
  assert.deepEqual([p.manual, p.pending, p.materialsDone, p.steps, p.stepsDone, p.madeAll, p.complete], [2, 1, false, null, true, false, false]);
  p = P.floorProgress(order({ materials: [mat(10, "5", "5"), mat(30, "3", "0", "backflush")], dQtyDone: "100" }));
  assert.deepEqual([p.pending, p.materialsDone, p.madeAll, p.complete], [0, true, true, true]); // a backflushed material is never "left"
  // a material not stocked never goes out: never "left" either (lStocked absent, an older server: as before)
  p = P.floorProgress(order({ materials: [mat(10, "5", "5"), { ...mat(20, "2", "0"), lStocked: false }, { ...mat(40, "1", "0"), lStocked: true }] }));
  assert.deepEqual([p.manual, p.pending, p.materialsDone], [3, 1, false]);
  p = P.floorProgress(order({ materials: [mat(10, "5", "5", "manual"), { ...mat(20, "2", "0"), lStocked: false }] }));
  assert.deepEqual([p.pending, p.materialsDone], [0, true]);
  // the tables show "Not stocked" for it, never an input or a quantity left
  const html = RES.prodorders.panels.find((x) => x.tab === "floor").html(order({ materials: [mat(10, "5", "0"), { ...mat(20, "2", "0"), lStocked: false }] }));
  assert.ok(html.includes("Not stocked"));
  assert.ok(!html.includes('data-issue="20"'));
  const steps = { steps: [{}], iRequired: 3, iRequiredDone: 1, blocking: [] };
  p = P.floorProgress(order({ dQtyDone: "100", shopSteps: steps }));
  assert.deepEqual([p.steps, p.stepsDone, p.complete], [{ done: 1, of: 3 }, false, false]);
  p = P.floorProgress(order({ dQtyDone: "100", shopSteps: { ...steps, iRequiredDone: 3, blocking: ["10/20"] } }));
  assert.deepEqual([p.stepsDone, p.blocked, p.complete], [true, true, false]); // a critical step out of its limits blocks
  assert.equal(P.floorProgress(order({ shopSteps: { steps: [], iRequired: 0, iRequiredDone: 0, blocking: [] } })).steps, null);
  assert.deepEqual(P.missingToComplete(order({ shopSteps: steps })), ["40 KG left to make", "2 required step(s) to record"]);
  assert.deepEqual(P.missingToComplete(order({ dQtyDone: "100" })), []);
});

test("the shop floor: the Automatic location and the values a report will use, in one sentence", async () => {
  const P = await import(pathToFileURL(join(STATIC, "js", "resources", "production.js")).href);
  const day = "2026-12-02";
  const none = { cLot: "", dExpiry: "", cLocation: "", dDate: day };
  const m = (rl) => ({ iNo: 125, cLot: "", ...(rl ? { reportLocation: rl } : {}) });
  const receiving = { cLocation: "REC-01", cSource: "receiving", lRequired: false };
  assert.equal(P.reportSummary(m(receiving), none, day), "Lot MO125 · Expiry automatic · Location REC-01 (receiving location) · Today");
  assert.equal(P.reportSummary(m({ cLocation: "A-01", cSource: "default", lRequired: false }), { cLot: "L7", dExpiry: "2027-01-31", cLocation: "", dDate: "2026-11-30" }, day),
    "Lot L7 · Expiry 2027-01-31 · Location A-01 (default location of the product) · 2026-11-30");
  assert.equal(P.reportSummary(m(receiving), { ...none, cLocation: "B-02" }, day), "Lot MO125 · Expiry automatic · Location B-02 · Today"); // chosen
  assert.equal(P.reportSummary(m({ cLocation: "", cSource: "", lRequired: true }), none, day), "Lot MO125 · Expiry automatic · Location to choose · Today");
  assert.equal(P.reportSummary(m({ cLocation: "", cSource: "", lRequired: false }), none, day), "Lot MO125 · Expiry automatic · No location · Today");
  assert.equal(P.reportSummary(m(null), none, day), "Lot MO125 · Expiry automatic · Location automatic · Today"); // an older server
  assert.equal(P.reportSummary({ ...m(null), cLot: "ORD-LOT" }, none, day).split(" · ")[0], "Lot ORD-LOT"); // the lot of the order
  assert.equal(P.autoLocationText(receiving), "Automatic: REC-01 (receiving location)");
  assert.equal(P.autoLocationText({ cLocation: "A-01", cSource: "default", lRequired: false }), "Automatic: A-01 (default location of the product)");
  assert.equal(P.autoLocationText({ cLocation: "", cSource: "", lRequired: false }), "Automatic: no location");
  assert.equal(P.autoLocationText(undefined), I18N.en["prod.fl.autoLocation"]);
  const keys = Object.keys(I18N.en).filter((k) => /^prod\.(fl|ord\.tab)\./.test(k));
  for (const l of ["en", "fr"]) assert.deepEqual(keys.filter((k) => !I18N[l][k]), [], l);
});

test("the shop floor: the steps card numbered as step 2, every step open after the floor, a short order can complete", async () => {
  const S = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
  const R = RES.prodorders;
  const floor = R.panels.find((x) => x.tab === "floor");
  const history = R.panels.filter((x) => x.tab === "history").map((x) => x.html);
  const step = (iStep, cState) => ({ iOpSeq: 10, iStep, cKind: "instruction", cState, cFrequency: "once", cTitleEN: "S" + iStep, records: [] });
  const board = (done) => ({ steps: [step(1, "done"), step(2, done ? "done" : "todo"), step(3, done ? "done" : "todo")], iRequired: 3, iRequiredDone: done ? 3 : 1, iDeviations: 0, blocking: [] });
  const order = (over) => ({ cStatus: "in_progress", iNo: 7, cProduct: "P", dQty: "100", dQtyDone: "60", cUOM: "KG", cWarehouse: "W", materials: [], ...over });
  S.setUser({ isAdmin: true });
  try {
    // the number of the step is an argument of the panel, not text put into its HTML
    let html = floor.html(order({ shopSteps: board(false) }));
    assert.match(html, /<div id="flSteps"><div class="card"><div class="card-head"><h2><span class="fl-num ">2<\/span> /);
    assert.match(floor.html(order({ shopSteps: board(true) })), new RegExp(`<div id="flSteps"><div class="card"><div class="card-head"><h2><span class="fl-num done">${reEsc(icon("check", 14))}<span class="sr-only">Done</span></span> `));
    // on the floor only the next step to do is open; once the order left the floor every step is open (its records)
    const opened = (h) => (h.match(/<details class="step-card[^>]*>/g) || []).map((d) => / open>$/.test(d));
    assert.deepEqual(opened(html), [false, true, false]);
    const done = history.map((h) => h(order({ cStatus: "completed", shopSteps: board(false) }))).join("");
    assert.deepEqual(opened(done), [true, true, true]);
    assert.doesNotMatch(done, /fl-num/); // not numbered outside the guide
    // made in part, the steps done: not a hard stop, the Complete action of the order completes it short
    html = floor.html(order({ shopSteps: board(true) }));
    assert.ok(html.includes(I18N.en["prod.fl.short"]) && html.includes("40 KG left to make for the planned quantity."));
    assert.ok(!html.includes("Before completing"));
    html = floor.html(order({ shopSteps: board(false) })); // steps missing too: what is missing, and the short order later
    assert.ok(html.includes("Before completing") && html.includes(I18N.en["prod.fl.shortLater"]));
    html = floor.html(order({ dQtyDone: "0", cStatus: "released", shopSteps: board(true) })); // nothing made: no short order
    assert.ok(!html.includes(I18N.en["prod.fl.short"]) && !html.includes(I18N.en["prod.fl.shortLater"]));
    S.setUser({ permissions: ["prod.orders:report"] }); // not allowed to complete: no hint about the Complete action
    assert.ok(!floor.html(order({ shopSteps: board(true) })).includes(I18N.en["prod.fl.short"]));
    // a step that repeats (per lot, every N units / minutes) is drawn on the floor and in the history
    S.setUser({ isAdmin: true });
    for (const cFrequency of ["per_lot", "every_n_units", "every_n_min"]) {
      const rep = { steps: [{ ...step(1, "todo"), cFrequency, dFrequencyValue: "50", iNeeded: 2, iGood: 0 }], iRequired: 1, iRequiredDone: 0, iDeviations: 0, blocking: [] };
      assert.match(floor.html(order({ shopSteps: rep })), /S1/, cFrequency);
      assert.match(history.map((h) => h(order({ cStatus: "completed", shopSteps: rep }))).join(""), /S1/, cFrequency);
    }
  } finally {
    S.setUser(null);
  }
});

test("the shop floor: the planned quantity made folds the report card into one line, Report more opens the form", async () => {
  const S = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
  const floor = RES.prodorders.panels.find((x) => x.tab === "floor");
  const order = (over) => ({ cStatus: "in_progress", iNo: 8, cProduct: "P", dQty: "100", dQtyDone: "60", cUOM: "UN", cWarehouse: "W", materials: [], ...over });
  const card = (h) => h.slice(h.indexOf('id="flRep"'), h.indexOf('id="flEnd"'));
  S.setUser({ isAdmin: true });
  try {
    let html = card(floor.html(order({ dQtyDone: "100", reportLocation: { cLocation: "", cSource: "", lRequired: true } })));
    assert.match(html, new RegExp(`<span class="badge yes">${reEsc(icon("check", 13))}</span> <span>100 UN made</span>`));
    assert.match(html, new RegExp(`<button type="button" class="fl-link" id="flRepMore" aria-expanded="false" aria-controls="flRepForm">Report more ${reEsc(icon("chevron-right", 14))}</button>`));
    assert.match(html, /<div id="flRepForm" hidden>/); // the form is there, hidden until Report more
    assert.match(html, /id="flQty"[^>]*value=""/); // nothing left to make: the quantity starts empty
    html = card(floor.html(order())); // below the planned quantity: the form as before
    assert.ok(!html.includes("flRepMore") && !html.includes("100 UN made"));
    assert.match(html, /<div id="flRepForm">/);
    assert.match(html, /id="flQty"[^>]*value="40"/);
  } finally {
    S.setUser(null);
  }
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
  // decision 0025 (item 1): a Posted / Paid invoice (lPosted: the status saved, from the server) opens read only; a
  // Posted one is marked Paid with an action (a status picked on a Draft before Save does not lock the form)
  assert.equal(R.locked({ lPosted: true, cStatut: "Posted" }, false), true);
  assert.equal(R.locked({ lPosted: true, cStatut: "Paid" }, false), true);
  assert.equal(R.locked({ lPosted: false, cStatut: "Posted" }, false), false);
  assert.equal(R.locked({}, true), false);
  const pay = R.actions.find((a) => a.id === "pay");
  assert.equal(pay.perm, "edit");
  assert.equal(pay.show({ lPosted: true, cStatut: "Posted" }, false), true);
  assert.equal(pay.show({ lPosted: true, cStatut: "Paid" }, false), false);
  assert.equal(pay.show({ lPosted: false, cStatut: "Posted" }, false), false);
  assert.equal(pay.show({ lPosted: true, cStatut: "Posted" }, true), false);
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

test("supplier invoice: the reception brought stays shown, a PO picked clears it", async () => {
  const fields = RES.invoices.sections.flatMap((s) => s.fields);
  const before = globalThis.fetch;
  const urls = [];
  globalThis.fetch = async (url) => {
    urls.push(String(url));
    return { ok: true, status: 200, json: async () => ({ cNoCommAch: "PO-1001", cNoFourn: "FERME", cNomFourn: "Ferme", cDevise: "CAD", lines: [{ cCodeProduit: "FRAISE-IQF" }] }) };
  };
  try {
    const rec = await fields.find((x) => x.f === "cFromReception").onPick("700001", { cNoCommAch: "PO-1001" });
    assert.equal(rec.values.cFromReception, "700001");
    assert.equal(rec.values.cNoCommAch, "PO-1001");
    assert.match(urls[0], /reception=700001/);
    const po = await fields.find((x) => x.f === "cNoCommAch").onPick("PO-1001", { cFromReception: "700001" });
    assert.equal(po.values.cFromReception, "");
  } finally {
    globalThis.fetch = before;
  }
});

test("a fill the user declines puts the field picked back (decision 0025, item 2)", async () => {
  const { applyFill } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  const typed = RES.invoices.lines.typed;
  const res = { values: { cNoCommAch: "990501", cNoFourn: "PAPCEN", cFromReception: "" }, lines: [{ cCodeProduit: "MON-27Q" }], empty: "inv.nothingLeft" };
  // lines typed, the user keeps them: nothing applied, the PO goes back to the one before the pick
  let asked = 0;
  const kept = { cNoCommAch: "990777", cNoFourn: "TECBUR", lines: [{ cCodeProduit: "X", dQuantite: "1" }] };
  assert.deepEqual(applyFill(kept, "cNoCommAch", "500101", res, typed, () => { asked += 1; return false; }), { applied: false, empty: "" });
  assert.equal(asked, 1);
  assert.deepEqual(kept, { cNoCommAch: "500101", cNoFourn: "TECBUR", lines: [{ cCodeProduit: "X", dQuantite: "1" }] });
  const none = { cNoCommAch: "990777", lines: [{ cCodeProduit: "X" }] };
  applyFill(none, "cNoCommAch", undefined, res, typed, () => false);
  assert.equal(none.cNoCommAch, ""); // no PO before: empty again
  // the user replaces them, or nothing was typed (not asked): everything applied
  const yes = { cNoCommAch: "990501", lines: [{ cCodeProduit: "X" }] };
  assert.deepEqual(applyFill(yes, "cNoCommAch", "", res, typed, () => true), { applied: true, empty: "" });
  assert.equal(yes.cNoFourn, "PAPCEN");
  assert.deepEqual(yes.lines, res.lines);
  const fresh = { cNoCommAch: "990501", lines: [{ dQuantite: "1" }] };
  assert.equal(applyFill(fresh, "cNoCommAch", "", res, typed, () => { throw new Error("not asked"); }).applied, true);
  // nothing left to bring: the header is applied, the lines kept, the text to show returned
  const empty = { cNoCommAch: "990501", lines: [{ cCodeProduit: "X" }] };
  assert.deepEqual(applyFill(empty, "cNoCommAch", "", { ...res, lines: [] }, typed, () => false), { applied: true, empty: "inv.nothingLeft" });
  assert.deepEqual(empty.lines, [{ cCodeProduit: "X" }]);
  assert.deepEqual(applyFill({}, "cNoCommAch", "", null, typed, () => true), { applied: false, empty: "" });
});

test("a posted invoice shows what its posting did to the stock cost (decision 0025)", async () => {
  const { invoiceCostHtml } = await import(pathToFileURL(join(STATIC, "js", "resources", "erp.js")).href);
  const { t } = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);
  assert.equal(invoiceCostHtml({ lPosted: false, costAdjustments: [{}] }), "");
  assert.equal(invoiceCostHtml({ lPosted: true, costAdjustments: [], costWarnings: [] }), "");
  const row = { iLine: 1, cReception: "990711", iReceptionLine: 2, cProduct: "P<1>", cCostMethod: "std", dQty: "10", dBookedUnitCost: "10.00",
    dInvoiceUnitCost: "10.50", dTotalDiff: "5.00", dStockAmount: "0.00", dAmount: "5.00", dAvgBefore: "10.00", dAvgAfter: "10.50", iMovement: 42 };
  const { setUser } = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
  const shown = () => invoiceCostHtml({ lPosted: true, costAdjustments: [row], costWarnings: [{ iLine: 2, cProduct: "P2", cReception: "990712", code: "not_in_stock", detail: "" }] });
  setUser({ permissions: ["ap.invoices:view", "inv.movements:view"] });
  const html = shown();
  assert.match(html, /990711-2/);
  assert.match(html, /P&lt;1&gt;/); // escaped
  assert.match(html, /href="#\/inv\/movements\/42"/);
  setUser({ permissions: ["ap.invoices:view"] }); // may not open the stock movements: the number, no link
  assert.doesNotMatch(shown(), /href="#\/inv\/movements/);
  assert.match(shown(), /<td>42<\/td>/);
  setUser(null);
  assert.ok(html.includes(t("inv.costWarn.not_in_stock", { r: "990712", d: "" })));
  assert.ok(html.includes(t("o.cost.std")));
  for (const k of ["inv.pay", "inv.pay.confirm", "inv.pay.done", "inv.cost.title", "inv.cost.help", "inv.cost.line", "inv.cost.booked", "inv.cost.invoiced",
    "inv.cost.diff", "inv.cost.stock", "inv.cost.ppv", "inv.cost.avg", "inv.cost.movement", "menu.ap.ppv", "o.mv.VAL",
    "ppv.title", "ppv.subtitle", "ppv.from", "ppv.to", "ppv.supplier", "ppv.export", "ppv.account", "ppv.none", "ppv.totalDiff", "ppv.totalStock", "ppv.total", "ppv.note",
    "pv.doc.purchase_price_variances.user",
    ...["no_reception", "unknown_reception", "not_in_stock", "currency_mismatch", "qty_over_received", "not_on_reception"].map((c) => "inv.costWarn." + c)]) {
    assert.ok(I18N.en[k] && I18N.fr[k], k);
  }
});

test("a value adjustment (VAL) is listed, never typed on the Stock movements form", async () => {
  const { MOVE_TYPES, MANUAL_MOVE_TYPES } = await import(pathToFileURL(join(STATIC, "js", "resources", "inventory.js")).href);
  assert.ok(MOVE_TYPES.includes("VAL") && !MANUAL_MOVE_TYPES.includes("VAL"));
  const R = RES.movements;
  const types = R.sections.flatMap((s) => s.fields).filter((fd) => fd.f === "cType");
  const shownNew = types.filter((fd) => fd.show({}, true));
  assert.equal(shownNew.length, 1);
  assert.ok(!shownNew[0].options.some(([v]) => v === "VAL"));
  const shownSaved = types.filter((fd) => fd.show({ cType: "VAL" }, false));
  assert.equal(shownSaved.length, 1);
  assert.ok(shownSaved[0].options.some(([v]) => v === "VAL"));
  assert.ok(R.filters.find((f) => f.f === "cType").options.some(([v]) => v === "VAL"));
  const { docOf } = await import(pathToFileURL(join(STATIC, "js", "screens", "stockcard.js")).href);
  assert.equal(docOf({ cDocType: "INV", cDocNo: "12" }).path, "/invoices/12");
});

test("supplier invoice: the match and tax texts of the server's answer", async () => {
  const { matchText, matchSummaryText, invoiceTaxWarnings } = await import(pathToFileURL(join(STATIC, "js", "resources", "erp.js")).href);
  const { t } = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);
  assert.equal(matchText(null), "");
  assert.equal(matchText({ ok: true, issues: [] }), "OK"); // text (the screen draws a check icon with okLabel)
  assert.equal(I18N.fr["inv.match.ok"], "Conforme");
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

// Decision 0026: the GL account, cost center and project of a document line come from its product
test("document lines: GL, cost center and project columns on the purchase and sales lines; projects screen", async () => {
  const { ACCOUNT_COLS, PROJECT_COL } = await import(pathToFileURL(join(STATIC, "js", "resources", "erp.js")).href);
  assert.deepEqual(ACCOUNT_COLS.map((c) => c.f), ["cGL", "cCC1", "cCC2", "cProject"]);
  assert.deepEqual(ACCOUNT_COLS.map((c) => c.lookup), ["gl", "cc1", "cc2", "projects"]);
  assert.equal(PROJECT_COL.lookup, "projects");
  for (const key of ["po", "receptions", "invoices", "salesinvoices"]) {
    const cols = RES[key].lines.cols.map((c) => c.f);
    for (const f of ["cGL", "cCC1", "cCC2", "cProject"]) assert.ok(cols.includes(f), `${key}: ${f}`);
  }
  // the warning of the lines without a GL account: under the totals of the purchase forms (their product field)
  assert.equal(RES.po.totals.noGL, "cProductcode");
  assert.equal(RES.receptions.totals.noGL, "CodeArticle");
  assert.equal(RES.invoices.totals.noGL, "cCodeProduit");
  // the product's project is picked from the projects list
  assert.equal(fieldsOf(RES.products).find((fd) => fd.f === "cProject").lookup, "projects");
  const P = RES.projects;
  assert.equal(P.api, "projects");
  assert.equal(P.route, "/gl/projects");
  assert.deepEqual(fieldsOf(P).map((fd) => fd.f), ["cCode", "lActive", "cDesc", "cDescEN"]);
  for (const k of [P.title, P.sub, P.one, P.newTitle, "menu.gl.projects", "f.cProject", "common.noGL", "err.unknown_project"]) {
    assert.ok(I18N.en[k] && I18N.fr[k], k);
  }
  const { MENU } = await import(pathToFileURL(join(STATIC, "js", "routes.js")).href);
  const gl = MENU.find((m) => m.k === "gl").items.filter((i) => typeof i === "object").map((i) => [i.k, i.route]);
  assert.deepEqual(gl, [["gl.accounts", "/gl"], ["gl.projects", "/gl/projects"]]);
});

test("document lines: a fill keeps what was typed, and lines without a GL account are listed", async () => {
  const { glWarnings, linesWithoutGL, mergeEdits, receptionLinesFromPo } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  const { t } = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);
  // a reception filled from its PO: the PO line's accounts are not copied (the server fills them, usable ones only)
  const rec = receptionLinesFromPo([
    { cProductcode: "A", cProductDesc: "Item A", dQuantity: "2", dUnitCost: "5.00", cGL: "5100", cCC1: "200", cCC2: "310", cProject: "P-1" },
  ]);
  assert.deepEqual(rec, [{ CodeArticle: "A", Description: "Item A", QuantiteCommandee: "2", QuantiteRecue: "2", PrixUnitaire: "5.00" }]);
  assert.deepEqual(receptionLinesFromPo(undefined), []);
  // the server's answer fills the empty GL of a product picked; a GL typed while it was out is kept (only empty
  // fields are filled: the user's value wins)
  const typed = { cProductcode: "A", cGL: "" };
  const other = { cProductcode: "B", cGL: "" };
  const sent = { lines: [typed, other] };
  typed.cGL = "5999"; // typed during the recalculation
  const res = { lines: [{ cProductcode: "A", cGL: "1550", cCC1: "200" }, { cProductcode: "B", cGL: "5300", cCC1: "" }] };
  const merged = mergeEdits(res, { lines: [typed, other] }, { fields: new Set(), lines: [["lines", typed, "cGL"]] }, sent);
  assert.equal(merged.lines[0].cGL, "5999");
  assert.equal(merged.lines[0].cCC1, "200"); // the empty cost center was filled
  assert.equal(merged.lines[1].cGL, "5300"); // not typed: the product's
  // the cost center is one value: a CC1 typed during the recalculation keeps its own (empty) CC2, never the server's
  const cc = { cProductcode: "A", cCC1: "", cCC2: "" };
  const ccSent = { lines: [cc] };
  cc.cCC1 = "100";
  const ccRes = { lines: [{ cProductcode: "A", cGL: "1310", cCC1: "200", cCC2: "310" }] };
  const ccMerged = mergeEdits(ccRes, { lines: [cc] }, { fields: new Set(), lines: [["lines", cc, "cCC1"]] }, ccSent);
  assert.deepEqual([ccMerged.lines[0].cCC1, ccMerged.lines[0].cCC2, ccMerged.lines[0].cGL], ["100", "", "1310"]);
  const sub = { cCC1: "", cCC2: "" };
  sub.cCC2 = "210";
  const subRes = mergeEdits({ lines: [{ cCC1: "200", cCC2: "310" }] }, { lines: [sub] }, { fields: new Set(), lines: [["lines", sub, "cCC2"]] }, { lines: [sub] });
  assert.deepEqual([subRes.lines[0].cCC1, subRes.lines[0].cCC2], ["", "210"]);
  // the warning: lines with a product and no GL account (an empty line, or a GL of blanks, as the server reads them)
  const lines = [{ cProduct: "A", cGL: "4000" }, { cProduct: "B", cGL: "" }, { cProduct: "", cGL: "" }, { cProduct: "C", cGL: "  " }, { cProduct: "D" }];
  assert.deepEqual(linesWithoutGL(lines, "cProduct"), [2, 4, 5]);
  assert.deepEqual(glWarnings(lines, "cProduct"), [t("common.noGL", { list: "2, 4, 5" })]);
  assert.deepEqual(glWarnings([{ cProduct: "A", cGL: "4000" }], "cProduct"), []);
  assert.deepEqual(glWarnings(lines, undefined), []); // a form without totals.noGL: none
  assert.deepEqual(glWarnings(undefined, "cProduct"), []);
  // the sales invoice shows it beside its totals (at the bottom of its lines), and nothing when every line has its GL
  const foot = RES.salesinvoices.lines.foot;
  assert.ok(foot({ lines: [{ cProduct: "A", cGL: "" }], taxes: [] }).includes(t("common.noGL", { list: "1" })));
  assert.ok(!foot({ lines: [{ cProduct: "A", cGL: "4000" }], taxes: [] }).includes("warn"));
});

test("stock movement: the Lot lists the lots in stock at the place; a lot picked fills what is still empty", async () => {
  const { fillBlanks, isFree } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  const lot = RES.movements.sections.flatMap((s) => s.fields).find((fd) => fd.f === "cLot");
  assert.equal(lot.lookup, "stock_lots");
  assert.deepEqual(lot.lookupParams({ cProduct: "EXT-5LB", cWarehouse: "ENT-01", cLocation: "B-01-02-A", cLot: "x" }),
    { product: "EXT-5LB", warehouse: "ENT-01", location: "B-01-02-A" });
  assert.deepEqual(lot.lookupParams({}), { product: "", warehouse: "", location: "" });
  // stock already there: picked from the list; stock that may come in: a new lot can be typed
  for (const type of ["OUT", "TRF", "RSV"]) assert.equal(isFree(lot, { cType: type }), false, type);
  for (const type of ["IN", "ADJ", "CNT"]) assert.equal(isFree(lot, { cType: type }), true, type);
  // a warehouse that allows negative stock: a lot may be typed on a movement out too (set when it is picked)
  const I = await import(pathToFileURL(join(STATIC, "js", "resources", "inventory.js")).href);
  const wh = RES.movements.sections.flatMap((s) => s.fields).find((fd) => fd.f === "cWarehouse");
  assert.equal(wh.pickInto, I.warehousePicked);
  const neg = { cType: "OUT" };
  assert.equal(wh.pickInto({ code: "W", lAllowNegative: true }, neg), true); // changed: the form is drawn again
  assert.equal(isFree(lot, neg), true);
  assert.equal(wh.pickInto({ code: "W2", lAllowNegative: true }, neg), false); // nothing changed: no redraw
  assert.equal(wh.pickInto({ code: "X", lAllowNegative: false }, neg), true);
  assert.equal(isFree(lot, neg), false);
  // the serial is filled only for stock already there (an IN brings a new serial)
  const { fillFields } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  assert.deepEqual(fillFields(lot, { cType: "OUT" }), ["dExpiry", "cSerial", "cLocation"]);
  assert.deepEqual(fillFields(lot, { cType: "IN" }), ["dExpiry", "cLocation"]);
  assert.deepEqual(fillFields(lot, { cType: "ADJ", dQty: "2" }), ["dExpiry", "cLocation"]);
  assert.deepEqual(fillFields(lot, { cType: "ADJ", dQty: "-2" }), ["dExpiry", "cSerial", "cLocation"]);
  const fields = ["dExpiry", "cSerial", "cLocation"];
  const model = { cLot: "L1", dExpiry: "", cSerial: "TYPED", cLocation: "" };
  const prev = {};
  assert.deepEqual(fillBlanks(model, { dExpiry: "2027-01-01", cSerial: "S9", cLocation: "A-1" }, fields, prev), ["dExpiry", "cLocation"]);
  assert.deepEqual(model, { cLot: "L1", dExpiry: "2027-01-01", cSerial: "TYPED", cLocation: "A-1" }); // typed values kept
  // another lot picked: what the previous pick filled is replaced (or cleared), what was typed is still kept
  assert.deepEqual(fillBlanks(model, { dExpiry: "2028-02-02", cSerial: "S1", cLocation: "" }, fields, prev), ["dExpiry", "cLocation"]);
  assert.deepEqual(model, { cLot: "L1", dExpiry: "2028-02-02", cSerial: "TYPED", cLocation: "" });
  model.dExpiry = "2029-09-09"; // typed over the filled value: the user's now
  assert.deepEqual(fillBlanks(model, { dExpiry: "2030-01-01", cLocation: "B-2" }, fields, prev), ["cLocation"]);
  assert.equal(model.dExpiry, "2029-09-09");
  // no row (the lot cleared, or a new lot typed): only what the pick filled goes
  assert.deepEqual(fillBlanks(model, undefined, fields, prev), ["cLocation"]);
  assert.deepEqual(model, { cLot: "L1", dExpiry: "2029-09-09", cSerial: "TYPED", cLocation: "" });
  assert.deepEqual(fillBlanks(model, null, undefined, prev), []); // a field without fillBlank
  // the free lookups that existed keep working (a boolean)
  assert.equal(isFree({ free: true }, {}), true);
  assert.equal(isFree({}, {}), false);
});

test("a code typed in a free lookup matches its row ignoring case", async () => {
  const { bindDatalist } = await import(pathToFileURL(join(STATIC, "js", "lookups.js")).href);
  const { clearLookups } = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
  clearLookups();
  const before = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => [{ code: "L2026-09", label: "5 UN", dExpiry: "2027-01-01" }] });
  try {
    const handlers = {};
    const input = { value: "", addEventListener: (ev, fn) => { handlers[ev] = fn; } };
    const list = { isConnected: true, innerHTML: "" };
    const picked = [];
    const refresh = bindDatalist(input, list, "stock_lots", (code, label, row) => picked.push([code, row ? row.dExpiry : undefined]), () => ({ product: "P" }));
    await refresh(); // the first list is asked at bind: same params, nothing asked again
    await new Promise((r) => setTimeout(r, 0));
    assert.match(list.innerHTML, /L2026-09/);
    input.value = "l2026-09 ";
    handlers.input();
    assert.deepEqual(picked, [["L2026-09", "2027-01-01"]]);
    input.value = "L2026";
    handlers.input(); // not a code of the list: no row (what the last pick filled is taken back by the form)
    assert.deepEqual(picked[1], ["L2026", undefined]);
  } finally {
    globalThis.fetch = before;
  }
});

test("a new lot typed past one of the list takes back what that one filled, never what was typed", async () => {
  const { bindDatalist } = await import(pathToFileURL(join(STATIC, "js", "lookups.js")).href);
  const { fillBlanks, fillFields, dropFills } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  const { clearLookups } = await import(pathToFileURL(join(STATIC, "js", "state.js")).href);
  const lot = RES.movements.sections.flatMap((s) => s.fields).find((fd) => fd.f === "cLot");
  clearLookups();
  const before = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => [{ code: "L1", label: "5 UN", dExpiry: "2027-01-01", cLocation: "A-1", cSerial: "S1" }] });
  try {
    const model = { cType: "IN", cLot: "", dExpiry: "", cLocation: "", cSerial: "MY-SERIAL" };
    const prev = {};
    const handlers = {};
    const input = { value: "", addEventListener: (ev, fn) => { handlers[ev] = fn; } };
    // the form's handler: the row picked (or none) through fillBlanks, as fillRow does
    bindDatalist(input, { isConnected: true, innerHTML: "" }, "stock_lots", (code, label, row) => {
      model.cLot = code;
      fillBlanks(model, row, fillFields(lot, model), prev);
    }, () => ({ product: "P", warehouse: "W", location: "" }));
    await new Promise((r) => setTimeout(r, 0));
    input.value = "L1";
    handlers.input();
    assert.deepEqual(model, { cType: "IN", cLot: "L1", dExpiry: "2027-01-01", cLocation: "A-1", cSerial: "MY-SERIAL" });
    input.value = "L10"; // a new lot: L1's expiry and location are not its own
    handlers.input();
    assert.deepEqual(model, { cType: "IN", cLot: "L10", dExpiry: "", cLocation: "", cSerial: "MY-SERIAL" });
    // the same with a value typed after the pick: it stays
    input.value = "L1";
    handlers.input();
    model.dExpiry = "2030-12-31";
    input.value = "L10";
    handlers.input();
    assert.deepEqual(model, { cType: "IN", cLot: "L10", dExpiry: "2030-12-31", cLocation: "", cSerial: "MY-SERIAL" });
  } finally {
    globalThis.fetch = before;
  }
  // the type changes so that the lot no longer fills the serial: the serial a pick filled goes, a typed one stays
  const out = { cType: "OUT", cLot: "L1", dExpiry: "", cLocation: "", cSerial: "" };
  const prev = {};
  fillBlanks(out, { dExpiry: "2027-01-01", cLocation: "A-1", cSerial: "S1" }, fillFields(lot, out), prev);
  assert.equal(out.cSerial, "S1");
  out.cType = "IN";
  assert.deepEqual(dropFills(out, fillFields(lot, out), prev), ["cSerial"]);
  assert.deepEqual(out, { cType: "IN", cLot: "L1", dExpiry: "2027-01-01", cLocation: "A-1", cSerial: "" });
  const typed = { cType: "OUT", cSerial: "" };
  const p2 = {};
  fillBlanks(typed, { cSerial: "S1" }, fillFields(lot, typed), p2);
  typed.cSerial = "S7"; // typed over it
  typed.cType = "IN";
  assert.deepEqual(dropFills(typed, fillFields(lot, typed), p2), []);
  assert.equal(typed.cSerial, "S7");
});

test("stock movement: the location that receives the stock is checked before Save", async () => {
  const I = await import(pathToFileURL(join(STATIC, "js", "resources", "inventory.js")).href);
  const { rowLabel } = await import(pathToFileURL(join(STATIC, "js", "lookups.js")).href);
  const { t } = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);
  assert.deepEqual(I.movementDestination({ cType: "TRF", cWhTo: "QUAR", cLocTo: "Q-1", cWarehouse: "ENT-01", cLocation: "A" }),
    { field: "cLocTo", warehouse: "QUAR", location: "Q-1" });
  assert.deepEqual(I.movementDestination({ cType: "IN", cWarehouse: "ENT-01", cLocation: "A" }), { field: "cLocation", warehouse: "ENT-01", location: "A" });
  assert.equal(I.movementDestination({ cType: "ADJ", dQty: "-2" }), null); // takes stock out: nothing comes in
  assert.equal(I.movementDestination({ cType: "OUT" }), null);
  assert.equal(RES.movements.warnings, I.movementWarnings);
  // the location lists ask the refusals of the side that receives the stock only
  const fields = RES.movements.sections.flatMap((s) => s.fields);
  const loc = fields.find((fd) => fd.f === "cLocation");
  const locTo = fields.find((fd) => fd.f === "cLocTo");
  assert.deepEqual(loc.lookupParams({ cType: "IN", cWarehouse: "ENT-01", cProduct: "P", cLot: "L" }), { wh: "ENT-01", product: "P", lot: "L" });
  assert.deepEqual(loc.lookupParams({ cType: "OUT", cWarehouse: "ENT-01", cProduct: "P", cLot: "L" }), { wh: "ENT-01" });
  assert.deepEqual(loc.lookupParams({ cType: "TRF", cWarehouse: "ENT-01", cProduct: "P" }), { wh: "ENT-01" });
  assert.deepEqual(locTo.lookupParams({ cType: "TRF", cWhTo: "QUAR", cProduct: "P" }), { wh: "QUAR", product: "P", lot: "" });
  // a refused location keeps its label and shows why (the save's message)
  assert.equal(rowLabel({ code: "B", label: "ENT-01 · reserve", refusal: "location_mixed_lots", detail: "L9" }),
    "ENT-01 · reserve · ⚠ " + t("lk.refusal.location_mixed_lots") + " (L9)"); // short: the full text is under the field
  for (const code of ["blocked_location", "location_mixed", "location_mixed_lots"]) {
    for (const l of ["en", "fr"]) assert.ok(`lk.refusal.${code}` in I18N[l], `${l}: ${code}`);
  }
  assert.equal(rowLabel({ code: "A", label: "ENT-01" }), "ENT-01");
  // nothing asked until product and destination are there; then the server's answer under the destination field
  assert.deepEqual(await I.movementWarnings({ cType: "IN", cWarehouse: "ENT-01", cLocation: "", cProduct: "P" }), {});
  assert.deepEqual(await I.movementWarnings({ cType: "IN", cWarehouse: "ENT-01", cLocation: "A" }), {});
  const before = globalThis.fetch;
  const urls = [];
  let answer = { ok: false, error: "location_mixed_lots", detail: "L9" };
  globalThis.fetch = async (url) => { urls.push(String(url)); return { ok: true, status: 200, json: async () => answer }; };
  try {
    const w = await I.movementWarnings({ cType: "TRF", cWarehouse: "ENT-01", cLocation: "A", cWhTo: "ENT-01", cLocTo: "B", cProduct: "EXT-5LB", cLot: "L 2" });
    assert.deepEqual(w, { cLocTo: t("err.location_mixed_lots") + " (L9)" });
    assert.equal(urls[0], "api/stock-movements/check-destination?product=EXT-5LB&warehouse=ENT-01&location=B&lot=L%202");
    answer = { ok: true };
    assert.deepEqual(await I.movementWarnings({ cType: "IN", cWarehouse: "ENT-01", cLocation: "A", cProduct: "P" }), {});
  } finally {
    globalThis.fetch = before;
  }
});

// The accounting of a document line in a row under it (c.sub), the calculated values as text, the widths by content
test("document lines: the accounting columns are secondary, in a row under each line", async () => {
  const { ACCOUNT_COLS } = await import(pathToFileURL(join(STATIC, "js", "resources", "erp.js")).href);
  const { gridMinWidth, lineErrorAt, shiftOpen, subFlag, subToggle } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  assert.ok(ACCOUNT_COLS.every((c) => c.sub), "every accounting column is secondary");
  assert.deepEqual(ACCOUNT_COLS.filter((c) => c.flag).map((c) => [c.f, c.flag]), [["cGL", "common.noGLLine"]]);
  for (const key of ["po", "receptions", "invoices", "salesinvoices"]) {
    const subs = RES[key].lines.cols.filter((c) => c.sub).map((c) => c.f);
    assert.deepEqual(subs, ["cGL", "cCC1", "cCC2", "cProject"], key);
  }
  // only the accounting is secondary: every other grid keeps its columns
  for (const [key, R] of Object.entries(RES)) {
    for (const G of gridsOf(R)) for (const c of G.cols.filter((x) => x.sub)) assert.ok(["cGL", "cCC1", "cCC2", "cProject"].includes(c.f), `${key}.${G.key}.${c.f}`);
  }
  // the ⚠ instead of the ⚙: the GL account left empty (blanks too)
  assert.equal(subFlag(ACCOUNT_COLS, { cGL: "4000" }), null);
  assert.equal(subFlag(ACCOUNT_COLS, { cGL: " ", cCC1: "200" }), "common.noGLLine");
  assert.equal(subFlag(ACCOUNT_COLS, {}), "common.noGLLine");
  assert.equal(subFlag([], {}), null);
  // with the product field of the grid: only a line with a product (a new empty line has no ⚠), as linesWithoutGL
  assert.equal(subFlag(ACCOUNT_COLS, { cProduct: "", cGL: "" }, "cProduct"), null);
  assert.equal(subFlag(ACCOUNT_COLS, { cProduct: "A", cGL: "" }, "cProduct"), "common.noGLLine");
  assert.equal(subFlag(ACCOUNT_COLS, { cProduct: "A", cGL: "4000" }, "cProduct"), null);
  assert.deepEqual(Object.fromEntries(["po", "receptions", "invoices", "salesinvoices"].map((k) => [k, RES[k].lines.product])),
    { po: "cProductcode", receptions: "CodeArticle", invoices: "cCodeProduit", salesinvoices: "cProduct" });
  for (const k of ["po", "receptions", "invoices"]) assert.equal(RES[k].lines.product, RES[k].totals.noGL, k); // the same lines as the warning
  // the button: ⚙ "Accounting", ⚠ "No GL account"; the warn style also for a save error in its row
  assert.deepEqual(subToggle(ACCOUNT_COLS, { cProduct: "A", cGL: "4000" }, "cProduct", false), { icon: "settings", warn: false, title: "Accounting", label: "Accounting" });
  assert.deepEqual(subToggle(ACCOUNT_COLS, { cProduct: "A", cGL: "4000" }, "cProduct", true), { icon: "settings", warn: true, title: "Accounting", label: "Accounting" });
  assert.deepEqual(subToggle(ACCOUNT_COLS, { cProduct: "A", cGL: "" }, "cProduct", false), { icon: "alert", warn: true, title: "No GL account", label: "Accounting — No GL account" });
  // the open rows follow their lines when one is removed
  assert.deepEqual([...shiftOpen(new Set([0, 2, 3]), 2)], [0, 2]);
  assert.deepEqual([...shiftOpen(new Set([0, 3]), 1)], [0, 2]);
  assert.deepEqual([...shiftOpen(undefined, 0)], []);
  // a save error of the AccountingCheck ("<line from 1>: <value>") points at its line and field
  const L = RES.salesinvoices.lines;
  const rows = [{}, {}];
  assert.deepEqual(lineErrorAt(L, "unknown_gl", "2: 9999", rows), { i: 1, f: "cGL" });
  assert.deepEqual(lineErrorAt(L, "cc_required", "1: 5700", rows), { i: 0, f: "cCC1" });
  assert.deepEqual(lineErrorAt(L, "unknown_cc", "1: 999-1", rows), { i: 0, f: "cCC1" });
  assert.deepEqual(lineErrorAt(L, "no_department", "2: 210", rows), { i: 1, f: "cCC1" });
  assert.deepEqual(lineErrorAt(L, "unknown_project", "2: P-9", rows), { i: 1, f: "cProject" });
  assert.equal(lineErrorAt(L, "no_tax_rate", "2: unknown tax group", rows), null); // no column claims it: no line marked
  assert.equal(lineErrorAt(L, "unknown_gl", "3: 9999", rows), null); // no such line
  assert.equal(lineErrorAt(L, "unknown_gl", "", rows), null);
  assert.equal(lineErrorAt(L, "unknown_gl", undefined, rows), null);
  assert.equal(lineErrorAt(RES.recipes.grids.find((G) => G.detail), "required", "1: x", rows), null); // a grid with a detail has its own
  // the sales invoice: its product and unit show their code (short), no name under the product (the Description
  // column next to it has it), the calculated
  // values as text; without the accounting its main row fits a 1280 px screen (sidebar 260, margins 48)
  const col = (f) => L.cols.find((c) => c.f === f);
  assert.equal(col("cProduct").short, true);
  assert.ok(L.cols.every((c) => !("name" in c)));
  assert.deepEqual(RES.salesinvoices.needsFirst, { f: "cCustomer", msg: "sales.inv.customerFirst" });
  assert.equal(fieldsOf(RES.salesinvoices).find((fd) => fd.f === "cCustomer").recalc, true); // picked: the lines are calculated
  assert.ok(I18N.en["sales.inv.customerFirst"].startsWith("Pick the customer first") && I18N.fr["sales.inv.customerFirst"].startsWith("Choisissez d'abord le client"));
  assert.equal(col("cUOM").short, true);
  assert.equal(col("cUOM").w, "w-code"); // wide enough for "UN", "KG", "CAISSE" and the arrow
  assert.deepEqual([col("cProduct").w, col("cDescription").w], ["w-prod", "w-desc"]); // they share what is left
  for (const f of ["dNetPrice", "dAmount", "cTaxGroup"]) assert.equal(col(f).ro, true, f);
  const main = (m) => L.cols.filter((c) => !c.sub && (!c.show || c.show(m)));
  for (const m of [{ cType: "invoice" }, { cType: "credit" }]) assert.ok(gridMinWidth(main(m), 64 + 56) <= 1280 - 260 - 48 - 20, m.cType); // the ⚙ and ✕ columns as linesHtml adds them
  // the reception's accounting left its grid: no fixed 2000 px any more
  assert.equal(RES.receptions.lines.minWidth, undefined);
  for (const k of ["common.accounting", "common.showAccounting", "common.hideAccounting", "common.noGLLine"]) assert.ok(I18N.en[k] && I18N.fr[k], k);
  assert.equal(I18N.fr["common.accounting"], "Comptabilité");
  assert.equal(I18N.fr["common.noGLLine"], "Aucun compte GL");
  for (const k of ["common.delete"]) assert.ok(I18N.en[k] && I18N.fr[k], k); // the title over the ✕ column
});

test("a lookup of a line may show its code only while closed (short), the list keeps code and label", async () => {
  const { lookupOptions } = await import(pathToFileURL(join(STATIC, "js", "lookups.js")).href);
  const rows = [{ code: "UN", label: "Unit" }, { code: "KG", label: "Kilogram" }];
  assert.equal(lookupOptions(rows, "UN"), '<option value=""></option><option value="UN" selected>UN — Unit</option><option value="KG" >KG — Kilogram</option>');
  assert.equal(lookupOptions(rows, "UN", true), '<option value=""></option><option value="UN" selected data-full="UN — Unit">UN</option><option value="KG" >KG — Kilogram</option>');
  assert.equal(lookupOptions(rows, "ZZ", true), '<option value=""></option><option value="ZZ" selected>ZZ</option><option value="UN" >UN — Unit</option><option value="KG" >KG — Kilogram</option>');
});

test("API keys (decision 0034): what an agent sent is shown escaped, never as HTML", async () => {
  const { activityRowHtml, keyRowHtml } = await import(pathToFileURL(join(STATIC, "js", "screens", "agentkeys.js")).href);
  const bad = "<img src=x onerror=alert(1)>";
  const row = activityRowHtml({ at: "2026-12-21T10:00:00Z", method: "GET", path: `/api/x/${bad}`, query: `q=${bad}`, status: 404, ip: bad, durationMs: 3, record: bad });
  assert.doesNotMatch(row, /<img/);
  assert.equal(row.split("&lt;img src=x onerror=alert(1)&gt;").length - 1, 4); // path, query, record, IP
  const key = keyRowHtml({ id: 1, name: bad, prefix: bad, status: "active", createdBy: bad, createdAt: null, expiresOn: null, lastUsedAt: "2026-12-21T10:00:00Z", lastUsedIp: bad });
  assert.doesNotMatch(key, /<img/);
  for (const k of ["ak.copyFailed", "usr.noPasswordBadge", "usr.noPasswordNotice", "usr.passwordCol", "err.agent_no_password", "menu.admin.agentKeys"]) {
    assert.ok(I18N.en[k] && I18N.fr[k], k);
  }
});

test("an error code with its own text for a field: owner_protected on email / password, in EN and FR", async () => {
  const { errorMessage } = await import(pathToFileURL(join(STATIC, "js", "screens", "form.js")).href);
  for (const k of ["err.owner_protected.email", "err.owner_protected.password"]) assert.ok(I18N.en[k] && I18N.fr[k], k);
  const own = errorMessage("owner_protected", "email");
  assert.notEqual(own, errorMessage("owner_protected", "role")); // role has no own text: the code's text
  assert.equal(errorMessage("owner_protected", "role"), errorMessage("owner_protected"));
  assert.equal(errorMessage("no_such_code_xyz"), errorMessage("no_such_code_abc")); // the generic text
});
