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

// {name} is replaced by vars.name, every time it appears; the value is inserted as is (a function replacer: "$&"
// or "$1" in a value is not a replacement pattern). A {name} with no value is left as it is.
// Singular and plural of the texts that hold a count (UI report A-16: no more "1 records" or "day(s)"). A text whose
// count is {n} may have a singular form under the same key + ".one" ("common.records.one": "{n} record"); the key
// itself is the plural. English: 1 is singular; French: 0 and 1 are singular ("0 enregistrement", "1 jour").
// The count of the vars as a number: {n: 3}, {n: "1"}, {n: "1 234"} (fmtInt) -> 1234; null when there is none
export function countOf(vars) {
  if (!vars || !Object.prototype.hasOwnProperty.call(vars, "n")) return null;
  const raw = vars.n;
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
  const s = String(raw == null ? "" : raw).replace(/[\s\u00a0\u202f,]/g, "");
  return /^-?\d+(\.\d+)?$/.test(s) ? Number(s) : null;
}

// Is the count singular in the language?
export const isSingular = (n, lang) => (lang === "fr" ? Math.abs(n) < 2 : Math.abs(n) === 1);

// The key to read for these vars: key + ".one" when the count is singular and the language has that text, else the
// key itself (never the English singular in a French sentence). dict: window.ERP_I18N ({ en: {...}, fr: {...} }).
export function pluralKey(dict, lang, key, vars) {
  const n = countOf(vars);
  if (n == null || !isSingular(n, lang)) return key;
  const one = key + ".one";
  return dict && dict[lang] && Object.prototype.hasOwnProperty.call(dict[lang], one) ? one : key;
}

// A count {n} of 1 (EN) or of 0 and 1 (FR) reads the singular text "<key>.one" when there is one (pluralKey).
export function t(key, vars) {
  key = pluralKey(I18N, lang, key, vars);
  const s = (I18N[lang] && I18N[lang][key]) || (I18N.en && I18N.en[key]) || key;
  if (!vars) return s;
  return s.replace(/\{(\w+)\}/g, (m, k) => (Object.prototype.hasOwnProperty.call(vars, k) ? String(vars[k]) : m));
}

// A role's name: the built-in ones are translated, the others show their code.
export const roleName = (code) => (t("role." + code) === "role." + code ? String(code || "") : t("role." + code));

