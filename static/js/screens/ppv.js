/* PowerERP: Accounts Payable > Purchase price variance (docs/decisions/0025). What the posted supplier invoices billed
   at another price than their receptions put in the stock: the part the stock still on hand absorbed in its average
   cost, and the variance of the goods already gone (or of a standard-cost product), for the accounting. Read only;
   the period is the invoice date.
   Second section, the stock value variances (docs/decisions/0048): what the movements of the period are worth and the
   stock value did not take (standard cost, negative stock, a change of the standard cost or of the costing method). */
import { $, api, decimalShown, enc, esc, lang, localDate, localDaysAgo, money, onDateFilter, reloadKeepingFocus, t } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupOptions, lookupRows } from "../lookups.js";
import { canOpen } from "../routes.js";
import { navGuard } from "../state.js";
import { pageHead } from "../views.js";

const SCREEN = "ap.ppv";

// The query of the report (and of its export): the filters that are set
export function ppvQuery(st, extra = {}) {
  return Object.entries({ from: st.from, to: st.to, supplier: st.supplier, ...extra })
    .filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${k}=${enc(v)}`).join("&");
}

// The rows of the report as table lines (an invoice opens when the user may)
export function ppvRowsHtml(items) {
  const link = (path, label) => (canOpen(path) ? `<a href="#${path}">${esc(label)}</a>` : esc(label));
  return items.map((r) => `<tr><td class="nowrap">${esc(r.dDateFacture)}</td>
    <td>${link(`/invoices/${enc(r.iInvoice)}`, r.cNoFacture || String(r.iInvoice))}</td><td>${esc(r.cNoFourn)}</td>
    <td>${esc(r.cReception)}-${esc(r.iReceptionLine)}</td><td>${esc(r.cProduct)}${r.cCostMethod === "std" ? ` <span class="badge">${esc(t("o.cost.std"))}</span>` : ""}</td>
    <td class="num">${esc(r.dQty)}</td><td class="num">${esc(decimalShown(r.dBookedUnitCost))}</td><td class="num">${esc(decimalShown(r.dInvoiceUnitCost))}</td>
    <td class="num">${esc(money(r.dTotalDiff))}</td><td class="num">${esc(money(r.dStockAmount))}</td><td class="num"><b>${esc(money(r.dAmount))}</b></td>
    <td>${esc([r.cGL, r.cCC1, r.cCC2].filter(Boolean).join(" · "))}</td></tr>`).join("");
}

export const VARIANCE_KINDS = ["standard_price", "negative_stock", "standard_change", "method_change"];

// The query of the stock value variances: the period of the report and their reason (no supplier: a movement has none)
export function svvQuery(st, extra = {}) {
  return ppvQuery({ from: st.from, to: st.to, supplier: "" }, { kind: st.kind, ...extra });
}

// The rows of the stock value variances (a change of the product has no movement and no document)
export function svvRowsHtml(items) {
  const link = (path, label) => (canOpen(path) ? `<a href="#${path}">${esc(label)}</a>` : esc(label));
  return items.map((r) => {
    const doc = r.iMovement === "" ? "" : `${t("o.doc." + r.cDocType)}${r.cDocNo ? " " + r.cDocNo : ""} · #${r.iMovement}`;
    return `<tr><td class="nowrap">${esc(r.dDate)}</td><td>${esc(t("svv.kind." + r.cKind))}</td>
    <td>${link(`/inv/items/${enc(r.cProduct)}`, r.cProduct)}</td><td>${doc ? link(`/inv/movements/${enc(r.iMovement)}`, doc) : ""}</td>
    <td class="num">${esc(r.dQty)}</td><td class="num">${esc(decimalShown(r.dUnitCost))}</td><td class="num">${esc(decimalShown(r.dStockUnitCost))}</td>
    <td class="num">${esc(money(r.dMovementValue))}</td><td class="num">${esc(money(r.dStockChange))}</td><td class="num"><b>${esc(money(r.dVariance))}</b></td></tr>`;
  }).join("");
}

