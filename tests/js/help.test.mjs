// The Help screen (static/js/screens/help.js): the HTML it builds from the answers of /api/help.
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
const H = await import(pathToFileURL(join(STATIC, "js", "screens", "help.js")).href);
for (const f of ["erp.js", "inventory.js", "production.js", "quality.js", "sales.js"]) await import(pathToFileURL(join(STATIC, "js", "resources", f)).href);
const { RES } = await import(pathToFileURL(join(STATIC, "js", "registry.js")).href);
const { MENU } = await import(pathToFileURL(join(STATIC, "js", "menu.js")).href);
const U = await import(pathToFileURL(join(STATIC, "js", "helpui.js")).href);

// The codes of help/en/<screen>.md (the headings' {#code})
const HELP = join(STATIC, "..", "help", "en");
const documented = Object.fromEntries(readdirSync(HELP).filter((f) => f.endsWith(".md") && !f.startsWith("_"))
  .map((f) => [f.slice(0, -3), new Set([...readFileSync(join(HELP, f), "utf-8").matchAll(/\{#([^}\s]+)\}\s*$/gm)].map((m) => m[1]))]));

// The screens of the menu with no help page yet. Remove a screen from this list when its page is written;
// a new screen of the menu must be added here or get its page.
const PENDING = ["crm.pipeline", "crm.activities", "crm.teams", "crm.setup"]; // routes.js `soon`: pages with the screens

const TOC = {
  screens: [
    { screen: "_intro", title: "Using the help", sections: [{ code: "_intro.find", title: "Finding an answer" }] },
    { screen: "sales.customers", title: "Customers", sections: [] },
    { screen: "sales.invoices", title: "Sales invoices", sections: [{ code: "sales.invoices.lines", title: "Lines" }] },
  ],
};

test("the contents group the screens by module and open the sections of the current one", () => {
  const html = H.tocHtml(TOC, "sales.invoices");
  assert.equal((html.match(/help-toc-module/g) || []).length, 2); // General, Sales
  assert.match(html, />General</);
  assert.match(html, />Sales</);
  assert.match(html, /class="help-toc-screen active" href="#\/help\/sales.invoices"/);
  assert.match(html, /href="#\/help\/sales.invoices.lines">Lines</);
  assert.doesNotMatch(html, /_intro.find/); // sections of another screen stay closed
});

test("a section is a heading; its fields are one list of definitions, each with a link button", () => {
  const html = H.itemsHtml([
    { code: "sales.invoices.header", level: 2, title: "Header", html: "" },
    { code: "sales.invoices.cCustomer", level: 3, title: "Customer", html: "<p>The customer.</p>" },
    { code: "sales.invoices.dDate", level: 3, title: "Date", html: "<p>Date.</p>", untranslated: true },
    { code: "sales.invoices.post", level: 2, title: "Post", html: "<p>Posts.</p>" },
  ]);
  assert.equal((html.match(/<dl class="help-fields">/g) || []).length, 1);
  assert.match(html, /<h2 class="help-h2" id="help-sales.invoices.header">Header/);
  assert.match(html, /<div class="help-field" id="help-sales.invoices.cCustomer"><dt>Customer/);
  assert.match(html, /<dt>Date <span class="badge">Not yet translated<\/span>/);
  assert.match(html, /data-copy-help="sales.invoices.post"/);
  assert.match(html, /<\/dl><h2 class="help-h2" id="help-sales.invoices.post">/);
});

test("search results show the path, escaped, with the words marked", () => {
  const html = H.resultsHtml({ q: "date", items: [{ code: "sales.invoices.dDate", title: "Date <b>", path: ["Sales invoices", "Header"], snippet: "a < b, the date" }] });
  assert.match(html, /<mark>Date<\/mark> &lt;b&gt;/);
  assert.match(html, /Sales invoices › Header/);
  assert.match(html, /a &lt; b, the <mark>date<\/mark>/);
  assert.match(H.resultsHtml({ q: "zzz", items: [] }), /Nothing found for “zzz”/);
  assert.equal(H.mark("a.b", "."), "a.b"); // one-letter words are not marked
});

test("the home page has a card per screen, and a screen opens from its help", () => {
  const html = H.cardsHtml({ screens: [{ screen: "_intro", title: "Using" }, { screen: "sales.invoices", title: "Sales invoices", summary: "Invoices." }] });
  assert.match(html, /<h2 class="help-h2">Sales<\/h2>/);
  assert.match(html, /<a class="help-card" href="#\/help\/sales.invoices"><b>Sales invoices<\/b>/);
  assert.doesNotMatch(html, /Using/);
  assert.equal(H.screenRoute("sales.invoices"), "/sales/invoices");
  assert.equal(H.screenRoute("_intro"), "");
});

// ------------------------------------------------------------------ coverage of the help
test("every screen of the menu has its help page, or is in the pending list", () => {
  const screens = MENU.flatMap((m) => m.items || []).filter((i) => typeof i === "object").map((i) => i.k);
  const missing = screens.filter((k) => !documented[k]);
  assert.deepEqual(missing, PENDING, "update PENDING in tests/js/help.test.mjs");
});

test("a documented screen documents every field of its forms and every column of its grids", () => {
  const missing = [];
  for (const [key, R] of Object.entries(RES)) {
    const screen = U.screenOf(R);
    if (!documented[screen]) continue;
    const base = U.helpBase(R);
    const codes = [
      ...(R.sections || []).flatMap((s) => s.fields).filter((fd) => fd.f).map((fd) => `${base}.${fd.f}`),
      ...[...(R.lines ? [{ key: "lines", ...R.lines }] : []), ...(R.grids || [])].flatMap((G) => G.cols.map((c) => `${base}.${G.key}.${c.f}`)),
    ];
    missing.push(...codes.filter((c) => !documented[screen].has(c)).map((c) => `${key}: ${c}`));
  }
  assert.deepEqual(missing, [], "write these items in help/en/<screen>.md (and help/fr)");
});

test("the code of a field: the screen, the tab of a tab set, the grid", () => {
  assert.equal(U.helpBase(RES.salesinvoices), "sales.invoices");
  assert.equal(U.helpBase(RES.taxcodes), "admin.taxes");
  assert.equal(U.helpBase(RES.taxgroups), "admin.taxes.taxgroups");
  const grid = { dataset: { grid: "lines" } };
  assert.equal(U.fieldCode("sales.invoices", { dataset: { f: "cCustomer" }, closest: () => null }), "sales.invoices.cCustomer");
  assert.equal(U.fieldCode("sales.invoices", { dataset: { lf: "dQty" }, closest: () => grid }), "sales.invoices.lines.dQty");
  assert.equal(U.fieldCode("sales.invoices", { dataset: {}, closest: () => grid }), null);
});

test("an input that is not a field of the record has its code in data-help-f", () => {
  assert.equal(U.fieldCode("sales.customers", { dataset: { helpF: "check.cProduct" }, closest: () => null }), "sales.customers.check.cProduct");
  assert.equal(U.fieldCode("admin.roles", { dataset: { helpF: "cCode", f: "x" }, closest: () => null }), "admin.roles.cCode");
});

const PROD_PANELS = {
  week: ["prod.calendars", "prod.workcenters", "prod.resources"], calc: ["prod.operations"], grid: ["prod.setupmatrix"],
  explode: ["prod.recipes"], preview: ["prod.recipes"], versions: ["prod.recipes"], floor: ["prod.orders"], steps: ["prod.orders"],
};

test("the inputs of the hand-written screens and panels are documented (data-help-f)", async () => {
  const { COMPANY_FIELDS } = await import(pathToFileURL(join(STATIC, "js", "screens", "settings.js")).href);
  const helpF = (file) => [...readFileSync(join(STATIC, "js", file), "utf-8").matchAll(/data-help-f="([A-Za-z.]+)"/g)].map((m) => m[1]);
  const codes = [
    ...COMPANY_FIELDS.map(([f]) => `admin.settings.${f}`), "admin.settings.cLogo", "admin.settings.scenario",
    ...helpF("screens/roles.js").map((f) => `admin.roles.${f}`),
    ...helpF("resources/sales.js").map((f) => `sales.customers.${f}`),
    ...helpF("screens/backups.js").map((f) => `admin.backups.${f}`),
    ...helpF("screens/traceability.js").map((f) => `prod.traceability.${f}`),
    ...helpF("screens/audit.js").map((f) => `admin.audit.${f}`),
    ...helpF("screens/privacy.js").map((f) => `admin.privacy.${f}`),
    ...helpF("screens/agentkeys.js").map((f) => `admin.agentKeys.${f}`),
    ...helpF("screens/apidocs.js").map((f) => `apiDocs.${f}`),
    ...helpF("screens/lots.js").map((f) => `qa.lots.${f}`),
    ...helpF("screens/stockcard.js").map((f) => `inv.stock.${f}`),
    ...helpF("screens/scor.js").map((f) => `rep.scor.${f}`),
    ...helpF("screens/ppv.js").map((f) => `ap.ppv.${f}`),
    ...helpF("resources/inventory.js").map((f) => `admin.taxes.taxgroups.${f}`), // the "Try the group" panel
    // the Locations tab of a warehouse and Generate locations
    ...helpF("screens/whlocations.js").map((f) => `inv.warehouses.${f}`),
    ...["cAisle", "cRack", "cLevel", "cBin"].flatMap((p) => [`inv.warehouses.gen.${p}From`, `inv.warehouses.gen.${p}To`]),
    // the panels of Production: the week preview is on three screens, the others on one
    ...helpF("resources/production.js").flatMap((f) => PROD_PANELS[f.split(".")[0]].map((s) => `${s}.${f}`)),
  ];
  assert.ok(codes.length > 20);
  const pageOf = (c) => (documented[c.split(".")[0]] ? c.split(".")[0] : c.split(".").slice(0, 2).join(".")); // apiDocs: one part
  const missing = codes.filter((c) => !documented[pageOf(c)]?.has(c));
  assert.deepEqual(missing, []);
});

// ---- the ⓘ of a field: out of the Tab order; F1 in the field opens its help
test("the ⓘ is not a stop of the Tab key (tabindex -1), a click still opens it (data-help)", () => {
  const html = U.icon("inv.warehouses.cReceivingLoc", { title: "Receiving location", summary: "Where the goods arrive" });
  assert.match(html, /^<button type="button" class="help-i" tabindex="-1" data-help="inv\.warehouses\.cReceivingLoc"/);
});

// A tiny stand-in for the screen: label[for] holding an ⓘ, a checkbox inside its label, a grid column, the "?" button
function fakeScreen({ pageHelp = true } = {}) {
  const node = (props = {}) => ({ dataset: {}, hidden: false, querySelector: () => null, querySelectorAll: () => [], closest: () => null, ...props });
  const iconOf = (code) => node({ dataset: { help: code } });
  const label = node({ htmlFor: "f-cCode", querySelector: (s) => (s === ".help-i" ? iconOf("inv.warehouses.cCode") : null) });
  const plain = node({ htmlFor: "f-cCity" }); // a field without help
  const check = node({ querySelector: (s) => (s === ".help-i" ? iconOf("inv.warehouses.lActive") : null) });
  const th = node({ dataset: { col: "dQty" }, querySelector: (s) => (s === ".help-i" ? iconOf("sales.invoices.lines.dQty") : null) });
  const grid = node({ dataset: { grid: "lines" }, querySelectorAll: (s) => (s === "th[data-col]" ? [th] : []) });
  const button = node({ dataset: { helpOpen: "inv.warehouses" }, hidden: !pageHelp });
  const root = node({
    querySelectorAll: (s) => (s === "label[for]" ? [label, plain] : s === "[data-help-open]" ? [button] : []),
  });
  const input = (props) => node({ closest: () => null, ...props });
  return {
    root,
    code: input({ id: "f-cCode" }),
    city: input({ id: "f-cCity" }),
    active: input({ id: "", closest: (s) => (s === "label" ? check : null) }),
    qty: input({ dataset: { lf: "dQty" }, closest: (s) => (s === "[data-grid]" ? grid : null) }),
  };
}

test("F1: the help of the focused field, else of the screen, else nothing", () => {
  const s = fakeScreen();
  assert.equal(U.helpCodeFor(s.code, s.root), "inv.warehouses.cCode"); // the ⓘ of its label[for]
  assert.equal(U.helpCodeFor(s.active, s.root), "inv.warehouses.lActive"); // a checkbox inside its label
  assert.equal(U.helpCodeFor(s.qty, s.root), "sales.invoices.lines.dQty"); // a column of a grid
  assert.equal(U.helpCodeFor(s.city, s.root), "inv.warehouses"); // no help of its own: the screen's page
  assert.equal(U.helpCodeFor(null, s.root), "inv.warehouses"); // nothing focused
  const none = fakeScreen({ pageHelp: false });
  assert.equal(U.helpCodeFor(none.city, none.root), null); // no "?" shown: no page for this screen
  assert.equal(U.helpCodeFor(s.code, null), null); // no screen drawn
});

test("F1 inside a dialog: the help of its field, else the help of the screen", () => {
  const s = fakeScreen();
  const iconIn = { dataset: { help: "admin.roles.preview" } };
  const dlgLabel = { htmlFor: "dlg-x", querySelector: (q) => (q === ".help-i" ? iconIn : null) };
  const dialog = { querySelectorAll: (q) => (q === "label[for]" ? [dlgLabel] : []), querySelector: () => null };
  const inDialog = (id) => ({ id, dataset: {}, closest: (q) => (q === '[role="dialog"]' ? dialog : null) });
  assert.equal(U.f1Code(inDialog("dlg-x"), s.root), "admin.roles.preview");
  assert.equal(U.f1Code(inDialog("dlg-y"), s.root), "inv.warehouses"); // no help of its own: the screen's
  assert.equal(U.f1Code(s.code, s.root), "inv.warehouses.cCode"); // not in a dialog: as before
});

test("F1 is taken from the browser and opens the help of the focused field (not with Ctrl / Alt / Meta, once if held)", async () => {
  const listeners = {};
  const fetched = [];
  const targets = [];
  const s = fakeScreen();
  const before = { document: globalThis.document, fetch: globalThis.fetch };
  globalThis.document = {
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    querySelector: (sel) => (sel === "#view" ? s.root : null),
    activeElement: s.code,
    body: { classList: { add() {}, remove() {} }, insertAdjacentHTML() {} },
    getElementById: (id) => { targets.push(id); return null; },
  };
  const page = { screen: "inv.warehouses", items: [{ code: "inv.warehouses", title: "Warehouses", html: "" }, { code: "inv.warehouses.cCode", title: "Code", html: "" }] };
  globalThis.fetch = async (url) => {
    fetched.push(String(url));
    const data = String(url).includes("help/toc") ? { screens: [{ screen: "inv.warehouses", title: "Warehouses", sections: [] }] } : page;
    return { ok: true, status: 200, json: async () => data };
  };
  try {
    U.bindHelpUi();
    let prevented = 0;
    const press = (key, more = {}) => listeners.keydown.forEach((fn) => fn({ key, ...more, preventDefault: () => { prevented += 1; } }));
    const settled = async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r)); };
    press("a");
    for (const mod of ["ctrlKey", "altKey", "metaKey"]) press("F1", { [mod]: true });
    await settled();
    assert.equal(prevented, 0, "Ctrl+F1, Alt+F1, Meta+F1 are left alone");
    assert.deepEqual(fetched, []);
    press("F1", { repeat: true }); // a held key: no second panel
    await settled();
    assert.equal(prevented, 1);
    assert.deepEqual(fetched, []);
    press("F1");
    await settled();
    assert.equal(prevented, 2, "the browser's own help does not open");
    assert.ok(fetched.some((u) => u.includes("help/page/inv.warehouses")), fetched.join(", "));
    assert.deepEqual(targets, ["help-inv.warehouses.cCode"], "the panel opens at the help of the focused field");
  } finally {
    globalThis.document = before.document;
    globalThis.fetch = before.fetch;
  }
});
