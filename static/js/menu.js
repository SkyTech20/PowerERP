/* PowerERP: The sidebar menu, the shell around it (collapse, phone drawer) and the static texts of the page. */
import { $, $$, esc, lang, t, toast } from "./core.js";
import { icon } from "./icons.js";
import { MENU, activeMenuEntry, currentPath, usable } from "./routes.js";
import { isAdmin } from "./state.js";
import { isNavCollapsed, setNavCollapsed } from "./theme.js";

// The menu entries and the permission helpers live in routes.js (a leaf module: no import cycle); kept here too
// for the modules and tests that import them from the menu.
export { MENU, canOn, menuItemOf, usable } from "./routes.js";

// ------------------------------------------------------------------ Menu
export const openGroups = new Set(["gl", "ap", "pur", "sales", "inv"]);

// The tooltip of a top entry: only when the sidebar is collapsed (icons only); expanded, its name is on screen
const tip = (label) => (isNavCollapsed() ? ` title="${label}"` : "");

// A top entry: its icon and its name (hidden but read aloud when the sidebar is collapsed)
function topLink(m, active) {
  const label = esc(t("menu." + m.k));
  return `<a class="nav-link top ${active ? "active" : ""}" href="#${m.route}"${tip(label)}${active ? ' aria-current="page"' : ""}>`
    + `<span class="nav-icon">${icon(m.icon)}</span><span class="nav-text">${label}</span><span class="nav-dot" aria-hidden="true"></span></a>`;
}

export function renderSidebar() {
  const path = currentPath();
  const routes = MENU.flatMap((m) => (m.route ? [m.route] : (m.items || []).filter((i) => typeof i === "object").map((i) => i.route)));
  const activeRoute = activeMenuEntry(path, routes);
  const isActive = (route) => route === activeRoute;
  const entry = (m) => {
    if (m.sep) return `<div class="nav-label">${esc(t("app.modules"))}</div>`;
    if (m.route) return topLink(m, isActive(m.route));
    const enabled = m.items.some(usable);
    // a role sees only what it may open; the administrator also sees the modules still to come (locked)
    if (!enabled && !isAdmin()) return "";
    let hasActive = false;
    const sub = m.items.filter((i) => isAdmin() || usable(i)).map((i) => {
      if (usable(i)) {
        const on = isActive(i.route);
        hasActive = hasActive || on;
        return `<a class="nav-link ${on ? "active" : ""}" href="#${i.route}"${on ? ' aria-current="page"' : ""}><span class="nav-text">${esc(t("menu." + i.k))}</span><span class="nav-dot" aria-hidden="true"></span></a>`;
      }
      const k = typeof i === "object" ? i.k : i;
      return `<span class="nav-link disabled" aria-disabled="true" title="${esc(t("app.menuUnavailable"))}"><span class="nav-text">${esc(t("menu." + k))}</span><span class="lock">${icon("lock", 14)}</span></span>`;
    }).join("");
    const label = esc(t("menu." + m.k));
    return `<details class="nav-group ${enabled ? "" : "dimmed"}" data-group="${m.k}" ${openGroups.has(m.k) ? "open" : ""}>
      <summary class="${hasActive ? "has-active" : ""}"${tip(label)}><span class="nav-icon">${icon(m.icon)}</span><span class="nav-text">${label}</span><span class="chev">${icon("chevron-right", 14)}</span></summary>
      <div class="nav-sub">${sub}</div></details>`;
  };
  const top = MENU.filter((m) => !m.foot).map(entry).join("");
  const foot = MENU.filter((m) => m.foot).map(entry).join("");
  const nav = $("#sidebar");
  nav.innerHTML = `<div class="nav-items">${top}</div><div class="nav-foot">${foot}</div>`;
  $$("details.nav-group", nav).forEach((d) => {
    d.addEventListener("toggle", () => {
      if (d.open) openGroups.add(d.dataset.group); else openGroups.delete(d.dataset.group);
    });
    // collapsed (icons only): a group's icon opens the sidebar on that group
    d.querySelector("summary").addEventListener("click", (e) => {
      if (!isNavCollapsed() || isPhone()) return;
      e.preventDefault();
      openGroups.add(d.dataset.group);
      setCollapsed(false);
    });
  });
  $$(".nav-link.disabled", nav).forEach((el) => el.addEventListener("click", () => toast(t("app.unavailable"))));
  $$("a.nav-link", nav).forEach((el) => el.addEventListener("click", closeNav));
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
