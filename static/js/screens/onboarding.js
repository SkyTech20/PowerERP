/* PowerERP: the onboarding of a new company (decision 0040 §10), #/onboarding. Shown after the sign-up, at the first
   sign-in of the owner, until it is done (GET api/auth/me gives "onboarding": the step; the router opens this screen
   while it is set). The steps are kept by the server on the company, so the wizard resumes where it stopped:
     company        name, province, time zone, currency, language (the country is Canada)
     needs          industry, staff, what the company needs, the first objective
     plan           the plan recommended from the needs (nothing is bought here: My plan does it; "trial" starts the
                    Business trial of the company at once, the owner only)
     first_session  a clean workspace, or the demo data in this company (chosen once)
     maestro        the introduction of Maestro, then the app
   API: GET api/account/onboarding, PUT api/account/onboarding/<step>. */
import { $, $$, api, esc, lang, t, toast } from "../core.js";
import { navGuard, setUser, user } from "../state.js";
import { pageHead } from "../views.js";

export const STEPS = ["company", "needs", "plan", "first_session", "maestro"];
export const DONE = "done";

// The index of a step (done: past the last one)
export const stepIndex = (step) => (step === DONE ? STEPS.length : Math.max(0, STEPS.indexOf(step)));
// The step a user may open: one reached (the server refuses the others with step_not_reached); after the demo first
// session the company step is closed (the server answers invalid_status: the demo rows were made for its settings)
export const reachable = (step, current, firstSession = "") =>
  STEPS.includes(step) && STEPS.indexOf(step) <= stepIndex(current) && !(step === "company" && firstSession === "demo");
// The step shown after saving one: the next one
export const nextStep = (step) => STEPS[STEPS.indexOf(step) + 1] || DONE;
// The time zone of a province (the server's default at the sign-up; the owner may choose another one)
export const PROVINCE_ZONES = {
  QC: "America/Toronto", ON: "America/Toronto", NB: "America/Moncton", NS: "America/Halifax", PE: "America/Halifax",
  NL: "America/St_Johns", MB: "America/Winnipeg", SK: "America/Regina", AB: "America/Edmonton", BC: "America/Vancouver",
  YT: "America/Whitehorse", NT: "America/Yellowknife", NU: "America/Iqaluit",
};

// The body of PUT api/account/onboarding/<step> from what was typed (v: the values of the form)
export function bodyOf(step, v) {
  if (step === "company") {
    return { name: String(v.name || "").trim(), country: "CA", province: v.province, timezone: v.timezone, currency: v.currency || "CAD", lang: v.lang || "fr" };
  }
  if (step === "needs") {
    const needs = (v.needs || []).filter(Boolean);
    const body = { industry: v.industry || "", staffRange: v.staffRange || "", needs };
    if (v.firstObjective && needs.includes(v.firstObjective)) body.firstObjective = v.firstObjective;
    return body;
  }
  if (step === "plan" || step === "first_session") return { choice: v.choice || "" };
  return {};
}

// What is missing before sending (the server checks it again): [code, field] or null
export function checkStep(step, v) {
  if (step === "company") {
    if (!String(v.name || "").trim()) return ["required", "name"];
    if (!v.province) return ["required", "province"];
    if (!v.timezone) return ["required", "timezone"];
  }
  if (step === "needs") {
    if (!v.industry) return ["required", "industry"];
    if (!v.staffRange) return ["required", "staffRange"];
    if (!(v.needs || []).length) return ["required", "needs"];
  }
  if ((step === "plan" || step === "first_session") && !v.choice) return ["required", "choice"];
  return null;
}

// The label of a value, the code itself when there is no text for it
const label = (key, code) => (t(key) !== key ? t(key) : code);
const errOf = (code) => (t("onb.err." + code) !== "onb.err." + code ? t("onb.err." + code) : t("err." + code) !== "err." + code ? t("err." + code) : t("err.generic"));

// The bar of the steps: done, current, to come
export function stepsBar(current, showing, firstSession = "") {
  const at = stepIndex(current);
  return `<ol class="onb-steps">${STEPS.map((s, i) => {
    const cls = [i < at ? "done" : "", s === showing ? "current" : "", i > at ? "todo" : ""].filter(Boolean).join(" ");
    const open = reachable(s, current, firstSession);
    return `<li class="${cls}">${open ? `<a href="#/onboarding/${s}" data-step="${s}">` : "<span>"}${i + 1}. ${esc(t("onb.step." + s))}${open ? "</a>" : "</span>"}</li>`;
  }).join("")}</ol>`;
}

