/* PowerERP: The light or dark theme and the collapsed sidebar (docs/decisions/0032). A leaf module: it imports
   nothing. The inline script at the top of index.html sets both before the page paints; this module keeps them up to
   date: the theme follows the system until the user picks one with the sun/moon button (localStorage
   "powererp.theme"), the collapsed sidebar is remembered in "powererp.nav". */

const THEME_KEY = "powererp.theme";
const NAV_KEY = "powererp.nav";
// <meta name="theme-color">, the browser's bar: the top bar's color on a phone (--surface); index.html's head script
// sets the same two before the page paints
export const THEME_COLOR = { light: "#FFFFFF", dark: "#11161C" };

const stored = (key) => { try { return localStorage.getItem(key); } catch (e) { return null; } };
const store = (key, value) => { try { localStorage.setItem(key, value); } catch (e) { /* private mode: not kept */ } };
const systemDark = () => typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches;

// "light" or "dark": the user's choice, else the system's
export function preferredTheme(choice = stored(THEME_KEY), dark = systemDark()) {
  if (choice === "light" || choice === "dark") return choice;
  return dark ? "dark" : "light";
}

export function currentTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", THEME_COLOR[theme === "dark" ? "dark" : "light"]);
  document.querySelectorAll(".theme-btn").forEach((b) => b.setAttribute("aria-pressed", String(theme === "dark")));
}

export function toggleTheme() {
  const next = currentTheme() === "dark" ? "light" : "dark";
  store(THEME_KEY, next);
  applyTheme(next);
}

export function isNavCollapsed() {
  return document.documentElement.classList.contains("nav-collapsed");
}

export function setNavCollapsed(collapsed) {
  document.documentElement.classList.toggle("nav-collapsed", collapsed);
  store(NAV_KEY, collapsed ? "collapsed" : "expanded");
}

// Once, at boot: the buttons, and the system theme followed while the user has not picked one
export function bindTheme() {
  applyTheme(preferredTheme());
  document.querySelectorAll(".theme-btn").forEach((b) => b.addEventListener("click", toggleTheme));
  if (typeof matchMedia !== "function") return;
  const mq = matchMedia("(prefers-color-scheme: dark)");
  const follow = () => { if (!stored(THEME_KEY)) applyTheme(mq.matches ? "dark" : "light"); };
  if (mq.addEventListener) mq.addEventListener("change", follow);
  else if (mq.addListener) mq.addListener(follow);
}
