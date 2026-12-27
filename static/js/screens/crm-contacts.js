/* PowerERP: CRM > Contacts (decision 0046 §D3 and §D4): the people of the active customers the user may see, with their
   phone (tel:) and e-mail (mailto:) as links and the way to their customer. Read only: a contact is written in one place,
   the customer's form. Search, sort and pages by the server: GET /api/v1/crm/contacts?q=&customer=&page=&size=&sort=.
   #/crm/contacts (?customer=<code>: the contacts of one customer). The pure functions are tested by
   tests/js/crm-contacts.test.mjs. */
import { $, $$, api, enc, esc, fmtInt, t } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { bindPager, pagerHtml } from "../pager.js";
import { canOpen } from "../routes.js";
import { debouncer, navGuard } from "../state.js";
import { keptState, pageHead } from "../views.js";
import { API, crmErrorText, initials, mailLink, redraw, telLink } from "./crm-common.js";

export const CONTACTS = "crm.contacts";
const CUSTOMERS = "/sales/customers";
// Kept until another user or company: back from a customer, the same search and page
export const contactFilters = keptState(() => ({ q: "", customer: "", sort: "cContact", page: 1, size: 25 }));
// The columns: the field, its label, may the server sort on it
export const COLUMNS = [["cContact", "crm.ct.cContact", true], ["cTitle", "crm.ct.cTitle", true], ["cCustomerName", "crm.ct.cCustomer", true], ["cPhone", "crm.ct.cPhone", false], ["cEmail", "crm.ct.cEmail", true]];
const SORTABLE = COLUMNS.filter(([, , s]) => s);
export const contactQuery = (f = contactFilters) => ["q", "customer", "page", "size", "sort"].filter((k) => f[k] !== "" && f[k] != null).map((k) => `${k}=${enc(f[k])}`).join("&");
// The sort after a click on a header: that column, the other way round when it is the one already
export const nextSort = (sort, field) => (sort === field ? "-" + field : field);