export function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// Typed numbers are read as the server reads them (decimal_text in powererp/core/values.py, decision 0004):
// 1. every character other than the digits, "," "." and "-" is dropped ("$12.50", "12,50 $", "1 234.5");
// 2. negative when it starts with "-" (any other "-" is dropped);
// 3. both "," and ".": the last one is the decimal separator, the other groups thousands ("1.234,56", "1,234.56");
// 4. only ",": one comma is the decimal separator ("1,5" -> 1.5), several group thousands ("1,234,567");
//    so "1,234" is 1.234, as on the server;
// 5. several "." and no ",": the last one is the decimal separator;
// 6. no digit left: `def`.
export function decimalText(v, def = "0") {
  let s = (v == null ? "" : typeof v === "boolean" ? String(v) : String(v).trim()).replace(/[^\d,.-]/g, "");
  const neg = s.startsWith("-");
  s = s.replace(/-/g, "");
  if (s.includes(",") && s.includes(".")) {
    // every comma becomes a point, as on the server ("1.234,5,6" -> "1234.5.6" -> rule 5 -> "12345.6")
    s = s.lastIndexOf(",") > s.lastIndexOf(".") ? s.replace(/\./g, "").replace(/,/g, ".") : s.replace(/,/g, "");
  } else if (s.includes(",")) {
    s = s.split(",").length === 2 ? s.replace(",", ".") : s.replace(/,/g, "");
  }
  if (s.split(".").length > 2) {
    const cut = s.lastIndexOf(".");
    s = s.slice(0, cut).replace(/\./g, "") + s.slice(cut);
  }
  if (!/\d/.test(s)) return def;
  return (neg ? "-" : "") + s;
}
// A typed amount (or a number) as a number; 0 when there is none
export const num = (v) => {
  if (typeof v === "number") return Number.isFinite(v) ? v : 0;
  const n = parseFloat(decimalText(v, ""));
  return Number.isFinite(n) ? n : 0;
};
// v rounded to `places` decimals, half away from zero, as text ("0.13" for 0.125, "-0.13" for -0.125), the same as
// round_half_up on the server: a typed text is rounded on its exact decimal digits; a number is first rounded to
// 8 decimals, which absorbs the binary error of a computed value (0.7 * 0.15 = 0.10499999999999998 gives "0.11").
// A zero result is never "-0.00".
// a decimal text ("-12.345", ".5", "1.") rounded half away from zero to `places` decimals
function roundDecimal(s, places) {
  const neg = s.startsWith("-");
  const [ip, fp = ""] = s.replace("-", "").split(".");
  const frac = fp.padEnd(places + 1, "0");
  let digits = BigInt((ip || "0") + frac.slice(0, places)); // the value * 10^places, truncated
  if (Number(frac[places]) >= 5) digits += 1n; // half (or more) of the last kept digit: away from zero
  let out = digits.toString().padStart(places + 1, "0");
  if (places > 0) out = out.slice(0, -places) + "." + out.slice(-places);
  return (neg && digits !== 0n ? "-" : "") + out;
}
// the text of a positive number without an exponent, the same digits: "1e+21" -> "1000000000000000000000",
// "1.5e-7" -> "0.00000015" (what Decimal(repr(v)) holds on the server)
function plainDigits(r) {
  const m = /^(\d+)(?:\.(\d*))?e([+-]\d+)$/i.exec(r);
  if (!m) return r;
  const digits = m[1] + (m[2] || ""), point = m[1].length + Number(m[3]);
  if (point <= 0) return "0." + "0".repeat(-point) + digits;
  if (point >= digits.length) return digits + "0".repeat(point - digits.length);
  return digits.slice(0, point) + "." + digits.slice(point);
}
export function roundText(v, places = 2) {
  let s;
  if (typeof v === "number") {
    if (!Number.isFinite(v)) return roundDecimal("0", places);
    // String(v) is the shortest text of the number, the same as Python's repr(): the server's Decimal(repr(v))
    s = roundDecimal((v < 0 ? "-" : "") + plainDigits(String(Math.abs(v))), 8);
  } else {
    s = decimalText(v, "0");
  }
  return roundDecimal(s, places);
}
export const roundHalfUp = (v, places = 2) => Number(roundText(v, places));
// A decimal field (name starting with "d": dPrice1, dQty...) as shown in its input once left: the number typed, with at
// least 2 decimals and the separator of the language ("0,38" -> "0.38" in English, "4.2" -> "4,20" in French);
// extra decimals are kept ("0.1234"), trailing zeros after the 2nd dropped ("0.3800" -> "0.38"); no grouping of the
// thousands (the text stays easy to edit). Empty stays empty; a text without a digit is left as typed (the server
// says it is not a number).
export function decimalShown(v) {
  const raw = v == null ? "" : String(v).trim();
  const s = decimalText(raw, "");
  if (!s) return raw;
  const neg = s.startsWith("-");
  const [ip, fp = ""] = s.replace("-", "").split(".");
  const whole = ip.replace(/^0+(?=\d)/, "") || "0";
  const frac = fp.replace(/0+$/, "").padEnd(2, "0");
  const zero = !/[1-9]/.test(whole + frac);
  return (neg && !zero ? "-" : "") + whole + (lang === "fr" ? "," : ".") + frac;
}
export const isDecimalField = (f) => typeof f === "string" && /^d[A-Z]/.test(f);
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
// decimals: 4 for a unit price or cost ("$0.0123", "$12.50"); an amount has 2
export function money(v, cur, decimals = 2) {
  try {
    // rounded half up first (as the server does), then only formatted: Intl would round 1.005 down (its binary value)
    return new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA", { style: "currency", currency: cur || "CAD", ...(decimals > 2 ? { maximumFractionDigits: decimals } : {}) }).format(roundHalfUp(v, decimals));
  } catch (e) { return roundText(v, decimals) + " " + (cur || ""); }
}
export const round2 = (v) => roundHalfUp(v, 2);
export const fmtInt = (v) => new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA").format(v || 0);

