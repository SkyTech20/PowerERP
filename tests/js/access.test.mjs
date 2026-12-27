// Access levels of the Roles screen (static/js/access.js) and its record scope (static/js/screens/roles.js). Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
const A = await import(pathToFileURL(join(STATIC, "js", "access.js")).href);

const CRUD = ["view", "create", "edit", "delete"];
const INVOICES = [...CRUD, "post", "credit", "print"];

test("levels give the expected actions", () => {
  assert.deepEqual(A.actionsOf("view", INVOICES), ["view", "print"]);
  assert.deepEqual(A.actionsOf("edit", INVOICES), ["view", "create", "edit", "print"]);
  assert.deepEqual(A.actionsOf("full", INVOICES), INVOICES);
  assert.deepEqual(A.actionsOf("none", INVOICES), []);
});

test("a screen offers only the levels that differ", () => {
  assert.deepEqual(A.levelsOf(["view"]), ["none", "view"]);
  assert.deepEqual(A.levelsOf(["view", "create_po"]), ["none", "view", "full"]);
  assert.deepEqual(A.levelsOf(CRUD), ["none", "view", "edit", "full"]);
});

test("level of a set of actions", () => {
  assert.equal(A.levelOf([], CRUD), "none");
  assert.equal(A.levelOf(["view"], CRUD), "view");
  assert.equal(A.levelOf(["edit", "view", "create"], CRUD), "edit");
  assert.equal(A.levelOf(CRUD, CRUD), "full");
  assert.equal(A.levelOf(["view", "delete"], CRUD), "custom");
  assert.equal(A.levelOf([...CRUD, "post", "print"], INVOICES), "custom"); // no credit note
  assert.equal(A.levelOf(["view"], ["view"]), "view"); // view-only screen: view is also full
  assert.equal(A.levelOf(["view", "create_po"], ["view", "create_po"]), "full");
});

test("an action brings its view, no view takes every action", () => {
  assert.deepEqual(A.toggleAction([], "post", true).sort(), ["post", "view"]);
  assert.deepEqual(A.toggleAction(["view", "post"], "view", false), []);
  assert.deepEqual(A.toggleAction(["view", "post"], "post", false), ["view"]);
});

test("permissions <-> map, and the summary of a module", () => {
  const catalog = [{ cScreen: "s.a", actions: CRUD }, { cScreen: "s.b", actions: ["view"] }];
  const map = A.byScreen(["s.b:view", "s.a:edit", "s.a:view"]);
  assert.deepEqual(A.toPermissions(map, catalog), ["s.a:view", "s.a:edit", "s.b:view"]);
  assert.deepEqual(A.moduleSummary({}, catalog), { level: "none" });
  assert.deepEqual(A.moduleSummary({ "s.a": CRUD, "s.b": ["view"] }, catalog), { level: "full" });
  assert.deepEqual(A.moduleSummary(map, catalog), { open: 2, total: 2 });
});

// ------------------------------------------------------------------ the record scope of a role, on the real screen
// A small page: an element exists only while its id is in the HTML drawn, with the value that HTML gives it.
globalThis.window = { addEventListener() {}, removeEventListener() {}, dispatchEvent() {} };
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { hash: "#/", href: "http://x/#/", pathname: "/", search: "" };
const i18n = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (b === "i18n.js") - (a === "i18n.js") || a.localeCompare(b));
for (const f of i18n) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });

let page = "";
let drawn = new Map();
const plain = (more) => ({ dataset: {}, style: {}, classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, removeAttribute() {}, appendChild() {}, remove() {}, focus() {},
  on: {}, addEventListener(type, fn) { this.on[type] = fn; }, querySelector: () => null, querySelectorAll: () => [], ...more });
const viewEl = plain({ firstElementChild: null });
Object.defineProperty(viewEl, "innerHTML", { get: () => page, set: (h) => { page = h; drawn = new Map(); } }); // a spread would lose the accessor
function find(sel) {
  if (sel === "#view") return viewEl;
  if (!sel.startsWith("#")) return plain();
  const id = sel.slice(1);
  const m = page.match(new RegExp(`<(\\w+)[^>]*\\bid="${id}"[^>]*>`));
  if (!m) return id === "toasts" || id === "toast" ? plain() : null;
  if (!drawn.has(id)) {
    const [tag, name] = m;
    let value = (tag.match(/\bvalue="([^"]*)"/) || [])[1] || "";
    if (name === "select") {
      const options = page.slice(m.index).split("</select>")[0].match(/<option[^>]*>/g) || [];
      value = ((options.find((o) => / selected/.test(o)) || options[0] || "").match(/value="([^"]*)"/) || [])[1] || "";
    }
    drawn.set(id, plain({ value, checked: / checked/.test(tag), disabled: / disabled/.test(tag), textContent: page.slice(m.index + tag.length).split("<")[0] }));
  }
  return drawn.get(id);
}
globalThis.document = { querySelector: find, querySelectorAll: () => [], getElementById: (id) => find("#" + id), addEventListener() {}, removeEventListener() {},
  createElement: () => plain(), body: plain(), head: plain(), documentElement: plain({ getAttribute: () => "light" }), activeElement: null };

