/* PowerERP: The dialog of the CRM screens (lose a lead, convert it, plan / change / complete an activity): a few
   fields over the screen; the action runs from the dialog and an error answer is shown in it, the values kept, so the
   user can correct and send again. Keyboard: the focus starts on the first field and stays inside (Tab), Esc cancels,
   Enter in a field sends; the focus goes back where it was when the dialog closes. */
import { esc, t } from "../core.js";
import { confirmDialog as appConfirm } from "../dialog.js";
import { crmErrorText } from "./crm-common.js";

// fields: [{ id, label, type: text | date | datetime-local | textarea | select | checkbox | file, value, options: [[v, label]],
//   required, help, enabledBy: the id of a checkbox of the dialog (the field is disabled while it is not ticked) }]. submit(values) -> a promise: resolved, the dialog closes and formDialog resolves its value;
//   rejected with an API error, the error is shown (under its field when the answer names one). Cancel: null.
export function formDialog({ title, text = "", fields = [], ok = t("common.save"), danger = false, submit }) {
  return new Promise((done) => {
    const host = document.createElement("div");
    host.className = "crm-dialog";
    const fid = (f) => "crmd_" + f.id;
    const input = (f) => {
      const id = fid(f);
      const req = f.required ? ' aria-required="true"' : "";
      const help = f.help ? `<span class="help" id="${id}_h">${esc(f.help)}</span>` : "";
      const desc = `aria-describedby="${id}_e${f.help ? " " + id + "_h" : ""}"`;
      if (f.type === "checkbox") return `<div class="field span-4"><label class="check"><input type="checkbox" id="${id}" ${f.value ? "checked" : ""} ${desc}> ${esc(f.label)}</label>${help}<span class="err" id="${id}_e"></span></div>`;
      let el;
      if (f.type === "textarea") el = `<textarea id="${id}" rows="3" ${desc}${req}>${esc(f.value || "")}</textarea>`;
      else if (f.type === "file") el = `<input type="file" id="${id}" ${f.accept ? `accept="${esc(f.accept)}"` : ""} ${desc}${req}>`; // values: the File, or null
      else if (f.type === "select") el = `<select id="${id}" ${desc}${req}>${(f.options || []).map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(f.value ?? "") ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      else el = `<input type="${["date", "datetime-local"].includes(f.type) ? f.type : "text"}" id="${id}" value="${esc(f.value || "")}" autocomplete="off" ${desc}${req}>`;
      return `<div class="field span-4"><label for="${id}">${esc(f.label)}${f.required ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>${el}${help}<span class="err" id="${id}_e"></span></div>`;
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
    const before = document.activeElement;
    let busy = false;
    const finish = (v) => {
      document.removeEventListener("keydown", onKey, true);
      host.remove();
      if (before && before.isConnected && before.focus) before.focus();
      done(v);
    };
    const focusables = () => [...form.querySelectorAll("input, select, textarea, button")].filter((e) => !e.disabled);
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); if (!busy) finish(null); return; }
      if (e.key !== "Tab") return;
      const list = focusables();
      if (!list.length) return;
      const first = list[0], last = list[list.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!form.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    // a field that depends on a checkbox (B-18: "Shared with" only when the view is shared)
    fields.filter((f) => f.enabledBy).forEach((f) => {
      const box = host.querySelector("#crmd_" + f.enabledBy), el = host.querySelector("#" + fid(f));
      if (!box || !el) return;
      const sync = () => { el.disabled = !box.checked; };
      sync();
      box.addEventListener("change", sync);
    });
    host.querySelectorAll("[data-crmd-cancel]").forEach((b) => b.addEventListener("click", () => { if (!busy) finish(null); }));
    const clearErrors = () => {
      host.querySelectorAll(".err").forEach((e) => { e.textContent = ""; });
      host.querySelectorAll("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
      host.querySelector("#crmdError").hidden = true;
    };
    const showError = (msg, f) => {
      const el = f ? host.querySelector("#" + fid(f)) : null;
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
      const values = {};
      for (const f of fields) {
        const el = host.querySelector("#" + fid(f));
        values[f.id] = f.type === "checkbox" ? el.checked : f.type === "file" ? (el.files && el.files[0]) || null : el.value.trim();
        if (f.required && (values[f.id] === "" || values[f.id] === null)) { showError(t("err.required"), f); return; }
      }
      if (!submit) { finish(values); return; }
      busy = true;
      const okBtn = host.querySelector("#crmdOk");
      okBtn.disabled = true;
      okBtn.setAttribute("aria-busy", "true");
      try {
        const r = await submit(values);
        busy = false;
        finish(r === undefined ? values : r);
      } catch (err) {
        busy = false;
        okBtn.disabled = false;
        okBtn.removeAttribute("aria-busy");
        showError(crmErrorText(err), fields.find((f) => f.id === err.field || f.api === err.field));
      }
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
