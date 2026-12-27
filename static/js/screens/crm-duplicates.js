/* PowerERP: CRM > Duplicates (decision 0041 §2.4, wave W2 task A): the possible duplicates flagged by the imports and
   the scans, for review. Nothing is merged by itself: a pair is dismissed (not the same) or, for two customers,
   merged after a preview. The preview shows field by field the value of each customer (the one kept can be
   changed), what moves to the customer kept (contacts, addresses, leads, activities, messages, draft invoices) and
   what stays (issued invoices); the merge keeps the code and id of the customer kept and archives the other one.
   #/crm/duplicates. The pure functions (no DOM) are exported for tests/js/crm-import.test.mjs. */
import { $, $$, api, enc, esc, fmtInt, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { bindPager, pagerHtml } from "../pager.js";
import { can, navGuard } from "../state.js";
import { keptState, pageHead } from "../views.js";
import { LEAD_ROUTE, crmErrorText, redraw, tOr } from "./crm-common.js";

export const DUPLICATES = "crm.duplicates";
export const dupFilters = keptState(() => ({ kind: "customer", status: "open", page: 1, size: 25 }));
export const pairQuery = (f = dupFilters) => `kind=${enc(f.kind)}&status=${enc(f.status)}&page=${f.page}&size=${f.size}`;

// The reasons of a pair as text (name, e-mail, phone, business number)
export const reasonsText = (reasons) => (reasons || []).map((r) => t("crm.dup.reason." + r)).join(", ");

// The label of a customer field of the merge (the customer form's labels)
export const mergeFieldLabel = (f) => tOr("crm.imp.f." + f, tOr("sales.f." + f, tOr("f." + f, f)));

// The choice of each field at the start: the preview's (the master's value, else the first one filled)
export const defaultChoices = (preview) => Object.fromEntries(((preview && preview.fields) || []).map((f) => [f.cField, f.cSource]));

// The request of the merge: only the fields whose choice is not the master, with the versions of the preview
export function mergePayload(preview, choices) {
  const master = preview.master.cCode;
  const fields = Object.fromEntries(Object.entries(choices || {}).filter(([, code]) => code && code !== master));
  return { master, others: preview.others.map((o) => o.cCode), fields, versions: { ...preview.versions } };
}

// The value a field will have after the merge, with the current choices
export function keptValue(field, choices, master) {
  const src = (choices && choices[field.cField]) || field.cSource;
  return src === master ? field.master : field.values[src];
}

// What moves, as "2 contacts, 1 lead" (the counts that are not zero)
export const movesText = (moves) => Object.entries(moves || {}).filter(([, n]) => n).map(([k, n]) => t("crm.dup.moves." + k, { n: fmtInt(n) })).join(", ");

const side = (s, kind) => (kind === "lead"
  ? `<a href="#${LEAD_ROUTE}/${esc(s.iNo)}">${esc(s.iNo)} · ${esc(s.cName || "")}</a>`
  : `<b>${esc(s.cCode)}</b> · ${esc(s.cName || "")}`) + `<div class="muted">${[s.cEmail, s.cPhone, s.cCity].filter(Boolean).map(esc).join(" · ")}</div>`;

export function crmDuplicatesView() {
  const live = navGuard();
  const f = dupFilters;
  let data = null, error = null, merging = null, preview = null, choices = {}, mergeError = null, busy = false;
  return {
    async load() {
      try {
        data = await api(`v1/crm/duplicates?${pairQuery(f)}`);
        error = null;
      } catch (e) {
        error = e;
      }
      return live();
    },
    render() {
      if (!live()) return;
      const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`;
      const tools = `<div class="toolbar crm-filters">
        <select id="dupKind" data-help-f="kind" aria-label="${esc(t("crm.dup.kind"))}">${["customer", "lead"].map((k) => opt(k, t("crm.dup.kind." + k), f.kind)).join("")}</select>
        <select id="dupStatus" data-help-f="status" aria-label="${esc(t("crm.dup.cStatus"))}">${["open", "dismissed", "merged", "all"].map((s) => opt(s, t("crm.dup.status." + s), f.status)).join("")}</select>
        <span class="count" role="status">${data ? esc(t("common.records", { n: fmtInt(data.total) })) : esc(t("common.loading"))}</span></div>`;
      let body;
      if (error) body = `<div class="empty crm-error" role="alert"><p>${esc(crmErrorText(error))}</p><button type="button" class="btn primary" id="dupRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div>`;
      else if (!data) body = `<div class="empty"><p>${esc(t("common.loading"))}</p></div>`;
      else if (!data.items.length) body = `<div class="empty"><p>${esc(t(f.status === "open" ? "crm.dup.none" : "crm.dup.noneFound"))}</p></div>`;
      else {
        const th = (l) => `<th scope="col">${esc(t(l))}</th>`;
        const td = (l, v, cls = "") => `<td class="${cls}" data-label="${esc(t(l))}">${v}</td>`;
        const rows = data.items.map((p) => {
          const acts = p.cStatus === "open" ? [
            p.cKind === "customer" && can(DUPLICATES, "merge") ? `<button type="button" class="btn small primary" data-merge="${p.id}">${icon("link", 14)} ${esc(t("crm.dup.merge"))}</button>` : "",
            can(DUPLICATES, "edit") ? `<button type="button" class="btn small" data-dismiss="${p.id}">${esc(t("crm.dup.dismiss"))}</button>` : "",
          ].join("") : `<span class="muted">${esc(t("crm.dup.status." + p.cStatus))}${p.cDecidedBy ? " · " + esc(p.cDecidedBy) : ""}</span>`;
          return `<tr>${td("crm.dup.a", side(p.a, p.cKind), "crm-wrap")}${td("crm.dup.b", side(p.b, p.cKind), "crm-wrap")}
            ${td("crm.dup.reasons", esc(reasonsText(p.reasons)))}${td("crm.dup.source", esc(t("crm.dup.source." + p.cSource)))}
            ${td("crm.dup.actions", `<div class="crm-act-tools">${acts}</div>`)}</tr>`;
        }).join("");
        body = `<div class="table-wrap"><table class="grid crm-table"><thead><tr>${th("crm.dup.a")}${th("crm.dup.b")}${th("crm.dup.reasons")}${th("crm.dup.source")}${th("crm.dup.actions")}</tr></thead><tbody>${rows}</tbody></table></div>
          ${pagerHtml(f.page, Math.ceil(data.total / f.size))}`;
      }
      const scan = can(DUPLICATES, "edit") ? `<button type="button" class="btn" id="dupScan" ${busy ? "disabled" : ""}>${icon("search", 16)} ${esc(t("crm.dup.scan"))}</button>` : "";
      $("#view").innerHTML = pageHead(t("crm.dup.title"), t("crm.dup.subtitle"), scan + helpButtonOf(DUPLICATES))
        + (merging ? this.mergeHtml() : "") + `<div class="card">${tools}${body}</div>`;
      decorateScreen(DUPLICATES);
      this.bind();
    },
    mergeHtml() {
      const p = merging;
      if (!preview) {
        return `<div class="card" id="dupMerge" tabindex="-1">${mergeError ? `<div class="card-body"><div class="alert error" role="alert">${esc(crmErrorText(mergeError))}</div></div>
          <div class="card-actions"><span class="card-actions-gap"></span><button type="button" class="btn" id="dupCancel">${esc(t("common.cancel"))}</button></div>` : `<div class="card-body"><p>${esc(t("common.loading"))}</p></div>`}</div>`;
      }
      const master = preview.master.cCode;
      const all = [preview.master, ...preview.others];
      const masterPick = `<fieldset class="field span-4"><legend>${esc(t("crm.dup.keep"))}</legend>
        ${[p.a.cCode, p.b.cCode].map((c) => `<label class="check"><input type="radio" name="dupMaster" value="${esc(c)}" ${c === master ? "checked" : ""}> ${esc(c)} · ${esc((all.find((x) => x.cCode === c) || {}).cName || "")}</label>`).join("")}
        <span class="help">${esc(t("crm.dup.keep.help"))}</span></fieldset>`;
      const differs = preview.fields.filter((x) => x.lDiffers);
      const th = (l) => `<th scope="col">${esc(l)}</th>`;
      const radio = (x, code, value) => `<label class="check"><input type="radio" name="dupF_${esc(x.cField)}" value="${esc(code)}" data-field="${esc(x.cField)}" ${(choices[x.cField] || x.cSource) === code ? "checked" : ""}> ${esc(value === "" || value == null ? "—" : String(value))}</label>`;
      const table = differs.length ? `<div class="table-wrap"><table class="grid crm-table"><thead><tr>${th(t("crm.dup.field"))}${all.map((r) => th(r.cCode)).join("")}</tr></thead><tbody>
        ${differs.map((x) => `<tr><td data-label="${esc(t("crm.dup.field"))}">${esc(mergeFieldLabel(x.cField))}</td>
          <td data-label="${esc(master)}">${radio(x, master, x.master)}</td>${preview.others.map((o) => `<td data-label="${esc(o.cCode)}">${radio(x, o.cCode, x.values[o.cCode])}</td>`).join("")}</tr>`).join("")}
        </tbody></table></div>` : `<p class="help">${esc(t("crm.dup.sameValues"))}</p>`;
      const moves = movesText(preview.moves);
      return `<div class="card" id="dupMerge" tabindex="-1"><div class="card-head"><h2>${esc(t("crm.dup.mergeTitle"))}</h2></div><div class="card-body">
        <div class="form-grid">${masterPick}</div>
        <h3>${esc(t("crm.dup.fields"))}</h3>${table}
        <p>${esc(moves ? t("crm.dup.movesTo", { m: moves, c: master }) : t("crm.dup.nothingMoves"))}</p>
        ${preview.stays.issuedInvoices ? `<p class="help">${esc(t("crm.dup.stays", { n: fmtInt(preview.stays.issuedInvoices) }))}</p>` : ""}
        <div class="alert warn" role="note">${esc(t("crm.dup.archived", { c: preview.others.map((o) => o.cCode).join(", "), m: master }))}</div>
        ${mergeError ? `<div class="alert error" role="alert">${esc(crmErrorText(mergeError))}</div>` : ""}
      </div><div class="card-actions"><button type="button" class="btn" id="dupCancel">${esc(t("common.cancel"))}</button><span class="card-actions-gap"></span>
          <button type="button" class="btn primary" id="dupDoMerge" ${busy ? "disabled" : ""}>${icon("check", 16)} ${esc(t("crm.dup.doMerge", { c: master }))}</button></div></div>`;
    },
    async openMerge(pair, masterCode) {
      merging = pair; preview = null; mergeError = null; choices = {};
      redraw(() => this.render(), { or: "#dupMerge" });
      const other = masterCode === pair.a.cCode ? pair.b.cCode : pair.a.cCode;
      try {
        preview = await api(`v1/customers/${enc(masterCode)}/merge-preview?others=${enc(other)}`);
        choices = defaultChoices(preview);
      } catch (e) {
        mergeError = e;
      }
      if (!live()) return;
      this.render();
      const first = $("#dupMerge input:checked") || $("#dupMerge button");
      if (first) first.focus();
    },
    bind() {
      const reload = async (to = "") => { if (await this.load()) redraw(() => this.render(), { to, or: ["[data-merge], [data-dismiss]", "#dupStatus"] }); };
      if ($("#dupRetry")) $("#dupRetry").addEventListener("click", () => reload());
      $("#dupKind") && $("#dupKind").addEventListener("change", (e) => { f.kind = e.target.value; f.page = 1; merging = null; reload("#dupKind"); });
      $("#dupStatus") && $("#dupStatus").addEventListener("change", (e) => { f.status = e.target.value; f.page = 1; reload("#dupStatus"); });
      bindPager($("#view"), f.page, (p) => { f.page = p; reload(); });
      const find = (id) => data.items.find((p) => String(p.id) === String(id));
      if ($("#dupScan")) $("#dupScan").addEventListener("click", async () => {
        busy = true; redraw(() => this.render(), { or: "#dupStatus" });
        try {
          const r = await api("v1/crm/duplicates/scan", { method: "POST" });
          toast(t("crm.dup.scanned", { n: fmtInt(r.flagged) }), "success");
        } catch (e) { toast(crmErrorText(e), "error"); }
        busy = false;
        await reload("#dupScan");
      });
      $$("[data-dismiss]").forEach((b) => b.addEventListener("click", async () => {
        try {
          await api(`v1/crm/duplicates/${b.dataset.dismiss}/dismiss`, { method: "POST" });
          toast(t("crm.dup.dismissed"), "success");
        } catch (e) { toast(crmErrorText(e), "error"); }
        await reload();
      }));
      $$("[data-merge]").forEach((b) => b.addEventListener("click", () => { const p = find(b.dataset.merge); this.openMerge(p, p.a.cCode); }));
      $$("input[name=dupMaster]").forEach((r) => r.addEventListener("change", () => this.openMerge(merging, r.value)));
      $$("input[data-field]").forEach((r) => r.addEventListener("change", () => { choices[r.dataset.field] = r.value; }));
      if ($("#dupCancel")) $("#dupCancel").addEventListener("click", () => {
        const id = merging.id;
        merging = null; preview = null;
        redraw(() => this.render(), { to: `[data-merge="${id}"]`, or: "#dupStatus" });
      });
      if ($("#dupDoMerge")) $("#dupDoMerge").addEventListener("click", async () => {
        busy = true; mergeError = null; redraw(() => this.render(), { or: "#dupMerge" });
        try {
          const r = await api("v1/customers/merge", { method: "POST", body: mergePayload(preview, choices) });
          toast(t("crm.dup.merged", { c: r.merged.join(", "), m: r.master.cCode }), "success");
          merging = null; preview = null;
        } catch (e) {
          mergeError = e; // a stale version: the preview is read again by opening the merge again
        }
        busy = false;
        await reload(mergeError ? "#dupDoMerge" : "#dupStatus");
      });
    },
  };
}