// The plan recommended, as a card (null: before the needs)
export function recommendationHtml(rec) {
  if (!rec) return `<p class="help">${esc(t("onb.plan.noNeeds"))}</p>`;
  const extra = rec.extraSeats ? ` · ${esc(t("onb.plan.extraSeats", { n: rec.extraSeats }))}` : "";
  return `<div class="card onb-reco"><div class="card-body">
    <p class="help">${esc(t("onb.plan.recommended"))}</p>
    <h3>${esc(label("onb.tier." + rec.plan, rec.plan))}</h3>
    <p>${esc(t("onb.plan.seats", { n: rec.seats }))}${extra}</p>
    ${rec.categories.length ? `<p>${rec.categories.map((c) => `<span class="badge">${esc(label("onb.cat." + c, c))}</span>`).join(" ")}</p>` : ""}
    ${rec.assisted ? `<p class="help">${esc(t("onb.plan.assisted"))}</p>` : ""}
    ${rec.coming.length ? `<p class="help">${esc(t("onb.plan.coming", { list: rec.coming.map((n) => label("onb.need." + n, n)).join(", ") }))}</p>` : ""}
    <p class="help">${esc(t("onb.plan.noPurchase"))}</p>
  </div></div>`;
}

// A time zone as people read it: "Newfoundland Time — St. John's" (the browser's name of the zone, in the language),
// never the raw "America/St_Johns" (UI report A-31); the code when the browser has no name for it
const CITY = { St_Johns: "St. John's" };
export function tzLabel(tz) {
  if (!tz) return "";
  const last = String(tz).split("/").pop();
  const city = CITY[last] || last.replace(/_/g, " ");
  let zone = "";
  try {
    const parts = new Intl.DateTimeFormat(lang === "fr" ? "fr-CA" : "en-CA", { timeZone: tz, timeZoneName: "longGeneric" }).formatToParts(new Date());
    zone = (parts.find((p) => p.type === "timeZoneName") || {}).value || "";
  } catch (e) { zone = ""; }
  return zone && !zone.includes("/") ? `${zone} — ${city}` : city;
}

const select = (id, key, values, current, labelKey, show) => `<div class="field"><label for="${id}">${esc(t(key))}<span class="req">*</span></label>
  <select id="${id}">${values.map((v) => `<option value="${esc(v)}"${v === current ? " selected" : ""}>${esc(show ? show(v) : labelKey ? label(labelKey + v, v) : v)}</option>`).join("")}</select></div>`;
const radios = (name, values, current, prefix) => values.map((v) => `<label class="onb-choice"><input type="radio" name="${name}" value="${esc(v)}"${v === current ? " checked" : ""}>
  <span><strong>${esc(t(prefix + v))}</strong><br><span class="help">${esc(t(prefix + v + ".help"))}</span></span></label>`).join("");

// The form of a step, from the state of GET api/account/onboarding
export function stepHtml(step, s) {
  const c = s.company, ch = s.choices;
  if (step === "company") {
    return `<div class="form-grid">
      <div class="field"><label for="onbName">${esc(t("onb.company.name"))}<span class="req">*</span></label><input type="text" id="onbName" value="${esc(c.name)}" maxlength="200" autocomplete="organization"></div>
      <div class="field"><label for="onbCountry">${esc(t("onb.company.country"))}</label><input type="text" id="onbCountry" value="${esc(t("onb.canada"))}" disabled></div>
      ${select("onbProvince", "onb.company.province", ch.provinces, c.province, "prov.")}
      ${select("onbTimezone", "onb.company.timezone", ch.timezones, c.timezone || PROVINCE_ZONES[c.province] || "", "", tzLabel)}
      ${select("onbCurrency", "onb.company.currency", ch.currencies, c.currency, "")}
      ${select("onbLang", "onb.company.lang", ch.langs, c.lang, "onb.lang.")}
    </div>`;
  }
  if (step === "needs") {
    const needs = ch.needs.map((n) => `<label class="onb-need"><input type="checkbox" name="onbNeed" value="${esc(n)}"${c.needs.includes(n) ? " checked" : ""}> ${esc(label("onb.need." + n, n))}</label>`).join("");
    return `<div class="form-grid">
      ${select("onbIndustry", "onb.needs.industry", ["", ...ch.industries], c.industry, "onb.industry.")}
      ${select("onbStaff", "onb.needs.staff", ["", ...ch.staffRanges], c.staffRange, "onb.staff.")}
    </div>
    <fieldset class="choice-group onb-needs"><legend>${esc(t("onb.needs.what"))}<span class="req">*</span></legend>${needs}</fieldset>
    <div class="form-grid">${select("onbObjective", "onb.needs.objective", ["", ...ch.needs], c.firstObjective, "onb.need.").replace('class="field"', 'class="field span-2"')}</div>`;
  }
  if (step === "plan") {
    return recommendationHtml(s.recommendation) + `<fieldset class="choice-group"><legend>${esc(t("onb.plan.how"))}</legend>${radios("onbPlan", ch.plans, "", "onb.plan.choice.")}</fieldset>`;
  }
  if (step === "first_session") {
    const made = s.firstSession;
    return (made ? `<p class="help">${esc(t("onb.first.made"))}</p>` : "") + `<fieldset class="choice-group"><legend>${esc(t("onb.first.how"))}</legend>${radios("onbFirst", ch.firstSessions, made, "onb.first.")}</fieldset>`;
  }
  return `<div class="onb-maestro"><p>${esc(t("onb.maestro.text"))}</p><ul>
    <li>${esc(t("onb.maestro.ask"))}</li><li>${esc(t("onb.maestro.do"))}</li><li>${esc(t("onb.maestro.learn"))}</li></ul></div>`;
}

