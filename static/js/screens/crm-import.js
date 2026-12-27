/* PowerERP: CRM > Import (decision 0041 §2.4, wave W2 task A): customers, contacts or leads from a CSV or Excel file,
   in three steps. 1. the file and what it holds; 2. the preview: each column mapped to a field (guessed from its name,
   changed here), each row planned (create, update: same external ID, flag: looks like an existing record, error) and
   nothing written yet; 3. the confirm writes the rows and flags the possible duplicates for review (never merged).
   An import over the plan's limit of active contacts writes nothing and says how many fit. #/crm/import
   The pure functions (no DOM) are exported for tests/js/crm-import.test.mjs. */
import { $, $$, api, esc, fmtInt, t, toast } from "../core.js";
import { fmtStamp } from "../stamp.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { bindPager, pagerHtml } from "../pager.js";
import { can, navGuard } from "../state.js";
import { pageHead } from "../views.js";
import { crmErrorText, focusSelector, redraw, tOr } from "./crm-common.js";

export const IMPORT = "crm.import";
export const DUPLICATES_ROUTE = "/crm/duplicates";
export const IMPORT_KINDS = ["customers", "contacts", "leads"];
export const ACTIONS = ["create", "update", "flag", "error", "skip"];
export const MAX_BYTES = 5 * 1024 * 1024;
export const ACCEPT = ".csv,.txt,.xlsx,.xlsm";

// The file in base64 (the API takes JSON): bytes -> base64 without a data URL prefix
export function bytesToBase64(bytes) {
  let s = "";
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) s += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + step)));
  return btoa(s);
}

// A file the screen refuses before sending it: "" when it may be sent
export function fileProblem(file) {
  if (!file) return "required";
  if (!/\.(csv|txt|xlsx|xlsm)$/i.test(file.name || "")) return "type";
  if (!file.size) return "empty";
  return file.size > MAX_BYTES ? "too_large" : "";
}

// The label of a field of the import (the lead / customer / contact labels when they exist)
export const fieldLabel = (f) => (f ? tOr("crm.imp.f." + f, f) : t("crm.imp.skipColumn"));

// What is wrong with a mapping, before sending it: the required fields not mapped, a field mapped twice
export function mappingProblems(mapping, fields) {
  const used = Object.values(mapping || {}).filter(Boolean);
  const twice = used.filter((f, i) => used.indexOf(f) !== i);
  const missing = (fields || []).filter((f) => f.lRequired && !used.includes(f.cField)).map((f) => f.cField);
  return [...missing.map((f) => ({ code: "required", field: f })), ...[...new Set(twice)].map((f) => ({ code: "duplicate", field: f }))];
}

// The text of a mapping error of the server ({error, detail}: the field or column)
export function mappingErrorText(e) {
  if (!e) return "";
  const what = e.detail ? (String(e.detail).startsWith("c") || String(e.detail).startsWith("d") || String(e.detail).startsWith("l") ? fieldLabel(e.detail) : e.detail) : "";
  return t("crm.imp.map." + e.error, { f: what });
}

// The rows that will be written (the confirm is offered only when some will)
export const writable = (counts) => (counts ? (counts.create || 0) + (counts.update || 0) + (counts.flag || 0) : 0);

// The text of a row's outcome: its action, the record, the candidate it looks like or its error
// done: the import was written (before it, the preview says what WILL happen, B-19)
export function rowOutcome(r, done = true) {
  if (r.cAction === "error") {
    const field = r.cField ? fieldLabel(r.cField) : "";
    return `${tOr("err." + r.cError, r.cError)}${field ? ` (${field})` : ""}${r.cCandidate ? ` · ${r.cCandidate}` : ""}`;
  }
  if (r.cAction === "flag") return t(done ? "crm.imp.looksLike" : "crm.imp.looksLikePreview", { c: r.cCandidate });
  if (r.cAction === "update") return t("crm.imp.updates", { c: r.cRecord });
  return r.cRecord ? t("crm.imp.created", { c: r.cRecord }) : "";
}

// The message of a refusal of the confirm: over the plan's limit of contacts, with how many fit
export function limitText(e) {
  const d = e && e.info;
  if (!e || e.code !== "limit_reached" || !d || typeof d !== "object") return "";
  return t("crm.imp.overLimit", { adding: fmtInt(d.adding), used: fmtInt(d.used), limit: fmtInt(d.limit), fit: fmtInt(d.fit) });
}

const badge = (a) => `<span class="badge crm-imp-${esc(a)}">${esc(t("crm.imp.action." + a))}</span>`;

