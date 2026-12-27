/* PowerERP: CRM > Activities (decisions 0039 §2.2 and task 8, 0041 §2.5): the follow-ups (call, meeting, to-do...)
   with their due date, reminder and assignee. By default the user's own open ones; the figures at the top are the
   user's open activities overdue / due today / planned (a click filters on them). An overdue activity of the user is
   highlighted. Done (with a feedback) and cancelled activities are kept: the history (status Done / Cancelled). An
   activity opens its record (the lead), where new ones are planned. #/crm/activities
   Above the list, the reminders of the user (decision 0045 §C10): the open activities whose reminder time has passed
   (GET /api/v1/activities/reminders), whatever the filters of the list. */
import { $, $$, api, enc, esc, fmtInt, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { reducedMotion } from "../motion.js";
import { bindPager, pagerHtml } from "../pager.js";
import { can, debouncer, navGuard, user } from "../state.js";
import { keptState, pageHead } from "../views.js";
import {
  ACTIVITIES, LEAD_ROUTE, PIPELINE, SALESPERSONS, colon, crmErrorText, dayText, isMineOverdue, localDateTime, lookupLabel, messageText,
  redraw, stampText, stateBadge, userControl, userDialogField,
} from "./crm-common.js";
import { confirmDialog, formDialog } from "./crm-dialog.js";
import { bindMore, moreButton } from "./crm-menu.js";

const LEAVE_MS = 200; // how long a finished row takes to leave (styles.css .crm-leaving)
// Kept until another user or company
export const actFilters = keptState(() => ({ who: "me", user: "", status: "open", due: "", page: 1, size: 25 }));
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
const recordText = (a) => (a.record ? `${a.record.iNo} · ${a.record.cName}` : `${a.cResModel} ${a.iResId}`);
// The reminders of the user: { items: null while they load, error }
export function remindersHtml({ items, error }, types, canEdit) {
  let body;
  if (error) body = `<div class="crm-error" role="alert"><p>${esc(crmErrorText(error))}</p><button type="button" class="btn small" id="caRemRetry">${icon("rotate", 14)} ${esc(t("crm.retry"))}</button></div>`;
  else if (!items) body = `<p class="muted" role="status">${esc(t("common.loading"))}</p>`;
  else if (!items.length) body = `<p class="muted">${esc(t("crm.acts.rem.none"))}</p>`;
  else {
    body = `<ul class="crm-acts">${items.map((a) => {
      const to = recordRoute(a);
      return `<li class="crm-rem ${a.cState === "overdue" ? "crm-overdue" : ""}" data-row="${esc(a.id)}"><div class="crm-act-head">${stateBadge(a.cState)} <b>${esc(a.cSummary)}</b></div>
        <div class="crm-rem-meta muted">${[lookupLabel(types, a.cType), t("crm.act.due", { d: dayText(a.dDeadline) }), t("crm.act.remind", { d: stampText(a.dRemindAt) })].filter(Boolean).map(esc).join(" · ")}</div>
        <div class="crm-rem-rec crm-one" title="${esc(recordText(a))}">${to ? `<a href="#${to}">${esc(recordText(a))}</a>` : esc(recordText(a))}</div>
        ${canEdit ? `<div class="crm-act-tools"><button type="button" class="btn small primary" id="caRemDone${esc(a.id)}" data-done="${esc(a.id)}" aria-label="${esc(t("crm.act.doneOne", { s: a.cSummary }))}">${icon("check", 14)} ${esc(t("crm.act.done"))}</button>
          ${moreButton(a.id, t("crm.act.moreOne", { s: a.cSummary }), `id="caRemMore${esc(a.id)}"`)}</div>` : ""}</li>`;
    }).join("")}</ul>`;
  }
  return `<div class="card-head"><h2>${esc(t("crm.acts.rem.title"))}${items && items.length ? ` <span class="badge crm-due-today">${esc(fmtInt(items.length))}</span>` : ""}</h2></div><div class="card-body">${body}</div>`;
}

export function activitiesView() {
  let data = null, types = [], people = [], error = null, loading = false;
  let reminders = { items: null, error: null }, remSeq = 0;
  let seq = 0;
  let before = null; // the figures before the action just made: the ones that changed are drawn with a short pulse
  const live = navGuard();
  const debounce = debouncer(live);
  const f = actFilters;
  const me = () => (user ? user.username : "");
  return {
    async load() {
      const n = ++seq;
      loading = true;
      this.loadReminders(); // beside the list: neither waits for the other
      try {
        [types, people] = await Promise.all([lookupRows("activity_types"), lookupRows(SALESPERSONS)]);
        if (!Array.isArray(people)) people = [];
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
    // The user's own reminders; the block alone is drawn again when they arrive
    async loadReminders() {
      const n = ++remSeq;
      let next;
      try {
        next = { items: (await api("v1/activities/reminders")).items || [], error: null };
      } catch (e) { next = { items: null, error: e }; }
      if (n !== remSeq || !live()) return;
      reminders = next;
      const box = $("#caReminders");
      if (!box) return; // the screen is not drawn yet: render() shows them
      redraw(() => { box.innerHTML = remindersHtml(reminders, types, can(ACTIVITIES, "edit")); }, { or: "#caReminders" });
      this.bindReminders(box);
    },
    render() {
      if (!live()) return;
      const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(v) === String(cur) ? "selected" : ""}>${esc(l)}</option>`;
      const c = (data && data.counts) || {};
      const kpi = (d) => `<button type="button" class="card kpi crm-kpi crm-kpi-${d} ${c[d] ? "" : "none"} ${f.due === d ? "on" : ""} ${before && (before[d] || 0) !== (c[d] || 0) ? "crm-changed" : ""}" data-due="${d}" aria-pressed="${f.due === d}">
        <div class="label">${esc(t("crm.due." + d))}</div><div class="value">${esc(fmtInt(c[d] || 0))}</div><div class="meta">${esc(t("crm.acts.kpi." + d))}</div></button>`;
      const tools = `<div class="toolbar crm-filters">
        <select id="caWho" data-help-f="user" aria-label="${esc(t("crm.act.cAssignedUser"))}">${opt("me", t("crm.acts.mine"), f.who)}${opt("all", t("crm.acts.everyone"), f.who)}${opt("user", t("crm.acts.ofUser"), f.who)}</select>
        ${f.who === "user" ? userControl({ id: "caUser", rows: people, value: f.user, empty: t("crm.acts.pickUser"),
          attrs: `data-help-f="user" aria-label="${esc(t("crm.acts.userName"))}" ${people.length ? "" : `placeholder="${esc(t("crm.acts.userName"))}"`}` }) : ""}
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
          const rec = recordText(a);
          const tools = a.cStatus === "open" ? [
            edit ? `<button type="button" class="btn small primary" id="caDone${esc(a.id)}" data-done="${a.id}" aria-label="${esc(t("crm.act.doneOne", { s: a.cSummary }))}">${icon("check", 14)} ${esc(t("crm.act.done"))}</button>` : "",
            edit || del ? moreButton(a.id, t("crm.act.moreOne", { s: a.cSummary }), `id="caMore${esc(a.id)}"`) : "",
          ].join("") : "";
          return `<tr class="${isMineOverdue(a, me()) ? "crm-overdue" : ""}" data-row="${esc(a.id)}">
            ${td("crm.act.cState", stateBadge(a.cState))}
            ${td("crm.act.dDeadline", esc(dayText(a.dDeadline)))}
            ${td("crm.act.cSummary", `<div class="crm-one" title="${esc(a.cSummary)}"><b>${esc(a.cSummary)}</b>${lookupLabel(types, a.cType) === a.cSummary ? "" : ` <span class="muted">${esc(lookupLabel(types, a.cType))}</span>`}</div>${a.cFeedback ? `<div class="crm-feedback">${esc(a.cFeedback)}</div>` : ""}`, "crm-wrap")}
            ${td("crm.act.record", `<div class="crm-one" title="${esc(rec)}">${to ? `<a href="#${to}">${esc(rec)}</a>` : esc(rec)}</div>`, "crm-wrap")}
            ${td("crm.act.cAssignedUser", esc(a.cAssignedUser))}
            ${td("crm.act.dRemindAt", a.dRemindAt ? esc(stampText(a.dRemindAt)) + (a.dReminded ? ` <span class="badge off">${esc(t("crm.act.reminded"))}</span>` : "") : "—")}
            ${td("crm.act.actions", tools ? `<div class="crm-act-tools">${tools}</div>` : a.dDone ? `<span class="muted">${esc(stampText(a.dDone))} · ${esc(a.cDoneBy)}</span>` : "")}</tr>`;
        }).join("");
        body = `<div class="table-wrap"><table class="grid crm-table crm-acts-table"><thead><tr>${th("crm.act.cState")}${th("crm.act.dDeadline")}${th("crm.act.cSummary")}${th("crm.act.record")}${th("crm.act.cAssignedUser")}${th("crm.act.dRemindAt")}${th("crm.act.actions")}</tr></thead>
          <tbody>${rows}</tbody></table></div>${pagerHtml(f.page, Math.ceil(data.total / f.size))}`;
      }
      $("#view").innerHTML = pageHead(t("crm.acts.title"), t("crm.acts.subtitle"), helpButtonOf(ACTIVITIES))
        + `<div class="kpis crm-kpis">${["overdue", "today", "planned"].map(kpi).join("")}</div>
        <section class="card crm-reminders" id="caReminders" tabindex="-1" data-help-f="reminders" aria-label="${esc(t("crm.acts.rem.title"))}">${remindersHtml(reminders, types, can(ACTIVITIES, "edit"))}</section>
        <div class="card" id="caList" tabindex="-1">${tools}${body}</div>`;
      decorateScreen(ACTIVITIES);
      this.bind();
    },
    bind() {
      const reload = async (to = "") => {
        loading = true;
        if (await this.load()) redraw(() => this.render(), { to, or: ["[data-page]", "#caList"] });
      };
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload());
      $$("[data-due]").forEach((b) => b.addEventListener("click", () => {
        f.due = f.due === b.dataset.due ? "" : b.dataset.due;
        // the figures are the user's own open activities: a click shows those
        f.who = "me"; f.status = "open"; f.page = 1;
        reload();
      }));
      $("#caWho").addEventListener("change", (e) => { f.who = e.target.value; f.page = 1; if (f.who !== "user" || f.user) reload(); else redraw(() => this.render(), { to: "#caUser" }); });
      const byUser = (e) => { f.user = e.target.value.trim(); f.page = 1; reload(); };
      if ($("#caUser") && people.length) $("#caUser").addEventListener("change", byUser);
      else if ($("#caUser")) $("#caUser").addEventListener("input", (e) => debounce(() => byUser(e), 450));
      $("#caStatus").addEventListener("change", (e) => { f.status = e.target.value; f.page = 1; reload(); });
      $("#caDue").addEventListener("change", (e) => { f.due = e.target.value; f.page = 1; reload(); });
      bindPager($("#view"), f.page, (p) => { f.page = p; reload(); });
      this.bindRows($("#caList"));
      this.bindReminders($("#caReminders"));
    },
    bindReminders(box) {
      const retry = $("#caRemRetry");
      if (retry) retry.addEventListener("click", () => {
        reminders = { items: null, error: null };
        redraw(() => { box.innerHTML = remindersHtml(reminders, types, false); }, { or: "#caReminders" });
        this.loadReminders();
      });
      this.bindRows(box);
    },
    // The buttons of the activities drawn in `root` (the list, the reminders)
    bindRows(root) {
      // undefined: the activity has gone since the button was drawn, its action does nothing
      const find = (id) => [...((data && data.items) || []), ...(reminders.items || [])].find((a) => String(a.id) === String(id));
      // an action has answered: the row leaves softly when its activity does (gone), while the list is read again
      const after = async (msg, gone = null) => {
        if (!live()) return;
        if (msg) toast(msg, "success");
        const old = data && data.counts;
        // no more a reminder: the list may be drawn before the reminders are read again
        if (gone != null && reminders.items) reminders = { ...reminders, items: reminders.items.filter((a) => String(a.id) !== String(gone)) };
        const rows = gone == null ? [] : $$(`[data-row="${CSS.escape(String(gone))}"]`);
        rows.forEach((r) => r.classList.add("crm-leaving"));
        const [fresh] = await Promise.all([this.load(), rows.length && !reducedMotion() ? new Promise((r) => setTimeout(r, LEAVE_MS)) : null]);
        if (!fresh || !live()) return;
        before = old;
        redraw(() => this.render(), { or: "#caList" });
        before = null; // once: the next drawing is an ordinary one
      };
      $$("[data-done]", root).forEach((b) => b.addEventListener("click", async () => {
        const a = find(b.dataset.done);
        if (!a) return;
        const r = await formDialog({
          title: t("crm.act.doneTitle", { s: a.cSummary }), ok: t("crm.act.done"),
          fields: [{ id: "cFeedback", label: t("crm.act.cFeedback"), type: "textarea", help: t("crm.act.cFeedback.help") }],
          submit: (v) => api(`v1/activities/${a.id}/done`, { method: "POST", body: v }),
        });
        if (r) await after(t(r.next ? "crm.act.doneNext" : "crm.act.doneOk"), a.id);
      }));
      const editOne = async (id) => {
        const a = find(id);
        if (!a) return;
        const r = await formDialog({
          title: t("crm.act.edit"),
          fields: [
            { id: "cType", label: t("crm.act.cType"), type: "select", options: [["", ""], ...types.map((x) => [x.code, x.label || x.code])], value: a.cType },
            { id: "cSummary", label: t("crm.act.cSummary"), value: a.cSummary, required: true },
            userDialogField(people, { id: "cAssignedUser", label: t("crm.act.cAssignedUser"), value: a.cAssignedUser }),
            { id: "dDeadline", label: t("crm.act.dDeadline"), type: "date", value: a.dDeadline, required: true },
            { id: "dRemindAt", label: t("crm.act.dRemindAt"), type: "datetime-local", value: localDateTime(a.dRemindAt), help: t("crm.act.dRemindAt.help") },
            { id: "cNote", label: t("crm.act.cNote"), type: "textarea", value: messageText(a.cNote) },
          ],
          submit: (v) => api(`v1/activities/${a.id}`, { method: "PUT", body: v }),
        });
        if (r) await after(t("crm.act.saved"));
      };
      const cancelOne = async (id) => {
        const a = find(id);
        if (!a || !(await confirmDialog({ title: t("crm.act.cancel"), text: t("crm.act.cancelAsk", { s: a.cSummary }), ok: t("crm.act.cancel"), danger: true }))) return;
        try { await api(`v1/activities/${a.id}/cancel`, { method: "POST" }); await after(t("crm.act.cancelled"), a.id); } catch (e) { if (live()) toast(crmErrorText(e), "error"); }
      };
      const deleteOne = async (id) => {
        const a = find(id);
        if (!a || !(await confirmDialog({ title: t("common.delete"), text: t("crm.act.deleteAsk", { n: a.cSummary }), ok: t("common.delete"), danger: true }))) return;
        try { await api(`v1/activities/${a.id}`, { method: "DELETE" }); await after(t("crm.act.deleted"), a.id); } catch (e) { if (live()) toast(crmErrorText(e), "error"); }
      };
      const edit = can(ACTIVITIES, "edit"), del = can(ACTIVITIES, "delete");
      bindMore(root, (id) => [
        ...(edit ? [{ label: t("crm.act.edit"), icon: "pen", attrs: `data-edit="${esc(id)}"`, run: () => editOne(id) },
          { label: t("crm.act.cancel"), icon: "x", attrs: `data-cancel="${esc(id)}"`, run: () => cancelOne(id) }] : []),
        ...(del ? [{ label: t("common.delete"), icon: "trash", danger: true, attrs: `data-del="${esc(id)}"`, run: () => deleteOne(id) }] : []),
      ]);
    },
  };
}
