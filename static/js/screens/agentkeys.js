/* PowerERP: Administration > API keys (the Agent Keys, docs/decisions/0034). A logged-in administrator creates a named
   key (shown once), revokes it, and reads what was done with it (its activity). */
import { $, $$, api, enc, esc, fmtDateTime, fmtInt, localDate, onDateFilter, reloadKeepingFocus, t, toast } from "../core.js";
import { confirmDialog } from "../dialog.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { busy as spin } from "../motion.js";
import { bindPager, pagerHtml } from "../pager.js";
import { debouncer, navGuard } from "../state.js";
import { pageHead } from "../views.js";

const SCREEN = "admin.agentKeys";
const STATUS_CLS = { active: "yes", expired: "off", revoked: "no" };
const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"];
const STATUS_CLASSES = ["2xx", "3xx", "4xx", "5xx"];
const errText = (e) => (t("err." + e.code) !== "err." + e.code ? t("err." + e.code) : t("err.generic"));
const query = (st) => Object.entries(st).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${k}=${enc(v)}`).join("&");
const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`;
export const statusBadgeOf = (s) => `<span class="badge ${STATUS_CLS[s] || "off"}">${esc(t("ak.status." + s))}</span>`;
// a cell of a list shown as a card on a phone (docs/decisions/0032): data-label before the value, at most 4 fields
const td = (label, html, extra = "") => `<td data-label="${esc(label)}" ${extra}>${html}</td>`;

// A key of the list: every value from the server goes through esc() (a name or an IP is never HTML)
export const keyRowHtml = (k) => `<tr>
          <td class="card-title"><b>${esc(k.name)}</b></td>
          ${td(t("ak.prefix"), `<code>${esc(k.prefix)}…</code>`, 'data-card="1"')}
          ${td(t("ak.status"), statusBadgeOf(k.status), 'data-card="2"')}
          ${td(t("ak.created"), `${esc(fmtDateTime(k.createdAt))}<div class="muted au-small">${esc(k.createdBy)}</div>`, 'class="card-hide"')}
          ${td(t("ak.expires"), esc(k.expiresOn || t("ak.never")), 'data-card="3"')}
          ${td(t("ak.lastUsed"), k.lastUsedAt ? `${esc(fmtDateTime(k.lastUsedAt))}<div class="muted au-small">${esc(k.lastUsedIp || "")}</div>` : esc(t("ak.neverUsed")), 'data-card="4"')}
          <td class="ak-actions"><a class="btn small" href="#/admin/agent-keys/${enc(k.id)}">${icon("eye", 14)} ${esc(t("ak.activity"))}</a>
            ${k.status === "revoked" ? "" : `<button type="button" class="btn small danger" data-revoke="${esc(k.id)}" data-name="${esc(k.name)}">${esc(t("ak.revoke"))}</button>`}</td></tr>`;

// A call of the activity: path, query and record are what an agent sent, escaped like everything else
const resultCls = (s) => (s >= 500 ? "no" : s >= 400 ? "warn" : "yes");
export const activityRowHtml = (a) => `<tr>
          <td class="card-title nowrap">${esc(fmtDateTime(a.at))}</td>
          ${td(t("ak.call"), `<b>${esc(a.method)}</b> ${esc(a.path)}${a.query ? `<span class="muted">?${esc(a.query)}</span>` : ""}`, 'class="wrap au-path" data-card="1"')}
          ${td(t("ak.result"), `<span class="badge ${resultCls(a.status)}">${esc(a.status)}</span>`, 'data-card="2"')}
          ${td(t("au.record"), esc(a.record), `class="wrap ${a.record ? "" : "blank"}" data-card="3"`)}
          ${td(t("au.ip"), esc(a.ip), 'data-card="4"')}
          ${td(t("ak.duration"), esc(t("ak.ms", { n: fmtInt(a.durationMs) })), 'class="num card-hide"')}</tr>`;

