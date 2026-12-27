/* PowerERP: Dashboard (decision 0046 D4). First what concerns the user: a greeting with what is late or due, the sales
   figures (open pipeline, sales of the month and the last months), the funnel and "My day"; then the figures of the
   modules and the latest invoices, as before.
   Two requests run together: api/summary (the figures of the modules) and api/v1/dashboard/sales, which holds only the
   blocks the role and the plan may see (pipeline, sales, myDay). A failure of the second one leaves the rest and a
   button to try again; a user with none of its blocks sees the dashboard as it was.
   Amounts of several currencies are never added: the company's one first, the others listed.
   The bars and the line only move on a navigation (.view-enter); the figures count up on the first drawing only. */
import { $, $$, api, esc, fmtInt, lang, money, sourceBadge, statusBadge, t, toast } from "../core.js";
import { icon } from "../icons.js";
import { busy, countUp } from "../motion.js";
import { canOpen } from "../routes.js";
import { can, navGuard, platformShell, user } from "../state.js";
import { pageHead } from "../views.js";
import { recordRoute } from "./activities.js";
import { ACTIVITIES, LEAD_ROUTE, PIPELINE, crmErrorText, crmMoney, dayText, stageName, stateBadge } from "./crm-common.js";

const SALES_ROUTE = "/sales/invoices";
const QUIET_MS = 500; // after the list has moved under the pointer, a second click is not for the row that came there
const locale = () => (lang === "fr" ? "fr-CA" : "en-CA");

// ------------------------------------------------------------------ the rules (no DOM: tests/js/dashboard.test.mjs)
// The blocks the server sent; {} for no answer
export function blocksOf(sales) {
  const out = {};
  for (const k of ["pipeline", "sales", "myDay"]) if (sales && sales[k] != null) out[k] = sales[k];
  return out;
}
// The company's currency: the answer's cCurrency when it gives one, else CAD (the default of money())
export const mainCurrency = (sales) => (sales && sales.cCurrency) || "CAD";
// The rows of a list of totals [{cCurrency, ...}]: the main currency first, the others in the server's order
export function mainFirst(totals, main) {
  const rows = totals || [];
  return [...rows.filter((x) => x.cCurrency === main), ...rows.filter((x) => x.cCurrency !== main)];
}
// The sales month by month, per currency: [{ cur, values }], the main currency first. A month without a sale is 0. A
// company with no sale at all has the main currency, at 0.
export function seriesOf(months, main) {
  const seen = [...new Set((months || []).flatMap((m) => (m.totals || []).map((x) => x.cCurrency)))];
  const curs = mainFirst((seen.length ? seen : [main]).map((cCurrency) => ({ cCurrency })), main).map((x) => x.cCurrency);
  return curs.map((cur) => ({
    cur,
    values: (months || []).map((m) => Number(((m.totals || []).find((x) => x.cCurrency === cur) || {}).dAmount) || 0),
  }));
}
// The change from the previous month, as a ratio; null when a percentage would mean nothing (previous month at zero, or
// negative: more credit notes than sales)
export const changeOf = (now, before) => (before > 0 ? (now - before) / before : null);
export const pctText = (r) => new Intl.NumberFormat(locale(), { style: "percent", maximumFractionDigits: 1, signDisplay: "exceptZero" }).format(r);
// "2026-12": "December 2026", or "Dec" (short)
export function monthText(m, short = false) {
  const [y, mo] = String(m).split("-").map(Number);
  if (!y || !mo) return String(m);
  return new Intl.DateTimeFormat(locale(), short ? { month: "short", timeZone: "UTC" } : { month: "long", year: "numeric", timeZone: "UTC" })
    .format(new Date(Date.UTC(y, mo - 1, 1)));
}
// The points of the line in a 100 x 100 box: { x, y }, zero always inside the scale (zero: the y of the baseline)
export function linePoints(values) {
  const hi = Math.max(0, ...values), lo = Math.min(0, ...values), span = hi - lo || 1;
  const y = (v) => Math.round((8 + ((hi - v) / span) * 88) * 100) / 100;
  return { zero: y(0), points: values.map((v, i) => ({ x: Math.round(((i + 0.5) / values.length) * 10000) / 100, y: y(v) })) };
}
// The rows of the funnel. The bar is the expected revenue in one currency: the main one, or the first that has an
// amount; with no amount anywhere, the number of opportunities. A won or an inactive stage is there only for the cards
// it still has. color: iPos, the stage's place among all the stages (--stage-1 to 6, they wrap), --success for a won
// stage, --neutral for the cards without a stage (cCode "").
export function funnelOf(stages, main) {
  const all = (stages || []).map((s, i) => ({ s, color: s.cCode === "" ? "--neutral" : s.lWon ? "--success" : `--stage-${((s.iPos ?? i) % 6) + 1}`, totals: mainFirst(s.totals, main) }));
  const paid = mainFirst(all.flatMap((r) => r.totals), main).find((x) => Number(x.dRevenue) > 0);
  const cur = paid ? paid.cCurrency : null;
  const rows = all.filter(({ s }) => Number(s.count) > 0 || (!s.lWon && s.lActive !== false)).map(({ s, color, totals }) => {
    const own = totals.find((x) => x.cCurrency === cur);
    return { s, color, count: Number(s.count) || 0, own: own || null, others: totals.filter((x) => x !== own && Number(x.dRevenue)),
      size: cur ? Math.max(0, Number(own && own.dRevenue) || 0) : Number(s.count) || 0 };
  });
  const top = Math.max(0, ...rows.map((r) => r.size));
  return { cur, rows: rows.map((r) => ({ ...r, pct: top ? Math.round((r.size / top) * 1000) / 10 : 0 })) };
}
// What is late or due today, in one line
export function daySentence(day) {
  const parts = [];
  if (day.overdue) parts.push(t("dash.sub.late", { n: fmtInt(day.overdue) }));
  if (day.today) parts.push(t("dash.sub.due", { n: fmtInt(day.today) }));
  return parts.length ? parts.join(" ") : t("dash.sub.clear");
}
// My day once an activity is done, when the server could not be asked again
export function withoutActivity(day, id) {
  const a = day.items.find((x) => String(x.id) === String(id));
  if (!a) return day;
  const k = a.cState === "overdue" ? "overdue" : "today";
  return { ...day, [k]: Math.max(0, (day[k] || 0) - 1), items: day.items.filter((x) => x !== a) };
}

