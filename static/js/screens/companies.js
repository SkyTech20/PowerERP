/* PowerERP: Administration > Companies and Branches (decision 0038): the lists. The forms are the generic ones of
   RES.companies / RES.branches (resources/admin.js). Each list first reads /api/auth/me again, so the switcher of the
   top bar and the limits follow what was just created. */
import { $, $$, api, enc, esc, t } from "../core.js";
import { syncContext } from "../context.js";
import { decorateHelp, helpButton } from "../helpui.js";
import { icon } from "../icons.js";
import { RES } from "../registry.js";
import { canOn } from "../routes.js";
import { navGuard, setUser, user } from "../state.js";
import { pageHead } from "../views.js";
import { listView } from "./list.js";

// The user again (companies, branches, limits): the headers follow; nothing is drawn here
export async function refreshMe() {
  const me = await api("auth/me");
  if (me) { setUser(me); syncContext(); }
  return me;
}
// "2 / 3 used" of a limit of the plans (/api/auth/me limits), "" when there is none
export function usedText(key) {
  const l = user && user.limits && user.limits[key];
  if (!l) return "";
  const max = l.limit == null || Number(l.limit) < 0 ? t("plan.unlimited") : l.limit;
  return t("co.used", { used: l.used, limit: max });
}
// The rows of a list answer: a page { items } or a plain list
export const rowsOf = (r) => (Array.isArray(r) ? r : (r && r.items) || []);

export function companiesView() {
  const R = RES.companies;
  const live = navGuard();
  let rows = [];
  return {
    async load() {
      const [r] = await Promise.all([api("companies"), refreshMe().catch(() => null)]);
      rows = rowsOf(r).slice().sort((a, b) => String(a.code).localeCompare(String(b.code)));
    },
    render() {
      if (!live()) return;
      const head = R.columns.map((c) => `<th>${esc(t(c.l))}</th>`).join("");
      const body = rows.map((r) => `<tr class="clickable" tabindex="0" data-href="${esc(R.route + "/" + enc(r.id))}">${R.columns.map((c) => {
        const cell = c.fmt ? c.fmt(r[c.f], r) : esc(r[c.f]);
        return `<td class="${c.wrap ? "wrap" : ""} ${String(cell).trim() === "" ? "blank" : ""}" data-label="${esc(t(c.l))}">${cell}</td>`;
      }).join("")}</tr>`).join("");
      const add = canOn(R, "create") ? `<a class="btn primary" href="#${R.route}/new">${icon("plus", 16)} ${esc(t("common.new"))}</a>` : "";
      const sub = [t(R.sub), usedText("max_companies")].filter(Boolean).join(" · ");
      $("#view").innerHTML = pageHead(t(R.title), sub, helpButton(R) + add)
        + `<div class="card"><div class="table-wrap">${rows.length ? `<table class="grid list-grid"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>` : `<div class="empty">${esc(t("common.empty"))}</div>`}</div></div>`;
      $$("tr[data-href]").forEach((tr) => {
        const open = () => { location.hash = "#" + tr.dataset.href; };
        tr.addEventListener("click", open);
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
      });
      decorateHelp(R);
    },
  };
}

// The generic list of the branches, after the user is read again (its limit in the subtitle)
export function branchesView() {
  const inner = listView("branches");
  return {
    async load() {
      await refreshMe().catch(() => null);
      return inner.load();
    },
    render() {
      inner.render();
      const used = usedText("max_branches");
      const sub = $(".page-head .sub");
      if (used && sub) sub.textContent = `${t(RES.branches.sub)} · ${used}`;
    },
  };
}
