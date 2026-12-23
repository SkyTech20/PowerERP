/* PowerERP: What the operator screens of the Platform menu share (decision 0038 §7, PLATFORM_ENDPOINTS): the error
   text of an answer, the rows of a list, and a small dialog that asks a few values (a reason, a date) before an
   action. */
import { $, esc, t } from "../core.js";

export const tOr = (k, d) => (t(k) !== k ? t(k) : d);
// The message of an error answer {error, field, detail}: its text, the field and the detail in brackets
export function errorText(err) {
  const base = tOr("err." + err.code, t("err.generic"));
  const field = err.field ? tOr("pf.field." + err.field, err.field) : "";
  const extra = [field, err.detail].filter((x) => x != null && x !== "").join(": ");
  return extra ? `${base} (${extra})` : base;
}
// The rows of a list answer: a page { items } or a plain list
export const rowsOf = (r) => (Array.isArray(r) ? r : (r && r.items) || []);
// The operator's to-do while the sign-up is closed (a fresh online service): the terms and the privacy policy have no
// version in effect yet. policies: GET /api/platform/policies. "" once both are in effect. The policies are never
// published for the operator: publishing is a legal act it does (Platform > Policies).
export const unpublishedPolicies = (policies) => rowsOf(policies).filter((p) => !p.current).map((p) => p.policy);
export function signupTodoHtml(policies, link = true) {
  const missing = unpublishedPolicies(policies);
  if (!missing.length) return "";
  const names = missing.map((p) => t("legal." + p).toLowerCase()).join(", ");
  return `<div class="alert warn" id="pfSignupTodo" role="status"><b>${esc(t("pf.todo.title"))}</b> ${esc(t("pf.todo.publish", { list: names }))}`
    + (link ? ` <a href="#/platform/policies">${esc(t("pf.todo.open"))}</a>` : "") + "</div>";
}

// A name in the user's language, French first when the other one is empty
export const localName = (fr, en, lang) => (lang === "fr" ? fr || en : en || fr) || "";

// A dialog over the screen: fields [{ id, label, type: text | date | textarea | checkbox | select, value, options:
// [[value, label]], required }]. Resolves the values typed ({ id: value }), or null when cancelled (Esc, Cancel,
// a click outside). The confirm button is red with danger.
export function askDialog({ title, text = "", fields = [], ok = t("common.save"), danger = false }) {
  return new Promise((done) => {
    const host = document.createElement("div");
    host.className = "pf-dialog";
    const input = (f) => {
      const id = "pfd_" + f.id;
      if (f.type === "checkbox") return `<label class="check"><input type="checkbox" id="${id}" ${f.value ? "checked" : ""}> ${esc(f.label)}</label>`;
      let el;
      if (f.type === "textarea") el = `<textarea id="${id}" rows="3">${esc(f.value || "")}</textarea>`;
      else if (f.type === "select") el = `<select id="${id}">${(f.options || []).map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(f.value ?? "") ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      else el = `<input type="${f.type === "date" ? "date" : "text"}" id="${id}" value="${esc(f.value || "")}" autocomplete="off">`;
      return `<div class="field span-4"><label for="${id}">${esc(f.label)}${f.required ? " *" : ""}</label>${el}</div>`;
    };
    host.innerHTML = `<div class="modal-shade" data-pfd-cancel></div>
      <form class="modal pf-modal" role="dialog" aria-modal="true" aria-labelledby="pfdTitle" novalidate>
        <div class="card-head"><h2 id="pfdTitle">${esc(title)}</h2></div>
        <div class="card-body">${text ? `<p class="help">${esc(text)}</p>` : ""}<div class="form-grid">${fields.map(input).join("")}</div>
          <div class="alert error" id="pfdError" hidden></div></div>
        <div class="form-bar"><span class="form-bar-gap"></span><button type="button" class="btn" data-pfd-cancel>${esc(t("common.cancel"))}</button>
          <button type="submit" class="btn ${danger ? "danger" : "primary"}">${esc(ok)}</button></div></form>`;
    document.body.appendChild(host);
    const before = document.activeElement;
    const finish = (v) => {
      document.removeEventListener("keydown", onKey);
      host.remove();
      if (before && before.focus) before.focus();
      done(v);
    };
    const onKey = (e) => { if (e.key === "Escape") finish(null); };
    document.addEventListener("keydown", onKey);
    host.querySelectorAll("[data-pfd-cancel]").forEach((b) => b.addEventListener("click", () => finish(null)));
    host.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      const values = {};
      for (const f of fields) {
        const el = host.querySelector("#pfd_" + f.id);
        values[f.id] = f.type === "checkbox" ? el.checked : el.value.trim();
        if (f.required && values[f.id] === "") {
          const err = $("#pfdError", host);
          err.textContent = t("err.form");
          err.hidden = false;
          el.focus();
          return;
        }
      }
      finish(values);
    });
    const first = host.querySelector("input, select, textarea") || host.querySelector("button[type=submit]");
    if (first) first.focus();
  });
}
