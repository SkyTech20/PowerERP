/* PowerERP: Dashboard. */
import { $, $$, api, esc, fmtInt, money, sourceBadge, statusBadge, t } from "../core.js";
import { icon } from "../icons.js";
import { canOpen } from "../routes.js";
import { platformShell } from "../state.js";
import { pageHead } from "../views.js";

// ---------- Dashboard
export function dashboardView() {
  let data = null;
  return {
    // the operator's platform shell has no client figures (the router sends it to the console; never a 403)
    async load() { data = platformShell() ? {} : await api("summary"); },
    render() {
      // ic: an icon of icons.js, in the tile beside the label (the menu's icon of the area where it can)
      const kpi = (route, ic, label, value, meta) => `<a class="card kpi" href="#${route}"><div class="kpi-head"><span class="kpi-icon">${icon(ic, 20)}</span><div class="label">${esc(label)}</div></div>
        <div class="value">${value}</div><div class="meta">${esc(meta)}</div></a>`;
      // the server sends only the figures of the screens the role may view
      const has = (k) => data[k] != null;
      const recent = !has("recentInvoices") ? "" : data.recentInvoices.length
        ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("f.cNoFacture"))}</th><th>${esc(t("f.cNomFourn"))}</th><th>${esc(t("f.dDateFacture"))}</th><th class="num">${esc(t("f.dTotalFacture"))}</th><th>${esc(t("f.cStatut"))}</th></tr></thead><tbody>
          ${data.recentInvoices.map((i) => `<tr class="clickable" data-href="#/invoices/${i.id}"><td>${esc(i.cNoFacture)}</td><td>${esc(i.cNomFourn || i.cNoFourn)}</td><td>${esc(i.dDateFacture)}</td><td class="num">${esc(money(i.dTotalFacture, i.cDevise))}</td><td>${statusBadge(i.cStatut)} ${i.cSource === "SkyAI" ? sourceBadge(i.cSource) : ""}</td></tr>`).join("")}
          </tbody></table></div>`
        : `<div class="empty">${esc(t("common.empty"))}</div>`;
      $("#view").innerHTML = pageHead(t("dash.title"), t("dash.subtitle")) + `
        <div class="kpis dash-kpis">
          ${has("suppliers") ? kpi("/suppliers", "building", t("dash.suppliers"), fmtInt(data.suppliers), t("dash.activeSuppliers", { n: fmtInt(data.activeSuppliers) })) : ""}
          ${has("glAccounts") ? kpi("/gl/accounts", "book", t("dash.gl"), fmtInt(data.glAccounts), t("dash.cc", { n: fmtInt(data.costCenters) })) : ""}
          ${has("purchaseOrders") ? kpi("/po", "cart", t("dash.po"), fmtInt(data.purchaseOrders), t("dash.unbilledPo", { n: data.unbilledPOs })) : ""}
          ${has("receptions") ? kpi("/receptions", "box", t("dash.receptions"), fmtInt(data.receptions), t("dash.unbilledRec", { n: data.unbilledReceptions })) : ""}
          ${has("openInvoices") ? kpi("/invoices", "card", t("dash.invoices"), fmtInt(data.openInvoices), money(data.openInvoicesAmount) + " · " + t("dash.invoicesTotal", { n: data.invoices })) : ""}
          ${has("products") ? kpi(data.reorderItems && canOpen("/inv/replenishment") ? "/inv/replenishment" : "/inv/valuation", "chart", t("dash.inventory"), money(data.stockValue), t("dash.inventoryMeta", { n: fmtInt(data.products), r: data.reorderItems })) : ""}
        </div>
        ${!Object.keys(data).length ? `<div class="card"><div class="empty">${esc(t("dash.none"))}</div></div>` : ""}
        ${recent ? `<div class="card"><div class="card-head"><h2>${esc(t("dash.recent"))}</h2><a class="btn small" style="margin-left:auto" href="#/invoices">${esc(t("menu.ap.invoices"))} ${icon("arrow-right", 14)}</a></div>${recent}</div>` : ""}`;
      $$("tr[data-href]").forEach((tr) => tr.addEventListener("click", () => { location.hash = tr.dataset.href; }));
    },
  };
}
