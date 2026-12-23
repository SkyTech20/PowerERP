/* PowerERP: CRM > Pipeline > a lead or an opportunity (decisions 0039 §2 and task 7, 0041 §2): #/crm/pipeline/<no>,
   #/crm/pipeline/new (?type=opportunity&team=&stage= from a column of the kanban).
   - The stage bar of an opportunity: a click moves it (a won stage wins it; into / out of won: crm.pipeline:close).
   - The form: identity and pipeline (team, stage, owner = salesperson, priority, tags), customer or prospect, money
     (expected revenue, currency, probability, automatic or typed, expected close), source (UTM), CASL consent, notes.
   - The actions: convert a lead into an opportunity, won, lost (a loss reason is always required, 0041 §2.1),
     restore, delete. A won or lost one is read only until restored.
   - The next action and the follow-ups (activities: due date, reminder, assignee; done / cancelled are kept), and the
     timeline (notes, e-mails, field changes, activities, the changes of the audit log: GET .../history), paged.
   - Wave W2 task B: the related panel (GET .../related: customer, contacts, other open opportunities, activities,
     invoices), the score badge (task C, when the lead carries one) and the possible duplicates (task A,
     GET .../duplicates; hidden when the route answers nothing or an error).
   - Wave 7 task D: "Create quote" on an open opportunity (POST /api/v1/quotes, then the quote editor) and the quotes of
     the opportunity in the related panel (GET .../quotes; hidden on 404 / 403): crm-quotes.js. */
import { $, $$, CURRENCIES, api, enc, esc, t, toast } from "../core.js";
import { fmtStamp } from "../stamp.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupOptions, lookupRows } from "../lookups.js";
import { can, navGuard, user } from "../state.js";
import { pageHead } from "../views.js";
import {
  ACTIVITIES, API, CONSENTS, LEAD_ROUTE, PIPELINE, PRIORITIES, changeText, colon, crmErrorText, descOf, isMineOverdue,
  leadActions, leadPayload, leadProblems, localDateTime, lookupLabel, messageText, moveCheck, moveRefusalText,
  stateBadge, statusBadgeCrm, typeLabel,
} from "./crm-common.js";
import { confirmDialog, formDialog } from "./crm-dialog.js";
import { QUOTES, canCreateQuote, createQuote, loadQuotes as fetchQuotes, quotesBlockHtml } from "./crm-quotes.js";
import { duplicateItems, duplicatesHtml, historyItemHtml, relatedHtml, scoreBadge } from "./crm-views.js";

const LANGS = ["fr", "en"];
// The customers lookup is open to the screens listed in permissions.LOOKUP_SCREENS["customers"]; until crm.pipeline is
// one of them, a role with the pipeline only gets an empty list (lookupRows answers [] on a 403) and types the code.
const CUSTOMERS = "customers";
const blank = (params) => ({
  cType: params.get("type") === "opportunity" ? "opportunity" : "lead", cName: "", cTeam: params.get("team") || "", cStage: params.get("stage") || "",
  cSalesperson: user ? user.username : "", cPriority: "0", cCustomer: "", cPartnerName: "", cContactName: "", cTitle: "", cEmail: "", cPhone: "",
  cMobile: "", cWebsite: "", cAddress1: "", cAddress2: "", cCity: "", cProvince: "QC", cZipCode: "", cCountry: "CA", cLang: "fr", cFunction: "",
  cConsent: "none", dConsentDate: "", lOptOut: false, dExpectedRevenue: "", cCurrency: "", dProbability: "", cSource: "", cMedium: "",
  cCampaign: "", cReferredBy: "", dExpectedClose: "", cNotes: "", tags: [], cStatus: "open", lActive: true,
});