// ------------------------------------------------------------------ Company / branch of this tab (decision 0038)
// The company and branch the tab works in: sent with every call (X-Company / X-Branch) and kept in the tab's
// sessionStorage, so two tabs can work in two branches. null: no header (single-tenant server, or before the first
// /api/auth/me): the server picks the user's default branch.
const CONTEXT_KEY = "erp.context";
export let apiContext = null; // { companyId, branchId }
try {
  const c = JSON.parse(sessionStorage.getItem(CONTEXT_KEY) || "null");
  if (c && c.companyId != null) apiContext = { companyId: c.companyId, branchId: c.branchId == null ? null : c.branchId };
} catch (e) { /* storage unavailable or unreadable: no context */ }
export function setApiContext(c) {
  apiContext = c && c.companyId != null ? { companyId: c.companyId, branchId: c.branchId == null ? null : c.branchId } : null;
  try {
    if (apiContext) sessionStorage.setItem(CONTEXT_KEY, JSON.stringify(apiContext));
    else sessionStorage.removeItem(CONTEXT_KEY);
  } catch (e) { /* storage unavailable: kept in memory only */ }
}
// The headers of the context (none without one)
export function contextHeaders(c = apiContext) {
  const h = {};
  if (c && c.companyId != null) h["X-Company"] = String(c.companyId);
  if (c && c.companyId != null && c.branchId != null) h["X-Branch"] = String(c.branchId);
  return h;
}
// An error's detail as text (a toast adds it in brackets): the limit of a plan { limit, used } as "used / limit", the
// plans of an upgrade, the reason of a read-only mode
// field: the limit the error names (seats, branches, warehouses, contacts, max_branches): its name comes first (A-02)
export function detailText(code, detail, field) {
  if (detail == null || typeof detail !== "object") return detail;
  if (code === "limit_reached" && "limit" in detail) {
    const k = "plan.limit." + field;
    const limit = detail.limit == null || Number(detail.limit) < 0 ? t("plan.unlimited") : detail.limit;
    return `${field && t(k) !== k ? t(k) + ": " : ""}${detail.used} / ${limit}`;
  }
  // the plan's monthly allowance (decision 0040 §6) and the plans that open a feature (§7)
  if (code === "quota_exhausted" && "limit" in detail) return `${detail.used} / ${detail.limit}`;
  if (code === "upgrade_required" && Array.isArray(detail.plans)) return detail.plans.join(", ");
  if (code === "module_read_only" && detail.reason) return t("plan.reason." + detail.reason);
  if (code === "module_requires" && detail.module) return `${detail.module} → ${detail.requires}`;
  if (Array.isArray(detail)) return detail.map((d) => (d && typeof d === "object" ? Object.values(d).join(" ") : String(d))).join(", ");
  return Object.values(detail).join(" ");
}

