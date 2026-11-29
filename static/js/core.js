/* PowerERP: Shared building blocks: i18n (t), formatting, the API client, toasts. */

export const API = "api/";  // relative: works at / and behind a prefix such as /erp/
export const I18N = window.ERP_I18N;
export const $ = (sel, root) => (root || document).querySelector(sel);
export const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

// ------------------------------------------------------------------ i18n
export let lang = "en"; // the UI language: read it anywhere, change it with setLang (login.js)
try {
  lang = localStorage.getItem("erp.lang") || ((navigator.language || "").toLowerCase().startsWith("fr") ? "fr" : "en");
} catch (e) { /* storage unavailable */ }
if (!I18N[lang]) lang = "en";

export function t(key, vars) {
  let s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  if (vars) Object.keys(vars).forEach((k) => { s = s.replace("{" + k + "}", vars[k]); });
  return s;
}

// A role's name: the built-in ones are translated, the others show their code.
export const roleName = (code) => (t("role." + code) === "role." + code ? String(code || "") : t("role." + code));

export function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
export const num = (v) => { const n = parseFloat(String(v == null ? "" : v).replace(",", ".")); return isNaN(n) ? 0 : n; };
// Amount/quantity inputs: drop anything that is not a digit, separator or minus ("$", spaces, letters).
export const numOnly = (el) => {
  const v = el.value, c = v.replace(/[^\d.,-]/g, "");
  if (c !== v) {
    const pos = Math.max(0, (el.selectionStart || 0) - (v.length - c.length));
    el.value = c;
    try { el.setSelectionRange(pos, pos); } catch (e) { /* ignore */ }
  }
  return c;
};
export function money(v, cur) {
  try {
    return new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA", { style: "currency", currency: cur || "CAD" }).format(num(v));
  } catch (e) { return num(v).toFixed(2) + " " + (cur || ""); }
}
// Quebec sales taxes, charged when the supplier has the matching registration number.
export const TAX_RATES = { tps: 0.05, tvq: 0.09975 };
export const round2 = (v) => Math.round((v + Number.EPSILON) * 100) / 100;
export const fmtInt = (v) => new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA").format(v || 0);

// ------------------------------------------------------------------ API
export async function api(path, opts) {
  opts = opts || {};
  const res = await fetch(API + path, {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (res.status === 401 && !opts.noAuthRedirect) onUnauthorized();
  if (!res.ok) {
    const err = new Error((data && data.error) || "generic");
    err.code = (data && data.error) || "generic";
    err.field = data && data.field;
    err.status = res.status;
    err.detail = data && data.detail;
    throw err;
  }
  return data;
}

export function toast(msg, kind) {
  const el = document.createElement("div");
  el.className = "toast " + (kind || "");
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

export const yesNo = (v) => `<span class="badge ${v ? "yes" : "no"}">${esc(t(v ? "common.yes" : "common.no"))}</span>`;
export const statusBadge = (v) => `<span class="badge ${esc(v)}">${esc(t("status." + v))}</span>`;
export const sourceBadge = (v) => `<span class="badge ${esc(v)}">${esc(t("source." + v))}</span>`;
export const enc = encodeURIComponent;

export const CURRENCIES = ["CAD", "USD", "EUR"];

export function fmtDateTime(v) {
  if (!v) return "—";
  const d = new Date(v);
  if (isNaN(d)) return v;
  return d.toLocaleString(lang === "fr" ? "fr-CA" : "en-CA", { dateStyle: "short", timeStyle: "short" });
}

// Date filters (<input type="date">): Chrome fires "change" each time the segments form a valid date, so typing
// the year 2026 digit by digit gives 0002, 0020, 0202, 2026, and retyping the month 12 gives 01 then 12.
// dateComplete is true only for a full ISO date whose year is 1000 or later. onDateFilter calls fn(value, how) for
// such a date or when the field is cleared, once the input has had no "change" for `delay` ms (sooner on blur or
// Enter); a value that is not eligible (a year still being typed, a date half typed) just cancels the pending call.
// how.fromTimer is true when the call came from the pause while the user may still be in the field: the screen
// then puts the focus back on the input it re-renders. Nothing is sent once the input has left the page.
export const dateComplete = (v) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(v == null ? "" : v));
  return !!m && Number(m[1]) >= 1000 && Number(m[2]) >= 1 && Number(m[2]) <= 12 && Number(m[3]) >= 1 && Number(m[3]) <= 31;
};
export function onDateFilter(el, fn, delay = 500) {
  let timer = null;
  let pending = ""; // always the last eligible value: the one a pending call sends
  let sent = el.defaultValue || ""; // the value the screen filters on: the one it rendered, then the last one sent
  const send = (v, fromTimer) => {
    if (!el.isConnected) return; // the user left the screen (or it re-rendered): don't render it again
    sent = v;
    fn(v, { fromTimer });
  };
  const flush = (fromTimer) => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
      send(pending, fromTimer);
    } else if (!fromTimer && el.value === "" && sent !== "") {
      // cleared from the keyboard: the first Backspace gives "" with badInput (ignored) and the next ones fire no
      // "change", so leaving the emptied field (or Enter) is what clears the filter
      send("", false);
    }
  };
  el.addEventListener("change", (e) => {
    clearTimeout(timer);
    timer = null;
    const v = e.target.value;
    // an empty value with badInput is a date half typed (some segments blank), not a cleared field
    if (v === "" ? !(e.target.validity && e.target.validity.badInput) : dateComplete(v)) {
      pending = v;
      timer = setTimeout(() => flush(true), delay);
    }
  });
  el.addEventListener("blur", () => flush(false));
  el.addEventListener("keydown", (e) => { if (e.key === "Enter") flush(false); });
}

// A screen's reload: load(), then render() unless load() says its answer is stale (false). focusId is the date input
// a pause-fired filter came from: it gets the focus back after the render only if it had it when the reload started
// and the user did not move elsewhere during the wait (the focus is still on it, or on the page body).
export async function reloadKeepingFocus(focusId, load, render) {
  const el = focusId ? $(focusId) : null;
  const had = !!el && document.activeElement === el;
  if (!(await load())) return false;
  const keep = had && (document.activeElement === el || document.activeElement === document.body);
  render();
  if (keep && $(focusId)) $(focusId).focus();
  return true;
}

// render() rebuilds the screen: the control that had the focus (found by its id) gets it back, unless it is skipId
// (e.g. the date input a filter came from). Used when a screen re-renders without the user asking for it.
export function renderKeepingFocus(render, skipId) {
  const a = document.activeElement;
  const id = a && a !== document.body && a.id && "#" + a.id !== skipId ? a.id : "";
  render();
  const el = id ? document.getElementById(id) : null;
  if (el) el.focus();
}

export function setLangValue(l) { lang = l; }

// what api() does on a 401: login.js sets it to showLogin (a callback, so core.js imports no screen)
export let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) { onUnauthorized = fn; }
