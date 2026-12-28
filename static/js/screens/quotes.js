/* PowerERP: Sales > Quotes (decision 0041 §4, wave W3 task Q4): the list of the quotes, and what the quote editor
   (screens/quote-editor.js) shares with it. Pure helpers first (no DOM at import: tests/js/quotes.test.mjs runs them
   in Node), then the list screen.
   API (all under /api/v1, decision 0041 §13): GET /quotes ?status= &customer= &salesperson= &q= &sort= &page= &size=
   (the record scope own / team / all is the server's: a rep sees its own quotes); the saved views of the list are
   the generic ones (GET / POST / PUT / DELETE /api/v1/saved-views, screen "sales.quotes", decision 0041 §2.3).
   Errors {"error", "field"?, "detail"?}: 403 upgrade_required (the plan, a link to My plan), 409 quota_exhausted (the
   Free plan's 10 quotes a month, consumed at the first save), 409 stale_version, 422 on a field ("lines[0].dQty"). */
import { $, $$, api, enc, esc, fmtInt, lang, localDate, money, newIdempotencyKey as newKey, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { bindPager, pagerHtml } from "../pager.js";
import { planRoute } from "../routes.js";
import { can, debouncer, navGuard, user } from "../state.js";
import { keptState, pageHead } from "../views.js";
import { confirmDialog, formDialog } from "./crm-dialog.js";
import { errorMessage } from "./form.js";
import { viewsBarHtml } from "./crm-views.js";
import { fmtStamp } from "../stamp.js";

export const SCREEN = "sales.quotes";
export const FEATURE = "sales.quotes";
export const ROUTE = "/sales/quotes";
export const QAPI = "v1/quotes";
export const VIEWS_API = "v1/saved-views";
// The statuses of a revision (the root's cStatus is its current revision's), state machine of decision 0041 §4.2
export const STATUSES = ["draft", "pending", "approved", "sent", "accepted", "declined", "expired", "superseded"];
// A revision may be changed (PUT) only in these statuses: an approved one goes back to draft (its approval is void)
export const EDITABLE = ["draft", "approved"];
export const LINE_TYPES = ["product", "service", "section", "note"];
// section / note lines carry a text only (no quantity, price or tax)
export const isTextLine = (ln) => !!ln && (ln.cLineType === "section" || ln.cLineType === "note");
// The mail template of the Send dialog (the server's quote e-mail; more codes can be added here)
export const TEMPLATES = ["quote_send"];
// The action of the role (permissions "sales.quotes:<action>", powererp/core/permissions.py) each button needs
// (the server's routes: submit and revise are "edit", reject is "approve", decline is "accept");
// the server checks every call, the screen only hides what the role may not do.
export const PERMS = {
  create: "create", edit: "edit", delete: "delete", submit: "edit", send: "send", approve: "approve", reject: "approve",
  accept: "accept", decline: "accept", revise: "edit",
};
export const canDo = (what) => can(SCREEN, PERMS[what] || what);
const tOr = (k, d) => (t(k) !== k ? t(k) : d);
// "Label: value" in English, "Libellé : valeur" in French (B-12): the colon of the UI's language
export const colon = () => t("qt.colon");

// ------------------------------------------------------------------ API helpers
export const newIdempotencyKey = newKey; // core.js: also for the screens that take it from here
// POST /quotes/<id>/<action> with its Idempotency-Key
export const quoteAction = (id, action, body, key) => api(`${QAPI}/${enc(id)}/${action}`, { method: "POST", body, headers: { "Idempotency-Key": key } });

// "lines[2].dQty" -> { line: 2, f: "dQty" }; "cCustomer" -> { line: null, f: "cCustomer" }; null: no field
export function fieldPath(field) {
  if (!field) return null;
  const m = /^lines\[(\d+)\]\.(\w+)$/.exec(String(field));
  if (m) return { line: Number(m[1]), f: m[2] };
  if (/^lines\[(\d+)\]$/.test(String(field))) return { line: Number(/\d+/.exec(field)[0]), f: "" };
  return { line: null, f: String(field) };
}
// The text of an error answer: the quote's own texts (qt.err.<code>), else the field's (err.<code>.<field>), else
// the common ones; the field and detail added when they help
export function quoteErrorText(e) {
  if (!e) return t("err.generic");
  const p = fieldPath(e.field);
  const own = tOr("qt.err." + e.code, "");
  const base = own || errorMessage(e.code, p ? p.f : "");
  if (e.code === "quota_exhausted") return base + (e.detail ? ` (${e.detail})` : "");
  if (e.code === "stale_version" || e.code === "approval_required") return base;
  const where = p && p.line != null ? t("qt.err.atLine", { n: p.line + 1, f: tOr("qt.l." + p.f, p.f) }) : p ? tOr("qt.f." + p.f, "") : "";
  return where ? `${base} (${where})` : base;
}
// The plan's answer (403 upgrade_required / module_read_only / feature_unavailable, 409 quota_exhausted): a notice
// with a link to My plan on the feature; "" for another error
export const PLAN_CODES = ["upgrade_required", "module_read_only", "feature_unavailable", "quota_exhausted"];
export function planNoticeHtml(e) {
  if (!e || !PLAN_CODES.includes(e.code)) return "";
  const feature = e.code === "upgrade_required" && e.field && String(e.field).includes(".") ? e.field : FEATURE;
  const msg = e.code === "quota_exhausted" ? t("qt.plan.quota", { n: e.detail || "" }) : e.code === "upgrade_required" ? t("qt.plan.upgrade") : errorMessage(e.code);
  const link = e.code === "feature_unavailable" ? "" : ` <a class="btn small" href="#${planRoute(feature)}">${esc(t("qt.plan.open"))}</a>`;
  return `<div class="alert warn qt-plan" role="alert" data-plan-code="${esc(e.code)}"><span>${esc(msg)}</span>${link}</div>`;
}

export const statusLabel = (s) => tOr("qt.status." + s, s || "");
export const statusBadgeQ = (s) => (s ? `<span class="badge qt-${esc(s)}">${esc(statusLabel(s))}</span>` : "");
export const quoteTitle = (q) => (q && q.cQuoteNo ? `${q.cQuoteNo}${q.iCurrentRevision ? "-R" + q.iCurrentRevision : ""}` : "");

// ------------------------------------------------------------------ the editor's model
// The editor works on one flat record: the root's fields, the header of the current revision and its lines
export const HEADER_FIELDS = [
  "cCustomer", "cContactUid", "iOpportunity", "cCurrency", "cLang", "cReference", "dDate", "dValidUntil", "cBillTo",
  "cShipTo", "cPriceList", "cTermCode", "cDeliveryTerms", "cTermsText", "cCustomerNotes", "cNotes",
];
// (cPriceSource goes with them: whether the price was typed by hand, asked when the customer changes, decision 0050)
export const LINE_FIELDS = ["cLineType", "cProduct", "cDescription", "dQty", "cUOM", "dPrice", "dDiscountPct", "cTaxGroup"];
// The values the server computes on a line (shown, never sent back as typed)
export const LINE_COMPUTED = ["dNetPrice", "dAmount", "taxes", "cPriceSource"];
const str = (v) => (v == null ? "" : String(v));

export const newLine = (type = "product") => ({ cLineType: type, cProduct: "", cDescription: "", dQty: type === "product" || type === "service" ? "1" : "", cUOM: "", dPrice: "", dDiscountPct: "", cTaxGroup: "", dNetPrice: "", dAmount: "", taxes: [] });

// A new quote: from the URL (#/sales/quotes/new?customer=C-00001&opportunity=12&contact=<uid>: "create a quote" of
// a lead, QA-02) and the language of the documents, French by default (Bill 96)
export function blankModel(params) {
  const p = params || new URLSearchParams("");
  return {
    id: null, cQuoteNo: "", cStatus: "draft", iVersion: null, iCurrentRevision: 0, cSalesperson: (user && user.username) || "",
    cCustomer: p.get("customer") || "", cContactUid: p.get("contact") || "", iOpportunity: Number(p.get("opportunity")) || 0,
    cCurrency: "", cLang: "fr", cReference: "", dDate: localDate(), dValidUntil: "", cBillTo: "", cShipTo: "", cPriceList: "",
    cTermCode: "", cDeliveryTerms: "", cTermsText: "", cCustomerNotes: "", cNotes: "",
    lines: [newLine()], totals: emptyTotals(), revision: null, revisions: [],
  };
}
export const emptyTotals = () => ({ dSubTotal: "0.00", dDiscountTotal: "0.00", dTaxTotal: "0.00", dTotal: "0.00", taxes: [] });

// The GET payload -> the editor's model (root fields + "revision" header, totals and lines + "revisions")
export function modelOf(q) {
  const r = q.revision || {};
  const m = {
    id: q.id, cQuoteNo: str(q.cQuoteNo), cStatus: r.cStatus || q.cStatus || "draft", iVersion: q.iVersion,
    iCurrentRevision: q.iCurrentRevision || r.iRevision || 1, cSalesperson: str(q.cSalesperson), cTeam: str(q.cTeam),
    revision: r, revisions: q.revisions || [],
  };
  HEADER_FIELDS.forEach((f) => { m[f] = f in r ? r[f] : f in q ? q[f] : ""; });
  m.iOpportunity = Number(q.iOpportunity || 0);
  m.cLang = m.cLang || "fr";
  m.cPricedFor = m.cCustomer;
  m.lines = (r.lines || []).map((ln) => ({ ...newLine(ln.cLineType || "product"), ...ln, taxes: ln.taxes || [] }));
  m.totals = totalsOf(r);
  m.approval = approvalOf(r); // lApprovalRequired and dApprovalThreshold of the stored revision (the calc updates it)
  return m;
}
// The totals of a revision or of a calc answer: the server's amounts, never computed here
export function totalsOf(r) {
  const src = (r && (r.totals || r)) || {};
  const taxes = (src.taxes || r.taxes || []).map((x) => ({ code: x.cTaxCode || x.code || x.taxCode || "", label: x.cLabel || x.label || "", labelFR: x.cLabelFR || "", labelEN: x.cLabelEN || "", rate: str(x.dRate ?? x.rate), base: str(x.dBase ?? x.base), tax: str(x.dTax ?? x.tax) }));
  const pick = (k, alt) => str(src[k] ?? src[alt] ?? "0.00");
  return { dSubTotal: pick("dSubTotal", "subTotal"), dDiscountTotal: pick("dDiscountTotal", "discountTotal"), dTaxTotal: pick("dTaxTotal", "taxTotal"), dTotal: pick("dTotal", "total"), taxes };
}
// A line nobody filled (B-15: the empty line of a new quote): a product / service line with no product, text, price or
// discount (its quantity 1 or empty), or a section / note with no text. Save leaves it out instead of refusing it.
export function isBlankLine(ln) {
  if (!ln) return true;
  if (isTextLine(ln)) return !str(ln.cDescription).trim();
  return !str(ln.cProduct).trim() && !str(ln.cDescription).trim() && !str(ln.dPrice).trim() && !str(ln.dDiscountPct).trim()
    && ["", "1"].includes(str(ln.dQty).trim());
}
export const dropBlankLines = (lines) => (lines || []).filter((ln) => !isBlankLine(ln));

// The payment terms of the select (B-11): the company's terms (their name in the UI's language) then the codes typed on
// customers, each code once whatever its case; the quote's own code keeps its case so that it stays selected
export function termRows(rows, current) {
  const cur = str(current);
  const seen = new Set();
  const out = [];
  for (const r of rows || []) {
    const k = str(r && r.code).toUpperCase();
    if (!k || seen.has(k)) continue;
    seen.add(k);
    out.push(cur && k === cur.toUpperCase() ? { ...r, code: cur } : r);
  }
  return out;
}

// The lines as sent: their sequence, their own fields (id: an existing line)
export function linesPayload(lines) {
  return (lines || []).map((ln, i) => {
    const o = { iSeq: i + 1 };
    if (ln.id) o.id = ln.id;
    LINE_FIELDS.forEach((f) => { o[f] = str(ln[f]); });
    const source = ln._typedPrice ? "manual" : str(ln.cPriceSource);
    if (source && !isTextLine(ln)) o.cPriceSource = source;
    if (isTextLine(ln)) { o.dQty = ""; o.dPrice = ""; o.dDiscountPct = ""; o.cProduct = ""; o.cUOM = ""; o.cTaxGroup = ""; }
    return o;
  });
}
// The body of POST /quotes/calc: the header and the lines (lenient: the server answers totals and warnings)
export function calcPayload(m) {
  const body = {};
  HEADER_FIELDS.forEach((f) => { body[f] = f === "iOpportunity" ? Number(m[f] || 0) : str(m[f]); });
  if (m.id) body.id = m.id;
  if (m.cPricedFor) body.cPricedFor = m.cPricedFor; // the customer the prices of the lines were made for
  body.lines = linesPayload(m.lines);
  return body;
}
// The body of POST /quotes (new) or PUT /quotes/<id> (the current draft revision): with iVersion on a PUT
export function savePayload(m) {
  const body = calcPayload(m);
  delete body.id;
  if (m.id) body.iVersion = m.iVersion;
  return body;
}

// The answer of a calc put on the model. `sent`: the lines as they were when the calc was sent (the answer's line i
// is sent[i]). Only what the server computes is taken (net price, amount, taxes), and the values it resolved for a
// cell the user left empty (the price, discount, unit, description of a product, decision 0041 §3); a line removed
// or moved meanwhile is left alone, and so is a cell the user typed since.
export function applyCalc(m, res, sent) {
  if (!res) return m;
  m.totals = totalsOf(res);
  m.warnings = calcWarnings(res);
  m.approval = approvalOf(res);
  if (res.cCurrency) m.cCurrency = res.cCurrency;
  // another customer: the prices of the old one the server did not keep are replaced by its own (decision 0050)
  const released = new Set(((res.customerChange || {}).lines || []).filter((r) => r.cAction !== "kept").map((r) => r.iLine - 1));
  (res.lines || []).forEach((rl, i) => {
    const before = sent ? sent[i] : null;
    const ln = before ? m.lines.find((x) => x === before.ref) : m.lines[i];
    if (!ln) return;
    if (released.has(i)) {
      ["dPrice", "dDiscountPct"].forEach((f) => { if (!before || str(ln[f]) === str(before[f])) { ln[f] = ""; if (before) before[f] = ""; } });
      if (ln.dPrice === "") delete ln._typedPrice;
    }
    LINE_COMPUTED.forEach((f) => { if (f in rl) ln[f] = f === "taxes" ? rl.taxes || [] : str(rl[f]); });
    ["dPrice", "dDiscountPct", "cUOM", "cDescription", "cTaxGroup"].forEach((f) => {
      const was = before ? str(before[f]) : str(ln[f]);
      if (f in rl && was === "" && str(ln[f]) === "") ln[f] = str(rl[f]);
    });
  });
  return m;
}
// A snapshot of the lines sent with a calc: their cells, and the line object itself (ref) to find it again
export const snapshotLines = (lines) => (lines || []).map((ln) => ({ ...ln, ref: ln }));

// "unknown_ref: cTermCode (NET99)": the code, the field and the detail of a warning written by the server
function warningParts(w) {
  const p = /^(\w+): ([\w.[\]]+)(?: \((.*)\))?$/.exec(w);
  return p ? { code: p[1], field: p[2], detail: p[3] || "" } : { code: w, field: "", detail: "" };
}
// The warnings of a calc answer: [{ code, field, detail }] (texts or objects)
export function calcWarnings(res) {
  return ((res && res.warnings) || []).map((w) => (typeof w === "string" ? warningParts(w) : { code: w.error || w.code || "", field: w.field || "", detail: w.detail ?? "" }));
}
// The discount approval of a calc answer or a revision: { required, pct } (decision 0041 §4.4: held above the
// threshold, 15 % by default)
export function approvalOf(r) {
  if (!r) return { required: false, pct: "" };
  const required = !!(r.approvalRequired ?? r.lApprovalRequired ?? (r.cApprovalStatus === "required"));
  // the threshold: the revision's / calc's dApprovalThreshold (the setting), "" when approvals are off
  const pct = str(r.dApprovalThreshold ?? r.dApprovalPct ?? r.dDiscountApprovalPct ?? "");
  return { required, pct };
}
export const warningText = (w) => {
  const p = fieldPath(w.field);
  const base = tOr("qt.warn." + w.code, quoteErrorText({ code: w.code, field: "" }));
  const where = p && p.line != null ? " " + t("qt.err.atLine", { n: p.line + 1, f: tOr("qt.l." + p.f, p.f) }) : "";
  return base + where + (w.detail && typeof w.detail !== "object" ? ` — ${w.detail}` : "");
};
// The threshold of the "held" message: the revision's dApprovalThreshold, else a { threshold } detail, else 15. The
// detail of 409 approval_required is the quote's largest discount, not the threshold: it is not used here.
export function heldPct(e, m) {
  const a = m && m.approval && parseFloat(String(m.approval.pct).replace(",", "."));
  if (Number.isFinite(a)) return fmtPct(a);
  const d = e && (e.info ?? e.detail);
  const n = d && typeof d === "object" ? parseFloat(String(d.threshold ?? "").replace(",", ".")) : NaN;
  return Number.isFinite(n) ? fmtPct(n) : "15";
}
const fmtPct = (n) => new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA", { maximumFractionDigits: 2 }).format(n);
// A tax rate in the UI's language: "9.975 %" / "9,975 %" (B-08); a text that is not a number as it is
export function rateText(v) {
  const n = parseFloat(String(v ?? "").replace(",", "."));
  if (!Number.isFinite(n)) return str(v);
  return new Intl.NumberFormat(lang === "fr" ? "fr-CA" : "en-CA", { maximumFractionDigits: 4 }).format(n) + (lang === "fr" ? "\u00a0%" : " %");
}
// The name of a tax in the UI's language (B-08): the server's cLabelEN / cLabelFR ("GST" / "TPS"), else from its code
const SHORT_TAX = { TPS: ["TPS", "GST"], GST: ["TPS", "GST"], TVQ: ["TVQ", "QST"], QST: ["TVQ", "QST"], TVH: ["TVH", "HST"], HST: ["TVH", "HST"], TVP: ["TVP", "PST"], PST: ["TVP", "PST"] };
export function taxName(x) {
  const own = lang === "fr" ? x.labelFR : x.labelEN;
  if (own) return own;
  const known = SHORT_TAX[String(x.code || "").toUpperCase()];
  return known ? known[lang === "fr" ? 0 : 1] : x.label || x.code || "";
}

// Move a line (drag and drop, or the ↑ / ↓ buttons): a new array, the line at `from` now at `to`
export function moveLine(lines, from, to) {
  const out = [...lines];
  if (from < 0 || from >= out.length || to < 0 || to >= out.length || from === to) return out;
  const [x] = out.splice(from, 1);
  out.splice(to, 0, x);
  return out;
}

// What the current revision allows, by its status, the role and the approval (decision 0041 §4.2)
export function actionsOf(m, { held = false } = {}) {
  const s = m.cStatus;
  const saved = !!m.id;
  const approvalNeeded = held || (m.approval && m.approval.required);
  const neverSent = !(m.revisions || []).some((r) => r.dSent) && !(m.revision && m.revision.dSent);
  return {
    edit: (!saved && canDo("create")) || (saved && EDITABLE.includes(s) && canDo("edit")),
    submit: saved && s === "draft" && approvalNeeded && canDo("submit"),
    approve: saved && s === "pending" && canDo("approve"),
    reject: saved && s === "pending" && canDo("reject"),
    send: saved && (s === "approved" || (s === "draft" && !approvalNeeded)) && canDo("send"),
    accept: saved && s === "sent" && canDo("accept"),
    decline: saved && s === "sent" && canDo("decline"),
    revise: saved && ["pending", "approved", "sent", "declined", "expired"].includes(s) && canDo("revise"),
    preview: saved && ["draft", "pending", "approved"].includes(s),
    delete: saved && s === "draft" && neverSent && canDo("delete"),
  };
}

// ------------------------------------------------------------------ the dialogs' bodies (decision 0041 §4.5)
// Send: the contacts ticked (their cUid), the e-mails typed (comma / semicolon / space separated), or "mark as sent
// without e-mail" (manual: no recipient)
export function sendPayload(m, values, contacts) {
  const manual = !!values.manual;
  const recipients = [];
  if (!manual) {
    (contacts || []).forEach((c) => { if (values["c_" + c.cUid]) recipients.push({ contactUid: c.cUid }); });
    String(values.emails || "").split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean).forEach((email) => recipients.push({ email }));
  }
  return { revision: m.iCurrentRevision, iVersion: m.iVersion, recipients, templateCode: manual ? "" : values.templateCode || TEMPLATES[0], message: manual ? "" : String(values.message || ""), manual };
}
// null when the Send dialog may be sent, else { code, field } (err.<code>): a recipient is needed unless manual
export function sendProblem(values, contacts) {
  if (values.manual) return null;
  const ticked = (contacts || []).some((c) => values["c_" + c.cUid]);
  const emails = String(values.emails || "").split(/[\s,;]+/).filter(Boolean);
  if (!ticked && !emails.length) return { code: "no_recipient", field: "emails" };
  const bad = emails.find((x) => !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(x));
  return bad ? { code: "bad_email", field: "emails", detail: bad } : null;
}
// Manual accept: who accepted, when, and the evidence (a file uploaded first, or a note): one of the two is required
// (the server answers 422 required/evidence too)
export function acceptProblem(values, file) {
  if (!String(values.acceptedBy || "").trim()) return { field: "acceptedBy", code: "required" };
  if (!String(values.acceptedAt || "").trim()) return { field: "acceptedAt", code: "required" };
  if (!file && !String(values.evidenceNote || "").trim()) return { field: "evidenceNote", code: "evidence_required" };
  return null;
}
export function acceptPayload(m, values, attachmentId) {
  const body = { revision: m.iCurrentRevision, acceptedBy: String(values.acceptedBy || "").trim(), acceptedAt: String(values.acceptedAt || "").trim() };
  if (attachmentId != null && attachmentId !== "") body.evidenceAttachmentId = attachmentId;
  const note = String(values.evidenceNote || "").trim();
  if (note) body.evidenceNote = note;
  return body;
}

