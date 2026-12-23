/* PowerERP: CRM > Activities (decisions 0039 §2.2 and task 8, 0041 §2.5): the follow-ups (call, meeting, to-do...)
   with their due date, reminder and assignee. By default the user's own open ones; the figures at the top are the
   user's open activities overdue / due today / planned (a click filters on them). An overdue activity of the user is
   highlighted. Done (with a feedback) and cancelled activities are kept: the history (status Done / Cancelled). An
   activity opens its record (the lead), where new ones are planned. #/crm/activities */
import { $, $$, api, enc, esc, fmtInt, t, toast } from "../core.js";
import { fmtStamp } from "../stamp.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { bindPager, pagerHtml } from "../pager.js";
import { can, debouncer, navGuard, user } from "../state.js";
import { pageHead } from "../views.js";
import { ACTIVITIES, LEAD_ROUTE, PIPELINE, colon, crmErrorText, isMineOverdue, localDateTime, lookupLabel, messageText, stateBadge } from "./crm-common.js";
import { confirmDialog, formDialog } from "./crm-dialog.js";

export const actFilters = { who: "me", user: "", status: "open", due: "", page: 1, size: 25 };
// The query of the list: ?user= (empty: mine; * = everyone's; a name), status, due, page
export function activityQuery(f = actFilters) {
  const q = [`status=${enc(f.status || "open")}`, `page=${f.page}`, `size=${f.size}`];
  if (f.who === "all") q.push("user=*");
  else if (f.who === "user" && f.user) q.push(`user=${enc(f.user)}`);
  if (f.due) q.push(`due=${enc(f.due)}`);
  return q.join("&");
}
// The link of the record an activity belongs to (a lead: its form), or ""
export const recordRoute = (a) => (a && a.cResModel === "crm_leads" && a.record ? `${LEAD_ROUTE}/${a.record.iNo}` : "");

