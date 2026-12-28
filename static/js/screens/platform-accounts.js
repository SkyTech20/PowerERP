/* PowerERP: Platform > Accounts (decision 0038 §5 and §7): the client accounts of the online service, their plans and
   the plan requests to activate. The operator activates a plan at a price (Stripe later replaces this step),
   renews, suspends, resumes or cancels a subscription, and suspends or resumes a whole account. An operator never
   sees the business data of a client: only the account, its companies' names, its subscriptions and their events. */
import { $, $$, api, enc, esc, fmtDateTime, fmtInt, lang, money, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { bindPager, pagerHtml } from "../pager.js";
import { debouncer, navGuard } from "../state.js";
import { pageHead } from "../views.js";
import { fmtDay, intervalText, limitText, moduleName } from "./plan.js";
import { askDialog, errorText, localName, rowsOf, signupTodoHtml, tOr } from "./platform-common.js";

const SCREEN = "platform.accounts"; // its help page: help/<lang>/platform.accounts.md
const LIST = "#/platform/accounts";
export const ACCOUNT_STATUSES = ["active", "suspended", "closing", "closed"];
const ACCOUNT_BADGE = { active: "yes", suspended: "no", closing: "warn", closed: "off" };
const SUB_BADGE = { active: "yes", past_due: "warn", suspended: "no", cancelled: "off", expired: "off" };

// The actions of a subscription in each status (the server answers 409 invalid_status to the others)
export function subscriptionActions(status) {
  return {
    active: ["renew", "suspend", "cancel"],
    past_due: ["renew", "suspend", "cancel"],
    suspended: ["resume", "cancel"],
  }[status] || [];
}
// The account actions in each status
export const accountActions = (status) => ({ active: ["suspend"], suspended: ["resume"], closing: ["cancel-closing"] }[status] || []);

const accountBadge = (s) => `<span class="badge ${ACCOUNT_BADGE[s] || "off"}">${esc(tOr("pf.acct.status." + s, s))}</span>`;
const subBadge = (s) => `<span class="badge ${SUB_BADGE[s] || "off"}">${esc(tOr("plan.status." + s, s))}</span>`;
const count = (v) => (Array.isArray(v) ? v.length : v == null ? "—" : fmtInt(v));
// The SaaS v2 plan of a company (`tiers` of the account, decision 0040): "Opérations · Trial until 21 Jan 2027"
export function tierText(tier) {
  if (!tier) return "";
  const name = localName(tier.planNameFr, tier.planNameEn, lang) || tier.planCode || "";
  if (tier.kind === "trial") return `${name} · ${tier.endsAt ? t("pf.acct.trialUntil", { d: fmtDay(tier.endsAt) }) : t("trial.status.trialing")}`;
  return tier.status && tier.status !== "active" ? `${name} · ${tOr("plan.status." + tier.status, tier.status)}` : name;
}
// The plans of an account's companies, one line each ("—" without any)
const tiersText = (a) => ((a.tiers || []).map(tierText).join(" / ") || "—");
// The platform's own account (it holds an operator): marked, it is not a client
const platformBadge = (a) => (a.platform ? ` <span class="badge off">${esc(t("pf.acct.platform"))}</span>` : "");

export function accountsListView() {
  const live = navGuard();
  const debounce = debouncer(live);
  const st = { q: "", status: "", page: 1 };
  let data = { total: 0, page: 1, size: 50, items: [] };
  let policies = []; // GET /api/platform/policies: the to-do while the sign-up waits for them
  let seq = 0;
  const query = () => Object.entries({ ...st, size: 50 }).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${k}=${enc(v)}`).join("&");
  return {
    async load() {
      const n = ++seq;
      const [r, pol] = await Promise.all([api("platform/accounts?" + query()), api("platform/policies").catch(() => [])]);
      if (n !== seq || !live()) return false;
      policies = pol;
      data = Array.isArray(r) ? { total: r.length, page: 1, size: r.length || 50, items: r } : { total: 0, page: 1, size: 50, items: [], ...r };
      return true;
    },
    render() {
      if (!live()) return;
      const pages = Math.max(1, Math.ceil((data.total || 0) / (data.size || 50)));
      const opt = (v, l) => `<option value="${esc(v)}" ${v === st.status ? "selected" : ""}>${esc(l)}</option>`;
      const rows = data.items.map((a) => {
        const ro = Object.keys(a.readOnly || {});
        return `<tr data-open="${esc(a.id)}" tabindex="0" class="clickable">
          <td data-label="${esc(t("pf.name"))}"><b>${esc(a.name)}</b>${platformBadge(a)}<div class="muted">#${esc(a.id)}</div></td>
          <td data-label="${esc(t("plan.status"))}">${accountBadge(a.status)}</td>
          <td data-label="${esc(t("pf.acct.created"))}">${esc(fmtDay(a.createdAt))}</td>
          <td data-label="${esc(t("pf.acct.plan"))}" class="wrap">${esc(tiersText(a))}</td>
          <td data-label="${esc(t("plan.modules"))}" class="wrap">${esc((a.modules || []).map(moduleName).join(", ") || "—")}${ro.length ? `<div class="muted">${esc(t("plan.modulesReadOnly"))}: ${esc(ro.map(moduleName).join(", "))}</div>` : ""}</td>
          <td data-label="${esc(t("plan.limit.max_branches"))}" class="num">${esc(limitText(a.branches))}</td>
          <td data-label="${esc(t("plan.limit.max_users"))}" class="num">${esc(count(a.users))}</td>
          <td data-label="${esc(t("pf.acct.subs"))}" class="num">${esc(count(a.subscriptions))}</td>
          <td data-label="${esc(t("pf.acct.purge"))}" class="${a.purgeAfter ? "" : "blank"}">${a.purgeAfter ? esc(fmtDay(a.purgeAfter)) : ""}</td></tr>`;
      }).join("");
      const head = ["pf.name", "plan.status", "pf.acct.created", "pf.acct.plan", "plan.modules", "plan.limit.max_branches", "plan.limit.max_users", "pf.acct.subs", "pf.acct.purge"].map((k) => `<th>${esc(t(k))}</th>`).join("");
      $("#view").innerHTML = pageHead(t("pf.acct.title"), t("pf.acct.subtitle"), helpButtonOf(SCREEN)) + signupTodoHtml(policies) + `
        <div class="card"><div class="toolbar">
          <input type="search" id="paQ" placeholder="${esc(t("pf.acct.search"))}" aria-label="${esc(t("pf.acct.search"))}" value="${esc(st.q)}">
          <select id="paStatus" aria-label="${esc(t("plan.status"))}">${opt("", t("common.filterAll", { f: t("plan.status") }))}${ACCOUNT_STATUSES.map((s) => opt(s, tOr("pf.acct.status." + s, s))).join("")}</select>
          <span class="count">${esc(t("common.records", { n: fmtInt(data.total || 0) }))}</span></div>
          <div class="table-wrap">${data.items.length ? `<table class="grid list-grid"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>` : `<div class="empty">${esc(t("pf.acct.none"))}</div>`}</div>
          ${pagerHtml(data.page || 1, pages)}</div>`;
      decorateScreen(SCREEN);
      const reload = async (keepPage) => { if (!keepPage) st.page = 1; if (await this.load()) this.render(); };
      $("#paStatus").addEventListener("change", (e) => { st.status = e.target.value; reload(); });
      $("#paQ").addEventListener("input", (e) => {
        debounce(async () => {
          st.q = e.target.value.trim();
          await reload();
          const q = $("#paQ");
          if (q) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
        }, 350);
      });
      bindPager($("#view"), data.page || 1, (p) => { st.page = p; reload(true); });
      $$("[data-open]").forEach((tr) => {
        const go = () => { location.hash = `${LIST}/${enc(tr.dataset.open)}`; };
        tr.addEventListener("click", go);
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      });
    },
  };
}

// The body of POST /api/platform/accounts/<id>/subscriptions from the activation form: empty values are not sent
export function activationBody(v) {
  const body = { planCode: v.planCode, priceId: Number(v.priceId) };
  ["periodStart", "periodEnd", "notes"].forEach((k) => { if (v[k] != null && String(v[k]).trim() !== "") body[k] = String(v[k]).trim(); });
  return body;
}

export function accountDetailView(id) {
  const live = navGuard();
  let a = null;
  let plans = [];
  let pick = { planCode: "", priceId: "" }; // the activation form (a request fills it)
  let busy = false;
  const priceLabel = (pr) => {
    const label = localName(pr.labelFr, pr.labelEn, lang) || pr.label || "";
    const amount = `${money(pr.amount, pr.currency)} ${intervalText(pr.interval)}`.trim();
    return label ? `${label} — ${amount}` : amount;
  };
  const activePlans = () => plans.filter((p) => p.active !== false);
  const pricesOf = (code) => { const p = plans.find((x) => x.code === code); return p ? (p.prices || []).filter((x) => x.active !== false) : []; };
  const run = async (path, body, okKey) => {
    if (busy) return;
    busy = true;
    try {
      await api(path, { method: "POST", body: body || {} });
      toast(t(okKey), "success");
      busy = false;
      await self.load();
      self.render();
    } catch (err) {
      busy = false;
      toast(err.code === "invalid_status" ? t("pf.acct.invalidStatus", { s: tOr("plan.status." + err.detail, tOr("pf.acct.status." + err.detail, err.detail || "")) }) : errorText(err), "error", 8000);
    }
  };
  const self = {
    async load() {
      const [acc, pl] = await Promise.all([api(`platform/accounts/${enc(id)}`), api("platform/plans").catch(() => [])]);
      a = acc;
      plans = rowsOf(pl);
    },
    render() {
      if (!live() || !a) return;
      const subs = a.subscriptions || [];
      const companies = (a.companies || []).map((c) => (typeof c === "string" ? c : c.name || c.code)).filter(Boolean);
      const requests = a.requests || a.pendingRequests || [];
      const events = (a.events || []).slice().sort((x, y) => String(y.at).localeCompare(String(x.at)));
      const subRows = subs.map((s) => {
        const acts = subscriptionActions(s.status).map((k) => `<button type="button" class="btn small ${k === "cancel" || k === "suspend" ? "danger" : ""}" data-sub="${esc(s.id)}" data-act="${k}">${esc(t("pf.acct.act." + k))}</button>`).join(" ");
        return `<tr><td data-label="${esc(t("plan.plan"))}"><b>${esc(s.planName || s.planCode)}</b> <span class="muted">${esc(s.planCode || "")}</span></td>
          <td data-label="${esc(t("plan.status"))}">${subBadge(s.status)}${s.cancelAtPeriodEnd ? `<div class="muted">${esc(t("plan.endsAtPeriodEnd"))}</div>` : ""}</td>
          <td data-label="${esc(t("plan.price"))}">${esc(money(s.amount, s.currency))} ${esc(intervalText(s.interval))}</td>
          <td data-label="${esc(t("plan.period"))}">${esc(fmtDay(s.currentPeriodStart))} – ${esc(s.currentPeriodEnd ? fmtDay(s.currentPeriodEnd) : t("plan.openEnded"))}</td>
          <td data-label="${esc(t("pf.acct.source"))}">${esc(tOr("pf.acct.source." + s.source, s.source || ""))}</td>
          <td class="nowrap">${acts}</td></tr>`;
      }).join("");
      const subHead = ["plan.plan", "plan.status", "plan.price", "plan.period", "pf.acct.source", ""].map((k) => `<th>${k ? esc(t(k)) : ""}</th>`).join("");
      const reqRows = requests.map((r, i) => {
        const p = plans.find((x) => x.code === r.planCode);
        const pr = p && (p.prices || []).find((x) => String(x.id) === String(r.priceId));
        return `<tr><td data-label="${esc(t("pf.acct.when"))}">${esc(fmtDateTime(r.at))}</td>
          <td data-label="${esc(t("plan.plan"))}"><b>${esc(p ? localName(p.nameFr, p.nameEn, lang) : r.planCode)}</b> <span class="muted">${esc(r.planCode)}</span></td>
          <td data-label="${esc(t("plan.price"))}">${pr ? esc(priceLabel(pr)) : esc(r.priceId == null ? "" : "#" + r.priceId)}</td>
          <td data-label="${esc(t("pf.acct.by"))}">${esc(r.by || "")}</td>
          <td><button type="button" class="btn small primary" data-req="${i}">${esc(t("pf.acct.activateThis"))}</button></td></tr>`;
      }).join("");
      const evRows = events.slice(0, 100).map((e) => `<tr><td class="nowrap">${esc(fmtDateTime(e.at))}</td><td>${esc(tOr("pf.acct.ev." + e.event, e.event))}</td>
        <td>${e.fromStatus || e.toStatus ? `${esc(tOr("plan.status." + e.fromStatus, e.fromStatus || "—"))} → ${esc(tOr("plan.status." + e.toStatus, e.toStatus || "—"))}` : ""}</td>
        <td>${esc(e.by || "")}</td><td class="wrap muted">${esc(e.details && Object.keys(e.details).length ? JSON.stringify(e.details) : "")}</td></tr>`).join("");
      const planOpts = `<option value=""></option>` + activePlans().map((p) => `<option value="${esc(p.code)}" ${p.code === pick.planCode ? "selected" : ""}>${esc(localName(p.nameFr, p.nameEn, lang) || p.code)} (${esc(p.code)})</option>`).join("");
      const priceOpts = pricesOf(pick.planCode).map((pr) => `<option value="${esc(pr.id)}" ${String(pr.id) === String(pick.priceId) ? "selected" : ""}>${esc(priceLabel(pr))}</option>`).join("");
      const acctActs = accountActions(a.status).map((k) => `<button type="button" class="btn ${k === "suspend" ? "danger" : ""}" data-acct="${k}">${esc(t("pf.acct.acct." + k))}</button>`).join("");
      $("#view").innerHTML = pageHead(a.name || `#${id}`, t("pf.acct.detailSub"), helpButtonOf(SCREEN) + acctActs, `<a href="${LIST}">${esc(t("menu.platform.accounts"))}</a>`) + `
        <div class="card"><div class="card-body"><dl class="pf-facts">
          <div><dt>${esc(t("plan.status"))}</dt><dd>${accountBadge(a.status)}${platformBadge(a)}</dd></div>
          <div><dt>${esc(t("pf.acct.created"))}</dt><dd>${esc(fmtDay(a.createdAt))}</dd></div>
          <div><dt>${esc(t("pf.acct.companies"))}</dt><dd>${esc(companies.join(", ") || "—")}</dd></div>
          ${a.purgeAfter ? `<div><dt>${esc(t("pf.acct.purge"))}</dt><dd>${esc(fmtDay(a.purgeAfter))}</dd></div>` : ""}
        </dl></div></div>
        ${requests.length ? `<div class="card"><div class="card-head"><h2>${esc(t("pf.acct.requests"))}</h2></div>
          <div class="table-wrap"><table class="grid list-grid"><tbody>${reqRows}</tbody></table></div></div>` : ""}
        <div class="card" id="paTiers"><div class="card-head"><h2>${esc(t("pf.acct.plans"))}</h2></div>
          ${(a.tiers || []).length ? `<div class="table-wrap"><table class="grid list-grid"><thead><tr><th>${esc(t("pf.acct.company"))}</th><th>${esc(t("pf.acct.plan"))}</th></tr></thead><tbody>
            ${a.tiers.map((x) => `<tr><td data-label="${esc(t("pf.acct.company"))}">${esc(x.company || "#" + x.companyId)}</td><td data-label="${esc(t("pf.acct.plan"))}">${esc(tierText(x))}${x.kind === "trial" ? ` <span class="badge warn">${esc(t("trial.status.trialing"))}</span>` : ""}</td></tr>`).join("")}</tbody></table></div>`
            : `<div class="card-body"><p class="help">${esc(t("pf.acct.noPlan"))}</p></div>`}</div>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.acct.subs"))}</h2></div>
          ${subs.length ? `<div class="table-wrap"><table class="grid list-grid"><thead><tr>${subHead}</tr></thead><tbody>${subRows}</tbody></table></div>` : `<div class="card-body"><p class="help">${esc(t("pf.acct.noSubs"))}</p></div>`}</div>
        <form class="card" id="paActivate" novalidate><div class="card-head"><h2>${esc(t("pf.acct.activate"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.acct.activateHelp"))}</p>
          <div class="form-grid">
            <div class="field span-2"><label for="paPlan">${esc(t("plan.plan"))} *</label><select id="paPlan">${planOpts}</select></div>
            <div class="field span-2"><label for="paPrice">${esc(t("plan.price"))} *</label><select id="paPrice" ${priceOpts ? "" : "disabled"}>${priceOpts}</select></div>
            <div class="field"><label for="paStart">${esc(t("pf.acct.periodStart"))}</label><input type="date" id="paStart"></div>
            <div class="field"><label for="paEnd">${esc(t("pf.acct.periodEnd"))}</label><input type="date" id="paEnd"></div>
            <div class="field span-2"><label for="paNotes">${esc(t("pf.acct.notes"))}</label><input type="text" id="paNotes" autocomplete="off"></div>
          </div>
          <button type="submit" class="btn primary" id="paActivateBtn">${icon("check", 16)} ${esc(t("pf.acct.activateBtn"))}</button></div></form>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.acct.events"))}</h2></div>
          ${evRows ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("pf.acct.when"))}</th><th>${esc(t("pf.acct.event"))}</th><th>${esc(t("plan.status"))}</th><th>${esc(t("pf.acct.by"))}</th><th>${esc(t("pf.acct.details"))}</th></tr></thead><tbody>${evRows}</tbody></table></div>`
            : `<div class="card-body"><p class="help">${esc(t("pf.acct.noEvents"))}</p></div>`}</div>`;
      decorateScreen(SCREEN);
      $("#paPlan").addEventListener("change", (e) => {
        pick = { planCode: e.target.value, priceId: (pricesOf(e.target.value)[0] || {}).id || "" };
        const sel = $("#paPrice");
        sel.innerHTML = pricesOf(pick.planCode).map((pr) => `<option value="${esc(pr.id)}">${esc(priceLabel(pr))}</option>`).join("");
        sel.disabled = !sel.innerHTML;
      });
      $("#paPrice").addEventListener("change", (e) => { pick.priceId = e.target.value; });
      $$("[data-req]").forEach((b) => b.addEventListener("click", () => {
        const r = requests[Number(b.dataset.req)];
        pick = { planCode: r.planCode, priceId: r.priceId == null ? "" : String(r.priceId) };
        self.render();
        const f = $("#paActivate");
        if (f && f.scrollIntoView) f.scrollIntoView({ block: "center" });
        if ($("#paStart")) $("#paStart").focus();
      }));
      $("#paActivate").addEventListener("submit", async (e) => {
        e.preventDefault();
        const v = { planCode: $("#paPlan").value, priceId: $("#paPrice").value, periodStart: $("#paStart").value, periodEnd: $("#paEnd").value, notes: $("#paNotes").value };
        if (!v.planCode || !v.priceId) { toast(t("err.form"), "error"); $(v.planCode ? "#paPrice" : "#paPlan").focus(); return; }
        pick = { planCode: v.planCode, priceId: v.priceId };
        await run(`platform/accounts/${enc(id)}/subscriptions`, activationBody(v), "pf.acct.activated");
      });
      $$("[data-act]").forEach((b) => b.addEventListener("click", async () => {
        const sid = b.dataset.sub, act = b.dataset.act;
        const fields = act === "renew" ? [{ id: "periodEnd", label: t("pf.acct.periodEnd"), type: "date", required: true }]
          : act === "cancel" ? [{ id: "atPeriodEnd", label: t("pf.acct.atPeriodEnd"), type: "checkbox", value: true }, { id: "reason", label: t("pf.acct.reason") }]
            : [{ id: "reason", label: t("pf.acct.reason") }];
        const v = await askDialog({ title: t("pf.acct.act." + act), text: t("pf.acct.actHelp." + act), fields, ok: t("pf.acct.act." + act), danger: act === "cancel" || act === "suspend" });
        if (!v || !live()) return;
        const body = {};
        if (v.reason) body.reason = v.reason;
        if (act === "renew") body.periodEnd = v.periodEnd;
        if (act === "cancel") body.atPeriodEnd = !!v.atPeriodEnd;
        await run(`platform/subscriptions/${enc(sid)}/${act}`, body, "pf.acct.done." + act);
      }));
      $$("[data-acct]").forEach((b) => b.addEventListener("click", async () => {
        const act = b.dataset.acct;
        const v = await askDialog({ title: t("pf.acct.acct." + act), text: t("pf.acct.acctHelp." + act, { name: a.name || "" }), ok: t("pf.acct.acct." + act), danger: act === "suspend" });
        if (!v || !live()) return;
        await run(`platform/accounts/${enc(id)}/${act}`, {}, "pf.acct.acctDone." + act);
      }));
    },
  };
  return self;
}
