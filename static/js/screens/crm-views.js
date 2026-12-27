/* PowerERP: CRM saved views, timeline items, related panel, badges and the owner report (decisions 0039 T6, 0041
   §2.3 and §2.5; wave W2 task B). Pure functions and HTML builders (no DOM at import): tests/js/crm-views.test.mjs
   runs them in Node. The screens wire them: pipeline.js (the views of the kanban and the list), lead.js (history,
   related panel, duplicate and score badges), crm-report.js (the owner report).
   - Saved views: GET / POST / PUT / DELETE /api/v1/saved-views (screen crm.pipeline): filters (mode board | list,
     type, team, stage, salesperson, status, active, tag, q), sort, columns. A shared view needs
     crm.pipeline:edit_shared_views. */
import { enc, esc, fmtInt, t } from "../core.js";
import { fmtStamp } from "../stamp.js";
import { icon } from "../icons.js";
import { LEAD_ROUTE, PIPELINE, crmMoney, mailLink, telLink, tOr } from "./crm-common.js";

export const VIEWS_API = "v1/saved-views";
export const VIEW_FILTERS = ["type", "team", "stage", "salesperson", "status", "active", "tag", "q"];
// The columns of the list: [key, label key, numeric]; iNo and cName are always shown
export const LIST_COLUMNS = [
  ["iNo", "crm.lead.iNo"], ["cName", "crm.lead.cName"], ["cType", "crm.lead.cType"], ["cTeam", "crm.lead.cTeam"],
  ["cStage", "crm.lead.cStage"], ["cSalesperson", "crm.lead.cSalesperson"], ["cCustomer", "crm.lead.cCustomer"],
  ["dExpectedRevenue", "crm.lead.dExpectedRevenue", true], ["dProbability", "crm.lead.dProbability", true],
  ["dExpectedClose", "crm.lead.dExpectedClose"], ["cPriority", "crm.lead.cPriority"], ["cSource", "crm.lead.cSource"],
  ["dCreated", "crm.views.col.dCreated"], ["cStatus", "crm.lead.cStatus"],
];
export const FIXED_COLUMNS = ["iNo", "cName"];
export const DEFAULT_COLUMNS = ["iNo", "cName", "cType", "cStage", "cSalesperson", "dExpectedRevenue", "dProbability", "dExpectedClose", "cPriority", "cStatus"];

// The columns a view shows, in the list's order (iNo and cName always; an unknown column is left out)
export function viewColumns(cols) {
  const want = new Set([...(cols && cols.length ? cols : DEFAULT_COLUMNS), ...FIXED_COLUMNS]);
  return LIST_COLUMNS.map(([k]) => k).filter((k) => want.has(k));
}

// What a view keeps of the screen: the filters that are set (the board: team and salesperson only), the sort, the
// columns of the list
export function viewBody(mode, listFilters, boardState, columns) {
  if (mode === "board") {
    const filters = { mode: "board" };
    if (boardState.team) filters.team = boardState.team;
    if (boardState.salesperson) filters.salesperson = boardState.salesperson;
    return { filters, sort: "", columns: [] };
  }
  const filters = { mode: "list" };
  VIEW_FILTERS.forEach((k) => { if (listFilters[k] !== "" && listFilters[k] != null) filters[k] = listFilters[k]; });
  return { filters, sort: listFilters.sort || "", columns: viewColumns(columns) };
}

// Put a view on the screen's state: the list filters (the others cleared, page 1), the board's team / salesperson,
// the columns. Returns the mode the view opens ("board" | "list").
export function applyView(view, listFilters, boardState) {
  const f = (view && view.filters) || {};
  const mode = f.mode === "board" ? "board" : "list";
  if (mode === "board") {
    boardState.team = f.team || "";
    boardState.salesperson = f.salesperson || "";
  } else {
    VIEW_FILTERS.forEach((k) => { listFilters[k] = k === "active" ? (f.active === undefined ? "true" : String(f.active)) : (f[k] ?? ""); });
    listFilters.sort = view.sort || "-iNo";
    listFilters.page = 1;
  }
  return mode;
}

// The view the screen opens with: mine first, then my team's, then the company's
export function defaultView(views) {
  const d = (views || []).filter((v) => v.isDefault);
  return d.find((v) => v.mine) || d.find((v) => v.shared && v.team) || d.find((v) => v.shared) || null;
}

// The views of a mode, grouped: mine, my teams', the company's (a view without a mode is a list view)
export function groupViews(views, mode) {
  const of = (views || []).filter((v) => ((v.filters && v.filters.mode) || "list") === mode);
  return {
    mine: of.filter((v) => v.mine && !v.shared),
    team: of.filter((v) => v.shared && v.team),
    company: of.filter((v) => v.shared && !v.team),
  };
}

