/* PowerERP: My plan (decision 0038 §5, GET /api/account/plan): the account's subscriptions, the modules they open
   (in write or read only), the limits used, the purge date; the plans on offer with their prices (the account
   administrator asks for one: the operator activates it), the export of a company's data (Law 25) and closing the
   account. Every user reads it; the requests are the account administrator's. */
import { $, $$, api, enc, esc, lang, money, t, toast } from "../core.js";
import { applyContext } from "../context.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { allowedCompanies, currentCompany, isAdmin, navGuard, user } from "../state.js";
import { pageHead } from "../views.js";
import { bindTrial, trialCards } from "./plan-trial.js";

const SCREEN = "account.plan"; // its help page: help/<lang>/account.plan.md
// The modules a plan can open (powererp/core/modules.py), in the order of the menu
export const MODULES = ["master", "gl", "ap", "pur", "ar", "sales", "quotes", "inv", "prod", "qa", "hr", "fa", "proj", "crm", "rep"];
export const LIMITS = ["max_companies", "max_branches", "max_users", "max_agent_keys", "max_storage_mb"];
const STATUS_BADGE = { active: "yes", past_due: "warn", suspended: "no", cancelled: "off", expired: "off" };

export const moduleName = (k) => (t("mod." + k) !== "mod." + k ? t("mod." + k) : String(k));
// A day: an ISO date stays as it is read in the language ("2027-12-01" -> 2027-12-01 / 1 déc. 2027); an instant is
// shown as the day of the user's time zone
export function fmtDay(v) {
  if (!v) return "—";
  const d = /^\d{4}-\d{2}-\d{2}$/.test(v) ? new Date(v + "T12:00:00") : new Date(v);
  if (isNaN(d)) return String(v);
  return d.toLocaleDateString(lang === "fr" ? "fr-CA" : "en-CA", { year: "numeric", month: "short", day: "numeric" });
}
// How often a price is billed: "per month", "every 3 months", "per year"
export function intervalText(iv) {
  if (!iv || !iv.unit) return "";
  const n = Number(iv.count) || 1;
  return n === 1 ? t("plan.per." + iv.unit) : t("plan.every." + iv.unit, { n });
}
// A price: its label (the operator's, in the user's language), else its amount and interval
export function priceText(p) {
  const amount = `${money(p.amount, p.currency)} ${intervalText(p.interval)}`.trim();
  return p.label ? `${p.label} — ${amount}` : amount;
}
// A limit { limit, used }: "2 / 3", "4 / unlimited"
export function limitText(l) {
  if (!l) return "—";
  const max = l.limit == null || Number(l.limit) < 0 ? t("plan.unlimited") : String(l.limit);
  return `${l.used == null ? "—" : l.used} / ${max}`;
}
// The plans on offer that open the module asked (#/account/plan?module=crm), first
export function sortForModule(available, mod) {
  if (!mod) return available;
  const has = (p) => (p.modules || []).includes(mod);
  return [...available.filter(has), ...available.filter((p) => !has(p))];
}
// The plans the account has already (a request for them: 409 already_subscribed)
const OPEN = ["active", "past_due", "suspended"];
export const subscribedCodes = (subs) => new Set((subs || []).filter((s) => OPEN.includes(s.status)).map((s) => s.planCode));

