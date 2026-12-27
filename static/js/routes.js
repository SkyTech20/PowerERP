/* PowerERP: The menu entries, the routes and what the user may open. A leaf module: it imports only registry.js,
   state.js and views.js, so the screens, the resources, menu.js and router.js can all use it without an import cycle. */
import { RES } from "./registry.js";
import {
  allowed, can, entitledOn, entryAccess, featureOfScreen, hasContext, hasPlans, isAdmin, isPlatform, isSaas, noBranch, noPlan,
  PLATFORM_HOME, platformShell, setScreenPlans,
} from "./state.js";
import { TABSETS, listRoute } from "./views.js";

// ------------------------------------------------------------------ Menu entries
// Items given as plain strings are visible but disabled. icon: a name from icons.js (menu.js draws it); foot: drawn
// at the bottom of the sidebar.
// Options of an entry (decision 0038):
//   admin: true      administrators of the account only;   platform: true   platform operators only (Platform menu)
//   plan: "<module>" the module of the plans that opens it (default: its group's key; Administration: none, the
//                    account area, open without a plan); plan: null = the account area
//   ctx: true        only with a server that knows companies and branches (/api/auth/me gives `companies`);
//                    off: "placeholder" draws it, without one, as a disabled entry (as before)
//   plans: true      only with a server that sells plans (/api/auth/me gives `modules`)
//   single: true     only on a single-client server (ERP_TENANCY=single): e.g. the backups, platform-wide in SaaS
//   saas: true       only on the online service (the operator's Backups, under Platform: decision 0044)
//   soon: true       a screen whose server permissions exist (powererp/core/permissions.py SCREENS) but whose page
//                    is not built yet: drawn as a disabled entry, like a plain string, never opened (its route is
//                    the one the screen will take; drop `soon` when the screen lands)
export const MENU = [
  { k: "dashboard", icon: "home", route: "/" },
  { k: "account.plan", icon: "tag", route: "/account/plan", plans: true, plan: null, foot: true },
  { k: "help", icon: "help", route: "/help", foot: true },
  { sep: true },
  { k: "gl", icon: "book", items: [{ k: "gl.accounts", route: "/gl", plan: "master" }, { k: "gl.projects", route: "/gl/projects", plan: "master" }, "gl.journal", "gl.periods", "gl.statements", "gl.budgets", "gl.bankrec"] },
  { k: "ap", icon: "card", items: [{ k: "ap.suppliers", route: "/suppliers", plan: "master" }, { k: "ap.invoices", route: "/invoices" }, { k: "ap.ppv", route: "/ap/price-variances" }, "ap.payments", "ap.chequeRun", "ap.recurring", "ap.aging"] },
  { k: "pur", icon: "cart", items: [{ k: "pur.po", route: "/po" }, { k: "pur.receptions", route: "/receptions" }, "pur.requisitions", "pur.returns", "pur.pricelists"] },
  { k: "ar", icon: "wallet", items: ["ar.invoices", "ar.receipts", "ar.credits", "ar.collections"] },
  { k: "sales", icon: "trend", items: [{ k: "sales.customers", route: "/sales/customers", plan: "master" }, { k: "sales.priceLists", route: "/sales/price-lists" }, { k: "sales.quotes", route: "/sales/quotes" }, { k: "sales.invoices", route: "/sales/invoices" }, "sales.orders", "sales.shipping", "sales.commissions"] },
  { k: "inv", icon: "box", items: [
    { k: "inv.items", route: "/inv/items", plan: "master" }, { k: "inv.stock", route: "/inv/stock" }, { k: "inv.movements", route: "/inv/movements" },
    { k: "inv.replenishment", route: "/inv/replenishment" }, { k: "inv.count", route: "/inv/counts" }, { k: "inv.valuation", route: "/inv/valuation" },
    { k: "inv.warehouses", route: "/inv/warehouses", plan: "master" }, { k: "inv.params", route: "/inv/params" }, { k: "inv.setup", route: "/inv/categories", plan: "master" },
  ] },
  { k: "prod", icon: "factory", items: [
    { k: "prod.recipes", route: "/prod/recipes" }, { k: "prod.orders", route: "/prod/orders" }, "prod.shopfloor", { k: "prod.traceability", route: "/prod/traceability" }, "prod.schedule", "prod.mrp",
    { k: "prod.items", route: "/prod/items" }, { k: "prod.operations", route: "/prod/operations" }, { k: "prod.resources", route: "/prod/resources" },
    { k: "prod.workcenters", route: "/prod/work-centers" }, { k: "prod.setupmatrix", route: "/prod/setup-matrix" }, { k: "prod.calendars", route: "/prod/calendars" }, { k: "prod.setup", route: "/prod/capabilities" },
  ] },
  { k: "qa", icon: "shield", items: [{ k: "qa.lots", route: "/qa/lots" }, { k: "qa.nc", route: "/qa/nonconformances" }] },
  { k: "hr", icon: "users", items: ["hr.employees", "hr.timesheets", "hr.payroll", "hr.benefits"] },
  { k: "fa", icon: "building", items: ["fa.assets", "fa.depreciation"] },
  { k: "proj", icon: "folder", items: ["proj.projects", "proj.jobcost"] },
  { k: "crm", icon: "contacts", items: [
    { k: "crm.pipeline", route: "/crm/pipeline" }, { k: "crm.activities", route: "/crm/activities" }, { k: "crm.contacts", route: "/crm/contacts", plan: "master" },
    { k: "crm.report", route: "/crm/report" }, { k: "crm.import", route: "/crm/import" }, { k: "crm.duplicates", route: "/crm/duplicates" },
    { k: "crm.teams", route: "/crm/teams" }, { k: "crm.setup", route: "/crm/setup" },
  ] },
  { k: "rep", icon: "chart", items: [{ k: "rep.scor", route: "/rep/scor" }, "rep.designer", "rep.bi"] },
  { k: "admin", icon: "sliders", items: [
    { k: "admin.companies", route: "/admin/companies", admin: true, plan: "master", ctx: true, off: "placeholder" },
    { k: "admin.branches", route: "/admin/branches", admin: true, plan: "master", ctx: true },
    { k: "admin.users", route: "/admin/users", admin: true }, { k: "admin.roles", route: "/admin/roles", admin: true },
    { k: "admin.audit", route: "/admin/audit", admin: true }, { k: "admin.privacy", route: "/admin/privacy", admin: true },
    { k: "admin.agentKeys", route: "/admin/agent-keys", admin: true }, { k: "admin.taxes", route: "/admin/taxes", plan: "master" }, "admin.currencies",
    { k: "admin.mail", route: "/admin/mail", admin: true, plan: "master", ctx: true },
    { k: "admin.backups", route: "/admin/backups", admin: true, single: true },
    { k: "admin.settings", route: "/admin/settings", admin: true, plan: "master" },
  ] },
  { k: "platform", icon: "settings", platform: true, items: [
    { k: "platform.plans", route: "/platform/plans", platform: true, plan: null }, { k: "platform.accounts", route: "/platform/accounts", platform: true, plan: null },
    { k: "platform.policies", route: "/platform/policies", platform: true, plan: null }, { k: "platform.settings", route: "/platform/settings", platform: true, plan: null },
    { k: "platform.backups", route: "/platform/backups", platform: true, saas: true, plan: null },
  ] },
];

