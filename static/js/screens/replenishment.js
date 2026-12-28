/* PowerERP: Inventory > Replenishment. */
import { $, $$, api, enc, esc, fmtInt, lang, money, num, numOnly, t, toast } from "../core.js";
import { confirmDialog } from "../dialog.js";
import { dl, productLink, qtyFmt } from "../resources/inventory.js";
import { canOpen } from "../routes.js";
import { can, navGuard } from "../state.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { pageHead } from "../views.js";

// The amounts of the lines checked, one total per currency (never added together): "$1,000.00 + US$80.00"
export function pickedTotal(items) {
  const sums = new Map();
  for (const r of items) if (r.pick) sums.set(r.cCurrency || "", (sums.get(r.cCurrency || "") || 0) + num(r.dPurchaseQty) * num(r.dUnitCost));
  return sums.size ? [...sums].map(([cur, sum]) => money(sum, cur)).join(" + ") : money(0);
}
// A PO just created, with its total in its currency
export const createdLabel = (p) => `${p.cPO} — ${p.cSupplierName} (${money(p.dTotalAmount, p.cDevise)})`;

// ---------- Replenishment: products at or below their reorder point, and the POs to create
export function replenishmentView() {
  let data = null;
  let wh = "";
  let whs = [];
  let created = null;
  let busy = false; // the POs are being created: the button is disabled, a second click does nothing
  let seq = 0; // the latest load: an older answer that arrives later is dropped (decision 0002)
  const live = navGuard(); // false once the user has moved to another screen
  return {
    async load() {
      const n = ++seq;
      let r;
      try {
        r = await Promise.all([api("lookups/warehouses?lang=" + lang), api("inventory/replenishment?size=500" + (wh ? "&f_cWarehouse=" + enc(wh) : ""))]);
      } catch (e) {
        if (n !== seq || !live()) return false; // a stale failure: a newer load is on its way
        throw e;
      }
      if (n !== seq || !live()) return false;
      [whs, data] = r;
      data.items.forEach((x) => { x.pick = !!x.cSupplierCode; });
      return true;
    },
    render() {
      if (!live()) return; // an answer that arrived once the user had moved to another screen
      const rows = data.items.map((r, i) => `<tr data-i="${i}">
          <td><input type="checkbox" data-pick ${r.pick ? "checked" : ""} ${r.cSupplierCode ? "" : "disabled"} aria-label="${esc(t("rep.pick"))}"></td>
          <td>${canOpen(productLink(r)) ? `<a href="#${productLink(r)}">${esc(r.cProduct)}</a>` : esc(r.cProduct)}</td><td class="wrap">${esc(dl(r, "cDesc"))}</td><td>${esc(r.cWarehouse)}</td>
          <td class="num">${esc(qtyFmt(r.dQtyAvailable))}</td><td class="num">${esc(qtyFmt(r.dQtyOnOrder))}</td>
          <td class="num">${esc(qtyFmt(r.dReorderPoint))}</td><td class="num">${esc(qtyFmt(r.dMaxQty))}</td>
          <td class="num">${esc(qtyFmt(r.dSuggestedQty))} ${esc(r.cStockUOM)}</td>
          <td class="w-sm"><input type="text" data-qty value="${esc(r.dPurchaseQty)}" inputmode="decimal" style="text-align:right;width:70px"> ${esc(r.cPurchaseUOM)}</td>
          <td>${r.cSupplierCode ? esc(r.cSupplierCode + " — " + r.cSupplierName) : `<span class="badge no">${esc(t("rep.noSupplier"))}</span>`}</td>
          <td class="num">${esc(money(r.dUnitCost, r.cCurrency, 4))}</td><td class="num" data-amt></td></tr>`).join("");
      const done = created ? `<div class="card notice"><div class="card-body">${esc(t("rep.created"))}
          ${created.map((p) => `<a class="btn small" href="#/po/${enc(p.cPO)}">${esc(createdLabel(p))}</a>`).join(" ")}</div></div>` : "";
      $("#view").innerHTML = pageHead(t("rep.title"), t("rep.subtitle"), helpButtonOf("inv.replenishment") + (can("inv.replenishment", "create_po") ? `<button class="btn primary" id="createPo" ${data.items.length && !busy ? "" : "disabled"}>${esc(t("rep.createPo"))}</button>` : "")) + done + `
        <div class="card"><div class="toolbar"><select id="repWh" style="width:auto"><option value="">${esc(t("f.inv.cWarehouse"))}: ${esc(t("common.all"))}</option>
            ${whs.map((w) => `<option value="${esc(w.code)}" ${w.code === wh ? "selected" : ""}>${esc(w.code)} — ${esc(w.label)}</option>`).join("")}</select>
            <span class="help muted">${esc(t("rep.help"))}</span><span class="count">${esc(t("common.records", { n: fmtInt(data.total) }))}</span></div>
          <div class="table-wrap">${data.items.length ? `<table class="grid"><thead><tr><th></th><th>${esc(t("f.prod.cCode"))}</th><th>${esc(t("f.cDescription"))}</th><th>${esc(t("f.inv.cWarehouse"))}</th>
            <th class="num">${esc(t("f.inv.dQtyAvailable"))}</th><th class="num">${esc(t("f.inv.dQtyOnOrder"))}</th><th class="num">${esc(t("f.par.dReorderPoint"))}</th><th class="num">${esc(t("f.par.dMaxQty"))}</th>
            <th class="num">${esc(t("rep.suggested"))}</th><th>${esc(t("rep.toOrder"))}</th><th>${esc(t("f.cSupplierName"))}</th><th class="num">${esc(t("rep.unitCost"))}</th><th class="num">${esc(t("f.lineTotal"))}</th></tr></thead>
            <tbody>${rows}</tbody></table>` : `<div class="empty">${esc(t("rep.none"))}</div>`}</div>
          <div class="totals"><table><tr class="grand"><td>${esc(t("rep.total"))}</td><td id="repTotal"></td></tr></table></div></div>`;
      const totals = () => {
        $$("tr[data-i]").forEach((tr) => {
          const r = data.items[+tr.dataset.i];
          $("[data-amt]", tr).textContent = money(num(r.dPurchaseQty) * num(r.dUnitCost), r.cCurrency);
        });
        $("#repTotal").textContent = pickedTotal(data.items);
      };
      $$("tr[data-i]").forEach((tr) => {
        const r = data.items[+tr.dataset.i];
        $("[data-pick]", tr).addEventListener("change", (e) => { r.pick = e.target.checked; totals(); });
        $("[data-qty]", tr).addEventListener("input", (e) => { r.dPurchaseQty = numOnly(e.target); totals(); });
      });
      totals();
      decorateScreen("inv.replenishment");
      $("#repWh").addEventListener("change", async (e) => {
        wh = e.target.value; created = null;
        try { if (await this.load()) this.render(); } catch (err) { toast(t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic"), "error"); }
      });
      if ($("#createPo")) $("#createPo").addEventListener("click", async () => {
        if (busy) return;
        // Quantity and cost in purchase units (e.g. cases): the PO lines are converted to stock units by the ERP
        const lines = data.items.filter((r) => r.pick && num(r.dPurchaseQty) > 0)
          .map((r) => ({ cProduct: r.cProduct, dPurchaseQty: r.dPurchaseQty, cSupplierCode: r.cSupplierCode, dUnitCost: r.dUnitCost }));
        if (!lines.length) { toast(t("rep.nothing"), "error"); return; }
        if (!(await confirmDialog({ title: t("rep.createPo"), text: t("rep.confirm", { n: lines.length }), ok: t("rep.createPo") }))) return;
        if (busy) return; // a second click while the dialog was open
        busy = true;
        $("#createPo").disabled = true;
        try {
          const res = await api("inventory/replenishment/po", { method: "POST", body: { cWarehouse: wh, lines } });
          created = res.purchaseOrders;
          toast(t("rep.createdToast", { n: created.length }), "success");
          busy = false;
          if (await this.load()) this.render();
        } catch (e) {
          busy = false;
          if (!live()) return;
          toast(t("err." + e.code) !== "err." + e.code ? t("err." + e.code) : t("err.generic"), "error");
          if ($("#createPo")) $("#createPo").disabled = !data.items.length;
        }
      });
    },
  };
}
