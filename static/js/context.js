/* PowerERP: The company and branch the tab works in (decision 0038): the switcher of the top bar, the account banner,
   and the X-Company / X-Branch of every call (core.js api(), from setApiContext). Only the companies and branches
   /api/auth/me lists for the user are offered (a sub-user never sees the others). A server without companies
   (single-tenant, `companies` absent from /api/auth/me) shows nothing and sends no header: the app is as before. */
import { $, api, esc, setApiContext, setContextLostHandler, t, toast } from "./core.js";
import { icon } from "./icons.js";
import {
  accountStatus, allowedCompanies, clearLookups, currentBranch, currentCompany, hasContext, isAdmin, letLeave, mayLeave, noBranch, noPlan,
  platformShell, setUser, user,
} from "./state.js";
import { clearListState } from "./views.js";

// What happens once the context changed (router.js: the screen is shown again in the new branch)
let afterChange = () => {};
export function setContextChangedHandler(fn) { afterChange = fn; }

// The tab's headers follow the context the server chose (the one asked, or the user's default branch)
export function syncContext() {
  if (!hasContext()) { setApiContext(null); return; }
  const c = currentCompany(), b = currentBranch();
  setApiContext(c ? { companyId: c.id, branchId: b ? b.id : null } : null);
}

// The branches of a company the user may use ([] when the company is not the user's)
export const branchesOf = (companyId) => {
  const c = allowedCompanies().find((x) => String(x.id) === String(companyId));
  return (c && c.branches) || [];
};
// Is there a choice to make (more than one company or branch)?
export const hasChoice = () => allowedCompanies().length > 1 || allowedCompanies().some((c) => (c.branches || []).length > 1);
// The label of the context: "Company · Branch" (the branch alone when the user has one company)
export function contextLabel() {
  const c = currentCompany(), b = currentBranch();
  if (!c || platformShell()) return ""; // the operator works on the platform, in no client company (A-01)
  if (!b) return `${c.name || c.code} · ${t("ctx.noBranch")}`;
  return allowedCompanies().length > 1 ? `${c.name || c.code} · ${b.name || b.code}` : b.name || b.code;
}

// The me body of the new context: the user, the headers, then nothing of the previous company stays in memory
// (lookups, list searches) and the screen is shown again
export function applyContext(me) {
  setUser(me);
  syncContext();
  clearLookups();
  clearListState();
  letLeave(); // the screen of the previous context is left in any case: asked before, or the context was taken away
  afterChange();
}

// Asks the server for the new context; its answer is the me body applyContext takes
const askContext = (companyId, branchId, remember) =>
  api("auth/context", { method: "POST", body: { companyId: Number(companyId), branchId: Number(branchId), remember: !!remember } });

export async function switchContext(companyId, branchId, remember) {
  return applyContext(await askContext(companyId, branchId, remember));
}

// ------------------------------------------------------------------ The top bar and the banner
let panelOpen = false;
let outside = null; // the click outside the panel that closes it

function panelHtml() {
  const c = currentCompany(), b = currentBranch();
  const companies = allowedCompanies();
  const coOpts = companies.map((x) => `<option value="${esc(x.id)}" ${c && String(x.id) === String(c.id) ? "selected" : ""}>${esc(x.name || x.code)}</option>`).join("");
  const brOpts = (cid, bid) => branchesOf(cid).map((x) => `<option value="${esc(x.id)}" ${bid != null && String(x.id) === String(bid) ? "selected" : ""}>${esc(x.code)} — ${esc(x.name || "")}</option>`).join("");
  return `<div class="ctx-panel" id="ctxPanel" role="dialog" aria-labelledby="ctxTitle">
    <h2 id="ctxTitle">${esc(t("ctx.title"))}</h2>
    <div class="field"><label for="ctxCompany">${esc(t("ctx.company"))}</label><select id="ctxCompany">${coOpts}</select></div>
    <div class="field"><label for="ctxBranch">${esc(t("ctx.branch"))}</label><select id="ctxBranch">${brOpts(c ? c.id : companies[0] && companies[0].id, b && b.id)}</select></div>
    <label class="check"><input type="checkbox" id="ctxRemember"> ${esc(t("ctx.remember"))}</label>
    <p class="help">${esc(t("ctx.help"))}</p>
    <div class="ctx-actions"><button type="button" class="btn" id="ctxCancel">${esc(t("common.cancel"))}</button>
      <button type="button" class="btn primary" id="ctxApply">${icon("check", 16)} ${esc(t("ctx.apply"))}</button></div></div>`;
}

function closePanel(focus) {
  panelOpen = false;
  if (outside) { document.removeEventListener("mousedown", outside); outside = null; }
  const p = $("#ctxPanel");
  if (p) p.remove();
  const btn = $("#ctxBtn");
  if (btn) { btn.setAttribute("aria-expanded", "false"); if (focus) btn.focus(); }
}

