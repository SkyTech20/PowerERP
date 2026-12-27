/* PowerERP: What the CRM screens share (decisions 0039 §2, 0041 §2): the error texts, the names of the masters, the
   rule of a move on the kanban (into / out of a won stage needs crm.pipeline:close), the state of an activity, the
   text of a chatter message, the amounts and days in the user's language, the select of a user, the values typed in a
   form that an answer of the server must not erase (decision 0045). No DOM at import: tests/js/crm.test.mjs runs them
   in Node. */
import { decimalText, esc, fmtStamp, lang, localDate, roundText, t } from "../core.js";
import { icon } from "../icons.js";

export const API = "v1/crm/";
export const PIPELINE = "crm.pipeline";
export const ACTIVITIES = "crm.activities";
export const LEAD_ROUTE = "/crm/pipeline";
export const tOr = (k, d) => (t(k) !== k ? t(k) : d);
// "Label: value" in English, "Libellé : valeur" in French (B-12)
export const colon = () => t("crm.colon");
// A number in the UI's language, up to 2 decimals ("10", "12.5" / "12,5"); "" stays ""
export function numText(v) {
  if (v === "" || v == null) return "";
  const n = Number(String(v).replace(/\s/g, "").replace(",", "."));
  return Number.isFinite(n) ? new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA", { maximumFractionDigits: 2 }).format(n) : String(v);
}
// A probability (B-07): "10 %" (fr: "10 %" with a no-break space, "12,5 %"); "" when there is none
export const probText = (v) => (v === "" || v == null ? "" : numText(v) + (lang === "fr" ? "\u00a0%" : " %"));

// A business day of the API ("2026-12-01") in the user's language ("Dec. 1, 2026", "1 déc. 2026"). A day has no time
// zone: it is formatted as written and never moves. "" when there is none; a text that is not a day stays itself.
export function dayText(v) {
  if (v === "" || v == null) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v));
  if (!m) return String(v);
  return new Intl.DateTimeFormat(lang === "fr" ? "fr-CA" : "en-CA", { dateStyle: "medium", timeZone: "UTC" })
    .format(new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))));
}
// The same without the year when it is the current one, for a narrow place ("Dec. 1", "1 déc.")
export function dayShort(v, today = localDate()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v || ""));
  if (!m || m[1] !== today.slice(0, 4)) return dayText(v);
  return new Intl.DateTimeFormat(lang === "fr" ? "fr-CA" : "en-CA", { month: "short", day: "numeric", timeZone: "UTC" })
    .format(new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))));
}
// A date-time of the API (the company's wall clock); "" when there is none
export const stampText = (v) => (v ? fmtStamp(v) : "");

// ------------------------------------------------------------------ amounts (decisions 0004 and 0045 §C7)
// The decimals of a currency: 2 for the dollar, 0 for the yen, 3 for the dinar; 2 when it is unknown
export function currencyDecimals(cur) {
  try {
    return new Intl.NumberFormat("en-CA", { style: "currency", currency: cur }).resolvedOptions().maximumFractionDigits;
  } catch (e) { return 2; }
}
// An amount in its currency, rounded half up to the currency's decimals. No currency: a number, never a guessed "$".
export function crmMoney(v, cur) {
  const places = currencyDecimals(cur);
  const text = roundText(v, places);
  const locale = lang === "fr" ? "fr-CA" : "en-CA";
  if (!cur) return new Intl.NumberFormat(locale, { minimumFractionDigits: places, maximumFractionDigits: places }).format(Number(text));
  try {
    return new Intl.NumberFormat(locale, { style: "currency", currency: cur }).format(Number(text));
  } catch (e) { return `${text} ${cur}`; }
}
// Exact sums: a decimal as an integer of 10^-SCALE, so 0.1 + 0.2 is 0.3 and a half is rounded up as on the server
const SCALE = 10;
function toUnits(v) {
  const s = decimalText(v == null ? "" : v, "0");
  const [ip, fp = ""] = s.replace("-", "").split(".");
  const n = BigInt((ip || "0") + fp.slice(0, SCALE).padEnd(SCALE, "0"));
  return s.startsWith("-") ? -n : n;
}
function fromUnits(n, scale) {
  const digits = (n < 0n ? -n : n).toString().padStart(scale + 1, "0");
  return (n < 0n ? "-" : "") + digits.slice(0, -scale) + "." + digits.slice(-scale);
}

