/* PowerERP: What the CRM screens share (decisions 0039 §2, 0041 §2): the error texts, the names of the masters, the
   rule of a move on the kanban (into / out of a won stage needs crm.pipeline:close), the state of an activity, the
   text of a chatter message. Pure functions (no DOM at import): tests/js/crm.test.mjs runs them in Node. */
import { esc, lang, money, t } from "../core.js";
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
//   "no_edit"         the role may not change the opportunities (crm.pipeline:edit).
export function moveCheck(from, to, { canEdit = true, canClose = false } = {}) {
  if (!to || (from && String(from.cCode) === String(to.cCode))) return "same";
  if (!canEdit) return "no_edit";
  const won = (s) => !!(s && s.lWon);
  if ((won(to) || won(from)) && won(to) !== won(from) && !canClose) return "close_required";
  return null;
}
export const moveRefusalText = (why) => (why === "close_required" ? t("crm.err.closeRequired") : why === "no_edit" ? t("crm.pipe.noEdit") : "");

// The neighbour stage of a card moved from the keyboard (dir -1 / +1), folded stages included; null at an end
export function neighbourStage(stages, code, dir) {
  const i = stages.findIndex((s) => s.cCode === code);
  const j = i + dir;
  return i < 0 || j < 0 || j >= stages.length ? null : stages[j];
}

// The totals of a stage, one per currency (no conversion, decision 0041 §7.1): "45 000,00 $ · 12 000,00 US$"
export const totalsText = (totals, key = "dRevenue") => (totals || []).map((x) => money(x[key], x.cCurrency)).join(" · ");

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
  const moved = { ...card, cStage: toCode };
  if (to.lWon) return { ...board, stages: stages.map(withTotals) }; // won: it leaves the board (open cards only)
  to.cards = [...to.cards, moved];
  return { ...board, stages: stages.map(withTotals) };
}
function withTotals(s) {
  const by = {};
  for (const c of s.cards) {
    const cur = c.cCurrency || "CAD";
    const rev = Number(c.dExpectedRevenue || 0), prob = Number(c.dProbability || 0);
    by[cur] = by[cur] || { revenue: 0, weighted: 0 };
    by[cur].revenue += rev;
    by[cur].weighted += (rev * prob) / 100;
  }
  const totals = Object.keys(by).sort().map((cur) => ({ cCurrency: cur, dRevenue: by[cur].revenue.toFixed(2), dWeighted: by[cur].weighted.toFixed(2) }));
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
// (it enters the pipeline when converted), an update never sends its type (its own route: convert).
export function leadPayload(m, isNew) {
  const out = {};
  for (const f of LEAD_FIELDS) if (f in m) out[f] = m[f] == null ? "" : m[f];
  out.tags = (m.tags || []).map((x) => ({ cTag: typeof x === "string" ? x : x.cTag }));
  if (!isNew) delete out.cType;
  if ((m.cType || "lead") === "lead") delete out.cStage;
  // back to automatic only when the user asked for it ("back to automatic"); never from the server's copy of the flag,
  // which would reset a typed probability on the next save
  if (m._probAuto === true) out.lProbabilityManual = false;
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
    if (names[c.cField]) return names[c.cField](v) || v;
    return v;
  };
  return { label, from: val(c.cOld), to: val(c.cNew) };
}