// ------------------------------------------------------------------ the parts of the editor drawn as HTML
export function totalsHtml(m) {
  const tt = m.totals || emptyTotals();
  const cur = m.cCurrency || "CAD";
  const taxes = tt.taxes.length
    ? tt.taxes.map((x) => `<tr><td>${esc(taxName(x))}${x.rate ? ` ${esc(rateText(x.rate))}` : ""}</td><td class="num">${esc(money(x.tax, cur))}</td></tr>`).join("")
    : `<tr><td>${esc(t("qt.tot.taxes"))}</td><td class="num">${esc(money(tt.dTaxTotal, cur))}</td></tr>`;
  return `<table aria-label="${esc(t("qt.tot.title"))}">
      <tr><td>${esc(t("qt.tot.discount"))}</td><td class="num">${esc(money(tt.dDiscountTotal, cur))}</td></tr>
      <tr><td>${esc(t("qt.tot.subTotal"))}</td><td class="num" data-total="sub">${esc(money(tt.dSubTotal, cur))}</td></tr>
      ${taxes}
      <tr class="grand"><td>${esc(t("qt.tot.total"))}</td><td class="num" data-total="total">${esc(money(tt.dTotal, cur))}</td></tr></table>`;
}
export function warningsHtml(m, { calcError = null, calcBusy = false } = {}) {
  const parts = [];
  if (calcBusy) parts.push(`<p class="help" role="status">${esc(t("qt.tot.calculating"))}</p>`);
  if (!m.cCustomer) parts.push(`<p class="help warn" role="status">${esc(t("qt.tot.customerFirst"))}</p>`);
  if (calcError) parts.push(`<p class="help warn" role="status">${esc(t("qt.tot.calcFailed"))}</p>`);
  if (m.approval && m.approval.required) parts.push(`<p class="help warn" data-held>${esc(t("qt.held", { pct: heldPct(null, m) }))}</p>`);
  (m.warnings || []).forEach((w) => parts.push(`<p class="help warn">${esc(warningText(w))}</p>`));
  parts.push(`<p class="help tax-note">${esc(t("qt.tot.help"))}</p>`);
  return parts.join("");
}

