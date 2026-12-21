/* PowerERP: Hash router: the URL -> the screen. */
import { $, esc, t } from "./core.js";
import { renderSidebar } from "./menu.js";
import { RES } from "./registry.js";
import { canOn, currentPath, redirectOf, routeOf } from "./routes.js";
import { accountView } from "./screens/account.js";
import { agentKeyActivityView, agentKeysView } from "./screens/agentkeys.js";
import { apiDocsView } from "./screens/apidocs.js";
import { auditView } from "./screens/audit.js";
import { backupView } from "./screens/backups.js";
import { privacyView } from "./screens/privacy.js";
import { ppvView } from "./screens/ppv.js";
import { dashboardView } from "./screens/dashboard.js";
import { formView } from "./screens/form.js";
import { helpView } from "./screens/help.js";
import { listView } from "./screens/list.js";
import { lotsView } from "./screens/lots.js";
import { scorView } from "./screens/scor.js";
import { stockCardView } from "./screens/stockcard.js";
import { replenishmentView } from "./screens/replenishment.js";
import { traceabilityView } from "./screens/traceability.js";
import { roleFormView, rolesListView } from "./screens/roles.js";
import { settingsView } from "./screens/settings.js";
import { can, isAdmin, navSeq, nextNav, setReturnTo, setView } from "./state.js";

// ------------------------------------------------------------------ Router
// The routes and the permission helpers are in routes.js (no import cycle); re-exported for the older importers.
export { ALIASES, activeMenuRoute, canOpen, currentPath, routeOf } from "./routes.js";

export function resolve(path) {
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  if (!parts.length) return dashboardView();
  if (parts[0] === "account") return accountView();
  if (parts[0] === "help") return helpView(parts[1] || "");
  if (parts.join("/") === "admin/backups") return isAdmin() ? backupView() : dashboardView();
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
  if (parts[0] === "admin" && parts[1] === "roles") {
    if (!isAdmin()) return dashboardView();
    if (parts.length === 2) return rolesListView();
    return roleFormView(parts[2] === "new" ? null : parts[2]);
  }
  const hit = routeOf(parts.join("/"));
  if (!hit) return dashboardView();
  const R = RES[hit.key];
  if ((R.admin && !isAdmin()) || !canOn(R)) return dashboardView(); // a screen the role may not open
  if (!hit.rest.length) return listView(hit.key);
  if (hit.rest[0] === "new" && !R.noNew) return canOn(R, "create") ? formView(hit.key, null) : listView(hit.key);
  return formView(hit.key, hit.rest.join("/"));
}

// Each navigation bumps navSeq (state.js) before the screen is created: the screen keeps that value (navGuard), and
// an answer of the previous screen that arrives later is not rendered over this one. Neither is this one's answer
// (or its error) once the user has moved on again.
export async function route() {
  const token = nextNav();
  const to = redirectOf(currentPath()); // e.g. the old list of the locations: the warehouses (no new history entry)
  if (to) history.replaceState(null, "", "#" + to);
  renderSidebar();
  const v = resolve(currentPath());
  setReturnTo(null); // formView (synchronous, inside resolve) has taken it already: it never outlives one navigation
  $("#view").innerHTML = `<div class="empty">${esc(t("common.loading"))}</div>`;
  try {
    await v.load();
    if (token !== navSeq) return;
    setView(v);
    v.render();
    window.scrollTo(0, 0);
  } catch (e) {
    if (token !== navSeq) return; // a failure of a screen the user already left
    $("#view").innerHTML = `<div class="card"><div class="empty">${esc(t("err.generic"))}</div></div>`;
  }
}
