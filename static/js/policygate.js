/* PowerERP: The blocking "accept the new version" page (decision 0038 §4b). In the online service every user must
   have accepted the current version of the terms of service and of the privacy policy; when one is newer the server
   answers 403 policy_acceptance_required (detail: [{ policy, version }]) to every route but sign-in, me and
   /api/legal/*. core.js api() calls the handler set here (setPolicyRequiredHandler, as setUnauthorizedHandler):
   the page covers the app until the user accepts (POST /api/legal/accept, one per policy) or signs out. Then the
   screen is shown again. A single-tenant server never answers that code: nothing changes there. */
import { $, $$, api, enc, esc, lang, setPolicyRequiredHandler, t } from "./core.js";
import { POLICIES, legalFrame } from "./legal.js";
import { showLogin } from "./login.js";
import { busy as spin } from "./motion.js";
import { fmtDay } from "./screens/plan.js";
import { dialogOpens } from "./state.js";

let open = false;
let pending = []; // [{ policy, version, effectiveAt? }]
let texts = {}; // policy -> { version, content, effectiveAt } of the version to accept
let busy = false;
// What happens once everything is accepted: the screen is drawn again (main.js routes on hashchange)
let after = () => window.dispatchEvent(new Event("hashchange"));
export function setAfterAccept(fn) { after = fn; }
export const isGateOpen = () => open;

// The policies to accept, in a fixed order (terms first), each once with its highest version
export function normalizePending(detail) {
  const best = {};
  (Array.isArray(detail) ? detail : []).forEach((d) => {
    if (!d || !POLICIES.includes(d.policy)) return;
    if (!best[d.policy] || Number(d.version) > Number(best[d.policy].version)) best[d.policy] = { ...d, version: Number(d.version) };
  });
  return POLICIES.filter((p) => best[p]).map((p) => best[p]);
}

const errorText = (err) => (t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic"));

export function gateHtml(list, txt, error = "") {
  const sections = list.map((p) => {
    const x = txt[p.policy];
    const when = (x && x.effectiveAt) || p.effectiveAt;
    const body = x ? legalFrame(x.content, t("legal." + p.policy)) : `<div class="empty">${esc(t(x === null ? "legal.unavailable" : "common.loading"))}</div>`;
    return `<section class="pg-policy" data-policy="${esc(p.policy)}">
      <h2>${esc(t("legal." + p.policy))} <span class="muted pg-version">${esc(t("legal.version", { v: p.version }))}${when ? " · " + esc(t("legal.effective", { d: fmtDay(when) })) : ""}</span></h2>
      ${body}
      <label class="check"><input type="checkbox" data-pg-accept="${esc(p.policy)}" ${x ? "" : "disabled"}> ${esc(t("legal.accept." + p.policy))}</label></section>`;
  }).join("");
  return `<div class="policy-gate-box card" role="dialog" aria-modal="true" aria-labelledby="pgTitle">
    <div class="card-head"><h1 id="pgTitle">${esc(t("legal.gate.title"))}</h1></div>
    <div class="card-body"><p class="help">${esc(t("legal.gate.text"))}</p>
      ${error ? `<div class="alert error" role="alert">${esc(error)}</div>` : ""}
      ${sections}</div>
    <div class="card-actions pg-bar">
      <button type="button" class="btn" id="pgLogout">${esc(t("auth.logout"))}</button><span class="card-actions-gap"></span>
      <button type="button" class="btn primary" id="pgAccept" disabled>${esc(t("legal.gate.accept"))}</button></div></div>`;
}

// The app behind the page can be neither clicked nor reached with the keyboard while it is shown
function setInert(on) {
  ["#sideNav", "#mainCol"].forEach((s) => { const el = $(s); if (el) { if (on) el.setAttribute("inert", ""); else el.removeAttribute("inert"); } });
}

function host() {
  let el = $("#policyGate");
  if (!el) {
    dialogOpens();
    el = document.createElement("div");
    el.id = "policyGate";
    el.className = "policy-gate";
    document.body.appendChild(el);
  }
  return el;
}

function close() {
  open = false;
  pending = [];
  texts = {};
  busy = false;
  const el = $("#policyGate");
  if (el) el.remove();
  setInert(false);
}

function draw(error) {
  if (!open) return;
  const el = host();
  el.innerHTML = gateHtml(pending, texts, error);
  const boxes = $$("[data-pg-accept]", el);
  const btn = $("#pgAccept", el);
  const sync = () => { btn.disabled = busy || !boxes.length || boxes.some((b) => !b.checked || b.disabled); };
  boxes.forEach((b) => b.addEventListener("change", sync));
  sync();
  btn.addEventListener("click", acceptAll);
  $("#pgLogout", el).addEventListener("click", async () => {
    try { await api("auth/logout", { method: "POST", noAuthRedirect: true }); } catch (e) { /* signed out anyway */ }
    close();
    showLogin();
    history.replaceState(null, "", "#/");
  });
  const first = boxes.find((b) => !b.disabled) || btn;
  if (first && first.focus) first.focus();
}

// The text of each version to accept, in the user's language (the server falls back to French)
async function loadTexts() {
  await Promise.all(pending.map(async (p) => {
    try {
      const r = await api(`legal/${enc(p.policy)}?locale=${enc(lang)}&version=${enc(p.version)}`, { noAuthRedirect: true });
      texts[p.policy] = { version: r.version, content: r.content, effectiveAt: r.effectiveAt };
    } catch (e) { texts[p.policy] = null; }
  }));
}

// What is still to accept, asked again (a version published meanwhile: 409 not_current)
async function reloadPending() {
  pending = normalizePending(await api("legal/pending", { noAuthRedirect: true }));
  texts = {};
}

// Accepts every version shown (the Accept button), then the screen is drawn again
export async function acceptAll() {
  if (busy) return;
  busy = true;
  $("#pgAccept").disabled = true;
  spin($("#pgAccept")); // drawn again, or gone, when the answer is there
  try {
    for (const p of pending) {
      await api("legal/accept", { method: "POST", body: { policy: p.policy, version: p.version, locale: lang }, noAuthRedirect: true });
    }
    close();
    after();
    return;
  } catch (err) {
    busy = false;
    if (err.status === 401) { close(); showLogin(); return; }
    if (err.code === "not_current") {
      try { await reloadPending(); } catch (e) { /* drawn with what is known */ }
      if (!pending.length) { close(); after(); return; }
      draw(t("err.not_current"));
      await loadTexts();
      draw(t("err.not_current"));
      return;
    }
    draw(errorText(err));
  }
}

// core.js calls it on every 403 policy_acceptance_required (several calls of one screen may answer it at once)
export async function showPolicyGate(detail) {
  const list = normalizePending(detail);
  if (open) {
    // a newer version than the one shown: ask again
    const newer = list.some((p) => { const cur = pending.find((x) => x.policy === p.policy); return !cur || cur.version < p.version; });
    if (!newer || busy) return;
  }
  open = true;
  busy = false;
  setInert(true);
  pending = list;
  texts = {};
  if (!pending.length) { try { await reloadPending(); } catch (e) { /* nothing more known */ } }
  if (!pending.length) { close(); return; } // nothing left to accept
  draw();
  await loadTexts();
  draw();
}

setPolicyRequiredHandler((detail) => { showPolicyGate(detail); });
