/* PowerERP: CRM > Pipeline by owner (decisions 0039 T6, 0041 §2.5; wave W2 task B; screen crm.report, plan feature
   crm.advanced): per owner (salesperson) and currency, the open pipeline (count, expected and weighted value), the won
   and the lost closed in the period, and the overdue activities per assignee; the totals per currency on top (amounts
   in different currencies are never added). The leads are those of the user's record scope (own / team / all).
   GET /api/v1/crm/reports/owners?from=&to=&team=&salesperson=. #/crm/report (the route and the menu entry are wired
   by the integrator: static/js/routes.js MENU { k: "crm.report", route: "/crm/report" }, router.js). */
import { $, $$, api, esc, fmtInt, money, t } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { debouncer, navGuard } from "../state.js";
import { pageHead } from "../views.js";
import { API, LEAD_ROUTE, crmErrorText } from "./crm-common.js";
import { ownerLabel, reportQuery, reportRows } from "./crm-views.js";
import { listFilters } from "./pipeline.js";

export const REPORT = "crm.report";
// The filters, kept while the app is open: the current quarter by default
export const reportFilters = { from: "", to: "", team: "", salesperson: "" };
export function quarterOf(d = new Date()) {
  const q = Math.floor(d.getMonth() / 3);
  const pad = (n) => String(n).padStart(2, "0");
  const end = new Date(d.getFullYear(), q * 3 + 3, 0);
  return { from: `${d.getFullYear()}-${pad(q * 3 + 1)}-01`, to: `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())}` };
}

// The table of the report (pure: tests/js/crm-views.test.mjs)
export function reportTableHtml(report) {
  const rows = reportRows(report);
  if (!rows.length) return `<div class="empty"><p>${esc(t("crm.report.none"))}</p></div>`;
  const th = (k, cls = "num") => `<th scope="col" class="${cls}">${esc(t("crm.report.col." + k))}</th>`;
  const td = (k, v, cls = "num") => `<td class="${cls}" data-label="${esc(t("crm.report.col." + k))}">${v}</td>`;
  const amt = (x, k) => (x ? esc(money(x[k], x.cCurrency)) : "—");
  const cnt = (x, k) => (x ? esc(fmtInt(x[k])) : "—");
  const body = rows.map((r) => {
    const x = r.line;
    const who = r.owner ? `<a href="#${LEAD_ROUTE}?view=list" data-owner="${esc(r.owner)}">${esc(ownerLabel(r.owner))}</a>` : `<span class="muted">${esc(ownerLabel(r.owner))}</span>`;
    return `<tr class="${r.first ? "crm-rep-first" : "crm-rep-more"}">
      ${td("owner", r.first ? `<b>${who}</b>` : `<span class="sr-only">${esc(ownerLabel(r.owner))}</span>`, "crm-wrap")}
      ${td("currency", x ? esc(x.cCurrency) : "—", "")}
      ${td("openCount", cnt(x, "openCount"))}${td("dOpen", amt(x, "dOpen"))}${td("dWeighted", amt(x, "dWeighted"))}
      ${td("wonCount", cnt(x, "wonCount"))}${td("dWon", amt(x, "dWon"))}
      ${td("lostCount", cnt(x, "lostCount"))}${td("dLost", amt(x, "dLost"))}
      ${td("overdue", r.first ? (r.overdue ? `<span class="badge crm-due-overdue">${esc(fmtInt(r.overdue))}</span>` : "0") : "")}</tr>`;
  }).join("");
  const foot = (report.totals || []).map((x) => `<tr class="crm-rep-total">
      ${td("owner", `<b>${esc(t("crm.report.total"))}</b>`, "")}${td("currency", esc(x.cCurrency), "")}
      ${td("openCount", cnt(x, "openCount"))}${td("dOpen", amt(x, "dOpen"))}${td("dWeighted", amt(x, "dWeighted"))}
      ${td("wonCount", cnt(x, "wonCount"))}${td("dWon", amt(x, "dWon"))}${td("lostCount", cnt(x, "lostCount"))}${td("dLost", amt(x, "dLost"))}
      ${td("overdue", "")}</tr>`).join("");
  return `<div class="table-wrap"><table class="grid crm-table crm-report-table" aria-describedby="crmRepCaption">
    <thead><tr>${th("owner", "")}${th("currency", "")}${th("openCount")}${th("dOpen")}${th("dWeighted")}${th("wonCount")}${th("dWon")}${th("lostCount")}${th("dLost")}${th("overdue")}</tr></thead>
    <tbody>${body}</tbody>${foot ? `<tfoot>${foot}</tfoot>` : ""}</table></div>`;
}

