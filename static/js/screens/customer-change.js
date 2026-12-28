/* PowerERP: Sales: another customer on a draft invoice or quote (docs/decisions/0050). The server prices the lines again
   for the new customer and says what it did (customerChange of the answer of calc / save): shown here in words. */
import { decimalShown, esc, t } from "../core.js";

const priceOf = (x) => (x && x.dPrice !== "" && x.dPrice != null
  ? decimalShown(x.dPrice) + (Number(x.dDiscountPct) ? ` (-${decimalShown(x.dDiscountPct)} %)` : "") : "—");
const samePrice = (r) => priceOf(r.before) === priceOf(r.after);

// The header fields a customer gives, and their names on the screen
const HEADER = {
  cShipTo: "sales.inv.cShipTo", cTaxGroup: "sales.f.cTaxGroup", cWarehouse: "sales.f.cWarehouse", cLang: "sales.f.cLang",
  cTermCode: "f.cTermCode", cTermDesc: "f.cTermDesc", cContactUid: "qt.f.cContactUid",
};
const str = (v) => (v == null ? "" : String(v));
export const headerOf = (m) => Object.fromEntries(Object.keys(HEADER).map((f) => [f, str(m[f])]));
// The change with the header fields replaced on the screen (before: headerOf() of the old customer), when the server
// has none to list: a document not saved yet
export function withHeader(c, before, after) {
  if (!before || (c.header || []).length) return c;
  const header = Object.keys(HEADER).filter((f) => f in after && before[f] !== str(after[f])).map((f) => ({ cField: f, before: before[f], after: str(after[f]) }));
  return { ...c, header };
}
const shownHeader = (h) => {
  const name = t(HEADER[h.cField] || h.cField);
  if (h.cField === "cContactUid") return name; // an internal number
  return `${name} ${h.before || "—"} → ${h.after || "—"}`;
};
const discount = (x) => Number(x && x.dDiscountPct) || 0;

// The change in groups: the lines priced again, those without a price (one must be typed) and those kept as typed
export function customerChangeLines(c) {
  const of = (action) => ((c && c.lines) || []).filter((r) => r.cAction === action);
  const named = (r) => t("sales.cc.line", { n: r.iLine, p: r.cProduct });
  return {
    repriced: of("repriced").map((r) => `${named(r)} ${priceOf(r.before)}${samePrice(r) ? "" : ` → ${priceOf(r.after)}`}`),
    noPrice: of("no_price").map((r) => `${named(r)} (${priceOf(r.before)} ${c.cCurrencyFrom})`),
    // a discount is replaced with its price, one typed by hand too: named on its own
    discounts: ((c && c.lines) || []).filter((r) => r.cAction !== "kept" && discount(r.before) && discount(r.before) !== discount(r.after))
      .map((r) => `${named(r)} ${decimalShown(r.before.dDiscountPct)} % → ${discount(r.after) ? decimalShown(r.after.dDiscountPct) : "0"} %`),
    header: ((c && c.header) || []).map(shownHeader),
    kept: of("kept").map((r) => `${named(r)} ${priceOf(r.before)}`),
  };
}

// The notice of the screen ("": nothing to say)
export function customerChangeHtml(c) {
  if (!c) return "";
  const { repriced, noPrice, kept, discounts, header } = customerChangeLines(c);
  const from = c.cCurrencyFrom, to = c.cCurrencyTo;
  const part = (key, list) => (list.length ? `<p><b>${esc(t(key, { c: to }))}</b> ${esc(list.join("; "))}</p>` : "");
  return `<div class="alert warn" role="status" data-customer-change><div>
    <p>${esc(t(from && from !== to ? "sales.cc.titleCurrency" : "sales.cc.title", { a: c.cFrom, b: c.cTo, from, to }))}</p>
    ${part("sales.cc.noPrice", noPrice)}${part("sales.cc.kept", kept)}${part("sales.cc.repriced", repriced)}${part("sales.cc.discounts", discounts)}${part("sales.cc.header", header)}</div></div>`;
}

// The same in one line, for the toast
export function customerChangeText(c) {
  const { repriced, noPrice, kept } = customerChangeLines(c);
  return t("sales.cc.toast", { b: c.cTo, r: repriced.length, k: kept.length, n: noPrice.length });
}