// The revision bar: R1, R2 … with their status; the stored PDF of each sent one (decision 0041 §4.3: kept, QA-08)
export function revisionsBarHtml(m) {
  const revs = (m.revisions || []).slice().sort((a, b) => a.iRevision - b.iRevision);
  if (!revs.length) return "";
  const items = revs.map((r) => {
    const cur = r.iRevision === m.iCurrentRevision;
    const pdf = r.hasPdf ? `<button type="button" class="btn small" data-pdf="${r.iRevision}" aria-label="${esc(t("qt.rev.pdfOf", { n: r.iRevision }))}">${icon("file", 14)} PDF</button>` : "";
    return `<li class="qt-rev ${cur ? "current" : ""}" ${cur ? 'aria-current="true"' : ""}><b>R${esc(r.iRevision)}</b> ${statusBadgeQ(r.cStatus)}
      ${r.dTotal != null && r.dTotal !== "" ? `<span class="muted">${esc(money(r.dTotal, m.cCurrency || "CAD"))}</span>` : ""}
      ${r.dSent ? `<span class="muted">${esc(t("qt.rev.sentOn", { d: String(r.dSent).slice(0, 10) }))}</span>` : ""}${pdf}</li>`;
  }).join("");
  return `<nav class="card qt-revs" aria-label="${esc(t("qt.rev.title"))}"><ol>${items}</ol></nav>`;
}

