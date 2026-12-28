/* PowerERP: My plan (decision 0038 §5, GET /api/account/plan): the account's subscriptions, the modules they open
   (in write or read only), the limits used, the purge date; the plans on offer with their prices (the account
   administrator asks for one: the operator activates it), the export of a company's data (Law 25), handing the
   account over to another administrator (the owner, POST /api/account/owner) and closing the account (the owner, with
   the password; cancelled the same way until the purge date, docs/decisions/0051). Every user reads it; the requests
   are the account administrator's.
   In the online service (SaaS v2, decision 0040) the plan of the company, what it opens and its limits come from ONE
   source, the capabilities of the company (GET /api/account/capabilities, the same body as the menu reads): the 0038
   subscriptions and limits are shown only when the account has some (UI report A-02). */
import { $, $$, api, enc, esc, lang, money, t, toast } from "../core.js";
import { applyContext } from "../context.js";
import { confirmDialog } from "../dialog.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { MENU } from "../routes.js";
import { accountStatus, allowedCompanies, currentCompany, isAdmin, navGuard, onLeave, user } from "../state.js";
import { pageHead } from "../views.js";
import { bindTrial, isOwner, trialCards } from "./plan-trial.js";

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

// ---- SaaS v2: what the capabilities say (GET /api/account/capabilities)
// The limits of the company's plan, in this order ({ seats: { limit, used } ...}: limit null = unlimited)
export const CAP_LIMITS = ["seats", "branches", "warehouses", "contacts"];
// What the plan opens, by menu group, from the screens of the capabilities: { write: [[group, [entries]]], read: [...] }
// (the same answers the menu draws: an entry is "write" or "read"; a placeholder or a locked one is not listed)
export function capsAccess(caps) {
  const screens = (caps && caps.screens) || {};
  const out = { write: [], read: [] };
  MENU.filter((m) => m.items && !m.platform).forEach((m) => {
    ["write", "read"].forEach((mode) => {
      const keys = m.items.filter((i) => typeof i === "object" && screens[i.k] === mode).map((i) => i.k);
      if (keys.length) out[mode].push([m.k, keys]);
    });
  });
  return out;
}
// The limits of the plan that the capabilities give: [[name, { limit, used }]]
export const capsLimits = (caps) => CAP_LIMITS.filter((k) => caps && caps.limits && caps.limits[k]).map((k) => [k, caps.limits[k]]);
// The administrators the owner may hand the account to: active, an administrator, signs in with a password, not the owner
export const ownerCandidates = (users, ownerId) => (users || []).filter((u) => u.active && u.isAdmin && u.hasPassword !== false && String(u.id) !== String(ownerId));
// The account's name as the server compares it (spaces collapsed, any case): the close confirmation
export const sameName = (a, b) => String(a || "").split(/\s+/).filter(Boolean).join(" ").toLowerCase() === String(b || "").split(/\s+/).filter(Boolean).join(" ").toLowerCase();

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

// SaaS v2, My plan opened on a locked feature (?feature=module.13): the plans that open it
export function upgradeNote(caps, feature) {
  const codes = (feature && caps && (caps.upgrade || {})[feature]) || [];
  if (!codes.length) return "";
  const names = codes.map((c) => ((caps.plans || {})[c]) || c).join(", ");
  return `<div class="alert warn">${esc(t("plan.upgradeNeeded", { plans: names }))}</div>`;
}