// The module of the plans an entry needs (null: none, the account area)
const PLAN_OF = new Map();
MENU.forEach((m) => {
  if (m.route) PLAN_OF.set(m, "plan" in m ? m.plan : null);
  (m.items || []).filter((i) => typeof i === "object").forEach((i) => PLAN_OF.set(i, "plan" in i ? i.plan : m.k === "admin" ? null : m.k));
});
export const planOf = (i) => (PLAN_OF.has(i) ? PLAN_OF.get(i) : null);
// state.can() checks the plans of a screen too (the hand-written screens ask can("inv.stock")…)
setScreenPlans(Object.fromEntries([...PLAN_OF].filter(([i, p]) => i.k && p).map(([i, p]) => [i.k, p])));

// Is the entry part of this server (tenancy, plans, operator)? The operator's platform shell has the Platform
// entries only (the client modules and Administration are the clients').
const present = (i) => !(i.ctx && !hasContext()) && !(i.plans && !hasPlans()) && !(i.single && isSaas()) && !(i.saas && !isSaas()) && !(i.platform && !isPlatform())
  && !(platformShell() && !i.platform);
// May the user's role open the entry (its plans aside)?
const roleAllows = (i, action = "view") => (i.platform ? isPlatform() : i.admin ? isAdmin() : allowed(i.k, action));
// What the menu draws for an entry:
//   "placeholder" a module still to come (a plain string): disabled;   "hidden" not drawn (not on this server)
//   "denied"      the role may not open it;   "locked" the company's plan does not open it (upgrade needed, a link
//                 to My plan);   "read" read / export mode (its plan ended);   "open" open
// The company's capabilities decide when the server sent them (decision 0040): a feature not released is drawn as a
// placeholder, never usable; otherwise the 0038 module of the entry (planOf).
export function itemState(i) {
  if (typeof i !== "object" || i.soon) return "placeholder";
  if (!present(i)) return i.off === "placeholder" ? "placeholder" : "hidden";
  if ((noPlan() || noBranch()) && planOf(i)) return "hidden"; // no plan at all, or no branch: only the account area
  if (!roleAllows(i)) return "denied";
  if (!planOf(i)) return "open"; // the account area (Administration's own entries, the operator's)
  const a = entryAccess(i.k, planOf(i));
  if (a === "unavailable") return "placeholder";
  return a === "locked" ? "locked" : a === "read" ? "read" : "open";
}
// Where a locked entry sends to (My plan on it): its feature when the server names one, else its 0038 module
export const lockTarget = (i) => (i && (featureOfScreen(i.k) || planOf(i))) || null;
// A top entry (Dashboard, My plan, Help): My plan only with plans; no dashboard while the account has no plan; the
// operator's platform shell: Help only
export const topShown = (m) => (platformShell() ? m.k === "help"
  : !(m.plans && !hasPlans()) && !(m.k === "dashboard" && (noPlan() || noBranch())));
