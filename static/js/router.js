/* PowerERP: Hash router: the URL -> the screen. */
import { $, esc, t } from "./core.js";
import { icon } from "./icons.js";
import { moduleOfPath, renderSidebar } from "./menu.js";
import { RES } from "./registry.js";
import { setContextChangedHandler, syncContext } from "./context.js";
import { canOn, currentPath, lockedModuleOf, planRoute, platformRedirect, redirectOf, routeOf } from "./routes.js";
import { accountView } from "./screens/account.js";
import { activitiesView } from "./screens/activities.js";
import { agentKeyActivityView, agentKeysView } from "./screens/agentkeys.js";
import { apiDocsView } from "./screens/apidocs.js";
import { auditView } from "./screens/audit.js";
import { backupView } from "./screens/backups.js";
import { branchesView, companiesView } from "./screens/companies.js";
import { mailView } from "./screens/mail.js";
import { onboardingView } from "./screens/onboarding.js";
import { planView } from "./screens/plan.js";
import { privacyView } from "./screens/privacy.js";
import { quoteEditorView } from "./screens/quote-editor.js";
import { quotesListView } from "./screens/quotes.js";
import { ppvView } from "./screens/ppv.js";
import { pipelineView } from "./screens/pipeline.js";
import { crmAutomationView } from "./screens/crm-setup.js";
import { crmContactsView } from "./screens/crm-contacts.js";
import { crmImportView } from "./screens/crm-import.js";
import { crmDuplicatesView } from "./screens/crm-duplicates.js";
import { crmReportView } from "./screens/crm-report.js";
import { dashboardView } from "./screens/dashboard.js";
import { formView } from "./screens/form.js";
import { helpView } from "./screens/help.js";
import { leadView } from "./screens/lead.js";
import { listView } from "./screens/list.js";
import { lotsView } from "./screens/lots.js";
import { scorView } from "./screens/scor.js";
import { stockCardView } from "./screens/stockcard.js";
import { replenishmentView } from "./screens/replenishment.js";
import { traceabilityView } from "./screens/traceability.js";
import { roleFormView, rolesListView } from "./screens/roles.js";
import { settingsView } from "./screens/settings.js";
import {
  can, hasContext, hasPlans, isAdmin, isPlatform, isSaas, navGuard, navSeq, nextNav, noBranch, noPlan, platformShell, setReturnTo, setView,
  user,
} from "./state.js";
import { listRoute, loadErrorHtml, pageHead, setPageIcon } from "./views.js";

// ------------------------------------------------------------------ Router
// The routes and the permission helpers are in routes.js (no import cycle); re-exported for the older importers.
export { ALIASES, activeMenuRoute, canOpen, currentPath, routeOf } from "./routes.js";

// The operator screens (Platform menu, decision 0038) are loaded only when an operator opens one: screens/platform.js
// exports platformView(page, rest) -> { load, render } (page: plans, accounts, policies, settings). Until that file
// exists the screen says it is not available yet.
export function platformView(page, rest) {
  const live = navGuard();
  let inner = null;
  return {
    async load() {
      try {
        const mod = await import("./screens/platform.js");
        inner = mod.platformView(page, rest);
      } catch (e) { inner = null; } // not delivered yet
      if (inner) await inner.load();
    },
    render() {
      if (!live()) return;
      if (inner) { inner.render(); return; }
      $("#view").innerHTML = pageHead(t("menu.platform." + page) !== "menu.platform." + page ? t("menu.platform." + page) : t("menu.platform"), "")
        + `<div class="card"><div class="empty">${esc(t("app.menuUnavailable"))}</div></div>`;
    },
  };
}

// The onboarding of a new company (decision 0040 §10): GET api/auth/me gives its step until it is done (null after,
// and for every company made before the sign-up). While it is set, the app opens the wizard, but for the account
// area (My plan, the password), the help and the platform screens.
export const onboardingStep = () => (user && user.onboarding) || null;
const ONBOARDING_FREE = ["onboarding", "account", "help", "platform"];
export function onboardingRedirect(path) {
  const first = String(path || "").split("?")[0].split("/").filter(Boolean)[0] || "";
  return onboardingStep() && isAdmin() && !ONBOARDING_FREE.includes(first) ? "/onboarding" : null;
}

