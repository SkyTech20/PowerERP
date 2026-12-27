/* PowerERP: Administration > Personal data (Quebec Law 25). Find what the ERP keeps on a person, give it to them,
   anonymize it; the person in charge, where the data is hosted and the retention rule. */
import { $, $$, api, enc, esc, fmtDateTime, fmtInt, lang, t, toast } from "../core.js";
import { confirmDialog } from "../dialog.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { debouncer, navGuard } from "../state.js";
import { pageHead } from "../views.js";

const SCREEN = "admin.privacy";
const POLICY = [
  ["cOfficerName", 1], ["cOfficerTitle", 1], ["cOfficerEmail", 1],
  ["cHosting", 1], ["cRegion", 1], ["iRetentionMonths", 1],
];
const tOr = (k, d) => (t(k) !== k ? t(k) : d);
const errorText = (err) => tOr("err." + err.code, t("err.generic"));
const kindBadge = (k) => `<span class="badge pv-${esc(k)}">${esc(t("pv.kind." + k))}</span>`;
const statusOf = (p) => (p.anonymized ? `<span class="badge">${esc(t("pv.anonymized"))}</span>`
  : `<span class="badge ${p.active ? "yes" : "no"}">${esc(t(p.active ? "opt.active" : "opt.inactive"))}</span>`);
const contact = (p) => [p.email, p.phone].filter(Boolean).map(esc).join("<br>") || "—";
const docLabel = (d) => tOr(`pv.doc.${d.table}.${d.column}`, `${d.table}.${d.column}`);
const fieldLabel = (k) => tOr("pv.f." + k, k);
// the order of the fields kept on a person (the server answers them in any order)
const ORDER = ["name", "username", "company", "lead", "email", "title", "function", "phone", "mobile", "website", "role", "lang", "active", "created", "lastLogin",
  "customer", "customer_name", "address", "address_name", "address1", "address2", "city", "province", "zip_code",
  "country", "invoices", "warehouse", "consent", "consent_date", "opt_out", "source", "referrer", "notes", "close_note", "external_id"];
const byOrder = ([a], [b]) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99);
const LEAD = "lead"; // a prospect of the CRM: its own texts
const show = (v) => (v === true ? t("common.yes") : v === false ? t("common.no") : v == null || v === "" ? "—" : String(v));

// What the dialog says before anonymizing (exported for the tests); a prospect: which lead (p.where: "#12 Its title")
export const anonymizeText = (p) => t(p.kind === LEAD ? "pv.anonymize.confirm.lead" : "pv.anonymize.confirm", { n: p.name || p.ref, lead: p.where });

// What the anonymization left for the administrator to read, by place (exported for the tests)
export const leftHtml = (left) => (!left?.length ? "" : `<div class="alert warn" id="pvLeft"><p>${esc(t("pv.left"))}</p><ul>${
  left.map((x) => `<li>${esc(t("pv.left." + x.table))} : ${fmtInt(x.count)}</li>`).join("")}</ul></div>`);