// ------------------------------------------------------------------ the keys
export function agentKeysView() {
  const st = { q: "", status: "", page: 1, size: 25 };
  let data = null;
  let seq = 0;
  let dialog = null; // null, "new", or { key }: the key just created, shown once
  let busy = false;
  const live = navGuard();
  const debounce = debouncer(live);
  return {
    async load() {
      const n = ++seq;
      const r = await api("admin/agent-keys?" + query(st));
      if (n !== seq || !live()) return false;
      data = r;
      return true;
    },
    render() {
      if (!live()) return;
      const pages = Math.max(1, Math.ceil(data.total / data.size));
      const rows = data.items.map(keyRowHtml).join("");
      $("#view").innerHTML = pageHead(t("ak.title"), t("ak.subtitle"), helpButtonOf(SCREEN)
        + `<button type="button" class="btn primary" id="akNew">${icon("plus", 16)} ${esc(t("ak.new"))}</button>`) + `
        <div class="card"><div class="toolbar">
          <span class="search-box">${icon("search", 16)}<input type="search" id="akQ" data-help-f="q" placeholder="${esc(t("ak.search"))}" aria-label="${esc(t("ak.search"))}" value="${esc(st.q)}"></span>
          <select id="akStatus" data-help-f="status" style="width:auto" aria-label="${esc(t("ak.status"))}">${opt("", t("common.filterAll", { f: t("ak.status") }), st.status)}${["active", "expired", "revoked"].map((s) => opt(s, t("ak.status." + s), st.status)).join("")}</select>
          <span class="count">${esc(t("common.records", { n: fmtInt(data.total) }))}</span></div>
          <div class="table-wrap">${data.items.length ? `<table class="grid list-grid ak-grid"><thead><tr><th>${esc(t("ak.name"))}</th><th>${esc(t("ak.prefix"))}</th>
            <th>${esc(t("ak.status"))}</th><th>${esc(t("ak.created"))}</th><th>${esc(t("ak.expires"))}</th><th>${esc(t("ak.lastUsed"))}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
            : `<div class="empty">${esc(t("ak.none"))}</div>`}</div>
          ${pagerHtml(data.page, pages)}</div>
        <p class="help">${esc(t("ak.note"))}</p>${this.dialogHtml()}`;
      decorateScreen(SCREEN);
      const reload = async (keepPage) => { if (!keepPage) st.page = 1; if ((await this.load()) && live()) this.render(); };
      $("#akQ").addEventListener("input", (e) => debounce(async () => {
        st.q = e.target.value; await reload();
        const q = $("#akQ"); if (q) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
      }, 350));
      $("#akStatus").addEventListener("change", async (e) => { st.status = e.target.value; await reload(); });
      bindPager($("#view"), data.page, async (p) => { st.page = p; await reload(true); });
      $("#akNew").addEventListener("click", () => { dialog = "new"; this.render(); $("#akName").focus(); });
      $$("[data-revoke]").forEach((b) => b.addEventListener("click", async () => {
        if (!(await confirmDialog({ title: t("ak.revoke"), text: t("ak.revokeConfirm", { name: b.dataset.name }), ok: t("ak.revoke"), danger: true }))) return;
        try {
          await api(`admin/agent-keys/${enc(b.dataset.revoke)}/revoke`, { method: "POST", body: {} });
          toast(t("ak.revoked", { name: b.dataset.name }), "success");
        } catch (err) { toast(errText(err), "error"); }
        await reload(true);
      }));
      this.bindDialog(reload);
    },
    dialogHtml() {
      if (!dialog) return "";
      const head = (title) => `<div class="card-head"><h2>${esc(title)}</h2><button type="button" class="btn small" id="akClose" aria-label="${esc(t("common.close"))}" title="${esc(t("common.close"))}">${icon("x", 16)}</button></div>`;
      if (dialog === "new") {
        return `<div class="modal-shade" id="akShade"></div><form class="modal ak-modal" id="akForm" role="dialog" aria-modal="true" aria-labelledby="akDlgTitle" novalidate>
          ${head(t("ak.newTitle")).replace("<h2>", '<h2 id="akDlgTitle">')}<div class="card-body">
          <div class="field"><label for="akName">${esc(t("ak.name"))}<span class="req">*</span></label>
            <input type="text" id="akName" data-help-f="name" maxlength="60" autocomplete="off" spellcheck="false"><p class="help">${esc(t("ak.name.help"))}</p></div>
          <div class="field"><label for="akExpires">${esc(t("ak.expires"))}</label>
            <input type="date" id="akExpires" data-help-f="expiresAt" min="${esc(localDate())}"><p class="help">${esc(t("ak.expires.help"))}</p></div>
          <div class="ak-buttons"><button type="button" class="btn" id="akCancel">${esc(t("common.cancel"))}</button>
            <button type="submit" class="btn primary" ${busy ? "disabled" : ""}>${esc(t("ak.create"))}</button></div></div></form>`;
      }
      return `<div class="modal-shade" id="akShade"></div><div class="modal ak-modal" role="dialog" aria-modal="true" aria-labelledby="akDlgTitle">
        ${head(t("ak.createdTitle", { name: dialog.name })).replace("<h2>", '<h2 id="akDlgTitle">')}<div class="card-body">
        <p class="note ak-warn">${icon("alert", 16)} ${esc(t("ak.onceWarn"))}</p>
        <div class="field"><label for="akKey">${esc(t("ak.key"))}</label>
          <div class="ak-key"><input type="text" id="akKey" data-help-f="key" readonly value="${esc(dialog.key)}" spellcheck="false">
          <button type="button" class="btn primary" id="akCopy">${esc(t("ak.copy"))}</button></div></div>
        <p class="help">${esc(t("ak.useHelp"))}</p>
        <div class="ak-buttons"><button type="button" class="btn" id="akDone">${esc(t("ak.done"))}</button></div></div></div>`;
    },
    bindDialog(reload) {
      if (!dialog) return;
      const close = async () => { dialog = null; await reload(true); }; // the key is forgotten: never shown again
      $("#akClose").addEventListener("click", close);
      if (dialog === "new") {
        $("#akCancel").addEventListener("click", () => { dialog = null; this.render(); });
        $("#akShade").addEventListener("click", () => { dialog = null; this.render(); });
        $("#akForm").addEventListener("submit", async (e) => {
          e.preventDefault();
          if (busy) return;
          busy = true;
          const done = spin($("#akForm [type=submit]"));
          try {
            const k = await api("admin/agent-keys", { method: "POST", body: { name: $("#akName").value.trim(), expiresAt: $("#akExpires").value } });
            dialog = { key: k.key, name: k.name };
            busy = false;
            this.render();
            $("#akKey").select();
          } catch (err) {
            busy = false;
            done();
            toast(errText(err), "error");
            const f = err.field === "expiresAt" ? $("#akExpires") : $("#akName");
            if (f) f.focus();
          }
        });
        return;
      }
      $("#akDone").addEventListener("click", close);
      $("#akCopy").addEventListener("click", async () => {
        const input = $("#akKey");
        input.select();
        let ok = false;
        try { await navigator.clipboard.writeText(input.value); ok = true; } catch (e) {
          try { ok = !!(document.execCommand && document.execCommand("copy")); } catch (e2) { ok = false; }
        }
        // copying refused (no clipboard access): the key stays selected for Ctrl+C
        toast(t(ok ? "ak.copied" : "ak.copyFailed"), ok ? "success" : "error", ok ? 3200 : 6000);
      });
    },
  };
}

// ------------------------------------------------------------------ the activity of one key
export function agentKeyActivityView(id) {
  const st = { from: "", to: "", method: "", status: "", path: "", page: 1, size: 50 };
  let data = null;
  let seq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  return {
    async load() {
      const n = ++seq;
      const r = await api(`admin/agent-keys/${enc(id)}/activity?` + query(st));
      if (n !== seq || !live()) return false;
      data = r;
      return true;
    },
    render() {
      if (!live()) return;
      const k = data.key;
      const pages = Math.max(1, Math.ceil(data.total / data.size));
      const rows = data.items.map(activityRowHtml).join("");
      const crumbs = `<a href="#/admin/agent-keys">${esc(t("menu.admin.agentKeys"))}</a>`;
      $("#view").innerHTML = pageHead(t("ak.activityTitle", { name: k.name }), `${k.prefix}… · ${t("ak.status." + k.status)}`, helpButtonOf(SCREEN)
        + `<a class="btn" href="#/admin/agent-keys">${icon("arrow-left", 16)} ${esc(t("ak.back"))}</a>`, crumbs) + `
        <div class="card"><div class="toolbar au-filters">
          <label>${esc(t("au.from"))} <input type="date" id="akFrom" data-help-f="activity.from" value="${esc(st.from)}"></label>
          <label>${esc(t("au.to"))} <input type="date" id="akTo" data-help-f="activity.to" value="${esc(st.to)}"></label>
          <select id="akMethod" data-help-f="activity.method" style="width:auto" aria-label="${esc(t("ak.method"))}">${opt("", t("common.filterAll", { f: t("ak.method") }), st.method)}${METHODS.map((m) => opt(m, m, st.method)).join("")}</select>
          <select id="akResult" data-help-f="activity.status" style="width:auto" aria-label="${esc(t("ak.result"))}">${opt("", t("common.filterAll", { f: t("ak.result") }), st.status)}${STATUS_CLASSES.map((s) => opt(s, t("ak.result." + s), st.status)).join("")}</select>
          <span class="search-box">${icon("search", 16)}<input type="search" id="akPath" data-help-f="activity.path" placeholder="${esc(t("ak.path"))}" aria-label="${esc(t("ak.path"))}" value="${esc(st.path)}"></span>
          <span class="count">${esc(t("common.records", { n: fmtInt(data.total) }))}</span></div>
          <div class="table-wrap">${data.items.length ? `<table class="grid list-grid ak-activity"><thead><tr><th>${esc(t("au.when"))}</th><th>${esc(t("ak.call"))}</th><th>${esc(t("ak.result"))}</th>
            <th>${esc(t("au.record"))}</th><th>${esc(t("au.ip"))}</th><th class="num">${esc(t("ak.duration"))}</th></tr></thead><tbody>${rows}</tbody></table>`
            : `<div class="empty">${esc(t("ak.noActivity"))}</div>`}</div>
          ${pagerHtml(data.page, pages)}</div>
        <p class="help">${esc(t("ak.activityNote"))}</p>`;
      decorateScreen(SCREEN);
      const reload = async (keepPage, focus) => {
        if (!keepPage) st.page = 1;
        return reloadKeepingFocus(focus, () => this.load(), () => this.render());
      };
      onDateFilter($("#akFrom"), async (v, how) => { st.from = v; await reload(false, how.fromTimer && "#akFrom"); });
      onDateFilter($("#akTo"), async (v, how) => { st.to = v; await reload(false, how.fromTimer && "#akTo"); });
      $("#akMethod").addEventListener("change", async (e) => { st.method = e.target.value; await reload(); });
      $("#akResult").addEventListener("change", async (e) => { st.status = e.target.value; await reload(); });
      $("#akPath").addEventListener("input", (e) => debounce(async () => {
        st.path = e.target.value;
        if (!(await reload())) return;
        const p = $("#akPath"); p.focus(); p.setSelectionRange(p.value.length, p.value.length);
      }, 350));
      bindPager($("#view"), data.page, async (p) => { st.page = p; await reload(true); });
    },
  };
}
