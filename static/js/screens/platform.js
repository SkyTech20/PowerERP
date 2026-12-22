/* PowerERP: The Platform menu of the operators (decision 0038 §5): router.js loads this file only when an operator
   opens one of its screens and calls platformView(page, rest):
     #/platform/plans                      the plans            #/platform/plans/<id> | new          a plan
     #/platform/accounts                   the accounts         #/platform/accounts/<id>             an account
     #/platform/policies                   the legal policies   #/platform/policies/<policy>/<version> | new
     #/platform/settings                   the platform settings
   An unknown address shows the plans. */
import { POLICIES } from "../legal.js";
import { accountDetailView, accountsListView } from "./platform-accounts.js";
import { planFormView, plansListView } from "./platform-plans.js";
import { policiesListView, policyEditorView } from "./platform-policies.js";
import { platformSettingsView } from "./platform-settings.js";

// Which screen an address opens: [name, args] (exported for the tests)
export function platformScreenOf(page, rest = []) {
  if (page === "accounts") return rest.length ? ["account", [rest[0]]] : ["accounts", []];
  if (page === "policies") return rest.length >= 2 && POLICIES.includes(rest[0]) ? ["policy", [rest[0], rest[1]]] : ["policies", []];
  if (page === "settings") return ["settings", []];
  return rest.length && page === "plans" ? ["plan", [rest[0]]] : ["plans", []];
}

const VIEWS = {
  plans: plansListView, plan: planFormView, accounts: accountsListView, account: accountDetailView,
  policies: policiesListView, policy: policyEditorView, settings: platformSettingsView,
};

export function platformView(page, rest = []) {
  const [name, args] = platformScreenOf(page, rest);
  return VIEWS[name](...args);
}
