/* PowerERP: Administration > Mail (decision 0038 §3): how a company sends its e-mails. Without its own server they
   go through the platform's sender ("Company via PowerERP", replies to the company's address, a daily cap); with
   its own SMTP server, through it. The IMAP mailbox is kept for later (CRM). Passwords are never sent back by the
   server (hasSmtpPassword / hasImapPassword): left empty they are kept, "Remove" clears them. The "send a test" card
   is inside the form, above Save at its end (as Platform > Settings). */
import { $, $$, api, enc, esc, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { allowedCompanies, currentCompany, navGuard } from "../state.js";
import { pageHead } from "../views.js";

const SCREEN = "admin.mail"; // its help page: help/<lang>/admin.mail.md
export const SECURITY = ["starttls", "ssl"];
// [field, label, kind, span]
const SMTP = [["smtpHost", "mail.smtpHost", "text", 2], ["smtpPort", "mail.smtpPort", "port", 1], ["smtpSecurity", "mail.security", "security", 1], ["smtpUsername", "mail.username", "text", 2]];
const IMAP = [["imapHost", "mail.imapHost", "text", 2], ["imapPort", "mail.imapPort", "port", 1], ["imapSecurity", "mail.security", "security", 1], ["imapUsername", "mail.username", "text", 2]];
const FROM = [["fromAddress", "mail.fromAddress", "email", 2], ["fromName", "mail.fromName", "text", 2]];

// The body of PUT /api/companies/<id>/mail from what is typed: a password left empty is not sent (kept); a password
// to remove is sent as ""; a port is a number (null when empty)
export function mailBody(values, clear = {}) {
  const body = {};
  for (const [k, v] of Object.entries(values)) {
    if (k === "smtpPassword" || k === "imapPassword") continue;
    body[k] = k.endsWith("Port") ? (String(v).trim() === "" ? null : Number(v)) : v;
  }
  for (const k of ["smtpPassword", "imapPassword"]) {
    if (values[k]) body[k] = values[k];
    else if (clear[k]) body[k] = "";
  }
  return body;
}

const errorText = (err) => err.code === "mail_server_refused" && err.field === "smtpPort" ? t("err.mail_server_refused.smtpPort") : (t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic")) + (err.detail ? ` (${err.detail})` : "");

function inputHtml([f, l, kind, span], s, disabled) {
  const v = s[f] == null ? "" : s[f];
  let input;
  if (kind === "security") {
    input = `<select id="m_${f}" data-m="${f}" data-help-f="${f}" ${disabled ? "disabled" : ""}><option value=""></option>${SECURITY.map((x) => `<option value="${x}" ${v === x ? "selected" : ""}>${esc(t("mail.security." + x))}</option>`).join("")}</select>`;
  } else {
    const type = kind === "email" ? "email" : "text";
    const mode = kind === "port" ? 'inputmode="numeric"' : "";
    input = `<input type="${type}" id="m_${f}" data-m="${f}" data-help-f="${f}" value="${esc(v)}" ${mode} autocomplete="off" ${disabled ? "disabled" : ""}>`;
  }
  return `<div class="field span-${span}"><label for="m_${f}">${esc(t(l))}</label>${input}</div>`;
}
function passwordHtml(f, has, disabled) {
  return `<div class="field span-2"><label for="m_${f}">${esc(t("mail.password"))}</label>
    <input type="password" id="m_${f}" data-m="${f}" data-help-f="${f}" autocomplete="new-password" placeholder="${esc(t(has ? "mail.passwordKept" : "mail.passwordNone"))}" ${disabled ? "disabled" : ""}>
    ${has ? `<label class="check"><input type="checkbox" data-clear="${f}" ${disabled ? "disabled" : ""}> ${esc(t("mail.passwordRemove"))}</label>` : ""}</div>`;
}

export function mailView(companyId) {
  const live = navGuard();
  const companies = allowedCompanies();
  let cid = companyId || (currentCompany() && currentCompany().id) || (companies[0] && companies[0].id);
  let s = {};
  let busy = false;
  return {
    async load() { s = await api(`companies/${enc(cid)}/mail`); },
    render() {
      if (!live()) return;
      const own = !!s.useOwn;
      const picker = companies.length > 1 ? `<div class="card"><div class="card-body"><div class="form-grid"><div class="field span-2"><label for="mailCompany">${esc(t("ctx.company"))}</label>
        <select id="mailCompany">${companies.map((c) => `<option value="${esc(c.id)}" ${String(c.id) === String(cid) ? "selected" : ""}>${esc(c.name || c.code)}</option>`).join("")}</select></div></div></div></div>` : "";
      $("#view").innerHTML = pageHead(t("mail.title"), t("mail.subtitle"), helpButtonOf(SCREEN)) + picker + `
        <form id="mailForm" novalidate>
        <div class="card"><div class="card-head"><h2>${esc(t("mail.sender"))}</h2></div><div class="card-body">
          <label class="check"><input type="checkbox" id="m_useOwn" data-m="useOwn" data-help-f="useOwn" ${own ? "checked" : ""}> ${esc(t("mail.useOwn"))}</label>
          <p class="help">${esc(t(own ? "mail.useOwn.on" : "mail.useOwn.off"))}</p>
          <div class="form-grid">${FROM.map((x) => inputHtml(x, s, false)).join("")}</div></div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("mail.smtp"))}</h2></div><div class="card-body">
          ${own ? "" : `<p class="help">${esc(t("mail.smtpOff"))}</p>`}
          <div class="form-grid">${SMTP.map((x) => inputHtml(x, s, !own)).join("")}${passwordHtml("smtpPassword", s.hasSmtpPassword, !own)}</div></div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("mail.imap"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("mail.imapHelp"))}</p>
          <div class="form-grid">${IMAP.map((x) => inputHtml(x, s, false)).join("")}${passwordHtml("imapPassword", s.hasImapPassword, false)}</div></div></div>
        <div class="card" id="mailTestCard"><div class="card-head"><h2>${esc(t("mail.test"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("mail.testHelp"))}</p>
          <div class="form-grid"><div class="field span-2"><label for="mailTo">${esc(t("mail.testTo"))}</label><input type="email" id="mailTo" data-help-f="testTo" autocomplete="email"></div></div>
          <div class="form-actions"><button type="button" class="btn" id="mailTest">${esc(t("mail.testSend"))}</button></div></div></div>
        <div class="form-bar"><span class="form-bar-gap"></span><button type="submit" class="btn primary" id="mailSave" ${busy ? "disabled" : ""}>${icon("check", 16)} ${esc(t("common.save"))}</button></div>
        </form>`;
      decorateScreen(SCREEN);
      const pick = $("#mailCompany");
      if (pick) pick.addEventListener("change", async () => {
        cid = pick.value;
        try { await this.load(); this.render(); } catch (err) { toast(errorText(err), "error"); }
      });
      $("#m_useOwn").addEventListener("change", (e) => { s = { ...s, ...this.values(), useOwn: e.target.checked }; this.render(); });
      $("#mailForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        const clear = {};
        $$("[data-clear]").forEach((c) => { clear[c.dataset.clear] = c.checked; });
        busy = true; $("#mailSave").disabled = true;
        try {
          // the version read: 409 stale_version when somebody saved since
          s = await api(`companies/${enc(cid)}/mail`, { method: "PUT", body: { ...mailBody(this.values(), clear), iVersion: s.iVersion } });
          toast(t("mail.saved"), "success");
          busy = false;
          this.render();
        } catch (err) {
          busy = false;
          if (!live()) return;
          $("#mailSave").disabled = false;
          toast(errorText(err), "error");
          const el = err.field && $("#m_" + err.field);
          if (el) el.focus();
        }
      });
      // Enter in the test address sends the test, not the form (the test card is inside it, above Save)
      $("#mailTo").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#mailTest").click(); } });
      $("#mailTest").addEventListener("click", async () => {
        const to = $("#mailTo").value.trim();
        if (!to) { toast(t("err.form"), "error"); $("#mailTo").focus(); return; }
        const b = $("#mailTest");
        b.disabled = true;
        try {
          await api(`companies/${enc(cid)}/mail/test`, { method: "POST", body: { to } });
          toast(t("mail.testSent", { to }), "success");
        } catch (err) { toast(errorText(err), "error", 9000); }
        if (live() && $("#mailTest")) $("#mailTest").disabled = false;
      });
    },
    // What the form holds now
    values() {
      const v = {};
      $$("[data-m]").forEach((el) => { v[el.dataset.m] = el.type === "checkbox" ? el.checked : el.value; });
      return v;
    },
  };
}