// SaaS v2: what the company's plan opens and its limits, from the capabilities
function capsCard(caps) {
  const acc = capsAccess(caps);
  const line = ([group, keys], badge) => `<p class="plan-chips"><b>${esc(t("menu." + group))}</b> ${keys.map((k) => `<span class="badge ${badge}">${esc(t("menu." + k))}</span>`).join(" ")}</p>`;
  const limits = capsLimits(caps).map(([k, l]) => `<tr><td>${esc(t("plan.limit." + k))}</td><td class="num">${esc(limitText(l))}</td></tr>`).join("");
  const usage = Object.entries((caps && caps.usage) || {}).filter(([m]) => t("plan.usage." + m) !== "plan.usage." + m)
    .map(([m, u]) => `<tr><td>${esc(t("plan.usage." + m))}</td><td class="num">${esc(limitText({ limit: u.allowance, used: u.used }))}</td></tr>`).join("");
  return `<div class="card" id="capsCard"><div class="card-head"><h2>${esc(t("plan.access"))}</h2></div><div class="card-body">
    <h3>${esc(t("plan.modulesWrite"))}</h3>${acc.write.map((g) => line(g, "yes")).join("") || `<p class="help">${esc(t("plan.none"))}</p>`}
    ${acc.read.length ? `<h3>${esc(t("plan.modulesReadOnly"))}</h3><p class="help">${esc(t("plan.readOnlyHelp"))}</p>${acc.read.map((g) => line(g, "warn")).join("")}` : ""}
    ${limits || usage ? `<h3>${esc(t("plan.limits"))}</h3><div class="table-wrap"><table class="grid"><tbody>${limits}${usage}</tbody></table></div>` : ""}
  </div></div>`;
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

// An export still being built: the screen asks again every EXPORT_POLL ms while it is shown (UI report A-23)
export const exportPending = (x) => !!x && !["ready", "failed", "expired"].includes(x.status);
const EXPORT_POLL = 15000;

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
    ${rows ? `<div class="table-wrap" style="margin-top:12px"><table class="grid list-grid"><thead><tr><th>${esc(t("plan.exportDate"))}</th><th>${esc(t("ctx.company"))}</th>
      <th>${esc(t("plan.status"))}</th><th>${esc(t("plan.exportExpires"))}</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    ${exportsList.some(exportPending) ? `<p class="help" role="status">${esc(t("plan.exportWait"))}</p>` : ""}</div></div>`;
}

// The owner hands the account over to another administrator (A-08); the others read who the owner is (trial card)
function ownerCard(trial, candidates) {
  if (!isOwner(trial)) return "";
  const options = candidates.map((u) => `<option value="${esc(u.id)}">${esc(u.name || u.username)}${u.email ? ` (${esc(u.email)})` : ""}</option>`).join("");
  return `<div class="card" id="ownerCard"><div class="card-head"><h2>${esc(t("plan.owner.title"))}</h2></div><div class="card-body">
    <p class="help">${esc(t("plan.owner.help"))}</p>
    ${candidates.length ? `<div class="form-grid"><div class="field span-2"><label for="ownerTo">${esc(t("plan.owner.to"))}</label>
      <select id="ownerTo" data-help-f="userId">${options}</select></div></div>
      <button type="button" class="btn" id="ownerBtn">${icon("users", 16)} ${esc(t("plan.owner.button"))}</button>`
    : `<p class="help">${esc(t("plan.owner.none"))}</p>`}</div></div>`;
}

// Closing the account is its owner's (`trial`: GET /api/account/trial, {} on a single-client server: no card); while it
// is closing, the owner keeps it from the same place
export function closeCard(trial, status, purgeAfter) {
  if (!isAdmin() || !(trial && trial.owner)) return "";
  const mine = isOwner(trial), name = trial.owner.name || "";
  const card = (title, body) => `<div class="card" id="closeCard"><div class="card-head"><h2>${esc(t(title))}</h2></div><div class="card-body">${body}</div></div>`;
  if (status === "closing") {
    return card("plan.closing.title", mine
      ? `<p class="help">${esc(t("plan.closing.keepHelp", { d: fmtDay(purgeAfter) }))}</p>
        <button type="button" class="btn primary" id="keepBtn">${icon("check", 16)} ${esc(t("plan.closing.keep"))}</button>`
      : `<p class="help">${esc(t("plan.closing.keepOwner", { name }))}</p>`);
  }
  if (!mine) return card("plan.close", `<p class="help">${esc(t("plan.closing.ownerOnly", { name }))}</p>`);
  return card("plan.close", `<p class="help">${esc(t("plan.closing.help"))}</p>
    <form id="closeForm" novalidate><div class="form-grid"><div class="field span-2"><label for="closePassword">${esc(t("plan.closing.password"))}</label>
      <input type="password" id="closePassword" data-help-f="password" autocomplete="current-password"></div></div>
    <button type="submit" class="btn danger" id="closeBtn">${icon("trash", 16)} ${esc(t("plan.closeButton"))}</button></form>`);
}

export function planView(mod) {
  let data = { subscriptions: [], modules: [], readOnly: {}, limits: {}, available: [], purgeAfter: null };
  let exportsList = [];
  let trial = {}; // GET /api/account/trial ({} on a single-client server: no trial card)
  let caps = null; // GET /api/account/capabilities (SaaS v2; null on a single-client server)
  let candidates = []; // the administrators the owner may hand the account to
  let busy = false;
  let poll = null; // the timer that asks the exports again while one is being prepared
  const live = navGuard(); // false once the user has moved to another screen
  const loadExports = async () => { exportsList = listOf(await api("account/exports").catch(() => [])); };
  return {
    async load() {
      const [plan, tr, cp] = await Promise.all([
        api("account/plan"), api("account/trial").catch(() => ({})), api(`account/capabilities?lang=${enc(lang)}`).catch(() => null), loadExports(),
      ]);
      data = plan || data;
      trial = tr || {};
      caps = cp && cp.subscription ? cp : null;
      candidates = isOwner(trial) ? ownerCandidates(listOf(await api("users?size=500").catch(() => [])), trial.owner && trial.owner.userId) : [];
    },
    render() {
      if (!live()) return;
      const subs = data.subscriptions || [];
      const owned = subscribedCodes(subs);
      const lockedNote = mod && !(data.modules || []).includes(mod)
        ? `<div class="alert warn">${esc(t("plan.moduleLocked", { m: moduleName(mod) }))}</div>` : "";
      const purge = data.purgeAfter ? `<div class="alert error">${esc(t(accountStatus() === "closing" ? "plan.closing.on" : "plan.purgeAfter", { d: fmtDay(data.purgeAfter) }))}</div>` : "";
      // SaaS v2: the capabilities say what the plan opens; the 0038 subscriptions only when the account has some, and
      // no "plans on offer" card without any (its "choose one below" would lead nowhere)
      const v2 = !!caps;
      const offers = v2 && !(data.available || []).length ? "" : availableCard(data, mod, owned);
      $("#view").innerHTML = pageHead(t("plan.title"), (user.account && user.account.name) || t("plan.subtitle"), helpButtonOf(SCREEN))
        + (v2 ? upgradeNote(caps, mod) + purge : lockedNote + purge) + trialCards(trial, fmtDay)
        + (v2 ? (subs.length ? subscriptionsCard(subs) : "") + capsCard(caps) : subscriptionsCard(subs) + accessCard(data))
        + offers + exportCard(exportsList) + ownerCard(trial, candidates) + closeCard(trial, accountStatus(), data.purgeAfter);
      decorateScreen(SCREEN);
      if (exportsList.some(exportPending) && !poll) {
        poll = setTimeout(async () => {
          poll = null;
          if (!live()) return;
          await loadExports();
          if (live() && !busy) this.render();
        }, EXPORT_POLL);
        onLeave(() => { clearTimeout(poll); poll = null; });
      }
      // after the trial starts: the menu and the screen read the new plan (GET /api/auth/me: the capabilities)
      bindTrial(trial, async () => { applyContext(await api("auth/me")); }, live);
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
      const owner = $("#ownerBtn");
      if (owner) owner.addEventListener("click", async () => {
        if (busy) return;
        const to = candidates.find((u) => String(u.id) === $("#ownerTo").value);
        if (!to) return;
        const name = to.name || to.username;
        if (!(await confirmDialog({ title: t("plan.owner.title"), text: t("plan.owner.sure", { name }), ok: t("plan.owner.button"), danger: true })) || !live()) return;
        busy = true; owner.disabled = true;
        try {
          await api("account/owner", { method: "POST", body: { userId: Number(to.id) } });
          toast(t("plan.owner.done", { name }), "success", 6000);
          busy = false;
          await this.load();
          if (live()) this.render();
          return;
        } catch (err) { toast(errorText(err), "error"); }
        busy = false;
        if (live()) owner.disabled = false;
      });
      const keep = $("#keepBtn");
      if (keep) keep.addEventListener("click", async () => {
        if (busy) return;
        busy = true; keep.disabled = true;
        try {
          await api("v1/account/close/cancel", { method: "POST", body: {} });
          toast(t("plan.closing.kept"), "success", 6000);
          busy = false;
          applyContext(await api("auth/me")); // the account works again: the menu and this screen read it
          return;
        } catch (err) { toast(errorText(err), "error"); }
        busy = false;
        if (live()) keep.disabled = false;
      });
      const closeForm = $("#closeForm"), close = $("#closeBtn");
      if (closeForm) closeForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        const password = $("#closePassword").value;
        if (!password) { toast(t("plan.closing.passwordNeeded"), "error"); $("#closePassword").focus(); return; }
        const name = (user.account && user.account.name) || "";
        const confirmText = await confirmDialog({
          title: t("plan.close"), text: t("plan.closing.sure"), ok: t("plan.closeButton"), danger: true,
          field: { label: t("plan.closeConfirm", { name }), check: (v) => (!v ? t("err.required") : name && !sameName(v, name) ? t("plan.closeMismatch") : "") },
        });
        if (!confirmText || !live()) return;
        busy = true; close.disabled = true;
        try {
          const r = await api("account/close", { method: "POST", body: { confirm: confirmText, password } });
          toast(t("plan.closing.done", { d: fmtDay(r.purgeOn) }), "success", 9000);
          busy = false;
          applyContext(await api("auth/me")); // the account is closing now: read only, the banner says so
          return;
        } catch (err) {
          toast(err.field === "confirm" ? t("plan.closeMismatch") : err.code === "bad_password" ? t("plan.closing.badPassword") : errorText(err), "error");
          if (live() && err.field === "password") { $("#closePassword").value = ""; $("#closePassword").focus(); }
        }
        busy = false;
        if (live()) close.disabled = false;
      });
    },
  };
}