// The figures on top: per currency, the open pipeline, the weighted value and the won value
export function reportKpisHtml(report) {
  const totals = (report && report.totals) || [];
  if (!totals.length) return "";
  const kpi = (label, value, meta) => `<div class="card kpi"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="meta">${esc(meta)}</div></div>`;
  return `<div class="kpis crm-kpis crm-rep-kpis">${totals.map((x) => kpi(t("crm.report.kpi.open", { c: x.cCurrency }), money(x.dOpen, x.cCurrency),
    t("crm.report.kpi.openMeta", { n: fmtInt(x.openCount), w: money(x.dWeighted, x.cCurrency) }))
    + kpi(t("crm.report.kpi.won", { c: x.cCurrency }), money(x.dWon, x.cCurrency), t("crm.report.kpi.wonMeta", { n: fmtInt(x.wonCount), l: fmtInt(x.lostCount) }))).join("")}</div>`;
}

export function crmReportView() {
  let data = null, teams = [], error = null, loading = false;
  let seq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  const f = reportFilters;
  if (!f.from && !f.to) Object.assign(f, quarterOf());
  return {
    async load() {
      const n = ++seq;
      loading = true;
      try {
        teams = await lookupRows("crm_teams");
        const r = await api(`${API}reports/owners?${reportQuery(f)}`);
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
      const opt = (v, l) => `<option value="${esc(v)}" ${String(v) === String(f.team) ? "selected" : ""}>${esc(l)}</option>`;
      const field = (id, label, html) => `<div class="field"><label for="${id}">${esc(label)}</label>${html}</div>`;
      const filters = `<form class="card crm-rep-filters" id="crmRepForm" novalidate><div class="card-body"><div class="form-grid">
        ${field("crmRepFrom", t("crm.report.from"), `<input type="date" id="crmRepFrom" data-rf="from" data-help-f="from" value="${esc(f.from)}">`)}
        ${field("crmRepTo", t("crm.report.to"), `<input type="date" id="crmRepTo" data-rf="to" data-help-f="to" value="${esc(f.to)}">`)}
        ${field("crmRepTeam", t("crm.lead.cTeam"), `<select id="crmRepTeam" data-rf="team" data-help-f="team">${opt("", t("crm.pipe.allTeams"))}${teams.map((r) => opt(r.code, r.label || r.code)).join("")}</select>`)}
        ${field("crmRepOwner", t("crm.lead.cSalesperson"), `<input type="text" id="crmRepOwner" data-rf="salesperson" data-help-f="salesperson" value="${esc(f.salesperson)}" autocomplete="off">`)}
        </div><p class="help" id="crmRepCaption">${esc(t("crm.report.caption"))}${data && data.scope && data.scope !== "all" ? " " + esc(t("crm.report.scope." + data.scope)) : ""}</p>
        <span class="count" role="status">${loading ? esc(t("common.loading")) : ""}</span></div></form>`;
      let body;
      if (error) {
        body = `<div class="card"><div class="empty crm-error" role="alert"><p>${esc(crmErrorText(error))}</p>
          <button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div></div>`;
      } else if (!data) {
        body = `<div class="card"><div class="empty" role="status">${esc(t("common.loading"))}</div></div>`;
      } else {
        body = reportKpisHtml(data) + `<div class="card">${reportTableHtml(data)}</div>`;
      }
      $("#view").innerHTML = pageHead(t("crm.report.title"), t("crm.report.subtitle"), helpButtonOf(REPORT)) + filters + body;
      decorateScreen(REPORT);
      this.bind();
    },
    bind() {
      const reload = async (focus) => {
        loading = true;
        if (!(await this.load())) return;
        this.render();
        const el = focus ? $(focus) : null;
        if (el) el.focus();
      };
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload("#crmRetry"));
      const form = $("#crmRepForm");
      if (form) form.addEventListener("submit", (e) => { e.preventDefault(); reload(); });
      $$("[data-rf]").forEach((el) => {
        const go = () => { f[el.dataset.rf] = el.value.trim(); reload("#" + el.id); };
        if (el.tagName === "INPUT" && el.type === "text") el.addEventListener("input", () => debounce(go, 450));
        else el.addEventListener("change", go);
      });
      // an owner opens the pipeline list of that owner
      $$("[data-owner]").forEach((a) => a.addEventListener("click", (e) => {
        e.preventDefault();
        Object.assign(listFilters, { salesperson: a.dataset.owner, team: f.team, status: "open", type: "opportunity", page: 1 });
        location.hash = `#${LEAD_ROUTE}?view=list`;
      }));
    },
  };
}