export function crmImportView() {
  const live = navGuard();
  const st = { kind: "customers", job: null, jobs: [], error: null, mapError: "", limit: "", busy: false, action: "", page: 1, size: 50, mapping: {} };
  const editable = () => can(IMPORT, "create");
  const rowsQuery = () => `?page=${st.page}&size=${st.size}${st.action ? `&action=${st.action}` : ""}`;
  const take = (job) => { st.job = job; st.mapping = { ...(job.mapping || {}) }; };
  return {
    async load() {
      try {
        st.jobs = (await api("v1/imports")).items || [];
        st.error = null;
      } catch (e) {
        st.error = e;
      }
      return live();
    },
    render() {
      if (!live()) return;
      let body;
      if (st.error && !st.job) body = `<div class="card"><div class="empty crm-error" role="alert"><p>${esc(crmErrorText(st.error))}</p><button type="button" class="btn primary" id="impRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div></div>`;
      else if (!st.job) body = this.uploadHtml();
      else body = this.jobHtml();
      $("#view").innerHTML = pageHead(t("crm.imp.title"), t("crm.imp.subtitle"), helpButtonOf(IMPORT)) + body;
      decorateScreen(IMPORT);
      this.bind();
    },
    uploadHtml() {
      const opt = (k) => `<option value="${k}" ${st.kind === k ? "selected" : ""}>${esc(t("crm.imp.kind." + k))}</option>`;
      const form = editable() ? `<div class="card"><div class="card-head"><h2>${esc(t("crm.imp.step1"))}</h2></div><div class="card-body">
        <div class="form-grid">
          <div class="field span-2"><label for="impKind">${esc(t("crm.imp.kind"))}</label><select id="impKind" data-help-f="kind">${IMPORT_KINDS.map(opt).join("")}</select>
            <span class="help">${esc(t("crm.imp.kind.help." + st.kind))}</span></div>
          <div class="field span-2"><label for="impFile">${esc(t("crm.imp.file"))} <span class="req" aria-hidden="true">*</span></label>
            <input type="file" id="impFile" data-help-f="file" accept="${ACCEPT}" aria-required="true" aria-describedby="impFile_h impFile_e">
            <span class="help" id="impFile_h">${esc(t("crm.imp.file.help"))}</span><span class="err" id="impFile_e" role="alert"></span></div>
        </div>
      </div><div class="card-actions"><span class="card-actions-gap"></span><button type="button" class="btn primary" id="impUpload" ${st.busy ? "disabled" : ""}>${icon("file", 16)} ${esc(t(st.busy ? "crm.imp.reading" : "crm.imp.upload"))}</button></div></div>` : `<div class="card"><div class="empty"><p>${esc(t("crm.imp.readOnly"))}</p></div></div>`;
      const th = (l) => `<th scope="col">${esc(t(l))}</th>`;
      const td = (l, v) => `<td data-label="${esc(t(l))}">${v}</td>`;
      const recent = st.jobs.length ? `<div class="table-wrap"><table class="grid crm-table"><thead><tr>${th("crm.imp.dCreated")}${th("crm.imp.file")}${th("crm.imp.kind")}${th("crm.imp.cStatus")}${th("crm.imp.result")}<th scope="col"><span class="sr-only">${esc(t("crm.imp.open"))}</span></th></tr></thead><tbody>
        ${st.jobs.map((j) => `<tr>${td("crm.imp.dCreated", esc(fmtStamp(j.dCreated)))}${td("crm.imp.file", esc(j.cFileName))}${td("crm.imp.kind", esc(t("crm.imp.kind." + j.cKind)))}
          ${td("crm.imp.cStatus", esc(t("crm.imp.status." + j.cStatus)))}${td("crm.imp.result", ACTIONS.filter((a) => j.counts[a]).map((a) => `${badge(a)} ${esc(fmtInt(j.counts[a]))}`).join(" ") || "—")}
          <td><button type="button" class="btn small" data-job="${j.id}">${esc(t("crm.imp.open"))}</button></td></tr>`).join("")}</tbody></table></div>`
        : `<div class="empty"><p>${esc(t("crm.imp.none"))}</p></div>`;
      return `${form}<div class="card"><div class="card-head"><h2>${esc(t("crm.imp.recent"))}</h2></div>${recent}</div>`;
    },
    jobHtml() {
      const j = st.job;
      const done = j.cStatus === "done";
      const c = j.counts || {};
      const kpi = (a) => `<button type="button" class="card kpi crm-kpi ${st.action === a ? "on" : ""}" data-act="${a}" aria-pressed="${st.action === a}">
        <div class="label">${esc(t("crm.imp.action." + a))}</div><div class="value">${esc(fmtInt(c[a] || 0))}</div></button>`;
      const fields = j.fields || [];
      const local = mappingProblems(st.mapping, fields);
      const serverError = j.mappingError ? mappingErrorText(j.mappingError) : "";
      const problems = [...local.map((p) => t("crm.imp.map." + p.code, { f: fieldLabel(p.field) })), ...(serverError && !local.length ? [serverError] : [])];
      const changed = JSON.stringify(st.mapping) !== JSON.stringify(j.mapping || {});
      const mapRows = (j.columns || []).map((col, i) => {
        const id = `impMap${i}`;
        const opts = [["", t("crm.imp.skipColumn")], ...fields.map((f) => [f.cField, fieldLabel(f.cField) + (f.lRequired ? " *" : "")])];
        return `<div class="field span-2"><label for="${id}">${esc(col)}</label><select id="${id}" data-col="${esc(col)}" ${done || !editable() ? "disabled" : ""}>
          ${opts.map(([v, l]) => `<option value="${esc(v)}" ${(st.mapping[col] || "") === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>`;
      }).join("");
      const mapCard = `<div class="card"><div class="card-head"><h2>${esc(t(done ? "crm.imp.mapping" : "crm.imp.step2"))}</h2></div><div class="card-body">
        ${done ? "" : `<p class="help">${esc(t("crm.imp.step2.help"))}</p>`}
        <div class="form-grid">${mapRows}</div>
        ${problems.length ? `<div class="alert error" role="alert"><ul>${problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul></div>` : ""}
      </div>${done || !editable() ? "" : `<div class="card-actions"><span class="card-actions-gap"></span><button type="button" class="btn" id="impApply" ${!changed || local.length || st.busy ? "disabled" : ""}>${esc(t("crm.imp.apply"))}</button></div>`}</div>`;
      const rows = (j.rows && j.rows.items) || [];
      const th = (l) => `<th scope="col">${esc(t(l))}</th>`;
      const td = (l, v, cls = "") => `<td class="${cls}" data-label="${esc(t(l))}">${v}</td>`;
      const preview = (r) => (j.columns || []).filter((col) => st.mapping[col]).slice(0, 3).map((col) => esc(r.data[col] ?? "")).filter(Boolean).join(" · ");
      const table = rows.length ? `<div class="table-wrap"><table class="grid crm-table"><thead><tr>${th("crm.imp.iRow")}${th("crm.imp.cAction")}${th("crm.imp.values")}${th("crm.imp.outcome")}</tr></thead><tbody>
        ${rows.map((r) => `<tr class="${r.cAction === "error" ? "crm-overdue" : ""}">${td("crm.imp.iRow", esc(r.iRow))}${td("crm.imp.cAction", badge(r.cAction))}${td("crm.imp.values", preview(r) || "—", "crm-wrap")}${td("crm.imp.outcome", esc(rowOutcome(r, done)), "crm-wrap")}</tr>`).join("")}
        </tbody></table></div>${pagerHtml(st.page, Math.ceil((j.rows.total || 0) / st.size))}` : `<div class="empty"><p>${esc(t("crm.imp.noRows"))}</p></div>`;
      const n = writable(c);
      const bar = done
        ? `<div class="card-actions"><button type="button" class="btn" id="impNew">${esc(t("crm.imp.another"))}</button><span class="card-actions-gap"></span>
            ${c.flag && can("crm.duplicates") ? `<a class="btn primary" href="#${DUPLICATES_ROUTE}">${esc(t("crm.imp.toDuplicates", { n: fmtInt(c.flag) }))}</a>` : ""}</div>`
        : `<div class="card-actions"><button type="button" class="btn" id="impNew">${esc(t("crm.imp.startOver"))}</button><span class="card-actions-gap"></span>
            ${editable() ? `<button type="button" class="btn primary" id="impConfirm" ${!n || problems.length || changed || st.busy ? "disabled" : ""}>${icon("check", 16)} ${esc(t("crm.imp.confirm", { n: fmtInt(n) }))}</button>` : ""}</div>`;
      const status = done ? `<div class="alert success" role="status">${esc(t("crm.imp.doneText", { n: fmtInt(n), e: fmtInt(c.error || 0) }))}</div>`
        : `<div class="alert info" role="status">${esc(t("crm.imp.dryRun"))}</div>`;
      // step 1 keeps its title once the file is read (B-19: the numbering does not start at 2)
      return `<div class="card" id="impStep" tabindex="-1"><div class="card-head"><h2>${esc(t(done ? "crm.imp.file" : "crm.imp.step1"))}</h2></div><div class="card-body"><p><b>${esc(j.cFileName)}</b> · ${esc(t("crm.imp.kind." + j.cKind))} · ${esc(t("common.records", { n: fmtInt(c.total || 0) }))}</p>${status}
          ${st.limit ? `<div class="alert error" role="alert">${esc(st.limit)}</div>` : ""}${st.error ? `<div class="alert error" role="alert">${esc(crmErrorText(st.error))}</div>` : ""}</div></div>
        ${mapCard}<div class="kpis crm-kpis">${ACTIONS.map(kpi).join("")}</div>
        <div class="card"><div class="card-head"><h2>${esc(t("crm.imp.rows"))}</h2></div>${table}${bar}</div>`;
    },
    bind() {
      const busy = async (fn) => {
        if (st.busy) return;
        st.busy = true;
        // the focus stays on the control used; a step that replaces it (file read, import done) starts at its title
        const key = focusSelector(document.activeElement);
        this.render();
        try { await fn(); } finally {
          st.busy = false;
          if (live()) redraw(() => this.render(), { to: key, or: ["#impStep", "#impFile"] });
        }
      };
      const fail = (e) => { st.limit = limitText(e); st.error = st.limit ? null : e; };
      if ($("#impRetry")) $("#impRetry").addEventListener("click", async () => { if (await this.load()) redraw(() => this.render(), { or: ["#impRetry", "#impFile"] }); });
      if ($("#impKind")) $("#impKind").addEventListener("change", (e) => { st.kind = e.target.value; this.render(); $("#impKind").focus(); });
      if ($("#impUpload")) $("#impUpload").addEventListener("click", () => {
        const file = $("#impFile").files && $("#impFile").files[0];
        const why = fileProblem(file);
        $("#impFile").removeAttribute("aria-invalid");
        if (why) {
          $("#impFile").setAttribute("aria-invalid", "true");
          $("#impFile_e").textContent = t(why === "required" ? "err.required" : "crm.imp.file." + why);
          $("#impFile").focus();
          return;
        }
        busy(async () => {
          try {
            const content = bytesToBase64(new Uint8Array(await file.arrayBuffer()));
            take(await api("v1/imports", { method: "POST", body: { kind: st.kind, cFileName: file.name, cContent: content } }));
            st.error = null; st.limit = ""; st.page = 1; st.action = "";
          } catch (e) {
            if (!live()) return;
            st.error = e;
            toast(crmErrorText(e) + (e.code === "invalid_file" && e.detail ? ` (${t("crm.imp.file." + e.detail)})` : ""), "error");
            st.error = null;
          }
        });
      });
      $$("[data-job]").forEach((b) => b.addEventListener("click", () => busy(async () => {
        try { take(await api(`v1/imports/${b.dataset.job}${rowsQuery()}`)); } catch (e) { toast(crmErrorText(e), "error"); }
      })));
      $$("[data-col]").forEach((s) => s.addEventListener("change", (e) => {
        st.mapping[s.dataset.col] = e.target.value;
        const id = s.id;
        this.render();
        if ($("#" + id)) $("#" + id).focus();
      }));
      const reloadRows = () => busy(async () => {
        try { take(await api(`v1/imports/${st.job.id}${rowsQuery()}`)); } catch (e) { fail(e); }
      });
      $$("[data-act]").forEach((b) => b.addEventListener("click", () => { st.action = st.action === b.dataset.act ? "" : b.dataset.act; st.page = 1; reloadRows(); }));
      if ($(".pager")) bindPager($("#view"), st.page, (p) => { st.page = p; reloadRows(); });
      if ($("#impApply")) $("#impApply").addEventListener("click", () => busy(async () => {
        try {
          take(await api(`v1/imports/${st.job.id}/preview`, { method: "POST", body: { mapping: st.mapping } }));
          st.error = null; st.limit = ""; st.page = 1;
        } catch (e) { fail(e); }
      }));
      if ($("#impConfirm")) $("#impConfirm").addEventListener("click", () => busy(async () => {
        try {
          take(await api(`v1/imports/${st.job.id}/confirm`, { method: "POST" }));
          st.error = null; st.limit = ""; st.page = 1; st.action = "";
          toast(t("crm.imp.doneToast"), "success");
        } catch (e) { fail(e); }
      }));
      if ($("#impNew")) $("#impNew").addEventListener("click", async () => {
        st.job = null; st.error = null; st.limit = ""; st.mapping = {};
        await this.load();
        this.render();
        if ($("#impFile")) $("#impFile").focus();
      });
    },
  };
}
