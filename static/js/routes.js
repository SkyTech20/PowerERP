/* PowerERP: The menu entries, the routes and what the user may open. A leaf module: it imports only registry.js,
   state.js and views.js, so the screens, the resources, menu.js and router.js can all use it without an import cycle. */
import { RES } from "./registry.js";
import { can, isAdmin } from "./state.js";
import { TABSETS, listRoute } from "./views.js";

// ------------------------------------------------------------------ Menu entries
// Items given as plain strings are visible but disabled. icon: a name from icons.js (menu.js draws it); foot: drawn
// at the bottom of the sidebar.
export const MENU = [
  { k: "dashboard", icon: "home", route: "/" },
  { k: "help", icon: "help", route: "/help", foot: true },
  { sep: true },
  { k: "gl", icon: "book", items: [{ k: "gl.accounts", route: "/gl" }, { k: "gl.projects", route: "/gl/projects" }, "gl.journal", "gl.periods", "gl.statements", "gl.budgets", "gl.bankrec"] },
  { k: "ap", icon: "card", items: [{ k: "ap.suppliers", route: "/suppliers" }, { k: "ap.invoices", route: "/invoices" }, { k: "ap.ppv", route: "/ap/price-variances" }, "ap.payments", "ap.chequeRun", "ap.recurring", "ap.aging"] },
  { k: "pur", icon: "cart", items: [{ k: "pur.po", route: "/po" }, { k: "pur.receptions", route: "/receptions" }, "pur.requisitions", "pur.returns", "pur.pricelists"] },
  { k: "ar", icon: "wallet", items: ["ar.invoices", "ar.receipts", "ar.credits", "ar.collections"] },
  { k: "sales", icon: "trend", items: [{ k: "sales.customers", route: "/sales/customers" }, { k: "sales.priceLists", route: "/sales/price-lists" }, { k: "sales.invoices", route: "/sales/invoices" }, "sales.quotes", "sales.orders", "sales.shipping", "sales.commissions"] },
  { k: "inv", icon: "box", items: [
    { k: "inv.items", route: "/inv/items" }, { k: "inv.stock", route: "/inv/stock" }, { k: "inv.movements", route: "/inv/movements" },
    { k: "inv.replenishment", route: "/inv/replenishment" }, { k: "inv.count", route: "/inv/counts" }, { k: "inv.valuation", route: "/inv/valuation" },
    { k: "inv.warehouses", route: "/inv/warehouses" }, { k: "inv.params", route: "/inv/params" }, { k: "inv.setup", route: "/inv/categories" },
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
  { k: "crm", icon: "contacts", items: ["crm.contacts", "crm.opportunities"] },
  { k: "rep", icon: "chart", items: [{ k: "rep.scor", route: "/rep/scor" }, "rep.designer", "rep.bi"] },
  { k: "admin", icon: "sliders", items: ["admin.companies", { k: "admin.users", route: "/admin/users", admin: true }, { k: "admin.roles", route: "/admin/roles", admin: true }, { k: "admin.audit", route: "/admin/audit", admin: true }, { k: "admin.privacy", route: "/admin/privacy", admin: true }, { k: "admin.agentKeys", route: "/admin/agent-keys", admin: true }, { k: "admin.taxes", route: "/admin/taxes" }, "admin.currencies", { k: "admin.backups", route: "/admin/backups", admin: true }, { k: "admin.settings", route: "/admin/settings", admin: true }] },
];
// Menu items flagged admin: true are links for administrators only; the others need the view of their screen
// (the menu key is the screen of the permissions).
export const usable = (i) => typeof i === "object" && (i.admin ? isAdmin() : can(i.k));

// The screen (menu key) of a resource: the menu entry it opens from (a tab opens from the first tab's entry).
const SCREEN_OF_ROUTE = Object.fromEntries(MENU.flatMap((m) => m.items || []).filter((i) => typeof i === "object").map((i) => [i.route, i]));
export function menuItemOf(R) {
  const first = R.tabset ? RES[TABSETS[R.tabset][0][0]] : R;
  return SCREEN_OF_ROUTE[R.menu || first.menu || first.route] || SCREEN_OF_ROUTE[R.route] || null;
}
// May the user do this on the screen of resource R? (an administrator-only screen: administrators only)
export function canOn(R, action = "view") {
  const item = menuItemOf(R);
  if (!item) return isAdmin();
  return item.admin ? isAdmin() : can(item.k, action);
}

// ------------------------------------------------------------------ Routes
export function currentPath() {
  const h = location.hash.replace(/^#/, "");
  return h ? (h.startsWith("/") ? h : "/" + h) : "/";
}

// Menu entries that open the first screen of a tab set
export const ALIASES = { "/gl": "gl", "/admin/taxes": "taxcodes" };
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
  const hit = routeOf(parts.join("/"));
  return !hit || canOn(RES[hit.key]);
}
// The one menu entry to mark for a path: the entry of its screen, else the longest entry the path sits under. Never
// two: /gl/projects marks Projects, not also "GL Accounts" (/gl), whose route is a prefix of it.
export function activeMenuEntry(path, routes) {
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
  const hit = routeOf(path);
  if (!hit) return path;
  const R = RES[hit.key];
  if (!R) return path; // an alias whose resources are not registered (a test without the resource files)
  return R.menu || (R.tabset ? RES[TABSETS[R.tabset][0][0]].menu || RES[TABSETS[R.tabset][0][0]].route : R.route);
}
