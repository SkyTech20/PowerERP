/* PowerERP: the quotes of an opportunity on the lead form (decision 0041 §4 and §13, wave 7 task D).
   - "Create quote": POST /api/v1/quotes {iOpportunity, cCustomer} (iOpportunity = the lead's number, iNo: the lead API
     never gives its id), then the quote editor #/sales/quotes/<id>. Only an open opportunity with a customer, for a
     role with sales.quotes:create.
   - The "Quotes" list of the related panel: GET /api/v1/crm/leads/<no>/quotes ({items} or a list). Hidden when the
     route is not there (404), the role or the plan does not open the quotes (403), or the role cannot view them.
   Pure functions but createQuote / loadQuotes (no DOM at import): tests/js/crm.test.mjs runs them in Node. */
import { api, enc, esc, t } from "../core.js";
import { icon } from "../icons.js";
import { API, crmMoney, tOr } from "./crm-common.js";

export const QUOTES = "sales.quotes"; // the screen (permissions) of the quotes
export const QUOTE_ROUTE = "/sales/quotes"; // the quote editor: #/sales/quotes/<id>
export const QUOTES_API = "v1/quotes";

// The opportunity can make a quote (the server checks it again: 409 invalid_status, 422 required/cCustomer)
export const quotable = (lead) => !!lead && !!lead.iNo && lead.cType === "opportunity" && lead.cStatus === "open";
// The button is shown: a quotable opportunity and a role that creates quotes
export const canCreateQuote = (lead, can) => quotable(lead) && can(QUOTES, "create");
export const quoteBody = (lead) => ({ iOpportunity: Number(lead.iNo), cCustomer: lead.cCustomer || "" });
export const quoteHref = (id) => `#${QUOTE_ROUTE}/${enc(id)}`;
// The rows of GET .../quotes: a list or {items}
export const quoteItems = (r) => (Array.isArray(r) ? r : r && Array.isArray(r.items) ? r.items : []);

// Create the quote of the opportunity and answer where to go (the editor of the new quote)
export async function createQuote(lead) {
  const q = await api(QUOTES_API, { method: "POST", body: quoteBody(lead) });
  return quoteHref(q.id);
}

// {items, hidden, error}: hidden when the quotes are not there for this user (404 / 403), error otherwise
export async function loadQuotes(no) {
  try {
    return { items: quoteItems(await api(`${API}leads/${enc(no)}/quotes`)), hidden: false, error: null };
  } catch (e) {
    if (e.status === 404 || e.status === 403) return { items: [], hidden: true, error: null };
    return { items: null, hidden: false, error: e };
  }
}

const statusOf = (q) => q.cStatus || (q.revision && q.revision.cStatus) || "";
const totalOf = (q) => q.dTotal ?? (q.revision && q.revision.dTotal) ?? "";
export const quoteStatusText = (s) => tOr("crm.quote.st." + s, s);

// The list of the related panel (escaped; newest first as the server sends them)
export function quotesListHtml(items) {
  if (!items.length) return `<p class="muted">${esc(t("crm.quote.none"))}</p>`;
  return `<ul class="crm-rel-list crm-quotes">${items.map((q) => {
    const no = q.cQuoteNo || `#${q.id}`;
    const rev = q.iCurrentRevision > 1 ? ` <span class="muted">${esc(t("crm.quote.rev", { n: q.iCurrentRevision }))}</span>` : "";
    const st = statusOf(q);
    const total = totalOf(q);
    return `<li><a href="${quoteHref(q.id)}">${esc(no)}</a>${rev} ${st ? `<span class="badge crm-quote-${esc(st)}">${esc(quoteStatusText(st))}</span>` : ""}
      ${total !== "" ? `· <span class="muted crm-quote-total">${esc(crmMoney(total, q.cCurrency))}</span>` : ""}</li>`;
  }).join("")}</ul>`;
}

// The block of the related panel: "" when hidden; loading, error (with a retry), empty or the list
export function quotesBlockHtml(state) {
  if (!state || state.hidden) return "";
  let body;
  if (state.error) body = `<div class="crm-error" role="alert"><p>${esc(t("crm.quote.loadError"))}</p><button type="button" class="btn small" id="crmQuotesRetry">${icon("rotate", 14)} ${esc(t("crm.retry"))}</button></div>`;
  else if (!state.items) body = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
  else body = quotesListHtml(state.items);
  return `<div class="crm-rel-block crm-rel-quotes" data-help-f="quotes"><h3>${esc(t("crm.quote.title"))}</h3>${body}</div>`;
}