export function activitiesView() {
  let data = null, types = [], error = null, loading = false;
  let seq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  const f = actFilters;
  const me = () => (user ? user.username : "");
  return {
    async load() {
      const n = ++seq;
      loading = true;
      try {
        types = await lookupRows("activity_types");
        const r = await api(`v1/activities?${activityQuery(f)}`);
        if (n !== seq || !live()) return false;
        data = r;
        error = null;
      } catch (e) {
        if (n !== seq || !live()) return false;
        error = e;
      }
      loading = false;
      return true;
    },
    render() {
      if (!live()) return;
      const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(v) === String(cur) ? "selected" : ""}>${esc(l)}</option>`;
      const c = (data && data.counts) || {};
      const kpi = (d) => `<button type="button" class="card kpi crm-kpi crm-kpi-${d} ${f.due === d ? "on" : ""}" data-due="${d}" aria-pressed="${f.due === d}">
        <div class="label">${esc(t("crm.due." + d))}</div><div class="value">${esc(fmtInt(c[d] || 0))}</div><div class="meta">${esc(t("crm.acts.kpi." + d))}</div></button>`;
      const tools = `<div class="toolbar crm-filters">
        <select id="caWho" data-help-f="user" aria-label="${esc(t("crm.act.cAssignedUser"))}">${opt("me", t("crm.acts.mine"), f.who)}${opt("all", t("crm.acts.everyone"), f.who)}${opt("user", t("crm.acts.ofUser"), f.who)}</select>
        ${f.who === "user" ? `<input type="text" id="caUser" data-help-f="user" aria-label="${esc(t("crm.acts.userName"))}" placeholder="${esc(t("crm.acts.userName"))}" value="${esc(f.user)}" autocomplete="off">` : ""}
        <select id="caStatus" data-help-f="status" aria-label="${esc(t("crm.act.cStatus"))}">${["open", "done", "cancelled", "all"].map((s) => opt(s, t("crm.acts.status." + s), f.status)).join("")}</select>
        <select id="caDue" data-help-f="due" aria-label="${esc(t("crm.act.dDeadline"))}">${opt("", t("crm.act.dDeadline") + colon() + " " + t("common.all"), f.due)}${["overdue", "today", "planned"].map((d) => opt(d, t("crm.due." + d), f.due)).join("")}</select>
        <span class="count" role="status">${loading ? esc(t("common.loading")) : data ? esc(t("common.records", { n: fmtInt(data.total) })) : ""}</span></div>`;
      let body;
      if (error) body = `<div class="empty crm-error" role="alert"><p>${esc(crmErrorText(error))}</p><button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div>`;
      else if (!data.items.length) body = `<div class="empty"><p>${esc(t(f.due || f.status !== "open" || f.who !== "me" ? "crm.acts.noneFound" : "crm.acts.none"))}</p>
        ${can(PIPELINE) ? `<a class="btn" href="#${LEAD_ROUTE}">${esc(t("crm.acts.toPipeline"))}</a>` : ""}</div>`;
      else {
        const edit = can(ACTIVITIES, "edit"), del = can(ACTIVITIES, "delete");
        const th = (l, cls = "") => `<th scope="col" class="${cls}">${esc(t(l))}</th>`;
        const td = (l, v, cls = "") => `<td class="${cls}" data-label="${esc(t(l))}">${v}</td>`;
        const rows = data.items.map((a) => {
          const to = recordRoute(a);
          const rec = a.record ? `${a.record.iNo} · ${a.record.cName}` : `${a.cResModel} ${a.iResId}`;
          const tools = a.cStatus === "open" ? [
            edit ? `<button type="button" class="btn small primary" data-done="${a.id}">${icon("check", 14)} ${esc(t("crm.act.done"))}</button>` : "",
            edit ? `<button type="button" class="btn small" data-edit="${a.id}">${esc(t("crm.act.edit"))}</button>` : "",
            edit ? `<button type="button" class="btn small" data-cancel="${a.id}">${esc(t("crm.act.cancel"))}</button>` : "",
            del ? `<button type="button" class="btn small danger" data-del="${a.id}" aria-label="${esc(t("crm.act.deleteOne", { s: a.cSummary }))}">${icon("trash", 14)}</button>` : "",
          ].join("") : "";
          return `<tr class="${isMineOverdue(a, me()) ? "crm-overdue" : ""}">
            ${td("crm.act.cState", stateBadge(a.cState))}
            ${td("crm.act.dDeadline", esc(a.dDeadline))}
            ${td("crm.act.cSummary", `<b>${esc(a.cSummary)}</b><div class="muted">${esc(lookupLabel(types, a.cType))}</div>${a.cFeedback ? `<div class="crm-feedback">${esc(a.cFeedback)}</div>` : ""}`, "crm-wrap")}
            ${td("crm.act.record", to ? `<a href="#${to}">${esc(rec)}</a>` : esc(rec), "crm-wrap")}
            ${td("crm.act.cAssignedUser", esc(a.cAssignedUser))}
            ${td("crm.act.dRemindAt", a.dRemindAt ? esc(fmtStamp(a.dRemindAt)) + (a.dReminded ? ` <span class="badge off">${esc(t("crm.act.reminded"))}</span>` : "") : "—")}
            ${td("crm.act.actions", tools ? `<div class="crm-act-tools">${tools}</div>` : a.dDone ? `<span class="muted">${esc(fmtStamp(a.dDone))} · ${esc(a.cDoneBy)}</span>` : "")}</tr>`;
        }).join("");
        body = `<div class="table-wrap"><table class="grid crm-table"><thead><tr>${th("crm.act.cState")}${th("crm.act.dDeadline")}${th("crm.act.cSummary")}${th("crm.act.record")}${th("crm.act.cAssignedUser")}${th("crm.act.dRemindAt")}${th("crm.act.actions")}</tr></thead>
          <tbody>${rows}</tbody></table></div>${pagerHtml(f.page, Math.ceil(data.total / f.size))}`;
      }
      $("#view").innerHTML = pageHead(t("crm.acts.title"), t("crm.acts.subtitle"), helpButtonOf(ACTIVITIES))
        + `<div class="kpis crm-kpis">${["overdue", "today", "planned"].map(kpi).join("")}</div><div class="card">${tools}${body}</div>`;
      decorateScreen(ACTIVITIES);
      this.bind();
    },
    bind() {
      const reload = async (focusSel) => {
        loading = true;
        if (!(await this.load())) return;
        this.render();
        const el = focusSel ? $(focusSel) : null;
        if (el) el.focus();
      };
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload());
      $$("[data-due]").forEach((b) => b.addEventListener("click", () => {
        f.due = f.due === b.dataset.due ? "" : b.dataset.due;
        // the figures are the user's own open activities: a click shows those
        f.who = "me"; f.status = "open"; f.page = 1;
        reload(`[data-due="${b.dataset.due}"]`);
      }));
      $("#caWho").addEventListener("change", (e) => { f.who = e.target.value; f.page = 1; if (f.who !== "user" || f.user) reload("#caWho"); else { this.render(); $("#caUser").focus(); } });
      if ($("#caUser")) $("#caUser").addEventListener("input", (e) => debounce(() => { f.user = e.target.value.trim(); f.page = 1; reload("#caUser"); }, 450));
      $("#caStatus").addEventListener("change", (e) => { f.status = e.target.value; f.page = 1; reload("#caStatus"); });
      $("#caDue").addEventListener("change", (e) => { f.due = e.target.value; f.page = 1; reload("#caDue"); });
      bindPager($("#view"), f.page, (p) => { f.page = p; reload(); });
      const find = (id) => data.items.find((a) => String(a.id) === String(id));
      const after = async (msg) => { if (!live()) return; if (msg) toast(msg, "success"); await reload(); };
      $$("[data-done]").forEach((b) => b.addEventListener("click", async () => {
        const a = find(b.dataset.done);
        const r = await formDialog({
          title: t("crm.act.doneTitle", { s: a.cSummary }), ok: t("crm.act.done"),
          fields: [{ id: "cFeedback", label: t("crm.act.cFeedback"), type: "textarea", help: t("crm.act.cFeedback.help") }],
          submit: (v) => api(`v1/activities/${a.id}/done`, { method: "POST", body: v }),
        });
        if (r) await after(t(r.next ? "crm.act.doneNext" : "crm.act.doneOk"));
      }));
      $$("[data-edit]").forEach((b) => b.addEventListener("click", async () => {
        const a = find(b.dataset.edit);
        const r = await formDialog({
          title: t("crm.act.edit"),
          fields: [
            { id: "cType", label: t("crm.act.cType"), type: "select", options: [["", ""], ...types.map((x) => [x.code, x.label || x.code])], value: a.cType },
            { id: "cSummary", label: t("crm.act.cSummary"), value: a.cSummary, required: true },
            { id: "cAssignedUser", label: t("crm.act.cAssignedUser"), value: a.cAssignedUser },
            { id: "dDeadline", label: t("crm.act.dDeadline"), type: "date", value: a.dDeadline, required: true },
            { id: "dRemindAt", label: t("crm.act.dRemindAt"), type: "datetime-local", value: localDateTime(a.dRemindAt), help: t("crm.act.dRemindAt.help") },
            { id: "cNote", label: t("crm.act.cNote"), type: "textarea", value: messageText(a.cNote) },
          ],
          submit: (v) => api(`v1/activities/${a.id}`, { method: "PUT", body: v }),
        });
        if (r) await after(t("crm.act.saved"));
      }));
      $$("[data-cancel]").forEach((b) => b.addEventListener("click", async () => {
        const a = find(b.dataset.cancel);
        if (!(await confirmDialog({ title: t("crm.act.cancel"), text: t("crm.act.cancelAsk", { s: a.cSummary }), ok: t("crm.act.cancel"), danger: true }))) return;
        try { await api(`v1/activities/${a.id}/cancel`, { method: "POST" }); await after(t("crm.act.cancelled")); } catch (e) { if (live()) toast(crmErrorText(e), "error"); }
      }));
      $$("[data-del]").forEach((b) => b.addEventListener("click", async () => {
        const a = find(b.dataset.del);
        if (!(await confirmDialog({ title: t("common.delete"), text: t("crm.act.deleteAsk", { n: a.cSummary }), ok: t("common.delete"), danger: true }))) return;
        try { await api(`v1/activities/${a.id}`, { method: "DELETE" }); await after(t("crm.act.deleted")); } catch (e) { if (live()) toast(crmErrorText(e), "error"); }
      }));
    },
  };
}
