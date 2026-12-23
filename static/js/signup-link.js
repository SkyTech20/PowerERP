/* PowerERP: what the login page shows from the public configuration (GET /api/public/config; decisions 0038 §4 and
   0040 §10, UI report A-03):
   - the "Create an account" link: only when the online service's sign-up is open and ready (`signup` true and its
     policies published, `signupReady`; a single-client server, or ERP_SIGNUP=0, answers false: no link). It opens
     the public sign-up page (/signup, static/signup.html);
   - what the sign-in asks (`login`): "email" in the online service (an "E-mail" field of type email, and the
     "Forgot password?" link to /reset-password), "username" on a single-client server (as before). */
import { $, api, t } from "./core.js";

// Is the sign-up open, from the body of GET /api/public/config? (a server without `signupReady` is ready)
export const signupOpen = (cfg) => !!(cfg && cfg.signup === true && cfg.signupReady !== false);
// What the sign-in asks: "email" or "username"
export const loginKind = (cfg) => (cfg && cfg.login === "email" ? "email" : "username");

let kind = "username";
export const currentLoginKind = () => kind;

// The login field and the "Forgot password?" link for this kind of sign-in
export function applyLoginKind(k) {
  kind = k === "email" ? "email" : "username";
  const label = $('label[for="loginUser"]');
  const input = $("#loginUser");
  const forgot = $("#loginForgot");
  if (label) { label.dataset.i18n = kind === "email" ? "auth.email" : "auth.username"; label.textContent = t(label.dataset.i18n); }
  if (input) { input.type = kind === "email" ? "email" : "text"; input.setAttribute("autocomplete", "username"); }
  if (forgot) forgot.hidden = kind !== "email";
  // the online service: no "Demo environment" under the form, and the links to its terms and privacy policy (A-22)
  const tagline = $(".login-tagline");
  if (tagline) { tagline.dataset.i18n = kind === "email" ? "app.taglineOnline" : "app.tagline"; tagline.textContent = t(tagline.dataset.i18n); }
  const legal = $("#loginLegal");
  if (legal) legal.hidden = kind !== "email";
  return kind;
}

// Show or hide the link (#loginSignup) and set the login field; get(): the public configuration (a failure hides the
// link and keeps the user name). Returns whether the link is shown.
export async function showSignupLink(get = () => api("public/config", { noAuthRedirect: true })) {
  let cfg = null;
  try { cfg = await get(); } catch (e) { cfg = null; }
  applyLoginKind(loginKind(cfg));
  const box = $("#loginSignup");
  if (!box) return false;
  box.hidden = !signupOpen(cfg);
  return !box.hidden;
}
