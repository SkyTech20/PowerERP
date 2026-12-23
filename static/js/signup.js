/* PowerERP: The public pages of the online service (decision 0038 §4 and §4b), in static/signup.html, French first:
     /signup                     sign up: company, administrator, the terms of service and privacy policy to accept,
                                 an unchecked marketing box (CASL), Cloudflare Turnstile when the operator set a key
     /signup/verify#token=…      the link of the e-mail: creates the account and signs in, then the onboarding
     /signup.html#verify=… | #invite=… | #reset=…   the links the server mails (the key names the page)
     /invite#token=…             an invited user sets a password and accepts the policies
     /reset-password             asks for a password reset link;   /reset-password#token=…   sets the new password
     /legal/terms, /legal/privacy  the current version of a policy (?version=N: an older one)
   The same pages answer at assets/signup.html?page=signup|verify|invite|reset|terms|privacy (no server route
   needed). The token may come after # (never sent to the server, nor in a Referer) or as ?token=. */
import { $, $$, I18N, api, enc, esc, lang, setLangValue, t, toast } from "./core.js";
import { POLICIES, legalFrame } from "./legal.js";

// ------------------------------------------------------------------ Addresses
const PAGE_PATH = /^(.*?\/)(assets\/signup\.html|signup\.html|signup\/verify|signup|verify|invite|reset-password|legal\/terms|legal\/privacy)\/?$/;
const BY_PATH = {
  signup: "signup", "signup/verify": "verify", verify: "verify", invite: "invite", "reset-password": "reset", "legal/terms": "terms", "legal/privacy": "privacy",
};
export const PAGES = ["signup", "verify", "invite", "reset", "terms", "privacy"];
// The links the server mails (<ERP_PUBLIC_URL>/signup.html#verify=…, #invite=…, #reset=…): the key names the page
const LINK_KEYS = ["verify", "invite", "reset"];
const FILES = ["assets/signup.html", "signup.html"];
// The root of the app (where index.html and api/ are) from the path of a public page: "/erp/legal/terms" -> "/erp/".
// static/signup.html runs the same rule before the page loads (its <base>).
export function rootOf(pathname) {
  const m = PAGE_PATH.exec(pathname || "/");
  return m ? m[1] : String(pathname || "/").replace(/[^/]*$/, "");
}
// The page of an address: { page, policy?, token, version }
export function pageOf(pathname, search = "", hash = "") {
  const q = new URLSearchParams(search || "");
  const h = new URLSearchParams(String(hash || "").replace(/^#/, ""));
  const m = PAGE_PATH.exec(pathname || "/");
  const link = LINK_KEYS.find((k) => h.get(k));
  let page = m && !FILES.includes(m[2]) ? BY_PATH[m[2]] : link || q.get("page") || "signup";
  if (!PAGES.includes(page)) page = "signup";
  const token = h.get("token") || (link ? h.get(link) : "") || q.get("token") || "";
  const out = { page, token, version: q.get("version") || "" };
  if (page === "terms" || page === "privacy") { out.policy = page; out.page = "legal"; }
  return out;
}
// The address of another public page, relative to the root (the <base> of the page)
export const pageUrl = (page) => ({ signup: "signup", reset: "reset-password", terms: "legal/terms", privacy: "legal/privacy", login: "./" }[page] || "./");

// ------------------------------------------------------------------ Forms
export const PROVINCES = ["QC", "ON", "NB", "NS", "PE", "NL", "MB", "SK", "AB", "BC", "YT", "NT", "NU"];
export const MIN_PASSWORD = 10; // the password policy of decision 0014 (the server also refuses weak ones)

// What is wrong before sending (the server checks it all again): [code, field] or null
export function checkPassword(password, again) {
  if (!password) return ["required", "password"];
  if (password.length < MIN_PASSWORD) return ["password_short", "password"];
  if (password !== again) return ["password_mismatch", "password2"];
  return null;
}
export function checkSignup(v, versions) {
  for (const f of ["companyName", "name", "email"]) if (!String(v[f] || "").trim()) return ["required", f];
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(String(v.email).trim())) return ["invalid_value", "email"];
  const pw = checkPassword(v.password, v.password2);
  if (pw) return pw;
  if (POLICIES.some((p) => !versions[p] || !v.accept[p])) return ["policy_acceptance_required", "accepted"];
  return null;
}
// The policies accepted, as POST /api/signup and /api/auth/invite/accept want them
export const acceptedList = (versions, accept) => POLICIES.filter((p) => accept[p] && versions[p]).map((p) => ({ policy: p, version: versions[p].version }));
// The body of POST /api/signup (marketing consent: only when the box was checked; the captcha only when there is one)
export function signupBody(v, versions, captcha, locale) {
  const body = {
    companyName: String(v.companyName).trim(), province: v.province || "QC", name: String(v.name).trim(), email: String(v.email).trim(),
    password: v.password, lang: v.lang || locale, accepted: acceptedList(versions, v.accept), locale, marketingConsent: !!v.marketingConsent,
  };
  if (captcha) body.captcha = captcha;
  return body;
}

// Where the app opens after the verification: the onboarding while it is not done (decision 0040 §10), else My plan
export const afterVerify = (r) => (r && r.onboarding && r.onboarding.step && r.onboarding.step !== "done" ? "./#/onboarding" : "./#/account/plan");

// ------------------------------------------------------------------ Page
// The text of an error code: the public pages' own wording first (pub.err.*), then the shared one (err.*).
export const errText = (code, detail) => {
  const key = [`pub.err.${code}`, `err.${code}`].find((k) => t(k) !== k);
  const s = key ? t(key) : t("err.generic");
  return detail && typeof detail !== "object" ? `${s} (${detail})` : s;
};
let config = { signup: true, turnstileSiteKey: "", langs: ["fr", "en"] };
let where = { page: "signup", token: "", version: "" };
let versions = {}; // policy -> { version, effectiveAt } of the current one, in the page's language
let state = {}; // what the user typed (kept when the language changes)
let busy = false;
let widget = null; // the Turnstile widget shown, and its answer
let captcha = "";
let after = null; // the page shown after a step: { kind, ... }

const view = () => $("#pub");
// The message of a field is drawn under that field (in view at 390 px, read with it: aria-describedby, UI report
// A-21); a message of the whole form in #pubError, scrolled into view
function showError(msg, field) {
  $$(".pub-form .field.invalid").forEach((f) => {
    f.classList.remove("invalid");
    const old = f.querySelector(".err");
    if (old) old.remove();
  });
  const el = $("#pubError");
  const input = field && $("#su_" + field);
  const box = input && input.closest ? input.closest(".field") : null;
  if (box && msg) {
    if (el) el.hidden = true;
    box.classList.add("invalid");
    box.insertAdjacentHTML("beforeend", `<div class="err" id="su_${field}_err" role="alert">${esc(msg)}</div>`);
    const ids = (input.getAttribute("aria-describedby") || "").split(" ").filter(Boolean);
    if (!ids.includes(`su_${field}_err`)) input.setAttribute("aria-describedby", [...ids, `su_${field}_err`].join(" "));
    input.setAttribute("aria-invalid", "true");
  } else if (el) {
    el.textContent = msg;
    el.hidden = !msg;
    if (msg && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
  }
  if (input && input.focus) input.focus();
}

// Cloudflare Turnstile, loaded only when the operator set a site key (Platform > Settings)
let turnstileLoad = null;
function loadTurnstile() {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (!turnstileLoad) {
    turnstileLoad = new Promise((ok, ko) => {
      const s = document.createElement("script");
      s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      s.async = true;
      s.onload = () => ok(window.turnstile);
      s.onerror = () => { turnstileLoad = null; ko(new Error("captcha_unavailable")); };
      document.head.appendChild(s);
    });
  }
  return turnstileLoad;
}
async function mountCaptcha() {
  captcha = "";
  widget = null;
  const box = $("#suCaptcha");
  if (!box || !config.turnstileSiteKey) return;
  try {
    const ts = await loadTurnstile();
    if (!box.isConnected) return;
    widget = ts.render(box, {
      sitekey: config.turnstileSiteKey, language: lang, theme: document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light",
      callback: (token) => { captcha = token; }, "expired-callback": () => { captcha = ""; }, "error-callback": () => { captcha = ""; },
    });
  } catch (e) { box.innerHTML = `<div class="alert error">${esc(t("err.captcha_unavailable"))}</div>`; }
}
function resetCaptcha() {
  captcha = "";
  try { if (widget != null && window.turnstile) window.turnstile.reset(widget); } catch (e) { /* drawn again next time */ }
}
const needsCaptcha = () => !!config.turnstileSiteKey && !captcha;
const captchaHtml = () => (config.turnstileSiteKey ? `<div class="pub-captcha" id="suCaptcha" aria-label="${esc(t("pub.captcha"))}"></div>` : "");

// The current version of each policy, in the page's language (404: not published yet)
async function loadVersions() {
  versions = {};
  await Promise.all(POLICIES.map(async (p) => {
    try { const r = await api(`legal/${p}?locale=${enc(lang)}`, { noAuthRedirect: true }); versions[p] = { version: r.version, effectiveAt: r.effectiveAt }; } catch (e) { /* not published */ }
  }));
}

// The policy boxes and the marketing box (CASL: separate, never checked by default, never required)
function consentHtml() {
  const boxes = POLICIES.map((p) => `<label class="check pub-check"><input type="checkbox" id="su_accept_${p}" data-accept="${p}" ${state.accept && state.accept[p] ? "checked" : ""} ${versions[p] ? "" : "disabled"}>
    <span>${esc(t("pub.accept." + p, { link: "\u0000" })).replace("\u0000", `<a href="${pageUrl(p)}" target="_blank" rel="noopener">${esc(t("legal." + p).toLowerCase())}</a>`)}${versions[p] ? ` <span class="muted">(${esc(t("legal.version", { v: versions[p].version }))})</span>` : ""}</span></label>`).join("");
  return `<fieldset class="pub-consent" id="su_accepted" tabindex="-1"><legend>${esc(t("pub.consents"))}</legend>${boxes}
    <label class="check pub-check"><input type="checkbox" id="su_marketingConsent" ${state.marketingConsent ? "checked" : ""}><span>${esc(t("pub.marketing"))}</span></label></fieldset>`;
}
const readConsent = () => {
  state.accept = {};
  $$("[data-accept]").forEach((c) => { state.accept[c.dataset.accept] = c.checked; });
  const m = $("#su_marketingConsent");
  state.marketingConsent = !!(m && m.checked);
};
const input = (id, label, type = "text", attrs = "") => `<div class="field"><label for="su_${id}">${esc(label)}</label>
  <input type="${type}" id="su_${id}" value="${esc(state[id] || "")}" ${attrs}></div>`;
const passwordInputs = () => input("password", t("pub.password"), "password", `autocomplete="new-password" minlength="${MIN_PASSWORD}" aria-describedby="su_pwHelp"`)
  + `<p class="help" id="su_pwHelp">${esc(t("pub.passwordHelp", { n: MIN_PASSWORD }))}</p>`
  + input("password2", t("pub.password2"), "password", 'autocomplete="new-password"');
const card = (title, sub, body) => `<div class="login-card pub-card"><div class="login-title"><h1>${esc(title)}</h1>${sub ? `<p>${esc(sub)}</p>` : ""}</div>${body}</div>`;
const errorBox = () => `<div class="login-error" id="pubError" role="alert" hidden></div>`;
const message = (title, text, links = "") => card(title, "", `<p>${esc(text)}</p>${links}`);
const linkTo = (page, key) => `<a class="btn" href="${pageUrl(page)}">${esc(t(key))}</a>`;

function readForm() {
  $$("#pubForm input[id^='su_'], #pubForm select[id^='su_']").forEach((el) => {
    if (el.type !== "checkbox") state[el.id.slice(3)] = el.value;
  });
  readConsent();
}

// ---- sign up
function renderSignup() {
  if (!config.signup) { view().innerHTML = message(t("pub.signup.title"), t("err.signup_closed"), linkTo("login", "pub.toLogin")); return; }
  if (POLICIES.some((p) => !versions[p])) { view().innerHTML = message(t("pub.signup.title"), t("err.policies_not_published"), linkTo("login", "pub.toLogin")); return; }
  const prov = PROVINCES.map((p) => `<option value="${p}" ${(state.province || "QC") === p ? "selected" : ""}>${esc(t("prov." + p))}</option>`).join("");
  const langs = (config.langs || ["fr", "en"]).filter((l) => I18N[l]).map((l) => `<option value="${l}" ${(state.lang || lang) === l ? "selected" : ""}>${esc(t("pub.lang." + l))}</option>`).join("");
  view().innerHTML = card(t("pub.signup.title"), t("pub.signup.sub"), `<form id="pubForm" class="pub-form" novalidate>
    ${input("companyName", t("pub.companyName"), "text", 'autocomplete="organization" required')}
    <div class="field"><label for="su_province">${esc(t("pub.province"))}</label><select id="su_province">${prov}</select></div>
    ${input("name", t("pub.name"), "text", 'autocomplete="name" required')}
    ${input("email", t("pub.email"), "email", 'autocomplete="email" required')}
    ${passwordInputs()}
    <div class="field"><label for="su_lang">${esc(t("pub.accountLang"))}</label><select id="su_lang">${langs}</select></div>
    ${consentHtml()}${captchaHtml()}${errorBox()}
    <button type="submit" class="btn primary login-submit" id="pubSubmit">${esc(t("pub.signup.submit"))}</button>
    <p class="pub-alt">${esc(t("pub.haveAccount"))} <a href="${pageUrl("login")}">${esc(t("pub.toLogin"))}</a></p></form>`);
  mountCaptcha();
  $("#pubForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    readForm();
    const bad = checkSignup(state, versions);
    if (bad) { showError(bad[0] === "policy_acceptance_required" ? t("pub.acceptBoth") : errText(bad[0]), bad[1]); return; }
    if (needsCaptcha()) { showError(t("pub.captchaFirst")); return; }
    busy = true; $("#pubSubmit").disabled = true;
    try {
      await api("signup", { method: "POST", body: signupBody(state, versions, captcha, lang), noAuthRedirect: true });
      busy = false;
      after = { kind: "sent", email: state.email.trim() };
      state.password = state.password2 = "";
      render();
    } catch (err) {
      busy = false;
      resetCaptcha();
      if ($("#pubSubmit")) $("#pubSubmit").disabled = false;
      if (err.code === "policy_acceptance_required") {
        // a new version was published meanwhile: the boxes are asked again
        await loadVersions();
        state.accept = {};
        renderSignup();
        showError(t("pub.newVersion"), "accepted");
        return;
      }
      showError(errText(err.code, err.detail), err.field);
    }
  });
}

// ---- the e-mail is on its way (resend: the same answer whether the address is known or not)
function renderSent() {
  view().innerHTML = card(t("pub.sent.title"), "", `<p>${esc(t("pub.sent.text", { email: after.email }))}</p>
    <form id="pubForm" class="pub-form" novalidate>${captchaHtml()}${errorBox()}
    <button type="submit" class="btn" id="pubSubmit">${esc(t("pub.sent.resend"))}</button></form>`);
  mountCaptcha();
  $("#pubForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    if (needsCaptcha()) { showError(t("pub.captchaFirst")); return; }
    busy = true; $("#pubSubmit").disabled = true;
    try {
      await api("signup/resend", { method: "POST", body: { email: after.email, ...(captcha ? { captcha } : {}) }, noAuthRedirect: true });
      toast(t("pub.sent.again"), "success", 6000);
    } catch (err) { showError(errText(err.code, err.detail)); }
    busy = false;
    resetCaptcha();
    if ($("#pubSubmit")) $("#pubSubmit").disabled = false;
  });
}