// The approval panel: its state, who approved, the reason of a rejection
export function approvalHtml(m) {
  const r = m.revision || {};
  const st = r.cApprovalStatus || (m.cStatus === "pending" ? "pending" : "");
  if (!st || st === "not_required") return m.approval && m.approval.required ? `<p class="help warn">${esc(t("qt.held", { pct: heldPct(null, m) }))}</p>` : `<p class="muted">${esc(t("qt.appr.notRequired"))}</p>`;
  const who = r.cApprovedBy ? ` · ${esc(r.cApprovedBy)}${r.dApproved ? " · " + esc(fmtStamp(r.dApproved)) : ""}` : "";
  return `<p><span class="badge qt-appr-${esc(st)}">${esc(tOr("qt.appr." + st, st))}</span>${who}</p>${r.cRejectReason ? `<p class="help">${esc(t("qt.appr.reason", { r: r.cRejectReason }))}</p>` : ""}`;
}

// The events of the quote (sent, viewed, accepted, approval…), newest first
export const eventItems = (r) => (Array.isArray(r) ? r : r && Array.isArray(r.items) ? r.items : []);
export function eventsHtml(events) {
  const at = (ev) => String(ev.dAt || ev.createdAt || ev.dCreated || "");
  const list = eventItems(events).slice().sort((a, b) => at(b).localeCompare(at(a)));
  if (!list.length) return `<p class="muted">${esc(t("qt.ev.none"))}</p>`;
  return `<ol class="qt-events">${list.map((ev) => {
    const kind = ev.kind || ev.cKind || "";
    const when = at(ev);
    // the server's detail is an object ({ reason }, { pdfSha256, ... }): only a reason is shown
    const d = ev.detail && typeof ev.detail === "object" ? ev.detail.reason || "" : ev.detail || "";
    const note = d || ev.reason || "";
    const actor = ev.actor || ev.cActor || "";
    const rev = ev.iRevision || ev.revision;
    const rec = Array.isArray(ev.recipients) && ev.recipients.length ? ev.recipients.map((x) => (typeof x === "string" ? x : x.email || x.name || x.contactUid || "")).filter(Boolean).join(", ") : "";
    return `<li><div class="crm-tl-head">${icon(kind === "sent" ? "arrow-right" : kind === "accepted" ? "check" : "timer", 14)} <b>${esc(tOr("qt.ev." + kind, kind))}</b>
      ${rev ? `<span class="badge off">R${esc(rev)}</span>` : ""}<span class="muted">${esc(fmtStamp(when))}${actor ? " · " + esc(actor) : ""}</span></div>
      ${rec ? `<div class="muted">${esc(t("qt.ev.to", { r: rec }))}</div>` : ""}${note ? `<div class="crm-tl-body">${esc(note)}</div>` : ""}</li>`;
  }).join("")}</ol>`;
}

