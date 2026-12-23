// The shared helpers of static/js/core.js: the number parsing and rounding (the same as the server, decision 0004),
// the taxes of a supplier, t(), the escaping of the badges, the local date. Run from the PowerERP folder:
//   node --test tests/js/*.mjs
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = {
  ERP_I18N: {
    en: {
      "x.two": "{n} of {n}", "x.dollar": "Total: {v}", "x.missing": "{a} and {b}",
      "status.<b>": "<i>bold</i>", "common.yes": "Yes", "common.no": "No",
    },
    fr: {},
  },
  addEventListener() {},
};
globalThis.localStorage = { getItem: () => "en", setItem() {} };
const C = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);

// [typed, decimal_text(typed), decimal_text(typed, None), money(typed)] as powererp/core/values.py answers them
// (computed with the server's code: keep them in step with decision 0004)
const SERVER = [
  ["1,234.50", "1234.50", "1234.50", "1234.50"], ["1.234,50", "1234.50", "1234.50", "1234.50"], ["1,5", "1.5", "1.5", "1.50"],
  ["1 000,25", "1000.25", "1000.25", "1000.25"], ["$12.50", "12.50", "12.50", "12.50"], ["12,50 $", "12.50", "12.50", "12.50"],
  ["1 234.5", "1234.5", "1234.5", "1234.50"], ["1,234", "1.234", "1.234", "1.23"], ["1,234,567", "1234567", "1234567", "1234567.00"],
  ["1.2.3", "12.3", "12.3", "12.30"], ["-1,5", "-1.5", "-1.5", "-1.50"], ["1-2", "12", "12", "12.00"], ["--3", "-3", "-3", "-3.00"],
  ["abc", "0", null, "0.00"], ["", "0", null, "0.00"], [".5", ".5", ".5", "0.50"], ["1.", "1.", "1.", "1.00"], ["-", "0", null, "0.00"],
  ["-0.004", "-0.004", "-0.004", "0.00"], ["0.125", "0.125", "0.125", "0.13"], ["-0.125", "-0.125", "-0.125", "-0.13"],
  ["-2.345", "-2.345", "-2.345", "-2.35"], ["2.675", "2.675", "2.675", "2.68"], ["1.005", "1.005", "1.005", "1.01"],
  ["1e3", "13", "13", "13.00"], [" 7 ", "7", "7", "7.00"], ["12-34,5", "1234.5", "1234.5", "1234.50"],
  ["1.234.567,89", "1234567.89", "1234567.89", "1234567.89"], ["0,0001", "0.0001", "0.0001", "0.00"],
  ["-1.234,565", "-1234.565", "-1234.565", "-1234.57"],
  ["1.234,5,6", "12345.6", "12345.6", "12345.60"], ["1,234.5.6", "12345.6", "12345.6", "12345.60"], ["1.2,3.4,5", "1234.5", "1234.5", "1234.50"],
];
// [float, amount(float)] on the server
const SERVER_FLOATS = [
  [0.125, "0.13"], [-0.125, "-0.13"], [-2.345, "-2.35"], [2.675, "2.68"], [1.005, "1.01"], [0.7 * 0.15, "0.11"], [-(0.7 * 0.15), "-0.11"],
  [1.255, "1.26"], [-1.255, "-1.26"], [0, "0.00"], [-0.004, "0.00"], [1234567.895, "1234567.90"], [100 * 0.09975, "9.98"],
  [123.45 * 0.05, "6.17"], [123.45 * 0.09975, "12.31"],
  // numbers whose text has an exponent: no exception, the same digits as the server
  [1e21, "1000000000000000000000.00"], [-1e21, "-1000000000000000000000.00"], [1.2345678901234567e25, "12345678901234566000000000.00"],
  [123456789012345678901234, "123456789012345690000000.00"], [1e-7, "0.00"], [5e-9, "0.00"],
];

test("decimalText reads a typed number exactly as the server's decimal_text", () => {
  for (const [typed, withDefault, withNull] of SERVER) {
    assert.equal(C.decimalText(typed), withDefault, typed);
    assert.equal(C.decimalText(typed, null), withNull, typed);
  }
  assert.equal(C.decimalText(null), "0");
  assert.equal(C.decimalText(true), "0"); // "true": no digit
});

test("num: thousands and decimal separators, currency signs, the comma of Quebec", () => {
  const cases = { "1,234.50": 1234.5, "1.234,50": 1234.5, "1,5": 1.5, "1 000,25": 1000.25, "$12.50": 12.5, "12,50 $": 12.5,
    "-1,5": -1.5, "1,234,567": 1234567, "1,234": 1.234, "": 0, abc: 0, "-": 0 };
  for (const [typed, n] of Object.entries(cases)) assert.equal(C.num(typed), n, typed);
  assert.equal(C.num(12.5), 12.5);
  assert.equal(C.num(1e-7), 1e-7); // a number is used as it is (its text would be "1e-7")
  assert.equal(C.num(NaN), 0);
  assert.equal(C.num(Infinity), 0);
  assert.equal(C.num(null), 0);
  assert.equal(C.num(undefined), 0);
});

