/* PowerERP: the app's own confirmation dialog, in place of the browser's window.confirm() (unstyled, titled in the
   browser's language, dismissed by some browsers without asking; UI reports A-14 and B-14). A box over the page in the
   theme's colours, its buttons in a .card-actions bar inside its edges. The focus starts on the field, else on Cancel
   for a dangerous action (on the action otherwise), and stays inside the box (Tab); Esc or a click on the shade
   cancels; the focus goes back where it was when the box closes.
     confirmDialog({ title, text, html, ok, cancel, danger, field }) -> Promise<true | false | string>
   html: more of the body, already escaped (e.g. a table); cancel: the text of the button that does nothing ("Stay").
   field: { label, value, check(v) -> error text | "" } asks a typed value first (e.g. the account's name before
   closing it): the dialog resolves that value, trimmed, once check() passes; the error is shown under the field.
   Leaving the screen while it is open (browser Back, a link: hashchange; the session ended: onLeave) closes it as cancelled (false): this box
   does not block the page as the browser's own box did, and an action must never run on a screen the user has left. */
import { esc, t } from "./core.js";
import { dialogOpens, onLeave } from "./state.js";

let seq = 0;

// The HTML of the dialog (exported for the tests)
export function dialogHtml({ id, title, text = "", html = "", ok, cancel, danger = false, field = null }) {
  const input = field
    ? `<div class="field" id="${id}_f"><label for="${id}_v">${esc(field.label)}</label>
        <input type="text" id="${id}_v" value="${esc(field.value || "")}" autocomplete="off" aria-describedby="${id}_err">
        <div class="err" id="${id}_err" role="alert" hidden></div></div>`
    : "";
  const body = text || html || input ? `<div class="card-body">${text ? `<p id="${id}_d">${esc(text)}</p>` : ""}${html}${input}</div>` : "";
  return `<div class="modal-shade" data-dlg-cancel></div>
    <form class="modal app-dialog" role="${danger ? "alertdialog" : "dialog"}" aria-modal="true" aria-labelledby="${id}_t"${text ? ` aria-describedby="${id}_d"` : ""} novalidate>
      <div class="card-head"><h2 id="${id}_t">${esc(title)}</h2></div>
      ${body}
      <div class="card-actions"><span class="card-actions-gap"></span>
        <button type="button" id="${id}_cancel" class="btn" data-dlg-cancel>${esc(cancel || t("common.cancel"))}</button>
        <button type="submit" id="${id}_ok" class="btn ${danger ? "danger" : "primary"}" data-dlg-ok>${esc(ok || t("common.confirm"))}</button></div></form>`;
}

export function confirmDialog(opts) {
  return new Promise((done) => {
    dialogOpens();
    const id = "dlg" + ++seq;
    const host = document.createElement("div");
    host.className = "app-dialog-host";
    host.innerHTML = dialogHtml({ ...opts, id });
    document.body.appendChild(host);
    const before = document.activeElement;
    const input = opts.field ? host.querySelector(`#${id}_v`) : null;
    const focusable = () => [...host.querySelectorAll("input, button")];
    let closed = false;
    const win = typeof window !== "undefined" ? window : null;
    const finish = (v) => {
      if (closed) return;
      closed = true;
      document.removeEventListener("keydown", onKey, true);
      if (win && win.removeEventListener) win.removeEventListener("hashchange", onNav);
      host.remove();
      if (before && before.isConnected && before.focus) before.focus();
      done(v);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); finish(false); return; }
      if (e.key !== "Tab") return;
      const all = focusable();
      const i = all.indexOf(document.activeElement);
      e.preventDefault();
      all[(i + (e.shiftKey ? all.length - 1 : 1)) % all.length].focus();
    };
    const onNav = () => finish(false);
    document.addEventListener("keydown", onKey, true);
    if (win && win.addEventListener) win.addEventListener("hashchange", onNav);
    onLeave(onNav);
    host.querySelectorAll("[data-dlg-cancel]").forEach((b) => b.addEventListener("click", () => finish(false)));
    host.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      if (!input) { finish(true); return; }
      const v = input.value.trim();
      const bad = opts.field && opts.field.check ? opts.field.check(v) : "";
      if (bad) {
        const err = host.querySelector(`#${id}_err`);
        err.textContent = bad;
        err.hidden = false;
        host.querySelector(`#${id}_f`).classList.add("invalid");
        input.setAttribute("aria-invalid", "true");
        input.focus();
        return;
      }
      finish(v);
    });
    const first = input || host.querySelector(opts.danger ? `#${id}_cancel` : `#${id}_ok`);
    if (first && first.focus) first.focus();
  });
}
