/* PowerERP: Sales > Quotes > one quote (decision 0041 §4, wave W3 task Q4): #/sales/quotes/<id>, #/sales/quotes/new
   (?customer= &opportunity= &contact=: a quote made from a lead, QA-02).
   - Header: the customer (its currency, language, price list, terms and main contact come with it), the contact, the
     language of the documents (French by default, Bill 96), the validity, the price list, the terms.
   - Lines: product / service lines (product, quantity, unit, price, discount %, tax group), section and note lines
     (a text only); reordered by drag and drop or the ↑ / ↓ buttons. The totals are the server's: every change posts
     the quote to POST /api/v1/quotes/calc (debounced) and shows its totals and warnings; no tax is computed here.
   - Save: POST /quotes (the first save gives the number and uses the Free plan's monthly quota: 409 quota_exhausted)
     or PUT /quotes/<id> with iVersion (409 stale_version: the quote changed meanwhile, reload it). A 422 is shown on
     its field ("lines[0].dQty": the cell of line 1); what was typed is kept.
   - Revisions R1, R2 … with their status and their stored PDF; Revise makes the next one (the links of the old one are
     revoked); a draft PDF preview (watermarked, not stored).
   - Approval: Submit / Approve / Reject (a reason). Send answers 409 approval_required when a discount is above the
     threshold (15 %): "held" until a manager approves (decision 0041 §4.4, QA-07).
   - Send (recipients from the customer's contacts or typed e-mails, template, message, or "mark as sent without
     e-mail"), Accept by hand (who, when, the evidence: a file through the attachments API or a note), Decline (a
     reason). Every action is a POST with an Idempotency-Key (one per dialog opened).
   - The events of the quote (sent, viewed, accepted …). */
import { $, $$, API, api, contextHeaders, decimalShown, enc, esc, localDate, money, renderKeepingFocus, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupOptions, lookupRows } from "../lookups.js";
import { can, debouncer, navGuard } from "../state.js";
import { pageHead } from "../views.js";
import { confirmDialog, formDialog } from "./crm-dialog.js";
import { customerChangeHtml, customerChangeText, headerOf, withHeader } from "./customer-change.js";
import { errorMessage } from "./form.js";
import {
  LINE_TYPES, PLAN_CODES, QAPI, ROUTE, SCREEN, TEMPLATES, acceptPayload, acceptProblem, actionsOf, applyCalc, approvalHtml,
  blankModel, calcPayload, colon, dropBlankLines, eventsHtml, fieldPath, heldPct, isTextLine, modelOf, moveLine, newIdempotencyKey, newLine,
  termRows,
  planNoticeHtml, quoteAction, quoteErrorText, quoteTitle, revisionsBarHtml, savePayload, sendPayload, sendProblem,
  snapshotLines, statusBadgeQ, totalsHtml, warningsHtml,
} from "./quotes.js";

// The cells of a line that change its price or taxes: a change posts the quote to calc
const CALC_FIELDS = ["cLineType", "cProduct", "dQty", "cUOM", "dPrice", "dDiscountPct", "cTaxGroup"];
const CALC_HEADER = ["cCustomer", "cCurrency", "cLang", "dDate", "cPriceList", "cShipTo", "cBillTo"];
export const CALC_DELAY = 400;
// The evidence of a manual acceptance: a file of the quote (POST /api/v1/quotes/<id>/attachments, multipart "file",
// 201 -> { id, cFilename, ... }; stored in record_attachments, decision 0039 §2.1)
export const ATTACH_API = (id) => `${QAPI}/${enc(id)}/attachments`;

const blankErr = (e) => Object.assign(new Error(e.code), e);

// A file fetched with the tab's company / branch (a PDF): the bytes, or the API's error thrown as api() does
async function fetchBlob(path, init = {}) {
  const res = await fetch(API + path, { ...init, headers: Object.assign({ "X-Requested-With": "PowerERP" }, contextHeaders(), init.headers || {}) });
  if (!res.ok) {
    let data = null;
    try { data = await res.json(); } catch (e) { /* no body */ }
    throw blankErr({ code: (data && data.error) || "generic", field: data && data.field, detail: data && data.detail, info: data && data.detail, status: res.status });
  }
  return res;
}
// Open a PDF of the API in a new tab (the stored one of a revision, or the draft preview)
export async function openPdf(path) {
  try {
    const blob = await (await fetchBlob(path)).blob();
    const url = URL.createObjectURL(blob);
    const w = window.open(url, "_blank");
    if (!w) toast(t("qt.pdf.blocked"), "error", 5000);
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    toast(quoteErrorText(e), "error", 5000);
  }
}
// Upload an evidence file: its attachment id
export async function uploadEvidence(id, file) {
  const fd = new FormData();
  fd.append("file", file, file.name);
  const res = await fetchBlob(ATTACH_API(id), { method: "POST", body: fd });
  const data = await res.json();
  const v = data && (data.id ?? data.iId ?? (data.attachment && data.attachment.id));
  if (v == null) throw blankErr({ code: "generic", status: 500 });
  return v;
}

