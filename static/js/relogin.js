/* PowerERP: The sign-in box shown over the screen when the session ended while the user was working (decision 0052).
   The page behind it is inert and keeps what is typed; login.js decides what follows. */
import { api, esc, t } from "./core.js";
import { busy } from "./motion.js";
import { dialogOpens } from "./state.js";

// Why a sign-in was refused (the sign-in page and this box)
export function signInError(e, byEmail) {
  if (e.code === "locked") return t("auth.locked", { n: e.detail || "15" });
  const known = { bad_login: byEmail ? "auth.badEmail" : "auth.bad", too_many_attempts: "auth.throttled", network: "err.network" };
  return t(known[e.code] || "err.generic");
}

export function signInHtml(user, byEmail) {
  const name = byEmail ? user.email || user.username : user.username;
  return `<div class="modal-shade"></div>
    <form class="modal app-dialog" role="dialog" aria-modal="true" aria-labelledby="againTitle" aria-describedby="againText" novalidate>
      <div class="card-head"><h2 id="againTitle">${esc(t("auth.again.title"))}</h2></div>
      <div class="card-body"><p id="againText">${esc(t("auth.again.text"))}</p>
        <div class="field"><label for="againUser">${esc(t(byEmail ? "auth.email" : "auth.username"))}</label>
          <input type="${byEmail ? "email" : "text"}" id="againUser" value="${esc(name || "")}" autocomplete="username" aria-describedby="againError"></div>
        <div class="field"><label for="againPass">${esc(t("auth.password"))}</label>
          <input type="password" id="againPass" autocomplete="current-password" aria-describedby="againError"></div>
        <div class="login-error" id="againError" role="alert" hidden></div></div>
      <div class="card-actions"><button type="button" class="btn" id="againLeave">${esc(t("auth.again.leave"))}</button><span class="card-actions-gap"></span>
        <button type="submit" class="btn primary" id="againOk">${esc(t("auth.signIn"))}</button></div></form>`;
}

// done(me): signed in (the box is closed); leave(): the user gives up what is on the screen. Returns { close }.
export function signInAgain({ user, byEmail, done, leave }) {
  dialogOpens();
  const before = document.activeElement;
  const host = document.createElement("div");
  host.className = "app-dialog-host signin-again";
  host.innerHTML = signInHtml(user, byEmail);
  // the page, and a dialog open over it, can be neither clicked nor reached with the keyboard meanwhile
  const behind = [...document.body.children].filter((el) => el.id !== "toasts" && !el.hasAttribute("inert"));
  document.body.appendChild(host);
  behind.forEach((el) => el.setAttribute("inert", ""));
  const $in = (s) => host.querySelector(s);
  const error = (msg) => { const el = $in("#againError"); el.textContent = msg; el.hidden = !msg; };
  let sending = false, closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    window.removeEventListener("keydown", onKey, true);
    behind.forEach((el) => el.removeAttribute("inert"));
    host.remove();
    if (before && before.isConnected && before.focus) before.focus();
  };
  // on the window: before the keys of a dialog open under this one
  const onKey = (e) => {
    if (e.key !== "Tab" && e.key !== "Escape") return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (e.key === "Escape") return; // no way around it but its buttons
    const all = [...host.querySelectorAll("input, button")].filter((el) => !el.disabled);
    const i = all.indexOf(document.activeElement);
    all[(i + (e.shiftKey ? all.length - 1 : 1) + all.length) % all.length].focus();
  };
  window.addEventListener("keydown", onKey, true);
  $in("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (sending) return;
    const username = $in("#againUser").value.trim(), password = $in("#againPass").value;
    if (!username || !password) { error(t(byEmail ? "auth.missingEmail" : "auth.missing")); return; }
    sending = true;
    error("");
    const stop = busy($in("#againOk"));
    let me = null;
    try {
      me = await api("auth/login", { method: "POST", body: { username, password }, noAuthRedirect: true, noContext: true });
    } catch (ex) {
      error(signInError(ex, byEmail));
      $in("#againPass").value = "";
      $in("#againPass").focus();
    } finally {
      sending = false;
      stop();
    }
    if (!me || closed) return;
    close();
    await done(me);
  });
  $in("#againLeave").addEventListener("click", () => { if (!sending) { close(); leave(); } });
  $in("#againPass").focus();
  return { close };
}
