/* PowerERP: State shared by the screens: the logged-in user, the screen shown, defaults for the next new form, lookup cache. */

export let user = null; // logged-in user (GET api/auth/me)
export let view = null; // the screen shown (an object with load() and render())
export let prefill = null; // { key, values }: defaults for the next "new" form (e.g. a movement for this product)
export const lookupCache = {};
export const isAdmin = () => !!user && !!user.isAdmin;
// A permission of the user's role ("<screen>:<action>", powererp/core/permissions.py), without the plans.
export const allowed = (screen, action = "view") => isAdmin() || (!!user && (user.permissions || []).includes(`${screen}:${action}`));

// ------------------------------------------------------------------ Account, company, branch, plans (decision 0038)
// What /api/auth/me says of them; a single-tenant server sends none of these fields: the app is then exactly as
// before (every module in write, no switcher, no plan screen).
export const tenancy = () => (user && user.tenancy) || "single";
export const isSaas = () => tenancy() === "saas";
export const isPlatform = () => !!user && !!user.platform; // a platform operator (Platform menu)
// The online service's operator gets the platform shell (UI report A-01): the Platform menu, Help and My account only;
// no client company, module menu, dashboard nor My plan. It lands on the operator console (PLATFORM_HOME).
export const platformShell = () => isPlatform() && isSaas();
export const PLATFORM_HOME = "/platform/accounts";
export const hasContext = () => !!user && Array.isArray(user.companies); // the server knows companies / branches
export const hasPlans = () => !!user && Array.isArray(user.modules); // the server gates the modules by plan
export const currentCompany = () => (user && user.company) || null;
export const currentBranch = () => (user && user.branch) || null;
export const allowedCompanies = () => (hasContext() ? user.companies : []);
export const accountStatus = () => (user && user.account && user.account.status) || "active";
// The modules the plans open in write, or read only (a plan that ended: { module: { until } }); none at all = only
// the account area (My plan, users, roles…) is open.
export const readOnlyModules = () => (hasPlans() && user.readOnly) || {};
// The capabilities of the company (decision 0040 §7): `capabilities` of /api/auth/me (SaaS only), the same body as
// GET /api/account/capabilities. The screens never decide: they hide or badge, the server checks every call.
export const caps = () => (user && user.capabilities) || null;
export const hasCaps = () => !!caps() && !!caps().screens;
// A company on a plan of decision 0040 (Free at least) is never "no plan"
export const noPlan = () => hasPlans() && !user.modules.length && !Object.keys(readOnlyModules()).length && !(caps() && caps().subscription);
// What the company's plan gives on a screen (menu key), the account's 0038 plans included: "write", "read",
// "upgrade", "unavailable"; null when the server sent nothing for it (single-tenant server, an entry with no feature)
export const screenAccess = (screen) => (hasCaps() && screen && caps().screens[screen]) || null;
// The feature of the registry behind a screen (menu key), and the plans that open it: [{ code, name }]
export const featureOfScreen = (screen) => (hasCaps() && (caps().screenFeatures || {})[screen]) || null;
export function upgradePlansOf(screen) {
  const f = featureOfScreen(screen);
  const names = (hasCaps() && caps().plans) || {};
  return ((f && hasCaps() && (caps().upgrade || {})[f]) || []).map((code) => ({ code, name: names[code] || code }));
}
// No branch left that the user may work in (403 no_branch on the business routes): only the account area too
export const noBranch = () => hasContext() && !currentBranch();
// "write", "read" or "locked": what the plans give on a module. No module (the account area), or a server without
// plans: "write". A user left with no branch it may work in (403 no_branch) has only the account area.
export function moduleAccess(mod) {
  if (!mod || !hasPlans()) return "write";
  if (hasContext() && !currentBranch()) return "locked";
  if (user.modules.includes(mod)) return accountStatus() === "active" ? "write" : "read"; // a suspended account: read only
  return readOnlyModules()[mod] ? "read" : "locked";
}
// What the plans give on a menu entry: its screen's answer in the capabilities when there is one ("unavailable": a
// feature not released, never usable; "upgrade" -> "locked"), else the 0038 module of the entry (moduleAccess).
export function entryAccess(screen, mod) {
  const a = screenAccess(screen);
  if (a == null) return moduleAccess(mod);
  if (hasContext() && !currentBranch()) return "locked";
  if (a === "write") return accountStatus() === "active" ? "write" : "read"; // a suspended account: read only
  if (a === "read") return "read";
  return a === "unavailable" ? "unavailable" : "locked";
}
// May the plans do this action on the entry? On a read-only one, only "view" (403 module_read_only otherwise)
export function entitledOn(screen, mod, action = "view") {
  const a = entryAccess(screen, mod);
  return a === "write" || (a === "read" && action === "view");
}
// The public plans that open a locked module: [{ code, name }]
export const plansFor = (mod) => (hasPlans() && user.locked && user.locked[mod]) || [];
// May the plans do this action on the module? On a read-only one, only "view" (the server refuses the rest:
// 403 module_read_only)
export function entitled(mod, action = "view") {
  const a = moduleAccess(mod);
  return a === "write" || (a === "read" && action === "view");
}
// The module (plan key) of each screen, given by routes.js (its menu entries): a screen with none is not gated here
const screenPlans = {};
export function setScreenPlans(map) { Object.assign(screenPlans, map); }
export const planOfScreen = (screen) => screenPlans[screen] || null;

