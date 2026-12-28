/* PowerERP: Sales: list / form definitions. V1: the customers (ship-to addresses and contacts); V2: the price lists,
   and the price check of a customer; V3: the invoices (drafts, calculated by the server as they are typed). */
import { $, api, detailWords, enc, esc, lang, money, num, onDateFilter, t, toast, yesNo } from "../core.js";
import { lookupOptions, lookupRows } from "../lookups.js";
import { RES } from "../registry.js";
import { customerChangeHtml, customerChangeText, headerOf, withHeader } from "../screens/customer-change.js";
import { glWarnings } from "../screens/form.js";
import { ACCOUNT_COLS } from "./erp.js";
import { dl, opts, today } from "./inventory.js";

// The units a line can use: those of its product (its sales unit first), not every unit
const unitsOf = (m, ln) => ({ product: (ln && ln.cProduct) || "" });

export const LANGS = ["fr", "en"];
const price = (v) => (v === "" || v == null ? "" : new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA", { minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(num(v)));

// The price rule that gave a price / a discount, in words (decision 0041 §3: customer list, tier list, base price;
// "price_list" / "product": the names of the invoice lines saved before)
export const PRICE_KINDS = ["customer", "tier"];
export function priceSource(r) {
  if (r.cPriceSource === "customer_list" || r.cPriceSource === "price_list") return t("sales.check.fromList", { l: r.cPriceList, q: r.dMinQty, u: r.cUOM });
  if (r.cPriceSource === "tier_list") return t("sales.check.fromTier", { l: r.cPriceList, q: r.dMinQty, u: r.cUOM });
  if ((r.warnings || []).includes("no_price_in_currency")) return t("sales.check.noPriceInCurrency", { c: r.cCurrency || "" });
  return t(r.cPriceList ? "sales.check.notInList" : "sales.check.listPrice", { l: r.cPriceList });
}
export function discountSource(r) {
  if (r.cDiscountSource === "line") return t("sales.check.discLine", { l: r.cPriceList });
  if (r.cDiscountSource === "category") return t("sales.check.discCategory", { l: r.cPriceList, c: r.cDiscountCategory });
  if (r.cDiscountSource === "customer") return t("sales.check.discCustomer");
  return t("sales.check.noDiscount");
}

// Customer > Price check: what the customer pays for a product, and why
const priceCheck = {
  tab: "prices",
  html: () => `<div class="card"><div class="card-head"><h2>${esc(t("sales.check.title"))}</h2><span class="help muted">${esc(t("sales.check.help"))}</span></div>
    <div class="card-body"><div class="form-grid">
      <div class="field span-2"><label for="pcProduct">${esc(t("sales.check.product"))}</label><select id="pcProduct" data-help-f="check.cProduct"></select></div>
      <div class="field"><label for="pcQty">${esc(t("sales.check.qty"))}</label><input type="text" id="pcQty" data-help-f="check.dQty" inputmode="decimal" value="1" style="text-align:right"></div>
      <div class="field"><label for="pcUom">${esc(t("sales.check.uom"))}</label><input type="text" id="pcUom" data-help-f="check.cUOM" placeholder="${esc(t("sales.check.uom.ph"))}"></div>
      <div class="field"><label for="pcDate">${esc(t("sales.check.date"))}</label><input type="date" id="pcDate" data-help-f="check.dDate" value="${today()}"></div>
    </div><div id="pcResult"></div></div></div>`,
  bind: (m) => {
    const sel = $("#pcProduct");
    lookupRows("sellable_products").then((rows) => {
      sel.innerHTML = lookupOptions(rows, rows.length ? rows[0].code : "");
      run();
    });
    const out = $("#pcResult");
    let seq = 0; // the latest check: an older answer that comes back late (or once the form is gone) is dropped
    const run = async () => {
      const n = ++seq;
      if (!out.isConnected) return;
      if (!sel.value) { out.innerHTML = ""; return; }
      const q = `customer=${enc(m.cCode)}&product=${enc(sel.value)}&qty=${enc($("#pcQty").value)}&uom=${enc($("#pcUom").value)}&date=${enc($("#pcDate").value)}`;
      try {
        const r = await api("pricing?" + q);
        if (n !== seq || !out.isConnected) return;
        out.innerHTML = `<table class="grid"><tbody>
          <tr><td>${esc(t("sales.check.listPriceRow"))}</td><td class="num">${esc(price(r.dListPrice))}</td><td class="muted">${esc(t("sales.check.per", { u: r.cUOM }))}</td></tr>
          <tr><td>${esc(t("sales.check.price"))}</td><td class="num">${esc(price(r.dPrice))}</td><td>${esc(priceSource(r))}</td></tr>
          <tr><td>${esc(t("sales.check.discount"))}</td><td class="num">${r.cDiscountSource ? esc(r.dDiscountPct) + " %" : ""}</td><td>${esc(discountSource(r))}</td></tr>
          <tr class="total-row"><td>${esc(t("sales.check.net"))}</td><td class="num">${esc(price(r.dNetPrice))}</td><td>${r.lBelowMinPrice ? `<span class="badge no">${esc(t("sales.check.belowMin", { p: price(r.dMinPrice) }))}</span>` : ""}${r.lNoPrice ? `<span class="badge no">${esc(t("sales.check.noPrice"))}</span>` : ""}</td></tr>
        </tbody></table>`;
      } catch (err) {
        if (n !== seq || !out.isConnected) return;
        out.innerHTML = `<p class="help">${esc(t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic"))}</p>`;
      }
    };
    ["#pcProduct", "#pcQty", "#pcUom"].forEach((s) => $(s).addEventListener("change", run));
    onDateFilter($("#pcDate"), () => run());
  },
};

Object.assign(RES, {
  customers: {
    api: "customers", route: "/sales/customers", title: "sales.cust.title", sub: "sales.cust.subtitle",
    // the card of a phone: its title, then these fields (docs/decisions/0032)
    cardFields: ["cName", "cCity", "cPriceList", "lActive"],
    one: "sales.cust.one", newTitle: "sales.cust.new", id: (r) => r.cCode, label: (r) => `${r.cCode} — ${r.cName}`, sort: "cName",
    columns: [
      { f: "cCode", l: "f.cCode" }, { f: "cName", l: "f.cName", wrap: true }, { f: "cCity", l: "f.cCity" },
      { f: "cProvince", l: "f.cProvince" }, { f: "cTaxGroup", l: "sales.f.cTaxGroup" },
      { f: "cLang", l: "sales.f.cLang", fmt: (v) => esc(t("sales.o.lang." + v)) },
      { f: "cPriceList", l: "sales.f.cPriceList" },
      { f: "iAddresses", l: "sales.cust.shipTos", n: true }, { f: "lActive", l: "opt.active", fmt: yesNo },
    ],
    filters: [
      { f: "cTaxGroup", l: "sales.f.cTaxGroup", lookup: "taxgroups" },
      { f: "cPriceList", l: "sales.f.cPriceList", lookup: "price_lists" },
      { f: "lActive", l: "opt.active", options: [["true", "common.yes"], ["false", "common.no"]] },
    ],
    defaults: () => ({ cLang: "fr", cProvince: "QC", cCountry: "CA", cTaxGroup: "QC", lActive: true, addresses: [], contacts: [] }),
    formTabs: [["gen", "common.general"], ["ship", "sales.cust.tab.shipTo"], ["contacts", "sales.cust.tab.contacts"], ["prices", "sales.check.tab"]],
    sections: [
      { tab: "gen", t: "common.general", fields: [
        { f: "cCode", l: "f.cCode", req: true, key: true, help: "sales.cust.code.help" },
        { f: "cName", l: "f.cName", req: true, span: 2 },
        { f: "lActive", l: "opt.active", type: "check" },
        { f: "cLegalName", l: "sales.f.cLegalName", span: 2, help: "sales.f.cLegalName.help" },
        { f: "cLang", l: "sales.f.cLang", type: "select", options: opts("sales.o.lang.", LANGS), help: "sales.f.cLang.help" },
      ] },
      { tab: "gen", t: "sales.cust.billTo", fields: [
        { f: "cAddress1", l: "f.cAddress1", span: 2 }, { f: "cAddress2", l: "f.cAddress2", span: 2 },
        { f: "cCity", l: "f.cCity" }, { f: "cProvince", l: "f.cProvince" }, { f: "cCountry", l: "f.cCountry" }, { f: "cZipCode", l: "f.cZipCode" },
        { f: "cPhone", l: "sales.f.cPhone" }, { f: "cEmail", l: "sales.f.cEmail", span: 2, help: "sales.f.cEmail.help" },
      ] },
      { tab: "gen", t: "sales.cust.billing", fields: [
        { f: "cTaxGroup", l: "sales.f.cTaxGroup", req: true, lookup: "taxgroups", help: "sales.f.cTaxGroup.help" },
        { f: "cTaxExemptNo", l: "sales.f.cTaxExemptNo", help: "sales.f.cTaxExemptNo.help" },
        { f: "cTermCode", l: "f.cTermCode", lookup: "customer_terms", free: true, fill: "cTermDesc" }, { f: "cTermDesc", l: "f.cTermDesc" },
        { f: "cPriceList", l: "sales.f.cPriceList", lookup: "price_lists", help: "sales.f.cPriceList.help" },
        { f: "cTierList", l: "sales.f.cTierList", lookup: "tier_lists", help: "sales.f.cTierList.help" },
        { f: "dDiscountPct", l: "sales.f.dDiscountPct", type: "number", help: "sales.f.dDiscountPct.help" },
        { f: "cWarehouse", l: "sales.f.cWarehouse", lookup: "warehouses", help: "sales.f.cWarehouse.help" },
        { f: "cNotes", l: "sales.f.cNotes", type: "textarea", span: 4 },
      ] },
    ],
    grids: [
      { key: "addresses", tab: "ship", title: "sales.cust.tab.shipTo", help: "sales.cust.shipTo.help",
        cols: [
          { f: "cCode", l: "f.cCode", w: "w-sm" }, { f: "cName", l: "f.cName", w: "w-md" },
          { f: "cAddress1", l: "f.cAddress1", w: "w-md" }, { f: "cAddress2", l: "f.cAddress2", w: "w-sm" },
          { f: "cCity", l: "f.cCity", w: "w-sm" }, { f: "cProvince", l: "sales.f.cProv", w: "w-xs" },
          { f: "cZipCode", l: "f.cZipCode", w: "w-sm" }, { f: "cCountry", l: "sales.f.cCtry", w: "w-xs" },
          { f: "cContact", l: "sales.f.cContact", w: "w-sm" }, { f: "cPhone", l: "sales.f.cPhone", w: "w-sm" },
          { f: "cTaxGroup", l: "sales.f.cTaxGroup", w: "w-sm", lookup: "taxgroups" },
          { f: "lDefault", l: "sales.f.lDefault", w: "w-xs", type: "check" },
        ],
        newLine: (m) => ({ cCode: "", cName: m.cName || "", cAddress1: "", cAddress2: "", cCity: "", cProvince: m.cProvince || "QC", cZipCode: "",
          cCountry: m.cCountry || "CA", cContact: "", cPhone: "", cTaxGroup: "", lDefault: !(m.addresses || []).length }) },
      { key: "contacts", tab: "contacts", title: "sales.cust.tab.contacts", help: "sales.cust.contacts.help",
        cols: [
          { f: "cName", l: "f.cName", w: "w-md" }, { f: "cTitle", l: "sales.f.cTitle", w: "w-md" },
          { f: "cPhone", l: "sales.f.cPhone", w: "w-sm" }, { f: "cEmail", l: "sales.f.cEmail", w: "w-lg" },
          { f: "lBilling", l: "sales.f.lInvoices", w: "w-xs", type: "check" },
        ],
        newLine: () => ({ cName: "", cTitle: "", cPhone: "", cEmail: "", lBilling: false }) },
    ],
    panel: priceCheck,
  },
  pricelists: {
    api: "price-lists", route: "/sales/price-lists", title: "sales.pl.title", sub: "sales.pl.subtitle",
    one: "sales.pl.one", newTitle: "sales.pl.new", id: (r) => r.cCode, label: (r) => `${r.cCode} — ${dl(r, "cDesc")}`, sort: "cCode",
    columns: [
      { f: "cCode", l: "f.cCode" }, { f: "cDescFR", l: "f.cDescription", wrap: true, fmt: (v, r) => esc(dl(r, "cDesc")) },
      { f: "cKind", l: "sales.pl.cKind", fmt: (v) => esc(t("sales.pl.kind." + (v || "customer"))) }, { f: "cCurrency", l: "sales.pl.cCurrency" },
      { f: "dStartDate", l: "sales.f.dStartDate" }, { f: "dEndDate", l: "sales.f.dEndDate" },
      { f: "iProducts", l: "sales.pl.products", n: true }, { f: "iCustomers", l: "sales.pl.customers", n: true },
      { f: "lActive", l: "opt.active", fmt: yesNo },
    ],
    filters: [{ f: "cKind", l: "sales.pl.cKind", options: PRICE_KINDS.map((k) => [k, "sales.pl.kind." + k]) }],
    defaults: () => ({ lActive: true, cKind: "customer", cCurrency: "", lines: [], discounts: [] }),
    formTabs: [["gen", "common.general"], ["prices", "sales.pl.tab.prices"], ["disc", "sales.pl.tab.discounts"]],
    sections: [
      { tab: "gen", t: "common.general", help: "sales.pl.help", fields: [
        { f: "cCode", l: "f.cCode", req: true, key: true, help: "sales.pl.code.help" },
        { f: "dStartDate", l: "sales.f.dStartDate", type: "date", help: "sales.f.dStartDate.help" },
        { f: "dEndDate", l: "sales.f.dEndDate", type: "date" },
        { f: "lActive", l: "opt.active", type: "check" },
        { f: "cKind", l: "sales.pl.cKind", type: "select", options: opts("sales.pl.kind.", PRICE_KINDS), help: "sales.pl.cKind.help" },
        { f: "cCurrency", l: "sales.pl.cCurrency", help: "sales.pl.cCurrency.help" },
        { f: "cDescFR", l: "f.cDescFR", req: true, span: 2 }, { f: "cDescEN", l: "f.cDescEN", span: 2 },
        { f: "cNotes", l: "sales.f.cNotes", type: "textarea", span: 4 },
      ] },
    ],
    lines: {
      tab: "prices", title: "sales.pl.tab.prices", help: "sales.pl.prices.help",
        cols: [
          { f: "cProduct", l: "sales.f.cProduct", w: "w-lg", lookup: "sellable_products" },
          { f: "cUOM", l: "sales.f.cUOM", w: "w-md", lookup: "product_uoms", lookupParams: unitsOf },
          { f: "dMinQty", l: "sales.f.dMinQty", w: "w-sm", n: true },
          { f: "dPrice", l: "sales.f.dPrice", w: "w-sm", n: true },
          { f: "dDiscountPct", l: "sales.f.dLineDiscountPct", w: "w-sm", n: true },
          { f: "dStartDate", l: "sales.f.dStartDate", w: "w-md", type: "date" },
          { f: "dEndDate", l: "sales.f.dEndDate", w: "w-md", type: "date" },
        ],
      newLine: () => ({ cProduct: "", cUOM: "", dMinQty: "0", dPrice: "", dDiscountPct: "", dStartDate: "", dEndDate: "" }),
    },
    grids: [
      { key: "discounts", tab: "disc", title: "sales.pl.tab.discounts", help: "sales.pl.discounts.help",
        cols: [{ f: "cCategory", l: "sales.f.cCategory", w: "w-lg", lookup: "categories" }, { f: "dDiscountPct", l: "sales.f.dDiscountPct", w: "w-sm", n: true }],
        newLine: () => ({ cCategory: "", dDiscountPct: "" }) },
    ],
    panel: {
      tab: "gen",
      html: (m) => `<div class="card"><div class="card-head"><h2>${esc(t("sales.pl.customers"))}</h2><span class="help muted">${esc(t("sales.pl.customers.help"))}</span></div>
        <div class="card-body">${(m.customers || []).length ? (m.customers || []).map((c) => `<a class="badge" href="#/sales/customers/${enc(c)}">${esc(c)}</a>`).join(" ") : `<p class="help">${esc(t("sales.pl.noCustomers"))}</p>`}</div></div>`,
    },
  },
});

// ------------------------------------------------------------------ V3: invoices
export const INVOICE_STATUS = ["draft", "posted"];
const isCredit = (m) => m.cType === "credit";
const typeBadge = (v) => (v === "credit" ? `<span class="badge no">${esc(t("sales.inv.type.credit"))}</span>` : esc(t("sales.inv.type.invoice")));
const statusBadge = (v) => (v ? `<span class="badge ${v === "posted" ? "yes" : ""}">${esc(t("sales.inv.status." + v))}</span>` : "");

// What the server recalculates after a change: a new customer takes its own defaults; a new product, quantity or
// unit takes the customer's price and discount again (a price or discount typed by hand is kept otherwise).
// cPricedFor: the customer the prices on the screen were made for; when it is not cCustomer the server prices the lines
// again for the new one (decision 0050). The server answers it with a saved draft and with every calculation; it is never
// guessed from cCustomer later (another customer may be picked already, its calculation still out or refused): only a
// new invoice has none, until its first calculation.
export function prepareRecalc(m, field, line) {
  if (field === "cCustomer") Object.assign(m, { cShipTo: "", cWarehouse: "", cLang: "", cTermCode: "", cTermDesc: "" });
  else if (!m.cPricedFor && !m.iNo) m.cPricedFor = m.cCustomer;
  if (field === "cTermCode") m.cTermDesc = ""; // the text of the new term, in the language of the invoice
  if (line && field === "dPrice" && line.dPrice !== "") line.cPriceSource = "manual";
  if (line && ["cProduct", "dQty", "cUOM"].includes(field)) {
    line.dPrice = "";
    line.dDiscountPct = "";
    if (field === "cProduct") { line.cDescription = ""; line.cUOM = ""; }
  }
  return m;
}

// The calculation of the server for the screen, with what a change of customer did to the prices: said once (toast),
// then shown while the lines are the same ones (their numbers)
export async function recalcInvoice(m, { path, field, line }) {
  if (!m.cCustomer) return null;
  // what the header held for the old customer, kept until a calculation answers (the server knows only a saved one)
  if (field === "cCustomer" && !m.headerBefore) m.headerBefore = headerOf(m);
  const { customerChange: shown, headerBefore, ...body } = prepareRecalc(m, field, line);
  const res = await api((path || "sales-invoices") + "/calc", { method: "POST", body });
  if (res.customerChange) res.customerChange = withHeader(res.customerChange, headerBefore, res);
  if (res.customerChange) toast(customerChangeText(res.customerChange), "", 6000);
  else if (shown && shown.cTo === res.cCustomer && shown.lines.every((r) => ((m.lines || [])[r.iLine - 1] || {}).cProduct === r.cProduct)) res.customerChange = shown;
  res.cPricedFor = res.cCustomer;
  return res;
}
// What the user must read on a draft before saving or posting it: the change of customer, a payment term nobody knows,
// the amounts a credit note gives back although they were kept back when the goods came in (a restocking fee)
export function draftNoticesHtml(m) {
  if (m.cStatus !== "draft") return "";
  const alert = (text, name) => `<div class="alert warn" role="status" data-${name}><p>${esc(text)}</p></div>`;
  const kept = (m.keptBack || []).map((n) => {
    const ln = (m.lines || [])[n - 1] || {};
    return `${t("sales.cc.line", { n, p: ln.cProduct || "" })} (${money(ln.dAmount || 0, m.cCurrency || "CAD")})`;
  });
  const term = (m.warnings || []).some((w) => String(w).startsWith("unknown_ref: cTermCode"));
  return customerChangeHtml(m.customerChange)
    + (term ? alert(t("sales.inv.termUnknown", { c: m.cTermCode }), "term-unknown") : "")
    + (kept.length ? alert(t("sales.cn.keptBack", { list: kept.join("; ") }), "kept-back") : "");
}
const customerChanged = { onNew: true, html: draftNoticesHtml };

// The totals of the invoice, at the bottom of its lines card (lines.foot): the table on the right, its help and the
// lines without a GL account beside it
export function invoiceTotalsHtml(m) {
  const cur = m.cCurrency || "CAD";
  const taxes = (m.taxes || []).map((x) => `<tr><td>${esc(x.cTaxCode)} ${esc(x.dRate)} %${x.cTaxGroup !== m.cTaxGroup ? ` (${esc(x.cTaxGroup)})` : ""}</td><td class="num">${esc(money(x.dTax, cur))}</td></tr>`).join("");
  return `<div class="totals" data-sales-totals><div class="totals-side">${glWarnings(m.lines, "cProduct").map((w) => `<p class="help warn">${esc(w)}</p>`).join("")}
      <p class="help tax-note">${esc(t("sales.inv.totals.help"))}</p></div>
    <table aria-label="${esc(t("sales.inv.totals"))}">
      <tr><td>${esc(t("sales.inv.discountTotal"))}</td><td class="num">${esc(money(m.dDiscountTotal || 0, cur))}</td></tr>
      <tr><td>${esc(t("sales.inv.subTotal"))}</td><td class="num">${esc(money(m.dSubTotal || 0, cur))}</td></tr>
      ${taxes || `<tr><td>${esc(t("sales.inv.noTax"))}</td><td class="num">${esc(money(0, cur))}</td></tr>`}
      <tr class="grand"><td>${esc(t("sales.inv.total"))}</td><td class="num">${esc(money(m.dTotal || 0, cur))}</td></tr>
    </table></div>`;
}

// The stock taken by each line: what a check would take (m._check), or what went out (a posted invoice)
const invoiceStock = {
  html: (m) => {
    const check = m._check;
    const rows = check ? check.allocations : m.allocations || [];
    if (!check && m.cStatus !== "posted") return "";
    const problems = check && check.problems.length
      ? `<div class="alert error"><b>${esc(t("sales.post.problems"))}</b><ul>${check.problems.map((p) =>
        `<li>${esc(t("err." + p.code))}${p.detail ? " — " + esc(detailWords(p.detail)) : p.field && p.field !== "lines" ? " — " + esc(p.field) : ""}</li>`).join("")}</ul></div>`
      : check ? `<div class="alert success">${esc(t("sales.post.ready"))}</div>` : "";
    const body = rows.length
      ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("sales.post.line"))}</th><th>${esc(t("sales.f.cProduct"))}</th>
        <th>${esc(t("f.mv.cLocation"))}</th><th>${esc(t("f.mv.cLot"))}</th><th>${esc(t("f.mv.cSerial"))}</th><th>${esc(t("f.mv.dExpiry"))}</th>
        <th class="num">${esc(t("sales.check.qty"))}</th><th>${esc(t("sales.f.cUOM"))}</th>${check ? "" : `<th class="num">${esc(t("sales.post.cost"))}</th>`}</tr></thead>
        <tbody>${rows.map((a) => `<tr><td>${esc(a.iLine)}</td><td>${esc(a.cProduct)}</td><td>${esc(a.cLocation)}</td><td>${esc(a.cLot)}</td>
        <td>${esc(a.cSerial)}</td><td>${esc(a.dExpiry || "")}</td><td class="num">${esc(a.dQty)}</td><td>${esc(a.cUOM)}</td>
        ${check ? "" : `<td class="num">${esc(money(a.dValue || 0))}</td>`}</tr>`).join("")}</tbody></table></div>`
      : `<p class="help">${esc(t("sales.post.none"))}</p>`;
    const back = m.cType === "credit" ? "Back" : "";
    return `<div class="card"><div class="card-head"><h2>${esc(t((check ? "sales.post.plan" : "sales.post.taken") + back))}</h2>
      <span class="help muted">${esc(t("sales.post.help" + back))}</span></div><div class="card-body">${problems}${body}</div></div>`;
  },
};

// Reprice (decision 0041 §3): what is on the screen saved first, then priced again at that version
export async function repriceDraft(m, ctx) {
  const saved = await api(ctx.path, { method: "PUT", body: m });
  const res = await api(`v1/${ctx.path}/reprice`, { method: "POST", body: { confirm: true, iVersion: saved.iVersion } });
  return res.invoice;
}

const saveThen = async (m, ctx, step) => {
  const saved = await api(ctx.path, { method: "PUT", body: m });
  const res = await api(ctx.path + "/" + step, { method: "POST" });
  return step === "check" ? { ...saved, _check: res } : res;
};

Object.assign(RES, {
  salesinvoices: {
    idempotentCreate: true, // Create sent again after a lost answer gives the same draft (decision 0042)
    stayAfterCreate: true, // after Create its form opens: print exists only once the invoice is saved (an edit goes back to the list)
    api: "sales-invoices", route: "/sales/invoices", title: "sales.inv.title", sub: "sales.inv.subtitle",
    // the card of a phone: its title, then these fields (docs/decisions/0032)
    cardTitle: "cInvoiceNo", cardTitleOr: "iNo", // the invoice number; a draft has none yet: its draft number
    cardFields: ["cCustomerName", "dDate", "dTotal", "cStatus"],
    one: "sales.inv.one", newTitle: "sales.inv.new", id: (r) => r.iNo,
    label: (r) => `${r.cInvoiceNo || "#" + r.iNo} — ${r.cCustomerName || r.cCustomer}`, sort: "iNo", dir: "desc",
    oneOf: (m) => (isCredit(m) ? "sales.cn.one" : "sales.inv.one"),
    columns: [
      { f: "iNo", l: "sales.inv.iNo", n: true }, { f: "cType", l: "sales.inv.cType", fmt: typeBadge },
      { f: "cInvoiceNo", l: "sales.inv.cInvoiceNo" }, { f: "cOrigInvoice", l: "sales.cn.cOrigInvoice" }, { f: "dDate", l: "sales.inv.dDate" },
      { f: "cCustomer", l: "sales.inv.cCustomer" }, { f: "cCustomerName", l: "f.cName", wrap: true },
      { f: "cCustomerPO", l: "sales.inv.cCustomerPO" }, { f: "iLines", l: "common.lineCount", n: true },
      { f: "dTotal", l: "sales.inv.total", num: true, fmt: (v, r) => esc(money(v, (r && r.cCurrency) || "CAD")) }, { f: "cStatus", l: "sales.inv.cStatus", fmt: statusBadge },
    ],
    filters: [
      { f: "cStatus", l: "sales.inv.cStatus", options: INVOICE_STATUS.map((s) => [s, "sales.inv.status." + s]) },
      { f: "cType", l: "sales.inv.cType", options: [["invoice", "sales.inv.type.invoice"], ["credit", "sales.inv.type.credit"]] },
      { f: "cCustomer", l: "sales.inv.cCustomer", lookup: "customers" },
    ],
    defaults: () => ({ cType: "invoice", cStatus: "draft", dDate: today(), lines: [], taxes: [] }),
    locked: (m) => m.cStatus === "posted",
    badge: (m, isNew) => (isNew ? "" : (isCredit(m) ? typeBadge(m.cType) + " " : "") + statusBadge(m.cStatus)),
    // nothing is calculated without the customer (its prices, discounts, taxes): a line touched before says so
    needsFirst: { f: "cCustomer", msg: "sales.inv.customerFirst" },
    recalc: recalcInvoice,
    sections: [
      { t: "common.general", help: "sales.inv.help", fields: [
        { f: "cOrigInvoice", l: "sales.cn.cOrigInvoice", readonly: true, show: isCredit, help: "sales.cn.cOrigInvoice.help" },
        { f: "cCustomer", l: "sales.inv.cCustomer", req: true, lookup: "customers", recalc: true, span: 2, readonly: isCredit },
        { f: "dDate", l: "sales.inv.dDate", type: "date", recalc: true },
        { f: "cCustomerPO", l: "sales.inv.cCustomerPO" },
        { f: "cShipTo", l: "sales.inv.cShipTo", lookup: "customer_addresses", lookupParams: (m) => ({ customer: m.cCustomer }), recalc: true, help: "sales.inv.cShipTo.help", readonly: isCredit },
        { f: "cTaxGroup", l: "sales.f.cTaxGroup", readonly: true, help: "sales.inv.cTaxGroup.help" },
        { f: "cCurrency", l: "sales.inv.cCurrency", readonly: true, help: "sales.inv.cCurrency.help" },
        { f: "cWarehouse", l: "sales.f.cWarehouse", lookup: "warehouses", readonly: isCredit },
        { f: "cLang", l: "sales.f.cLang", type: "select", options: [["", "sales.inv.langCustomer"], ...opts("sales.o.lang.", LANGS)], recalc: true },
        { f: "cTermCode", l: "f.cTermCode", lookup: "payment_terms", free: true, recalc: true, show: (m) => !isCredit(m) },
        { f: "cTermDesc", l: "f.cTermDesc", show: (m) => !isCredit(m) },
        { f: "cNotes", l: "sales.f.cNotes", type: "textarea", span: 2 },
        { f: "dDueDate", l: "sales.inv.dDueDate", readonly: true, show: (m) => m.cStatus === "posted" && !isCredit(m) },
        { f: "dPosted", l: "sales.inv.dPosted", readonly: true, show: (m) => m.cStatus === "posted" },
        { f: "cPostedBy", l: "sales.inv.cPostedBy", readonly: true, show: (m) => m.cStatus === "posted" },
        { f: "dCost", l: "sales.inv.dCost", readonly: true, show: (m) => m.cStatus === "posted" },
      ] },
    ],
    actions: [
      { id: "print", l: "sales.print", perm: "print", show: (m, isNew) => !isNew,
        run: async (m, ctx) => {
          if (m.cStatus === "draft") await api(ctx.path, { method: "PUT", body: m }); // prints what is on the screen
          window.open(`api/${ctx.path}/print`, "_blank");
          return null;
        } },
      { id: "credit", l: "sales.cn.make", perm: "credit", show: (m, isNew) => !isNew && m.cStatus === "posted" && !isCredit(m), confirm: "sales.cn.makeConfirm",
        run: async (m, ctx) => {
          const cn = await api(ctx.path + "/credit", { method: "POST" });
          location.hash = `#/sales/invoices/${cn.iNo}`;
          return null;
        } },
      // decision 0041 §3: the draft priced again with today's lists (manual prices kept), only when asked
      { id: "reprice", l: "sales.reprice", perm: "edit", show: (m, isNew) => !isNew && m.cStatus === "draft" && !isCredit(m), confirm: "sales.reprice.confirm", done: "sales.reprice.done",
        run: (m, ctx) => repriceDraft(m, ctx) },
      { id: "check", l: "sales.post.check", show: (m, isNew) => !isNew && m.cStatus === "draft",
        run: (m, ctx) => saveThen(m, ctx, "check") },
      { id: "post", l: "sales.post.post", perm: "post", show: (m, isNew) => !isNew && m.cStatus === "draft", confirm: "sales.post.confirm", done: "sales.post.done",
        doneOf: (m) => (isCredit(m) ? "sales.post.doneCredit" : "sales.post.done"),
        run: (m, ctx) => saveThen(m, ctx, "post") },
    ],
    lines: {
      title: "common.lines", help: "sales.inv.lines.help",
      helpOf: (m) => (isCredit(m) ? "sales.cn.lines.help" : "sales.inv.lines.help"),
      cols: [
        // the code (short: "code — name" only while the list is open); the name is the Description next to it
        { f: "cProduct", l: "sales.f.cProduct", w: "w-prod", lookup: "sellable_products", recalc: true, short: true },
        { f: "cDescription", l: "f.cDescription", w: "w-desc" },
        { f: "dQty", l: "sales.check.qty", w: "w-xs", n: true, recalc: true },
        { f: "cUOM", l: "sales.f.cUOM", w: "w-code", lookup: "product_uoms", lookupParams: unitsOf, recalc: true, short: true },
        { f: "dPrice", l: "sales.f.dPrice", w: "w-sm", n: true, recalc: true },
        { f: "dDiscountPct", l: "sales.f.dLineDiscountPct", w: "w-xs", n: true, recalc: true },
        { f: "dNetPrice", l: "sales.check.net", w: "w-sm", n: true, ro: true },
        { f: "dAmount", l: "sales.inv.dAmount", w: "w-sm", n: true, ro: true },
        { f: "cTaxGroup", l: "sales.inv.lineTax", w: "w-xs", ro: true },
        { f: "lReturn", l: "sales.cn.lReturn", w: "w-xs", type: "check", show: isCredit },
        ...ACCOUNT_COLS, // filled by the server from the product (cGLSales, cost center, project) when empty
      ],
      newLine: () => ({ cProduct: "", cDescription: "", dQty: "1", cUOM: "", dPrice: "", dDiscountPct: "", dNetPrice: "", dAmount: "", cTaxGroup: "" }),
      product: "cProduct", // a line with a product and no GL account shows ⚠ (as the totals list it)
      foot: invoiceTotalsHtml, // the totals right under the lines
    },
    panels: [customerChanged, invoiceStock],
  },
});