// ------------------------------------------------------------------ the blocks
const headOf = (mod, ic, label) => `<div class="kpi-head mod-${mod}"><span class="kpi-icon">${icon(ic, 20)}</span><div class="label">${esc(label)}</div></div>`;
const othersHtml = (rows) => (rows.length ? `<ul class="dash-others" aria-label="${esc(t("dash.others"))}">${rows.map((r) => `<li>${r}</li>`).join("")}</ul>` : "");

export function pipelineHtml(p, main) {
  const totals = mainFirst(p.totals, main);
  const first = totals[0] || { cCurrency: main, dRevenue: "0", dWeighted: "0" };
  return `<a class="card kpi mod-crm" href="#${LEAD_ROUTE}">${headOf("crm", "contacts", t("dash.pipe"))}
    <div class="value" data-count="pipe">${esc(crmMoney(first.dRevenue, first.cCurrency))}</div>
    <div class="meta">${esc(t("dash.pipe.meta", { n: fmtInt(p.count), w: crmMoney(first.dWeighted, first.cCurrency) }))}</div>
    ${othersHtml(totals.slice(1).map((x) => esc(crmMoney(x.dRevenue, x.cCurrency))))}</a>`;
}

// This month against the previous one: the month is not over, so a lower figure is not drawn as an alert
function changeHtml({ cur, values }, months) {
  const n = values.length;
  if (n < 2) return "";
  const vars = { m: monthText(months[n - 2].cMonth), v: crmMoney(values[n - 2], cur) };
  const r = changeOf(values[n - 1], values[n - 2]);
  if (r == null) return esc(t("dash.month.prev", vars));
  const p = pctText(r), up = /^\+/.test(p), flat = !/[1-9]/.test(p);
  const mark = `<b class="dash-change${up ? " up" : ""}">${flat ? "" : icon(up ? "chevron-up" : "chevron-down", 13)}${esc(p)}</b>`;
  return esc(t("dash.month.vs", { ...vars, p: "\u0001" })).replace("\u0001", () => mark);
}

