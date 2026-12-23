/* PowerERP: Platform > Platform settings (decision 0038 §3 and §7): the delays of the whole online service (read only
   and purge, 365 days each by default; grace of an overdue payment; notice of a new legal policy), the Turnstile
   site key of the sign-up (its secret stays in ERP_TURNSTILE_SECRET), the platform mail sender (Amazon SES or SMTP)
   with a "send a test" card (inside the form, above Save at its end), and the daily cap of e-mails per company. The
   fields of each card sit on one grid (two a row). A secret is never sent back by the server
   (hasSecret): left empty it is kept, "Remove" clears it. */
import { $, $$, api, esc, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { navGuard } from "../state.js";
import { pageHead } from "../views.js";
import { SECURITY } from "./mail.js";
import { errorText } from "./platform-common.js";

const SCREEN = "platform.settings"; // its help page: help/<lang>/platform.settings.md
export const PROVIDERS = ["ses", "smtp"];
// [field, default] of the delays and the cap (days 1..3650, cap >= 0 on the server)
export const NUMBERS = [["readonlyDays", 365], ["purgeDays", 365], ["billingGraceDays", 7], ["policyNoticeDays", 30], ["mailDailyCap", 2000]];
// The fields of each mail provider (the secret apart)
export const PROVIDER_FIELDS = { ses: ["region", "accessKeyId"], smtp: ["host", "port", "security", "username"] };
export const SECRET_OF = { ses: "secretAccessKey", smtp: "password" };

const intOr = (v) => { const s = String(v == null ? "" : v).trim(); return /^-?\d+$/.test(s) ? Number(s) : s; };

// The body of PUT /api/platform/settings from what is typed: numbers as numbers (a text that is not one is sent as
// it is: the server answers invalid_value), the secret of the provider only when typed, "" to remove it
export function settingsBody(v, clearSecret = false) {
  const body = {};
  NUMBERS.forEach(([k]) => { body[k] = intOr(v[k]); });
  body.turnstileSiteKey = String(v.turnstileSiteKey || "").trim();
  const m = v.mail || {};
  const provider = m.provider || "ses";
  const mail = { provider, fromAddress: String(m.fromAddress || "").trim(), fromName: String(m.fromName || "").trim() };
  ["region", "accessKeyId", "host", "security", "username"].forEach((k) => { mail[k] = String(m[k] == null ? "" : m[k]).trim(); });
  mail.port = String(m.port == null ? "" : m.port).trim() === "" ? null : intOr(m.port);
  const secret = SECRET_OF[provider];
  if (m[secret]) mail[secret] = m[secret];
  else if (clearSecret) mail[secret] = "";
  body.mail = mail;
  return body;
}

export function platformSettingsView() {
  const live = navGuard();
  let s = { mail: { provider: "ses", region: "ca-central-1" } };
  let busy = false;
  const self = {
    async load() { s = await api("platform/settings"); s.mail = { provider: "ses", ...(s.mail || {}) }; },
    // What the form holds now
    values() {
      const v = { mail: {} };
      $$("[data-s]").forEach((el) => { v[el.dataset.s] = el.value; });
      $$("[data-sm]").forEach((el) => { v.mail[el.dataset.sm] = el.value; });
      return v;
    },
    render() {
      if (!live()) return;
      const m = s.mail || {};
      const provider = PROVIDERS.includes(m.provider) ? m.provider : "ses";
      const num = ([k, def], span = 1) => `<div class="field${span > 1 ? " span-" + span : ""}"><label for="ps_${k}">${esc(t("pf.set." + k))}</label>
        <input type="text" inputmode="numeric" id="ps_${k}" data-s="${k}" value="${esc(s[k] == null ? def : s[k])}" aria-describedby="ps_${k}_h">
        <div class="help" id="ps_${k}_h">${esc(t("pf.set." + k + ".help"))}</div></div>`;
      const mailInput = (k, span = 2, attrs = "", type = "text") => `<div class="field span-${span}"><label for="psm_${k}">${esc(t("pf.mail." + k))}</label>
        <input type="${type}" id="psm_${k}" data-sm="${k}" value="${esc(m[k] == null ? "" : m[k])}" autocomplete="off" ${attrs}></div>`;
      // the mail sender on one grid: two fields a row (span 2), port and security share one half
      const security = `<div class="field"><label for="psm_security">${esc(t("mail.security"))}</label><select id="psm_security" data-sm="security"><option value=""></option>
        ${SECURITY.map((x) => `<option value="${x}" ${m.security === x ? "selected" : ""}>${esc(t("mail.security." + x))}</option>`).join("")}</select></div>`;
      const secret = SECRET_OF[provider];
      const providerFields = provider === "ses"
        ? mailInput("region", 2) + mailInput("accessKeyId", 2)
        : mailInput("host", 2) + mailInput("port", 1, 'inputmode="numeric"') + security + mailInput("username", 2);
      const secretField = `<div class="field span-2"><label for="psm_${secret}">${esc(t("pf.mail." + secret))}</label>
        <input type="password" id="psm_${secret}" data-sm="${secret}" autocomplete="new-password" placeholder="${esc(t(m.hasSecret ? "mail.passwordKept" : "mail.passwordNone"))}">
        ${m.hasSecret ? `<label class="check"><input type="checkbox" id="psClear"> ${esc(t("mail.passwordRemove"))}</label>` : ""}</div>`;
      $("#view").innerHTML = pageHead(t("pf.set.title"), t("pf.set.subtitle"), helpButtonOf(SCREEN)) + `
        <form id="psForm" novalidate>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.set.delays"))}</h2></div><div class="card-body">
          <div class="form-grid">${NUMBERS.filter(([k]) => k !== "mailDailyCap").map((n) => num(n)).join("")}</div></div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.set.captcha"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.set.captchaHelp"))}</p>
          <div class="form-grid"><div class="field span-2"><label for="ps_turnstileSiteKey">${esc(t("pf.set.turnstileSiteKey"))}</label>
            <input type="text" id="ps_turnstileSiteKey" data-s="turnstileSiteKey" value="${esc(s.turnstileSiteKey || "")}" autocomplete="off">
            <span class="badge ${s.turnstileSecretSet ? "yes" : "warn"}" id="psSecretState">${esc(t(s.turnstileSecretSet ? "pf.set.secretSet" : "pf.set.secretMissing"))}</span></div></div></div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.set.mail"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.set.mailHelp"))}</p>
          <div class="form-grid">
            <div class="field span-2"><label for="psm_provider">${esc(t("pf.mail.provider"))}</label><select id="psm_provider" data-sm="provider">
              ${PROVIDERS.map((x) => `<option value="${x}" ${x === provider ? "selected" : ""}>${esc(t("pf.mail.provider." + x))}</option>`).join("")}</select></div>
            ${providerFields}${secretField}
            ${mailInput("fromAddress", 2, "", "email")}${mailInput("fromName", 2)}
            ${num(NUMBERS.find(([k]) => k === "mailDailyCap"), 2)}
          </div></div></div>
        <div class="card" id="psTestCard"><div class="card-head"><h2>${esc(t("pf.set.testTitle"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.set.testHelp"))}</p>
          <div class="form-grid"><div class="field span-2"><label for="psTo">${esc(t("mail.testTo"))}</label><input type="email" id="psTo" autocomplete="email"></div></div>
          <div class="form-actions"><button type="button" class="btn" id="psTest">${esc(t("mail.testSend"))}</button></div></div></div>
        <div class="form-bar"><span class="form-bar-gap"></span><button type="submit" class="btn primary" id="psSave">${icon("check", 16)} ${esc(t("common.save"))}</button></div>
        </form>`;
      decorateScreen(SCREEN);
      $("#psm_provider").addEventListener("change", (e) => {
        const v = self.values();
        s = { ...s, ...v, mail: { ...m, ...v.mail, provider: e.target.value } };
        self.render();
      });
      $("#psForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        busy = true; $("#psSave").disabled = true;
        try {
          const saved = await api("platform/settings", { method: "PUT", body: settingsBody(self.values(), !!($("#psClear") && $("#psClear").checked)) });
          if (saved) { s = saved; s.mail = { provider: "ses", ...(s.mail || {}) }; }
          toast(t("pf.saved"), "success");
          busy = false;
          self.render();
        } catch (err) {
          busy = false;
          if (!live()) return;
          $("#psSave").disabled = false;
          toast(errorText(err), "error", 8000);
          const f = String(err.field || "");
          const el = f.startsWith("mail.") ? $("#psm_" + f.slice(5)) : f && $("#ps_" + f);
          if (el) el.focus();
        }
      });
      // Enter in the test address sends the test, not the form (the test card is inside it, above Save)
      $("#psTo").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#psTest").click(); } });
      $("#psTest").addEventListener("click", async () => {
        const to = $("#psTo").value.trim();
        if (!to) { toast(t("err.form"), "error"); $("#psTo").focus(); return; }
        const b = $("#psTest");
        b.disabled = true;
        try {
          await api("platform/settings/mail-test", { method: "POST", body: { to } });
          toast(t("mail.testSent", { to }), "success");
        } catch (err) { toast(errorText(err), "error", 9000); }
        if (live() && $("#psTest")) $("#psTest").disabled = false;
      });
    },
  };
  return self;
}