export function privacyView() {
  const st = { q: "", items: null, more: false, open: null, file: null, left: [] };
  let policy = {};
  let due = { months: 0, before: "", items: [] };
  let busy = false;
  let searchSeq = 0; // the latest search: an older answer that arrives later is dropped
  const live = navGuard(); // false once the user has moved to another screen
  const debounce = debouncer(live);
  const search = async (q) => (q.length >= 2 ? api("privacy/search?q=" + enc(q)) : { items: null, more: false });
  const loadDue = async () => { due = await api("privacy/retention"); };
  return {
    async load() { [policy, due] = await Promise.all([api("privacy/policy"), api("privacy/retention")]); },
    render() {
      if (!live()) return;
      const results = st.items == null ? `<p class="help">${esc(t("pv.search.help"))}</p>`
        : !st.items.length ? `<div class="empty">${esc(t("pv.none"))}</div>`
        : `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("pv.name"))}</th><th>${esc(t("pv.kind"))}</th>
            <th>${esc(t("pv.where"))}</th><th>${esc(t("pv.contact"))}</th><th>${esc(t("pv.status"))}</th><th></th></tr></thead><tbody>
            ${st.items.map((p, i) => `<tr class="${st.open === i ? "pv-open" : ""}"><td><b>${esc(p.name || "—")}</b></td><td>${kindBadge(p.kind)}</td>
              <td class="wrap">${esc(p.where)}</td><td class="wrap">${contact(p)}</td><td>${statusOf(p)}</td>
              <td><button type="button" class="btn small" data-open="${i}">${esc(t("pv.openFile"))}</button></td></tr>`).join("")}
            </tbody></table></div>${st.more ? `<div class="alert warn" id="pvMore">${esc(t("pv.more"))}</div>` : ""}`;
      const policyFields = POLICY.map(([f]) => `<div class="field"><label for="pv_${f}">${esc(t("pv.f." + f))}</label>
        <input type="${f === "iRetentionMonths" ? "number" : f === "cOfficerEmail" ? "email" : "text"}" id="pv_${f}" data-pv="${f}" data-help-f="${f}"
          ${f === "iRetentionMonths" ? 'min="1" max="600"' : ""} value="${esc(policy[f] ?? "")}"></div>`).join("");
      const dueRows = due.items.map((p) => `<tr><td><b>${esc(p.name || "—")}</b></td><td>${kindBadge(p.kind)}</td><td>${esc(p.where)}</td>
        <td>${p.kind === "user" ? esc(p.lastLogin ? fmtDateTime(p.lastLogin) : t("pv.never")) : esc(t("pv.noInvoice"))}</td></tr>`).join("");
      $("#view").innerHTML = pageHead(t("pv.title"), t("pv.subtitle"), helpButtonOf(SCREEN)) + `
        <div class="card"><div class="card-head"><h2>${esc(t("pv.find"))}</h2></div>
          <div class="toolbar"><input type="search" id="pvQ" data-help-f="search" placeholder="${esc(t("pv.search"))}" value="${esc(st.q)}" autocomplete="off">
            ${st.items ? `<span class="count">${esc(t("common.records", { n: fmtInt(st.items.length) }))}</span>` : ""}</div>
          ${results}</div>
        ${leftHtml(st.left)}${st.file ? this.fileCard() : ""}
        <div class="card"><div class="card-head"><h2>${esc(t("pv.retention"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pv.retention.help", { m: due.months, d: due.before }))}</p>
          ${due.items.length ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("pv.name"))}</th><th>${esc(t("pv.kind"))}</th>
            <th>${esc(t("pv.where"))}</th><th>${esc(t("pv.lastActivity"))}</th></tr></thead><tbody>${dueRows}</tbody></table></div>
            <button type="button" class="btn danger" id="pvApply" data-help-f="apply" ${busy ? "disabled" : ""} style="margin-top:12px">${esc(t("pv.applyAll", { n: due.items.length }))}</button>`
            : `<div class="empty">${esc(t("pv.noneDue"))}</div>`}</div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("pv.policy"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pv.policy.help"))}</p>
          <form id="pvPolicy"><div class="form-grid">${policyFields}</div>
          <button type="submit" class="btn primary" style="margin-top:12px">${esc(t("common.save"))}</button></form></div></div>`;
      decorateScreen(SCREEN);
      this.bind();
    },
    fileCard() {
      const f = st.file;
      const p = st.items[st.open];
      const identity = Object.entries(f.identity).sort(byOrder).map(([k, v]) => `<tr><th>${esc(fieldLabel(k))}</th><td>${esc(k === "created" || k === "lastLogin" ? (v ? fmtDateTime(v) : "—") : k === "lang" ? show(v).toUpperCase()
        : k === "consent" ? tOr("crm.consent." + v, show(v)) : show(v))}</td></tr>`).join("");
      const docs = f.documents.map((d) => `<tr><td>${esc(docLabel(d))}</td><td class="num">${fmtInt(d.count)}</td><td class="wrap">${esc(d.records.join(", "))}${d.count > d.records.length && d.records.length ? " …" : ""}</td></tr>`).join("");
      const events = f.recentEvents.map((e) => `<tr><td class="nowrap">${esc(fmtDateTime(e.at))}</td><td>${esc(e.username || "—")}</td>
        <td>${esc(tOr("au.ev." + e.event, tOr("rl.act." + e.event, e.event)))}</td><td class="wrap">${esc(e.record)}</td><td class="muted">${esc(e.ip)}</td></tr>`).join("");
      const exp = (fmt) => `api/privacy/${enc(f.kind)}/${enc(f.ref)}/export?format=${fmt}&lang=${lang}`;
      const refusal = f.refusal ? `<div class="alert warn">${esc(t("pv.refusal." + f.refusal))}</div>` : "";
      return `<div class="card" id="pvFile"><div class="card-head"><h2>${esc(t("pv.fileOf", { n: p.name || f.ref }))}</h2>${kindBadge(f.kind)}</div><div class="card-body">
        <div class="pv-actions">
          <a class="btn primary" href="${exp("xlsx")}" download data-help-f="export">${icon("download", 16)} ${esc(t("pv.exportXlsx"))}</a>
          <a class="btn" href="${exp("json")}" download data-help-f="exportJson">${icon("download", 16)} ${esc(t("pv.exportJson"))}</a>
          <button type="button" class="btn danger" id="pvAnon" data-help-f="anonymize" ${f.canAnonymize && !busy ? "" : "disabled"}>${esc(t("pv.anonymize"))}</button>
        </div>${refusal}
        <div class="pv-grid">
          <div><h3>${esc(t("pv.kept"))}</h3><div class="table-wrap"><table class="grid kv">${identity}</table></div></div>
          <div><h3>${esc(t(f.kind === LEAD ? "pv.documents.lead" : "pv.documents"))}</h3>${docs ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("pv.docWhere"))}</th><th class="num">${esc(t("pv.count"))}</th><th>${esc(t("pv.records"))}</th></tr></thead><tbody>${docs}</tbody></table></div>`
            : `<p class="help">${esc(t(f.kind === "user" || f.kind === "former" ? "pv.noDocuments" : f.kind === LEAD ? "pv.leadDocs" : "pv.contactDocs"))}</p>`}</div>
        </div>
        <h3>${esc(t("pv.events", { n: fmtInt(f.events) }))}</h3>
        ${events ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("au.when"))}</th><th>${esc(t("au.user"))}</th><th>${esc(t("au.event"))}</th>
          <th>${esc(t("au.record"))}</th><th>IP</th></tr></thead><tbody>${events}</tbody></table></div>
          ${f.events > f.recentEvents.length ? `<p class="help">${esc(t("pv.moreEvents"))}</p>` : ""}` : `<p class="help">${esc(t("pv.noEvents"))}</p>`}
      </div></div>`;
    },
    bind() {
      $("#pvQ").addEventListener("input", (e) => {
        debounce(async () => {
          const n = ++searchSeq;
          const typed = e.target.value.trim();
          let found = null;
          try { found = await search(typed); } catch (err) {
            if (n === searchSeq && live()) toast(errorText(err), "error");
            return;
          }
          if (n !== searchSeq || !live()) return; // a newer search is on its way, or the user left the screen
          st.q = typed;
          st.open = null; st.file = null;
          ({ items: st.items, more: st.more } = found);
          this.render();
          const q = $("#pvQ"); q.focus(); q.setSelectionRange(q.value.length, q.value.length);
        }, 300);
      });
      $$("[data-open]").forEach((b) => b.addEventListener("click", async () => {
        const i = Number(b.dataset.open);
        const p = st.items[i];
        try {
          const file = await api(`privacy/${enc(p.kind)}/${enc(p.ref)}`);
          if (!live()) return;
          st.file = file; st.left = [];
          st.open = i;
          this.render();
          $("#pvFile").scrollIntoView({ behavior: "smooth", block: "start" });
        } catch (err) { if (live()) toast(errorText(err), "error"); }
      }));
      const anon = $("#pvAnon");
      if (anon) anon.addEventListener("click", async () => {
        const p = st.items[st.open];
        if (busy || !(await confirmDialog({ title: t("pv.anonymize"), text: anonymizeText(p), ok: t("pv.anonymize"), danger: true }))) return;
        if (busy || !live()) return;
        busy = true; this.render();
        try {
          const r = await api(`privacy/${enc(p.kind)}/${enc(p.ref)}/anonymize`, { method: "POST", body: {} });
          toast(t("pv.anonymized.done", { n: fmtInt(r.changed) }), "success");
          st.file = null; st.open = null; st.left = r.left || [];
          ({ items: st.items, more: st.more } = await search(st.q));
          await loadDue();
        } catch (err) { toast(errorText(err), "error"); }
        busy = false; this.render();
      });
      const apply = $("#pvApply");
      if (apply) apply.addEventListener("click", async () => {
        const label = t("pv.applyAll", { n: due.items.length });
        if (busy || !(await confirmDialog({ title: label, text: t("pv.apply.confirm", { n: due.items.length }), ok: label, danger: true }))) return;
        if (busy || !live()) return;
        busy = true; this.render();
        try {
          const r = await api("privacy/retention/apply", { method: "POST", body: {} });
          toast(t("pv.apply.done", { n: r.anonymized }), "success");
          st.file = null; st.open = null; st.items = null; st.q = ""; st.left = r.left || [];
          await loadDue();
        } catch (err) { toast(errorText(err), "error"); }
        busy = false; this.render();
      });
      $("#pvPolicy").addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = {};
        $$("[data-pv]").forEach((el) => { body[el.dataset.pv] = el.value; });
        try {
          policy = await api("privacy/policy", { method: "PUT", body });
          await loadDue();
          toast(t("pv.policy.saved"), "success");
          this.render();
        } catch (err) {
          toast(errorText(err), "error");
          const el = err.field && $("#pv_" + err.field);
          if (el) el.focus();
        }
      });
    },
  };
}