const errorText = (err) => (t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic")) + (err.detail ? ` (${err.detail})` : "");
const listOf = (r) => (Array.isArray(r) ? r : (r && r.items) || []);

function subscriptionsCard(subs) {
  if (!subs.length) return `<div class="card"><div class="card-head"><h2>${esc(t("plan.subscriptions"))}</h2></div><div class="card-body"><p class="help">${esc(t("plan.noSubscription"))}</p></div></div>`;
  const rows = subs.map((s) => {
    const notes = [
      s.cancelAtPeriodEnd ? t("plan.endsAtPeriodEnd") : "",
      s.readOnlyUntil ? t("plan.readOnlyUntil", { d: fmtDay(s.readOnlyUntil) }) : "",
    ].filter(Boolean).join(" · ");
    return `<tr><td data-label="${esc(t("plan.plan"))}"><b>${esc(s.planName || s.planCode)}</b></td>
      <td data-label="${esc(t("plan.status"))}"><span class="badge ${STATUS_BADGE[s.status] || "off"}">${esc(t("plan.status." + s.status))}</span></td>
      <td data-label="${esc(t("plan.price"))}">${esc(money(s.amount, s.currency))} ${esc(intervalText(s.interval))}</td>
      <td data-label="${esc(t("plan.period"))}">${esc(fmtDay(s.currentPeriodStart))} – ${esc(s.currentPeriodEnd ? fmtDay(s.currentPeriodEnd) : t("plan.openEnded"))}</td>
      <td data-label="${esc(t("plan.modules"))}" class="wrap">${esc((s.modules || []).map(moduleName).join(", "))}</td>
      <td data-label="${esc(t("plan.notes"))}" class="wrap ${notes ? "" : "blank"}">${esc(notes)}</td></tr>`;
  }).join("");
  const head = ["plan.plan", "plan.status", "plan.price", "plan.period", "plan.modules", "plan.notes"].map((k) => `<th>${esc(t(k))}</th>`).join("");
  return `<div class="card"><div class="card-head"><h2>${esc(t("plan.subscriptions"))}</h2></div>
    <div class="table-wrap"><table class="grid list-grid"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div></div>`;
}

function accessCard(data) {
  const write = (data.modules || []).map((m) => `<span class="badge yes">${esc(moduleName(m))}</span>`).join(" ");
  const ro = Object.entries(data.readOnly || {}).map(([m, v]) => `<span class="badge warn" title="${esc(t("plan.readOnlyUntil", { d: fmtDay(v && v.until) }))}">${esc(moduleName(m))} — ${esc(t("plan.readOnlyUntil", { d: fmtDay(v && v.until) }))}</span>`).join(" ");
  const limits = LIMITS.filter((k) => data.limits && data.limits[k]).map((k) => `<tr><td>${esc(t("plan.limit." + k))}</td><td class="num">${esc(limitText(data.limits[k]))}</td></tr>`).join("");
  return `<div class="card"><div class="card-head"><h2>${esc(t("plan.access"))}</h2></div><div class="card-body">
    <h3>${esc(t("plan.modulesWrite"))}</h3><p class="plan-chips">${write || esc(t("plan.none"))}</p>
    ${ro ? `<h3>${esc(t("plan.modulesReadOnly"))}</h3><p class="help">${esc(t("plan.readOnlyHelp"))}</p><p class="plan-chips">${ro}</p>` : ""}
    ${limits ? `<h3>${esc(t("plan.limits"))}</h3><div class="table-wrap"><table class="grid"><tbody>${limits}</tbody></table></div>` : ""}
  </div></div>`;
}

function availableCard(data, mod, owned) {
  const list = sortForModule(data.available || [], mod);
  if (!list.length) return `<div class="card"><div class="card-head"><h2>${esc(t("plan.available"))}</h2></div><div class="card-body"><p class="help">${esc(t("plan.noneAvailable"))}</p></div></div>`;
  const cards = list.map((p, n) => {
    const hit = mod && (p.modules || []).includes(mod);
    const have = owned.has(p.code);
    const prices = (p.prices || []).map((pr, i) => `<label class="plan-price"><input type="radio" name="price_${n}" value="${esc(pr.id)}" data-help-f="priceId" ${i === 0 ? "checked" : ""} ${have || !isAdmin() ? "disabled" : ""}> <span>${esc(priceText(pr))}</span></label>`).join("");
    const action = have ? `<span class="badge yes">${esc(t("plan.subscribed"))}</span>`
      : isAdmin() ? `<button type="button" class="btn primary" data-request="${n}" ${(p.prices || []).length ? "" : "disabled"}>${esc(t("plan.request"))}</button>` : "";
    return `<div class="plan-card ${hit ? "hit" : ""}" data-plan="${esc(p.code)}">
      <h3>${esc(p.name || p.code)}${hit ? ` <span class="badge warn">${esc(t("plan.opens", { m: moduleName(mod) }))}</span>` : ""}</h3>
      ${p.desc ? `<p class="help">${esc(p.desc)}</p>` : ""}
      <p class="plan-modules">${esc((p.modules || []).map(moduleName).join(", "))}</p>
      <fieldset class="plan-prices"><legend class="sr-only">${esc(t("plan.price"))}</legend>${prices}</fieldset>
      <div class="plan-action">${action}</div></div>`;
  }).join("");
  return `<div class="card"><div class="card-head"><h2>${esc(t("plan.available"))}</h2></div><div class="card-body">
    <p class="help">${esc(t(isAdmin() ? "plan.requestHelp" : "plan.requestAdminOnly"))}</p><div class="plan-grid">${cards}</div></div></div>`;
}

function exportCard(exportsList) {
  const companies = allowedCompanies();
  const cur = currentCompany();
  const coName = (id) => { const c = companies.find((x) => String(x.id) === String(id)); return c ? c.name || c.code : id == null ? "" : String(id); };
  const rows = exportsList.map((x) => `<tr><td data-label="${esc(t("plan.exportDate"))}">${esc(fmtDay(x.createdAt))}</td>
    <td data-label="${esc(t("ctx.company"))}">${esc(coName(x.companyId))}</td>
    <td data-label="${esc(t("plan.status"))}"><span class="badge ${x.status === "ready" ? "yes" : x.status === "failed" ? "no" : "off"}">${esc(t("plan.export." + x.status))}</span></td>
    <td data-label="${esc(t("plan.exportExpires"))}">${esc(fmtDay(x.expiresAt))}</td>
    <td>${x.status === "ready" ? `<a class="btn small" href="api/account/exports/${enc(x.id)}/file" download>${icon("download", 14)} ${esc(t("plan.download"))}</a>` : ""}</td></tr>`).join("");
  const options = companies.map((c) => `<option value="${esc(c.id)}" ${cur && String(c.id) === String(cur.id) ? "selected" : ""}>${esc(c.name || c.code)}</option>`).join("");
  const form = isAdmin() && companies.length ? `<div class="form-grid"><div class="field span-2"><label for="exportCompany">${esc(t("ctx.company"))}</label>
      <select id="exportCompany" data-help-f="exportCompany">${options}</select></div></div>
      <button type="button" class="btn primary" id="exportBtn">${icon("download", 16)} ${esc(t("plan.exportRequest"))}</button>` : "";
  return `<div class="card"><div class="card-head"><h2>${esc(t("plan.export"))}</h2></div><div class="card-body">
    <p class="help">${esc(t("plan.exportHelp"))}</p>${form}
    ${rows ? `<div class="table-wrap" style="margin-top:12px"><table class="grid list-grid"><tbody>${rows}</tbody></table></div>` : ""}</div></div>`;
}

function closeCard() {
  if (!isAdmin()) return "";
  return `<div class="card"><div class="card-head"><h2>${esc(t("plan.close"))}</h2></div><div class="card-body">
    <p class="help">${esc(t("plan.closeHelp"))}</p>
    <div class="form-grid"><div class="field span-2"><label for="closeConfirm">${esc(t("plan.closeConfirm", { name: (user.account && user.account.name) || "" }))}</label>
      <input type="text" id="closeConfirm" data-help-f="confirm" autocomplete="off"></div></div>
    <button type="button" class="btn danger" id="closeBtn">${icon("trash", 16)} ${esc(t("plan.closeButton"))}</button></div></div>`;
}

export function planView(mod) {
  let data = { subscriptions: [], modules: [], readOnly: {}, limits: {}, available: [], purgeAfter: null };
  let exportsList = [];
  let trial = {}; // GET /api/account/trial ({} on a single-client server: no trial card)
  let busy = false;
  const live = navGuard(); // false once the user has moved to another screen
  const loadExports = async () => { exportsList = listOf(await api("account/exports").catch(() => [])); };
  return {
    async load() {
      const [plan, tr] = await Promise.all([api("account/plan"), api("account/trial").catch(() => ({})), loadExports()]);
      data = plan || data;
      trial = tr || {};
    },
    render() {
      if (!live()) return;
      const subs = data.subscriptions || [];
      const owned = subscribedCodes(subs);
      const lockedNote = mod && !(data.modules || []).includes(mod)
        ? `<div class="alert warn">${esc(t("plan.moduleLocked", { m: moduleName(mod) }))}</div>` : "";
      const purge = data.purgeAfter ? `<div class="alert error">${esc(t("plan.purgeAfter", { d: fmtDay(data.purgeAfter) }))}</div>` : "";
      $("#view").innerHTML = pageHead(t("plan.title"), (user.account && user.account.name) || t("plan.subtitle"), helpButtonOf(SCREEN))
        + lockedNote + purge + trialCards(trial, fmtDay) + subscriptionsCard(subs) + accessCard(data) + availableCard(data, mod, owned) + exportCard(exportsList) + closeCard();
      decorateScreen(SCREEN);
      bindTrial(trial, async () => { await this.load(); this.render(); }, live);
      $$("[data-request]").forEach((b) => b.addEventListener("click", async () => {
        if (busy) return;
        const card = b.closest(".plan-card");
        const checked = card && card.querySelector('input[type="radio"]:checked');
        if (!checked) { toast(t("plan.pickPrice"), "error"); return; }
        busy = true; b.disabled = true;
        try {
          await api("account/plan/request", { method: "POST", body: { planCode: card.dataset.plan, priceId: Number(checked.value) } });
          toast(t("plan.requested"), "success", 6000);
        } catch (err) { toast(errorText(err), "error"); }
        busy = false;
        if (live()) b.disabled = false;
      }));
      const exp = $("#exportBtn");
      if (exp) exp.addEventListener("click", async () => {
        if (busy) return;
        busy = true; exp.disabled = true;
        try {
          await api("account/exports", { method: "POST", body: { companyId: Number($("#exportCompany").value) } });
          toast(t("plan.exportQueued"), "success", 6000);
          await loadExports();
        } catch (err) { toast(errorText(err), "error"); }
        busy = false;
        this.render();
      });
      const close = $("#closeBtn");
      if (close) close.addEventListener("click", async () => {
        if (busy) return;
        const confirmText = $("#closeConfirm").value.trim();
        if (!confirmText) { toast(t("err.form"), "error"); $("#closeConfirm").focus(); return; }
        if (!confirm(t("plan.closeSure"))) return;
        busy = true; close.disabled = true;
        try {
          await api("account/close", { method: "POST", body: { confirm: confirmText } });
          toast(t("plan.closed"), "success", 9000);
          busy = false;
          applyContext(await api("auth/me")); // the account is closing now: read only, the banner says so
          return;
        } catch (err) {
          toast(errorText(err), "error");
          if (err.field === "confirm" && $("#closeConfirm")) $("#closeConfirm").focus();
        }
        busy = false;
        if (live()) close.disabled = false;
      });
    },
  };
}