// May the user change / delete this view? Their own, or a shared one with edit_shared_views
export const mayEditView = (v, canShare) => !!v && (v.shared ? !!canShare : !!v.mine);

// The selector of the saved views and its buttons (the toolbar of the kanban and of the list)
export function viewsBarHtml({ views, mode, current, error = null, canShare = false }) {
  if (error) {
    return `<span class="crm-views" data-help-f="views"><span class="muted" role="status">${esc(t("crm.views.loadError"))}</span>
      <button type="button" class="btn small" id="crmViewsRetry">${esc(t("crm.retry"))}</button></span>`;
  }
  if (!views) return `<span class="crm-views muted" role="status">${esc(t("common.loading"))}</span>`;
  const g = groupViews(views, mode);
  const opt = (v) => `<option value="${v.id}" ${current && String(current.id) === String(v.id) ? "selected" : ""}>${esc(v.name)}${v.isDefault ? " (" + esc(t("crm.views.default")) + ")" : ""}</option>`;
  const group = (key, list) => (list.length ? `<optgroup label="${esc(t("crm.views.group." + key))}">${list.map(opt).join("")}</optgroup>` : "");
  const cur = current && views.find((v) => String(v.id) === String(current.id));
  return `<span class="crm-views" data-help-f="views">
    <label class="crm-inline">${esc(t("crm.views.label"))} <select id="crmView" aria-describedby="crmViewHint">
      <option value="">${esc(t("crm.views.none"))}</option>${group("mine", g.mine)}${group("team", g.team)}${group("company", g.company)}</select></label>
    <span class="sr-only" id="crmViewHint">${esc(t("crm.views.hint"))}</span>
    <button type="button" class="btn small" id="crmViewSave">${icon("plus", 14)} ${esc(t("crm.views.save"))}</button>
    ${cur && mayEditView(cur, canShare) ? `<button type="button" class="btn small" id="crmViewUpdate">${esc(t("crm.views.update"))}</button>
      <button type="button" class="btn small danger" id="crmViewDelete" aria-label="${esc(t("crm.views.deleteOne", { n: cur.name }))}">${icon("trash", 14)}</button>` : ""}</span>`;
}

// The fields of the "save a view" dialog (crm-dialog.js formDialog)
export function viewDialogFields({ mode, view = null, canShare = false, teams = [], columns = DEFAULT_COLUMNS }) {
  const fields = [
    { id: "name", label: t("crm.views.name"), value: view ? view.name : "", required: true, help: t("crm.views.name.help") },
    { id: "isDefault", label: t("crm.views.isDefault"), type: "checkbox", value: view ? view.isDefault : false },
  ];
  if (canShare) {
    fields.push({ id: "shared", label: t("crm.views.shared"), type: "checkbox", value: view ? view.shared : false, help: t("crm.views.shared.help") });
    fields.push({ id: "team", label: t("crm.views.team"), type: "select", value: view ? view.team : "", enabledBy: "shared",
      options: [["", t("crm.views.team.all")], ...teams.map((r) => [r.code, r.label || r.code])] });
  }
  if (mode === "list") {
    const on = new Set(viewColumns(columns));
    LIST_COLUMNS.filter(([k]) => !FIXED_COLUMNS.includes(k)).forEach(([k, l]) => fields.push({ id: "col_" + k, label: t("crm.views.col", { c: t(l) }), type: "checkbox", value: on.has(k) }));
  }
  return fields;
}

// The body of POST / PUT from the dialog's values
export function viewPayload(values, mode, listFilters, boardState) {
  const cols = LIST_COLUMNS.map(([k]) => k).filter((k) => FIXED_COLUMNS.includes(k) || values["col_" + k]);
  const body = { screen: PIPELINE, name: String(values.name || "").trim(), isDefault: !!values.isDefault, ...viewBody(mode, listFilters, boardState, cols) };
  if ("shared" in values) { body.shared = !!values.shared; body.team = body.shared ? values.team || "" : ""; }
  return body;
}

