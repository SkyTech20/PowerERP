/* PowerERP: The dialog of the CRM screens (lose a lead, convert it, plan / change / complete an activity): a few
   fields over the screen; the action runs from the dialog and an error answer is shown in it, the values kept, so the
   user can correct and send again. Keyboard: the focus starts on the first field and stays inside (Tab), Esc cancels,
   Enter in a field sends; the focus goes back where it was when the dialog closes. Leaving the screen closes it.
   And guardLeave(): a screen with typed values that are not saved asks before it is left (decision 0045 §C10). */
import { esc, t } from "../core.js";
import { confirmDialog as appConfirm } from "../dialog.js";
import { guardLeave as appGuard } from "../leave.js";
import { dialogOpens, onLeave } from "../state.js";
import { crmErrorText, dialogOpen, focusSelector } from "./crm-common.js";

// fields: [{ id, label, type: text | date | datetime-local | textarea | select | checkbox | file, value, options: [[v, label]],
//   required, help, enabledBy: the id of a checkbox of the dialog (the field is disabled while it is not ticked),
//   when(values): the field is there only while it says so (else hidden, and its value is null),
//   api: the field names of the server's errors shown under this one (its id is always one) }].
// submit(values, { isOpen(), sending() }) -> a promise: resolved, the dialog closes and formDialog resolves its value; rejected with an API
//   error, the error is shown (under its field when the answer names one that is there). Cancel: null.
// waits: submit may wait before it sends anything; the dialog can be cancelled until it calls sending().
// back: the selector that gets the focus when the control that opened the dialog is gone.
// setup(ctl): once drawn; ctl = { values(), set(id, value, label), note(id, html) (a message under a field, read by a
//   screen reader), onChange(fn), isOpen() }.
export function formDialog({ title, text = "", fields = [], ok = t("common.save"), danger = false, submit, setup, waits = false, back = "" }) {
  return new Promise((done) => {
    dialogOpens();
    const host = document.createElement("div");
    host.className = "crm-dialog";
    const fid = (f) => "crmd_" + f.id;
    const input = (f) => {
      const id = fid(f);
      const req = f.required ? ' aria-required="true"' : "";
      const help = f.help ? `<span class="help" id="${id}_h">${esc(f.help)}</span>` : "";
      const desc = `aria-describedby="${id}_e${f.help ? " " + id + "_h" : ""}"`;
      const wrap = `<div class="field span-4" id="${id}_w">`;
      if (f.type === "checkbox") return `${wrap}<label class="check"><input type="checkbox" id="${id}" ${f.value ? "checked" : ""} ${desc}> ${esc(f.label)}</label>${help}<span class="err" id="${id}_e"></span></div>`;
      let el;
      if (f.type === "textarea") el = `<textarea id="${id}" rows="3" ${desc}${req}>${esc(f.value || "")}</textarea>`;
      else if (f.type === "file") el = `<input type="file" id="${id}" ${f.accept ? `accept="${esc(f.accept)}"` : ""} ${desc}${req}>`; // values: the File, or null
      else if (f.type === "select") el = `<select id="${id}" ${desc}${req}>${(f.options || []).map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(f.value ?? "") ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      else el = `<input type="${["date", "datetime-local"].includes(f.type) ? f.type : "text"}" id="${id}" value="${esc(f.value || "")}" autocomplete="off" ${desc}${req}>`;
      return `${wrap}<label for="${id}">${esc(f.label)}${f.required ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>${el}${help}<span class="err" id="${id}_e"></span><div class="crm-dialog-note" id="${id}_n" aria-live="polite"></div></div>`;
    };
    host.innerHTML = `<div class="modal-shade" data-crmd-cancel></div>
      <form class="modal crm-modal" role="dialog" aria-modal="true" aria-labelledby="crmdTitle" novalidate>
        <div class="card-head"><h2 id="crmdTitle">${esc(title)}</h2></div>
        <div class="card-body">${text ? `<p class="help">${esc(text)}</p>` : ""}<div class="form-grid">${fields.map(input).join("")}</div>
          <div class="alert error" id="crmdError" role="alert" hidden></div></div>
        <div class="card-actions"><span class="card-actions-gap"></span><button type="button" class="btn" data-crmd-cancel>${esc(t("common.cancel"))}</button>
          <button type="submit" class="btn ${danger ? "danger" : "primary"}" id="crmdOk">${esc(ok)}</button></div></form>`;
    document.body.appendChild(host);
    const form = host.querySelector("form");
    const before = document.activeElement, beforeKey = focusSelector(before);
    let busy = false, closed = false;
    let locked = false; // something was sent: no more Cancel
    const cancel = () => { if (!locked) finish(null); };
    onLeave(() => finish(null)); // the screen is left (Back, a link, the session ended): nothing runs on another screen
    const finish = (v) => {
      if (closed) return;
      closed = true;
      document.removeEventListener("keydown", onKey, true);
      host.remove();
      if (!dialogOpen()) {
        const to = before && before.isConnected ? before : [beforeKey, back].map((s) => s && document.querySelector(s)).find((x) => x && !x.disabled);
        if (to && to.focus) to.focus();
      }
      done(v);
    };
    const focusables = () => [...form.querySelectorAll("input, select, textarea, button")].filter((e) => !e.disabled);
    const onKey = (e) => {
      // a question opened over this dialog (leave without saving?) has the keyboard: only the one on top answers
      const top = [...document.querySelectorAll(".crm-dialog, .app-dialog-host")].pop();
      if (top && top !== host) return;
      if (e.key === "Escape") { e.preventDefault(); cancel(); return; }
      if (e.key !== "Tab") return;
      const list = focusables();
      if (!list.length) return;
      const first = list[0], last = list[list.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!form.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    const elOf = (f) => host.querySelector("#" + fid(f));
    const read = (f) => {
      const el = elOf(f);
      if (f.type === "checkbox") return el.checked;
      return f.type === "file" ? (el.files && el.files[0]) || null : el.value.trim();
    };
    const values = () => {
      const all = Object.fromEntries(fields.map((f) => [f.id, read(f)]));
      return Object.fromEntries(fields.map((f) => [f.id, f.when && !f.when(all) ? null : all[f.id]]));
    };
    const shown = (f) => !f.when || f.when(Object.fromEntries(fields.map((x) => [x.id, read(x)])));
    // the fields that depend on another one's value: hidden and out of the Tab order while they do not apply
    const showFields = () => fields.filter((f) => f.when).forEach((f) => {
      const on = shown(f);
      host.querySelector("#" + fid(f) + "_w").hidden = !on;
      elOf(f).disabled = !on;
    });
    showFields();
    const changed = [];
    if (fields.some((f) => f.when) || setup) form.addEventListener("change", () => { showFields(); changed.forEach((fn) => fn(values())); });
    // a field that depends on a checkbox (B-18: "Shared with" only when the view is shared)
    fields.filter((f) => f.enabledBy).forEach((f) => {
      const box = host.querySelector("#crmd_" + f.enabledBy), el = host.querySelector("#" + fid(f));
      if (!box || !el) return;
      const sync = () => { el.disabled = !box.checked; };
      sync();
      box.addEventListener("change", sync);
    });
    host.querySelectorAll("[data-crmd-cancel]").forEach((b) => b.addEventListener("click", cancel));
    const clearErrors = () => {
      host.querySelectorAll(".err").forEach((e) => { e.textContent = ""; });
      host.querySelectorAll("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
      host.querySelector("#crmdError").hidden = true;
    };
    const showError = (msg, f) => {
      const el = f && shown(f) ? elOf(f) : null;
      if (el) {
        host.querySelector("#" + fid(f) + "_e").textContent = msg;
        el.setAttribute("aria-invalid", "true");
        el.focus();
      } else {
        const box = host.querySelector("#crmdError");
        box.textContent = msg;
        box.hidden = false;
      }
    };
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (busy) return;
      clearErrors();
      const out = values();
      const missing = fields.find((f) => f.required && shown(f) && (out[f.id] === "" || out[f.id] === null));
      if (missing) { showError(t("err.required"), missing); return; }
      if (!submit) { finish(out); return; }
      busy = true;
      locked = !waits;
      const okBtn = host.querySelector("#crmdOk");
      okBtn.disabled = true;
      okBtn.setAttribute("aria-busy", "true");
      try {
        const r = await submit(out, { isOpen: () => !closed, sending: () => { locked = true; } });
        busy = locked = false;
        finish(r === undefined ? out : r);
      } catch (err) {
        busy = locked = false;
        if (closed) return;
        okBtn.disabled = false;
        okBtn.removeAttribute("aria-busy");
        showError(crmErrorText(err), err.field ? fields.find((f) => (f.id === err.field || [].concat(f.api || []).includes(err.field)) && shown(f)) : null);
      }
    });
    if (setup) setup({
      values,
      isOpen: () => !closed,
      onChange: (fn) => changed.push(fn),
      note: (id, html) => { host.querySelector(`#crmd_${id}_n`).innerHTML = html; },
      // a value that is not among the options of a select is added to them
      set: (id, value, label) => {
        const el = host.querySelector("#crmd_" + id);
        if (el.options && ![...el.options].some((o) => o.value === value)) el.add(new Option(label || value, value));
        el.value = value;
        showFields();
        changed.forEach((fn) => fn(values()));
      },
    });
    const first = host.querySelector("input, select, textarea") || host.querySelector("button[type=submit]");
    if (first) first.focus();
  });
}

// A question in the app's dialog instead of the browser's confirm() (B-14): resolves true (OK) or false (Cancel, Esc).
// The one confirmation dialog of the app (../dialog.js), with the CRM's OK text when none is given.
export async function confirmDialog({ title, text = "", ok = t("crm.confirm.ok"), danger = false }) {
  return !!(await appConfirm({ title, text, ok, danger }));
}

// ------------------------------------------------------------------ leaving a form that is not saved
// The guard is the app's (../leave.js); the CRM asks with its own words
export const askLeave = () => confirmDialog({ title: t("crm.leave.title"), text: t("crm.leave.text"), ok: t("crm.leave.ok"), danger: true });
export const guardLeave = (opts) => appGuard({ ask: askLeave, ...opts });
