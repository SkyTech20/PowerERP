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
     the opportunity in the related panel (GET .../quotes; hidden on 404 / 403): crm-quotes.js.
   - Decision 0045: a save sends the version it was read at (409 stale_version: "Reload", the typed values kept until
     then); an action beside the form keeps what is typed and not saved (mergeLead); leaving a changed form asks first;
     the changes of the lead run one after the other (inTurn), each on the version the one before it answered; one that
     gets no answer in time gives its turn back, and the lead is read again before another one is sent;
     converting can create the customer; the activities also open with crm.pipeline:edit. */
import { $, $$, CURRENCIES, api, enc, esc, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupOptions, lookupRows } from "../lookups.js";
import { can, lookupCache, navGuard, user } from "../state.js";
import { pageHead } from "../views.js";
import {
  ACTIVITIES, API, CONSENTS, LEAD_ROUTE, PIPELINE, PRIORITIES, SALESPERSONS, acceptsCards, changeText, changedFields, colon,
  crmErrorText, dayText, descOf, dialogOpen, isMineOverdue, leadActions, leadPayload, leadProblems, localDateTime, lookupLabel, mergeLead,
  messageText, moment, moveCheck, moveRefusalText, redraw, stageColors, stampText, stateBadge, statusBadgeCrm, tOr, typeLabel, userControl, userDialogField,
} from "./crm-common.js";
import { askLeave, confirmDialog, formDialog, guardLeave } from "./crm-dialog.js";
import { bindMore, moreButton } from "./crm-menu.js";
import { QUOTES, canCreateQuote, createQuote, loadQuotes as fetchQuotes, quotesBlockHtml } from "./crm-quotes.js";
import { newIdempotencyKey } from "./quotes.js";
import { customerDuplicatesHtml, duplicateItems, duplicatesHtml, historyItemHtml, relatedHtml, scoreBadge } from "./crm-views.js";

const LANGS = ["fr", "en"];
// The customers lookup is open to the screens listed in permissions.LOOKUP_SCREENS["customers"]; until crm.pipeline is
// one of them, a role with the pipeline only gets an empty list (lookupRows answers [] on a 403) and types the code.
const CUSTOMERS = "customers";
const LOOKUPS = ["crm_teams", "crm_tags", "crm_lost_reasons", "utm_sources", "utm_mediums", "utm_campaigns", "activity_types", CUSTOMERS, SALESPERSONS, "crm_stages"];
const clone = (v) => JSON.parse(JSON.stringify(v));
// How long an action of the form waits for the server (ms); then its result is unknown, not a refusal
export const limits = { answer: 20000 };
// The answer of a call, or an error no_answer when there is none in time, the network fails or a proxy answers for a
// server that does not (502 to 504): a change may have been made or not
export async function answered(call) {
  let late;
  const none = () => Object.assign(new Error("no_answer"), { code: "no_answer" });
  try {
    return await Promise.race([call, new Promise((_, no) => { late = setTimeout(() => no(none()), limits.answer); })]);
  } catch (e) {
    throw !e.status || (e.status >= 502 && e.status <= 504) ? none() : e;
  } finally { clearTimeout(late); }
}
// The same for a read, which changes nothing: no_read
const reading = (call) => answered(call).catch((e) => { throw e.code === "no_answer" ? Object.assign(new Error("no_read"), { code: "no_read" }) : e; });
// What was typed on a new lead after an attempt that had created it without answering: { no, values, moved }; the form
// of that lead takes it, not saved
let carried = null;
const blank = (params) => ({
  cType: params.get("type") === "opportunity" ? "opportunity" : "lead", cName: "", cTeam: params.get("team") || "", cStage: params.get("stage") || "",
  cSalesperson: user ? user.username : "", cPriority: "0", cCustomer: "", cPartnerName: "", cContactName: "", cTitle: "", cEmail: "", cPhone: "",
  cMobile: "", cWebsite: "", cAddress1: "", cAddress2: "", cCity: "", cProvince: "QC", cZipCode: "", cCountry: "CA", cLang: "fr", cFunction: "",
  cConsent: "none", dConsentDate: "", lOptOut: false, dExpectedRevenue: "", cCurrency: "", dProbability: "", cSource: "", cMedium: "",
  cCampaign: "", cReferredBy: "", dExpectedClose: "", cNotes: "", tags: [], cStatus: "open", lActive: true,
});

