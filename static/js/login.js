/* PowerERP: Login screen, language, entering the app. */
import { $, I18N, api, apiContext, lang, newSession, setApiContext, setLangValue, setUnauthorizedHandler, t, toast } from "./core.js";
import { applyStaticI18n, closeNav, renderSidebar, resetNavGroups } from "./menu.js";
import { closeHelpPanel } from "./helpui.js";
import { busy } from "./motion.js";
import { forgetApiDocs } from "./screens/apidocs.js";
import { currentLoginKind, showSignupLink } from "./signup-link.js";
import { signInAgain, signInError } from "./relogin.js";
import { route } from "./router.js";
import { clearLookups, letLeave, mayLeave, nextNav, setUser, setView, user, view } from "./state.js";
import { clearListState, setPageIcon } from "./views.js";

// ------------------------------------------------------------------ Login
export function setLang(l, remember) {
  if (!I18N[l]) return;
  setLangValue(l);
  try { localStorage.setItem("erp.lang", lang); } catch (e) { /* ignore */ }
  applyStaticI18n();
  if (user) {
    renderSidebar();
    if (view) view.render();
    if (remember) api("auth/lang", { method: "POST", body: { lang } }).catch(() => {});
  }
}

export function showUser() {
  const initials = (user.name || user.username).split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  $("#userAvatar").textContent = initials;
  $("#userName").textContent = user.name || user.username;
  $("#userLink").title = t("acc.title");
}

let again = null; // the sign-in box shown over the screen (sessionEnded): { close() }
// Nothing of the previous session stays on the page or in memory for the next user. why: the error that brought the
// user here, if any (at start-up: the server cannot be reached)
export function showLogin(why) {
  if (again) again.close();
  again = null;
  nextNav(); // the screen shown is left: its pending answers are dropped, its timers and observers stopped
  setUser(null);
  setView(null);
  setPageIcon("");
  setApiContext(null); // the company / branch of this tab was the previous user's
  $("#view").innerHTML = "";
  closeHelpPanel();
  closeNav(); // the phone drawer of the previous session
  resetNavGroups(); // and its open menu groups
  clearListState();
  clearLookups();
  forgetApiDocs(); // the API documentation read by the administrator who leaves
  document.body.classList.add("logged-out");
  $("#login").hidden = false;
  const unreachable = !!why && why.code === "network";
  if (unreachable) $("#loginError").textContent = t("err.network");
  $("#loginError").hidden = !unreachable;
  $("#loginPass").value = "";
  setTimeout(() => $("#loginUser").focus(), 0);
}

export let langPicked = false; // language chosen on the login screen: saved to the user instead of the stored one
export function enterApp(u) {
  newSession();
  setUser(u);
  if (langPicked) api("auth/lang", { method: "POST", body: { lang } }).catch(() => {});
  else if (u.lang && I18N[u.lang]) setLang(u.lang);
  langPicked = false;
  document.body.classList.remove("logged-out");
  $("#login").hidden = true;
  showUser();
  route();
}

let signingIn = false; // one sign-in at a time: a second Enter does nothing
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (signingIn) return;
  const err = $("#loginError");
  err.hidden = true;
  const username = $("#loginUser").value.trim(), password = $("#loginPass").value;
  const byEmail = currentLoginKind() === "email"; // the online service signs in with the e-mail
  if (!username || !password) { err.textContent = t(byEmail ? "auth.missingEmail" : "auth.missing"); err.hidden = false; return; }
  signingIn = true;
  const done = busy($("#loginForm .login-submit"));
  try {
    enterApp(await api("auth/login", { method: "POST", body: { username, password }, noAuthRedirect: true }));
  } catch (ex) {
    err.textContent = signInError(ex, byEmail);
    err.hidden = false;
    $("#loginPass").select();
  } finally {
    signingIn = false;
    done();
  }
});

$("#logoutBtn").addEventListener("click", async () => {
  if (!(await mayLeave())) return; // typed values that are not saved
  try { await api("auth/logout", { method: "POST", noAuthRedirect: true }); } catch (e) { /* ignore */ }
  showLogin();
  history.replaceState(null, "", "#/");
});


export function setLangPicked(v) { langPicked = v; }

// ------------------------------------------------------------------ The session ended while the user was working
// (a 401, decision 0052): the screen stays as it is, with what is typed, under a sign-in box. The call that was refused
// is never sent again by itself: the user presses Save again. Only a screen or a list that could not load asks again.
export function sessionEnded() {
  if (!user) { showLogin(); return; }
  if (again) return;
  again = signInAgain({ user, byEmail: currentLoginKind() === "email", done: signedInAgain, leave: () => { letLeave(); showLogin(); } });
}
// Somebody else, or the company of the screen is no longer the user's: nothing of the screen stays
function startOver() {
  letLeave();
  setApiContext(null);
  history.replaceState(null, "", "#/");
  location.reload();
}
async function signedInAgain(me) {
  again = null;
  newSession();
  if (!user || String(me.id) !== String(user.id)) { startOver(); return; }
  // the rights of now, in the company and branch this tab works in
  try { setUser(apiContext ? await api("auth/me", { noAuthRedirect: true, noContextRedirect: true }) : me); }
  catch (e) { if (["context_forbidden", "no_branch"].includes(e.code)) { startOver(); return; } } // no longer theirs
  showUser();
  renderSidebar();
  toast(t("auth.again.done"), "success", 6000);
  const retry = $("#view [data-retry]");
  if (retry) retry.click();
}

setUnauthorizedHandler(sessionEnded);
showSignupLink(); // "Create an account" when the online service's sign-up is open