function openPanel() {
  const host = $("#ctxBar");
  if (!host || !hasChoice()) return;
  panelOpen = true;
  host.insertAdjacentHTML("beforeend", panelHtml());
  $("#ctxBtn").setAttribute("aria-expanded", "true");
  const fillBranches = () => {
    const cid = $("#ctxCompany").value;
    const cur = currentBranch();
    $("#ctxBranch").innerHTML = branchesOf(cid).map((x) => `<option value="${esc(x.id)}" ${cur && String(x.id) === String(cur.id) ? "selected" : ""}>${esc(x.code)} — ${esc(x.name || "")}</option>`).join("");
  };
  $("#ctxCompany").addEventListener("change", fillBranches);
  $("#ctxCancel").addEventListener("click", () => closePanel(true));
  $("#ctxPanel").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closePanel(true); } });
  $("#ctxApply").addEventListener("click", async () => {
    const companyId = $("#ctxCompany").value, branchId = $("#ctxBranch").value, remember = $("#ctxRemember").checked;
    if (!companyId || !branchId) { toast(t("err.form"), "error"); return; }
    if (!(await mayLeave())) return; // typed values that are not saved: nothing has changed yet
    if ($("#ctxApply")) $("#ctxApply").disabled = true; // (a click in the question has closed the panel)
    try {
      const me = await askContext(companyId, branchId, remember);
      // Closed before the context changes: the screen drawn again (route() -> renderContextBar(), at once on a list)
      // must find the panel closed, or the top bar would keep the name of the previous branch
      closePanel(false);
      applyContext(me);
      const btn = $("#ctxBtn");
      if (btn) btn.focus();
      toast(t("ctx.switched", { name: contextLabel() }), "success");
    } catch (e) {
      const btn = $("#ctxApply");
      if (btn) btn.disabled = false;
      toast(t("err." + e.code) !== "err." + e.code ? t("err." + e.code) : t("err.generic"), "error");
    }
  });
  outside = (e) => { if (!host.contains(e.target)) closePanel(false); };
  document.addEventListener("mousedown", outside);
  setTimeout(() => { const s = $("#ctxCompany"); if (s) s.focus(); }, 0);
}

// The banner over the screens: an account suspended or closing (read only), no plan at all
export function bannerOf() {
  if (!user || platformShell()) return null;
  const st = accountStatus();
  if (st === "suspended" || st === "closing") return { kind: "warn", text: t("ctx.account." + st) };
  if (noBranch()) return { kind: "warn", text: t("err.no_branch") };
  if (noPlan()) return { kind: "warn", text: t(isAdmin() ? "ctx.noPlanAdmin" : "ctx.noPlan"), link: "#/account/plan" };
  return null;
}

// The demo banner ("This company holds demo data"): only while the current company holds the demo dataset (GET
// /api/auth/me `demoData`: the onboarding's example data; a server that does not send it, single-client, keeps it as
// before). Not for a SaaS customer's own data nor the platform operator's shell (decision 0044: no restore any more).
export const demoBannerShown = (u) => !!u && u.demoData !== false && !platformShell();

// Drawn with the sidebar (each navigation, a language change, a new user)
export function renderContextBar() {
  const demo = $(".demo-banner");
  if (demo) demo.hidden = !demoBannerShown(user);
  const host = $("#ctxBar");
  if (host) {
    const label = user ? contextLabel() : "";
    host.hidden = !label;
    if (!label) { host.innerHTML = ""; panelOpen = false; } else if (!panelOpen) {
      const choice = hasChoice();
      host.innerHTML = `<button type="button" class="tool-btn ctx-btn" id="ctxBtn" ${choice ? 'aria-haspopup="dialog" aria-expanded="false"' : "disabled"}
        title="${esc(t("ctx.title"))}" aria-label="${esc(t("ctx.current", { name: label }))}">${icon("building", 16)}<span class="ctx-name">${esc(label)}</span>${choice ? icon("chevron-down", 14) : ""}</button>`;
      if (choice) $("#ctxBtn").addEventListener("click", () => (panelOpen ? closePanel(true) : openPanel()));
    }
  }
  const banner = $("#accountBanner");
  if (banner) {
    const b = bannerOf();
    banner.hidden = !b;
    banner.className = "alert account-banner " + (b ? b.kind : "");
    banner.innerHTML = b ? esc(b.text) + (b.link ? ` <a href="${b.link}">${esc(t("menu.account.plan"))}</a>` : "") : "";
  }
}

// A 403 context_forbidden (the company or branch of this tab was taken from the user): the user's own context again
setContextLostHandler(async () => {
  if (!user) return; // at start-up: main.js asks /api/auth/me again
  try {
    const me = await api("auth/me");
    toast(t("ctx.lost"), "", 6000);
    applyContext(me);
  } catch (e) { /* a 401 shows the login */ }
});