test("roundText / round2: half away from zero, like money() and amount() on the server", () => {
  for (const [typed, , , money] of SERVER) assert.equal(C.roundText(typed, 2), money, typed);
  for (const [v, amount] of SERVER_FLOATS) assert.equal(C.roundText(v, 2), amount, String(v));
  for (const [v, amount] of SERVER_FLOATS) assert.equal(C.round2(v), Number(amount), String(v));
  assert.ok(!Object.is(C.round2(-0.004), -0), "never a negative zero");
  assert.equal(C.roundText(-0.004, 2), "0.00");
  assert.equal(C.roundText(1.23456, 4), "1.2346");
  assert.equal(C.roundText(-1.5, 0), "-2");
  assert.equal(C.roundText(NaN, 2), "0.00");
  assert.equal(C.roundHalfUp("1,005", 2), 1.01);
});

test("money: rounded half up before it is formatted (Intl alone rounds 1.005 down)", () => {
  assert.equal(C.money(1.005), C.money(1.01));
  assert.equal(C.money(-0.125), C.money(-0.13));
  assert.equal(C.money("1,234.50"), C.money(1234.5));
  assert.equal(C.money("1 000,25"), C.money(1000.25));
});

test("the purchase taxes are the server's: core.js no longer calculates them (decision 0023)", () => {
  assert.equal(C.supplierTaxes, undefined);
  assert.equal(C.TAX_RATES, undefined);
});

test("t: every {name} is replaced, a value is inserted as is, a missing one is left", () => {
  assert.equal(C.t("x.two", { n: 3 }), "3 of 3");
  assert.equal(C.t("x.dollar", { v: "$& $1 $$" }), "Total: $& $1 $$");
  assert.equal(C.t("x.missing", { a: "A" }), "A and {b}");
  assert.equal(C.t("x.missing"), "{a} and {b}");
  assert.equal(C.t("no.such.key"), "no.such.key");
  assert.equal(C.t("x.dollar", { v: 0 }), "Total: 0");
});

test("esc and the badges escape what they show", () => {
  assert.equal(C.esc(`<a href="x" onclick='y'>&</a>`), "&lt;a href=&quot;x&quot; onclick=&#39;y&#39;&gt;&amp;&lt;/a&gt;");
  assert.equal(C.esc(null), "");
  assert.equal(C.esc(0), "0");
  const b = C.statusBadge('"><script>');
  assert.ok(!b.includes("<script>") && b.includes("&quot;&gt;&lt;script&gt;"), b);
  assert.ok(!C.sourceBadge("<x>").includes("<x>"));
  assert.equal(C.yesNo(true), '<span class="badge yes">Yes</span>');
  assert.equal(C.yesNo(false), '<span class="badge off">No</span>'); // neutral, not the red of .badge.no
  assert.equal(C.statusBadge("<b>"), '<span class="badge &lt;b&gt;">&lt;i&gt;bold&lt;/i&gt;</span>'); // the text too
});

test("localDate: the day in the user's time zone, not the UTC one", () => {
  // 23:30 local on Nov 29: toISOString would already give Nov 30 west of Greenwich
  const late = new Date(2026, 10, 29, 23, 30);
  assert.equal(C.localDate(late), "2026-11-29");
  assert.equal(C.localDate(new Date(2026, 0, 5, 0, 5)), "2026-01-05");
  assert.equal(C.localDaysAgo(6, new Date(2026, 2, 3, 23, 59)), "2026-02-25");
  assert.equal(C.localDaysAgo(0, late), "2026-11-29");
  assert.match(C.localDate(), /^\d{4}-\d{2}-\d{2}$/);
});

test("decimalShown: a decimal field left shows at least 2 decimals, with the separator of the language", () => {
  try {
    C.setLangValue("en");
    const en = [["0,38", "0.38"], ["4.2", "4.20"], ["12", "12.00"], ["0.3800", "0.38"], ["0.1234", "0.1234"], ["007.5", "7.50"],
      ["-0", "0.00"], ["-1,5", "-1.50"], ["$1,234.5", "1234.50"], ["", ""], [null, ""], ["abc", "abc"], [" 3 ", "3.00"]];
    for (const [typed, shown] of en) assert.equal(C.decimalShown(typed), shown, String(typed));
    C.setLangValue("fr");
    assert.equal(C.decimalShown("0.38"), "0,38");
    assert.equal(C.decimalShown("4,2"), "4,20");
    assert.equal(C.decimalShown(C.decimalShown("1234.5")), "1234,50"); // shown again: the same text
  } finally {
    C.setLangValue("en");
  }
  assert.ok(C.isDecimalField("dPrice1") && C.isDecimalField("dQty"));
  assert.ok(!C.isDecimalField("iSeq") && !C.isDecimalField("cCode") && !C.isDecimalField("date") && !C.isDecimalField(undefined));
});

test("fmtDateTime: a timestamp of the API with its offset keeps the company's wall clock (B-06); a count of 1 is singular (A-16)", () => {
  // 06:18 in the company's zone stays 06:18 whatever the browser's zone
  assert.match(C.fmtDateTime("2026-12-23T06:18:00-05:00"), /6:18/);
  assert.equal(C.fmtDateTime("2026-12-23T06:18:00-05:00"), C.fmtStamp("2026-12-23T06:18:00+09:00"));
  assert.equal(C.fmtDateTime(""), "—");
  assert.equal(C.pluralKey({ en: { "x.one": "{n} day" }, fr: {} }, "en", "x", { n: 1 }), "x.one");
  assert.equal(C.pluralKey({ en: { "x.one": "{n} day" }, fr: {} }, "en", "x", { n: 2 }), "x");
  assert.equal(C.pluralKey({ en: {}, fr: { "x.one": "{n} jour" } }, "fr", "x", { n: 0 }), "x.one");
});
