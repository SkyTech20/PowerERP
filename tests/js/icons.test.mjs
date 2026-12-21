// The line icons (static/js/icons.js, docs/decisions/0032): every menu entry names an icon that exists, no emoji is
// left as an icon, and icon() gives a decorative svg drawn with the text color. Also the theme picked (theme.js).
// Run from the PowerERP folder: node --test tests/js/*.mjs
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
const { ICONS, icon } = await import(pathToFileURL(join(STATIC, "js", "icons.js")).href);
const { MENU } = await import(pathToFileURL(join(STATIC, "js", "routes.js")).href);
const { preferredTheme, applyTheme, THEME_COLOR } = await import(pathToFileURL(join(STATIC, "js", "theme.js")).href);

test("every menu entry names an icon of icons.js", () => {
  const entries = MENU.filter((m) => !m.sep);
  assert.ok(entries.length > 10);
  for (const m of entries) assert.ok(m.icon in ICONS, `${m.k}: ${m.icon}`);
});

test("icon() gives a decorative svg on the 24 px grid, drawn with the text color", () => {
  const svg = icon("cart");
  assert.match(svg, /^<svg [^>]*viewBox="0 0 24 24"/);
  assert.match(svg, /aria-hidden="true"/);
  assert.match(svg, /stroke="currentColor"/);
  assert.match(svg, /fill="none"/);
  assert.match(svg, /stroke-width="1.8"/);
  assert.match(svg, /width="18" height="18"/);
  assert.match(icon("cart", 22), /width="22" height="22"/);
  assert.ok(svg.includes(`d="${ICONS.cart}"`));
  assert.equal(icon("no-such-icon"), "");
});

test("every icon is a path of the 24 px grid (only commands and numbers)", () => {
  for (const [name, d] of Object.entries(ICONS)) assert.match(d, /^[MmLlHhVvCcSsQqTtAaZz0-9 .,-]+$/, name);
});

test("the shell draws no emoji as an icon (index.html, the menu)", () => {
  const emoji = /[\p{Emoji_Presentation}\u2600-\u27BF\u25B6]/u; // 🔒 ⚙ ☰ ▶ (not ©)
  for (const f of ["index.html", "js/menu.js", "js/routes.js"]) {
    const src = readFileSync(join(STATIC, f), "utf-8");
    assert.ok(!emoji.test(src), `${f}: ${src.match(emoji)?.[0]}`);
  }
});

test("theme: the user's choice wins; none (or anything else stored) follows the system", () => {
  assert.equal(preferredTheme("light", true), "light");
  assert.equal(preferredTheme("dark", false), "dark");
  assert.equal(preferredTheme(null, true), "dark");
  assert.equal(preferredTheme(null, false), "light");
  assert.equal(preferredTheme("purple", true), "dark");
  assert.equal(preferredTheme("", false), "light");
});

test("theme: the browser bar color follows the theme, the same in theme.js, index.html's head script and --surface", () => {
  const meta = { content: "", setAttribute(k, v) { this[k] = v; } };
  const root = { dataset: {} };
  const saved = globalThis.document;
  globalThis.document = { documentElement: root, querySelectorAll: () => [], querySelector: (s) => (s === 'meta[name="theme-color"]' ? meta : null) };
  try {
    applyTheme("dark");
    assert.equal(root.dataset.theme, "dark");
    assert.equal(meta.content, THEME_COLOR.dark);
    applyTheme("light");
    assert.equal(meta.content, THEME_COLOR.light);
  } finally {
    globalThis.document = saved;
  }
  const html = readFileSync(join(STATIC, "index.html"), "utf-8");
  const head = html.slice(0, html.indexOf("</head>"));
  assert.ok(head.indexOf('name="theme-color"') < head.indexOf("<script>"), "the meta comes before the script that sets it");
  assert.ok(head.includes(`theme === "dark" ? "${THEME_COLOR.dark}" : "${THEME_COLOR.light}"`));
  const css = readFileSync(join(STATIC, "styles.css"), "utf-8");
  const surface = (block) => css.slice(css.indexOf(block)).match(/--surface:\s*(#[0-9A-Fa-f]{6})/)[1].toUpperCase();
  assert.equal(surface(":root {"), THEME_COLOR.light);
  assert.equal(surface('html[data-theme="dark"] {'), THEME_COLOR.dark);
});

// The screens draw their buttons, warnings and marks with icon() too (PR 2 of the redesign). Kept on purpose: the
// arrows of a sentence ("Draft → Approved"), the minus sign of a number, and the ⚠ of a lookup's <option> text
// (an option cannot hold an svg).
test("the screens draw no emoji or symbol glyph as an icon (static/js, comments aside)", () => {
  const glyph = /[\p{Emoji_Presentation}\u{1F300}-\u{1FAFF}\u2600-\u27BF\u25B2-\u25BF\u24D8\uFF0B\u2315\u21BA\u2B07]/gu; // ⚙ ⚠ ✕ ✓ ★ ▸ ▲ ⓘ ＋ ⌕ ↺ ⬇ 👁 🗑
  const allowed = { "lookups.js": ["⚠"] };
  const walk = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((d) => (d.isDirectory() ? walk(join(dir, d.name)) : d.name.endsWith(".js") ? [join(dir, d.name)] : []));
  for (const p of walk(join(STATIC, "js"))) {
    const code = readFileSync(p, "utf-8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "").replace(/\s\/\/ .*$/gm, "");
    const name = p.slice(join(STATIC, "js").length + 1).split("\\").join("/");
    const found = (code.match(glyph) || []).filter((g) => !(allowed[name.split("/").pop()] || []).includes(g));
    assert.deepEqual(found, [], name);
  }
});

test("the texts (static/i18n*.js) hold no emoji or symbol glyph used as an icon", () => {
  const glyph = /[\p{Emoji_Presentation}\u{1F300}-\u{1FAFF}\u2600-\u27BF\u25B2-\u25BF\u24D8\uFF0B\u2315\u21BA\u2B07]/gu;
  for (const f of files) assert.deepEqual(readFileSync(join(STATIC, f), "utf-8").match(glyph) || [], [], f);
});
