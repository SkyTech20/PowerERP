/* PowerERP: PowerERP single page app: entry point (ES modules, no build step). */
import "./resources/erp.js";
import "./resources/inventory.js";
import "./resources/production.js";
import "./resources/quality.js";
import "./resources/sales.js";
import "./resources/crm.js";
import "./resources/admin.js"; // after erp.js: it completes the users form
import { $$, api, setToastIcon } from "./core.js";
import { bindHelpUi } from "./helpui.js";
import { icon, paintIcons } from "./icons.js";
import { enterApp, setLang, setLangPicked, showLogin } from "./login.js";
import { applyStaticI18n, bindShell } from "./menu.js";
import "./policygate.js"; // the "accept the new version" page on 403 policy_acceptance_required (decision 0038 §4b)
import { route } from "./router.js";
import { onMove, user } from "./state.js";
import { bindTheme } from "./theme.js";

// ------------------------------------------------------------------ Boot
$$(".lang-switch button").forEach((b) => b.addEventListener("click", () => {
  if (!user) setLangPicked(true);
  setLang(b.dataset.lang, true);
}));
paintIcons();
setToastIcon((kind) => icon({ success: "check", error: "alert" }[kind] || "info", 17));
bindTheme();
bindShell();
window.addEventListener("hashchange", onMove(route)); // before any other hashchange listener (state.js)
applyStaticI18n();
bindHelpUi();
// a company / branch of this tab the user may no longer use (403 context_forbidden): api() forgot it, ask again
const me = () => api("auth/me", { noAuthRedirect: true });
me().catch((e) => (e.code === "context_forbidden" ? me() : Promise.reject(e))).then(enterApp).catch(showLogin);