// ---- the link of the e-mail: the account is created and the user signed in
async function runVerify() {
  if (!where.token) { view().innerHTML = message(t("pub.verify.title"), t("err.invalid_token"), linkTo("signup", "pub.signup.again")); return; }
  view().innerHTML = card(t("pub.verify.title"), "", `<p>${esc(t("pub.verify.working"))}</p>`);
  try {
    const r = await api("signup/verify", { method: "POST", body: { token: where.token }, noAuthRedirect: true });
    const name = (r && r.account && r.account.name) || "";
    const next = afterVerify(r);
    view().innerHTML = message(t("pub.verify.done"), t("pub.verify.doneText", { name }), `<a class="btn primary" href="${next}">${esc(t("pub.openApp"))}</a>`);
    setTimeout(() => { location.href = next; }, 2500);
  } catch (err) {
    const links = err.code === "duplicate" ? linkTo("login", "pub.toLogin") + " " + linkTo("reset", "pub.reset.link") : linkTo("signup", "pub.signup.again");
    view().innerHTML = message(t("pub.verify.title"), err.code === "duplicate" ? t("pub.verify.known") : errText(err.code), links);
  }
}

// ---- an invitation: the password and the policies
function renderInvite() {
  if (!where.token) { view().innerHTML = message(t("pub.invite.title"), t("err.invalid_token"), linkTo("login", "pub.toLogin")); return; }
  view().innerHTML = card(t("pub.invite.title"), t("pub.invite.sub"), `<form id="pubForm" class="pub-form" novalidate>
    ${passwordInputs()}${consentHtml()}${errorBox()}
    <button type="submit" class="btn primary login-submit" id="pubSubmit">${esc(t("pub.invite.submit"))}</button></form>`);
  $("#pubForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    readForm();
    const bad = checkPassword(state.password, state.password2);
    if (bad) { showError(errText(bad[0]), bad[1]); return; }
    if (POLICIES.some((p) => !versions[p] || !state.accept[p])) { showError(t("pub.acceptBoth"), "accepted"); return; }
    busy = true; $("#pubSubmit").disabled = true;
    try {
      await api("auth/invite/accept", { method: "POST", body: { token: where.token, password: state.password, accepted: acceptedList(versions, state.accept), locale: lang, marketingConsent: !!state.marketingConsent }, noAuthRedirect: true });
      location.href = "./#/";
    } catch (err) {
      busy = false;
      if ($("#pubSubmit")) $("#pubSubmit").disabled = false;
      if (err.code === "policy_acceptance_required") { await loadVersions(); state.accept = {}; renderInvite(); showError(t("pub.newVersion"), "accepted"); return; }
      showError(errText(err.code, err.detail), err.field);
    }
  });
}

