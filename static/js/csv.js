/* PowerERP: A CSV file built in the browser (the Export CSV of the generic lists, docs/decisions/0032).
   A leaf module: it imports nothing. UTF-8 with a BOM (Excel then reads the accents), comma separator, CRLF lines,
   a cell quoted when it holds a comma, a quote, a line break or a leading/trailing space. */

const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

// The text of an HTML fragment as a list cell shows it: tags dropped (an icon's svg has no text), entities decoded,
// spaces collapsed. A <br> or a block (div, p, li) is a space, so two lines of a cell do not run together.
export function stripHtml(html) {
  return String(html == null ? "" : html)
    .replace(/<(script|style)[^>]*>[\s\S]*?<\/\1>/gi, "")
    .replace(/<br\s*\/?>|<\/?(div|p|li|td|tr)\b[^>]*>/gi, " ")
    .replace(/<[^>]*>/g, "")
    .replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => {
      if (e[0] === "#") {
        const n = e[1] === "x" || e[1] === "X" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
        return Number.isFinite(n) && n <= 0x10ffff ? String.fromCodePoint(n) : m;
      }
      return Object.prototype.hasOwnProperty.call(ENTITIES, e.toLowerCase()) ? ENTITIES[e.toLowerCase()] : m;
    })
    .replace(/[\s\u00a0]+/g, " ")
    .trim();
}

// A value that is only a number as the screens write it (money() and fmtInt() in English and French): a sign, a
// currency before ("-$1,234.50", "-US$0.50") or after ("-1 234,50 $", "1 234,50 $ US", "5 %"), digits with "," "."
// and spaces (\s also matches the no-break and narrow no-break spaces of the French formats)
export const PLAIN_NUMBER = /^[-+]?(?:[A-Z]{0,2}[$€£])?(?:\d[\d\s.,]*|[.,]\d[\d\s.,]*)(?:\s?[$€£%](?:\s?[A-Z]{2})?)?$/;

// One cell. A value starting with = + - @ a tab or a carriage return, which a spreadsheet could run as a formula
// ("-2+3", "-1+cmd|' /C calc'!A0"), gets a leading apostrophe, unless the whole value is a number ("-12.50").
export function csvCell(v) {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s) && !PLAIN_NUMBER.test(s)) s = "'" + s;
  return /[",\r\n]|^\s|\s$/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

// The whole file: rows of cells (the first one the headers), with the BOM
export function csvText(rows) {
  return "\uFEFF" + rows.map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

// The rows of a list as the screen shows them: the headers (header(column): the translated title), then one row per
// item, each cell the column's fmt (its HTML as text) or the raw value. columns: [{ f, fmt?(value, item) }].
export function listRows(columns, items, header) {
  return [columns.map((c) => header(c)), ...items.map((r) => columns.map((c) => (c.fmt ? stripHtml(c.fmt(r[c.f], r)) : r[c.f] == null ? "" : String(r[c.f]))))];
}

// Saves the text as a file (browser only)
export function downloadText(name, text, type = "text/csv;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
