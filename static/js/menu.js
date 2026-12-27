/* PowerERP: The sidebar menu, the shell around it (collapse, phone drawer) and the static texts of the page. */
import { $, $$, esc, lang, t, toast } from "./core.js";
import { icon } from "./icons.js";
import { renderContextBar } from "./context.js";
import { MENU, activeMenuEntry, currentPath, itemState, lockTarget, planOf, planRoute, topShown, usable } from "./routes.js";
import { isAdmin, isPlatform, noPlan, plansFor, platformShell, readOnlyModules, upgradePlansOf } from "./state.js";
import { reducedMotion } from "./motion.js";
import { isNavCollapsed, setNavCollapsed } from "./theme.js";

// The menu entries and the permission helpers live in routes.js (a leaf module: no import cycle); kept here too
// for the modules and tests that import them from the menu.
export { MENU, canOn, menuItemOf, usable } from "./routes.js";

// A locked entry (no plan of the account opens its module): which public plans would ("Available in plan X")
export function lockedText(mod) {
  const names = plansFor(mod).map((p) => p.name || p.code).filter(Boolean);
  return names.length ? t("plan.availableIn", { plans: names.join(", ") }) : t("plan.notInPlans");
}
// A menu entry the company's plan does not open (decision 0040): "Upgrade needed: Équipe", from the capabilities;
// without them, the 0038 text of its module
export function lockedTextOf(i) {
  const names = upgradePlansOf(i.k).map((p) => p.name || p.code).filter(Boolean);
  return names.length ? t("plan.upgradeNeeded", { plans: names.join(", ") }) : lockedText(planOf(i));
}
// A read-only entry (its plan ended): the badge, with until when it stays readable
export function readOnlyBadge(mod) {
  const until = (readOnlyModules()[mod] || {}).until;
  const tipText = until ? t("plan.readOnlyUntil", { d: until }) : t("plan.readOnlyTip");
  return `<span class="badge warn nav-badge" title="${esc(tipText)}">${esc(t("plan.readOnly"))}</span>`;
}

// ------------------------------------------------------------------ Menu
// The open groups of the sidebar. Nothing is kept between page loads: a page opens with only the group of the screen
// shown. Moving to a screen of another group opens that group and closes the one opened for the previous screen,
// unless the user opened it; a group the user opens or closes stays so until the next page load (or sign-out).
export const openGroups = new Set();
const userOpened = new Set(); // the groups the user opened (by a click), not just the group of the screen shown
let lastActiveGroup = null; // the group of the screen shown at the last drawing
// The group of a menu route (null: a top entry or no entry)
export const groupOf = (route) =>
  (MENU.find((m) => m.items && m.items.some((i) => typeof i === "object" && i.route === route)) || {}).k || null;
// Arriving on a screen of the group `active` (after `prev`): open it; close `prev` unless the user opened it.
export function arriveOnGroup(open, user, prev, active) {
  if (!active || active === prev) return;
  if (prev && !user.has(prev)) open.delete(prev);
  open.add(active);
}
// The user opened or closed a group
export function userToggledGroup(open, user, group, isOpen) {
  if (isOpen) { open.add(group); user.add(group); } else { open.delete(group); user.delete(group); }
}
// Sign-out: the next user starts with every group closed
export function resetNavGroups() {
  openGroups.clear();
  userOpened.clear();
  lastActiveGroup = null;
}

// The tooltip of a top entry: only when the sidebar is collapsed (icons only); expanded, its name is on screen
const tip = (label) => (isNavCollapsed() ? ` title="${label}"` : "");

// A top entry: its icon and its name (hidden but read aloud when the sidebar is collapsed)
function topLink(m, active) {
  const label = esc(t("menu." + m.k));
  return `<a class="nav-link top ${active ? "active" : ""}" href="#${m.route}"${tip(label)}${active ? ' aria-current="page"' : ""}>`
    + `<span class="nav-icon">${icon(m.icon)}</span><span class="nav-text">${label}</span><span class="nav-dot" aria-hidden="true"></span></a>`;
}

// The entries drawn, the "Modules" label only when a module group is drawn under it (a role with no screen, the
// operator's platform shell: no empty heading, UI report A-19); entry(m) -> its HTML ("" when not drawn)
export function withModulesLabel(entries, entry) {
  const html = entries.map((m) => (m.sep ? "" : entry(m)));
  return entries.map((m, n) => {
    if (!m.sep) return html[n];
    const modules = entries.slice(n + 1).some((x, k) => x.items && !x.platform && html[n + 1 + k]);
    return modules ? entry(m) : "";
  }).join("");
}