export function leadView(no, params) {
  const isNew = !no;
  let m = null; // the lead as shown (the form's values, typed and not saved ones included)
  let saved = null; // the lead as the server last answered
  let first = null; // a new lead: the form as it opened
  let drawn = null; // { field: value } as the form was last drawn: another value in the page is one the user typed
  let note = "", noteDrawn = null; // the note being written, never lost by an action beside it
  let stale = false; // the save was refused: somebody else saved the lead since
  const conflicts = new Set(); // the fields changed both here and by somebody else, until saved, reloaded or equal again
  let guard = null; // asks before leaving a changed form
  let posting = false; // a note in flight
  let noteKey = { text: "", key: "" }; // the note last sent and its Idempotency-Key
  let creating = false; // a new lead is being created: the form is inert, until the screen is left or the server refuses
  const createKey = isNew ? newIdempotencyKey() : ""; // one for the screen: it creates one lead, whatever is sent again
  const unanswered = []; // the creations (their JSON) that got no answer: one of them may have created the lead
  let arrival = ""; // said on the form of a lead that an earlier attempt had created
  let left = false; // the lead was created, deleted or is out of reach: nothing more is sent from here
  let line = Promise.resolve(), waiting = 0; // the changes of the lead, one after the other (inTurn)
  let unsure = false; // the lead may have changed on the server: read again before another change
  let lostSave = null; // what a save that got no answer had sent
  const asked = {}; // the last request of each side panel: an older answer is dropped
  let historyRead = Promise.resolve(); // the first page of the history on its way
  let lk = {}; // lookups
  let stages = []; // the stages of its team (the kanban answer: lWon, lFold)
  let colors = {}; // their colours: by the position in the whole answer, as on the kanban
  let acts = null, actsError = null; // its follow-ups
  let timeline = null, tlNext = "", tlError = null, tlMore = false;
  let related = null, relError = null; // the related panel
  let dups = []; // the possible duplicates (task A's route; [] when it is not there or fails)
  let quotes = { items: null, hidden: true, error: null }; // the quotes of the opportunity (hidden until loaded)
  let quoting = false; // a "Create quote" in flight
  let error = null, formError = "", fieldErrors = {};
  const won = moment(400); // just won: the badge and the stage say so once (decision 0046 §D2)
  let barSeen = false; // the stage bar was brought to the current stage, on a narrow screen
  const live = navGuard();
  const may = (a) => can(PIPELINE, a);
  const readOnly = () => (isNew ? !may("create") : !may("edit") || (saved && saved.cStatus !== "open"));
  const last = (panel) => { const n = (asked[panel] = (asked[panel] || 0) + 1); return () => n === asked[panel]; };
  const loadStages = async (team) => {
    const mine = last("stages");
    // the kanban's answer without cards; the stages that take no card are left out, but the lead's own (0045 §C6)
    const own = saved && saved.cStage;
    let next = [], all = [];
    try {
      all = (await reading(api(`${API}pipeline?team=${enc(team || "")}&salesperson=__none__`))).stages;
      next = all.filter((s) => acceptsCards(s) || (s.cCode && s.cCode === own));
    } catch (e) { /* none: the bar is not drawn */ }
    if (mine()) { stages = next; colors = stageColors(all); }
  };
  const loadActs = async () => {
    const mine = last("acts");
    try {
      const r = await reading(api(`${API}leads/${no}/activities`));
      if (mine()) { acts = r.items; actsError = null; }
    } catch (e) { if (mine()) actsError = e; }
  };
  const loadTimeline = async (more) => {
    const mine = last("timeline");
    try {
      const r = await reading(api(`${API}leads/${no}/history?limit=20${more && tlNext ? "&before=" + enc(tlNext) : ""}`));
      if (!mine()) return;
      timeline = more && timeline ? [...timeline, ...r.items] : r.items;
      tlNext = r.next || "";
      tlError = null;
    } catch (e) { if (mine()) tlError = e; }
  };
  const loadRelated = async () => {
    const mine = last("related");
    try {
      const r = await reading(api(`${API}leads/${no}/related`));
      if (mine()) { related = r; relError = null; }
    } catch (e) { if (mine()) relError = e; }
  };
  const loadQuotes = async () => {
    if (!can(QUOTES, "view")) { quotes = { items: [], hidden: true, error: null }; return; }
    const mine = last("quotes");
    const r = await reading(fetchQuotes(no)).catch((e) => ({ items: null, hidden: false, error: e }));
    if (mine()) quotes = r;
  };
  const loadDups = async () => {
    try { dups = duplicateItems(await api(`${API}leads/${no}/duplicates`)).filter((d) => String(d.iNo ?? d.no) !== String(no)); } catch (e) { dups = []; }
  };
  // The lead is no more in the user's scope (handed over to a colleague, 0045 §C2) or deleted: back to the pipeline
  const gone = () => {
    left = true;
    if (guard) guard.allow();
    toast(t("crm.lead.gone"), "", 6000);
    location.hash = "#" + LEAD_ROUTE;
  };
  const focusOn = (el) => { if (el && !dialogOpen()) el.focus(); }; // a dialog that is open keeps the focus
  const say = (msg, kind) => toast(msg, kind, 5000); // read aloud from #toasts: #crmLive is for what has no toast, or it is read twice
  // Runs fn in its turn: the changes of the lead go one after the other, each on the version the one before it answered,
  // so that no answer overtakes another. null, and nothing sent, when the screen was left or still() says no meanwhile.
  // A click that has to wait says so.
  const inTurn = async (fn, { still = () => true, tell = true } = {}) => {
    if (waiting && tell) say(t("crm.lead.waiting"));
    waiting += 1;
    const before = line;
    let free;
    line = new Promise((done) => { free = done; });
    await before;
    const ready = () => live() && !left && still();
    try {
      if (ready() && unsure) await screen.check();
      return ready() ? await fn() : null;
    } finally {
      waiting -= 1;
      free();
    }
  };
  // A change of the lead. No answer in time: its result is unknown, the lead is read again before anything else.
  const write = async (method, path, body, key) => {
    try {
      return await answered(api(path, { method, body, headers: key ? { "Idempotency-Key": key } : {} }));
    } catch (e) {
      if (e.code === "no_answer") screen.again();
      throw e;
    }
  };
  // A dialog that changes the lead: send(values, key) runs in its turn. It can be cancelled while it only waits: then
  // nothing is sent. key: the same for each attempt of the dialog (decision 0042). back: where the focus goes when it
  // closes and the control that opened it is gone.
  const dialogInTurn = (dialog, back, send) => {
    const key = newIdempotencyKey();
    return formDialog({ ...dialog, back, waits: true,
      submit: (v, dlg) => inTurn(async () => { dlg.sending(); await send(v, key); return true; }, { still: dlg.isOpen }) });
  };
  // Has the lead changed since the click on `was`? Then what was asked is not done, and it is said.
  const moved = (was, stage = true) => was.cStatus !== saved.cStatus || was.cType !== saved.cType || (stage && was.cStage !== saved.cStage);
  const changedMeanwhile = () => Object.assign(new Error("changed_meanwhile"), { code: "changed_meanwhile" });
  const screen = {
    async load() {
      if (!guard) guard = guardLeave({ dirty: () => this.dirty(), stay: () => redraw(() => this.render()) });
      try {
        const [rows, lead] = await Promise.all([Promise.all(LOOKUPS.map((k) => lookupRows(k))), isNew ? null : api(`${API}leads/${no}`)]);
        if (!live()) return false;
        const typed = carried && String(carried.no) === String(no) ? carried : null;
        carried = null;
        LOOKUPS.forEach((k, i) => { lk[k] = Array.isArray(rows[i]) ? rows[i] : []; });
        saved = lead;
        m = lead ? clone(lead) : blank(params || new URLSearchParams());
        if (isNew && m.cType === "opportunity" && !m.cTeam && lk.crm_teams.length) m.cTeam = lk.crm_teams[0].code;
        first = clone(m);
        if (typed) {
          Object.assign(m, typed.values);
          arrival = t("crm.lead.alreadyCreated") + (typed.moved ? " " + t("crm.lead.alreadyCreatedStage") : "");
        }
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
      this.collect(); // what was typed since the last drawing
      if (error) {
        drawn = null;
        noteDrawn = null;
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
      const title = isNew ? t(m.cType === "opportunity" ? "crm.lead.newOpp" : "crm.lead.newLead") : saved.cName || t("crm.lead.title");
      const sub = isNew ? "" : `#${saved.iNo} · ${typeLabel(saved.cType)}`;
      const head = pageHead(title, sub, helpButtonOf(PIPELINE)
        + `<a class="btn" href="#${LEAD_ROUTE}">${icon("arrow-left", 16)} ${esc(t("crm.lead.back"))}</a>`
        + (!isNew && canCreateQuote(saved, can) ? `<button type="button" class="btn" id="crmQuote" data-help-f="createQuote" ${quoting ? "disabled" : ""}>${icon("file", 16)} ${esc(t("crm.quote.create"))}</button>` : "")
        + btn("convert", "", "arrow-right") + btn("win", "primary", "check") + btn("lose", "danger", "x") + btn("restore", "", "rotate") + btn("delete", "danger", "trash"));
      const state = isNew ? "" : `<div class="crm-state"><span class="crm-status ${won.cls("won", "just-won")}" ${won.style("won")}>${statusBadgeCrm(saved.cStatus)}</span>${saved.lActive ? "" : ` <span class="badge off">${esc(t("crm.list.archivedOne"))}</span>`}
        ${saved.cStatus === "lost" ? `<span class="muted">${esc(t("crm.lead.lostBecause", { r: lookupLabel(lk.crm_lost_reasons, saved.cLostReason) }))}${saved.cCloseNote ? " — " + esc(saved.cCloseNote) : ""}</span>` : ""}
        ${saved.cStatus !== "open" && saved.dClosed ? `<span class="muted">${esc(t("crm.lead.closedOn", { d: stampText(saved.dClosed), u: saved.cClosedBy || "" }))}</span>` : ""}
        ${saved.iWonOrder ? `<span class="muted">${esc(t("crm.lead.wonByOrder"))}</span>` : ""}${scoreBadge(saved)}${duplicatesHtml(dups)}</div>`;
      $("#view").innerHTML = head + state + this.stageBar() + (isNew ? "" : this.nextHtml()) + `<div class="crm-layout">
        <div class="crm-main">${this.formHtml(ro)}</div>
        ${isNew ? "" : `<aside class="crm-side">${this.relatedCardHtml()}${this.actsHtml()}${this.timelineHtml()}</aside>`}</div>
        <div class="sr-only" id="crmLive" aria-live="polite"></div>`;
      drawn = {};
      $$("#crmLeadForm [data-f], #crmLeadForm [data-tag]").forEach((el) => { drawn[el.dataset.f || "tag:" + el.dataset.tag] = this.valueOf(el); });
      noteDrawn = $("#crmNote") ? $("#crmNote").value : null;
      decorateScreen(PIPELINE);
      this.bind();
    },
    // ---------------------------------------------------------------- the stage bar of an opportunity
    stageBar() {
      if (isNew || saved.cType !== "opportunity" || !stages.length) return "";
      const cur = saved.cStage;
      const ro = !may("edit") || saved.cStatus === "lost" || !!saved.iWonOrder;
      const off = ` <span class="badge off">${esc(t("crm.pipe.inactive"))}</span>`;
      // its stage is not one of the team's active stages (made inactive, another team's) or it has none: said, not clickable
      const lost = stages.some((s) => s.cCode === cur) ? "" : `<li><span class="crm-stage-now" aria-current="step">${esc(cur ? lookupLabel(lk.crm_stages, cur) : t("crm.pipe.noStage"))}${cur ? off : ""}</span></li>`;
      // a progress line: the stages passed have a check, the current one is filled, the others show their number
      const at = stages.findIndex((s) => s.cCode === cur);
      return `<nav class="crm-stagebar" aria-label="${esc(t("crm.lead.cStage"))}" data-help-f="stagebar"><ol>${lost}${stages.map((s, i) => {
        const on = i === at, passed = i < at, cheer = on && s.lWon;
        return `<li class="${on ? "now" : passed ? "passed" : ""} ${colors[s.cCode] || ""}"><button type="button" class="${on ? "on" : ""} ${s.lWon ? "won" : ""} ${cheer ? won.cls("won", "just-won") : ""}" ${cheer ? won.style("won") : ""} data-stage-to="${esc(s.cCode)}" ${on ? 'aria-current="step"' : ""} ${ro ? "disabled" : ""}><span class="crm-step" aria-hidden="true">${passed || cheer ? icon("check", 14) : i + 1}</span><span class="crm-step-name">${esc(descOf(s))}${s.lActive === false ? off : ""}</span></button></li>`;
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
      const stageOpts = stages.filter(acceptsCards).map((s) => `<option value="${esc(s.cCode)}" ${s.cCode === m.cStage ? "selected" : ""}>${esc(descOf(s))}</option>`).join("");
      const currencies = [...new Set([...CURRENCIES, m.cCurrency].filter(Boolean))];
      const auto = !isNew && saved && saved.lProbabilityManual && saved.cStatus === "open" && !ro;
      // the tags of the lead that left the list (made inactive) stay offered: a save does not take them off
      const has = (list, code) => (list || []).some((x) => String(x.cTag || x.code || x).toLowerCase() === code.toLowerCase());
      const tagRows = [...(lk.crm_tags || []), ...((saved || m).tags || []).map((x) => ({ code: String(x.cTag || x) })).filter((r) => !has(lk.crm_tags, r.code))];
      const tags = `<fieldset class="field span-4 crm-tags" data-help-f="tags"><legend>${esc(t("crm.lead.tags"))}</legend>${tagRows.length ? tagRows.map((r) => {
        const on = has(m.tags, r.code);
        return `<label class="crm-tag"><input type="checkbox" data-tag="${esc(r.code)}" ${on ? "checked" : ""} ${ro ? "disabled" : ""}> ${esc(r.label || r.code)}</label>`;
      }).join("") : `<span class="muted">${esc(t("crm.lead.noTags"))}</span>`}</fieldset>`;
      const salesperson = `<div class="field span-2">${lab("cSalesperson")}${userControl({ id: "f_cSalesperson", rows: lk[SALESPERSONS], value: m.cSalesperson, attrs: `data-f="cSalesperson" ${aria("cSalesperson")}`, ro })}${err("cSalesperson")}</div>`;
      const changed = isNew ? [] : changedFields(m, saved);
      conflicts.forEach((f) => { if (!changed.includes(f)) conflicts.delete(f); }); // equal again
      const unsaved = [arrival, ro && changed.length ? t("crm.lead.keptUnsaved") : "",
        conflicts.size ? t("crm.lead.changedElsewhere", { f: [...conflicts].map((f) => tOr("crm.lead." + f, f)).join(", ") }) : ""].filter(Boolean).join(" ");
      const section = (key, body) => `<div class="card crm-section"><div class="card-head"><h2>${esc(t("crm.lead.sec." + key))}</h2></div><div class="card-body"><div class="form-grid">${body}</div></div></div>`;
      const typeField = isNew ? select("cType", plain(["lead", "opportunity"], "crm.type.", m.cType), { help: t("crm.lead.cType.help") }) : "";
      const stageField = m.cType === "opportunity" && isNew ? select("cStage", `<option value=""></option>${stageOpts}`, { help: stages.length ? "" : t("crm.lead.noStages") }) : "";
      return `<form id="crmLeadForm" novalidate ${creating ? 'inert aria-busy="true"' : ""}>
        ${formError ? `<div class="alert error" role="alert" id="crmFormError" tabindex="-1">${esc(formError)}${stale ? ` <button type="button" class="btn small" id="crmReload">${icon("rotate", 14)} ${esc(t("crm.lead.reload"))}</button>` : ""}</div>` : ""}
        ${unsaved ? `<div class="alert warn" role="status" id="crmFormNotice">${esc(unsaved)}</div>` : ""}
        ${section("general", `${text("cName", { span: 2, req: true })}${typeField}${select("cPriority", PRIORITIES.map((p) => `<option value="${p}" ${p === String(m.cPriority) ? "selected" : ""}>${esc(t("crm.priority.n", { n: p }))}</option>`).join(""), { span: typeField ? 1 : 2 })}
          ${lookup("cTeam", "crm_teams", { span: stageField ? 1 : 2 })}${stageField}${salesperson}${tags}`)}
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
          <button type="submit" class="btn primary" id="crmSave">${esc(t("common.save"))}</button></div>`}
      </form>`;
    },
    // ---------------------------------------------------------------- next action, follow-ups, timeline
    nextHtml() {
      const n = saved.nextActivity;
      const type = n ? lookupLabel(lk.activity_types, n.cType) || t("crm.act.activity") : "";
      const own = n && (acts || []).find((a) => String(a.id) === String(n.id));
      const what = n ? n.cSummary || (own && own.cSummary) || type : "";
      return `<section class="card crm-next ${n ? "crm-next-" + esc(n.cState) : "crm-next-none"}" data-help-f="next" aria-labelledby="crmNextTitle">
        <span class="crm-next-icon" aria-hidden="true">${icon(!n ? "bell" : n.cState === "overdue" ? "alert" : "timer", 20)}</span>
        <div class="crm-next-text"><h2 id="crmNextTitle">${esc(t("crm.lead.next"))}</h2>
        ${n ? `<p>${stateBadge(n.cState)} <b>${esc(what)}</b> <span class="muted">${[what === type ? "" : type, dayText(n.dDeadline)].filter(Boolean).map(esc).join(" · ")}</span></p>` : `<p class="muted">${esc(t("crm.lead.noNext"))}</p>`}</div>
        ${may("edit") ? `<button type="button" class="btn ${n ? "" : "primary"}" id="crmPlan">${icon("plus", 16)} ${esc(t("crm.act.plan"))}</button>` : ""}</section>`;
    },
    relatedCardHtml() {
      let body;
      if (relError) body = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(relError))}</p><button type="button" class="btn small" id="crmRelRetry">${esc(t("crm.retry"))}</button></div>`;
      else if (!related) body = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
      else body = relatedHtml(related, { canCustomers: can("sales.customers"), canInvoices: can("sales.invoices") });
      body += quotesBlockHtml(quotes);
      return `<div class="card crm-related" id="crmRelCard" tabindex="-1" data-help-f="related"><div class="card-head"><h2>${esc(t("crm.rel.title"))}</h2></div><div class="card-body">${body}</div></div>`;
    },
    actsHtml() {
      const me = user ? user.username : "";
      let body;
      if (actsError) body = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(actsError))}</p><button type="button" class="btn small" id="crmActsRetry">${esc(t("crm.retry"))}</button></div>`;
      else if (!acts) body = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
      else if (!acts.length) body = `<p class="muted">${esc(t("crm.act.none"))}</p>`;
      else {
        const edit = can(ACTIVITIES, "edit") || may("edit"); // the screen of the record opens them too (0045 §C4)
        body = `<ul class="crm-acts">${acts.map((a) => `<li class="${isMineOverdue(a, me) ? "crm-overdue" : ""}">
          <div class="crm-act-head">${stateBadge(a.cState)} <b>${esc(a.cSummary)}</b></div>
          <div class="muted">${esc(lookupLabel(lk.activity_types, a.cType))} · ${esc(t("crm.act.due", { d: dayText(a.dDeadline) }))} · ${esc(a.cAssignedUser)}${a.dRemindAt ? ` · ${esc(t("crm.act.remind", { d: stampText(a.dRemindAt) }))}` : ""}</div>
          ${a.cFeedback ? `<div class="crm-feedback">${esc(a.cFeedback)}</div>` : ""}
          ${a.cStatus === "open" && edit ? `<div class="crm-act-tools"><button type="button" class="btn small primary" data-done="${a.id}">${icon("check", 14)} ${esc(t("crm.act.done"))}</button>
            ${moreButton(a.id, t("crm.act.moreOne", { s: a.cSummary }))}</div>` : ""}</li>`).join("")}</ul>`;
      }
      return `<div class="card" id="crmActsCard" tabindex="-1" data-help-f="activities"><div class="card-head"><h2>${esc(t("crm.lead.activities"))}</h2></div><div class="card-body">${body}</div></div>`;
    },
    timelineHtml() {
      let list;
      if (tlError && !timeline) list = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(tlError))}</p><button type="button" class="btn small" id="crmTlRetry">${esc(t("crm.retry"))}</button></div>`;
      else if (!timeline) list = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
      else if (!timeline.length) list = `<p class="muted">${esc(t("crm.tl.none"))}</p>`;
      else {
        // the names of the codes of the tracked fields (B-21: "Stage: New → Qualified", not "— → NEW")
        const stageName = (v) => { const s = stages.find((x) => x.cCode === v); return s ? descOf(s) : lookupLabel(lk.crm_stages, v); };
        const names = {
          cStage: stageName, cTeam: (v) => lookupLabel(lk.crm_teams, v), cLostReason: (v) => lookupLabel(lk.crm_lost_reasons, v),
          cSource: (v) => lookupLabel(lk.utm_sources, v), cMedium: (v) => lookupLabel(lk.utm_mediums, v), cCampaign: (v) => lookupLabel(lk.utm_campaigns, v),
        };
        list = `<ol class="crm-timeline">${timeline.map((it) => {
          if (it.type === "audit" || it.type === "document") return historyItemHtml(it);
          if (it.type === "activity") {
            return `<li><div class="crm-tl-head">${icon("timer", 14)} <b>${esc(t("crm.tl.activity"))}</b> ${stateBadge(it.cState)} <span class="muted">${esc(stampText(it.dCreated))} · ${esc(it.cCreatedBy)}</span></div><div>${esc(it.cSummary)}</div></li>`;
          }
          const changes = (it.changes || []).map((c) => { const x = changeText(c, names); return `<li>${esc(x.label + colon())} ${esc(x.from)} → <b>${esc(x.to)}</b></li>`; }).join("");
          const kind = ["note", "tracking", "activity_done"].includes(it.cKind) ? it.cKind : "message";
          return `<li class="crm-tl-${esc(kind)}"><div class="crm-tl-head">${icon(kind === "note" ? "pen" : kind === "activity_done" ? "check" : "info", 14)} <b>${esc(t("crm.tl." + kind))}</b>
            <span class="muted">${esc(stampText(it.dCreated))} · ${esc(it.cAuthor || "")}</span></div>
            ${it.cBody ? `<div class="crm-tl-body">${esc(messageText(it.cBody))}</div>` : ""}${changes ? `<ul class="crm-changes">${changes}</ul>` : ""}</li>`;
        }).join("")}</ol>${tlNext ? `<button type="button" class="btn small" id="crmTlMore" ${tlMore ? 'aria-busy="true"' : ""}>${esc(t(tlMore ? "common.loading" : "crm.tl.more"))}</button>` : ""}
        ${tlError ? `<p class="err" role="alert">${esc(crmErrorText(tlError))}</p>` : ""}`;
      }
      const composer = may("edit") ? `<form id="crmNoteForm" class="crm-note" novalidate><label for="crmNote" class="sr-only">${esc(t("crm.tl.noteLabel"))}</label>
        <textarea id="crmNote" data-help-f="note" rows="2" placeholder="${esc(t("crm.tl.notePh"))}">${esc(note)}</textarea>
        <button type="submit" class="btn small primary">${esc(t("crm.tl.post"))}</button></form>` : "";
      return `<div class="card" id="crmTlCard" tabindex="-1" data-help-f="timeline"><div class="card-head"><h2>${esc(t("crm.lead.timeline"))}</h2></div><div class="card-body">${composer}${list}</div></div>`;
    },
    // ---------------------------------------------------------------- reading the form, saving
    valueOf: (el) => (el.type === "checkbox" ? el.checked : el.value),
    // What the user typed since the form was drawn goes into m (only that: a value the page shows in its own way, such
    // as a language that is not in the list, is not taken for a change)
    collect() {
      if (!live() || !m) return;
      if (drawn) {
        $$("#crmLeadForm [data-f]").forEach((el) => {
          const f = el.dataset.f, v = this.valueOf(el);
          if (drawn[f] === v) return;
          drawn[f] = v;
          m[f] = v;
          if (f === "dProbability") delete m._probAuto; // typed again: no more "back to automatic"
        });
        $$("#crmLeadForm [data-tag]").forEach((el) => {
          const code = el.dataset.tag, key = "tag:" + code;
          if (drawn[key] === el.checked) return;
          drawn[key] = el.checked;
          m.tags = (m.tags || []).filter((x) => String(x.cTag || x).toLowerCase() !== code.toLowerCase());
          if (el.checked) m.tags.push({ cTag: code });
        });
      }
      const n = $("#crmNote");
      if (noteDrawn !== null && n && n.value !== noteDrawn) { noteDrawn = n.value; note = n.value; }
    },
    // Something typed is not saved
    dirty() {
      if (!live() || !m || error) return false;
      this.collect();
      return changedFields(m, isNew ? first : saved).length > 0 || note.trim() !== "";
    },
    async save() {
      if (isNew) { await this.create(); return; }
      const queued = waiting > 0;
      try {
        await inTurn(async () => {
          this.collect();
          // clicked twice: the save before this one has sent everything
          if (queued && !changedFields(m, saved).length && !m._probAuto) return;
          if (readOnly()) { say(t("crm.err.changed_meanwhile"), "error"); return; } // won or lost meanwhile: what is typed stays
          await this.send();
        });
      } catch (e) { if (live()) this.fail(e); } // the lead could not be read again: nothing was sent
    },
    // The checks before a save; what is wrong is shown under its field
    valid() {
      fieldErrors = {};
      formError = "";
      stale = false;
      const problems = leadProblems(m);
      if (!problems.length) return true;
      problems.forEach((p) => { fieldErrors[p.field] = t("err." + p.code); });
      formError = t("crm.lead.fix");
      this.render();
      focusOn($("#f_" + problems[0].field));
      return false;
    },
    // A save refused, or without an answer: said on the form, the values kept
    fail(e, text = "") {
      this.collect();
      stale = e.code === "stale_version";
      formError = text || (stale ? t("crm.lead.stale") : crmErrorText(e));
      if (!stale && e.field && $("#f_" + e.field)) fieldErrors[e.field] = formError;
      this.render();
      focusOn((stale ? $("#crmReload") : e.field ? $("#f_" + e.field) : null) || $("#crmFormError"));
    },
    async send() {
      if (!this.valid()) return;
      const sent = clone(m); // what is typed while the save runs is kept
      if ($("#crmSave")) $("#crmSave").setAttribute("aria-busy", "true"); // (not disabled: it would lose the focus)
      try {
        const r = await write("PUT", `${API}leads/${no}`, leadPayload(m, false));
        if (!live()) return;
        toast(t("crm.lead.saved"), "success");
        this.apply(r, { sent });
        this.draw();
        this.panels();
      } catch (e) {
        if (!live()) return;
        if (e.code === "no_answer") lostSave = sent;
        this.fail(e);
      }
    },
    // A new lead: created once, whatever is clicked or sent again, then its own screen is opened
    async create() {
      if (creating || left) return;
      this.collect();
      if (!this.valid()) return;
      creating = true;
      const sent = clone(m);
      if ($("#crmSave")) $("#crmSave").setAttribute("aria-busy", "true");
      if ($("#crmLeadForm")) { // what would be typed now could not be saved: the form waits
        $("#crmLeadForm").setAttribute("inert", "");
        $("#crmLeadForm").setAttribute("aria-busy", "true");
        $("#crmLive").textContent = t("crm.lead.creating");
      }
      let r;
      try {
        r = await this.postNew(leadPayload(m, true));
      } catch (e) {
        creating = false;
        if (live()) this.fail(e, e.code === "no_answer" ? t("crm.lead.createNoAnswer") : "");
        return;
      }
      if (!live()) return;
      left = true;
      first = sent;
      // created for a colleague: the next read may be a 404 (0045 §C2)
      const outside = await answered(api(`${API}leads/${r.lead.iNo}`)).then(() => false, (e) => e.status === 404);
      if (!live()) return;
      if (r.from) { // an earlier attempt had created it: what was changed since goes to its form, not saved
        if (outside) toast(t("crm.lead.alreadyCreatedGone"), "error", 8000);
        else {
          const values = Object.fromEntries(changedFields(m, r.from).map((f) => [f, m[f]]));
          carried = { no: r.lead.iNo, values, moved: m.cType !== r.from.cType || (m.cStage || "") !== (r.from.cStage || "") };
          toast(t("crm.lead.alreadyCreated"), "", 8000);
        }
      } else toast(t("crm.lead.saved"), "success");
      if (outside) { gone(); return; }
      guard.allow(); // (the form stays inert until the lead's own screen is drawn)
      location.hash = `#${LEAD_ROUTE}/${r.lead.iNo}`;
    },
    // POST of a new lead, always with the key of the screen (decision 0042). A refusal frees the key: a corrected form is
    // taken. idempotency_mismatch: a creation that got no answer was received with other content; the content that made
    // it, sent again, answers that lead. Resolves { lead, from: the content that created it when it is not this one }.
    async postNew(body) {
      const post = (text) => answered(api(`${API}leads`, { method: "POST", body: JSON.parse(text), headers: { "Idempotency-Key": createKey } }));
      const text = JSON.stringify(body);
      try {
        return { lead: await post(text), from: null };
      } catch (e) {
        if (e.code === "no_answer" && !unanswered.includes(text)) unanswered.push(text);
        if (e.code !== "idempotency_mismatch") throw e;
        for (const old of unanswered.filter((x) => x !== text)) {
          try { return { lead: await post(old), from: JSON.parse(old) }; } catch (x) { if (x.code !== "idempotency_mismatch") throw x; }
        }
        throw e;
      }
    },
    // The lead as the server answered it, after a save (sent: what was sent) or an action beside the form. The fields the
    // user changed and did not save keep their value; the others, and the version the next save is made on, are the
    // server's. own: the fields the user's action may change by itself (no conflict); chosen: those the user has just
    // set in a dialog (they win over the form). Nothing is drawn: draw(), then panels().
    apply(answer, { sent = null, own = [], chosen = [] } = {}) {
      const version = (x) => Number(x.iVersion) || 0;
      const lead = version(answer) < version(saved) ? saved : answer; // never back to an older version
      this.collect();
      const base = sent || saved;
      chosen.filter((f) => changedFields(lead, saved).includes(f)).forEach((f) => { m[f] = saved[f]; });
      // one version more after an action: nobody else changed anything
      const alone = sent || (own.length && version(lead) === version(saved) + 1);
      const theirs = alone ? [] : changedFields(lead, saved).filter((f) => !own.includes(f));
      if (sent) { conflicts.clear(); arrival = ""; }
      changedFields(m, base).filter((f) => theirs.includes(f)).forEach((f) => conflicts.add(f));
      const auto = m._probAuto === true && !(sent && sent._probAuto) && lead.lProbabilityManual;
      m = mergeLead(lead, m, base);
      if (auto) { m._probAuto = true; m.dProbability = lead.dAutoProbability || ""; }
      saved = lead;
      if (sent || stale) { formError = ""; fieldErrors = {}; }
      stale = false;
    },
    // The screen drawn again; a control that is gone gives the focus to its card, else to the first action
    draw(to = "") {
      const at = document.activeElement;
      const card = at && at.closest ? at.closest(".card[id]") : null;
      redraw(() => this.render(), { to, or: [...(card ? ["#" + card.id] : []), "[data-act]"] });
    },
    // What is beside the form (stages, follow-ups, history, related), read again after a change; no change waits for it
    async panels() {
      const mine = last("panels");
      historyRead = loadTimeline(false);
      await Promise.all([saved.cType === "opportunity" ? loadStages(saved.cTeam) : null, loadActs(), historyRead, loadRelated(), loadQuotes()]);
      if (!live() || left || !mine()) return; // read again since: that one draws
      if (actsError && actsError.status === 404) { gone(); return; }
      this.drawAfter();
    },
    // Drawn again by itself, just after an action: what the live region says is still to be read
    drawAfter() {
      const said = $("#crmLive") ? $("#crmLive").textContent : "";
      this.draw();
      if (said) $("#crmLive").textContent = said;
    },
    // The lead read again, in a turn: after an action that does not answer it (an activity), or one that got no answer
    async again() {
      unsure = true;
      try { await inTurn(() => null, { tell: false }); } catch (e) { if (live()) toast(crmErrorText(e), "error", 5000); }
    },
    async check() {
      let lead;
      try {
        lead = await reading(api(`${API}leads/${no}`));
      } catch (e) {
        if (!live()) return;
        if (e.status === 404) { gone(); return; }
        throw e;
      }
      if (!live()) return;
      unsure = false;
      const sent = lostSave;
      lostSave = null;
      const kept = !!sent && !changedFields(sent, lead).length; // the save had been made after all
      this.apply(lead, kept ? { sent } : {});
      if (kept) toast(t("crm.lead.saved"), "success");
      else if (sent) formError = t("crm.lead.saveUnsure");
      this.drawAfter();
      this.panels();
    },
    // "Reload" after a stale save: the server's lead in place of what was typed (the user chose it); a note stays
    async reload() {
      try {
        await inTurn(async () => {
          const lead = await reading(api(`${API}leads/${no}`));
          if (!live()) return;
          this.collect(); // the note
          drawn = null;
          m = clone(saved);
          this.apply(lead, { sent: saved });
          this.draw("#f_cName");
          this.panels();
        });
      } catch (e) {
        if (!live()) return;
        if (e.status === 404) gone();
        else toast(crmErrorText(e), "error", 5000);
      }
    },
    // Won, Restore
    async run(action) {
      const was = saved;
      try {
        await inTurn(async () => {
          if (saved.cStatus === { win: "won", restore: "open" }[action]) return; // clicked twice
          if (moved(was, false)) throw changedMeanwhile();
          const r = await write("POST", `${API}leads/${no}/${action}`, {});
          if (!live()) return;
          toast(t("crm.act." + action + ".ok"), "success");
          if (action === "win") won.mark("won");
          this.apply(r, { own: ["dProbability"] });
          this.draw();
          this.panels();
        });
      } catch (e) { if (live()) say(crmErrorText(e), "error"); }
    },
    async moveTo(code) {
      const was = saved;
      try { await inTurn(() => this.move(code, was)); } catch (e) { if (live()) say(crmErrorText(e), "error"); }
    },
    async move(code, was) {
      const from = stages.find((s) => s.cCode === saved.cStage) || { cCode: saved.cStage || "" }, to = stages.find((s) => s.cCode === code);
      const why = moveCheck(from, to, { canEdit: may("edit"), canClose: may("close") });
      if (why === "same") return;
      if (moved(was)) throw changedMeanwhile(); // won by the click before this one: a stage would reopen it
      if (why) { say(moveRefusalText(why), "error"); return; }
      // a won one moved to another stage is reopened by the server (POST .../stage), like on the kanban
      const r = await write("POST", `${API}leads/${no}/stage`, { cStage: code });
      if (!live()) return;
      if (to.lWon) { toast(t("crm.act.win.ok"), "success"); won.mark("won"); }
      this.apply(r, { own: ["dProbability"] });
      this.draw(`[data-stage-to="${CSS.escape(code)}"]`);
      // said once the screen is drawn: the live region of the old one is gone (won: its toast says it)
      if (!to.lWon) $("#crmLive").textContent = t("crm.pipe.moved", { n: saved.cName, s: descOf(to) });
      this.panels();
    },
    activityFields(a) {
      const types = (lk.activity_types || []).map((r) => [r.code, r.label || r.code]);
      return [
        { id: "cType", label: t("crm.act.cType"), type: "select", options: [["", ""], ...types], value: a ? a.cType : (types[0] || [""])[0] },
        { id: "cSummary", label: t("crm.act.cSummary"), value: a ? a.cSummary : "", help: t("crm.act.cSummary.help") },
        userDialogField(lk[SALESPERSONS], { id: "cAssignedUser", label: t("crm.act.cAssignedUser"), value: a ? a.cAssignedUser : (saved.cSalesperson || (user ? user.username : "")) }),
        { id: "dDeadline", label: t("crm.act.dDeadline"), type: "date", value: a ? a.dDeadline : "", help: a ? "" : t("crm.act.dDeadline.help") },
        { id: "dRemindAt", label: t("crm.act.dRemindAt"), type: "datetime-local", value: a ? localDateTime(a.dRemindAt) : "", help: t("crm.act.dRemindAt.help") },
        { id: "cNote", label: t("crm.act.cNote"), type: "textarea", value: a ? messageText(a.cNote) : "" },
      ];
    },
    bind() {
      const draw = (or = "") => redraw(() => this.render(), { or });
      const form = $("#crmLeadForm");
      if (form) form.addEventListener("submit", (e) => { e.preventDefault(); this.save(); });
      const typeSel = $("#f_cType");
      if (typeSel) typeSel.addEventListener("change", async () => { this.collect(); if (m.cType === "opportunity") await loadStages(m.cTeam); else stages = []; if (live()) draw(); });
      const teamSel = $("#f_cTeam");
      if (teamSel && isNew) teamSel.addEventListener("change", async () => { this.collect(); m.cStage = ""; if (m.cType === "opportunity") await loadStages(m.cTeam); if (live()) draw(); });
      if ($("#crmAutoProb")) $("#crmAutoProb").addEventListener("click", async () => {
        this.collect();
        m.dProbability = saved.dAutoProbability || "";
        m._probAuto = true; // the only way a save sends lProbabilityManual: false; kept until a save passes or it is typed again
        await this.save();
      });
      if ($("#crmReload")) $("#crmReload").addEventListener("click", () => this.reload());
      $$("[data-stage-to]").forEach((b) => b.addEventListener("click", () => {
        this.moveTo(b.dataset.stageTo);
      }));
      $$("[data-act]").forEach((b) => b.addEventListener("click", () => this.action(b.dataset.act)));
      if ($("#crmActsRetry")) $("#crmActsRetry").addEventListener("click", async () => { acts = null; actsError = null; draw("#crmActsCard"); await loadActs(); if (live()) draw("#crmActsCard"); });
      if ($("#crmQuote")) $("#crmQuote").addEventListener("click", () => this.quote());
      if ($("#crmQuotesRetry")) $("#crmQuotesRetry").addEventListener("click", async () => { quotes = { items: null, hidden: false, error: null }; draw("#crmRelCard"); await loadQuotes(); if (live()) draw("#crmRelCard"); });
      if ($("#crmRelRetry")) $("#crmRelRetry").addEventListener("click", async () => { related = null; relError = null; draw("#crmRelCard"); await loadRelated(); if (live()) draw("#crmRelCard"); });
      if ($("#crmTlRetry")) $("#crmTlRetry").addEventListener("click", async () => { timeline = null; tlError = null; draw("#crmTlCard"); await loadTimeline(false); if (live()) draw("#crmTlCard"); });
      if ($("#crmTlMore")) $("#crmTlMore").addEventListener("click", async () => {
        if (tlMore) return;
        tlMore = true;
        $("#crmTlMore").setAttribute("aria-busy", "true");
        await historyRead; // read again from the first page after a change: the older ones follow it
        await loadTimeline(true);
        tlMore = false;
        if (live()) draw("#crmTlCard");
      });
      const noteForm = $("#crmNoteForm");
      if (noteForm) noteForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (posting) return;
        const text = $("#crmNote").value;
        if (!text.trim()) { $("#crmNote").focus(); return; }
        posting = true;
        if (noteKey.text !== text) noteKey = { text, key: newIdempotencyKey() }; // sent again without an answer: added once
        try {
          await answered(api(`${API}leads/${no}/messages`, { method: "POST", body: { cBody: text.trim() }, headers: { "Idempotency-Key": noteKey.key } }));
          if (!live()) return;
          noteKey = { text: "", key: "" };
          this.collect(); // the form, and the note if it was written further meanwhile
          if (note === text) note = "";
          this.draw("#crmNote");
          historyRead = loadTimeline(false);
          await historyRead;
          if (live()) this.draw();
        } catch (err) {
          if (live()) say(err.code === "no_answer" ? t("crm.lead.noteNoAnswer") : crmErrorText(err), "error");
        } finally { posting = false; }
      });
      if ($("#crmPlan")) $("#crmPlan").addEventListener("click", () => dialogInTurn({
        title: t("crm.act.plan"), fields: this.activityFields(null), ok: t("crm.act.planOk"),
      }, "#crmPlan", async (v, key) => {
        await write("POST", `${API}leads/${no}/activities`, v, key);
        toast(t("crm.act.planned"), "success");
        this.again();
      }));
      const actOf = (id) => (acts || []).find((a) => String(a.id) === String(id));
      $$("[data-done]").forEach((b) => b.addEventListener("click", () => {
        const a = actOf(b.dataset.done);
        return a && dialogInTurn({
          title: t("crm.act.doneTitle", { s: a.cSummary }), ok: t("crm.act.done"),
          fields: [{ id: "cFeedback", label: t("crm.act.cFeedback"), type: "textarea", help: t("crm.act.cFeedback.help") }],
        }, "#crmActsCard", async (v, key) => {
          const r = await write("POST", `v1/activities/${a.id}/done`, v, key);
          toast(t(r && r.next ? "crm.act.doneNext" : "crm.act.doneOk"), "success");
          this.again();
        });
      }));
      const editAct = (id) => {
        const a = actOf(id);
        return a && dialogInTurn({ title: t("crm.act.edit"), fields: this.activityFields(a) }, "#crmActsCard", async (v) => {
          await write("PUT", `v1/activities/${a.id}`, v);
          toast(t("crm.act.saved"), "success");
          this.again();
        });
      };
      const cancelAct = async (id) => {
        const a = actOf(id);
        if (!a || !(await confirmDialog({ title: t("crm.act.cancel"), text: t("crm.act.cancelAsk", { s: a.cSummary }), ok: t("crm.act.cancel"), danger: true }))) return;
        try {
          await inTurn(async () => {
            await write("POST", `v1/activities/${a.id}/cancel`);
            toast(t("crm.act.cancelled"), "success");
            this.again();
          });
        } catch (e) { if (live()) say(crmErrorText(e), "error"); }
      };
      if ($("#crmActsCard")) bindMore($("#crmActsCard"), (id) => [
        { label: t("crm.act.edit"), icon: "pen", attrs: `data-edit-act="${esc(id)}"`, run: () => editAct(id) },
        { label: t("crm.act.cancel"), icon: "x", attrs: `data-cancel-act="${esc(id)}"`, run: () => cancelAct(id) },
      ]);
      // narrow screen: the current stage is in sight when the lead opens (afterwards the bar stays where the user left it)
      const bar = $(".crm-stagebar"), now = $(".crm-stagebar .on");
      if (bar && now && !barSeen && bar.scrollWidth > bar.clientWidth) {
        const b = bar.getBoundingClientRect(), n = now.getBoundingClientRect(); // (offsetLeft counts from the page, not from the bar)
        bar.scrollLeft = Math.max(0, bar.scrollLeft + n.left - b.left - (b.width - n.width) / 2);
      }
      barSeen = barSeen || !!bar;
    },
    // a draft quote for the customer of the opportunity, then its editor (the saved customer: save a new one first)
    async quote() {
      if (quoting) return;
      const was = saved;
      if (!saved.cCustomer) {
        toast(t("crm.quote.needCustomer"), "error", 5000);
        const f = $("#f_cCustomer");
        if (f) f.focus();
        return;
      }
      if (this.dirty() && !(await askLeave())) return; // the quote opens on another screen
      if (!live()) return;
      quoting = true;
      if ($("#crmQuote")) $("#crmQuote").disabled = true;
      try {
        const href = await inTurn(async () => {
          if (moved(was)) throw changedMeanwhile();
          try { return await answered(createQuote(saved)); } catch (e) {
            if (e.code === "no_answer") this.again(); // it may be in the list of the quotes
            throw e;
          }
        });
        if (!href || !live()) return;
        toast(t("crm.quote.created"), "success");
        guard.allow();
        location.hash = href;
      } catch (e) {
        if (!live()) return;
        quoting = false;
        say(crmErrorText(e), "error");
        if ($("#crmQuote")) { $("#crmQuote").disabled = false; focusOn($("#crmQuote")); }
      } finally {
        quoting = false;
      }
    },
    async action(a) {
      const was = saved;
      if (a === "win" || a === "restore") { await this.run(a); return; }
      if (a === "delete") {
        if (!(await confirmDialog({ title: t("common.delete"), text: t("crm.act.deleteAsk", { n: saved.cName }), ok: t("common.delete"), danger: true }))) return;
        try {
          await inTurn(async () => {
            if (moved(was)) throw changedMeanwhile();
            await write("DELETE", `${API}leads/${no}`);
            if (!live()) return;
            left = true;
            toast(t("crm.act.delete.ok"), "success");
            guard.allow();
            location.hash = "#" + LEAD_ROUTE;
          });
        } catch (e) { if (live()) say(crmErrorText(e), "error"); }
        return;
      }
      if (a === "lose") {
        const reasons = (lk.crm_lost_reasons || []).map((r) => [r.code, r.label || r.code]);
        await dialogInTurn({
          title: t("crm.act.loseTitle", { n: saved.cName }), danger: true, ok: t("crm.act.lose"),
          text: reasons.length ? t("crm.act.loseText") : t("crm.act.noReasons"),
          fields: [
            { id: "cLostReason", label: t("crm.lead.cLostReason"), type: "select", required: true, options: [["", ""], ...reasons] },
            { id: "cCloseNote", label: t("crm.lead.cCloseNote"), type: "textarea" },
          ],
        }, "[data-act]", async (v, key) => {
          if (moved(was, false)) throw changedMeanwhile();
          const r = await write("POST", `${API}leads/${no}/lose`, v, key);
          if (!live()) return;
          toast(t("crm.act.lose.ok"), "success");
          this.apply(r, { own: ["dProbability"] });
          this.draw();
          this.panels();
        });
        return;
      }
      if (a === "convert") await this.convert();
    },
    // Convert (0045 §C8): the opportunity stays a prospect, is linked to a customer, or its customer is created from
    // the lead as it is saved. The customers that look like it are shown as a warning, each with "link it" instead.
    async convert() {
      const was = saved;
      const teams = (lk.crm_teams || []).map((r) => [r.code, r.label || r.code]);
      const customers = (lk.customers || []).map((r) => [r.code, `${r.code}${r.label ? " — " + r.label : ""}`]);
      const has = !!saved.cCustomer;
      const mayCreate = !has && can("sales.customers", "create");
      const actions = [["none", has ? t("crm.conv.keep", { c: lookupLabel(lk.customers, saved.cCustomer) }) : t("crm.conv.none")], ["link", t(has ? "crm.conv.linkOther" : "crm.conv.link")],
        ...(mayCreate ? [["create", t("crm.conv.create")]] : [])];
      const linking = (v) => v.action === "link";
      const from = [saved.cPartnerName, saved.cContactName, saved.cEmail].filter(Boolean).join(", ");
      this.collect();
      const unsaved = changedFields(m, saved).length > 0;
      await dialogInTurn({
        title: t("crm.act.convertTitle"), ok: t("crm.act.convert"), text: t("crm.act.convertText") + (unsaved ? " " + t("crm.conv.unsaved") : ""),
        fields: [
          { id: "cTeam", label: t("crm.lead.cTeam"), type: "select", options: [["", ""], ...teams], value: saved.cTeam, api: "cStage" },
          userDialogField(lk[SALESPERSONS], { id: "cSalesperson", label: t("crm.lead.cSalesperson"), value: saved.cSalesperson || (user ? user.username : "") }),
          { id: "action", label: t("crm.lead.cCustomer"), type: "select", options: actions, value: "none", api: ["cPartnerName", "cEmail", "cTaxGroup", "cCode", "cName"],
            help: mayCreate ? t(saved.cPartnerName ? "crm.conv.createFrom" : "crm.conv.createEmpty", { v: from }) : "" },
          customers.length ? { id: "cCustomer", label: t("crm.conv.which"), type: "select", options: [["", ""], ...customers], required: true, when: linking }
            : { id: "cCustomer", label: t("crm.conv.which"), required: true, when: linking },
        ],
        setup: mayCreate && can("sales.customers") ? (dlg) => this.convertDuplicates(dlg) : null,
      }, "[data-act]", async (v, key) => {
        if (moved(was, false)) throw changedMeanwhile();
        const body = { action: v.action, cTeam: v.cTeam, cSalesperson: v.cSalesperson };
        if (v.action === "link") body.cCustomer = v.cCustomer;
        const r = await write("POST", `${API}leads/${no}/convert`, body, key);
        if (!live()) return;
        toast(t("crm.act.convert.ok"), "success");
        this.apply(r, { own: ["cTeam", "cSalesperson", "cCustomer", "cPartnerName", "dProbability"], chosen: ["cTeam", "cSalesperson", "cCustomer"] });
        this.draw();
        this.panels();
        this.newCustomer(r.cCustomer);
      });
    },
    // A customer that is not in the list kept in memory (just created): the list is read again, here and for every form
    async newCustomer(code) {
      if (!code || (lk[CUSTOMERS] || []).some((r) => r.code === code)) return;
      Object.keys(lookupCache).filter((k) => k === CUSTOMERS || k.startsWith(CUSTOMERS + "&")).forEach((k) => delete lookupCache[k]);
      const rows = await lookupRows(CUSTOMERS);
      if (!Array.isArray(rows) || !live() || left) return;
      lk[CUSTOMERS] = rows;
      this.draw();
    },
    async convertDuplicates(dlg) {
      const q = [["email", saved.cEmail], ["name", saved.cPartnerName || saved.cContactName]].filter(([, v]) => v).map(([k, v]) => `${k}=${enc(v)}`).join("&");
      if (!q) return;
      let items = [];
      try { items = duplicateItems(await api(`v1/customers/duplicates?${q}`)); } catch (e) { return; } // a help only: it never blocks
      if (!items.length || !dlg.isOpen()) return;
      const show = (v) => {
        dlg.note("action", v.action === "create" ? customerDuplicatesHtml(items) : "");
        $$("[data-conv-link]").forEach((b) => b.addEventListener("click", () => {
          dlg.set("action", "link");
          dlg.set("cCustomer", b.dataset.convLink, `${b.dataset.convLink}${b.dataset.name ? " — " + b.dataset.name : ""}`);
          const el = $("#crmd_cCustomer");
          if (el) el.focus();
        }));
      };
      dlg.onChange(show);
      show(dlg.values());
    },
  };
  return screen;
}
