/* PowerERP: Code / label lists of the select fields (/api/lookups/<kind>), cached per form. */
import { api, enc, esc, lang, t } from "./core.js";
import { lookupCache } from "./state.js";

// ------------------------------------------------------------------ Lookups
// Lookup fields are plain <select>s filled with the whole list (code — label); the list is fetched
// once per open form. A value missing from the list (old data) is kept as its own option.
export function lookupRows(kind, params) {
  const extra = params ? Object.entries(params).map(([k, v]) => "&" + k + "=" + enc(v == null ? "" : v)).join("") : "";
  const key = kind + extra;
  if (!lookupCache[key]) lookupCache[key] = api("lookups/" + kind + "?all=1&lang=" + lang + extra).catch(() => { delete lookupCache[key]; return []; });
  return lookupCache[key];
}
// A row the server marks with a refusal (the error code a save would give, e.g. a location that cannot receive the
// product: lookup locations with ?product=) shows it after its label, in short (lk.refusal.<code>, else the save's
// message): still listed, the save decides. The full message is shown under the field (the form's warnings).
export function refusalText(code) {
  const k = "lk.refusal." + code;
  return t(k) !== k ? t(k) : t("err." + code);
}
export function rowLabel(r) {
  const warn = r.refusal ? "⚠ " + refusalText(r.refusal) + (r.detail ? " (" + r.detail + ")" : "") : "";
  return [r.label || "", warn].filter(Boolean).join(" · ");
}
export function lookupOptions(rows, value) {
  const v = value == null ? "" : String(value);
  const known = !v || rows.some((r) => r.code === v);
  return `<option value=""></option>${known ? "" : `<option value="${esc(v)}" selected>${esc(v)}</option>`}`
    + rows.map((r) => { const l = rowLabel(r); return `<option value="${esc(r.code)}" ${r.code === v ? "selected" : ""}>${esc(r.code)}${l ? " — " + esc(l) : ""}</option>`; }).join("");
}
// A text input with a <datalist> of a lookup (a field with free: a code may be typed that is not in the list).
// onPick(code, label, row) when the text typed is a code of the list, ignoring case (the codes are compared so by the
// server); onPick(text, "", null) when it is not (a new code typed past one of the list: what that one filled is
// taken back). Returns a refresh function, like bindLookup.
export function bindDatalist(input, list, kind, onPick, params) {
  let rows = [];
  let lastKey = null;
  let seq = 0;
  const fill = async () => {
    const p = params ? params() : null;
    const key = JSON.stringify(p);
    if (key === lastKey) return;
    lastKey = key;
    const n = ++seq;
    const r = await lookupRows(kind, p);
    if (n !== seq || !list.isConnected) return;
    rows = r;
    list.innerHTML = rows.map((x) => `<option value="${esc(x.code)}">${esc(rowLabel(x))}</option>`).join("");
  };
  fill();
  input.addEventListener("input", () => {
    const typed = input.value.trim().toUpperCase();
    const r = typed ? rows.find((x) => String(x.code).toUpperCase() === typed) : null;
    if (!onPick) return;
    if (r) onPick(r.code, r.label || "", r);
    else onPick(input.value, "", null);
  });
  return fill;
}
// Fills the select and calls onPick(code, label, row) on change (row: the whole row of the lookup, undefined when
// cleared). Returns a refresh function that reloads the list when the params (e.g. the warehouse of a location) have
// changed.
export function bindLookup(sel, kind, onPick, params) {
  let rows = [];
  let lastKey = null;
  let seq = 0; // the latest list asked: an older one that comes back later (other params) is not shown
  const fill = async () => {
    const p = params ? params() : null;
    const key = JSON.stringify(p);
    if (key === lastKey) return;
    lastKey = key;
    const n = ++seq;
    const r = await lookupRows(kind, p);
    if (n !== seq || !sel.isConnected) return;
    rows = r;
    const v = sel.value;
    sel.innerHTML = lookupOptions(rows, v);
    sel.value = v;
  };
  fill();
  sel.addEventListener("change", () => {
    const r = rows.find((x) => x.code === sel.value);
    if (onPick) onPick(sel.value, r ? r.label : "", r);
  });
  return fill;
}