// ---- password reset: the request, then the new password
function renderReset() {
  if (where.token) {
    view().innerHTML = card(t("pub.reset.title"), t("pub.reset.newSub"), `<form id="pubForm" class="pub-form" novalidate>${passwordInputs()}${errorBox()}
      <button type="submit" class="btn primary login-submit" id="pubSubmit">${esc(t("pub.reset.save"))}</button></form>`);
    $("#pubForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (busy) return;
      readForm();
      const bad = checkPassword(state.password, state.password2);
      if (bad) { showError(errText(bad[0]), bad[1]); return; }
      busy = true; $("#pubSubmit").disabled = true;
      try {
        await api("auth/password-reset/confirm", { method: "POST", body: { token: where.token, password: state.password }, noAuthRedirect: true });
        after = { kind: "message", title: t("pub.reset.title"), text: t("pub.reset.done"), links: `<a class="btn primary" href="${pageUrl("login")}">${esc(t("pub.toLogin"))}</a>` };
        busy = false;
        render();
      } catch (err) {
        busy = false;
        if ($("#pubSubmit")) $("#pubSubmit").disabled = false;
        showError(errText(err.code, err.detail), err.field);
      }
    });
    return;
  }
  view().innerHTML = card(t("pub.reset.title"), t("pub.reset.sub"), `<form id="pubForm" class="pub-form" novalidate>
    ${input("email", t("pub.email"), "email", 'autocomplete="email" required')}${captchaHtml()}${errorBox()}
    <button type="submit" class="btn primary login-submit" id="pubSubmit">${esc(t("pub.reset.send"))}</button>
    <p class="pub-alt"><a href="${pageUrl("login")}">${esc(t("pub.toLogin"))}</a></p></form>`);
  mountCaptcha();
  $("#pubForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    readForm();
    const email = String(state.email || "").trim();
    if (!email) { showError(errText("required"), "email"); return; }
    if (needsCaptcha()) { showError(t("pub.captchaFirst")); return; }
    busy = true; $("#pubSubmit").disabled = true;
    try {
      await api("auth/password-reset", { method: "POST", body: { email, ...(captcha ? { captcha } : {}) }, noAuthRedirect: true });
      after = { kind: "message", title: t("pub.reset.title"), text: t("pub.reset.sent", { email }), links: linkTo("login", "pub.toLogin") };
      busy = false;
      render();
    } catch (err) {
      busy = false;
      resetCaptcha();
      if ($("#pubSubmit")) $("#pubSubmit").disabled = false;
      showError(errText(err.code, err.detail), err.field);
    }
  });
}