// ------------------------------------------------------------------ the list
export const listFilters = keptState(() => ({ status: "", customer: "", salesperson: "", q: "", sort: "-dCreated", page: 1, size: 25 }));
// the sorts of GET /quotes (powererp/modules/sales/quotes_repository.py SORTS)
export const SORTS = ["-dCreated", "dCreated", "-cQuoteNo", "cQuoteNo", "cCustomer", "cStatus"];
export const VIEW_FILTERS = ["status", "customer", "salesperson", "q"];
export const viewState = keptState(() => ({ views: null, error: null, current: null, off: false, applied: false }));

export function listQuery(f = listFilters) {
  return ["status", "customer", "salesperson", "q", "sort", "page", "size"].filter((k) => f[k] !== "" && f[k] != null).map((k) => `${k}=${enc(f[k])}`).join("&");
}
// A list answer: { items, total } (or a plain array)
export const listOf = (r) => (Array.isArray(r) ? { items: r, total: r.length } : { items: (r && r.items) || [], total: (r && (r.total ?? (r.items || []).length)) || 0 });
// The body of a saved view of the list (POST / PUT /saved-views)
export function viewBody(values, f = listFilters) {
  const filters = { mode: "list" };
  VIEW_FILTERS.forEach((k) => { if (f[k] !== "" && f[k] != null) filters[k] = f[k]; });
  const body = { screen: SCREEN, name: String(values.name || "").trim(), isDefault: !!values.isDefault, filters, sort: f.sort || "", columns: [] };
  if ("shared" in values) body.shared = !!values.shared;
  return body;
}
export function applyView(v, f = listFilters) {
  const vf = (v && v.filters) || {};
  VIEW_FILTERS.forEach((k) => { f[k] = vf[k] ?? ""; });
  f.sort = (v && v.sort) || "-dCreated";
  f.page = 1;
}
async function loadViews() {
  if (viewState.off) return;
  try {
    viewState.views = listOf(await api(`${VIEWS_API}?screen=${enc(SCREEN)}`)).items;
    viewState.error = null;
  } catch (e) {
    // no saved views for this role (403), or the screen is not registered on this server (422): no selector
    if (e && (e.status === 403 || e.status === 422 || e.status === 404)) { viewState.off = true; viewState.views = []; viewState.error = null; return; }
    viewState.error = e;
  }
}