// What the form of a step holds now
function readStep(step) {
  const val = (id) => ($("#" + id) ? $("#" + id).value : "");
  const checked = (name) => $$(`input[name="${name}"]`).filter((i) => i.checked).map((i) => i.value);
  if (step === "company") return { name: val("onbName"), province: val("onbProvince"), timezone: val("onbTimezone"), currency: val("onbCurrency"), lang: val("onbLang") };
  if (step === "needs") return { industry: val("onbIndustry"), staffRange: val("onbStaff"), needs: checked("onbNeed"), firstObjective: val("onbObjective") };
  if (step === "plan") return { choice: checked("onbPlan")[0] || "" };
  if (step === "first_session") return { choice: checked("onbFirst")[0] || "" };
  return {};
}

// Where the app goes once the wizard is done (the plan chosen: My plan for a trial or a subscription)
export const afterDone = (planChoice) => (planChoice === "trial" || planChoice === "subscribe" || planChoice === "contact" ? "#/account/plan" : "#/");

export function onboardingView(asked) {
  const live = navGuard();
  let s = null; // the state of GET api/account/onboarding
  let showing = null;
  let planChoice = "";
  let busy = false;
  return {
    async load() {
      s = await api("account/onboarding");
      showing = s.done ? null : reachable(asked, s.step, s.firstSession) ? asked : s.step;
    },
    render() {
      if (!live()) return;
      if (!s || s.done) { location.hash = "#/"; return; }
      const i = STEPS.indexOf(showing);
      $("#view").innerHTML = pageHead(t("onb.title"), t("onb.subtitle")) + stepsBar(s.step, showing, s.firstSession) + `
        <form class="card" id="onbForm" novalidate><div class="card-head"><h2>${esc(t("onb.step." + showing))}</h2></div>
          <div class="card-body"><p class="help">${esc(t("onb.help." + showing))}</p>
            <div id="onbError"></div>${stepHtml(showing, s)}
            <div class="onb-actions">
              ${i > 0 && reachable(STEPS[i - 1], s.step, s.firstSession) ? `<button type="button" class="btn" id="onbBack">${esc(t("onb.back"))}</button>` : ""}
              <button type="submit" class="btn primary" id="onbNext">${esc(t(showing === "maestro" ? "onb.finish" : "onb.next"))}</button>
            </div></div></form>`;
      $$("#view [data-step]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); showing = a.dataset.step; this.render(); }));
      if ($("#onbProvince") && $("#onbTimezone")) {
        $("#onbProvince").addEventListener("change", () => { const z = PROVINCE_ZONES[$("#onbProvince").value]; if (z) $("#onbTimezone").value = z; });
      }
      if ($("#onbBack")) $("#onbBack").addEventListener("click", () => { showing = STEPS[i - 1]; this.render(); });
      $("#onbForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        const v = readStep(showing);
        const bad = checkStep(showing, v);
        if (bad) { $("#onbError").innerHTML = `<div class="alert error">${esc(errOf(bad[0]))}</div>`; return; }
        busy = true;
        $("#onbNext").disabled = true;
        try {
          const step = showing;
          s = await api(`account/onboarding/${step}`, { method: "PUT", body: bodyOf(step, v) });
          if (step === "plan") planChoice = v.choice;
          if (step === "plan" && v.choice === "trial") toast(t("onb.plan.trialStarted"), "success"); // the server started it
          if (s.done) {
            try { setUser({ ...user, ...(await api("auth/me")) }); } catch (err) { /* the next screen asks again */ }
            toast(t("onb.welcome"), "success");
            location.hash = afterDone(planChoice);
            return;
          }
          showing = nextStep(step);
          if (step === "first_session" && v.choice === "demo") toast(t("onb.first.loaded"), "success");
          if (live()) this.render();
        } catch (err) {
          if (err.code === "step_not_reached" && s) { showing = s.step; }
          if ($("#onbError")) $("#onbError").innerHTML = `<div class="alert error">${esc(errOf(err.code))}</div>`;
        } finally {
          busy = false;
          if ($("#onbNext")) $("#onbNext").disabled = false;
        }
      });
    },
  };
}