// ------------------------------------------------------------------ the users offered (lookup "salespersons", 0045 §C5)
export const SALESPERSONS = "salespersons";
const sameUser = (a, b) => String(a ?? "").toLowerCase() === String(b ?? "").toLowerCase();
export const userLabel = (r) => (r.label && r.label !== r.code ? `${r.label} (${r.code})` : r.code);
// The options of a select of users: [value, label]. The current value is always one of them: a user who left the list
// stays chosen, and a name written with another case keeps the case it was stored with (nothing looks changed).
export function userOptions(rows, value, empty = "") {
  const v = String(value ?? "");
  const hit = v ? rows.find((r) => sameUser(r.code, v)) : null;
  return [["", empty], ...(v && !hit ? [[v, v]] : []), ...rows.map((r) => [r === hit ? v : r.code, userLabel(r)])];
}
// The control of a user: a select, or a text field when the list is empty or not open to the role
export function userControl({ id, rows, value, empty = "", attrs = "", ro = false }) {
  if (!(rows || []).length || ro) return `<input type="text" id="${id}" value="${esc(value ?? "")}" autocomplete="off" ${ro ? "readonly" : ""} ${attrs}>`;
  const v = String(value ?? "");
  return `<select id="${id}" ${attrs}>${userOptions(rows, v, empty).map(([c, l]) => `<option value="${esc(c)}" ${c === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
}
// The full name of a user of the list (the user name when it is not there), and its initials ("Vera Vente" → "VV",
// "m.benali" → "MB", "admin" → "AD")
export const userName = (rows, code) => { const r = (rows || []).find((x) => sameUser(x.code, code)); return (r && r.label) || String(code || ""); };
export function initials(name) {
  const parts = String(name || "").split(/[\s._@-]+/).map((p) => p.replace(/[^\p{L}\p{N}]/gu, "")).filter(Boolean);
  const letters = parts.length > 1 ? [...parts[0]][0] + [...parts[parts.length - 1]][0] : [...(parts[0] || "")].slice(0, 2).join("");
  return letters.toUpperCase();
}
// The same for a field of a dialog (crm-dialog.js)
export const userDialogField = (rows, field) => ((rows || []).length ? { ...field, type: "select", options: userOptions(rows, field.value) } : field);

// The message of an error answer {error, field, detail}. A move into or out of a won stage without the close
// permission is 403 forbidden with detail close_required: its own message, not "only administrators".
export function crmErrorText(e) {
  if (!e) return t("err.generic");
  if (e.code === "forbidden" && (e.info === "close_required" || e.detail === "close_required")) return t("crm.err.closeRequired");
  if (e.code === "invalid_status" && (e.info === "won_by_order" || e.detail === "won_by_order")) return t("crm.err.wonByOrder");
  const base = tOr("crm.err." + e.code, tOr("err." + e.code, t("err.generic")));
  const field = e.field ? tOr("crm.lead." + e.field, tOr("crm.act." + e.field, "")) : "";
  return field && e.code !== "generic" ? `${base} (${field})` : base;
}

// A name in the user's language, French first when the other one is empty (cDescFR is required, cDescEN is not)
export const descOf = (r) => (r ? (lang === "fr" ? r.cDescFR || r.cDescEN : r.cDescEN || r.cDescFR) || r.cCode || "" : "");
// The colour of each stage (decision 0046 §D1): it follows iPos, the stage's position among all the company's stages, 1 to 6
// and round again, a won stage takes the success colour. The kanban, the lead, the funnel and the dashboard agree. A
// colour never says anything alone: the stage's name is always written. The cards without a stage (cCode "") are in none:
// a neutral colour. { <code>: class }
export const stageColors = (stages) => Object.fromEntries((stages || []).map((s, i) => [s.cCode, s.cCode === "" ? "crm-stage-none" : s.lWon ? "crm-stage-won" : `crm-stage-${((s.iPos ?? i) % 6) + 1}`]));
// The label of a lookup row (code — label), or the code alone
export const lookupLabel = (rows, code) => {
  const r = (rows || []).find((x) => String(x.code).toLowerCase() === String(code || "").toLowerCase());
  return r ? r.label || r.code : code || "";
};

// ------------------------------------------------------------------ the kanban
// May a card go from the stage `from` to the stage `to`? Returns null when it may, else the reason:
//   "same"            dropped where it was;
//   "close_required"  entering a won stage wins it, leaving one reopens it: both need crm.pipeline:close (the server
//                     answers 403 forbidden/close_required too);
//   "no_edit"         the role may not change the opportunities (crm.pipeline:edit);
//   "closed_stage"    an inactive stage, or the column of the cards without a stage: cards leave them, none enters.
export function moveCheck(from, to, { canEdit = true, canClose = false } = {}) {
  if (!to || (from && String(from.cCode) === String(to.cCode))) return "same";
  if (!canEdit) return "no_edit";
  if (!acceptsCards(to)) return "closed_stage";
  const won = (s) => !!(s && s.lWon);
  if ((won(to) || won(from)) && won(to) !== won(from) && !canClose) return "close_required";
  return null;
}
export const moveRefusalText = (why) => (why === "close_required" ? t("crm.err.closeRequired") : why === "no_edit" ? t("crm.pipe.noEdit")
  : why === "closed_stage" ? t("crm.pipe.closedStage") : "");
// A stage takes cards unless it is inactive (it is shown only for the cards it still has) or it is the column of the
// cards without a usable stage (cCode ""), decision 0045 §C6
export const acceptsCards = (s) => !!s && s.cCode !== "" && s.lActive !== false;
export const stageName = (s) => (s && s.cCode === "" ? t("crm.pipe.noStage") : descOf(s));

// The neighbour stage of a card moved from the keyboard (dir -1 / +1), folded stages included, the stages that take no
// card skipped; null at an end
export function neighbourStage(stages, code, dir) {
  const i = stages.findIndex((s) => s.cCode === code);
  if (i < 0) return null;
  let j = i + dir;
  while (j >= 0 && j < stages.length && !acceptsCards(stages[j])) j += dir;
  return j < 0 || j >= stages.length ? null : stages[j];
}

// The totals of a stage, one per currency (no conversion, decision 0041 §7.1): "45 000,00 $ · 12 000,00 US$"
export const totalsText = (totals, key = "dRevenue") => (totals || []).map((x) => crmMoney(x[key], x.cCurrency)).join(" · ");

// Move a card between the stages of a pipeline answer (an optimistic move, put back if the server refuses):
// returns a new answer; the counts and totals of both stages are computed again from their cards.
export function moveCard(board, no, toCode) {
  let card = null;
  const stages = board.stages.map((s) => {
    const left = s.cards.filter((c) => (c.iNo === no ? ((card = c), false) : true));
    return { ...s, cards: left };
  });
  if (!card) return board;
  const to = stages.find((s) => s.cCode === toCode);
  if (!to) return board;
  // the decimals of each currency as the server's totals write them (iDecimals of the company), else the usual ones
  const places = {};
  board.stages.forEach((s) => (s.totals || []).forEach((x) => { places[x.cCurrency] = (String(x.dRevenue).split(".")[1] || "").length; }));
  if (!to.lWon) to.cards = [...to.cards, { ...card, cStage: toCode }]; // won: it leaves the board (open cards only)
  // a column that takes no card is there for the cards it has: gone with the last one, as on the server
  return { ...board, stages: stages.map((s) => withTotals(s, places)).filter((s) => s.cards.length || acceptsCards(s)) };
}
function withTotals(s, places) {
  const by = {};
  for (const c of s.cards) {
    const cur = c.cCurrency || "";
    const rev = toUnits(c.dExpectedRevenue), prob = toUnits(c.dProbability);
    by[cur] = by[cur] || { revenue: 0n, weighted: 0n };
    by[cur].revenue += rev;
    by[cur].weighted += rev * prob; // of 10^-(2 x SCALE), the percentage's / 100 two more digits
  }
  const totals = Object.keys(by).sort().map((cur) => {
    const n = places[cur] ?? currencyDecimals(cur);
    return { cCurrency: cur, dRevenue: roundText(fromUnits(by[cur].revenue, SCALE), n), dWeighted: roundText(fromUnits(by[cur].weighted, 2 * SCALE + 2), n) };
  });
  return { ...s, count: s.cards.length, totals };
}

// ------------------------------------------------------------------ leads
export const PRIORITIES = ["0", "1", "2", "3"];
export const CONSENTS = ["none", "implied", "express"];
export const STATUSES = ["open", "won", "lost"];
export const TYPES = ["lead", "opportunity"];
// The priority: 0 to 3 stars, as text for a screen reader too
export const stars = (p) => {
  const n = Math.max(0, Math.min(3, Number(p) || 0));
  const star = (on) => `<span class="${on ? "on" : "off"}" aria-hidden="true">${icon("star", 13)}</span>`;
  return `<span class="crm-stars" role="img" aria-label="${esc(t("crm.priority.n", { n }))}" title="${esc(t("crm.priority.n", { n }))}">${[0, 1, 2].map((i) => star(i < n)).join("")}</span>`;
};
export const statusBadgeCrm = (s) => `<span class="badge crm-${esc(s)}">${esc(t("crm.status." + s))}</span>`;
export const typeLabel = (v) => t("crm.type." + v);

// The fields a lead form sends (what PUT / POST take; the rest is set by the server)
export const LEAD_FIELDS = [
  "cName", "cType", "cTeam", "cStage", "cSalesperson", "cPriority", "cCustomer", "cPartnerName", "cContactName", "cTitle",
  "cEmail", "cPhone", "cMobile", "cWebsite", "cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry", "cLang",
  "cFunction", "cConsent", "dConsentDate", "lOptOut", "dExpectedRevenue", "cCurrency", "dProbability", "cSource", "cMedium",
  "cCampaign", "cReferredBy", "dExpectedClose", "cNotes",
];
// The body of a save: the fields of the form (an empty date as ""), the tags as [{cTag}]; a lead never sends a stage
// (it enters the pipeline when converted). An update never sends its type nor its stage (their own routes: convert,
// stage) and always sends the version it was read at (iVersion: 409 stale_version when somebody saved since, 0045 §C1).
export function leadPayload(m, isNew) {
  const out = {};
  for (const f of LEAD_FIELDS) if (f in m) out[f] = m[f] == null ? "" : m[f];
  out.tags = (m.tags || []).map((x) => ({ cTag: typeof x === "string" ? x : x.cTag }));
  if (!isNew) {
    delete out.cType;
    delete out.cStage;
    if (m.iVersion != null) out.iVersion = m.iVersion;
  }
  if ((m.cType || "lead") === "lead") delete out.cStage;
  // back to automatic only when the user asked for it ("back to automatic"); never from the server's copy of the flag,
  // which would reset a typed probability on the next save
  if (m._probAuto === true) out.lProbabilityManual = false;
  return out;
}
// ---- what is typed and not saved (decision 0045 §C10)
const FORM_FIELDS = LEAD_FIELDS.filter((f) => f !== "cStage" && f !== "cType"); // the stage and the type: their own routes
const plainValue = (v) => (v == null || v === false ? "" : v === true ? "1" : String(v).replace(/\r\n/g, "\n"));
const tagKey = (m) => (m.tags || []).map((x) => String(typeof x === "string" ? x : x.cTag).toLowerCase()).sort().join("\n");
// The fields of the form that differ from the record `base` ("tags" for the tags)
export function changedFields(m, base) {
  if (!m || !base) return [];
  const out = FORM_FIELDS.filter((f) => f in m && plainValue(m[f]) !== plainValue(base[f]));
  if (tagKey(m) !== tagKey(base)) out.push("tags");
  return out;
}
// The form after an answer of the server: the server's record (its version too) with the fields the user changed since
// `base` (the record the form was drawn from, or what a save has just sent).
export function mergeLead(server, m, base) {
  const out = JSON.parse(JSON.stringify(server));
  changedFields(m, base).forEach((f) => { out[f] = m[f]; });
  return out;
}

// Client-side checks before a save (the server checks them too): [{ field, code }]
export function leadProblems(m) {
  const out = [];
  if (!String(m.cName || "").trim()) out.push({ field: "cName", code: "required" });
  const p = String(m.dProbability ?? "").trim();
  if (p !== "" && (!/^-?\d+([.,]\d+)?$/.test(p) || Number(p.replace(",", ".")) < 0 || Number(p.replace(",", ".")) > 100)) out.push({ field: "dProbability", code: "out_of_range" });
  const r = String(m.dExpectedRevenue ?? "").trim();
  if (r !== "" && Number(r.replace(/\s/g, "").replace(",", ".")) < 0) out.push({ field: "dExpectedRevenue", code: "negative" });
  if (m.cCurrency && !/^[A-Za-z]{3}$/.test(m.cCurrency)) out.push({ field: "cCurrency", code: "invalid_value" });
  return out;
}

// The actions offered on a lead: by its status and type, and the role's permissions ({ can(action) })
export function leadActions(m, can) {
  if (!m || !m.iNo) return [];
  const out = [];
  if (m.cStatus === "open" && m.cType === "lead" && can("convert")) out.push("convert");
  if (m.cStatus === "open" && can("close")) out.push("win", "lose");
  if (m.cStatus !== "open" && can("close") && !m.iWonOrder) out.push("restore");
  if (can("delete") && !m.iWonOrder) out.push("delete");
  return out;
}

// ------------------------------------------------------------------ activities
// overdue / today / planned (open), done, cancelled: the server's cState
export const stateBadge = (s) => `<span class="badge crm-due-${esc(s)}">${esc(t("crm.due." + s))}</span>`;
// An overdue activity of the user is highlighted (its row, its line in a lead)
export const isMineOverdue = (a, username) => !!a && a.cState === "overdue" && String(a.cAssignedUser || "").toLowerCase() === String(username || "").toLowerCase();
// A date-time of the API (with its offset, in the business time zone) as the value of an <input type=datetime-local>
export const localDateTime = (v) => (v ? String(v).slice(0, 16) : "");

// The next activity of an opportunity, for its card (decision 0046 §D3: { cType, cSummary, dDeadline, cState }, or null):
// { late, cls, icon, text }; the word "Late" is written, the colour only repeats it. undefined (a server that does not
// send it): null, nothing is said.
export function nextActivityOf(a) {
  if (a === undefined) return null;
  if (!a) return { cls: "none", icon: "minus", state: "", summary: t("crm.pipe.nothingPlanned"), day: "" };
  const late = a.cState === "overdue", today = a.cState === "today";
  return { cls: late ? "late" : today ? "today" : "", icon: late ? "alert" : "timer", state: late ? t("crm.pipe.late") : "",
    summary: a.cSummary || t("crm.act.activity"), day: today ? t("crm.due.today") : dayShort(a.dDeadline) };
}
export const nextActivityText = (n) => (n ? [n.state, n.summary, n.day].filter(Boolean).join(", ") : "");

// ------------------------------------------------------------------ an e-mail and a phone as links (decision 0046 §D4)
// Only a plain, valid value becomes a link: anything else (two addresses, a comment, a "?" that would add headers to the
// message) stays the text it is.
const PLAIN_MAIL = /^[\p{L}\p{N}._+'-]+@[\p{L}\p{N}-]+(\.[\p{L}\p{N}-]+)+$/u;
export function mailHref(v) {
  const s = String(v ?? "").trim();
  return s.length <= 254 && PLAIN_MAIL.test(s) ? "mailto:" + s : "";
}
// "514 555-0101", "+1 (514) 555-0101", "514-555-0101 poste 23" / "ext. 23" / "x23" (the extension apart, never dialed with
// the number). One number only: groups of digits, a parenthesis around the area code alone. Two numbers, or an
// extension written as more digits ("514 555-0101 / 0102", "(0102)", "- 0102"), would dial somebody else: a text.
//   without a country: 7 digits, 10, or 11 with the 1 in front;
//   with "+" or 011: 8 to 15 digits, 11 for +1.
const ONE_NUMBER = /^(\+|011(?=[\s.(-]|\d{8}))?[\s.-]*(\d{0,3}[\s.-]*(?:\(\d{1,5}\)[\s.-]*)?\d+(?:[\s.-]+\d+)*)$/;
export function telHref(v) {
  const s = String(v ?? "").trim();
  if (s.length > 60) return "";
  const m = /^([^a-z]+?)(?:[\s,;]*(?:x|ext\.?|poste)\s*(\d{1,6}))?$/i.exec(s);
  const one = m && ONE_NUMBER.exec(m[1].trim());
  if (!one) return "";
  const abroad = one[1] || "";
  const written = abroad ? one[2].replace(/\(0\)/, " ") : one[2]; // "+44 (0)20...": the 0 is for a call inside the country
  const digits = written.replace(/\D/g, ""), n = digits.length;
  const groups = written.split(/\D+/).filter(Boolean).map((g) => g.length).join();
  if (abroad ? n < 8 || n > 15 || (digits[0] === "1" && n !== 11) || /\s-\s*\d{1,5}$/.test(written)
    : !(n === 7 || n === 10 || (n === 11 && digits[0] === "1")) || /(^|,)3,4,3$/.test(groups)) return ""; // (3,4,3: "555-0101 222")
  return `tel:${abroad}${digits}${m[2] ? ";ext=" + m[2] : ""}`;
}
const contactLink = (href, v) => (href ? `<a href="${esc(href)}">${esc(v)}</a>` : esc(v));
export const mailLink = (v) => contactLink(mailHref(v), v);
export const telLink = (v) => contactLink(telHref(v), v);

// ------------------------------------------------------------------ what has just happened (decision 0046 §D2)
// A move is drawn at once, then again when the server has answered. mark() remembers when a card landed or an opportunity
// was won; playing(ms) gives the attributes that play its animation from where it is now, "" once it is over, so a
// second drawing neither cuts it nor plays it twice.
export function moment(ms) {
  let what = null, at = 0;
  return {
    mark(key) { what = String(key); at = Date.now(); },
    cls: (key, name) => (what === String(key) && Date.now() - at < ms ? name : ""),
    style: (key) => (what === String(key) && Date.now() - at < ms ? `style="--since:-${Date.now() - at}ms"` : ""),
  };
}

// ------------------------------------------------------------------ drawing a screen again
// The selector of the control that has the focus: its id, else the data attribute that names it; "" for the page
const FOCUS_ATTRS = ["data-tag", "data-stage-to", "data-card", "data-fold", "data-act", "data-done", "data-edit-act", "data-cancel-act", "data-more",
  "data-edit", "data-cancel", "data-del", "data-due", "data-dismiss", "data-merge", "data-page"];
export function focusSelector(el) {
  if (!el || !el.getAttribute || el === document.body) return "";
  if (el.id) return "#" + CSS.escape(el.id);
  const a = FOCUS_ATTRS.find((x) => el.getAttribute(x) != null);
  return a ? `[${a}="${CSS.escape(el.getAttribute(a))}"]` : "";
}
export const dialogOpen = () => !!document.querySelector(".crm-dialog, .app-dialog-host");
const SCROLLERS = [".crm-board", ".crm-stagebar"]; // the only parts that scroll sideways
const COLUMNS = ".crm-col-body[data-drop]"; // each column of the kanban scrolls by itself
// draw() rebuilds the screen: the focus (and the caret) goes back to the control that had it, or to `to` when given;
// `or` (a selector or several, in order) is the control focused when that one is gone (a finished activity, a card that
// left). The kanban, its columns and the stage bar stay scrolled where they were.
export function redraw(draw, { to = "", or = "" } = {}) {
  const at = document.activeElement;
  const key = to || focusSelector(at);
  let caret = null;
  try { if (!to && at && typeof at.selectionStart === "number") caret = [at.selectionStart, at.selectionEnd]; } catch (e) { /* no caret in this input */ }
  const scroll = SCROLLERS.map((s) => { const el = document.querySelector(s); return el ? el.scrollLeft : 0; });
  const down = Object.fromEntries([...document.querySelectorAll(COLUMNS)].filter((c) => c.scrollTop).map((c) => [c.dataset.drop, c.scrollTop]));
  draw();
  document.querySelectorAll(COLUMNS).forEach((c) => { if (down[c.dataset.drop]) c.scrollTop = down[c.dataset.drop]; });
  SCROLLERS.forEach((s, i) => { const el = scroll[i] ? document.querySelector(s) : null; if (el) el.scrollLeft = scroll[i]; });
  if (!key || dialogOpen()) return; // a dialog that is open keeps the focus
  const el = [key, ...[].concat(or || [])].map((s) => document.querySelector(s)).find((x) => x && !x.disabled);
  if (!el) return;
  el.focus({ preventScroll: !to });
  if (caret && el.setSelectionRange) try { el.setSelectionRange(caret[0], caret[1]); } catch (e) { /* no caret in this input */ }
}

// ------------------------------------------------------------------ the chatter
// A message body is the escaped HTML the server keeps (line breaks as <br>): shown as plain text, never as HTML
export function messageText(html) {
  return String(html || "")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<[^>]*>/g, "")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#(?:39|x27);/gi, "'").replace(/&amp;/g, "&");
}
// The label of a tracked field (cLabelKey: crm.lead.<field>) and its values (a status, a type, a priority, a number
// in the UI's language). names: { <field>: (code) => its name } for the codes of a master (B-21: the stage's name,
// not its code); a code with no name stays as it is.
export function changeText(c, names = {}) {
  const label = tOr(c.cLabelKey, c.cField);
  const val = (v) => {
    if (v === "" || v == null) return "—";
    if (c.cField === "cStatus") return t("crm.status." + v);
    if (c.cField === "cType") return t("crm.type." + v);
    if (/^d[A-Z]/.test(c.cField || "") && /^-?\d+(\.\d+)?$/.test(String(v))) return numText(v);
    if (/^d[A-Z]/.test(c.cField || "") && /^\d{4}-\d{2}-\d{2}$/.test(String(v))) return dayText(v);
    if (names[c.cField]) return names[c.cField](v) || v;
    return v;
  };
  return { label, from: val(c.cOld), to: val(c.cNew) };
}
