/* PowerERP: CRM > CRM setup, the tabs Assignment, Scoring and Web form (decisions 0039 §2.4, §2.7, §2.8, 0041 §2;
   wave W2 task C). Feature crm.advanced of the company's plan: without it the tab says so and links to My plan.
   The rules are edited as rows (add, move up / down, remove) and saved at once; the web form shows its snippet to
   paste on the company's site. Pure helpers (no DOM) are exported for tests/js/crm.test.mjs. */
import { $, $$, api, esc, t, toast } from "../core.js";
import { decorateScreen, helpBase, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { RES } from "../registry.js";
import { canOn, planRoute } from "../routes.js";
import { navGuard } from "../state.js";
import { pageHead, tabsHtml } from "../views.js";
import { API, SALESPERSONS, crmErrorText, tOr, userControl } from "./crm-common.js";
import { confirmDialog } from "./crm-dialog.js";

const SCREEN = "crm.setup";
export const FEATURE = "crm.advanced";
export const ASSIGN_KINDS = ["territory", "source"];
export const SCORE_KINDS = ["source", "territory", "value", "recency", "field"];
export const SCORE_FIELDS = ["cEmail", "cPhone", "cMobile", "cPartnerName", "cContactName", "cWebsite", "cCity", "cProvince", "cFunction", "cNotes", "dExpectedRevenue", "dExpectedClose"];
// the answers that mean "the plan does not open this": the tab shows the upgrade card, not an error
export const PLAN_CODES = ["upgrade_required", "feature_unavailable", "module_locked"];

// ------------------------------------------------------------------ pure helpers
export const blankAssignRule = () => ({ cKind: "territory", cValue: "", cTeam: "", cUser: "" });
export function blankScoreRule(kind = "field") {
  const base = { cKind: kind, iPoints: 10 };
  if (kind === "value") return { ...base, dMin: "10000" };
  if (kind === "recency") return { ...base, iDays: 7 };
  if (kind === "field") return { ...base, cField: "cEmail" };
  return { ...base, cValue: "" };
}
// A rule with another kind keeps its points, and takes the fields of the new kind
export const rekind = (rule, kind) => ({ ...blankScoreRule(kind), iPoints: rule.iPoints });
// Move the row i up (-1) or down (+1); the same list when it is at that end
export function moveRow(rows, i, dir) {
  const j = i + dir;
  if (i < 0 || j < 0 || j >= rows.length) return rows;
  const out = rows.slice();
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}
// The score the rules would give, shown next to the rules as an example: the sum kept between 0 and 100
export const clampScore = (n) => Math.max(0, Math.min(100, Math.round(Number(n) || 0)));
export const maxScore = (rules) => clampScore((rules || []).reduce((s, r) => s + Math.max(0, Number(r.iPoints) || 0), 0));
// The text of a rule in a list (the screen readers read it with its row)
export function ruleText(r) {
  const kind = t("crm.auto.kind." + r.cKind);
  if (r.cKind === "value") return `${kind} ≥ ${r.dMin}`;
  if (r.cKind === "recency") return `${kind} ≤ ${r.iDays} ${t("crm.auto.days")}`;
  if (r.cKind === "field") return `${kind} : ${tOr("crm.lead." + r.cField, r.cField)}`;
  return `${kind} : ${r.cValue || ""}`;
}
// The rows of the screen as the server wants them (numbers as numbers)
export function scoreRulesOut(rules) {
  return rules.map((r) => {
    const out = { cKind: r.cKind, iPoints: Number(r.iPoints) };
    if (r.cKind === "value") out.dMin = String(r.dMin ?? "");
    else if (r.cKind === "recency") out.iDays = Number(r.iDays);
    else if (r.cKind === "field") out.cField = r.cField;
    else out.cValue = r.cValue || "";
    return out;
  });
}

// ------------------------------------------------------------------ drawing helpers
const opt = (v, label, cur) => `<option value="${esc(v)}"${String(v) === String(cur ?? "") ? " selected" : ""}>${esc(label)}</option>`;
const teamOptions = (teams, cur, emptyLabel) => opt("", emptyLabel || "—", cur)
  + teams.map((r) => opt(r.code, r.label ? `${r.code} — ${r.label}` : r.code, cur)).join("")
  + (cur && !teams.some((r) => String(r.code).toLowerCase() === String(cur).toLowerCase()) ? opt(cur, cur, cur) : "");
const check = (id, f, on, label, disabled) => `<label class="check" for="${id}"><input type="checkbox" id="${id}" data-help-f="${f}"${on ? " checked" : ""}${disabled ? " disabled" : ""}> ${esc(t(label))}</label>`;
const field = (id, f, label, input, span = 1, help = "") => `<div class="field span-${span}"><label for="${id}">${esc(t(label))}</label>${input}${help ? `<p class="help">${esc(t(help))}</p>` : ""}</div>`;
// What the server says is wrong with the settings kept (decision 0045 §C11): warnings [{error, field, detail: the code}].
// part: "assign" | "web", the section it is shown on
export function warningsHtml(warnings, part) {
  return (Array.isArray(warnings) ? warnings : []).map((w) => {
    const f = w.field === "cSalesperson" ? "cUser" : w.field;
    const v = typeof w.detail === "string" ? w.detail : "";
    const text = tOr(`crm.auto.warn.${part}.${f}`, crmErrorText({ code: w.error, field: w.field })).replace("{v}", () => v).replace(/ {2,}/g, " ");
    return `<div class="crm-auto-warn" role="status">${icon("alert", 16)} <span>${esc(text)}</span></div>`;
  }).join("");
}
const rowTools = (i, n, disabled) => disabled ? "" : `<div class="crm-auto-tools">
    <button type="button" class="btn small crm-auto-icon" data-move="${i}" data-dir="-1" ${i === 0 ? "disabled" : ""} aria-label="${esc(t("crm.auto.up"))}" title="${esc(t("crm.auto.up"))}">${icon("chevron-up", 16)}</button>
    <button type="button" class="btn small crm-auto-icon" data-move="${i}" data-dir="1" ${i === n - 1 ? "disabled" : ""} aria-label="${esc(t("crm.auto.down"))}" title="${esc(t("crm.auto.down"))}">${icon("chevron-down", 16)}</button>
    <button type="button" class="btn small danger crm-auto-icon" data-remove="${i}" aria-label="${esc(t("crm.auto.remove"))}" title="${esc(t("crm.auto.remove"))}">${icon("trash", 16)}</button></div>`;

function upgradeCard() {
  return `<div class="card"><div class="card-body crm-auto-plan">${icon("lock", 18)}
    <div><p><b>${esc(t("crm.auto.plan.title"))}</b></p><p class="muted">${esc(t("crm.auto.plan.text"))}</p>
    <a class="btn primary" href="#${planRoute(FEATURE)}">${esc(t("crm.auto.plan.link"))}</a></div></div></div>`;
}
function errorCard(err) {
  return `<div class="card crm-error"><div class="card-body"><p role="alert">${esc(crmErrorText(err))}</p>
    <button type="button" class="btn" id="autoRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div></div>`;
}

// ------------------------------------------------------------------ the screen (one per tab)
// key: crmassign | crmscoring | crmwebform (the resources of resources/crm.js)
export function crmAutomationView(key) {
  const R = RES[key];
  const live = navGuard();
  const base = helpBase(R);
  let data = null; // the settings as the server answered
  let rows = []; // the rules being edited
  let teams = [], people = [];
  let error = null;
  let planLocked = false;
  let busy = false;
  let ran = null; // "Assign now" so far: { team, assigned, left, failed (null: not answered), next: 0 when finished }
  const path = { crmassign: "settings/assignment", crmscoring: "settings/scoring", crmwebform: "settings/web-form" }[key];

  async function load() {
    error = null; planLocked = false;
    try {
      // people: [] when the role may not read them (a text field then, decision 0045 §C5)
      [data, teams, people] = await Promise.all([api(API + path), lookupRows("crm_teams"), key === "crmassign" ? lookupRows(SALESPERSONS) : []]);
      if (!Array.isArray(people)) people = [];
      rows = (data.rules || []).map((r) => ({ ...r }));
    } catch (e) {
      if (PLAN_CODES.includes(e.code)) planLocked = true;
      else error = e;
    }
  }
  const canEdit = () => canOn(R, "edit");

  function head() {
    return pageHead(t(R.title), t(R.sub), helpButtonOf(SCREEN)) + tabsHtml(R);
  }

  // ---- Assignment
  const ranText = () => (ran ? t(ran.failed === null ? "crm.auto.run.done" : "crm.auto.run.done3", { n: ran.assigned, left: ran.left, failed: ran.failed })
    + (ran.next ? " " + t("crm.auto.run.more") : "") : "");
  // Only the result is drawn again: what is typed in the settings and not saved stays
  function showRan() {
    if (!live() || !$("#runText")) return;
    if (ran) $("#run_team").value = ran.team; // changed while it ran: the counts are those of the team sent
    $("#runText").textContent = ranText();
    $("#runMore").hidden = !(ran && ran.next);
  }
  // more: the leads after those already read (iNext sent back as `after`), added to the counts shown
  async function assignNow(more) {
    const from = more ? ran : { team: $("#run_team").value, assigned: 0, left: 0, failed: null, next: 0 };
    const out = await run(() => api(API + "assign", { method: "POST", body: { team: from.team, ...(from.next ? { after: from.next } : {}) } }));
    if (!out) return;
    ran = { team: from.team, assigned: from.assigned + out.assigned, left: from.left + out.left,
      failed: out.failed === undefined ? from.failed : (from.failed || 0) + out.failed, next: out.iNext || 0 };
    showRan();
    if (live() && more && !ran.next && $("#autoRun")) $("#autoRun").focus(); // Continue is gone
  }
  function assignHtml(ro) {
    const list = rows.length ? rows.map((r, i) => `<li class="crm-auto-row" data-row="${i}" aria-label="${esc(t("crm.auto.rule", { n: i + 1 }))}">
        <span class="crm-auto-n">${i + 1}</span><div class="form-grid">
        ${field(`ar_kind_${i}`, "rules.cKind", "crm.auto.cKind", `<select id="ar_kind_${i}" data-r="cKind" data-help-f="rules.cKind"${ro ? " disabled" : ""}>${ASSIGN_KINDS.map((k) => opt(k, t("crm.auto.kind." + k), r.cKind)).join("")}</select>`)}
        ${field(`ar_value_${i}`, "rules.cValue", r.cKind === "source" ? "crm.auto.cValue.source" : "crm.auto.cValue.territory", `<input type="text" id="ar_value_${i}" data-r="cValue" data-help-f="rules.cValue" value="${esc(r.cValue)}" maxlength="200"${ro ? " disabled" : ""}>`)}
        ${field(`ar_team_${i}`, "rules.cTeam", "crm.auto.cTeam", `<select id="ar_team_${i}" data-r="cTeam" data-help-f="rules.cTeam"${ro ? " disabled" : ""}>${teamOptions(teams, r.cTeam)}</select>`)}
        ${field(`ar_user_${i}`, "rules.cUser", "crm.auto.cUser", userControl({ id: `ar_user_${i}`, rows: people, value: r.cUser, ro, attrs: `data-r="cUser" data-help-f="rules.cUser" maxlength="80"` }))}
        </div>${rowTools(i, rows.length, ro)}</li>`).join("")
      : `<li class="empty">${esc(t("crm.auto.noRules"))}</li>`;
    return `<div class="card"><div class="card-head"><h2>${esc(t("crm.auto.assign.title"))}</h2></div><div class="card-body">${warningsHtml(data.warnings, "assign")}
      <p class="help">${esc(t("crm.auto.assign.help"))}</p>
      <div class="form-grid">
        <div class="field span-2">${check("as_enabled", "lEnabled", data.lEnabled, "crm.auto.lEnabled", ro)}</div>
        <div class="field span-2">${check("as_notify", "lNotify", data.lNotify, "crm.auto.lNotify", ro)}</div>
        ${field("as_team", "cDefaultTeam", "crm.auto.cDefaultTeam", `<select id="as_team" data-help-f="cDefaultTeam"${ro ? " disabled" : ""}>${teamOptions(teams, data.cDefaultTeam)}</select>`, 2, "crm.auto.cDefaultTeam.help")}
      </div>
      <h3>${esc(t("crm.auto.rules"))}</h3><p class="help">${esc(t("crm.auto.assign.rulesHelp"))}</p>
      <ol class="crm-auto-rules">${list}</ol>
      ${ro ? "" : `<div class="crm-auto-actions">
        <button type="button" class="btn" id="autoAdd">${icon("plus", 16)} ${esc(t("crm.auto.add"))}</button>
        <button type="button" class="btn primary" id="autoSave" ${busy ? "disabled" : ""}>${esc(t("common.save"))}</button></div>`}
    </div></div>
    ${ro ? "" : `<div class="card"><div class="card-head"><h2>${esc(t("crm.auto.run.title"))}</h2></div><div class="card-body">
      <p class="help">${esc(t("crm.auto.run.help"))}</p>
      <div class="form-grid">${field("run_team", "team", "crm.auto.run.team", `<select id="run_team" data-help-f="team">${teamOptions(teams, ran ? ran.team : "", t("crm.pipe.allTeams"))}</select>`, 2)}</div>
      <div class="crm-auto-actions"><button type="button" class="btn" id="autoRun" ${busy || !data.lEnabled ? "disabled" : ""}>${icon("users", 16)} ${esc(t("crm.auto.run.go"))}</button></div>
      <p id="runText" role="status">${esc(ranText())}</p><div class="crm-auto-actions" id="runMore" ${ran && ran.next ? "" : "hidden"}>
        <button type="button" class="btn primary" id="autoContinue">${esc(t("crm.auto.run.continue"))}</button></div>
    </div></div>`}`;
  }

  // ---- Scoring
  function scoreInputs(r, i, ro) {
    const dis = ro ? " disabled" : "";
    if (r.cKind === "value") return field(`sr_min_${i}`, "rules.dMin", "crm.auto.dMin", `<input type="text" inputmode="decimal" id="sr_min_${i}" data-r="dMin" data-help-f="rules.dMin" value="${esc(r.dMin)}"${dis}>`);
    if (r.cKind === "recency") return field(`sr_days_${i}`, "rules.iDays", "crm.auto.iDays", `<input type="number" min="1" max="3650" id="sr_days_${i}" data-r="iDays" data-help-f="rules.iDays" value="${esc(r.iDays)}"${dis}>`);
    if (r.cKind === "field") return field(`sr_field_${i}`, "rules.cField", "crm.auto.cField", `<select id="sr_field_${i}" data-r="cField" data-help-f="rules.cField"${dis}>${SCORE_FIELDS.map((f) => opt(f, tOr("crm.lead." + f, f), r.cField)).join("")}</select>`);
    return field(`sr_value_${i}`, "rules.cValue", r.cKind === "source" ? "crm.auto.cValue.source" : "crm.auto.cValue.territory", `<input type="text" id="sr_value_${i}" data-r="cValue" data-help-f="rules.cValue" value="${esc(r.cValue)}" maxlength="200"${dis}>`);
  }
  function scoreHtml(ro) {
    const list = rows.length ? rows.map((r, i) => `<li class="crm-auto-row" data-row="${i}" aria-label="${esc(ruleText(r))}">
        <span class="crm-auto-n">${i + 1}</span><div class="form-grid">
        ${field(`sr_kind_${i}`, "rules.cKind", "crm.auto.cKind", `<select id="sr_kind_${i}" data-kind="${i}" data-help-f="rules.cKind"${ro ? " disabled" : ""}>${SCORE_KINDS.map((k) => opt(k, t("crm.auto.kind." + k), r.cKind)).join("")}</select>`)}
        ${scoreInputs(r, i, ro)}
        ${field(`sr_pts_${i}`, "rules.iPoints", "crm.auto.iPoints", `<input type="number" min="-100" max="100" id="sr_pts_${i}" data-r="iPoints" data-help-f="rules.iPoints" value="${esc(r.iPoints)}"${ro ? " disabled" : ""}>`)}
        </div>${rowTools(i, rows.length, ro)}</li>`).join("")
      : `<li class="empty">${esc(t("crm.auto.noScoreRules"))}</li>`;
    return `<div class="card"><div class="card-head"><h2>${esc(t("crm.auto.score.title"))}</h2></div><div class="card-body">
      <p class="help">${esc(t("crm.auto.score.help"))}</p>
      <ol class="crm-auto-rules">${list}</ol>
      <p class="muted" id="scoreMax">${esc(t("crm.auto.score.max", { n: maxScore(rows) }))}</p>
      ${ro ? "" : `<div class="crm-auto-actions">
        <button type="button" class="btn" id="autoAdd">${icon("plus", 16)} ${esc(t("crm.auto.add"))}</button>
        <button type="button" class="btn" id="autoSuggest">${icon("star", 16)} ${esc(t("crm.auto.suggest"))}</button>
        <button type="button" class="btn primary" id="autoSave" ${busy ? "disabled" : ""}>${esc(t("common.save"))}</button>
        <button type="button" class="btn" id="autoRecompute" ${busy ? "disabled" : ""}>${icon("rotate", 16)} ${esc(t("crm.auto.recompute"))}</button></div>`}
    </div></div>`;
  }

  // ---- Web form
  function webHtml(ro) {
    const dis = ro ? " disabled" : "";
    const refused = data.refused && data.refused.count
      ? `<div class="crm-auto-warn" role="status">${icon("alert", 16)} ${esc(t("crm.auto.web.refused", { n: data.refused.count }))} <a href="#${planRoute("")}">${esc(t("crm.auto.plan.link"))}</a></div>` : "";
    const snippet = (lang) => data["snippet" + lang] ? field(`web_snip_${lang}`, "snippet", "crm.auto.web.snippet" + lang,
      `<textarea id="web_snip_${lang}" class="crm-auto-code" rows="8" readonly data-help-f="snippet">${esc(data["snippet" + lang])}</textarea>
       <div class="crm-auto-actions"><button type="button" class="btn" data-copy="${lang}">${icon("file", 16)} ${esc(t("crm.auto.web.copy"))}</button></div>`, 4) : "";
    return `${refused}<div class="card"><div class="card-head"><h2>${esc(t("crm.auto.web.title"))}</h2></div><div class="card-body">${warningsHtml(data.warnings, "web")}
      <p class="help">${esc(t("crm.auto.web.help"))}</p>
      <div class="form-grid">
        <div class="field span-4">${check("web_enabled", "lEnabled", data.lEnabled, "crm.auto.web.lEnabled", ro)}</div>
        ${field("web_rate", "iRatePerHour", "crm.auto.web.iRatePerHour", `<input type="number" min="1" max="1000" id="web_rate" data-help-f="iRatePerHour" value="${esc(data.iRatePerHour)}"${dis}>`, 2, "crm.auto.web.iRatePerHour.help")}
        ${field("web_team", "cTeam", "crm.auto.web.cTeam", `<select id="web_team" data-help-f="cTeam"${dis}>${teamOptions(teams, data.cTeam)}</select>`, 2, "crm.auto.web.cTeam.help")}
        ${field("web_consent_fr", "cConsentFR", "crm.auto.web.cConsentFR", `<textarea id="web_consent_fr" rows="3" maxlength="1000" data-help-f="cConsentFR"${dis}>${esc(data.cConsentFR)}</textarea>`, 2)}
        ${field("web_consent_en", "cConsentEN", "crm.auto.web.cConsentEN", `<textarea id="web_consent_en" rows="3" maxlength="1000" data-help-f="cConsentEN"${dis}>${esc(data.cConsentEN)}</textarea>`, 2)}
      </div>
      <p class="help">${esc(t("crm.auto.web.consentHelp"))}</p>
      ${ro ? "" : `<div class="crm-auto-actions"><button type="button" class="btn primary" id="autoSave" ${busy ? "disabled" : ""}>${esc(t("common.save"))}</button></div>`}
    </div></div>
    <div class="card"><div class="card-head"><h2>${esc(t("crm.auto.web.install"))}</h2></div><div class="card-body">
      ${data.cToken ? `<div class="form-grid">
        ${field("web_token", "cToken", "crm.auto.web.cToken", `<input type="text" id="web_token" readonly value="${esc(data.cToken)}" data-help-f="cToken">`, 2)}
        ${field("web_endpoint", "cEndpoint", "crm.auto.web.cEndpoint", `<input type="text" id="web_endpoint" readonly value="${esc(data.cEndpoint)}" data-help-f="cEndpoint">`, 2)}
        ${snippet("FR")}${snippet("EN")}
      </div>
      <p class="help">${esc(t(data.lCaptcha ? "crm.auto.web.captchaOn" : "crm.auto.web.captchaOff"))}</p>
      ${ro ? "" : `<div class="crm-auto-actions"><button type="button" class="btn danger" id="autoToken" ${busy ? "disabled" : ""}>${icon("rotate", 16)} ${esc(t("crm.auto.web.newToken"))}</button></div>`}`
      : `<p class="empty">${esc(t("crm.auto.web.noToken"))}</p>`}
    </div></div>`;
  }

  // ---- reading the inputs back
  function readRows() {
    $$(".crm-auto-row").forEach((li) => {
      const i = Number(li.dataset.row);
      $$("[data-r]", li).forEach((el) => { rows[i][el.dataset.r] = el.value; });
    });
  }
  function payload() {
    if (key === "crmassign") {
      return { lEnabled: $("#as_enabled").checked, lNotify: $("#as_notify").checked, cDefaultTeam: $("#as_team").value,
        rules: rows.map((r) => ({ cKind: r.cKind, cValue: r.cValue || "", cTeam: r.cTeam || "", cUser: r.cUser || "" })) };
    }
    if (key === "crmscoring") return { rules: scoreRulesOut(rows) };
    return { lEnabled: $("#web_enabled").checked, iRatePerHour: Number($("#web_rate").value), cTeam: $("#web_team").value,
      cConsentFR: $("#web_consent_fr").value, cConsentEN: $("#web_consent_en").value };
  }
  // the field of a 422 answer: focus it (the first row of the rules with that field when the rule is not named)
  function focusError(err) {
    if (!err.field) return;
    const f = CSS.escape(String(err.field)); // the server's field name inside a selector
    const el = $(`[data-help-f="${f}"]`) || $(`[data-help-f="rules.${f}"]`);
    if (el && !el.disabled) el.focus();
  }

  async function run(fn, done) {
    if (busy) return;
    busy = true;
    try {
      const out = await fn();
      if (done) toast(typeof done === "function" ? done(out) : t(done), "success");
      return out;
    } catch (e) {
      if (PLAN_CODES.includes(e.code)) { planLocked = true; view.render(); }
      toast(crmErrorText(e), "error");
      focusError(e);
      return null;
    } finally { busy = false; }
  }

  const view = {
    async load() { await load(); },
    render() {
      if (!live()) return;
      if (planLocked) { $("#view").innerHTML = head() + upgradeCard(); return; }
      if (error) {
        $("#view").innerHTML = head() + errorCard(error);
        $("#autoRetry").addEventListener("click", async () => {
          await load();
          this.render();
          const el = $("#autoRetry") || $("#autoSave"); // the button is gone, or drawn again: the focus stays on the screen
          if (live() && el) el.focus();
        });
        return;
      }
      const ro = !canEdit();
      const body = key === "crmassign" ? assignHtml(ro) : key === "crmscoring" ? scoreHtml(ro) : webHtml(ro);
      $("#view").innerHTML = head() + `<div class="crm-auto">${body}</div>`;
      decorateScreen(SCREEN, base);
      // Copy only reads the snippet: it works for a read-only role too
      $$("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
        const area = $("#web_snip_" + b.dataset.copy);
        try {
          await navigator.clipboard.writeText(area.value);
          toast(t("crm.auto.web.copied"), "success");
        } catch (e) { area.focus(); area.select(); }
      }));
      if (ro) return;
      const redraw = (focusSel, or) => { this.render(); const el = [focusSel, or].filter(Boolean).map((s) => $(s)).find((x) => x && !x.disabled); if (el) el.focus(); };
      const add = $("#autoAdd");
      if (add) add.addEventListener("click", () => {
        readRows();
        rows.push(key === "crmassign" ? blankAssignRule() : blankScoreRule());
        redraw(key === "crmassign" ? `#ar_kind_${rows.length - 1}` : `#sr_kind_${rows.length - 1}`);
      });
      $$("[data-move]").forEach((b) => b.addEventListener("click", () => {
        readRows();
        const i = Number(b.dataset.move), dir = Number(b.dataset.dir);
        rows = moveRow(rows, i, dir);
        redraw(`[data-move="${i + dir}"][data-dir="${dir}"]`, `[data-move="${i + dir}"][data-dir="${-dir}"]`); // at an end: the other arrow
      }));
      $$("[data-remove]").forEach((b) => b.addEventListener("click", () => {
        readRows();
        rows.splice(Number(b.dataset.remove), 1);
        redraw("#autoAdd");
      }));
      $$("[data-kind]").forEach((sel) => sel.addEventListener("change", () => {
        readRows();
        const i = Number(sel.dataset.kind);
        rows[i] = rekind(rows[i], sel.value);
        redraw(`#sr_kind_${i}`);
      }));
      $$("[data-r]").forEach((el) => el.addEventListener("change", () => {
        if (key === "crmassign" && el.dataset.r === "cKind") { readRows(); redraw("#" + el.id); return; } // its label follows the kind
        if (key !== "crmscoring") return;
        readRows();
        const m = $("#scoreMax");
        if (m) m.textContent = t("crm.auto.score.max", { n: maxScore(rows) });
      }));
      const suggest = $("#autoSuggest");
      if (suggest) suggest.addEventListener("click", () => { rows = (data.suggested || []).map((r) => ({ ...r })); redraw("#autoSave"); });
      $("#autoSave").addEventListener("click", async () => {
        if (key !== "crmwebform") readRows();
        const out = await run(() => api(API + path, { method: "PUT", body: payload() }), "crm.auto.saved");
        if (out) { data = out; rows = (out.rules || []).map((r) => ({ ...r })); redraw("#autoSave"); }
      });
      const runBtn = $("#autoRun");
      if (runBtn) {
        runBtn.addEventListener("click", () => assignNow(false));
        $("#autoContinue").addEventListener("click", () => assignNow(true));
        $("#run_team").addEventListener("change", () => { if (!busy) { ran = null; showRan(); } }); // another team: from the start
      }
      const recompute = $("#autoRecompute");
      if (recompute) recompute.addEventListener("click", async () => {
        await run(() => api(API + "scoring/recompute", { method: "POST" }), (out) => t("crm.auto.recompute.done", { n: out.updated }));
      });
      const token = $("#autoToken");
      if (token) token.addEventListener("click", async () => {
        if (!(await confirmDialog({ title: t("crm.confirm.title"), text: t("crm.auto.web.newTokenConfirm"), ok: t("crm.confirm.ok") }))) return;
        const out = await run(() => api(API + "settings/web-form/token", { method: "POST" }), "crm.auto.web.newTokenDone");
        if (out) { data = out; redraw("#autoToken"); }
      });
    },
  };
  return view;
}