export function contactsTableHtml(items, { sort = "cContact", opens = () => false } = {}) {
  const th = ([f, l, sortable]) => {
    const on = sort.replace("-", "") === f, down = sort.startsWith("-");
    if (!sortable) return `<th scope="col">${esc(t(l))}</th>`;
    return `<th scope="col" ${on ? `aria-sort="${down ? "descending" : "ascending"}"` : ""}><button type="button" class="crm-sort" id="ctSort_${f}" data-sort="${f}">${esc(t(l))}${on ? icon(down ? "chevron-down" : "chevron-up", 13) : ""}</button></th>`;
  };
  const td = (l, v, cls = "") => `<td class="${cls}${v ? "" : " blank"}" data-label="${esc(t(l))}">${v || '<span class="muted" aria-hidden="true">—</span>'}</td>`;
  const rows = items.map((c) => {
    const name = c.cContact || "";
    const customer = c.cCustomerName || c.cCustomer || "";
    return `<tr>${td("crm.ct.cContact", `<span class="crm-person"><span class="crm-owner" aria-hidden="true">${esc(initials(name))}</span><b>${esc(name || t("crm.ct.noName"))}</b>${c.lBilling ? ` <span class="badge off">${esc(t("crm.ct.lBilling"))}</span>` : ""}</span>`, "crm-wrap")}
      ${td("crm.ct.cTitle", esc(c.cTitle))}
      ${td("crm.ct.cCustomer", c.cCustomer && opens(c.cCustomer) ? `<a href="#${CUSTOMERS}/${enc(c.cCustomer)}">${esc(customer)}</a>` : esc(customer), "crm-wrap")}
      ${td("crm.ct.cPhone", [c.cPhone, c.cMobile].filter(Boolean).map(telLink).join("<br>"))}${td("crm.ct.cEmail", c.cEmail ? mailLink(c.cEmail) : "", "crm-mail")}</tr>`;
  }).join("");
  return `<div class="table-wrap"><table class="grid crm-table crm-contacts"><thead><tr>${COLUMNS.map(th).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

export function crmContactsView(params) {
  let data = null, error = null, loading = false;
  let seq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  const f = contactFilters;
  const asked = (params && params.get("customer")) || "";
  if (asked !== f.customer) Object.assign(f, { customer: asked, page: 1, ...(asked ? { q: "" } : {}) });
  return {
    async load() {
      const n = ++seq;
      loading = true;
      try {
        let r = await api(`${API}contacts?${contactQuery(f)}`);
        const last = Math.max(1, Math.ceil(r.total / f.size));
        if (n === seq && live() && f.page > last) { f.page = last; r = await api(`${API}contacts?${contactQuery(f)}`); } // fewer than when it was left
        if (n !== seq || !live()) return false;
        data = r;
        error = null;
      } catch (e) {
        if (n !== seq || !live()) return false;
        error = e;
      }
      loading = false;
      return true;
    },
    render() {
      if (!live()) return;
      const toCustomers = canOpen(CUSTOMERS);
      const sortOf = (v, l, way) => `<option value="${v}" ${v === f.sort ? "selected" : ""}>${esc(l)} ${way}</option>`;
      const tools = `<div class="toolbar crm-filters">
        <div class="search-box">${icon("search", 16)}<input type="search" id="ctQ" data-help-f="search" aria-label="${esc(t("crm.ct.search"))}" placeholder="${esc(t("crm.ct.search"))}" value="${esc(f.q)}"></div>
        ${f.customer ? `<a class="btn small" id="ctAll" href="#/crm/contacts" aria-label="${esc(t("crm.ct.allCustomers", { c: f.customer }))}">${esc(t("crm.ct.ofCustomer", { c: f.customer }))} ${icon("x", 14)}</a>` : ""}
        <select id="ctSort" class="crm-sort-phone" data-help-f="sort" aria-label="${esc(t("common.sortBy"))}">${SORTABLE.map(([k, l]) => sortOf(k, t(l), "↑") + sortOf("-" + k, t(l), "↓")).join("")}</select>
        <span class="count" id="ctCount" role="status">${this.countText()}</span></div>`;
      let body;
      if (error) body = `<div class="empty crm-error" role="alert"><p>${esc(crmErrorText(error))}</p><button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div>`;
      else if (!data) body = `<div class="empty" role="status">${esc(t("common.loading"))}</div>`;
      else if (!data.items.length) {
        const filtered = f.q || f.customer;
        body = `<div class="empty"><p>${esc(t(filtered ? "crm.ct.noneFound" : "crm.ct.none"))}</p>${!filtered && toCustomers ? `<a class="btn" href="#${CUSTOMERS}">${esc(t("crm.ct.toCustomers"))}</a>` : ""}</div>`;
      } else body = contactsTableHtml(data.items, { sort: f.sort, opens: () => toCustomers }) + pagerHtml(f.page, Math.ceil(data.total / f.size));
      $("#view").innerHTML = pageHead(t("crm.ct.title"), t("crm.ct.subtitle"), helpButtonOf(CONTACTS)) + `<div class="card" id="ctList" tabindex="-1">${tools}${body}</div>`;
      decorateScreen(CONTACTS);
      this.bind();
    },
    countText: () => (loading ? esc(t("common.loading")) : data && !error ? esc(t("common.records", { n: fmtInt(data.total) })) : ""),
    bind() {
      const reload = async () => {
        const wait = this.load();
        if ($("#ctCount")) $("#ctCount").innerHTML = this.countText(); // the list stays while the next one is read
        if ($("#ctList")) $("#ctList").setAttribute("aria-busy", "true");
        if (!(await wait)) return;
        const typed = $("#ctQ") ? $("#ctQ").value : "";
        redraw(() => this.render(), { or: ["[data-page]", "#ctList"] });
        // typed further meanwhile: kept, its own search is on its way
        if ($("#ctQ") && document.activeElement === $("#ctQ") && $("#ctQ").value !== typed) $("#ctQ").value = typed;
      };
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload());
      $("#ctQ").addEventListener("input", (e) => debounce(() => { f.q = e.target.value.trim(); f.page = 1; reload(); }, 350));
      $("#ctSort").addEventListener("change", (e) => { f.sort = e.target.value; f.page = 1; reload(); });
      $$("[data-sort]").forEach((b) => b.addEventListener("click", () => { f.sort = nextSort(f.sort, b.dataset.sort); f.page = 1; reload(); }));
      bindPager($("#view"), f.page, (p) => { f.page = p; reload(); });
    },
  };
}