export function leadView(no, params) {
  const isNew = !no;
  let m = null; // the lead as shown (the form's values)
  let saved = null; // the lead as the server last answered
  let lk = {}; // lookups
  let stages = []; // the stages of its team (the kanban answer: lWon, lFold)
  let acts = null, actsError = null; // its follow-ups
  let timeline = null, tlNext = "", tlError = null, tlMore = false;
  let related = null, relError = null; // the related panel
  let dups = []; // the possible duplicates (task A's route; [] when it is not there or fails)
  let quotes = { items: null, hidden: true, error: null }; // the quotes of the opportunity (hidden until loaded)
  let quoting = false; // a "Create quote" in flight
  let error = null, formError = "", fieldErrors = {};
  let busy = false;
  const live = navGuard();
  const may = (a) => can(PIPELINE, a);
  const readOnly = () => (isNew ? !may("create") : !may("edit") || (saved && saved.cStatus !== "open"));
  const loadStages = async (team) => {
    try { stages = (await api(`${API}pipeline?team=${enc(team || "")}&salesperson=__none__`)).stages; } catch (e) { stages = []; }
  };
  const loadActs = async () => {
    try { acts = (await api(`${API}leads/${no}/activities`)).items; actsError = null; } catch (e) { actsError = e; }
  };
  const loadTimeline = async (more) => {
    try {
      const r = await api(`${API}leads/${no}/history?limit=20${more && tlNext ? "&before=" + enc(tlNext) : ""}`);
      timeline = more && timeline ? [...timeline, ...r.items] : r.items;
      tlNext = r.next || "";
      tlError = null;
    } catch (e) { tlError = e; }
  };
  const loadRelated = async () => {
    try { related = await api(`${API}leads/${no}/related`); relError = null; } catch (e) { relError = e; }
  };
  const loadQuotes = async () => {
    if (!can(QUOTES, "view")) { quotes = { items: [], hidden: true, error: null }; return; }
    quotes = await fetchQuotes(no);
  };
  const loadDups = async () => {
    try { dups = duplicateItems(await api(`${API}leads/${no}/duplicates`)).filter((d) => String(d.iNo ?? d.no) !== String(no)); } catch (e) { dups = []; }
  };
  return {
    async load() {
      try {
        const [rows, lead] = await Promise.all([
          Promise.all([lookupRows("crm_teams"), lookupRows("crm_tags"), lookupRows("crm_lost_reasons"), lookupRows("utm_sources"), lookupRows("utm_mediums"),
            lookupRows("utm_campaigns"), lookupRows("activity_types"), lookupRows(CUSTOMERS)]),
          isNew ? null : api(`${API}leads/${no}`),
        ]);
        if (!live()) return false;
        ["crm_teams", "crm_tags", "crm_lost_reasons", "utm_sources", "utm_mediums", "utm_campaigns", "activity_types", "customers"].forEach((k, i) => { lk[k] = rows[i]; });
        saved = lead;
        m = lead ? JSON.parse(JSON.stringify(lead)) : blank(params || new URLSearchParams());
        if (isNew && m.cType === "opportunity" && !m.cTeam && lk.crm_teams.length) m.cTeam = lk.crm_teams[0].code;
        await Promise.all([m.cType === "opportunity" ? loadStages(m.cTeam) : null, isNew ? null : loadActs(), isNew ? null : loadTimeline(false),
          isNew ? null : loadRelated(), isNew ? null : loadDups(), isNew ? null : loadQuotes()]);
        error = null;
      } catch (e) {
        if (!live()) return false;
        error = e;
      }
      return live();
    },
    render() {
      if (!live()) return;
      if (error) {
        const notFound = error.status === 404;
        $("#view").innerHTML = pageHead(t("crm.lead.title"), "", `<a class="btn" href="#${LEAD_ROUTE}">${icon("arrow-left", 16)} ${esc(t("crm.lead.back"))}</a>`)
          + `<div class="card"><div class="empty crm-error" role="alert"><p>${esc(notFound ? t("crm.lead.notFound") : crmErrorText(error))}</p>
          ${notFound ? "" : `<button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button>`}</div></div>`;
        if ($("#crmRetry")) $("#crmRetry").addEventListener("click", async () => { $("#view").innerHTML = `<div class="empty">${esc(t("common.loading"))}</div>`; if (await this.load()) this.render(); });
        return;
      }
      const ro = readOnly();
      const actions = leadActions(saved, may);
      const btn = (a, cls, ic) => (actions.includes(a) ? `<button type="button" class="btn ${cls}" data-act="${a}">${ic ? icon(ic, 16) + " " : ""}${esc(t("crm.act." + a))}</button>` : "");
      const title = isNew ? t(m.cType === "opportunity" ? "crm.lead.newOpp" : "crm.lead.newLead") : m.cName || t("crm.lead.title");
      const sub = isNew ? "" : `#${saved.iNo} · ${typeLabel(saved.cType)}`;
      const head = pageHead(title, sub, helpButtonOf(PIPELINE)
        + `<a class="btn" href="#${LEAD_ROUTE}">${icon("arrow-left", 16)} ${esc(t("crm.lead.back"))}</a>`
        + (!isNew && canCreateQuote(saved, can) ? `<button type="button" class="btn" id="crmQuote" data-help-f="createQuote" ${quoting ? "disabled" : ""}>${icon("file", 16)} ${esc(t("crm.quote.create"))}</button>` : "")
        + btn("convert", "", "arrow-right") + btn("win", "primary", "check") + btn("lose", "danger", "x") + btn("restore", "", "rotate") + btn("delete", "danger", "trash"));
      const state = isNew ? "" : `<div class="crm-state">${statusBadgeCrm(saved.cStatus)}${saved.lActive ? "" : ` <span class="badge off">${esc(t("crm.list.archivedOne"))}</span>`}
        ${saved.cStatus === "lost" ? `<span class="muted">${esc(t("crm.lead.lostBecause", { r: lookupLabel(lk.crm_lost_reasons, saved.cLostReason) }))}${saved.cCloseNote ? " — " + esc(saved.cCloseNote) : ""}</span>` : ""}
        ${saved.cStatus !== "open" && saved.dClosed ? `<span class="muted">${esc(t("crm.lead.closedOn", { d: fmtStamp(saved.dClosed), u: saved.cClosedBy || "" }))}</span>` : ""}
        ${saved.iWonOrder ? `<span class="muted">${esc(t("crm.lead.wonByOrder"))}</span>` : ""}${scoreBadge(saved)}${duplicatesHtml(dups)}</div>`;
      $("#view").innerHTML = head + state + this.stageBar() + `<div class="crm-layout">
        <div class="crm-main">${this.formHtml(ro)}</div>
        ${isNew ? "" : `<aside class="crm-side">${this.nextHtml()}${this.relatedCardHtml()}${this.actsHtml()}${this.timelineHtml()}</aside>`}</div>
        <div class="sr-only" id="crmLive" aria-live="polite"></div>`;
      decorateScreen(PIPELINE);
      this.bind();
    },
    // ---------------------------------------------------------------- the stage bar of an opportunity
    stageBar() {
      if (isNew || m.cType !== "opportunity" || !stages.length) return "";
      const cur = m.cStage;
      const ro = !may("edit") || saved.cStatus === "lost" || !!saved.iWonOrder;
      return `<nav class="crm-stagebar" aria-label="${esc(t("crm.lead.cStage"))}" data-help-f="stagebar"><ol>${stages.map((s) => {
        const on = s.cCode === cur;
        return `<li><button type="button" class="${on ? "on" : ""} ${s.lWon ? "won" : ""}" data-stage-to="${esc(s.cCode)}" ${on ? 'aria-current="step"' : ""} ${ro ? "disabled" : ""}>${esc(descOf(s))}</button></li>`;
      }).join("")}</ol></nav>`;
    },
    // ---------------------------------------------------------------- the form
    formHtml(ro) {
      const err = (f) => (fieldErrors[f] ? `<span class="err" id="e_${f}">${esc(fieldErrors[f])}</span>` : "");
      const aria = (f) => (fieldErrors[f] ? `aria-invalid="true" aria-describedby="e_${f}"` : "");
      const lab = (f, req) => `<label for="f_${f}">${esc(t("crm.lead." + f))}${req ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>`;
      const text = (f, { span = 1, req = false, type = "text", mode = "" } = {}) => `<div class="field ${span === 2 ? "span-2" : span === 4 ? "span-4" : ""}">${lab(f, req)}
        <input type="${type}" id="f_${f}" data-f="${f}" value="${esc(m[f] ?? "")}" ${mode ? `inputmode="${mode}"` : ""} ${req ? 'aria-required="true"' : ""} ${ro ? "readonly" : ""} ${aria(f)} autocomplete="off">${err(f)}</div>`;
      const select = (f, options, { span = 1, help = "" } = {}) => `<div class="field ${span === 2 ? "span-2" : span === 4 ? "span-4" : ""}">${lab(f)}
        <select id="f_${f}" data-f="${f}" ${ro ? "disabled" : ""} ${aria(f)}>${options}</select>${help ? `<span class="help">${esc(help)}</span>` : ""}${err(f)}</div>`;
      const plain = (values, prefix, cur) => values.map((v) => `<option value="${esc(v)}" ${String(v) === String(cur) ? "selected" : ""}>${esc(t(prefix + v))}</option>`).join("");
      const lookup = (f, kind, opts = {}) => select(f, lookupOptions(lk[kind] || [], m[f]), opts);
      const stageOpts = stages.map((s) => `<option value="${esc(s.cCode)}" ${s.cCode === m.cStage ? "selected" : ""}>${esc(descOf(s))}</option>`).join("");
      const currencies = [...new Set([...CURRENCIES, m.cCurrency].filter(Boolean))];
      const auto = !isNew && saved && saved.lProbabilityManual && saved.cStatus === "open" && !ro;
      const tags = `<fieldset class="field span-4 crm-tags" data-help-f="tags"><legend>${esc(t("crm.lead.tags"))}</legend>${(lk.crm_tags || []).length ? lk.crm_tags.map((r) => {
        const on = (m.tags || []).some((x) => String(x.cTag || x).toLowerCase() === r.code.toLowerCase());
        return `<label class="crm-tag"><input type="checkbox" data-tag="${esc(r.code)}" ${on ? "checked" : ""} ${ro ? "disabled" : ""}> ${esc(r.label || r.code)}</label>`;
      }).join("") : `<span class="muted">${esc(t("crm.lead.noTags"))}</span>`}</fieldset>`;
      const section = (key, body) => `<div class="card crm-section"><div class="card-head"><h2>${esc(t("crm.lead.sec." + key))}</h2></div><div class="card-body"><div class="form-grid">${body}</div></div></div>`;
      const typeField = isNew ? select("cType", plain(["lead", "opportunity"], "crm.type.", m.cType), { help: t("crm.lead.cType.help") }) : "";
      const stageField = m.cType === "opportunity" && isNew ? select("cStage", `<option value=""></option>${stageOpts}`, { help: stages.length ? "" : t("crm.lead.noStages") }) : "";
      return `<form id="crmLeadForm" novalidate>
        ${formError ? `<div class="alert error" role="alert" id="crmFormError">${esc(formError)}</div>` : ""}
        ${section("general", `${text("cName", { span: 2, req: true })}${typeField}${select("cPriority", PRIORITIES.map((p) => `<option value="${p}" ${p === String(m.cPriority) ? "selected" : ""}>${esc(t("crm.priority.n", { n: p }))}</option>`).join(""), { span: typeField ? 1 : 2 })}
          ${lookup("cTeam", "crm_teams", { span: stageField ? 1 : 2 })}${stageField}${text("cSalesperson", { span: 2 })}${tags}`)}
        ${section("customer", `${(lk.customers || []).length ? lookup("cCustomer", "customers", { span: 2, help: t("crm.lead.cCustomer.help") }) : text("cCustomer", { span: 2 })}${text("cPartnerName", { span: 2 })}
          ${text("cContactName")}${text("cTitle")}${text("cFunction")}${select("cLang", plain(LANGS, "crm.lang.", m.cLang))}
          ${text("cEmail", { type: "email", span: 2 })}${text("cPhone", { type: "tel" })}${text("cMobile", { type: "tel" })}
          ${text("cWebsite", { span: 2 })}${text("cAddress1", { span: 2 })}${text("cAddress2", { span: 2 })}${text("cCity")}${text("cProvince")}${text("cZipCode")}${text("cCountry")}`)}
        ${section("money", `${text("dExpectedRevenue", { mode: "decimal" })}${select("cCurrency", `<option value="">${esc(t("crm.lead.companyCurrency"))}</option>${currencies.map((c) => `<option value="${esc(c)}" ${c === m.cCurrency ? "selected" : ""}>${esc(c)}</option>`).join("")}`)}
          <div class="field">${lab("dProbability")}<input type="text" id="f_dProbability" data-f="dProbability" inputmode="decimal" value="${esc(m.dProbability ?? "")}" ${ro ? "readonly" : ""} ${aria("dProbability")} autocomplete="off">
            <span class="help">${esc(saved && saved.lProbabilityManual ? t("crm.lead.probTyped", { p: saved.dAutoProbability || "—" }) : t("crm.lead.probAuto"))}</span>
            ${auto ? `<button type="button" class="btn small" id="crmAutoProb">${esc(t("crm.lead.probBack"))}</button>` : ""}${err("dProbability")}</div>
          ${text("dExpectedClose", { type: "date" })}`)}
        ${section("source", `${lookup("cSource", "utm_sources")}${lookup("cMedium", "utm_mediums")}${lookup("cCampaign", "utm_campaigns")}${text("cReferredBy")}`)}
        ${section("consent", `${select("cConsent", plain(CONSENTS, "crm.consent.", m.cConsent), { help: t("crm.lead.cConsent.help") })}${text("dConsentDate", { type: "date" })}
          <div class="field span-2"><span class="field-label-gap" aria-hidden="true">&nbsp;</span><label class="check"><input type="checkbox" id="f_lOptOut" data-f="lOptOut" ${m.lOptOut ? "checked" : ""} ${ro ? "disabled" : ""}> ${esc(t("crm.lead.lOptOut"))}</label></div>`)}
        ${section("notes", `<div class="field span-4">${lab("cNotes")}<textarea id="f_cNotes" data-f="cNotes" rows="4" ${ro ? "readonly" : ""}>${esc(m.cNotes || "")}</textarea></div>`)}
        ${ro ? "" : `<div class="form-bar"><span class="form-bar-gap"></span><a class="btn" href="#${LEAD_ROUTE}">${esc(t("common.cancel"))}</a>
          <button type="submit" class="btn primary" id="crmSave" ${busy ? "disabled" : ""}>${esc(t("common.save"))}</button></div>`}
      </form>`;
    },
    // ---------------------------------------------------------------- next action, follow-ups, timeline
    nextHtml() {
      const n = saved.nextActivity;
      return `<div class="card crm-next" data-help-f="next"><div class="card-head"><h2>${esc(t("crm.lead.next"))}</h2></div><div class="card-body">
        ${n ? `<p>${stateBadge(n.cState)} <b>${esc(lookupLabel(lk.activity_types, n.cType) || t("crm.act.activity"))}</b> · ${esc(n.dDeadline)}</p>` : `<p class="muted">${esc(t("crm.lead.noNext"))}</p>`}
        ${may("edit") ? `<button type="button" class="btn small primary" id="crmPlan">${icon("plus", 14)} ${esc(t("crm.act.plan"))}</button>` : ""}</div></div>`;
    },
    relatedCardHtml() {
      let body;
      if (relError) body = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(relError))}</p><button type="button" class="btn small" id="crmRelRetry">${esc(t("crm.retry"))}</button></div>`;
      else if (!related) body = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
      else body = relatedHtml(related, { canCustomers: can("sales.customers"), canInvoices: can("sales.invoices") });
      body += quotesBlockHtml(quotes);
      return `<div class="card crm-related" data-help-f="related"><div class="card-head"><h2>${esc(t("crm.rel.title"))}</h2></div><div class="card-body">${body}</div></div>`;
    },
    actsHtml() {
      const me = user ? user.username : "";
      let body;
      if (actsError) body = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(actsError))}</p><button type="button" class="btn small" id="crmActsRetry">${esc(t("crm.retry"))}</button></div>`;
      else if (!acts) body = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
      else if (!acts.length) body = `<p class="muted">${esc(t("crm.act.none"))}</p>`;
      else {
        const edit = can(ACTIVITIES, "edit");
        body = `<ul class="crm-acts">${acts.map((a) => `<li class="${isMineOverdue(a, me) ? "crm-overdue" : ""}">
          <div class="crm-act-head">${stateBadge(a.cState)} <b>${esc(a.cSummary)}</b></div>
          <div class="muted">${esc(lookupLabel(lk.activity_types, a.cType))} · ${esc(t("crm.act.due", { d: a.dDeadline }))} · ${esc(a.cAssignedUser)}${a.dRemindAt ? ` · ${esc(t("crm.act.remind", { d: fmtStamp(a.dRemindAt) }))}` : ""}</div>
          ${a.cFeedback ? `<div class="crm-feedback">${esc(a.cFeedback)}</div>` : ""}
          ${a.cStatus === "open" && edit ? `<div class="crm-act-tools"><button type="button" class="btn small primary" data-done="${a.id}">${icon("check", 14)} ${esc(t("crm.act.done"))}</button>
            <button type="button" class="btn small" data-edit-act="${a.id}">${esc(t("crm.act.edit"))}</button>
            <button type="button" class="btn small" data-cancel-act="${a.id}">${esc(t("crm.act.cancel"))}</button></div>` : ""}</li>`).join("")}</ul>`;
      }
      return `<div class="card" data-help-f="activities"><div class="card-head"><h2>${esc(t("crm.lead.activities"))}</h2></div><div class="card-body">${body}</div></div>`;
    },
    timelineHtml() {
      let list;
      if (tlError && !timeline) list = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(tlError))}</p><button type="button" class="btn small" id="crmTlRetry">${esc(t("crm.retry"))}</button></div>`;
      else if (!timeline) list = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
      else if (!timeline.length) list = `<p class="muted">${esc(t("crm.tl.none"))}</p>`;
      else {
        // the names of the codes of the tracked fields (B-21: "Stage: New → Qualified", not "— → NEW")
        const stageName = (v) => { const s = stages.find((x) => x.cCode === v); return s ? descOf(s) : ""; };
        const names = {
          cStage: stageName, cTeam: (v) => lookupLabel(lk.crm_teams, v), cLostReason: (v) => lookupLabel(lk.crm_lost_reasons, v),
          cSource: (v) => lookupLabel(lk.utm_sources, v), cMedium: (v) => lookupLabel(lk.utm_mediums, v), cCampaign: (v) => lookupLabel(lk.utm_campaigns, v),
        };
        list = `<ol class="crm-timeline">${timeline.map((it) => {
          if (it.type === "audit" || it.type === "document") return historyItemHtml(it);
          if (it.type === "activity") {
            return `<li><div class="crm-tl-head">${icon("timer", 14)} <b>${esc(t("crm.tl.activity"))}</b> ${stateBadge(it.cState)} <span class="muted">${esc(fmtStamp(it.dCreated))} · ${esc(it.cCreatedBy)}</span></div><div>${esc(it.cSummary)}</div></li>`;
          }
          const changes = (it.changes || []).map((c) => { const x = changeText(c, names); return `<li>${esc(x.label + colon())} ${esc(x.from)} → <b>${esc(x.to)}</b></li>`; }).join("");
          const kind = ["note", "tracking", "activity_done"].includes(it.cKind) ? it.cKind : "message";
          return `<li class="crm-tl-${esc(kind)}"><div class="crm-tl-head">${icon(kind === "note" ? "pen" : kind === "activity_done" ? "check" : "info", 14)} <b>${esc(t("crm.tl." + kind))}</b>
            <span class="muted">${esc(fmtStamp(it.dCreated))} · ${esc(it.cAuthor || "")}</span></div>
            ${it.cBody ? `<div class="crm-tl-body">${esc(messageText(it.cBody))}</div>` : ""}${changes ? `<ul class="crm-changes">${changes}</ul>` : ""}</li>`;
        }).join("")}</ol>${tlNext ? `<button type="button" class="btn small" id="crmTlMore" ${tlMore ? "disabled" : ""}>${esc(t(tlMore ? "common.loading" : "crm.tl.more"))}</button>` : ""}
        ${tlError ? `<p class="err" role="alert">${esc(crmErrorText(tlError))}</p>` : ""}`;
      }
      const composer = may("edit") ? `<form id="crmNoteForm" class="crm-note" novalidate><label for="crmNote" class="sr-only">${esc(t("crm.tl.noteLabel"))}</label>
        <textarea id="crmNote" data-help-f="note" rows="2" placeholder="${esc(t("crm.tl.notePh"))}"></textarea>
        <button type="submit" class="btn small primary">${esc(t("crm.tl.post"))}</button></form>` : "";
      return `<div class="card" data-help-f="timeline"><div class="card-head"><h2>${esc(t("crm.lead.timeline"))}</h2></div><div class="card-body">${composer}${list}</div></div>`;
    },
    // ---------------------------------------------------------------- reading the form, saving
    collect() {
      $$("#crmLeadForm [data-f]").forEach((el) => { m[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value; });
      m.tags = $$("#crmLeadForm [data-tag]").filter((el) => el.checked).map((el) => ({ cTag: el.dataset.tag }));
    },
    async save() {
      if (busy) return;
      this.collect();
      fieldErrors = {};
      formError = "";
      const problems = leadProblems(m);
      if (problems.length) {
        problems.forEach((p) => { fieldErrors[p.field] = t("err." + p.code); });
        formError = t("crm.lead.fix");
        this.render();
        const el = $("#f_" + problems[0].field);
        if (el) el.focus();
        return;
      }
      busy = true;
      const btn = $("#crmSave");
      if (btn) btn.disabled = true;
      try {
        const r = isNew
          ? await api(`${API}leads`, { method: "POST", body: leadPayload(m, true) })
          : await api(`${API}leads/${no}`, { method: "PUT", body: leadPayload(m, false) });
        busy = false;
        if (!live()) return;
        toast(t("crm.lead.saved"), "success");
        if (isNew) { location.hash = `#${LEAD_ROUTE}/${r.iNo}`; return; }
        await this.refresh(r);
      } catch (e) {
        busy = false;
        if (!live()) return;
        formError = crmErrorText(e);
        if (e.field && $("#f_" + e.field)) fieldErrors[e.field] = formError;
        this.render();
        const el = e.field ? $("#f_" + e.field) : $("#crmFormError");
        if (el) el.focus();
      }
    },
    // the lead as the server answered it (after a save or an action): drawn again with its follow-ups and history
    async refresh(lead) {
      saved = lead;
      m = JSON.parse(JSON.stringify(lead));
      formError = "";
      fieldErrors = {};
      await Promise.all([m.cType === "opportunity" ? loadStages(m.cTeam) : null, loadActs(), loadTimeline(false), loadRelated(), loadQuotes()]);
      if (live()) this.render();
    },
    async run(action, body) {
      try {
        const r = await api(`${API}leads/${no}/${action}`, { method: "POST", body: body || {} });
        if (!live()) return r;
        toast(t("crm.act." + action + ".ok"), "success");
        await this.refresh(r);
        return r;
      } catch (e) {
        if (live()) toast(crmErrorText(e), "error", 5000);
        throw e;
      }
    },
    async moveTo(code) {
      const from = stages.find((s) => s.cCode === saved.cStage), to = stages.find((s) => s.cCode === code);
      const why = moveCheck(from, to, { canEdit: may("edit"), canClose: may("close") });
      if (why === "same") return;
      if (why) { toast(moveRefusalText(why), "error", 5000); $("#crmLive").textContent = moveRefusalText(why); return; }
      // a won one moved to another stage is reopened by the server (POST .../stage), like on the kanban
      try {
        const r = await api(`${API}leads/${no}/stage`, { method: "POST", body: { cStage: code } });
        if (!live()) return;
        $("#crmLive").textContent = to.lWon ? t("crm.pipe.wonMsg", { n: saved.cName }) : t("crm.pipe.moved", { n: saved.cName, s: descOf(to) });
        if (to.lWon) toast(t("crm.act.win.ok"), "success");
        await this.refresh(r);
        const b = $(`[data-stage-to="${CSS.escape(code)}"]`);
        if (b) b.focus();
      } catch (e) {
        if (live()) toast(crmErrorText(e), "error", 5000);
      }
    },
    activityFields(a) {
      const types = (lk.activity_types || []).map((r) => [r.code, r.label || r.code]);
      return [
        { id: "cType", label: t("crm.act.cType"), type: "select", options: [["", ""], ...types], value: a ? a.cType : (types[0] || [""])[0] },
        { id: "cSummary", label: t("crm.act.cSummary"), value: a ? a.cSummary : "", help: t("crm.act.cSummary.help") },
        { id: "cAssignedUser", label: t("crm.act.cAssignedUser"), value: a ? a.cAssignedUser : (saved.cSalesperson || (user ? user.username : "")) },
        { id: "dDeadline", label: t("crm.act.dDeadline"), type: "date", value: a ? a.dDeadline : "", help: a ? "" : t("crm.act.dDeadline.help") },
        { id: "dRemindAt", label: t("crm.act.dRemindAt"), type: "datetime-local", value: a ? localDateTime(a.dRemindAt) : "", help: t("crm.act.dRemindAt.help") },
        { id: "cNote", label: t("crm.act.cNote"), type: "textarea", value: a ? messageText(a.cNote) : "" },
      ];
    },
    bind() {
      const form = $("#crmLeadForm");
      if (form) form.addEventListener("submit", (e) => { e.preventDefault(); this.save(); });
      const typeSel = $("#f_cType");
      if (typeSel) typeSel.addEventListener("change", async () => { this.collect(); if (m.cType === "opportunity") await loadStages(m.cTeam); else stages = []; this.render(); $("#f_cType").focus(); });
      const teamSel = $("#f_cTeam");
      if (teamSel && isNew) teamSel.addEventListener("change", async () => { this.collect(); m.cStage = ""; if (m.cType === "opportunity") await loadStages(m.cTeam); this.render(); $("#f_cTeam").focus(); });
      if ($("#crmAutoProb")) $("#crmAutoProb").addEventListener("click", async () => {
        this.collect();
        m.dProbability = saved.dAutoProbability || "";
        m._probAuto = true; // the only way a save sends lProbabilityManual: false (back to automatic)
        try { await this.save(); } finally { if (m) delete m._probAuto; }
      });
      $$("[data-stage-to]").forEach((b) => b.addEventListener("click", () => {
        this.moveTo(b.dataset.stageTo);
      }));
      $$("[data-act]").forEach((b) => b.addEventListener("click", () => this.action(b.dataset.act)));
      if ($("#crmActsRetry")) $("#crmActsRetry").addEventListener("click", async () => { acts = null; actsError = null; this.render(); await loadActs(); if (live()) this.render(); });
      if ($("#crmQuote")) $("#crmQuote").addEventListener("click", () => this.quote());
      if ($("#crmQuotesRetry")) $("#crmQuotesRetry").addEventListener("click", async () => { quotes = { items: null, hidden: false, error: null }; this.render(); await loadQuotes(); if (live()) this.render(); });
      if ($("#crmRelRetry")) $("#crmRelRetry").addEventListener("click", async () => { related = null; relError = null; this.render(); await loadRelated(); if (live()) this.render(); });
      if ($("#crmTlRetry")) $("#crmTlRetry").addEventListener("click", async () => { timeline = null; tlError = null; this.render(); await loadTimeline(false); if (live()) this.render(); });
      if ($("#crmTlMore")) $("#crmTlMore").addEventListener("click", async () => {
        tlMore = true; this.render();
        await loadTimeline(true);
        tlMore = false;
        if (live()) { this.render(); if ($("#crmTlMore")) $("#crmTlMore").focus(); }
      });
      const note = $("#crmNoteForm");
      if (note) note.addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = $("#crmNote").value.trim();
        if (!body) { $("#crmNote").focus(); return; }
        try {
          await api(`${API}leads/${no}/messages`, { method: "POST", body: { cBody: body } });
          if (!live()) return;
          await loadTimeline(false);
          this.render();
          $("#crmNote").focus();
        } catch (err) { if (live()) toast(crmErrorText(err), "error"); }
      });
      if ($("#crmPlan")) $("#crmPlan").addEventListener("click", async () => {
        const r = await formDialog({
          title: t("crm.act.plan"), fields: this.activityFields(null), ok: t("crm.act.planOk"),
          submit: (v) => api(`${API}leads/${no}/activities`, { method: "POST", body: v }),
        });
        if (r && live()) { toast(t("crm.act.planned"), "success"); await this.refresh(await api(`${API}leads/${no}`)); }
      });
      const actOf = (id) => (acts || []).find((a) => String(a.id) === String(id));
      $$("[data-done]").forEach((b) => b.addEventListener("click", async () => {
        const a = actOf(b.dataset.done);
        const r = await formDialog({
          title: t("crm.act.doneTitle", { s: a.cSummary }), ok: t("crm.act.done"),
          fields: [{ id: "cFeedback", label: t("crm.act.cFeedback"), type: "textarea", help: t("crm.act.cFeedback.help") }],
          submit: (v) => api(`v1/activities/${a.id}/done`, { method: "POST", body: v }),
        });
        if (r && live()) { toast(t(r.next ? "crm.act.doneNext" : "crm.act.doneOk"), "success"); await this.refresh(await api(`${API}leads/${no}`)); }
      }));
      $$("[data-edit-act]").forEach((b) => b.addEventListener("click", async () => {
        const a = actOf(b.dataset.editAct);
        const r = await formDialog({
          title: t("crm.act.edit"), fields: this.activityFields(a),
          submit: (v) => api(`v1/activities/${a.id}`, { method: "PUT", body: v }),
        });
        if (r && live()) await this.refresh(await api(`${API}leads/${no}`));
      }));
      $$("[data-cancel-act]").forEach((b) => b.addEventListener("click", async () => {
        const a = actOf(b.dataset.cancelAct);
        if (!(await confirmDialog({ title: t("crm.act.cancel"), text: t("crm.act.cancelAsk", { s: a.cSummary }), ok: t("crm.act.cancel"), danger: true }))) return;
        try {
          await api(`v1/activities/${a.id}/cancel`, { method: "POST" });
          if (live()) await this.refresh(await api(`${API}leads/${no}`));
        } catch (e) { if (live()) toast(crmErrorText(e), "error"); }
      }));
    },
    // a draft quote for the customer of the opportunity, then its editor (the saved customer: save a new one first)
    async quote() {
      if (quoting) return;
      if (!saved.cCustomer) {
        toast(t("crm.quote.needCustomer"), "error", 5000);
        $("#crmLive").textContent = t("crm.quote.needCustomer");
        const f = $("#f_cCustomer");
        if (f) f.focus();
        return;
      }
      quoting = true;
      if ($("#crmQuote")) $("#crmQuote").disabled = true;
      try {
        const href = await createQuote(saved);
        if (!live()) return;
        toast(t("crm.quote.created"), "success");
        location.hash = href;
      } catch (e) {
        if (!live()) return;
        toast(crmErrorText(e), "error", 5000);
        if ($("#crmQuote")) { $("#crmQuote").disabled = false; $("#crmQuote").focus(); }
      } finally {
        quoting = false;
      }
    },
    async action(a) {
      if (a === "win") { try { await this.run("win"); } catch (e) { /* shown */ } return; }
      if (a === "restore") { try { await this.run("restore"); } catch (e) { /* shown */ } return; }
      if (a === "delete") {
        if (!(await confirmDialog({ title: t("common.delete"), text: t("crm.act.deleteAsk", { n: saved.cName }), ok: t("common.delete"), danger: true }))) return;
        try {
          await api(`${API}leads/${no}`, { method: "DELETE" });
          if (!live()) return;
          toast(t("crm.act.delete.ok"), "success");
          location.hash = "#" + LEAD_ROUTE;
        } catch (e) { if (live()) toast(crmErrorText(e), "error", 5000); }
        return;
      }
      if (a === "lose") {
        const reasons = (lk.crm_lost_reasons || []).map((r) => [r.code, r.label || r.code]);
        const r = await formDialog({
          title: t("crm.act.loseTitle", { n: saved.cName }), danger: true, ok: t("crm.act.lose"),
          text: reasons.length ? t("crm.act.loseText") : t("crm.act.noReasons"),
          fields: [
            { id: "cLostReason", label: t("crm.lead.cLostReason"), type: "select", required: true, options: [["", ""], ...reasons] },
            { id: "cCloseNote", label: t("crm.lead.cCloseNote"), type: "textarea" },
          ],
          submit: (v) => api(`${API}leads/${no}/lose`, { method: "POST", body: v }),
        });
        if (r && live()) { toast(t("crm.act.lose.ok"), "success"); await this.refresh(r); }
        return;
      }
      if (a === "convert") {
        const teams = (lk.crm_teams || []).map((r) => [r.code, r.label || r.code]);
        const customers = (lk.customers || []).map((r) => [r.code, `${r.code}${r.label ? " — " + r.label : ""}`]);
        const r = await formDialog({
          title: t("crm.act.convertTitle"), ok: t("crm.act.convert"), text: t("crm.act.convertText"),
          fields: [
            { id: "cTeam", label: t("crm.lead.cTeam"), type: "select", options: [["", ""], ...teams], value: saved.cTeam },
            { id: "cSalesperson", label: t("crm.lead.cSalesperson"), value: saved.cSalesperson || (user ? user.username : "") },
            customers.length ? { id: "cCustomer", label: t("crm.lead.cCustomer"), type: "select", options: [["", t("crm.act.noCustomer")], ...customers], value: saved.cCustomer }
              : { id: "cCustomer", label: t("crm.lead.cCustomer"), value: saved.cCustomer, help: t("crm.lead.cCustomer.help") },
          ],
          submit: (v) => api(`${API}leads/${no}/convert`, { method: "POST", body: v }),
        });
        if (r && live()) { toast(t("crm.act.convert.ok"), "success"); await this.refresh(r); }
      }
    },
  };
}