export function resolve(path) {
  const [where, query] = path.split("?");
  const parts = where.split("/").filter(Boolean).map(decodeURIComponent);
  const params = new URLSearchParams(query || "");
  // the operator's platform shell (UI report A-01): its home is the console; route() sends the client screens there
  if (platformShell() && (!parts.length || parts[0] === "onboarding" || (parts[0] === "account" && parts[1] === "plan"))) return platformView("accounts", []);
  // no plan at all (decision 0038): only the account area; the home page is My plan
  if (!parts.length) return noPlan() && hasPlans() ? planView("") : noBranch() ? accountView() : dashboardView();
  if (parts[0] === "onboarding") return isAdmin() && onboardingStep() ? onboardingView(parts[1] || "") : dashboardView();
  if (parts[0] === "account") return parts[1] === "plan" && hasPlans() ? planView(params.get("module") || params.get("feature") || "") : accountView();
  // the backups of the online service are the platform's (decision 0044): the operator's, under Platform
  if (parts.join("/") === "platform/backups") return isPlatform() && isSaas() ? backupView() : dashboardView();
  if (parts[0] === "platform") return isPlatform() ? platformView(parts[1] || "", parts.slice(2)) : dashboardView();
  // companies (the list: the server's answer may be a page or a plain list) and the mail settings of a company
  if (parts.join("/") === "admin/companies") return hasContext() && RES.companies && canOn(RES.companies) ? companiesView() : dashboardView();
  if (parts.join("/") === "admin/branches") return hasContext() && RES.branches && canOn(RES.branches) ? branchesView() : dashboardView();
  if (parts.join("/") === "admin/mail") return hasContext() && isAdmin() ? mailView(params.get("company") || "") : dashboardView();
  if (parts[0] === "help") return helpView(parts[1] || "");
  // a single-client server's administrator only: in SaaS a company administrator has no backup (the server answers 403)
  if (parts.join("/") === "admin/backups") return isAdmin() && !isSaas() ? backupView() : dashboardView();
  if (parts.join("/") === "admin/audit") return isAdmin() ? auditView() : dashboardView();
  if (parts.join("/") === "admin/privacy") return isAdmin() ? privacyView() : dashboardView();
  if (parts[0] === "admin" && parts[1] === "agent-keys") {
    if (!isAdmin()) return dashboardView();
    if (parts.length === 2) return agentKeysView();
    return parts.length === 3 ? agentKeyActivityView(parts[2]) : dashboardView();
  }
  // no menu entry: typed by hand (docs/decisions/0036); administrators only, like the Administration screens
  if (parts[0] === "api-docs") return isAdmin() ? apiDocsView(parts.slice(1).join("/")) : dashboardView();
  if (parts.join("/") === "admin/settings") return isAdmin() ? settingsView() : dashboardView();
  if (parts.join("/") === "inv/replenishment") return can("inv.replenishment") ? replenishmentView() : dashboardView();
  if (parts.slice(0, 2).join("/") === "prod/traceability") return can("prod.traceability") ? traceabilityView(parts[2], parts[3]) : dashboardView();
  if (parts.slice(0, 3).join("/") === "inv/stock/card" && parts.length >= 5) return can("inv.stock") ? stockCardView(parts[3], parts[4], parts[5], parts[6], parts[7]) : dashboardView();
  if (parts.join("/") === "qa/lots") return can("qa.lots") ? lotsView() : dashboardView();
  if (parts.join("/") === "rep/scor") return can("rep.scor") ? scorView() : dashboardView();
  if (parts.join("/") === "ap/price-variances") return can("ap.ppv") ? ppvView() : dashboardView();
  // CRM (decision 0039): the kanban / list (?view=list), a lead (/new: ?type=&team=&stage=), the activities
  if (parts[0] === "crm" && parts[1] === "pipeline") {
    if (!can("crm.pipeline")) return dashboardView();
    if (parts.length === 2) return pipelineView(params);
    if (parts[2] === "new" && parts.length === 3) return can("crm.pipeline", "create") ? leadView(null, params) : pipelineView(params);
    return /^\d+$/.test(parts[2]) && parts.length === 3 ? leadView(Number(parts[2]), params) : dashboardView();
  }
  if (parts.join("/") === "crm/activities") return can("crm.activities") ? activitiesView() : dashboardView();
  if (parts.join("/") === "crm/contacts") return can("crm.contacts") ? crmContactsView(params) : dashboardView(); // (?customer=)
  // CRM wave 6 (decision 0041 §2.4, §2.5): the import wizard, the duplicates to review, the pipeline by owner
  if (parts.join("/") === "crm/import") return can("crm.import") ? crmImportView() : dashboardView();
  if (parts.join("/") === "crm/duplicates") return can("crm.duplicates") ? crmDuplicatesView() : dashboardView();
  if (parts.join("/") === "crm/report") return can("crm.report") ? crmReportView() : dashboardView();
  // Sales > Quotes (decision 0041 §4): the list, a quote, a new one (?customer=&opportunity=&contact=: from a lead)
  if (parts[0] === "sales" && parts[1] === "quotes") {
    if (!can("sales.quotes")) return dashboardView();
    if (parts.length === 2) return quotesListView();
    if (parts[2] === "new" && parts.length === 3) return can("sales.quotes", "create") ? quoteEditorView(null, params) : quotesListView();
    return /^\d+$/.test(parts[2]) && parts.length === 3 ? quoteEditorView(Number(parts[2]), params) : dashboardView();
  }
  if (parts[0] === "admin" && parts[1] === "roles") {
    if (!isAdmin()) return dashboardView();
    if (parts.length === 2) return rolesListView();
    return roleFormView(parts[2] === "new" ? null : parts[2]);
  }
  const hit = routeOf(parts.join("/"));
  if (!hit) return dashboardView();
  const R = RES[hit.key];
  if ((R.admin && !isAdmin()) || !canOn(R)) return dashboardView(); // a screen the role may not open
  if (R.screen === "crm-automation") return hit.rest.length ? dashboardView() : crmAutomationView(hit.key); // CRM setup tabs (task C)
  if (!hit.rest.length) return listView(hit.key);
  if (hit.rest[0] === "new" && !R.noNew) return canOn(R, "create") ? formView(hit.key, null) : listView(hit.key);
  return formView(hit.key, hit.rest.join("/"));
}

