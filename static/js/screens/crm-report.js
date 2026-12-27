/* PowerERP: CRM > Pipeline by owner (decisions 0039 T6, 0041 §2.5; wave W2 task B; screen crm.report, plan feature
   crm.advanced): per owner (salesperson) and currency, the open pipeline (count, expected and weighted value), the won
   and the lost closed in the period, and the overdue activities per assignee; the totals per currency on top (amounts
   in different currencies are never added). The leads are those of the user's record scope (own / team / all).
   GET /api/v1/crm/reports/owners?from=&to=&team=&salesperson=. #/crm/report
   Above the table, two charts (decision 0046 §D4), one group per currency: the funnel (the open opportunities per stage,
   GET /api/v1/crm/reports/funnel) and one bar per owner (the figures of the table). Each is a list with its values
   written, the bars are decoration: the table stays the source, and a funnel that fails leaves it there. */
import { $, $$, api, esc, fmtInt, t } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { debouncer, navGuard } from "../state.js";
import { keptState, pageHead } from "../views.js";
import { API, LEAD_ROUTE, SALESPERSONS, crmErrorText, crmMoney, redraw, stageColors, stageName, userControl, userName } from "./crm-common.js";
import { ownerLabel, reportQuery, reportRows } from "./crm-views.js";
import { listFilters } from "./pipeline.js";

export const REPORT = "crm.report";
// The filters, kept until another user or company: the current quarter by default
export const reportFilters = keptState(() => ({ from: "", to: "", team: "", salesperson: "" }));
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
  const amt = (x, k) => (x ? esc(crmMoney(x[k], x.cCurrency)) : "—");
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
  return `<div class="kpis crm-kpis crm-rep-kpis">${totals.map((x) => kpi(t("crm.report.kpi.open", { c: x.cCurrency }), crmMoney(x.dOpen, x.cCurrency),
    t("crm.report.kpi.openMeta", { n: fmtInt(x.openCount), w: crmMoney(x.dWeighted, x.cCurrency) }))
    + kpi(t("crm.report.kpi.won", { c: x.cCurrency }), crmMoney(x.dWon, x.cCurrency), t("crm.report.kpi.wonMeta", { n: fmtInt(x.wonCount), l: fmtInt(x.lostCount) }))).join("")}</div>`;
}

