// The generic lists (docs/decisions/0032, PR 3): the CSV built in the browser (static/js/csv.js) and the numbered pager
// (static/js/pager.js). Run from the PowerERP folder: node --test tests/js/*.mjs
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = {
  ERP_I18N: {
    en: {
      "common.page": "Page {p} of {n}", "common.goPage": "Page {p}", "common.prevPage": "Previous page",
      "common.nextPage": "Next page", "common.pagination": "Pages of the list",
    },
    fr: {},
  },
  addEventListener() {},
};
globalThis.localStorage = { getItem: () => "en", setItem() {} };
const CSV = await import(pathToFileURL(join(STATIC, "js", "csv.js")).href);
const P = await import(pathToFileURL(join(STATIC, "js", "pager.js")).href);

test("csv: the file starts with the UTF-8 BOM, comma separated, CRLF lines", () => {
  const text = CSV.csvText([["Code", "Name"], ["A1", "Café"]]);
  assert.equal(text, "\uFEFFCode,Name\r\nA1,Café\r\n");
  assert.equal(text.charCodeAt(0), 0xfeff);
});

test("csv: a cell with a comma, a quote, a line break or edge spaces is quoted, quotes doubled", () => {
  assert.equal(CSV.csvCell("a,b"), '"a,b"');
  assert.equal(CSV.csvCell('15" pipe'), '"15"" pipe"');
  assert.equal(CSV.csvCell("two\nlines"), '"two\nlines"');
  assert.equal(CSV.csvCell(" lead"), '" lead"');
  assert.equal(CSV.csvCell("plain"), "plain");
  assert.equal(CSV.csvCell(null), "");
  assert.equal(CSV.csvCell(undefined), "");
  assert.equal(CSV.csvCell(0), "0");
});

test("csv: = + - @ tab: prefixed with ' unless the whole value is a number", () => {
  assert.equal(CSV.csvCell("=SUM(A1:A2)"), "'=SUM(A1:A2)");
  assert.equal(CSV.csvCell("+cmd"), "'+cmd");
  assert.equal(CSV.csvCell("@cmd"), "'@cmd");
  assert.equal(CSV.csvCell("\tx"), "'\tx");
  assert.equal(CSV.csvCell("-cmd"), "'-cmd");
  assert.equal(CSV.csvCell("-2+3"), "'-2+3");
  assert.equal(CSV.csvCell("-1+cmd|' /C calc'!A0"), "'-1+cmd|' /C calc'!A0");
  assert.equal(CSV.csvCell("-"), "'-");
  // numbers as money() / fmtInt() write them, in English and in French (narrow no-break spaces)
  assert.equal(CSV.csvCell("-12.50"), "-12.50");
  assert.equal(CSV.csvCell("-1,234.50"), '"-1,234.50"');
  assert.equal(CSV.csvCell("+5 %"), "+5 %");
  const n = (l, v, o) => new Intl.NumberFormat(l, o).format(v);
  for (const l of ["en-CA", "fr-CA"]) {
    for (const currency of ["CAD", "USD", "EUR"]) {
      const s = n(l, -1234.5, { style: "currency", currency });
      assert.ok(CSV.PLAIN_NUMBER.test(s), `${l} ${currency} ${JSON.stringify(s)}`);
      assert.ok(!CSV.csvCell(s).includes("'"), s);
    }
    assert.ok(CSV.PLAIN_NUMBER.test(n(l, -1234567)), l);
  }
  assert.equal(CSV.csvCell("-1\u202f234,50\u00a0$"), "\"-1\u202f234,50\u00a0$\""); // quoted for its comma, not prefixed
});

test("csv: the HTML of a cell becomes its text (tags, icons, entities)", () => {
  const badge = '<span class="badge Posted">Posted</span>';
  assert.equal(CSV.stripHtml(badge), "Posted");
  const icon = '<span class="badge yes"><svg class="ico" viewBox="0 0 24 24"><path d="M5 12l5 5L20 7"/></svg> Yes</span>';
  assert.equal(CSV.stripHtml(icon), "Yes");
  assert.equal(CSV.stripHtml("Smith &amp; Sons &lt;QC&gt; &quot;A&quot; &#39;b&#39; &#x2014; &nbsp;x"), "Smith & Sons <QC> \"A\" 'b' \u2014 x");
  assert.equal(CSV.stripHtml("<b>PO-1</b><div class=\"muted\">Acme</div>"), "PO-1 Acme");
  assert.equal(CSV.stripHtml("a<br>b"), "a b");
  assert.equal(CSV.stripHtml(null), "");
  assert.equal(CSV.stripHtml("&unknown;"), "&unknown;");
});