function svvSection(st, data) {
  const th = (l, numeric) => `<th${numeric ? ' class="num"' : ""}>${esc(t(l))}</th>`;
  const kinds = VARIANCE_KINDS.map((k) => `<option value="${k}"${st.kind === k ? " selected" : ""}>${esc(t("svv.kind." + k))}</option>`).join("");
  return `<div class="card" id="svv"><h2>${esc(t("svv.title"))}</h2><p class="help">${esc(t("svv.subtitle"))}</p>
    <div class="toolbar">
      <select id="svvKind" data-help-f="kind" aria-label="${esc(t("svv.kind"))}"><option value="">${esc(t("svv.kind") + ": " + t("common.all"))}</option>${kinds}</select>
      <a class="btn" href="api/v1/inventory/value-variances/export?${svvQuery(st, { lang })}" download>${icon("download", 16)} ${esc(t("ppv.export"))}</a>
      <span class="count">${esc(t("common.records", { n: data.total }))}</span></div>
    <div class="table-wrap">${data.items.length ? `<table class="grid"><thead><tr>${th("f.mv.dDate")}${th("svv.kind")}${th("f.prod.cCode")}${th("svv.document")}
      ${th("f.mv.dQty", 1)}${th("svv.unitCost", 1)}${th("svv.stockUnitCost", 1)}${th("svv.movementValue", 1)}${th("svv.stockChange", 1)}${th("svv.variance", 1)}</tr></thead>
      <tbody>${svvRowsHtml(data.items)}</tbody></table>` : `<div class="empty">${esc(t("svv.none"))}</div>`}</div>
    <div class="totals"><table>
      <tr><td>${esc(t("svv.movementValue"))}</td><td>${esc(money(data.dTotalMovementValue))}</td></tr>
      <tr><td>${esc(t("svv.stockChange"))}</td><td>${esc(money(data.dTotalStockChange))}</td></tr>
      <tr class="grand"><td>${esc(t("svv.total"))}</td><td>${esc(money(data.dTotalVariance))}</td></tr></table></div></div>
    <p class="help">${esc(t("svv.note"))}</p>`;
}

export function ppvView() {
  const st = { from: localDaysAgo(29), to: localDate(), supplier: "", kind: "" }; // the last 30 days, local
  let data = null;
  let stock = null; // the stock value variances
  let suppliers = [];
  let seq = 0; // the latest load: an older answer that arrives later is dropped
  const live = navGuard(); // false once the user has moved to another screen
  return {
    async load() {
      const n = ++seq;
      let r;
      try { r = await Promise.all([api("invoices/price-variances?" + ppvQuery(st)), lookupRows("suppliers"), api("v1/inventory/value-variances?" + svvQuery(st))]); } catch (e) {
        if (n !== seq || !live()) return false; // a stale failure: a newer load is on its way
        throw e;
      }
      if (n !== seq || !live()) return false;
      [data, suppliers, stock] = r;
      return true;
    },
    render() {
      if (!live()) return;
      const th = (l, numeric) => `<th${numeric ? ' class="num"' : ""}>${esc(t(l))}</th>`;
      const exportUrl = "api/invoices/price-variances/export?" + ppvQuery(st, { lang });
      $("#view").innerHTML = pageHead(t("ppv.title"), t("ppv.subtitle"), helpButtonOf(SCREEN) + `<a class="btn" href="${exportUrl}" download>${icon("download", 16)} ${esc(t("ppv.export"))}</a>`) + `
        <div class="card"><div class="toolbar">
          <label>${esc(t("ppv.from"))} <input type="date" id="ppvFrom" data-help-f="from" value="${esc(st.from)}"></label>
          <label>${esc(t("ppv.to"))} <input type="date" id="ppvTo" data-help-f="to" value="${esc(st.to)}"></label>
          <select id="ppvSupplier" data-help-f="supplier" aria-label="${esc(t("ppv.supplier"))}">${lookupOptions(suppliers, st.supplier).replace('<option value=""></option>', `<option value="">${esc(t("ppv.supplier") + ": " + t("common.all"))}</option>`)}</select>
          <span class="count">${esc(t("common.records", { n: data.total }))}</span></div>
          <div class="table-wrap">${data.items.length ? `<table class="grid"><thead><tr>${th("f.dDateFacture")}${th("f.cNoFacture")}${th("f.cNoFourn")}
            ${th("f.iNoReception")}${th("f.cCodeProduit")}${th("f.dQuantite", 1)}${th("inv.cost.booked", 1)}${th("inv.cost.invoiced", 1)}
            ${th("inv.cost.diff", 1)}${th("inv.cost.stock", 1)}${th("inv.cost.ppv", 1)}${th("ppv.account")}</tr></thead><tbody>${ppvRowsHtml(data.items)}</tbody></table>`
            : `<div class="empty">${esc(t("ppv.none"))}</div>`}</div>
          <div class="totals"><table>
            <tr><td>${esc(t("ppv.totalDiff"))}</td><td>${esc(money(data.dTotalDiff))}</td></tr>
            <tr><td>${esc(t("ppv.totalStock"))}</td><td>${esc(money(data.dTotalStockAmount))}</td></tr>
            <tr class="grand"><td>${esc(t("ppv.total"))}</td><td>${esc(money(data.dTotalAmount))}</td></tr></table></div></div>
        <p class="help">${esc(t("ppv.note"))}</p>${svvSection(st, stock)}`;
      decorateScreen(SCREEN);
      const reload = (focus) => reloadKeepingFocus(focus, () => this.load(), () => this.render());
      onDateFilter($("#ppvFrom"), async (v, how) => { st.from = v; await reload(how.fromTimer && "#ppvFrom"); });
      onDateFilter($("#ppvTo"), async (v, how) => { st.to = v; await reload(how.fromTimer && "#ppvTo"); });
      $("#ppvSupplier").addEventListener("change", async (e) => { st.supplier = e.target.value; await reload(); });
      $("#svvKind").addEventListener("change", async (e) => { st.kind = e.target.value; await reload(); });
    },
  };
}
