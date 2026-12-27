/* PowerERP: The "..." menu of a CRM row (decision 0046 §D4): a menu button after the WAI-ARIA pattern. The list is drawn
   at the end of the page, at a fixed place next to its button, so the scroll box of a table never cuts it.
   Keyboard: Enter, Space or down arrow opens it on the first action, up arrow on the last one; the arrows go round,
   Home / End, the first letter of an action, Escape closes and gives the focus back, Tab closes and goes on.
   A click elsewhere or leaving the screen closes it; it follows its button when something scrolls (the focus itself may
   scroll a table) and closes when the button is out of sight. A screen drawn again under it gives it the button drawn in
   place of its own, or closes it when the row has gone; a dialog that opens closes it. */
import { esc, t } from "../core.js";
import { icon } from "../icons.js";
import { onDialog, onLeave } from "../state.js";

// The button: id is what the menu is about (data-more), name its accessible name
export const moreButton = (id, name, attrs = "") => `<button type="button" class="btn small crm-more" data-more="${esc(id)}" aria-haspopup="menu" aria-expanded="false" aria-label="${esc(name)}" title="${esc(t("crm.menu.more"))}" ${attrs}>${icon("more", 16)}</button>`;

let current = null; // the menu that is open: { close(back), opener(), follow() }
export const closeRowMenu = (back = false) => { if (current) current.close(back); };
onDialog(() => closeRowMenu(true)); // the dialog gives the focus back to the button

// Where the list goes: under the button, its right edge on the button's; above when there is no room under; always in
// the window
export function menuPlace(button, menu, win, gap = 4, edge = 8) {
  const below = button.bottom + gap;
  const top = below + menu.height + edge <= win.height ? below : button.top - gap - menu.height;
  const left = Math.min(button.right - menu.width, win.width - menu.width - edge);
  return { top: Math.max(edge, Math.min(top, win.height - menu.height - edge)), left: Math.max(edge, left) };
}

// The button has scrolled out of the window: nothing holds the list any more
export const outOfSight = (r, win) => r.bottom < 0 || r.top > win.height || r.right < 0 || r.left > win.width;

// items: [{ label, icon, danger, attrs, run() }]. to: "first" | "last", the action that has the focus.
export function openRowMenu(from, items, to = "first") {
  closeRowMenu();
  if (!items.length) return;
  let button = from;
  const key = `[data-more="${CSS.escape(button.dataset.more)}"]`;
  const scope = button.closest("[id]");
  const host = document.createElement("div");
  host.className = "crm-menu";
  host.id = "crmRowMenu";
  host.setAttribute("role", "menu");
  host.setAttribute("aria-label", button.getAttribute("aria-label") || "");
  host.innerHTML = items.map((it) => `<button type="button" role="menuitem" tabindex="-1" class="${it.danger ? "danger" : ""}" ${it.attrs || ""}>${it.icon ? icon(it.icon, 16) : ""}<span>${esc(it.label)}</span></button>`).join("");
  document.body.appendChild(host);
  const mark = () => { button.setAttribute("aria-expanded", "true"); button.setAttribute("aria-controls", host.id); };
  mark();
  const place = (at) => {
    const p = menuPlace(at.getBoundingClientRect(), { width: host.offsetWidth || 0, height: host.offsetHeight || 0 }, { width: window.innerWidth || 0, height: window.innerHeight || 0 });
    host.style.top = p.top + "px";
    host.style.left = p.left + "px";
  };
  place(button);
  const rows = [...host.querySelectorAll('[role="menuitem"]')];
  // the button, or the one drawn in its place since (the same block first: an activity may be in two lists)
  const opener = () => {
    if (button.isConnected) return button;
    const box = scope && scope.id ? document.getElementById(scope.id) : null;
    return (box && (box.matches(key) ? box : box.querySelector(key))) || document.querySelector(key);
  };
  // the screen was drawn again: its new button, or no more menu
  const follow = () => {
    const b = opener();
    if (!b) { close(false); return; }
    button = b;
    mark();
    place(b);
  };
  const close = (back) => {
    if (!current || current.close !== close) return;
    current = null;
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("pointerdown", onOutside, true);
    window.removeEventListener("scroll", onMove, true);
    window.removeEventListener("resize", onMove);
    host.remove();
    const b = opener();
    if (!b) return;
    b.setAttribute("aria-expanded", "false");
    b.removeAttribute("aria-controls");
    if (back) b.focus();
  };
  const onOutside = (e) => {
    if (host.contains(e.target)) return;
    const b = opener();
    if (b && b.contains(e.target)) return; // its own click closes the menu (bindMore)
    close(false);
  };
  const onMove = () => {
    const b = opener();
    if (!b || outOfSight(b.getBoundingClientRect(), { width: window.innerWidth || 0, height: window.innerHeight || 0 })) close(false);
    else place(b);
  };
  const onKey = (e) => {
    const at = rows.indexOf(document.activeElement), n = rows.length;
    const go = (i) => { e.preventDefault(); e.stopPropagation(); rows[(i + n) % n].focus(); };
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
    else if (e.key === "Tab") close(true); // the browser then goes on from the button
    else if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at < 0 ? n - 1 : at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(n - 1);
    else if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const hit = [...rows.slice(at + 1), ...rows.slice(0, at + 1)].find((r) => r.textContent.trim().toLowerCase().startsWith(e.key.toLowerCase()));
      if (hit) { e.preventDefault(); hit.focus(); }
    }
  };
  // the action starts with the focus back on the button: a dialog it opens gives it back there
  rows.forEach((r, i) => r.addEventListener("click", () => { close(true); return items[i].run(); }));
  document.addEventListener("keydown", onKey, true);
  document.addEventListener("pointerdown", onOutside, true);
  window.addEventListener("scroll", onMove, true);
  window.addEventListener("resize", onMove);
  onLeave(() => close(false));
  current = { close, opener, follow };
  rows[to === "last" ? rows.length - 1 : 0].focus({ preventScroll: true });
}

// Binds the "..." buttons under root, each time they are drawn; itemsOf(id) gives the actions when one is opened
export function bindMore(root, itemsOf) {
  root.querySelectorAll("[data-more]").forEach((b) => {
    b.addEventListener("click", () => {
      if (current && current.opener() === b) { closeRowMenu(true); return; }
      openRowMenu(b, itemsOf(b.dataset.more));
    });
    b.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      openRowMenu(b, itemsOf(b.dataset.more), e.key === "ArrowUp" ? "last" : "first");
    });
  });
  if (current) current.follow();
}