// The operator's platform shell: where a path goes instead (null: it stays). Open: the Platform screens, My account
// (#/account: the password) and Help; anything else (the dashboard, My plan, a client screen) opens the console.
export function platformRedirect(path) {
  if (!platformShell()) return null;
  const parts = String(path || "").split("?")[0].split("/").filter(Boolean);
  if (parts[0] === "platform" || parts[0] === "help" || (parts[0] === "account" && parts.length === 1)) return null;
  return PLATFORM_HOME;
}
// Menu items the user may open (a read-only one too)
export const usable = (i) => ["open", "read"].includes(itemState(i));

// My plan, opened on the plans that unlock a module or a feature (a locked entry, a locked address): a feature key
// has a dot ("sales.orders"), a 0038 module none ("crm")
export const PLAN_ROUTE = "/account/plan";
export const planRoute = (mod) => PLAN_ROUTE + (mod ? (String(mod).includes(".") ? "?feature=" : "?module=") + encodeURIComponent(mod) : "");

// The screen (menu key) of a resource: the menu entry it opens from (a tab opens from the first tab's entry).
const SCREEN_OF_ROUTE = Object.fromEntries(MENU.flatMap((m) => m.items || []).filter((i) => typeof i === "object").map((i) => [i.route, i]));
export function menuItemOf(R) {
  const first = R.tabset ? RES[TABSETS[R.tabset][0][0]] : R;
  return SCREEN_OF_ROUTE[R.menu || first.menu || first.route] || SCREEN_OF_ROUTE[R.route] || null;
}
// May the user do this on the screen of resource R? (an administrator-only screen: administrators only). The plans
// count too: on a module whose plan ended (read only) every action but "view" is refused, so forms open read only,
// without New / Save / Delete.
export function canOn(R, action = "view") {
  const item = menuItemOf(R);
  if (!item) return isAdmin();
  return roleAllows(item, action) && (!planOf(item) || entitledOn(item.k, planOf(item), action));
}
// The feature (or 0038 module) whose plan the path needs when the company's plan does not open it (the router shows
// My plan instead), or null. The path of a screen the role may not open anyway is not "locked" (it goes to the
// dashboard, as before).
export function lockedModuleOf(path) {
  const item = SCREEN_OF_ROUTE[activeMenuRoute(path.split("?")[0])];
  return item && itemState(item) === "locked" ? lockTarget(item) : null;
}

