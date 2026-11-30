/* PowerERP: The sidebar menu and the static texts of the page. */
import { $, $$, esc, lang, t, toast } from "./core.js";
import { MENU, activeMenuRoute, currentPath, usable } from "./routes.js";
import { isAdmin } from "./state.js";

// The menu entries and the permission helpers live in routes.js (a leaf module: no import cycle); kept here too
// for the modules and tests that import them from the menu.
export { MENU, canOn, menuItemOf, usable } from "./routes.js";

// ------------------------------------------------------------------ Menu
export const openGroups = new Set(["gl", "ap", "pur", "sales", "inv"]);

export function renderSidebar() {
  const path = currentPath();
  const menuRoute = activeMenuRoute(path);
  const isActive = (route) => (route === "/" ? path === "/" : route === menuRoute || path === route || path.startsWith(route + "/"));
  const html = MENU.map((m) => {
    if (m.sep) return '<div class="nav-sep"></div>';
    if (m.route) {
      return `<a class="nav-link ${isActive(m.route) ? "active" : ""}" href="#${m.route}"><span class="nav-icon">${m.icon}</span>${esc(t("menu." + m.k))}</a>`;
    }
    const enabled = m.items.some(usable);
    // a role sees only what it may open; the administrator also sees the modules still to come (locked)
    if (!enabled && !isAdmin()) return "";
    const sub = m.items.filter((i) => isAdmin() || usable(i)).map((i) => {
      if (usable(i)) {
        return `<a class="nav-link ${isActive(i.route) ? "active" : ""}" href="#${i.route}">${esc(t("menu." + i.k))}</a>`;
      }
      const k = typeof i === "object" ? i.k : i;
      return `<span class="nav-link disabled" aria-disabled="true" title="${esc(t("app.menuUnavailable"))}">${esc(t("menu." + k))}<span class="lock">🔒</span></span>`;
    }).join("");
    return `<details class="nav-group ${enabled ? "" : "dimmed"}" data-group="${m.k}" ${openGroups.has(m.k) ? "open" : ""}>
      <summary><span class="nav-icon">${m.icon}</span>${esc(t("menu." + m.k))}<span class="chev">▶</span></summary>
      <div class="nav-sub">${sub}</div></details>`;
  }).join("");
  const nav = $("#sidebar");
  nav.innerHTML = html;
  $$("details.nav-group", nav).forEach((d) => d.addEventListener("toggle", () => {
    if (d.open) openGroups.add(d.dataset.group); else openGroups.delete(d.dataset.group);
  }));
  $$(".nav-link.disabled", nav).forEach((el) => el.addEventListener("click", () => toast(t("app.unavailable"))));
  $$("a.nav-link", nav).forEach((el) => el.addEventListener("click", () => document.body.classList.remove("nav-open")));
}

export function applyStaticI18n() {
  document.documentElement.lang = lang;
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $$(".lang-switch button").forEach((b) => b.classList.toggle("active", b.dataset.lang === lang));
}
