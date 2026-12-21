/* PowerERP: PowerERP single page app: entry point (ES modules, no build step). */
import "./resources/erp.js";
import "./resources/inventory.js";
import "./resources/production.js";
import "./resources/quality.js";
import "./resources/sales.js";
import { $$, api } from "./core.js";
import { bindHelpUi } from "./helpui.js";
import { paintIcons } from "./icons.js";
import { enterApp, setLang, setLangPicked, showLogin } from "./login.js";
import { applyStaticI18n, bindShell } from "./menu.js";
import { route } from "./router.js";
import { user } from "./state.js";
import { bindTheme } from "./theme.js";

// ------------------------------------------------------------------ Boot
$$(".lang-switch button").forEach((b) => b.addEventListener("click", () => {
  if (!user) setLangPicked(true);
  setLang(b.dataset.lang, true);
}));
paintIcons();
bindTheme();
bindShell();
window.addEventListener("hashchange", () => { if (user) route(); });
applyStaticI18n();
bindHelpUi();
api("auth/me", { noAuthRedirect: true }).then(enterApp).catch(showLogin);