const menuRoutes = () => MENU.flatMap((m) => (m.route ? [m.route] : (m.items || []).filter((i) => typeof i === "object").map((i) => i.route)));

// The MENU entry of the module a path belongs to (its key, its icon: the tile of the page head and the color of the
// screen, router.js); null: no menu entry, or one this user may not open
export function moduleOfPath(path) {
  const route = activeMenuEntry(path, menuRoutes());
  if (!route) return null;
  const isIt = (i) => typeof i === "object" && i.route === route;
  return MENU.find((m) => (m.route ? isIt(m) : (m.items || []).some((i) => isIt(i) && usable(i)))) || null;
}

// The mark of the active entry slides from the entry marked before (its top) to the one marked now. Only the mark
// (::before) moves: the links are in place, and usable, at once.
function slideMark(nav, from) {
  const link = $(".nav-link.active", nav);
  if (from == null || !link || typeof link.animate !== "function" || reducedMotion()) return;
  const box = link.getBoundingClientRect();
  const dy = from - box.top;
  if (!box.height || Math.abs(dy) < 1) return;
  link.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 240, easing: "cubic-bezier(.2, .8, .2, 1)", pseudoElement: "::before" });
}
const markTop = (nav) => {
  const link = $(".nav-link.active", nav);
  const box = link && link.getBoundingClientRect ? link.getBoundingClientRect() : null;
  return box && box.height ? box.top : null;
};

export function renderSidebar() {
  const path = currentPath();
  const routes = menuRoutes();
  const activeRoute = activeMenuEntry(path, routes);
  const isActive = (route) => route === activeRoute;
  const activeGroup = groupOf(activeRoute);
  const wasOpen = lastActiveGroup ? new Set(openGroups) : null; // null: the first drawing, nothing slides in
  arriveOnGroup(openGroups, userOpened, lastActiveGroup, activeGroup);
  const sameGroup = activeGroup === lastActiveGroup;
  if (activeGroup) lastActiveGroup = activeGroup;
  const entry = (m) => {
    if (m.sep) return `<div class="nav-label">${esc(t("app.modules"))}</div>`;
    if (m.route) return topShown(m) ? topLink(m, isActive(m.route)) : "";
    if (m.platform && !isPlatform()) return "";
    // the operator's platform shell: the Platform group only, no client module group, not even dimmed (A-01)
    if (platformShell() && !m.platform) return "";
    const states = m.items.map(itemState);
    const enabled = states.some((s) => s === "open" || s === "read");
    const locked = states.some((s) => s === "locked");
    // a role sees only what it may open (and what a plan would open); the administrator also sees the modules still
    // to come (disabled), except when the account has no plan at all (only the account area is shown)
    const showAll = isAdmin() && !noPlan();
    if (!enabled && !locked && !showAll) return "";
    let hasActive = false;
    const sub = m.items.map((i, n) => {
      const st = states[n];
      const k = typeof i === "object" ? i.k : i;
      const name = `<span class="nav-text">${esc(t("menu." + k))}</span>`;
      if (st === "open" || st === "read") {
        const on = isActive(i.route);
        hasActive = hasActive || on;
        return `<a class="nav-link ${on ? "active" : ""}" href="#${i.route}"${on ? ' aria-current="page"' : ""}>${name}${st === "read" ? readOnlyBadge(planOf(i)) : ""}<span class="nav-dot" aria-hidden="true"></span></a>`;
      }
      if (st === "locked") {
        const why = lockedTextOf(i);
        return `<a class="nav-link locked" href="#${planRoute(lockTarget(i))}" title="${esc(why)}">${name}<span class="sr-only"> (${esc(why)})</span><span class="lock" aria-hidden="true">${icon("lock", 14)}</span></a>`;
      }
      if (st === "hidden" || !showAll) return "";
      return `<span class="nav-link disabled" aria-disabled="true" title="${esc(t("app.menuUnavailable"))}">${name}<span class="lock">${icon("lock", 14)}</span></span>`;
    }).join("");
    const label = esc(t("menu." + m.k));
    const fresh = wasOpen && openGroups.has(m.k) && !wasOpen.has(m.k); // opened by this navigation
    return `<details class="nav-group mod-${m.k} ${enabled ? "" : "dimmed"} ${fresh ? "opening" : ""}" data-group="${m.k}" ${openGroups.has(m.k) ? "open" : ""}>
      <summary class="${hasActive ? "has-active" : ""}"${tip(label)}><span class="nav-icon">${icon(m.icon)}</span><span class="nav-text">${label}</span><span class="chev">${icon("chevron-right", 14)}</span></summary>
      <div class="nav-sub">${sub}</div></details>`;
  };
  const top = withModulesLabel(MENU.filter((m) => !m.foot), entry);
  const foot = MENU.filter((m) => m.foot).map(entry).join("");
  const nav = $("#sidebar");
  const from = markTop(nav);
  // the keyboard stays on the entry it was on (the menu is drawn again at each navigation)
  const held = document.activeElement && nav.contains && nav.contains(document.activeElement) ? document.activeElement.getAttribute("href") : null;
  nav.innerHTML = `<div class="nav-items">${top}</div><div class="nav-foot">${foot}</div>`;
  const again = held && $$("a.nav-link", nav).find((a) => a.getAttribute("href") === held);
  if (again) again.focus({ preventScroll: true });
  if (sameGroup) slideMark(nav, from); // from another group it would cross the names in between: that group slides in
  $$("details.nav-group", nav).forEach((d) => {
    d.addEventListener("toggle", () => {
      // a <details open> drawn by innerHTML also fires "toggle": only a change from the drawn state is the user's
      if (!d.isConnected || d.open === openGroups.has(d.dataset.group)) return; // (or one of a sidebar drawn over since)
      userToggledGroup(openGroups, userOpened, d.dataset.group, d.open);
    });
    // collapsed (icons only): a group's icon opens the sidebar on that group
    d.querySelector("summary").addEventListener("click", (e) => {
      // its entries slide in when the user opens it (mouse or keyboard), not each time the menu is drawn
      if (!isNavCollapsed() || isPhone()) { d.classList.toggle("opening", !d.open); return; }
      e.preventDefault();
      userToggledGroup(openGroups, userOpened, d.dataset.group, true);
      setCollapsed(false);
    });
  });
  $$(".nav-link.disabled", nav).forEach((el) => el.addEventListener("click", () => toast(t("app.unavailable"))));
  $$("a.nav-link", nav).forEach((el) => el.addEventListener("click", closeNav));
  renderContextBar();
}