// ------------------------------------------------------------------ the charts
const amountOf = (v) => Math.max(0, Number(v) || 0);
export const MAX_BARS = 10; // owners drawn per currency; the table has them all
// The bars of one currency: rows [{ name, note, open, weighted, color }]. The whole bar is the open value, its strong part the
// weighted value, all on the scale of the largest one of the group; both values are written.
export function barsHtml(rows, cur) {
  const top = Math.max(...rows.map((r) => amountOf(r.open)), 0);
  const share = (v) => (top ? Math.round((amountOf(v) / top) * 1000) / 1000 : 0);
  return `<ul class="crm-bars">${rows.map((r) => `<li class="${r.color || ""}"><span class="crm-bar-name">${esc(r.name)}${r.note ? ` <span class="muted">${esc(r.note)}</span>` : ""}</span>
    <span class="crm-bar" aria-hidden="true"><i class="open" style="--p:${share(r.open)}"></i><i class="weighted" style="--p:${Math.min(share(r.weighted), share(r.open))}"></i></span>
    <span class="crm-bar-value"><b>${esc(crmMoney(r.open, cur))}</b> <span class="muted">${esc(t("crm.report.chart.weighted", { v: crmMoney(r.weighted, cur) }))}</span></span></li>`).join("")}</ul>`;
}
// The groups of the funnel: [{ cur, rows }], the stages in the order of the kanban, an empty one at 0 (a gap in the
// funnel is an information); a won stage holds no open opportunity: left out while it is empty. The count of a stage is
// written only when all its opportunities are in that currency (the server counts them together). A stage without an amount
// has a total of 0, or none: with no total anywhere there is one group without a currency, never "no open opportunity".
export function funnelGroups(funnel) {
  const colors = stageColors(funnel && funnel.stages);
  const stages = ((funnel && funnel.stages) || []).filter((s) => s.count > 0 || (!s.lWon && s.lActive !== false));
  const curs = [...new Set(stages.flatMap((s) => (s.totals || []).map((x) => x.cCurrency)))].sort();
  if (!curs.length && stages.some((s) => s.count > 0)) curs.push("");
  return curs.map((cur) => ({ cur, rows: stages.map((s) => {
    const alone = (s.totals || []).length === 1 || (s.count > 0 && !(s.totals || []).length && curs.length === 1);
    const x = (s.totals || []).find((y) => y.cCurrency === cur);
    return { name: stageName(s) + (s.lActive === false ? ` (${t("crm.pipe.inactive")})` : ""), note: alone && (x || !(s.totals || []).length) ? t("crm.pipe.count", { n: fmtInt(s.count) }) : "",
      open: x ? x.dRevenue : "0", weighted: x ? x.dWeighted : "0", color: colors[s.cCode] };
  }) }));
}
// The groups of the owners: those with an open opportunity in the currency (one without an expected revenue too: its bar
// is at 0), the largest first
export function ownerGroups(report, people = []) {
  const curs = ((report && report.totals) || []).map((x) => x.cCurrency);
  return curs.map((cur) => {
    const rows = ((report && report.owners) || []).map((o) => ({ o, x: (o.byCurrency || []).find((y) => y.cCurrency === cur) }))
      .filter(({ x }) => x && (Number(x.openCount) > 0 || amountOf(x.dOpen) > 0))
      .map(({ o, x }) => ({ name: o.cSalesperson ? userName(people, o.cSalesperson) : ownerLabel(""), note: t("crm.pipe.count", { n: fmtInt(x.openCount) }), open: x.dOpen, weighted: x.dWeighted }))
      .sort((a, b) => amountOf(b.open) - amountOf(a.open));
    return { cur, rows: rows.slice(0, MAX_BARS), more: rows.length - MAX_BARS };
  }).filter((g) => g.rows.length);
}
const legend = () => `<p class="crm-legend"><span class="weighted">${esc(t("crm.report.col.dWeighted"))}</span><span class="open">${esc(t("crm.report.chart.open"))}</span></p>`;
export function chartHtml(groups, empty) {
  if (!groups.length) return `<p class="muted">${esc(empty)}</p>`;
  return legend() + groups.map((g) => `<div class="crm-bar-group" ${g.cur ? `role="group" aria-label="${esc(g.cur)}"` : ""}>${groups.length > 1 || g.cur ? `<h3>${esc(g.cur)}</h3>` : ""}${barsHtml(g.rows, g.cur)}
    ${g.more > 0 ? `<p class="help">${esc(t("crm.report.chart.more", { n: fmtInt(MAX_BARS) }))}</p>` : ""}</div>`).join("");
}
// The body of the funnel's card: loading, an error with a retry, the bars
export function funnelHtml({ data, error }) {
  if (error) return `<div class="crm-error" role="alert"><p>${esc(crmErrorText(error))}</p><button type="button" class="btn small" id="crmFunnelRetry">${icon("rotate", 14)} ${esc(t("crm.retry"))}</button></div>`;
  if (!data) return `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
  return chartHtml(funnelGroups(data), t("crm.report.chart.none"));
}

export function crmReportView() {
  let data = null, teams = [], people = [], error = null, loading = false;
  let funnel = { data: null, error: null };
  let seq = 0, funnelSeq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  const f = reportFilters;
  if (!f.from && !f.to) Object.assign(f, quarterOf());
  return {
    async load() {
      const n = ++seq;
      loading = true;
      this.loadFunnel(); // beside the table: neither waits for the other
      try {
        [teams, people] = await Promise.all([lookupRows("crm_teams"), lookupRows(SALESPERSONS)]); // people: [] when the role may not read it
        if (!Array.isArray(people)) people = [];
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
    async loadFunnel() {
      const n = ++funnelSeq;
      const q = reportQuery({ team: f.team, salesperson: f.salesperson });
      let next;
      try { next = { data: await api(`${API}reports/funnel${q ? "?" + q : ""}`), error: null }; } catch (e) { next = { data: null, error: e }; }
      if (n !== funnelSeq || !live()) return;
      funnel = next;
      this.drawFunnel();
    },
    drawFunnel() {
      const box = $("#crmFunnel");
      if (!box) return; // the screen is not drawn yet: render() shows it
      redraw(() => { box.innerHTML = funnelHtml(funnel); }, { or: "#crmFunnel" });
      this.bindFunnel();
    },
    bindFunnel() {
      if ($("#crmFunnelRetry")) $("#crmFunnelRetry").addEventListener("click", () => { funnel = { data: null, error: null }; this.drawFunnel(); this.loadFunnel(); });
    },
    // The two charts; nothing to draw without an opportunity in the report
    chartsHtml() {
      const card = (id, title, body) => `<section class="card" aria-labelledby="${id}T"><div class="card-head"><h2 id="${id}T">${esc(title)}</h2></div><div class="card-body" id="${id}" tabindex="-1">${body}</div></section>`;
      return `<div class="crm-charts">${card("crmFunnel", t("crm.report.chart.funnel"), funnelHtml(funnel))}${card("crmOwners", t("crm.report.chart.owners"), chartHtml(ownerGroups(data, people), t("crm.report.chart.none")))}</div>`;
    },
    render() {
      if (!live()) return;
      const opt = (v, l) => `<option value="${esc(v)}" ${String(v) === String(f.team) ? "selected" : ""}>${esc(l)}</option>`;
      const field = (id, label, html) => `<div class="field"><label for="${id}">${esc(label)}</label>${html}</div>`;
      const filters = `<form class="card crm-rep-filters" id="crmRepForm" novalidate><div class="card-body"><div class="form-grid">
        ${field("crmRepFrom", t("crm.report.from"), `<input type="date" id="crmRepFrom" data-rf="from" data-help-f="from" value="${esc(f.from)}">`)}
        ${field("crmRepTo", t("crm.report.to"), `<input type="date" id="crmRepTo" data-rf="to" data-help-f="to" value="${esc(f.to)}">`)}
        ${field("crmRepTeam", t("crm.lead.cTeam"), `<select id="crmRepTeam" data-rf="team" data-help-f="team">${opt("", t("crm.pipe.allTeams"))}${teams.map((r) => opt(r.code, r.label || r.code)).join("")}</select>`)}
        ${field("crmRepOwner", t("crm.lead.cSalesperson"), userControl({ id: "crmRepOwner", rows: people, value: f.salesperson, empty: t("common.all"), attrs: 'data-rf="salesperson" data-help-f="salesperson"' }))}
        </div><p class="help" id="crmRepCaption">${esc(t("crm.report.caption"))}${data && data.scope && data.scope !== "all" ? " " + esc(t("crm.report.scope." + data.scope)) : ""}</p>
        <span class="count" role="status">${loading ? esc(t("common.loading")) : ""}</span></div></form>`;
      let body;
      if (error) {
        body = `<div class="card"><div class="empty crm-error" role="alert"><p>${esc(crmErrorText(error))}</p>
          <button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div></div>`;
      } else if (!data) {
        body = `<div class="card"><div class="empty" role="status">${esc(t("common.loading"))}</div></div>`;
      } else {
        body = reportKpisHtml(data) + this.chartsHtml() + `<div class="card">${reportTableHtml(data)}</div>`;
      }
      $("#view").innerHTML = pageHead(t("crm.report.title"), t("crm.report.subtitle"), helpButtonOf(REPORT)) + filters + body;
      decorateScreen(REPORT);
      this.bind();
    },
    bind() {
      const reload = async () => {
        loading = true;
        if (await this.load()) redraw(() => this.render(), { or: "#crmRepFrom" });
      };
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload());
      this.bindFunnel();
      const form = $("#crmRepForm");
      if (form) form.addEventListener("submit", (e) => { e.preventDefault(); reload(); });
      $$("[data-rf]").forEach((el) => {
        const go = () => { f[el.dataset.rf] = el.value.trim(); reload(); };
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