// The entrance of a screen (decision 0046 D2): `view-enter` on #view after the first render of a route, for 500 ms. The
// screens draw their HTML again at each filter or keystroke: a redraw meanwhile takes the class off before it is
// painted (a MutationObserver runs before the next frame), so nothing plays twice.
const ENTER_MS = 500;
let endEntrance = () => {};
export function enterView(view) {
  endEntrance();
  view.classList.add("view-enter");
  const redraw = typeof MutationObserver === "function" ? new MutationObserver(() => endEntrance()) : null;
  if (redraw) redraw.observe(view, { childList: true });
  const timer = setTimeout(() => endEntrance(), ENTER_MS);
  endEntrance = () => {
    endEntrance = () => {};
    clearTimeout(timer);
    if (redraw) redraw.disconnect();
    view.classList.remove("view-enter");
  };
}

// The module of the screen: its color on #view (.mod-<key>), its icon in the page head
let shownModule = null;
function showModule(view, m) {
  if (shownModule) view.classList.remove("mod-" + shownModule);
  shownModule = m ? m.k : null;
  if (shownModule) view.classList.add("mod-" + shownModule);
  setPageIcon(m ? icon(m.icon, 22) : "");
}

// Each navigation bumps navSeq (state.js) before the screen is created: the screen keeps that value (navGuard), and
// an answer of the previous screen that arrives later is not rendered over this one. Neither is this one's answer
// (or its error) once the user has moved on again.
export async function route() {
  const token = nextNav();
  syncContext(); // the X-Company / X-Branch of the calls: the context of the user shown
  const to = redirectOf(currentPath()); // e.g. the old list of the locations: the warehouses (no new history entry)
  if (to) history.replaceState(null, "", "#" + to);
  // a screen of a module no plan of the account opens: My plan, on the plans that would (decision 0038)
  const locked = lockedModuleOf(currentPath());
  if (locked) history.replaceState(null, "", "#" + planRoute(locked));
  const wizard = onboardingRedirect(currentPath()); // a new company: its onboarding first
  if (wizard) history.replaceState(null, "", "#" + wizard);
  const console_ = platformRedirect(currentPath()); // the operator: the platform screens, never a client one
  if (console_) history.replaceState(null, "", "#" + console_);
  renderSidebar();
  endEntrance();
  showModule($("#view"), moduleOfPath(currentPath()));
  const v = resolve(currentPath());
  setReturnTo(null); // formView (synchronous, inside resolve) has taken it already: it never outlives one navigation
  // shown after 150 ms only (.is-late): a screen that loads at once does not blink. A list draws its skeleton.
  $("#view").innerHTML = `<div class="is-late">${v.loading ? v.loading() : `<div class="loading"><span class="spin" aria-hidden="true"></span><span role="status">${esc(t("common.loading"))}</span></div>`}</div>`;
  try {
    await v.load();
    if (token !== navSeq) return;
    setView(v);
    v.render();
    enterView($("#view"));
    window.scrollTo(0, 0);
  } catch (e) {
    if (token !== navSeq) return; // a failure of a screen the user already left
    $("#view").innerHTML = `<div class="card">${loadErrorHtml(e)}</div>`;
    const again = $("#view [data-retry]");
    if (again) again.addEventListener("click", () => route());
  }
}

// Another company / branch chosen (context.js): a record of the previous one would not be found, so a form goes
// back to its list; a list or a screen is shown again, with the data of the new branch
setContextChangedHandler(() => {
  const hit = routeOf(currentPath().split("?")[0]);
  const list = hit && hit.rest.length && RES[hit.key] ? listRoute(RES[hit.key]) : null;
  if (list && "#" + list !== location.hash) location.hash = "#" + list; // hashchange: route()
  else route();
});