export function salesHtml(data, main) {
  const months = data.months || [];
  if (!months.length) return "";
  const series = seriesOf(months, main), first = series[0], last = months.length - 1;
  const n = months.length, many = series.length > 1;
  const { zero, points } = linePoints(first.values);
  const some = series.some((s) => s.values.some((v) => v !== 0));
  const path = points.map((p, i) => `${i ? "L" : "M"}${p.x} ${p.y}`).join("");
  // the line is stretched to the card's width; the dots, the months and the amounts under the pointer are HTML
  const plot = `<div class="dash-plot" role="img" aria-label="${esc(t("dash.chart.alt", { n, c: first.cur }))}">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" focusable="false"><path class="dash-area" d="${path}L${points[last].x} ${zero}L${points[0].x} ${zero}Z"/><path class="dash-zero" d="M0 ${zero}H100"/><path class="dash-line" d="${path}"/></svg>
      ${points.map((p, i) => `<span class="dash-pt${i === last ? " last" : ""}" style="left:${p.x}%"><i style="top:${p.y}%"></i><span class="dash-tip"><b>${esc(crmMoney(first.values[i], first.cur))}</b> ${esc(monthText(months[i].cMonth))}</span></span>`).join("")}
    </div>
    <div class="dash-months" aria-hidden="true">${months.map((m) => `<span>${esc(monthText(m.cMonth, true))}</span>`).join("")}</div>`;
  const table = `<details class="dash-amounts"><summary>${esc(t("dash.chart.show"))}</summary><div class="table-wrap"><table class="grid"><thead><tr><th scope="col">${esc(t("dash.chart.month"))}</th>
    ${series.map((s) => `<th scope="col" class="num">${esc(s.cur)}</th>`).join("")}</tr></thead><tbody>
    ${months.map((m, i) => `<tr><th scope="row">${esc(monthText(m.cMonth))}</th>${series.map((s) => `<td class="num">${esc(crmMoney(s.values[i], s.cur))}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`;
  const title = `<a href="#${SALES_ROUTE}">${esc(t("dash.month"))}</a>`;
  return `<section class="card dash-month mod-sales" aria-label="${esc(t("dash.month"))}">
    <div class="dash-month-now"><div class="kpi-head"><span class="kpi-icon">${icon("trend", 20)}</span><h2 class="label">${canOpen(SALES_ROUTE) ? title : esc(t("dash.month"))}</h2></div>
      <div class="value" data-count="month">${esc(crmMoney(first.values[last], first.cur))}</div>
      <div class="meta">${esc(t("dash.month.sub", { m: monthText(months[last].cMonth) }))}</div>
      <div class="meta">${changeHtml(first, months)}</div>
      ${othersHtml(series.slice(1).map((s) => `<b>${esc(crmMoney(s.values[last], s.cur))}</b> ${changeHtml(s, months)}`))}</div>
    <div class="dash-chart">${some ? `<div class="dash-cap">${esc(t(many ? "dash.chart.cur" : "dash.chart", { n, c: first.cur }))}</div>${plot}${table}`
    : `<div class="empty">${esc(t("dash.chart.none", { n }))}</div>`}</div></section>`;
}

export function funnelHtml(stages, main) {
  const { cur, rows } = funnelOf(stages, main);
  const none = !rows.some((r) => r.count);
  const line = (r) => {
    const n = t("dash.funnel.n", { n: fmtInt(r.count) });
    return `<li><span class="dash-stage">${esc(stageName(r.s))}${cur ? `<small>${esc(n)}</small>` : ""}</span>
      <span class="dash-bar" aria-hidden="true"><i style="width:${r.pct}%;min-width:${r.size ? 3 : 0}px;background:var(${r.color}, var(--primary))"></i></span>
      <span class="dash-amt">${esc(cur ? crmMoney(r.own ? r.own.dRevenue : 0, cur) : n)}${r.others.map((x) => `<small>${esc(crmMoney(x.dRevenue, x.cCurrency))}</small>`).join("")}</span></li>`;
  };
  return `<section class="card dash-funnel" aria-label="${esc(t("dash.funnel"))}"><div class="card-head"><h2>${esc(t("dash.funnel"))}</h2>
    <a class="btn small" href="#${LEAD_ROUTE}">${esc(t("dash.funnel.open"))} ${icon("arrow-right", 14)}</a></div>
    <div class="card-body">${none ? `<div class="empty">${esc(t("dash.funnel.none"))}</div>`
    : `<div class="dash-cap">${esc(cur ? t("dash.funnel.amount", { c: cur }) : t("dash.funnel.count"))}</div><ul>${rows.map(line).join("")}</ul>`}</div></section>`;
}

// pending: the ids of the activities whose "Done" is on its way (their button stays busy when the block is drawn again)
export function dayHtml(day, pending = new Set()) {
  const edit = can(ACTIVITIES, "edit"), open = can(PIPELINE);
  const items = day.items || [], more = (day.overdue || 0) + (day.today || 0) - items.length;
  const badges = [day.overdue ? `<span class="badge crm-due-overdue">${esc(t("dash.day.late", { n: fmtInt(day.overdue) }))}</span>` : "",
    day.today ? `<span class="badge crm-due-today">${esc(t("dash.day.today", { n: fmtInt(day.today) }))}</span>` : ""].join(" ");
  const line = (a) => {
    const to = open ? recordRoute(a) : "", wait = pending.has(String(a.id));
    const rec = a.record ? a.record.cName : "";
    return `<li data-act="${esc(a.id)}"><div class="dash-act"><b>${esc(a.cSummary)}</b>
      <div class="muted">${stateBadge(a.cState)} ${esc(dayText(a.dDeadline))}${rec ? ` · ${to ? `<a href="#${esc(to)}">${esc(rec)}</a>` : esc(rec)}` : ""}</div></div>
      ${edit ? `<button type="button" class="btn small" data-done="${esc(a.id)}" ${wait ? 'disabled aria-busy="true"' : ""} aria-label="${esc(t("crm.act.doneOne", { s: a.cSummary }))}">${icon("check", 14)} ${esc(t("crm.act.done"))}</button>` : ""}</li>`;
  };
  return `<div class="card-head"><h2>${esc(t("dash.day"))}</h2><span class="dash-badges">${badges}</span></div>
    <div class="card-body">${items.length ? `<ul>${items.map(line).join("")}</ul>` : more > 0 ? "" : `<div class="empty">${icon("check", 20)}<p>${esc(t("dash.day.none"))}</p></div>`}
    <p class="dash-all">${items.length && more > 0 ? `<span class="muted">${esc(t("dash.day.more", { n: fmtInt(more) }))}</span> ` : ""}<a href="#/crm/activities">${esc(t("dash.day.all"))}</a></p></div>`;
}

// ---------- Dashboard
export function dashboardView() {
  const live = navGuard();
  let data = null, sales = null, failed = false, drawn = false, seq = 0;
  let moved = 0; // when a "Done" last drew the list again (ms)
  const pending = new Set(), finished = new Set();

  // The sales blocks. false: the answer is no longer wanted (the user left, or a later request replaced it)
  async function loadSales() {
    // no screen of the three blocks: nothing to ask
    if (!can(PIPELINE) && !can("sales.invoices") && !can(ACTIVITIES)) return true;
    const n = ++seq;
    let next = null;
    try { next = await api("v1/dashboard/sales"); } catch (e) { /* said on the page, with a button to try again */ }
    if (n !== seq || !live()) return false;
    failed = !next;
    if (next) {
      sales = next;
      // an answer written before a "Done" was finished may still hold it
      if (sales.myDay) finished.forEach((id) => { sales = { ...sales, myDay: withoutActivity(sales.myDay, id) }; });
    }
    return true;
  }

  const salesBlocks = () => {
    if (failed && !sales) {
      return `<div class="card dash-retry" id="dashRetryBox"><span role="status">${esc(t("dash.sales.error"))}</span>
        <button type="button" class="btn small" id="dashRetry">${icon("rotate", 14)} ${esc(t("crm.retry"))}</button></div>`;
    }
    const b = blocksOf(sales), main = mainCurrency(sales);
    const top = (b.pipeline ? pipelineHtml(b.pipeline, main) : "") + (b.sales ? salesHtml(b.sales, main) : "");
    const under = (b.pipeline ? funnelHtml(b.pipeline.stages, main) : "")
      + (b.myDay ? `<section class="card dash-day" id="dashDay" tabindex="-1" aria-label="${esc(t("dash.day"))}">${dayHtml(b.myDay, pending)}</section>` : "");
    return (top ? `<div class="dash-top">${top}</div>` : "") + (under ? `<div class="dash-two">${under}</div>` : "");
  };

  const head = () => {
    const b = blocksOf(sales);
    if (!Object.keys(b).length && !failed) return pageHead(t("dash.title"), t("dash.subtitle"));
    const actions = [
      can("sales.quotes", "create") ? `<a class="btn" href="#/sales/quotes/new">${icon("plus", 16)} ${esc(t("dash.act.quote"))}</a>` : "",
      can(PIPELINE, "create") ? `<a class="btn primary" href="#${LEAD_ROUTE}/new?type=opportunity">${icon("plus", 16)} ${esc(t("crm.lead.newOpp"))}</a>` : "",
    ].join("");
    const name = (user && (user.name || user.username)) || "";
    return `<div class="page-head dash-head"><div><h1>${esc(t("dash.hello", { name }))}</h1>
      <div class="sub" id="dashSub" role="status">${esc(b.myDay ? daySentence(b.myDay) : t("dash.subtitle"))}</div></div><div class="actions">${actions}</div></div>`;
  };

  return {
    // the operator's platform shell has no client figures (the router sends it to the console; never a 403)
    async load() {
      if (platformShell()) { data = {}; return; }
      [data] = await Promise.all([api("summary"), loadSales()]);
    },
    render() {
      if (!live()) return;
      // mod: the module whose color the tile takes; ic: an icon of icons.js (the menu's icon of the area where it can)
      const counts = {};
      const kpi = (id, mod, route, ic, label, value, format, meta) => {
        counts[id] = [value, format];
        return `<a class="card kpi mod-${mod}" href="#${route}">${headOf(mod, ic, label)}
        <div class="value" data-count="${id}">${esc(format(value))}</div><div class="meta">${esc(meta)}</div></a>`;
      };
      const int = (v) => fmtInt(Math.round(v)), cad = (v) => money(v);
      // the server sends only the figures of the screens the role may view
      const has = (k) => data[k] != null;
      const recent = !has("recentInvoices") ? "" : data.recentInvoices.length
        ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("f.cNoFacture"))}</th><th>${esc(t("f.cNomFourn"))}</th><th>${esc(t("f.dDateFacture"))}</th><th class="num">${esc(t("f.dTotalFacture"))}</th><th>${esc(t("f.cStatut"))}</th></tr></thead><tbody>
          ${data.recentInvoices.map((i) => `<tr class="clickable" data-href="#/invoices/${esc(i.id)}"><td><a href="#/invoices/${esc(i.id)}">${esc(i.cNoFacture)}</a></td><td>${esc(i.cNomFourn || i.cNoFourn)}</td><td>${esc(i.dDateFacture)}</td><td class="num">${esc(money(i.dTotalFacture, i.cDevise))}</td><td>${statusBadge(i.cStatut)} ${i.cSource === "SkyAI" ? sourceBadge(i.cSource) : ""}</td></tr>`).join("")}
          </tbody></table></div>`
        : `<div class="empty">${esc(t("common.empty"))}</div>`;
      const figures = [
        has("suppliers") ? kpi("suppliers", "ap", "/suppliers", "building", t("dash.suppliers"), data.suppliers, int, t("dash.activeSuppliers", { n: fmtInt(data.activeSuppliers) })) : "",
        has("glAccounts") ? kpi("gl", "gl", "/gl/accounts", "book", t("dash.gl"), data.glAccounts, int, t("dash.cc", { n: fmtInt(data.costCenters) })) : "",
        has("purchaseOrders") ? kpi("po", "pur", "/po", "cart", t("dash.po"), data.purchaseOrders, int, t("dash.unbilledPo", { n: data.unbilledPOs })) : "",
        has("receptions") ? kpi("receptions", "pur", "/receptions", "box", t("dash.receptions"), data.receptions, int, t("dash.unbilledRec", { n: data.unbilledReceptions })) : "",
        has("openInvoices") ? kpi("invoices", "ap", "/invoices", "card", t("dash.invoices"), data.openInvoices, int, money(data.openInvoicesAmount) + " · " + t("dash.invoicesTotal", { n: data.invoices })) : "",
        has("products") ? kpi("stock", "inv", data.reorderItems && canOpen("/inv/replenishment") ? "/inv/replenishment" : "/inv/valuation", "chart", t("dash.inventory"), data.stockValue, cad, t("dash.inventoryMeta", { n: fmtInt(data.products), r: data.reorderItems })) : "",
      ].join("");
      const mine = salesBlocks();
      $("#view").innerHTML = `${head()}
        ${mine ? `<div id="dashSales" tabindex="-1">${mine}</div>` : ""}
        ${figures ? `<div class="kpis dash-kpis">${figures}</div>` : ""}
        ${!Object.keys(data).length && !mine ? `<div class="card"><div class="empty">${esc(t("dash.none"))}</div></div>` : ""}
        ${recent ? `<div class="card"><div class="card-head"><h2>${esc(t("dash.recent"))}</h2><a class="btn small" style="margin-left:auto" href="#/invoices">${esc(t("menu.ap.invoices"))} ${icon("arrow-right", 14)}</a></div>${recent}</div>` : ""}`;
      $$("tr[data-href]").forEach((tr) => tr.addEventListener("click", (e) => { if (!e.target.closest("a")) location.hash = tr.dataset.href; }));
      if ($("#dashRetry")) $("#dashRetry").addEventListener("click", () => this.retry());
      this.bindDay();
      if (!drawn) this.countAll(counts); // not on a redraw (another language, the sales figures tried again)
      drawn = true;
    },
    countAll(counts) {
      const b = blocksOf(sales), main = mainCurrency(sales);
      if (b.pipeline) { const x = mainFirst(b.pipeline.totals, main)[0]; if (x) counts.pipe = [x.dRevenue, (v) => crmMoney(v, x.cCurrency)]; }
      if (b.sales && b.sales.months.length) { const s = seriesOf(b.sales.months, main)[0]; counts.month = [s.values[s.values.length - 1], (v) => crmMoney(v, s.cur)]; }
      $$("[data-count]").forEach((el) => { const c = counts[el.dataset.count]; if (c && Number(c[0])) countUp(el, Number(c[0]), c[1]); });
    },
    async retry() {
      const b = $("#dashRetry"), had = document.activeElement === b;
      const done = busy(b);
      if (!(await loadSales())) return;
      done(!failed);
      if (failed) { toast(t("dash.sales.error"), "error"); if (had) b.focus(); return; }
      this.render();
      if (had && $("#dashSales")) $("#dashSales").focus({ preventScroll: true });
    },
    bindDay() {
      $$("#dashDay [data-done]").forEach((b) => {
        b.addEventListener("click", () => { if (Date.now() - moved >= QUIET_MS) return this.finish(b); });
        b.addEventListener("keydown", (e) => { if (e.repeat) e.preventDefault(); }); // Enter held down: one click only
      });
    },
    // "My day" and the sentence under the greeting, drawn again. The focus goes back to what had it (a "Done" or a link
    // of a row that is still there), else to the block: never to another button, which the next key would press.
    // lost: it was on the "Done" just used, which is gone.
    drawDay(lost = false) {
      const box = $("#dashDay");
      if (!box || !sales || !sales.myDay) return;
      const a = document.activeElement, inside = box.contains(a) && a !== box;
      const row = inside ? a.closest("[data-act]") : null, act = row ? row.dataset.act : "", href = inside ? a.getAttribute("href") : "";
      box.innerHTML = dayHtml(sales.myDay, pending);
      if ($("#dashSub")) $("#dashSub").textContent = daySentence(sales.myDay);
      this.bindDay();
      if (!inside && !lost) return;
      const rowOf = (x) => { const r = x.closest("[data-act]"); return r ? r.dataset.act : ""; };
      const same = inside && $$("#dashDay a, #dashDay [data-done]").find((x) => rowOf(x) === act && (href ? x.getAttribute("href") === href : !!x.dataset.done) && !x.disabled);
      (same || box).focus({ preventScroll: true });
    },
    async finish(b) {
      const id = b.dataset.done;
      if (pending.has(id)) return;
      const had = document.activeElement === b;
      const lost = () => { const a = document.activeElement; return had && (!a || a === document.body || a === b); };
      pending.add(id);
      const done = busy(b);
      let answer = null, error = null;
      try { answer = await api(`v1/activities/${id}/done`, { method: "POST", body: {} }); } catch (e) { error = e; }
      pending.delete(id);
      if (!live()) return;
      done(!error);
      if (error) toast(crmErrorText(error), "error");
      else {
        finished.add(id);
        toast(t(answer && answer.next ? "crm.act.doneNext" : "crm.act.doneOk"), "success");
        const row = $(`#dashDay [data-act="${CSS.escape(id)}"]`);
        if (row) row.classList.add("gone");
      }
      // asked again after an error too: somebody else may have finished it (404, 409)
      if (error && ![404, 409].includes(error.status)) {
        // the list was drawn again meanwhile (another Done): its button of this activity is still disabled
        if (!b.isConnected) this.drawDay(lost());
        else if (lost()) b.focus();
        return;
      }
      if (!(await loadSales())) return;
      // the server could not be asked again: the figures already there, without those finished here
      if (failed && sales && sales.myDay) finished.forEach((x) => { sales = { ...sales, myDay: withoutActivity(sales.myDay, x) }; });
      this.drawDay(lost());
      moved = Date.now();
    },
  };
}