export function quoteEditorView(id, params) {
  const live = navGuard();
  const calcLater = debouncer(live);
  const isNew = id == null;
  let m = null; // the model (quotes.js modelOf / blankModel)
  let error = null; // the load failed
  let events = null, eventsError = null;
  let contacts = []; // the customer's contacts (the Send dialog, the contact field)
  let rows = { products: [], taxgroups: [], priceLists: [], terms: [], customers: [] };
  const units = {}; // product -> its units (lookup product_uoms)
  let errors = {}; // "cCustomer" / "lines.0.dQty" -> error code (a 422)
  let alertHtml = ""; // the notice on top: plan, stale version, held, an error
  let held = false; // the last Send answered 409 approval_required
  let busy = false;
  let calcSeq = 0, calcBusy = false, calcError = null;
  let dragFrom = null;
  let shownCustomer = null; // the customer whose defaults the header shows
  let headerBefore = null; // the header of the old customer, until a calculation answers
  let createTry = null; // the first save sent: { body, key }, the same key while the same quote is sent again
  const retryKeys = {}; // action -> the key of an attempt whose answer never came
  const evidenceIds = new WeakMap(); // a file already uploaded -> its attachment id (a retried accept)

  const locked = () => !actionsOf(m, { held }).edit;
  const errOf = (k) => errors[k];
  // no role="alert": the toast says the error aloud (showError, save), and the field that has it gets the focus
  const errSpan = (k, id2) => (errOf(k) ? `<span class="err" id="${id2}_e">${esc(errorMessage(errOf(k), k.split(".").pop()))}</span>` : `<span class="err" id="${id2}_e"></span>`);

  async function loadCustomer(code, apply) {
    if (!code) { contacts = []; return null; }
    try {
      const c = await api(`customers/${enc(code)}`);
      contacts = (c && c.contacts) || [];
      if (apply && c) {
        m.cCustomer = c.cCode || code;
        m.cCurrency = c.cCurrency || m.cCurrency || "";
        m.cLang = c.cLang || "fr";
        m.cPriceList = c.cPriceList || "";
        m.cTermCode = c.cTermCode || "";
        m.cBillTo = "";
        m.cShipTo = "";
        const main = contacts.find((x) => x.lPrimary) || contacts.find((x) => x.lBilling) || contacts[0];
        if (!m.cContactUid || !contacts.some((x) => x.cUid === m.cContactUid)) m.cContactUid = main ? main.cUid : "";
      }
      return c;
    } catch (e) {
      contacts = [];
      return null;
    }
  }
  async function loadEvents() {
    if (!m || !m.id) return;
    try { events = await api(`${QAPI}/${enc(m.id)}/events`); eventsError = null; } catch (e) { eventsError = e; }
  }
  async function fetchQuote() {
    const q = await api(`${QAPI}/${enc(id)}`);
    m = modelOf(q);
    errors = {};
  }

  const view = {
    async load() {
      try {
        const [products, taxgroups, priceLists, terms, customerTerms, customers] = await Promise.all([
          lookupRows("sellable_products"), lookupRows("taxgroups"), lookupRows("price_lists"), lookupRows("payment_terms").catch(() => []),
          lookupRows("customer_terms"), lookupRows("customers"),
        ]);
        // the payment terms in the UI's language first (B-11), then the codes typed on customers only
        rows = { products, taxgroups, priceLists, terms: [...terms, ...customerTerms], customers };
        if (isNew) {
          m = blankModel(params);
          if (m.cCustomer) await loadCustomer(m.cCustomer, true);
        } else {
          await fetchQuote();
          await Promise.all([loadCustomer(m.cCustomer, false), loadEvents()]);
        }
        shownCustomer = m.cCustomer;
        if (!live()) return false;
        error = null;
      } catch (e) {
        if (!live()) return false;
        error = e;
      }
      return true;
    },
    render() {
      if (!live()) return;
      if (error) {
        const plan = planNoticeHtml(error);
        $("#view").innerHTML = pageHead(t("qt.one"), "", `<a class="btn" href="#${ROUTE}">${icon("arrow-left", 16)} ${esc(t("common.back"))}</a>`)
          + `<div class="card"><div class="card-body">${plan || `<div class="empty" role="alert"><p>${esc(quoteErrorText(error))}</p><button type="button" class="btn primary" id="qtRetry">${icon("rotate", 16)} ${esc(t("qt.retry"))}</button></div>`}</div></div>`;
        const r = $("#qtRetry");
        if (r) r.addEventListener("click", async () => { if (await view.load()) view.render(); });
        return;
      }
      const acts = actionsOf(m, { held });
      const ro = locked() || busy;
      const title = isNew ? t("qt.new") : `${t("qt.one")} ${quoteTitle(m)}`;
      const headBtns = [
        acts.preview ? `<button type="button" class="btn" id="qtPreview">${icon("file", 16)} ${esc(t("qt.pdf.preview"))}</button>` : "",
        acts.revise ? `<button type="button" class="btn" id="qtRevise" data-act>${icon("pen", 16)} ${esc(t("qt.act.revise"))}</button>` : "",
        acts.decline ? `<button type="button" class="btn" id="qtDecline" data-act>${esc(t("qt.act.decline"))}</button>` : "",
        acts.accept ? `<button type="button" class="btn" id="qtAccept" data-act>${icon("check", 16)} ${esc(t("qt.act.accept"))}</button>` : "",
        acts.send ? `<button type="button" class="btn primary" id="qtSend" data-act>${icon("arrow-right", 16)} ${esc(t("qt.act.send"))}</button>` : "",
      ].join("");
      const crumbs = `<a href="#${ROUTE}">${esc(t("qt.title"))}</a>`;
      const head = pageHead(title, isNew ? t("qt.newSub") : "", helpButtonOf(SCREEN) + (isNew ? "" : statusBadgeQ(m.cStatus)) + headBtns, crumbs);
      const field = (f, label, inner, span = "", req = false) => `<div class="field ${span} ${errOf(f) ? "invalid" : ""}"><label for="qt_${f}">${esc(t(label))}${req ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>${inner}${errSpan(f, "qt_" + f)}</div>`;
      const dis = ro ? "disabled" : "";
      const inputAttrs = (f) => `id="qt_${f}" data-hf="${f}" data-help-f="${f}" aria-describedby="qt_${f}_e" ${errOf(f) ? 'aria-invalid="true"' : ""} ${dis}`;
      const text = (f, type = "text") => `<input type="${type}" ${inputAttrs(f)} value="${esc(m[f] || "")}" autocomplete="off">`;
      const area = (f) => `<textarea ${inputAttrs(f)} rows="3">${esc(m[f] || "")}</textarea>`;
      const select = (f, list) => `<select ${inputAttrs(f)}>${lookupOptions(list, m[f])}</select>`;
      const contactOpts = [{ code: "", label: "" }, ...contacts.map((c) => ({ code: c.cUid, label: [c.cName, c.cEmail].filter(Boolean).join(" · ") }))];
      const meta = [
        m.cSalesperson ? `${esc(t("qt.f.cSalesperson") + colon())} <b>${esc(m.cSalesperson)}</b>` : "",
        m.iOpportunity ? `${esc(t("qt.f.iOpportunity") + colon())} ${can("crm.pipeline") ? `<a href="#/crm/pipeline/${enc(m.iOpportunity)}">#${esc(m.iOpportunity)}</a>` : "#" + esc(m.iOpportunity)}` : "",
      ].filter(Boolean).join(" · ");
      const header = `<div class="card" id="qtHeader"><div class="card-head"><h2>${esc(t("qt.sec.header"))}</h2>${meta ? `<span class="help muted">${meta}</span>` : ""}</div><div class="card-body"><div class="form-grid">
        ${field("cCustomer", "qt.f.cCustomer", `<input type="text" ${inputAttrs("cCustomer")} list="qtCustomers" value="${esc(m.cCustomer)}" autocomplete="off" aria-required="true"><datalist id="qtCustomers">${rows.customers.map((r) => `<option value="${esc(r.code)}">${esc(r.label || "")}</option>`).join("")}</datalist>`, "span-2", true)}
        ${field("cContactUid", "qt.f.cContactUid", `<select ${inputAttrs("cContactUid")}>${contactOpts.map((o) => `<option value="${esc(o.code)}" ${o.code === m.cContactUid ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`, "span-2")}
        ${field("cCurrency", "qt.f.cCurrency", `<input type="text" id="qt_cCurrency" data-help-f="cCurrency" value="${esc(m.cCurrency || "")}" readonly aria-describedby="qt_cCurrency_h"><span class="help" id="qt_cCurrency_h">${esc(t("qt.f.cCurrency.help"))}</span>`)}
        ${field("cLang", "qt.f.cLang", `<select ${inputAttrs("cLang")}>${["fr", "en"].map((l) => `<option value="${l}" ${m.cLang === l ? "selected" : ""}>${esc(t("qt.lang." + l))}</option>`).join("")}</select>`)}
        ${field("dDate", "qt.f.dDate", text("dDate", "date"))}
        ${field("dValidUntil", "qt.f.dValidUntil", text("dValidUntil", "date"))}
        ${field("cPriceList", "qt.f.cPriceList", select("cPriceList", rows.priceLists))}
        ${field("cReference", "qt.f.cReference", text("cReference"))}
        ${field("cBillTo", "qt.f.cBillTo", `<select ${inputAttrs("cBillTo")} data-addr></select>`)}
        ${field("cShipTo", "qt.f.cShipTo", `<select ${inputAttrs("cShipTo")} data-addr></select>`)}
        </div></div></div>`;
      const lines = linesCardHtml(ro);
      const terms = `<div class="card" id="qtTerms"><div class="card-head"><h2>${esc(t("qt.sec.terms"))}</h2></div><div class="card-body"><div class="form-grid">
        ${field("cTermCode", "qt.f.cTermCode", `<select ${inputAttrs("cTermCode")}>${lookupOptions(termRows(rows.terms, m.cTermCode), m.cTermCode)}</select>`, "span-2")}
        ${field("cDeliveryTerms", "qt.f.cDeliveryTerms", text("cDeliveryTerms"), "span-2")}
        ${field("cTermsText", "qt.f.cTermsText", area("cTermsText"), "span-4")}
        ${field("cCustomerNotes", "qt.f.cCustomerNotes", area("cCustomerNotes"), "span-2")}
        ${field("cNotes", "qt.f.cNotes", area("cNotes"), "span-2")}
        </div></div></div>`;
      const approvalCard = isNew ? "" : `<div class="card" id="qtApproval"><div class="card-head"><h2>${esc(t("qt.sec.approval"))}</h2></div>
        <div class="card-body">${approvalHtml(m)}</div>
        ${acts.submit || acts.approve || acts.reject ? `<div class="card-actions"><span class="card-actions-gap"></span>
          ${acts.reject ? `<button type="button" class="btn danger" id="qtReject" data-act>${esc(t("qt.act.reject"))}</button>` : ""}
          ${acts.approve ? `<button type="button" class="btn primary" id="qtApprove" data-act>${esc(t("qt.act.approve"))}</button>` : ""}
          ${acts.submit ? `<button type="button" class="btn primary" id="qtSubmit" data-act>${esc(t("qt.act.submit"))}</button>` : ""}</div>` : ""}</div>`;
      const outcome = outcomeHtml();
      const eventsCard = isNew ? "" : `<div class="card" id="qtEventsCard"><div class="card-head"><h2>${esc(t("qt.sec.events"))}</h2></div><div class="card-body" id="qtEvents">
        ${eventsError ? `<p class="help warn" role="alert">${esc(quoteErrorText(eventsError))}</p><button type="button" class="btn small" id="qtEventsRetry">${esc(t("qt.retry"))}</button>` : events ? eventsHtml(events) : `<p class="muted">${esc(t("common.loading"))}</p>`}</div></div>`;
      const bar = ro && !busy ? `<div class="form-bar"><span class="form-bar-gap"></span><a class="btn" href="#${ROUTE}">${icon("arrow-left", 16)} ${esc(t("common.back"))}</a></div>`
        : `<div class="form-bar">${acts.delete ? `<button type="button" class="btn danger" id="qtDelete" ${busy ? "disabled" : ""}>${icon("trash", 16)} ${esc(t("common.delete"))}</button>` : ""}
          <span class="form-bar-gap"></span><a class="btn" href="#${ROUTE}">${esc(t("common.cancel"))}</a>
          <button type="button" class="btn primary" id="qtSave" ${busy ? "disabled aria-busy=\"true\"" : ""}>${icon("check", 16)} ${esc(t("common.save"))}</button></div>`;
      $("#view").innerHTML = head + `<div id="qtAlert" aria-live="polite">${alertHtml}</div>` + revisionsBarHtml(m) + header + lines + terms
        + (isNew ? "" : `<div class="qt-side">${approvalCard}${outcome}${eventsCard}</div>`) + bar;
      decorateScreen(SCREEN);
      bind();
      fillAddresses();
      (m.lines || []).forEach((ln, i) => fillUnits(i));
    },
  };

  // The outcome of a sent revision: accepted (by whom, how), declined (why), expired
  function outcomeHtml() {
    const r = m.revision || {};
    if (!r.dAccepted && !r.dDeclined && !r.dExpired) return "";
    const parts = [];
    if (r.dAccepted) parts.push(`<p>${esc(t("qt.out.accepted", { who: r.cAcceptedBy || "", d: String(r.dAccepted).slice(0, 10), how: t("qt.out.method." + (r.cAcceptMethod || "manual")) }))}</p>`);
    if (r.dDeclined) parts.push(`<p>${esc(t("qt.out.declined", { d: String(r.dDeclined).slice(0, 10) }))}${r.cDeclineReason ? ` — ${esc(r.cDeclineReason)}` : ""}</p>`);
    if (r.dExpired) parts.push(`<p>${esc(t("qt.out.expired", { d: String(r.dExpired).slice(0, 10) }))}</p>`);
    return `<div class="card"><div class="card-head"><h2>${esc(t("qt.sec.outcome"))}</h2></div><div class="card-body">${parts.join("")}</div></div>`;
  }

  // ---------------------------------------------------------------- the lines
  function linesCardHtml(ro) {
    const cols = ["cLineType", "cProduct", "cDescription", "dQty", "cUOM", "dPrice", "dDiscountPct", "cTaxGroup", "dNetPrice", "dAmount"];
    const W = { cLineType: "w-md", cProduct: "w-prod", cDescription: "w-desc", dQty: "w-xs", cUOM: "w-code", dPrice: "w-sm", dDiscountPct: "w-xs", cTaxGroup: "w-code", dNetPrice: "w-sm", dAmount: "w-sm" };
    const num = (f) => f.startsWith("d");
    const label = (f) => t("qt.l." + f);
    const head = `${ro ? "" : '<th class="qt-drag-col btn-col"><span class="sr-only">' + esc(t("qt.l.move")) + "</span></th>"}${cols.map((f) => `<th class="${W[f]} ${num(f) ? "num" : ""}" data-col="${f}">${esc(label(f))}</th>`).join("")}${ro ? "" : `<th class="btn-col qt-move-col"><span class="sr-only">${esc(t("qt.l.order"))}</span></th><th class="del-col btn-col">${esc(t("common.delete"))}</th>`}`;
    const cur = m.cCurrency || "CAD";
    const body = (m.lines || []).map((ln, i) => {
      const bad = (f) => !!errOf(`lines.${i}.${f}`);
      const rowBad = Object.keys(errors).some((k) => k.startsWith(`lines.${i}.`));
      const id = (f) => `ql_${i}_${f}`;
      const attrs = (f) => `id="${id(f)}" data-lf="${f}" data-i="${i}" aria-label="${esc(t("qt.l.ofLine", { f: label(f), n: i + 1 }))}" ${bad(f) ? 'aria-invalid="true"' : ""} ${ro ? "disabled" : ""}`;
      const err = (f) => (bad(f) ? `<span class="err">${esc(errorMessage(errOf(`lines.${i}.${f}`), f))}</span>` : "");
      const td = (f, inner) => `<td class="${W[f]} ${num(f) ? "num" : ""} ${bad(f) ? "invalid" : ""}" data-label="${esc(label(f))}">${inner}${err(f)}</td>`;
      const numInput = (f) => `<input type="text" inputmode="decimal" ${attrs(f)} value="${esc(ln[f] === "" || ln[f] == null ? "" : decimalShown(ln[f]))}" autocomplete="off">`;
      const typeSel = `<select ${attrs("cLineType")}>${LINE_TYPES.map((x) => `<option value="${x}" ${ln.cLineType === x ? "selected" : ""}>${esc(t("qt.type." + x))}</option>`).join("")}</select>`;
      let cells;
      if (isTextLine(ln)) {
        cells = td("cLineType", typeSel)
          + `<td class="w-desc qt-text-cell ${bad("cDescription") ? "invalid" : ""}" colspan="7" data-label="${esc(label("cDescription"))}"><input type="text" ${attrs("cDescription")} value="${esc(ln.cDescription || "")}" autocomplete="off" placeholder="${esc(t(ln.cLineType === "section" ? "qt.l.sectionPh" : "qt.l.notePh"))}">${err("cDescription")}</td>`
          + `<td class="w-sm num qt-empty" data-label="${esc(label("dNetPrice"))}"></td><td class="w-sm num qt-empty" data-label="${esc(label("dAmount"))}"></td>`;
      } else {
        cells = td("cLineType", typeSel)
          + td("cProduct", `<input type="text" ${attrs("cProduct")} list="qtProducts" value="${esc(ln.cProduct || "")}" autocomplete="off">`)
          + td("cDescription", `<input type="text" ${attrs("cDescription")} value="${esc(ln.cDescription || "")}" autocomplete="off">`)
          + td("dQty", numInput("dQty"))
          + td("cUOM", `<select ${attrs("cUOM")} data-short="1"><option value="${esc(ln.cUOM || "")}" selected>${esc(ln.cUOM || "")}</option></select>`)
          + td("dPrice", numInput("dPrice"))
          + td("dDiscountPct", numInput("dDiscountPct"))
          + td("cTaxGroup", `<select ${attrs("cTaxGroup")} data-short="1">${lookupOptions(rows.taxgroups, ln.cTaxGroup, true)}</select>`)
          + td("dNetPrice", `<span class="cell-ro" id="${id("dNetPrice")}">${esc(ln.dNetPrice === "" || ln.dNetPrice == null ? "" : decimalShown(ln.dNetPrice))}</span>`)
          + td("dAmount", `<span class="cell-ro" id="${id("dAmount")}">${esc(ln.dAmount === "" || ln.dAmount == null ? "" : money(ln.dAmount, cur))}</span>`);
      }
      const drag = ro ? "" : `<td class="qt-drag-col" data-label=""><span class="qt-drag" title="${esc(t("qt.l.dragHint"))}" aria-hidden="true">${icon("menu", 16)}</span></td>`;
      const moves = ro ? "" : `<td class="qt-move-col" data-label="${esc(t("qt.l.order"))}"><span class="qt-moves">
          <button type="button" class="link-btn" data-move="${i}" data-dir="-1" ${i === 0 ? "disabled" : ""} aria-label="${esc(t("qt.l.up", { n: i + 1 }))}" title="${esc(t("qt.l.up", { n: i + 1 }))}">${icon("chevron-up", 15)}</button>
          <button type="button" class="link-btn" data-move="${i}" data-dir="1" ${i === m.lines.length - 1 ? "disabled" : ""} aria-label="${esc(t("qt.l.down", { n: i + 1 }))}" title="${esc(t("qt.l.down", { n: i + 1 }))}">${icon("chevron-down", 15)}</button></span></td>
        <td class="del-col"><button type="button" class="link-btn" data-remove="${i}" title="${esc(t("common.removeLine"))}" aria-label="${esc(t("qt.l.remove", { n: i + 1 }))}">${icon("x", 15)}</button></td>`;
      return `<tr data-line="${i}" class="qt-line qt-${esc(ln.cLineType)} ${rowBad ? "invalid" : ""}" ${ro ? "" : 'draggable="true"'}>${drag}${cells}${moves}</tr>`;
    }).join("");
    const add = ro ? "" : `<span class="qt-add"><button type="button" class="btn small" data-add="product">${icon("plus", 14)} ${esc(t("qt.l.addLine"))}</button>
      <button type="button" class="btn small" data-add="section">${esc(t("qt.l.addSection"))}</button>
      <button type="button" class="btn small" data-add="note">${esc(t("qt.l.addNote"))}</button></span>`;
    const lineErr = errOf("lines") ? `<p class="help warn">${esc(errorMessage(errOf("lines"), "lines"))}</p>` : "";
    return `<div class="card" data-grid="lines" id="qtLinesCard"><div class="card-head"><h2>${esc(t("qt.sec.lines"))}</h2><span class="help muted">${esc(t("qt.l.help"))}</span>${add}</div>
      ${lineErr}<datalist id="qtProducts">${rows.products.map((r) => `<option value="${esc(r.code)}">${esc(r.label || "")}</option>`).join("")}</datalist>
      <div class="table-wrap"><table class="grid lines qt-lines" style="min-width:1080px"><thead><tr>${head}</tr></thead><tbody id="qtLines">${body}</tbody></table>
      ${(m.lines || []).length ? "" : `<div class="empty">${esc(t("common.noLines"))}</div>`}</div>
      <div class="totals"><div class="totals-side" id="qtWarn">${warningsHtml(m, { calcError, calcBusy })}</div><div id="qtTotals">${totalsHtml(m)}</div></div></div>`;
  }

  // The units of a line's product (its sales unit first): filled once the list is known
  function fillUnits(i) {
    const ln = m.lines[i];
    const sel = $(`#ql_${i}_cUOM`);
    if (!ln || isTextLine(ln) || !sel || !ln.cProduct) return;
    const p = ln.cProduct;
    const draw = (list) => {
      const el = $(`#ql_${i}_cUOM`);
      if (!el || !live() || !m.lines[i] || m.lines[i].cProduct !== p) return;
      el.innerHTML = lookupOptions(list, m.lines[i].cUOM, true);
    };
    if (units[p]) { draw(units[p]); return; }
    lookupRows("product_uoms", { product: p }).then((list) => { units[p] = list; draw(list); });
  }
  // The bill-to / ship-to addresses of the customer
  function fillAddresses() {
    if (!m.cCustomer) return;
    lookupRows("customer_addresses", { customer: m.cCustomer }).then((list) => {
      if (!live()) return;
      // the empty choice is the customer's main address (the server fills it at the save): said, not blank (B-15)
      const main = `<option value="">${esc(t("qt.addr.main"))}</option>`;
      ["cBillTo", "cShipTo"].forEach((f) => { const el = $("#qt_" + f); if (el) el.innerHTML = lookupOptions(list, m[f]).replace('<option value=""></option>', main); });
    });
  }

  // ---------------------------------------------------------------- the server's totals (live)
  function paintTotals() {
    const tot = $("#qtTotals");
    if (tot) tot.innerHTML = totalsHtml(m);
    const w = $("#qtWarn");
    if (w) w.innerHTML = warningsHtml(m, { calcError, calcBusy });
    (m.lines || []).forEach((ln, i) => {
      if (isTextLine(ln)) return;
      const np = $(`#ql_${i}_dNetPrice`), am = $(`#ql_${i}_dAmount`);
      if (np) np.textContent = ln.dNetPrice === "" || ln.dNetPrice == null ? "" : decimalShown(ln.dNetPrice);
      if (am) am.textContent = ln.dAmount === "" || ln.dAmount == null ? "" : money(ln.dAmount, m.cCurrency || "CAD");
      // what the server resolved for an empty cell (the price list's price, the product's name and unit)
      ["dPrice", "dDiscountPct", "cDescription"].forEach((f) => {
        const el = $(`#ql_${i}_${f}`);
        if (!el || document.activeElement === el) return;
        const v = ln[f] === "" || ln[f] == null ? "" : f.startsWith("d") ? decimalShown(ln[f]) : String(ln[f]);
        if (el.value !== v) el.value = v;
      });
      const u = $(`#ql_${i}_cUOM`);
      if (u && ln.cUOM && u.value !== ln.cUOM) fillUnits(i);
    });
  }
  // POST /quotes/calc now: the answer of an older call (a newer one is out) is dropped
  async function recalc() {
    if (!m.cCustomer) { calcError = null; return; }
    const n = ++calcSeq;
    const sent = snapshotLines(m.lines);
    const customer = m.cCustomer;
    calcBusy = true;
    paintTotals();
    try {
      const res = await api(`${QAPI}/calc`, { method: "POST", body: calcPayload(m) });
      if (n !== calcSeq || !live()) return;
      applyCalc(m, res, sent);
      m.cPricedFor = customer;
      sayCustomerChange(res);
      calcError = null;
    } catch (e) {
      if (n !== calcSeq || !live()) return;
      calcError = e;
    }
    calcBusy = false;
    paintTotals();
  }
  // What the new customer did to the prices (decision 0050): the notice on top, and a toast
  function sayCustomerChange(res) {
    if (!res || !res.customerChange) return;
    res.customerChange = withHeader(res.customerChange, headerBefore, m);
    headerBefore = null;
    toast(customerChangeText(res.customerChange), "", 6000);
    setAlert(customerChangeHtml(res.customerChange));
    const cur = $("#qt_cCurrency");
    if (cur) cur.value = m.cCurrency;
  }
  const scheduleCalc = () => calcLater(recalc, CALC_DELAY);

  // ---------------------------------------------------------------- errors and the notice on top
  function setAlert(html) {
    alertHtml = html;
    const el = $("#qtAlert");
    if (el) el.innerHTML = html;
    bindAlert();
  }
  function showError(e) {
    if (e && e.code === "stale_version") {
      setAlert(`<div class="alert warn" role="alert" data-stale><span>${esc(t("qt.stale"))}</span>
        <span class="form-actions qt-alert-actions"><button type="button" class="btn small primary" id="qtReload">${icon("rotate", 14)} ${esc(t("qt.reload"))}</button></span></div>`);
      return;
    }
    if (e && PLAN_CODES.includes(e.code)) { setAlert(planNoticeHtml(e)); return; }
    if (e && e.code === "approval_required") {
      held = true;
      setAlert(`<div class="alert warn" role="alert" data-held><span>${esc(t("qt.held", { pct: heldPct(e, m) }))}</span>
        ${actionsOf(m, { held: true }).submit ? `<span class="form-actions qt-alert-actions"><button type="button" class="btn small primary" id="qtSubmitHeld">${esc(t("qt.act.submit"))}</button></span>` : ""}</div>`);
      renderKeepingFocus(() => view.render());
      return;
    }
    const p = e && e.status === 422 ? fieldPath(e.field) : null;
    if (p) {
      errors = { [p.line != null ? `lines.${p.line}.${p.f || "cProduct"}` : p.f]: e.code };
      view.render();
      const el = p.line != null ? $(`#ql_${p.line}_${p.f || "cProduct"}`) : $(`#qt_${p.f}`);
      if (el) el.focus();
    }
    toast(quoteErrorText(e), "error", 5000);
  }
  function bindAlert() {
    const r = $("#qtReload");
    if (r) r.addEventListener("click", async () => {
      setBusy(true);
      try { await fetchQuote(); await loadEvents(); alertHtml = ""; held = false; } catch (e) { toast(quoteErrorText(e), "error"); }
      setBusy(false);
      view.render();
    });
    const s = $("#qtSubmitHeld");
    if (s) s.addEventListener("click", () => runAction("submit"));
  }
  function setBusy(on) {
    busy = on;
    ["#qtSave", "#qtDelete"].forEach((sel) => { const b = $(sel); if (b) b.disabled = on; });
    $$("[data-act]").forEach((b) => { b.disabled = on; });
  }

  // ---------------------------------------------------------------- save, delete
  async function save() {
    if (busy) return;
    errors = {};
    if (!String(m.cCustomer || "").trim()) {
      errors.cCustomer = "required";
      view.render();
      const el = $("#qt_cCustomer");
      if (el) el.focus();
      toast(t("err.form"), "error");
      return;
    }
    calcSeq++; // a calc still out must not change the quote being saved
    // the line nobody filled (the empty line of a new quote) is left out, not refused (B-15)
    const kept = dropBlankLines(m.lines);
    if (kept.length !== (m.lines || []).length) m.lines = kept;
    setBusy(true);
    try {
      const body = savePayload(m);
      let headers;
      if (!m.id) { // sent again after a lost answer: the same quote, not a second one (decision 0042)
        const sent = JSON.stringify(body);
        if (!createTry || createTry.body !== sent) createTry = { body: sent, key: newIdempotencyKey() };
        headers = { "Idempotency-Key": createTry.key };
      }
      const res = await api(m.id ? `${QAPI}/${enc(m.id)}` : QAPI, { method: m.id ? "PUT" : "POST", body, headers });
      toast(t(m.id ? "common.saved" : "qt.created", { n: quoteTitle(res || {}) }), "success");
      if (!live()) return;
      if (!m.id) { location.hash = `#${ROUTE}/${enc(res.id)}`; return; } // the editor of the saved quote
      busy = false;
      alertHtml = "";
      held = false;
      if (res && res.revision) m = modelOf(res); else await fetchQuote();
      await loadEvents();
      view.render();
      sayCustomerChange(res);
    } catch (e) {
      if (!live()) return;
      setBusy(false);
      showError(e);
    }
  }
  async function remove() {
    if (busy || !(await confirmDialog({ title: t("qt.deleteTitle", { n: quoteTitle(m) }), text: t("qt.deleteAsk", { n: quoteTitle(m) }), ok: t("common.delete"), danger: true }))) return;
    setBusy(true);
    try {
      await api(`${QAPI}/${enc(m.id)}`, { method: "DELETE" });
      toast(t("common.deleted"), "success");
      if (live()) location.hash = "#" + ROUTE;
    } catch (e) {
      if (!live()) return;
      setBusy(false);
      showError(e);
    }
  }

  // ---------------------------------------------------------------- the workflow actions
  // After an action: the quote, its revisions and its events again
  async function afterAction(msgKey) {
    toast(t(msgKey, { n: quoteTitle(m) }), "success");
    if (!live()) return;
    alertHtml = "";
    held = false;
    try { await fetchQuote(); await loadEvents(); } catch (e) { toast(quoteErrorText(e), "error"); }
    busy = false;
    view.render();
  }
  // submit / approve / revise: one click, the same key again when the previous answer never came
  async function runAction(action) {
    if (busy) return;
    if (action === "revise" && !(await confirmDialog({ title: t("qt.act.revise"), text: t("qt.reviseAsk", { n: m.iCurrentRevision, next: m.iCurrentRevision + 1 }), ok: t("qt.act.revise") }))) return;
    const key = retryKeys[action] || newIdempotencyKey();
    retryKeys[action] = key;
    setBusy(true);
    try {
      await quoteAction(m.id, action, { revision: m.iCurrentRevision, iVersion: m.iVersion }, key);
      delete retryKeys[action];
      await afterAction("qt.done." + action);
    } catch (e) {
      if (e && e.status) delete retryKeys[action]; // the server answered: a new attempt is a new request
      if (!live()) return;
      setBusy(false);
      showError(e);
    }
  }
  // A dialog's action: its key is made when the dialog opens (decision 0042); 409 approval_required closes it and
  // shows "held" on the quote
  const dialogSubmit = (action, body, key) => async (values) => {
    try {
      return await quoteAction(m.id, action, body(values), key);
    } catch (e) {
      if (e && (e.code === "approval_required" || e.code === "stale_version" || PLAN_CODES.includes(e.code))) return { _error: e };
      throw e;
    }
  };
  async function afterDialog(r, msgKey) {
    if (!r || !live()) return;
    if (r._error) { showError(r._error); return; }
    setBusy(true);
    await afterAction(msgKey);
  }
  async function reject() {
    const key = newIdempotencyKey();
    const r = await formDialog({
      title: t("qt.reject.title"), ok: t("qt.act.reject"), danger: true, text: t("qt.reject.text"),
      fields: [{ id: "reason", label: t("qt.reject.reason"), type: "textarea", required: true }],
      submit: dialogSubmit("reject", (v) => ({ revision: m.iCurrentRevision, iVersion: m.iVersion, reason: v.reason }), key),
    });
    await afterDialog(r, "qt.done.reject");
  }
  async function decline() {
    const key = newIdempotencyKey();
    const r = await formDialog({
      title: t("qt.decline.title", { n: quoteTitle(m) }), ok: t("qt.act.decline"), text: t("qt.decline.text"),
      fields: [{ id: "reason", label: t("qt.decline.reason"), type: "textarea", required: true }],
      submit: dialogSubmit("decline", (v) => ({ revision: m.iCurrentRevision, reason: v.reason }), key),
    });
    await afterDialog(r, "qt.done.decline");
  }
  async function send() {
    const key = newIdempotencyKey();
    const mailable = contacts.filter((c) => c.cEmail);
    const fields = [
      ...mailable.map((c) => ({ id: "c_" + c.cUid, label: `${c.cName || ""} <${c.cEmail}>`, type: "checkbox", value: c.cUid === m.cContactUid || (!m.cContactUid && c.lBilling) })),
      { id: "emails", label: t("qt.send.emails"), help: t(mailable.length ? "qt.send.emails.help" : "qt.send.noContact") },
      { id: "templateCode", label: t("qt.send.template"), type: "select", value: TEMPLATES[0], options: TEMPLATES.map((c) => [c, t("qt.send.tpl." + c)]) },
      { id: "message", label: t("qt.send.message"), type: "textarea" },
      { id: "manual", label: t("qt.send.manual"), type: "checkbox", value: false, help: t("qt.send.manual.help") },
    ];
    const r = await formDialog({
      title: t("qt.send.title", { n: quoteTitle(m) }), ok: t("qt.act.send"), text: t("qt.send.text", { lang: t("qt.lang." + (m.cLang || "fr")) }), fields,
      submit: async (values) => {
        const why = sendProblem(values, mailable);
        if (why) throw blankErr({ ...why, status: 422 });
        return dialogSubmit("send", (v) => sendPayload(m, v, mailable), key)(values);
      },
    });
    await afterDialog(r, "qt.done.send");
  }
  async function accept() {
    const key = newIdempotencyKey();
    const main = contacts.find((c) => c.cUid === m.cContactUid);
    const r = await formDialog({
      title: t("qt.accept.title", { n: quoteTitle(m) }), ok: t("qt.act.accept"), text: t("qt.accept.text"),
      fields: [
        { id: "acceptedBy", label: t("qt.accept.by"), value: main ? main.cName : "", required: true },
        { id: "acceptedAt", label: t("qt.accept.at"), type: "date", value: localDate(), required: true },
        { id: "evidenceFile", label: t("qt.accept.file"), type: "file", accept: ".pdf,.png,.jpg,.jpeg,.eml,.msg", help: t("qt.accept.file.help") },
        { id: "evidenceNote", label: t("qt.accept.note"), type: "textarea", help: t("qt.accept.note.help") },
      ],
      submit: async (values) => {
        const file = values.evidenceFile;
        const why = acceptProblem(values, file);
        if (why) throw blankErr({ ...why, status: 422 });
        let attachmentId = null;
        if (file) {
          attachmentId = evidenceIds.get(file) ?? null;
          if (attachmentId == null) { attachmentId = await uploadEvidence(m.id, file); evidenceIds.set(file, attachmentId); }
        }
        return dialogSubmit("accept", (v) => acceptPayload(m, v, attachmentId), key)(values);
      },
    });
    await afterDialog(r, "qt.done.accept");
  }

  // ---------------------------------------------------------------- events of the screen
  function onHeader(e) {
    const f = e.target && e.target.dataset ? e.target.dataset.hf : null;
    if (!f || locked()) return;
    m[f] = e.target.value;
    if (errors[f]) { delete errors[f]; e.target.removeAttribute("aria-invalid"); }
    if (f === "cCustomer") {
      if (e.type !== "change" && !rows.customers.some((r) => String(r.code).toUpperCase() === String(m.cCustomer).trim().toUpperCase())) return;
      const code = (rows.customers.find((r) => String(r.code).toUpperCase() === String(m.cCustomer).trim().toUpperCase()) || {}).code || m.cCustomer.trim();
      if (code === shownCustomer) return; // the "input" of a code of the list, then its "change": loaded once
      shownCustomer = code;
      if (m.cPricedFor && !headerBefore) headerBefore = headerOf(m);
      loadCustomer(code, true).then((c) => {
        if (!live()) return;
        if (!c && code) { errors.cCustomer = "not_found"; }
        renderKeepingFocus(() => view.render());
        scheduleCalc();
      });
      return;
    }
    if (CALC_HEADER.includes(f)) scheduleCalc();
  }
  function onLine(e) {
    const el = e.target;
    const f = el && el.dataset ? el.dataset.lf : null;
    if (!f || locked()) return;
    const i = Number(el.dataset.i);
    const ln = m.lines[i];
    if (!ln) return;
    ln[f] = el.value;
    if (errors[`lines.${i}.${f}`]) delete errors[`lines.${i}.${f}`];
    if (f === "cLineType") {
      if (isTextLine(ln)) { ln.cProduct = ""; ln.dQty = ""; ln.dPrice = ""; ln.dDiscountPct = ""; ln.cUOM = ""; ln.cTaxGroup = ""; ln.dNetPrice = ""; ln.dAmount = ""; ln.taxes = []; } else if (!ln.dQty) ln.dQty = "1";
      renderKeepingFocus(() => view.render());
    }
    if (f === "cProduct") {
      // a new product takes its own price, discount, unit and name (the server resolves them, decision 0041 §3)
      const known = rows.products.find((r) => String(r.code).toUpperCase() === String(el.value).trim().toUpperCase());
      if (e.type === "input" && !known) return;
      if (known) ln.cProduct = known.code;
      ln.dPrice = ""; ln.dDiscountPct = ""; ln.cUOM = ""; ln.cDescription = ""; ln.cTaxGroup = "";
      // a price typed for the old product does not carry over: the line goes back to server pricing
      delete ln._typedPrice; ln.cPriceSource = "";
      ["dPrice", "dDiscountPct", "cDescription"].forEach((x) => { const c = $(`#ql_${i}_${x}`); if (c) c.value = ""; });
      fillUnits(i);
    }
    // a new quantity or unit takes the price of its tier again, unless the price was typed by hand
    if (f === "dPrice") ln._typedPrice = el.value !== "";
    if ((f === "dQty" || f === "cUOM") && !(ln._typedPrice ?? ln.cPriceSource === "manual")) ln.dPrice = "";
    if (CALC_FIELDS.includes(f) && (e.type === "change" || f.startsWith("d"))) scheduleCalc();
  }
  function relines(lines, focusSel) {
    m.lines = lines;
    errors = Object.fromEntries(Object.entries(errors).filter(([k]) => !k.startsWith("lines.")));
    view.render();
    const el = focusSel ? $(focusSel) : null;
    if (el) el.focus();
    scheduleCalc();
  }

  function bind() {
    const on = (sel, type, fn) => { const el = $(sel); if (el) el.addEventListener(type, fn); };
    const hdr = $("#qtHeader"), trm = $("#qtTerms");
    [hdr, trm].forEach((c) => { if (c) { c.addEventListener("input", onHeader); c.addEventListener("change", onHeader); } });
    const body = $("#qtLines");
    if (body) {
      body.addEventListener("input", onLine);
      body.addEventListener("change", onLine);
      body.addEventListener("click", (e) => {
        const b = e.target && e.target.closest ? e.target.closest("button") : null;
        if (!b || locked()) return;
        if (b.dataset.remove != null) {
          const i = Number(b.dataset.remove);
          relines(m.lines.filter((_, j) => j !== i), m.lines.length > 1 ? `#ql_${Math.max(0, i - 1)}_cLineType` : "[data-add]");
        } else if (b.dataset.move != null) {
          const i = Number(b.dataset.move), to = i + Number(b.dataset.dir);
          relines(moveLine(m.lines, i, to), `[data-move="${to}"][data-dir="${b.dataset.dir}"]:not([disabled])`);
        }
      });
      // drag and drop of a line (a mouse, a pen); the ↑ / ↓ buttons do the same from the keyboard
      body.addEventListener("dragstart", (e) => {
        const tr = e.target && e.target.closest ? e.target.closest("tr[data-line]") : null;
        if (!tr || locked()) return;
        dragFrom = Number(tr.dataset.line);
        e.dataTransfer.effectAllowed = "move";
        try { e.dataTransfer.setData("text/plain", String(dragFrom)); } catch (x) { /* old browsers */ }
        tr.classList.add("dragging");
      });
      body.addEventListener("dragover", (e) => { if (dragFrom != null) e.preventDefault(); });
      body.addEventListener("drop", (e) => {
        const tr = e.target && e.target.closest ? e.target.closest("tr[data-line]") : null;
        if (dragFrom == null || !tr) return;
        e.preventDefault();
        const from = dragFrom;
        dragFrom = null;
        relines(moveLine(m.lines, from, Number(tr.dataset.line)));
      });
      body.addEventListener("dragend", () => { dragFrom = null; });
    }
    $$("[data-add]").forEach((b) => b.addEventListener("click", () => {
      if (locked()) return;
      relines([...m.lines, newLine(b.dataset.add)], `#ql_${m.lines.length}_${b.dataset.add === "product" ? "cProduct" : "cDescription"}`);
    }));
    $$("[data-pdf]").forEach((b) => b.addEventListener("click", () => openPdf(`${QAPI}/${enc(m.id)}/revisions/${enc(b.dataset.pdf)}/pdf`)));
    on("#qtPreview", "click", () => openPdf(`${QAPI}/${enc(m.id)}/revisions/${enc(m.iCurrentRevision)}/pdf?draft=1`));
    on("#qtSave", "click", save);
    on("#qtDelete", "click", remove);
    on("#qtSubmit", "click", () => runAction("submit"));
    on("#qtApprove", "click", () => runAction("approve"));
    on("#qtRevise", "click", () => runAction("revise"));
    on("#qtReject", "click", reject);
    on("#qtSend", "click", send);
    on("#qtAccept", "click", accept);
    on("#qtDecline", "click", decline);
    on("#qtEventsRetry", "click", async () => { await loadEvents(); view.render(); });
    bindAlert();
  }

  // for the tests: the model, a calc now, a save
  view.state = () => ({ m, errors, held, alertHtml, contacts });
  view.recalc = recalc;
  view.save = save;
  view.action = runAction;
  view.send = send;
  view.accept = accept;
  view.setLine = (i, f, value, type = "change") => onLine({ type, target: { value, dataset: { lf: f, i: String(i) } } });
  view.setHeader = (f, value, type = "change") => onHeader({ type, target: { value, dataset: { hf: f }, removeAttribute() {} } });
  return view;
}