// ---- a policy: the current version (or ?version=N), sanitized by the server, in a sandboxed frame
async function renderLegal() {
  const policy = where.policy;
  document.body.classList.add("pub-wide"); // the text takes the whole width
  document.title = `${t("legal." + policy)} · Power ERP`;
  view().innerHTML = `<div class="pub-legal"><h1>${esc(t("legal." + policy))}</h1><div class="empty">${esc(t("common.loading"))}</div></div>`;
  try {
    const r = await api(`legal/${enc(policy)}?locale=${enc(lang)}${where.version ? "&version=" + enc(where.version) : ""}`, { noAuthRedirect: true });
    const when = r.effectiveAt ? new Date(r.effectiveAt).toLocaleDateString(lang === "fr" ? "fr-CA" : "en-CA", { year: "numeric", month: "long", day: "numeric" }) : "";
    const other = POLICIES.find((p) => p !== policy);
    view().innerHTML = `<div class="pub-legal"><h1>${esc(t("legal." + policy))}</h1>
      <p class="muted">${esc(t("legal.version", { v: r.version }))}${when ? " · " + esc(t("legal.effective", { d: when })) : ""}${r.locale && r.locale !== lang ? " · " + esc(t("pub.legal.onlyFr")) : ""}</p>
      ${legalFrame(r.content, t("legal." + policy), "legal-frame pub-legal-frame")}
      <p class="pub-alt"><a href="${pageUrl(other)}">${esc(t("legal." + other))}</a> · <a href="${pageUrl("login")}">${esc(t("pub.toLogin"))}</a></p></div>`;
  } catch (err) {
    view().innerHTML = message(t("legal." + policy), err.code === "not_found" ? t("pub.legal.none") : errText(err.code), linkTo("login", "pub.toLogin"));
  }
}