// ------------------------------------------------------------------ Routes
export function currentPath() {
  const h = location.hash.replace(/^#/, "");
  return h ? (h.startsWith("/") ? h : "/" + h) : "/";
}

// Menu entries that open the first screen of a tab set
export const ALIASES = { "/gl": "gl", "/admin/taxes": "taxcodes", "/crm/setup": "crmtags" };
export const routeOf = (path) => {
  const norm = "/" + path.split("/").filter(Boolean).join("/");
  if (ALIASES[norm]) return { key: ALIASES[norm], rest: [] };
  const key = Object.keys(RES).filter((k) => norm === RES[k].route || norm.startsWith(RES[k].route + "/"))
    .sort((a, b) => RES[b].route.length - RES[a].route.length)[0];
  return key ? { key, rest: norm.slice(RES[key].route.length).split("/").filter(Boolean) } : null;
};
// A path that is no screen of its own, and where it goes instead: the bare route of a resource with no tab of its
// own (hideTab, e.g. /inv/locations: the old list of every location) -> the first screen of its tab set
// (/inv/warehouses). Its forms (/inv/locations/<warehouse>/<code>, /new) stay. null: the path is a screen.
export function redirectOf(path) {
  const hit = routeOf(path.replace(/^#/, ""));
  if (!hit || hit.rest.length || !RES[hit.key].hideTab) return null;
  const to = listRoute(RES[hit.key]);
  return to !== RES[hit.key].route ? to : null;
}
// May the user open this path (a link to another screen, e.g. the product of a stock line)?
export function canOpen(path) {
  const parts = path.replace(/^#/, "").split("/").filter(Boolean);
  if (parts.join("/") === "inv/replenishment") return can("inv.replenishment");
  if (parts.slice(0, 2).join("/") === "prod/traceability") return can("prod.traceability");
  if (parts.join("/") === "qa/lots") return can("qa.lots");
  if (parts.join("/") === "rep/scor") return can("rep.scor");
  if (parts.join("/") === "ap/price-variances") return can("ap.ppv");
  if (parts.slice(0, 2).join("/") === "crm/pipeline") return can("crm.pipeline"); // the kanban, the list, a lead
  if (parts.join("/") === "crm/activities") return can("crm.activities");
  if (parts.join("/") === "crm/contacts") return can("crm.contacts");
  if (parts.join("/") === "crm/import") return can("crm.import");
  if (parts.join("/") === "crm/duplicates") return can("crm.duplicates");
  if (parts.join("/") === "crm/report") return can("crm.report");
  if (parts.slice(0, 2).join("/") === "sales/quotes") return can("sales.quotes"); // the list, a quote (decision 0041 §4)
  const hit = routeOf(parts.join("/"));
  return !hit || canOn(RES[hit.key]);
}
// The one menu entry to mark for a path: the entry of its screen, else the longest entry the path sits under. Never
// two: /gl/projects marks Projects, not also "GL Accounts" (/gl), whose route is a prefix of it.
export function activeMenuEntry(path, routes) {
  path = path.split("?")[0]; // My plan opened on a module: #/account/plan?module=crm
  const menuRoute = activeMenuRoute(path);
  if (routes.includes(menuRoute)) return menuRoute;
  if (path === "/") return routes.includes("/") ? "/" : null;
  return routes.filter((r) => r !== "/" && (path === r || path.startsWith(r + "/"))).sort((a, b) => b.length - a.length)[0] || null;
}
export function activeMenuRoute(path) {
  if (path.startsWith("/prod/traceability")) return "/prod/traceability";
  if (path === "/qa/lots") return "/qa/lots";
  if (path === "/rep/scor") return "/rep/scor";
  if (path === "/ap/price-variances") return "/ap/price-variances";
  if (path === "/crm/pipeline" || path.startsWith("/crm/pipeline/")) return "/crm/pipeline";
  if (path === "/crm/activities") return "/crm/activities";
  if (path === "/crm/contacts" || path === "/crm/import" || path === "/crm/duplicates" || path === "/crm/report") return path;
  if (path === "/sales/quotes" || path.startsWith("/sales/quotes/")) return "/sales/quotes";
  const hit = routeOf(path);
  if (!hit) return path;
  const R = RES[hit.key];
  if (!R) return path; // an alias whose resources are not registered (a test without the resource files)
  return R.menu || (R.tabset ? RES[TABSETS[R.tabset][0][0]].menu || RES[TABSETS[R.tabset][0][0]].route : R.route);
}