// The detail of an error on the lines of a document, in words: "line 1: dPrice" -> "line 1: unit price", "line 2: qty 1 > 0"
// -> "line 2: quantity 1, 0 left to invoice". What is not known is shown as the server sent it.
const DETAIL_FIELDS = {
  dQty: "sales.check.qty", dPrice: "sales.f.dPrice", dDiscountPct: "sales.f.dLineDiscountPct", cUOM: "sales.f.cUOM", cProduct: "sales.f.cProduct",
  dUnitCost: "f.dUnitCost", dCoutUnitaire: "f.dCoutUnitaire", PrixUnitaire: "f.PrixUnitaire",
};
export function detailWords(detail) {
  if (typeof detail !== "string") return detail;
  const nb = (s) => (lang === "fr" ? s.replace(".", ",") : s);
  const N = "(-?\\d+(?:\\.\\d+)?)";
  const rules = [
    [`qty ${N} > ${N}`, (m) => t("detail.qty", { q: nb(m[1]), left: nb(m[2]) })],
    [`price / PO ${N}(?: \\(${N} %\\))?`, (m) => t(m[2] ? "detail.pricePct" : "detail.price", { p: nb(m[1]), d: nb(m[2] || "") })],
    [`(?:(\\S+) )?${N} ([<>]) ${N}`, (m) => (m[1] ? m[1] + " " : "") + t(m[3] === ">" ? "detail.max" : "detail.min", { a: nb(m[2]), b: nb(m[4]) })],
    ["(\\w+)( 0-100)?", (m) => (DETAIL_FIELDS[m[1]] ? t(DETAIL_FIELDS[m[1]]) + (m[2] ? " " + t("detail.percent") : "") : m[0])],
    ["(.+): unknown tax group", (m) => t("detail.taxGroup", { c: m[1] })],
  ];
  const words = (s) => {
    for (const [re, say] of rules) { const m = new RegExp(`^${re}$`).exec(s); if (m) return say(m); }
    return s;
  };
  return detail.split("; ").map((part) => {
    const m = /^(?:line )?(\d+)(?:: (.*))?$/.exec(part);
    if (!m || (!part.startsWith("line ") && m[2] === undefined)) return words(part);
    return t("detail.line", { i: m[1] }) + (m[2] ? t("detail.colon") + words(m[2]) : "");
  }).join("; ");
}

// ------------------------------------------------------------------ API
// The sign-in the calls belong to: a 401 of a call sent before the user signed in again says nothing of the new session
let session = 0;
export function newSession() { session += 1; }
// err: an answer that is not ok, as api() throws it
function apiError(code, status) {
  const err = new Error(code);
  err.code = code;
  err.status = status;
  return err;
}
export async function api(path, opts) {
  opts = opts || {};
  // opts.noContext: not for the company / branch of the tab (a sign-in: they may not be this user's)
  const sent = opts.noContext ? null : apiContext, mine = session;
  const saved = opts.method === "PUT" ? onSaving(path) : null;
  const res = await fetch(API + path, {
    method: opts.method || "GET",
    // X-Requested-With: the server refuses a change sent with the session cookie without it (CSRF)
    // opts.headers: the extra headers of a call (Idempotency-Key of the POST actions, decision 0042)
    headers: Object.assign({ "X-Requested-With": "PowerERP" }, contextHeaders(sent), opts.body ? { "Content-Type": "application/json" } : {}, opts.headers || {}),
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  }).catch(() => { throw apiError("network", 0); }); // no answer: the server cannot be reached
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (res.status === 401 && !opts.noAuthRedirect && mine === session) onUnauthorized(); // (the context of the tab stays: login.js)
  if (!res.ok) {
    const err = apiError((data && data.error) || "generic", res.status);
    err.field = data && data.field;
    err.info = data && data.detail; // as the server sent it (an object for limit_reached: { limit, used })
    err.detail = detailText(err.code, err.info, err.field);
    // the company / branch of this tab is no longer the user's (removed, deactivated): forget it, the app reloads
    // the user's own context (no retry here: a change must never land in another company)
    if (res.status === 403 && err.code === "context_forbidden" && sent && !opts.noContextRedirect) { setApiContext(null); onContextLost(err); }
    if (res.status === 403 && err.code === "policy_acceptance_required") onPolicyRequired(err.info, err);
    throw err;
  }
  if (saved) saved(data);
  return data;
}
// A new Idempotency-Key (decision 0042): one per dialog opened, or per button click; the same key is sent again when
// the same action is retried after an answer that never came
export function newIdempotencyKey() {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  const b = new Uint8Array(16);
  if (c && typeof c.getRandomValues === "function") c.getRandomValues(b);
  else for (let i = 0; i < 16; i++) b[i] = Math.floor(Math.random() * 256);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
// A form follows the saves made by its own actions ("Post" saves, then posts): fn(path) is called when a PUT is sent, and
// what it returns with the answer, once saved
let onSaving = () => null;
export function setSavingHandler(fn) { onSaving = fn || (() => null); }

// The icon of a toast: main.js gives it (a callback, so core.js imports nothing); none before that (the public pages)
let toastIcon = null;
export function setToastIcon(fn) { toastIcon = fn; }
// ms: how long it stays (a longer message, e.g. an export that was cut, stays longer); its line runs out meanwhile.
// An error stays 8 s at least, and has a button that closes it (decision 0052).
const ERROR_MS = 8000;
export function toast(msg, kind, ms = 3200) {
  if (kind === "error") ms = Math.max(ms, ERROR_MS);
  const el = document.createElement("div");
  el.className = "toast " + (kind || "");
  el.textContent = msg;
  if (toastIcon) el.insertAdjacentHTML("afterbegin", toastIcon(kind));
  if (el.style && el.style.setProperty) el.style.setProperty("--toast-ms", ms + "ms");
  if (kind === "error" && el.insertAdjacentHTML) {
    el.insertAdjacentHTML("beforeend", `<button type="button" class="toast-close" aria-label="${esc(t("common.close"))}"></button>`);
    const close = el.querySelector(".toast-close");
    if (close) close.addEventListener("click", () => el.remove());
  }
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), ms);
}

