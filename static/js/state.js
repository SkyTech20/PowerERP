/* PowerERP: State shared by the screens: the logged-in user, the screen shown, defaults for the next new form, lookup cache. */

export let user = null; // logged-in user (GET api/auth/me)
export let view = null; // the screen shown (an object with load() and render())
export let prefill = null; // { key, values }: defaults for the next "new" form (e.g. a movement for this product)
export const lookupCache = {};
export const isAdmin = () => !!user && !!user.isAdmin;
// A permission of the user's role ("<screen>:<action>", powererp/core/permissions.py); the server checks it again.
export const can = (screen, action = "view") => isAdmin() || (!!user && (user.permissions || []).includes(`${screen}:${action}`));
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