// ------------------------------------------------------------------ Shell: collapse on desktop, drawer on a phone
const isPhone = () => typeof matchMedia === "function" && matchMedia("(max-width: 760px)").matches;

// The collapsed sidebar: stored, said to assistive technologies, and drawn again (the tooltips follow it)
function setCollapsed(collapsed) {
  setNavCollapsed(collapsed);
  $("#navCollapse").setAttribute("aria-expanded", String(!collapsed));
  renderSidebar();
}

// The phone drawer: while open, the page behind it can be neither clicked nor reached with the keyboard (inert)
export function openNav() {
  document.body.classList.add("nav-open");
  $("#menuToggle").setAttribute("aria-expanded", "true");
  $("#mainCol").inert = true;
  const close = $("#navClose");
  if (close) setTimeout(() => close.focus(), 0);
}

export function closeNav() {
  if (!document.body.classList.contains("nav-open")) return;
  document.body.classList.remove("nav-open");
  $("#menuToggle").setAttribute("aria-expanded", "false");
  $("#mainCol").inert = false;
  if (isPhone()) $("#menuToggle").focus();
}

// Once, at boot: the buttons of the sidebar and of the top bar
export function bindShell() {
  $("#menuToggle").addEventListener("click", () => (document.body.classList.contains("nav-open") ? closeNav() : openNav()));
  $("#navClose").addEventListener("click", closeNav);
  $("#navBackdrop").addEventListener("click", closeNav);
  $("#navCollapse").setAttribute("aria-expanded", String(!isNavCollapsed()));
  $("#navCollapse").addEventListener("click", () => setCollapsed(!isNavCollapsed()));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeNav(); });
  // wider than a phone again (a tablet turned): no drawer left open over the page
  if (typeof matchMedia === "function") {
    const mq = matchMedia("(max-width: 760px)");
    const onChange = () => { if (!mq.matches) closeNav(); };
    if (mq.addEventListener) mq.addEventListener("change", onChange);
    else if (mq.addListener) mq.addListener(onChange);
  }
}

export function applyStaticI18n() {
  document.documentElement.lang = lang;
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  // icon buttons: their name read aloud and shown on hover
  $$("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.dataset.i18nAria));
    if (el.tagName === "BUTTON") el.title = t(el.dataset.i18nAria);
  });
  $$(".lang-switch button").forEach((b) => {
    b.classList.toggle("active", b.dataset.lang === lang);
    b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
  });
}