function render() {
  document.documentElement.lang = lang;
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $$(".lang-switch button").forEach((b) => { b.classList.toggle("active", b.dataset.lang === lang); b.setAttribute("aria-pressed", String(b.dataset.lang === lang)); });
  document.title = `${t("pub.title." + where.page)} · Power ERP`;
  if (after && after.kind === "sent") return renderSent();
  if (after && after.kind === "message") { view().innerHTML = message(after.title, after.text, after.links); return; }
  if (where.page === "verify") return runVerify();
  if (where.page === "invite") return renderInvite();
  if (where.page === "reset") return renderReset();
  if (where.page === "legal") return renderLegal();
  return renderSignup();
}

async function start() {
  where = pageOf(location.pathname, location.search, location.hash);
  // French unless the visitor chose English (here or in the app) or the link says so (?lang=en)
  const asked = new URLSearchParams(location.search).get("lang");
  let stored = null;
  try { stored = localStorage.getItem("erp.lang"); } catch (e) { /* none */ }
  setLangValue(I18N[asked] ? asked : I18N[stored] ? stored : "fr");
  // the token leaves the address bar (and the history) once read
  if (where.token && (location.hash || location.search.includes("token="))) {
    const q = new URLSearchParams(location.search);
    q.delete("token");
    history.replaceState(null, "", location.pathname + (q.toString() ? "?" + q : ""));
  }
  $$(".lang-switch button").forEach((b) => b.addEventListener("click", async () => {
    if (b.dataset.lang === lang || busy) return;
    if ($("#pubForm")) readForm();
    setLangValue(b.dataset.lang);
    try { localStorage.setItem("erp.lang", lang); } catch (e) { /* ignore */ }
    if (["signup", "invite"].includes(where.page)) await loadVersions();
    if (where.page !== "verify" || after) render(); // a verification is never sent twice
  }));
  try { config = { ...config, ...(await api("public/config", { noAuthRedirect: true })) }; } catch (e) { /* the defaults: open, no captcha */ }
  if (["signup", "invite"].includes(where.page)) await loadVersions();
  render();
}

// only on static/signup.html (<body class="public-page">), not when a test imports the module
if (typeof document !== "undefined" && document.body && document.body.classList.contains("public-page")) start();
