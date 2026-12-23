// PowerERP is SaaS only (docs/decisions/0044-saas-only.md, UI test A-07): System settings shows the company profile
// only; no screen calls the removed routes (GET /api/demo, POST /api/reset, POST /api/clear).
// Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
const HELP = join(STATIC, "..", "help");

function jsFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? jsFiles(join(dir, e.name)) : e.name.endsWith(".js") ? [join(dir, e.name)] : []);
}

test("no screen calls the removed demo / reset / clear routes", () => {
  const calls = /api\(\s*["'`](demo|reset|clear)["'`]|run\(\s*["'`](reset|clear)["'`]/;
  const found = jsFiles(join(STATIC, "js")).filter((f) => calls.test(readFileSync(f, "utf-8")));
  assert.deepEqual(found, []);
});

test("System settings draws the company profile only: no demo data, no Clear all data", () => {
  const src = readFileSync(join(STATIC, "js", "screens", "settings.js"), "utf-8");
  for (const gone of ["resetBtn", "clearBtn", "demoScenario", "dash.reset", "dash.clear", "sys.clear.help", "sys.scenario"]) {
    assert.ok(!src.includes(gone), gone);
  }
  assert.match(src, /companyCard\(company\)/);
});

test("the help of System settings no longer documents the demo data nor the clear", () => {
  for (const lang of ["en", "fr"]) {
    const page = readFileSync(join(HELP, lang, "admin.settings.md"), "utf-8");
    assert.ok(!/\{#admin\.settings\.(demo|scenario|clear)\}/.test(page), lang);
  }
});

test("the onboarding explains the 409 demo_needs_empty_company in English and French", () => {
  const src = readFileSync(join(STATIC, "i18n-onboarding.js"), "utf-8");
  const [en, fr] = src.split("Object.assign(I.fr");
  assert.match(en, /"err\.demo_needs_empty_company": ".*A clean company/);
  assert.match(fr, /"err\.demo_needs_empty_company": ".*Une entreprise vide/);
});