test("csv: the rows of a list are its headers and its cells as shown, without HTML", () => {
  const columns = [
    { f: "cCode", l: "f.code" },
    { f: "cStatus", l: "f.status", fmt: (v) => `<span class="badge ${v}">${v === "P" ? "Posted" : "Draft"}</span>` },
    { f: "dTotal", l: "f.total", fmt: (v, r) => `${v} ${r.cCur}` },
    { f: "cNotes", l: "f.notes" },
  ];
  const items = [{ cCode: "PO-1", cStatus: "P", dTotal: "12.50", cCur: "CAD", cNotes: null }];
  const rows = CSV.listRows(columns, items, (c) => c.l.toUpperCase());
  assert.deepEqual(rows, [["F.CODE", "F.STATUS", "F.TOTAL", "F.NOTES"], ["PO-1", "Posted", "12.50 CAD", ""]]);
  assert.equal(CSV.csvText(rows), "\uFEFFF.CODE,F.STATUS,F.TOTAL,F.NOTES\r\nPO-1,Posted,12.50 CAD,\r\n");
});

test("pager: the pages shown, first and last always, at most 7 items", () => {
  assert.deepEqual(P.pageItems(1, 1), [1]);
  assert.deepEqual(P.pageItems(1, 0), [1]);
  assert.deepEqual(P.pageItems(2, 7), [1, 2, 3, 4, 5, 6, 7]);
  assert.deepEqual(P.pageItems(1, 32), [1, 2, 3, 4, 5, "…", 32]);
  assert.deepEqual(P.pageItems(4, 32), [1, 2, 3, 4, 5, "…", 32]);
  assert.deepEqual(P.pageItems(5, 32), [1, "…", 4, 5, 6, "…", 32]);
  assert.deepEqual(P.pageItems(29, 32), [1, "…", 28, 29, 30, 31, 32]);
  assert.deepEqual(P.pageItems(32, 32), [1, "…", 28, 29, 30, 31, 32]);
  for (let p = 1; p <= 40; p++) assert.ok(P.pageItems(p, 40).length <= 7, String(p));
});

test("pager: the current page is marked, prev/next are icons with a translated label and disabled at the ends", () => {
  const html = P.pagerHtml(1, 3);
  assert.match(html, /<nav class="pager" aria-label="Pages of the list">/);
  assert.match(html, /<span class="pager-info">Page 1 of 3<\/span>/);
  assert.match(html, /data-page="1" aria-label="Page 1" aria-current="page">1</);
  assert.equal((html.match(/aria-current/g) || []).length, 1);
  assert.match(html, /data-page="0" aria-label="Previous page" disabled><svg/);
  assert.match(html, /data-page="2" aria-label="Next page" ><svg/);
  assert.match(P.pagerHtml(3, 3), /data-page="4" aria-label="Next page" disabled>/);
  assert.match(P.pagerHtml(10, 32), /<span class="pg-gap" aria-hidden="true">…<\/span>/);
});

test("cards: the title and at most 4 fields; R.cardFields chooses them; the title is never repeated", async () => {
  const { cardLayout, cardTitleOf } = await import(pathToFileURL(join(STATIC, "js", "cards.js")).href);
  const columns = ["a", "b", "c", "d", "e", "f", "g"].map((f) => ({ f }));
  assert.deepEqual(cardLayout({ columns }), { title: "a", fields: ["b", "c", "d", "e"], titleOr: null });
  assert.deepEqual(cardLayout({ columns: columns.slice(0, 3) }), { title: "a", fields: ["b", "c"], titleOr: null });
  assert.deepEqual(cardLayout({ columns, cardFields: ["g", "c", "e", "b"] }), { title: "a", fields: ["g", "c", "e", "b"], titleOr: null });
  // the title, an unknown field or a repeat in cardFields is dropped; never more than 4
  assert.deepEqual(cardLayout({ columns, cardFields: ["a", "x", "c", "c", "d", "e", "f", "g"] }), { title: "a", fields: ["c", "d", "e", "f"], titleOr: null });
  // cardTitle: another column is the title, and is not among the fields
  assert.deepEqual(cardLayout({ columns, cardTitle: "b" }), { title: "b", fields: ["a", "c", "d", "e"], titleOr: null });
  assert.deepEqual(cardLayout({ columns, cardTitle: "b", cardFields: ["b", "g"] }), { title: "b", fields: ["g"], titleOr: null });
  // cardTitleOr: the column that titles a row whose title is empty (a draft sales invoice: its draft number)
  const inv = cardLayout({ columns, cardTitle: "c", cardTitleOr: "a", cardFields: ["b", "d"] });
  assert.deepEqual(inv, { title: "c", fields: ["b", "d"], titleOr: "a" });
  assert.equal(cardTitleOf(inv, { c: "INV-7", a: 12 }), "c");
  assert.equal(cardTitleOf(inv, { c: "", a: 12 }), "a");
  assert.equal(cardTitleOf(inv, { c: null, a: 12 }), "a");
  assert.equal(cardLayout({ columns, cardTitleOr: "b" }).titleOr, null); // one of the fields: never a title
});