// A permission of the user's role on a screen, and the plans allow it ("<screen>:<action>"); the server checks both.
export const can = (screen, action = "view") => allowed(screen, action) && entitledOn(screen, planOfScreen(screen), action);
export function setUser(u) { user = u; }
export function setView(v) { view = v; }
export function setPrefill(p) { prefill = p; }
export function clearLookups() { Object.keys(lookupCache).forEach((k) => delete lookupCache[k]); }

// Navigation: navSeq goes up each time the router shows another screen (and on logout). A screen keeps the value it
// was created with (navGuard) and does nothing with an answer that arrives once the user has moved on: no render,
// no history.replaceState, no focus. onLeave(fn): fn runs once at the next navigation (pending timers, observers).
export let navSeq = 0;
const leaving = new Set();
export function nextNav() {
  navSeq += 1;
  const fns = [...leaving];
  leaving.clear();
  fns.forEach((fn) => { try { fn(); } catch (e) { /* a cleanup never stops the navigation */ } });
  return navSeq;
}
export function onLeave(fn) { leaving.add(fn); return fn; }
// What floats over the screen without being a dialog (the menu of a row) goes when a dialog opens: a dialog says so with
// dialogOpens(), before it takes the focus.
const floating = new Set();
export function onDialog(fn) { floating.add(fn); return fn; }
export const dialogOpens = () => floating.forEach((fn) => fn());
// A screen with values that are not saved says how to leave it (guardLeave in leave.js): { move(): the
// address has changed; true: the screen stays, it asks by itself, ask(): Promise<true: leave>, allow(): it asks no more }.
// null for every other screen. What leaves the screen without a move of the address (another company or branch,
// signing out) calls mayLeave() before anything is changed.
let leaveGuard = null;
export function setLeaveGuard(g) { leaveGuard = g; }
export const mayLeave = async () => (leaveGuard ? leaveGuard.ask() : true);
export const letLeave = () => { if (leaveGuard) leaveGuard.allow(); };
// The hashchange listener of the app (main.js, the first one of the window: they run in the order they were added): the
// guard decides before the router draws anything, and a move it takes is not seen by the listeners after this one.
export const onMove = (route) => (e) => {
  if (!user) return;
  if (leaveGuard && leaveGuard.move()) e.stopImmediatePropagation();
  else route();
};
// () => true while the screen created now is still the one shown
export const navGuard = () => { const n = navSeq; return () => n === navSeq; };
// A debounce timer of a screen (the search box): debounce(fn, ms) cancels the pending call and plans this one;
// it is cancelled at the next navigation and never runs once live() is false.
export function debouncer(live) {
  let id = null;
  const cancel = () => { clearTimeout(id); id = null; };
  return (fn, ms) => {
    cancel();
    onLeave(cancel);
    id = setTimeout(() => { id = null; if (!live || live()) fn(); }, ms);
  };
}

// The tab a form opens on (e.g. back from a location to the Locations tab of its warehouse), used once
export let formTab = null;
export function setFormTab(v) { formTab = v; }
// Where the next form of RES[key] goes back to when another screen opened it (e.g. the manufacturing data from
// the Manufacturing tab of a product): { key, route, tab }; read once, by that form only
export let returnTo = null;
export function setReturnTo(v) { returnTo = v; }
// The user stays on a changed form instead: what was prepared for the screen that was to open is forgotten
export function dropHints() { prefill = null; formTab = null; returnTo = null; }