// ------------------------------------------------------------------ badges (tasks A and C expose the data)
// The score of a lead when the server gives one (task C): null otherwise, then no badge
export function scoreOf(lead) {
  if (!lead) return null;
  for (const k of ["iScore", "dScore", "score"]) if (lead[k] !== undefined && lead[k] !== null && lead[k] !== "") return Number(lead[k]);
  return null;
}
export function scoreBadge(lead) {
  const s = scoreOf(lead);
  if (s === null || Number.isNaN(s) || s <= 0) return ""; // 0: no scoring rule scored it (the API always sends "score", task C)
  const level = s >= 70 ? "high" : s >= 40 ? "mid" : "low";
  return `<span class="badge crm-score crm-score-${level}" title="${esc(t("crm.views.score.help"))}">${esc(t("crm.views.score", { n: fmtInt(Math.round(s)) }))}</span>`;
}
// The number of possible duplicates a row carries (task A), 0 when absent
export function duplicatesOf(lead) {
  if (!lead) return 0;
  const v = lead.iDuplicates ?? lead.duplicates ?? lead.duplicatesCount;
  return Array.isArray(v) ? v.length : Number(v) || 0;
}
export const duplicateBadge = (n) => (n > 0 ? `<span class="badge crm-dup">${esc(t("crm.views.dups", { n: fmtInt(n) }))}</span>` : "");
// The duplicates of a lead (GET .../duplicates of task A): a list of leads, or {items}
export const duplicateItems = (r) => (Array.isArray(r) ? r : r && Array.isArray(r.items) ? r.items : []);
export function duplicatesHtml(items) {
  if (!items.length) return "";
  return `<details class="crm-dups" data-help-f="duplicates"><summary>${duplicateBadge(items.length)}</summary><ul>${items.map((d) => {
    const no = d.iNo ?? d.no;
    const name = d.cName || d.cPartnerName || d.cEmail || `#${no}`;
    return `<li>${no != null ? `<a href="#${LEAD_ROUTE}/${enc(no)}">${esc(name)}</a>` : esc(name)}${d.cEmail ? ` <span class="muted">${esc(d.cEmail)}</span>` : ""}</li>`;
  }).join("")}</ul></details>`;
}

// The customers that look like the prospect being converted (GET v1/customers/duplicates, decision 0045 §C8): a
// warning with, for each, a button to link it instead of creating another one. It never blocks.
export function customerDuplicatesHtml(items) {
  if (!items.length) return "";
  const why = (d) => [d.lEmail ? t("crm.dup.reason.email") : "", d.lName ? t("crm.dup.reason.name") : ""].filter(Boolean).join(", ");
  return `<div class="alert warn crm-conv-dups"><p>${esc(t("crm.conv.dups"))}</p><ul>${items.map((d) => `<li>
    <span><b>${esc(d.cName || d.cCode)}</b> <span class="muted">${esc([d.cCode, d.cEmail, why(d)].filter(Boolean).join(" · "))}</span></span>
    <button type="button" class="btn small" data-conv-link="${esc(d.cCode)}" data-name="${esc(d.cName || "")}" aria-label="${esc(t("crm.conv.linkOne", { c: d.cName || d.cCode }))}">${icon("link", 14)} ${esc(t("crm.conv.linkIt"))}</button></li>`).join("")}</ul></div>`;
}

// ------------------------------------------------------------------ the timeline (GET .../history)
// The label of an audited action (create, edit, stage, convert, win, lose, restore, delete...)
export const auditText = (it) => tOr("crm.hist.op." + it.cOp, tOr("crm.hist.op." + it.cEvent, it.cOp || it.cEvent || ""));
export function documentText(it) {
  const kind = t(it.cDocType === "credit" ? "crm.hist.doc.credit" : "crm.hist.doc.invoice");
  return `${kind} ${it.cInvoiceNo || "#" + it.iNo} · ${t("crm.hist.doc.status." + it.cStatus)} · ${crmMoney(it.dTotal, it.cCurrency)}`;
}
// One audit or document item of a timeline (the messages and activities are drawn by lead.js as before)
export function historyItemHtml(it) {
  const by = it.cAuthor ? ` · ${esc(it.cAuthor)}` : "";
  const rec = it.record ? ` · <a href="#${LEAD_ROUTE}/${enc(it.record.iNo)}">${esc(it.record.cName)}</a>` : "";
  if (it.type === "audit") {
    return `<li class="crm-tl-audit"><div class="crm-tl-head">${icon("sliders", 14)} <span>${esc(auditText(it))}</span>
      <span class="muted">${esc(fmtStamp(it.dCreated))}${by}</span></div></li>`;
  }
  if (it.type === "document") {
    return `<li class="crm-tl-document"><div class="crm-tl-head">${icon("file", 14)} <a href="#/sales/invoices/${enc(it.iNo)}">${esc(documentText(it))}</a>
      <span class="muted">${esc(fmtStamp(it.dCreated))}${rec}</span></div></li>`;
  }
  return "";
}

// ------------------------------------------------------------------ the related panel (GET .../related)
export function relatedHtml(r, { canCustomers = false, canInvoices = false } = {}) {
  if (!r) return "";
  const parts = [];
  if (r.customer) {
    const c = r.customer;
    const name = `${esc(c.cName || c.cCode)} <span class="muted">${esc(c.cCode)}</span>`;
    parts.push(`<div class="crm-rel-block"><h3>${esc(t("crm.rel.customer"))}</h3>
      <p>${canCustomers ? `<a href="#/sales/customers/${enc(c.cCode)}">${name}</a>` : name}${c.lCreditHold ? ` <span class="badge crm-lost">${esc(t("crm.rel.creditHold"))}</span>` : ""}</p>
      ${c.cEmail || c.cPhone ? `<p class="muted">${c.cEmail ? mailLink(c.cEmail) : ""}${c.cEmail && c.cPhone ? " · " : ""}${c.cPhone ? telLink(c.cPhone) : ""}</p>` : ""}</div>`);
    const contacts = r.contacts || [];
    parts.push(`<div class="crm-rel-block"><h3>${esc(t("crm.rel.contacts"))} <span class="count">${fmtInt(contacts.length)}</span></h3>
      ${contacts.length ? `<ul class="crm-rel-list">${contacts.map((p) => `<li><b>${esc(p.cName)}</b>${p.lPrimary ? ` <span class="badge">${esc(t("crm.rel.primary"))}</span>` : ""}${p.cTitle ? ` <span class="muted">${esc(p.cTitle)}</span>` : ""}
        ${p.cEmail || p.cPhone || p.cMobile ? `<div class="muted">${[mailLink(p.cEmail), telLink(p.cPhone), telLink(p.cMobile)].filter(Boolean).join(" · ")}</div>` : ""}</li>`).join("")}</ul>`
        : `<p class="muted">${esc(t("crm.rel.noContacts"))}</p>`}</div>`);
  } else {
    parts.push(`<p class="muted">${esc(t("crm.rel.prospect"))}</p>`);
  }
  const o = r.opportunities || { count: 0, items: [], byCurrency: [] };
  parts.push(`<div class="crm-rel-block"><h3>${esc(t(r.customer ? "crm.rel.opps" : "crm.rel.oppsEmail"))} <span class="count">${fmtInt(o.count)}</span></h3>
    ${o.byCurrency && o.byCurrency.length ? `<p class="muted">${o.byCurrency.map((x) => esc(t("crm.rel.oppSum", { v: crmMoney(x.dRevenue, x.cCurrency), w: crmMoney(x.dWeighted, x.cCurrency) }))).join("<br>")}</p>` : ""}
    ${o.items && o.items.length ? `<ul class="crm-rel-list">${o.items.map((x) => `<li><a href="#${LEAD_ROUTE}/${enc(x.iNo)}">${esc(x.cName)}</a>
      <span class="muted">${x.dExpectedRevenue ? esc(crmMoney(x.dExpectedRevenue, x.cCurrency)) : ""}${x.cSalesperson ? " · " + esc(x.cSalesperson) : ""}</span></li>`).join("")}</ul>` : `<p class="muted">${esc(t("crm.rel.noOpps"))}</p>`}</div>`);
  const a = r.activities || { open: 0, overdue: 0 };
  parts.push(`<div class="crm-rel-block"><h3>${esc(t("crm.rel.activities"))}</h3><p>${esc(t("crm.rel.actCounts", { n: fmtInt(a.open) }))}${a.overdue ? ` <span class="badge crm-due-overdue">${esc(t("crm.rel.overdue", { n: fmtInt(a.overdue) }))}</span>` : ""}</p></div>`);
  if (r.quotes) parts.push(`<div class="crm-rel-block"><h3>${esc(t("crm.rel.quotes"))} <span class="count">${fmtInt(r.quotes.count || 0)}</span></h3></div>`);
  if (r.invoices) {
    const inv = r.invoices;
    parts.push(`<div class="crm-rel-block"><h3>${esc(t("crm.rel.invoices"))} <span class="count">${fmtInt(inv.count)}</span></h3>
      ${(inv.byCurrency || []).length ? `<p class="muted">${inv.byCurrency.map((x) => esc(t("crm.rel.invoiced", { v: crmMoney(x.dInvoiced, x.cCurrency), n: fmtInt(x.drafts) }))).join("<br>")}</p>` : ""}
      ${(inv.items || []).length ? `<ul class="crm-rel-list">${inv.items.map((x) => `<li>${canInvoices ? `<a href="#/sales/invoices/${enc(x.iNo)}">${esc(documentText(x))}</a>` : esc(documentText(x))}</li>`).join("")}</ul>` : `<p class="muted">${esc(t("crm.rel.noInvoices"))}</p>`}</div>`);
  }
  return parts.join("");
}

// ------------------------------------------------------------------ the owner report
export const reportQuery = (f) => ["from", "to", "team", "salesperson"].filter((k) => f[k]).map((k) => `${k}=${enc(f[k])}`).join("&");
// One row per owner and currency (the owner's name and overdue count on its first row)
export function reportRows(report) {
  const rows = [];
  for (const o of (report && report.owners) || []) {
    const lines = o.byCurrency.length ? o.byCurrency : [null];
    lines.forEach((x, i) => rows.push({ owner: o.cSalesperson, first: i === 0, span: lines.length, overdue: o.overdue, line: x }));
  }
  return rows;
}
export const ownerLabel = (name) => name || t("crm.report.unassigned");
