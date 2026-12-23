/* PowerERP: My account (change own password). */
import { $, api, esc, roleName, t, toast } from "../core.js";
import { isSaas, navGuard, user } from "../state.js";
import { pageHead } from "../views.js";

export function accountView() {
  const live = navGuard(); // false once the user has moved to another screen
  return {
    async load() {},
    render() {
      if (!live()) return;
      const f = (id, l, auto) => `<div class="field"><label for="${id}">${esc(t(l))}<span class="req">*</span></label><input type="password" id="${id}" autocomplete="${auto}"></div>`;
      // the online service signs in with the e-mail: it names the user, not a user name it never chose (A-03)
      const login = isSaas() && user.email ? user.email : user.username;
      $("#view").innerHTML = pageHead(t("acc.title"), `${user.name} (${login}) · ${roleName(user.role)}`) + `
        <form class="card" id="pwForm" novalidate><div class="card-head"><h2>${esc(t("acc.changePassword"))}</h2></div>
          <div class="card-body"><div class="form-grid">
            ${f("pwCurrent", "acc.current", "current-password")}${f("pwNew", "f.password", "new-password")}${f("pwConfirm", "acc.confirm", "new-password")}
          </div><p class="help">${esc(t("acc.passwordHelp"))}</p>
          <button type="submit" class="btn primary">${esc(t("common.save"))}</button></div></form>`;
      $("#pwForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const current = $("#pwCurrent").value, password = $("#pwNew").value;
        if (!current || !password) { toast(t("err.form"), "error"); return; }
        if (password !== $("#pwConfirm").value) { toast(t("err.password_mismatch"), "error"); return; }
        try {
          await api("auth/password", { method: "POST", body: { current, password } });
          toast(t("acc.passwordChanged"), "success");
          this.render();
        } catch (err) { toast(t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic"), "error"); }
      });
    },
  };
}