// "No" is neutral (badge off), not an error: .badge.no stays the red of a shortage or a refusal
export const yesNo = (v) => `<span class="badge ${v ? "yes" : "off"}">${esc(t(v ? "common.yes" : "common.no"))}</span>`;
export const statusBadge = (v) => `<span class="badge ${esc(v)}">${esc(t("status." + v))}</span>`;
export const sourceBadge = (v) => `<span class="badge ${esc(v)}">${esc(t("source." + v))}</span>`;
export const enc = encodeURIComponent;

export const CURRENCIES = ["CAD", "USD", "EUR"];

// A day as YYYY-MM-DD in the user's time zone (toISOString gives the UTC day: tomorrow in Quebec after 19:00 / 20:00)
const pad2 = (n) => String(n).padStart(2, "0");
export const localDate = (d = new Date()) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
// The day n days before today (n = 0: today), local
export const localDaysAgo = (n, from = new Date()) => { const d = new Date(from); d.setDate(d.getDate() - n); return localDate(d); };

// A timestamp of the API (written in the company's time zone, with its offset) is shown as that wall-clock time, never
// moved to the browser's zone (UI report B-06, fmtStamp); a UTC "Z" time is still shown in the browser's zone.
const STAMP = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/;

// "2026-12-23T06:18:00-05:00" -> EN "2026-12-23, 6:18 a.m.", FR "2026-12-23 06 h 18" (the company's wall clock);
// a date alone -> the date; empty -> "—"; a text that is not a date -> itself
export function fmtStamp(v, l = lang) {
  if (v == null || v === "") return "—";
  const m = STAMP.exec(String(v).trim());
  if (!m) return String(v);
  const [y, mo, d, h, mi] = [1, 2, 3, 4, 5].map((i) => (m[i] == null ? null : Number(m[i])));
  // the wall clock as written, formatted as UTC so that no time zone moves it
  const at = new Date(Date.UTC(y, mo - 1, d, h || 0, mi || 0));
  if (isNaN(at)) return String(v);
  const opts = h == null ? { dateStyle: "short", timeZone: "UTC" } : { dateStyle: "short", timeStyle: "short", timeZone: "UTC" };
  return new Intl.DateTimeFormat(l === "fr" ? "fr-CA" : "en-CA", opts).format(at);
}

export function fmtDateTime(v) {
  if (!v) return "—";
  if (/[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?[+-]\d{2}:?\d{2}$/.test(String(v).trim())) return fmtStamp(v);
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

// what api() does on a 401: login.js sets it to sessionEnded (a callback, so core.js imports no screen)
export let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) { onUnauthorized = fn; }
// what api() does on a 403 context_forbidden (the tab's company / branch was refused): context.js reloads the user
export let onContextLost = () => {};
export function setContextLostHandler(fn) { onContextLost = fn; }
// what api() does on a 403 policy_acceptance_required (decision 0038 §4b): the blocking "accept the new version"
// page sets it (fn(detail: [{ policy, version }], err)); nothing by default
export let onPolicyRequired = () => {};
export function setPolicyRequiredHandler(fn) { onPolicyRequired = fn; }