const CATALOG = [{ cScreen: "sales.customers", cModule: "sales", actions: CRUD }];
const roleOf = (cCode, cRecordScope, more = {}) => ({ cCode, cDescFR: cCode, cDescEN: cCode, lActive: true, lAdmin: false, cRecordScope, permissions: ["sales.customers:view"], users: [], ...more });
const stored = { "api/permissions": CATALOG, "api/v1/roles/presets": [{ cPreset: "manager", cDescFR: "Directeur", cDescEN: "Manager", cRecordScope: "team", permissions: [] }],
  "api/roles": { items: [roleOf("CHEF", "team")] }, "api/roles/CHEF": roleOf("CHEF", "team"), "api/roles/ADMIN": roleOf("ADMIN", "all", { lAdmin: true }),
  "api/roles/CHEF/history": [{ dAt: "2026-12-01T10:00:00Z", cUser: "admin", cChange: "updated", details: { cRecordScope: ["own", "team"], cDescEN: ["Old", "New"] } }] };
const writes = [];
globalThis.fetch = async (url, opts = {}) => {
  if (opts.method && opts.method !== "GET") writes.push({ url: String(url), method: opts.method, body: JSON.parse(opts.body) });
  const data = String(url).includes("help/") ? { screens: [] } : stored[url] || roleOf("X", "own");
  return { ok: true, status: 200, json: async () => structuredClone(data) }; // a fresh copy, like a real answer
};
const core = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);
const RL = await import(pathToFileURL(join(STATIC, "js", "screens", "roles.js")).href);
const openRole = async (code) => { const v = RL.roleFormView(code); await v.load(); v.render(); return v; };
const choose = async (sel, value) => { const e = find(sel); e.value = value; await e.on.change(); };
const save = async () => { writes.length = 0; await find("#rlSave").on.click(); assert.equal(writes.length, 1); return writes[0]; };

test("record scope: the stored value is shown with its explanation, which follows the choice", async () => {
  await openRole("CHEF");
  assert.equal(find("#rlScope").value, "team");
  assert.equal(find("#rlScope").disabled, false);
  assert.equal(find("#rlScopeNote").textContent, core.esc(core.t("rl.scope.team.help")));
  await choose("#rlScope", "all");
  assert.equal(find("#rlScopeNote").textContent, core.t("rl.scope.all.help"));
  for (const l of ["en", "fr"]) for (const s of RL.SCOPES) for (const k of [`rl.scope.${s}`, `rl.scope.${s}.help`]) assert.ok(window.ERP_I18N[l][k], `${l} ${k}`);
});

test("record scope: a save keeps the stored value when it is untouched and sends the one chosen", async () => {
  await openRole("CHEF");
  assert.deepEqual([(await save()).body.cRecordScope, writes[0].method, writes[0].url], ["team", "PUT", "api/roles/CHEF"]);
  const v = await openRole("CHEF");
  await choose("#rlScope", "all");
  v.keep(); v.render(); // a redraw (another tab, a level) keeps the choice
  assert.equal(find("#rlScope").value, "all");
  assert.equal((await save()).body.cRecordScope, "all");
});

test("record scope: hidden for an administrator role", async () => {
  await openRole("ADMIN");
  assert.ok(find("#rlDescFR"), "the form is drawn");
  assert.equal(find("#rlScope"), null);
  assert.equal(find("#rlScopeNote"), null);
  // the screen offers no save for it (the server refuses one: admin_role); its body would still hold an accepted scope
  assert.equal(find("#rlSave"), null);
  assert.equal(RL.roleBody(stored["api/roles/ADMIN"], [], false).cRecordScope, "all");
});

test("record scope: a new role starts with own, takes the one of the role copied or of the preset", async () => {
  await openRole("");
  assert.equal(find("#rlScope").value, "own");
  await choose("#rlCopy", "CHEF");
  assert.equal(find("#rlScope").value, "team");
  const { method, body } = await save();
  assert.deepEqual([method, body.cCopyFrom, body.cRecordScope], ["POST", "CHEF", "team"]);
  await openRole("");
  await choose("#rlPreset", "manager");
  assert.equal(find("#rlScope").value, "team");
  assert.equal((await save()).body.cRecordScope, "team");
});

test("record scope: the history names the field and its values, in both languages", async () => {
  const tab = plain({ dataset: { tab: "history" } });
  const all = document.querySelectorAll;
  const was = core.lang;
  document.querySelectorAll = (sel) => (sel === "[data-tab]" ? [tab] : []);
  try {
    for (const [l, line] of [["en", "Records seen: “Own (theirs and unassigned)” → “Team (+ their teams"], ["fr", "Dossiers visibles: “Les siens (et non assignés)” → “Équipe (+ ceux de ses équipes)”"]]) {
      core.setLangValue(l);
      await openRole("CHEF");
      await tab.on.click({ preventDefault() {} });
      assert.ok(page.includes(line), `${l}: ${line}`);
      assert.ok(page.includes("“Old” → “New”"), "the other fields as before");
      assert.ok(!page.includes("f.cRecordScope"));
    }
  } finally { document.querySelectorAll = all; core.setLangValue(was); }
});