export function quotesListView() {
  let data = null, error = null, loading = false, seq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  const f = listFilters;
  return {
    async load() {
      const n = ++seq;
      loading = true;
      try {
        if (!viewState.views && !viewState.off) await loadViews();
        if (!viewState.applied && viewState.views) {
          viewState.applied = true;
          const d = viewState.views.find((v) => v.isDefault && v.mine) || viewState.views.find((v) => v.isDefault);
          if (d) { viewState.current = d; applyView(d, f); }
        }
        const r = await api(`${QAPI}?${listQuery(f)}`);
        if (n !== seq || !live()) return false;
        data = listOf(r);
        error = null;
      } catch (e) {
        if (n !== seq || !live()) return false;
        error = e;
      }
      loading = false;
      return true;
    },
    render() {
      if (!live()) return;
      const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(v) === String(cur) ? "selected" : ""}>${esc(l)}</option>`;
      const mine = !!f.salesperson && user && f.salesperson.toLowerCase() === String(user.username || "").toLowerCase();
      const views = viewState.off ? "" : viewsBarHtml({ views: viewState.views, mode: "list", current: viewState.current, error: viewState.error, canShare: can(SCREEN, "edit_shared_views") });
      const filters = `<div class="toolbar qt-filters">
        <div class="search-box">${icon("search", 16)}<input type="search" id="qtQ" data-help-f="search" aria-label="${esc(t("qt.list.search"))}" placeholder="${esc(t("qt.list.search"))}" value="${esc(f.q)}"></div>
        <select id="qtFStatus" data-help-f="status" aria-label="${esc(t("qt.f.cStatus"))}">${opt("", t("qt.f.cStatus") + colon() + " " + t("common.all"), f.status)}${STATUSES.map((s) => opt(s, statusLabel(s), f.status)).join("")}</select>
        <input type="text" id="qtFCustomer" data-help-f="customer" list="qtCustomerList" aria-label="${esc(t("qt.f.cCustomer"))}" placeholder="${esc(t("qt.f.cCustomer"))}" value="${esc(f.customer)}" autocomplete="off">
        <datalist id="qtCustomerList"></datalist>
        <input type="text" id="qtFSales" data-help-f="salesperson" aria-label="${esc(t("qt.f.cSalesperson"))}" placeholder="${esc(t("qt.f.cSalesperson"))}" value="${esc(f.salesperson)}" autocomplete="off">
        <button type="button" class="btn small ${mine ? "on" : ""}" id="qtMine" aria-pressed="${mine}">${esc(t("qt.list.mine"))}</button>
        <select id="qtSort" data-help-f="sort" aria-label="${esc(t("common.sortBy"))}">${SORTS.map((s) => opt(s, t("qt.sort." + s), f.sort)).join("")}</select>
        ${views}
        <span class="count" role="status">${loading ? esc(t("common.loading")) : data ? esc(t("common.records", { n: fmtInt(data.total) })) : ""}</span></div>`;
      let body;
      const plan = error ? planNoticeHtml(error) : "";
      if (error) body = plan ? `<div class="card-body">${plan}</div>` : `<div class="empty" role="alert"><p>${esc(quoteErrorText(error))}</p><button type="button" class="btn primary" id="qtRetry">${icon("rotate", 16)} ${esc(t("qt.retry"))}</button></div>`;
      else if (!data.items.length) {
        const filtered = VIEW_FILTERS.some((k) => f[k]);
        body = `<div class="empty"><p>${esc(t(filtered ? "qt.list.noneFound" : "qt.list.none"))}</p>${!filtered && canDo("create") ? `<a class="btn primary" href="#${ROUTE}/new">${icon("plus", 16)} ${esc(t("qt.list.first"))}</a>` : ""}</div>`;
      } else {
        const th = (l, cls = "") => `<th class="${cls}" scope="col">${esc(t(l))}</th>`;
        const td = (l, v, cls = "") => `<td class="${cls}" data-label="${esc(t(l))}">${v}</td>`;
        const rows = data.items.map((r) => `<tr class="clickable" data-href="#${ROUTE}/${enc(r.id)}">
          ${td("qt.f.cQuoteNo", `<a href="#${ROUTE}/${enc(r.id)}">${esc(quoteTitle(r) || "#" + r.id)}</a>`)}
          ${td("qt.f.cCustomer", `<b>${esc(r.cCustomerName || r.cCustomer || "")}</b>${r.cCustomerName ? `<div class="muted">${esc(r.cCustomer)}</div>` : ""}`)}
          ${td("qt.f.cSalesperson", esc(r.cSalesperson || "—"))}
          ${td("qt.f.dDate", esc(String(r.dDate || r.dCreated || "").slice(0, 10)))}
          ${td("qt.f.dValidUntil", esc(r.dValidUntil || ""))}
          ${td("qt.tot.total", esc(r.dTotal != null && r.dTotal !== "" ? money(r.dTotal, r.cCurrency || "CAD") : ""), "num")}
          ${td("qt.f.cStatus", statusBadgeQ(r.cStatus))}</tr>`).join("");
        body = `<div class="table-wrap"><table class="grid qt-table"><thead><tr>${th("qt.f.cQuoteNo")}${th("qt.f.cCustomer")}${th("qt.f.cSalesperson")}${th("qt.f.dDate")}${th("qt.f.dValidUntil")}${th("qt.tot.total", "num")}${th("qt.f.cStatus")}</tr></thead><tbody>${rows}</tbody></table></div>
          ${pagerHtml(f.page, Math.max(1, Math.ceil(data.total / f.size)))}`;
      }
      const newBtn = canDo("create") ? `<a class="btn primary" href="#${ROUTE}/new">${icon("plus", 16)} ${esc(t("common.new"))}</a>` : "";
      $("#view").innerHTML = pageHead(t("qt.title"), t("qt.subtitle"), helpButtonOf(SCREEN) + newBtn) + `<div class="card">${filters}${body}</div>`;
      decorateScreen(SCREEN);
      this.bind();
    },
    bind() {
      const reload = async (keep) => {
        loading = true;
        if (!(await this.load())) return;
        this.render();
        const el = keep ? $(keep) : null;
        if (el) { el.focus(); if (el.tagName === "INPUT" && el.setSelectionRange) el.setSelectionRange(el.value.length, el.value.length); }
      };
      const on = (sel, type, fn) => { const el = $(sel); if (el) el.addEventListener(type, fn); };
      on("#qtRetry", "click", () => reload());
      on("#qtFStatus", "change", (e) => { f.status = e.target.value; f.page = 1; reload("#qtFStatus"); });
      on("#qtSort", "change", (e) => { f.sort = e.target.value; f.page = 1; reload("#qtSort"); });
      on("#qtQ", "input", (e) => debounce(() => { f.q = e.target.value; f.page = 1; reload("#qtQ"); }, 350));
      on("#qtFCustomer", "input", (e) => debounce(() => { f.customer = e.target.value.trim(); f.page = 1; reload("#qtFCustomer"); }, 450));
      on("#qtFSales", "input", (e) => debounce(() => { f.salesperson = e.target.value.trim(); f.page = 1; reload("#qtFSales"); }, 450));
      on("#qtMine", "click", () => { const me = user ? user.username : ""; f.salesperson = f.salesperson === me ? "" : me; f.page = 1; reload("#qtMine"); });
      lookupRows("customers").then((rows) => { const dl = $("#qtCustomerList"); if (dl && live()) dl.innerHTML = rows.map((r) => `<option value="${esc(r.code)}">${esc(r.label || "")}</option>`).join(""); });
      bindPager($("#view"), f.page, (p) => { f.page = p; reload(); });
      $$("tr[data-href]").forEach((tr) => tr.addEventListener("click", (e) => { if (!e.target.closest("a")) location.hash = tr.dataset.href; }));
      // the saved views (the generic selector of decision 0041 §2.3)
      on("#crmViewsRetry", "click", async () => { await loadViews(); this.render(); });
      on("#crmView", "change", (e) => {
        const v = (viewState.views || []).find((x) => String(x.id) === e.target.value) || null;
        viewState.current = v;
        if (v) applyView(v, f);
        reload("#crmView");
      });
      const save = async (view) => {
        const fields = [
          { id: "name", label: t("crm.views.name"), value: view ? view.name : "", required: true },
          { id: "isDefault", label: t("crm.views.isDefault"), type: "checkbox", value: view ? view.isDefault : false },
        ];
        if (can(SCREEN, "edit_shared_views")) fields.push({ id: "shared", label: t("crm.views.shared"), type: "checkbox", value: view ? view.shared : false });
        const r = await formDialog({
          title: t(view ? "crm.views.updateTitle" : "crm.views.saveTitle"), ok: t("common.save"), text: t("qt.views.text"), fields,
          submit: (values) => api(view ? `${VIEWS_API}/${view.id}` : VIEWS_API, { method: view ? "PUT" : "POST", body: viewBody(values, f) }),
        });
        if (!r) return;
        toast(t("crm.views.saved", { n: r.name }), "success");
        viewState.current = r;
        await loadViews();
        this.render();
      };
      on("#crmViewSave", "click", () => save(null));
      on("#crmViewUpdate", "click", () => save(viewState.current));
      on("#crmViewDelete", "click", async () => {
        const v = viewState.current;
        if (!v || !(await confirmDialog({ title: t("crm.views.deleteOne", { n: v.name }), text: t("crm.views.deleteAsk", { n: v.name }), ok: t("common.delete"), danger: true }))) return;
        try {
          await api(`${VIEWS_API}/${v.id}`, { method: "DELETE" });
          viewState.current = null;
          await loadViews();
          toast(t("crm.views.deleted"), "success");
          this.render();
        } catch (e) { toast(quoteErrorText(e), "error", 5000); }
      });
    },
  };
}
