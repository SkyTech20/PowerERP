/* PowerERP: Page header and tab sets shared by the screens. */
import { esc, t } from "./core.js";
import { RES } from "./registry.js";

// ------------------------------------------------------------------ Views
export const listState = {};
// What a screen keeps while the app is open (its filters, its page): the object fresh() makes. The same object is put
// back as it was by clearListState(), so the screens hold it as they like.
const kept = [];
export function keptState(fresh) {
  const o = fresh();
  kept.push([o, fresh]);
  return o;
}
// On logout and in another company: the next one starts with fresh lists (no search, page or filter of the previous one)
export function clearListState() {
  Object.keys(listState).forEach((k) => delete listState[k]);
  kept.forEach(([o, fresh]) => { Object.keys(o).forEach((k) => delete o[k]); Object.assign(o, fresh()); });
}

// The icon (<svg>) of the module of the screen shown, "" for none: router.js sets it at each navigation, so every page
// head draws it on a tile (its color: the .mod-<key> class of #view) without the screens knowing of it.
let pageIcon = "";
export function setPageIcon(svg) { pageIcon = svg; }

export function pageHead(title, sub, actions, crumbs) {
  const tile = pageIcon ? `<span class="head-tile" aria-hidden="true">${pageIcon}</span>` : "";
  return `<div class="page-head">${tile ? `<div class="head-main">${tile}` : ""}<div>${crumbs ? `<div class="crumbs">${crumbs}</div>` : ""}<h1>${esc(title)}</h1>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>${tile ? "</div>" : ""}
    <div class="actions">${actions || ""}</div></div>`;
}

// What could not be loaded: why, and a button that asks again ([data-retry]: the screen binds it; login.js presses it
// once the user has signed in again)
export function loadErrorHtml(e) {
  const own = e && e.code ? "err." + e.code : "err.generic";
  return `<div class="empty is-error" role="alert"><p>${esc(t(t(own) !== own ? own : "err.generic"))}</p><button type="button" class="btn" data-retry>${esc(t("common.retry"))}</button></div>`;
}

// Screens shown as tabs of one menu entry: [resource key, label]
export const TABSETS = {
  gl: [["gl", "gl.tab.accounts"], ["cc", "gl.tab.cc"]],
  tax: [["taxcodes", "tax.tab.codes"], ["taxgroups", "tax.tab.groups"]],
  wh: [["warehouses", "wh.tab.warehouses"], ["locations", "wh.tab.locations"]],
  setup: [["categories", "setup.tab.categories"], ["uom", "setup.tab.uom"], ["uomconv", "setup.tab.conv"]],
  mfgcal: [["calendars", "mfg.tab.cal"], ["calexceptions", "mfg.tab.exc"]],
  mfgsetup: [["capabilities", "mfg.tab.cap"], ["setupfamilies", "mfg.tab.fam"], ["downtimereasons", "mfg.tab.down"], ["scrapreasons", "mfg.tab.scrap"]],
};
// A resource with hideTab is still part of its tab set (its help codes, its title) but has no tab of its own
// (e.g. the locations: a tab inside each warehouse); a tab set left with one tab shows no tab bar.
export function tabsHtml(R) {
  const tabs = TABSETS[R.tabset].filter(([k]) => !RES[k].hideTab || RES[k] === R);
  if (tabs.length < 2) return "";
  return `<div class="tabs">${tabs.map(([k, l]) => `<a href="#${RES[k].route}" class="${RES[k] === R ? "active" : ""}">${esc(t(l))}</a>`).join("")}</div>`;
}
// The list a form goes back to: its own route, or for a resource with no tab of its own (hideTab: its route is
// not a list) the first screen of its tab set (the locations: Warehouses)
export function listRoute(R) {
  const first = R.hideTab && TABSETS[R.tabset] ? RES[TABSETS[R.tabset][0][0]] : null;
  return first ? first.route : R.route;
}
export const tabLabel = (R) => { const tab = TABSETS[R.tabset].find(([k]) => RES[k] === R); return tab ? t(tab[1]) : ""; };
