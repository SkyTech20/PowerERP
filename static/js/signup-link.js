/* PowerERP: the "Create an account" link of the login page (decisions 0038 §4 and 0040 §10, wave 6). Shown only when
   the online service's sign-up is open: GET /api/public/config answers {signup: true} (a single-client server, or
   ERP_SIGNUP=0, answers false: no link). The link opens the public sign-up page (/signup, static/signup.html). */
import { $, api } from "./core.js";

// Is the sign-up open, from the body of GET /api/public/config?
export const signupOpen = (cfg) => !!(cfg && cfg.signup === true);

// Show or hide the link (#loginSignup); get(): the public configuration (a failure hides the link). Returns shown.
export async function showSignupLink(get = () => api("public/config", { noAuthRedirect: true })) {
  let cfg = null;
  try { cfg = await get(); } catch (e) { cfg = null; }
  const box = $("#loginSignup");
  if (!box) return false;
  box.hidden = !signupOpen(cfg);
  return !box.hidden;
}
