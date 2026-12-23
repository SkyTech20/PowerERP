/* PowerERP: Platform > Legal policies (decision 0038 §4b): the terms of service and the privacy policy, by version.
   A version is a French and an English text (both needed to publish; the editor opens on French, Bill 96). A draft
   is edited; a published version never is (a change is a new version, effective after the notice delay). The
   preview goes through the server's sanitizer and is drawn in a sandboxed iframe; the placeholders in brackets
   ([LEGAL NAME], [ADDRESS]...) are listed, and a panel fills one of them in French and English at once. Publishing
   with placeholders left needs a confirmation (409 placeholders_left). */
import { $, $$, api, enc, esc, fmtDateTime, t, toast } from "../core.js";
import { confirmDialog } from "../dialog.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { LOCALES, POLICIES, fillPlaceholder, legalFrame, placeholdersOf } from "../legal.js";
import { navGuard, onLeave } from "../state.js";
import { pageHead } from "../views.js";
import { fmtDay } from "./plan.js";
import { errorText, rowsOf, signupTodoHtml } from "./platform-common.js";

const SCREEN = "platform.policies"; // its help page: help/<lang>/platform.policies.md
const LIST = "#/platform/policies";
const versionRoute = (policy, version) => `${LIST}/${enc(policy)}/${enc(version)}`;

// The placeholders left in each language and all of them once (French first)
export function placeholderReport(texts) {
  const fr = placeholdersOf(texts.fr), en = placeholdersOf(texts.en);
  return { fr, en, all: [...fr, ...en.filter((p) => !fr.includes(p))] };
}
// Both texts with one placeholder filled: each language gets its own value (an empty value leaves that language
// as it is); the values are HTML text, so they are escaped
export function fillBoth(texts, placeholder, values) {
  const out = { ...texts };
  LOCALES.forEach((l) => { if (values[l]) out[l] = fillPlaceholder(texts[l], placeholder, esc(values[l])); });
  return out;
}

export function policiesListView() {
  const live = navGuard();
  let list = [];
  return {
    async load() { list = rowsOf(await api("platform/policies")); },
    render() {
      if (!live()) return;
      const byPolicy = Object.fromEntries(list.map((p) => [p.policy, p]));
      const cards = POLICIES.map((policy) => {
        const p = byPolicy[policy] || { policy, current: null, scheduled: null, draft: null, history: [] };
        const line = (key, v, extra) => `<div><dt>${esc(t(key))}</dt><dd>${v ? `<a href="${versionRoute(policy, v.version)}">${esc(t("legal.version", { v: v.version }))}</a>${extra ? ` <span class="muted">${esc(extra)}</span>` : ""}` : `<span class="muted">${esc(t("pf.pol.none"))}</span>`}</dd></div>`;
        const history = (p.history || []).slice().sort((a, b) => Number(b.version) - Number(a.version)).map((h) => `<tr>
          <td><a href="${versionRoute(policy, h.version)}">${esc(t("legal.version", { v: h.version }))}</a></td>
          <td>${esc(fmtDateTime(h.publishedAt))}</td><td>${esc(h.effectiveAt ? fmtDay(h.effectiveAt) : "")}</td><td>${esc(h.publishedBy || "")}</td></tr>`).join("");
        const action = p.draft
          ? `<a class="btn primary pf-push" href="${versionRoute(policy, p.draft.version)}">${icon("pen", 16)} ${esc(t("pf.pol.editDraft"))}</a>`
          : `<a class="btn primary pf-push" href="${LIST}/${enc(policy)}/new">${icon("plus", 16)} ${esc(t("pf.pol.newVersion"))}</a>`;
        return `<div class="card"><div class="card-head"><h2>${esc(t("legal." + policy))}</h2>${action}</div><div class="card-body">
          <dl class="pf-facts">
            ${line("pf.pol.current", p.current, p.current && p.current.effectiveAt ? t("legal.effective", { d: fmtDay(p.current.effectiveAt) }) : "")}
            ${line("pf.pol.scheduled", p.scheduled, p.scheduled && p.scheduled.effectiveAt ? t("legal.effective", { d: fmtDay(p.scheduled.effectiveAt) }) : "")}
            ${line("pf.pol.draft", p.draft)}
          </dl>
          ${!p.current && !p.scheduled ? `<div class="alert warn">${esc(t("pf.pol.notPublished"))}</div>` : ""}
          ${history ? `<h3>${esc(t("pf.pol.history"))}</h3><div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("pf.pol.version"))}</th><th>${esc(t("pf.pol.publishedAt"))}</th><th>${esc(t("pf.pol.effectiveAt"))}</th><th>${esc(t("pf.pol.publishedBy"))}</th></tr></thead><tbody>${history}</tbody></table></div>` : ""}
        </div></div>`;
      }).join("");
      $("#view").innerHTML = pageHead(t("pf.pol.title"), t("pf.pol.subtitle"), helpButtonOf(SCREEN)) + signupTodoHtml(list, false) + cards;
      decorateScreen(SCREEN);
    },
  };
}

// version: a number, or "new" (a new draft, started from the latest text of the policy)
export function policyEditorView(policy, version) {
  const live = navGuard();
  const isNew = version === "new";
  let v = { policy, version: isNew ? null : version, status: "draft", effectiveAt: null };
  let texts = { fr: "", en: "" };
  let tab = "fr"; // French first
  let dirty = false;
  let busy = false;
  let preview = null; // { locale, html, placeholders }
  let fillPick = "";
  let effectiveAt = "";
  // a draft left unsaved: the browser asks before closing the tab
  const onUnload = (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
  window.addEventListener("beforeunload", onUnload);
  onLeave(() => window.removeEventListener("beforeunload", onUnload));
  const editable = () => v.status === "draft";
  const keepTyped = () => { const el = $("#ppText"); if (el && editable()) { if (el.value !== texts[tab]) dirty = true; texts[tab] = el.value; } };
  const self = {
    async load() {
      if (isNew) {
        // the latest text of the policy (the draft, the scheduled or the current one) as the start of the new one
        const all = rowsOf(await api("platform/policies"));
        const p = all.find((x) => x.policy === policy) || {};
        const from = p.draft || p.scheduled || p.current;
        if (from) {
          const r = await api(`platform/policies/${enc(policy)}/versions/${enc(from.version)}`).catch(() => null);
          if (r) texts = { fr: r.contentFr || "", en: r.contentEn || "" };
        }
        return;
      }
      const r = await api(`platform/policies/${enc(policy)}/versions/${enc(version)}`);
      v = { ...v, ...r };
      texts = { fr: r.contentFr || "", en: r.contentEn || "" };
    },
    async save() {
      keepTyped();
      const body = { contentFr: texts.fr, contentEn: texts.en };
      if (isNew && v.version == null) {
        const r = await api(`platform/policies/${enc(policy)}/versions`, { method: "POST", body });
        v = { ...v, ...r };
        dirty = false;
        history.replaceState(null, "", versionRoute(policy, v.version)); // the draft has its own address now
        return;
      }
      const r = await api(`platform/policies/${enc(policy)}/versions/${enc(v.version)}`, { method: "PUT", body });
      if (r) v = { ...v, ...r };
      dirty = false;
    },
    render() {
      if (!live()) return;
      const ro = !editable();
      const report = placeholderReport(texts);
      if (!report.all.includes(fillPick)) fillPick = report.all[0] || "";
      const tabs = LOCALES.map((l) => `<a href="#" role="tab" id="ppTab_${l}" data-loc="${l}" aria-selected="${l === tab}" aria-controls="ppText" class="${l === tab ? "active" : ""}">${esc(t("pf.pol.locale." + l))}${texts[l].trim() ? "" : ` <span class="badge no">${esc(t("pf.pol.empty"))}</span>`}</a>`).join("");
      const warn = report.all.length ? `<div class="alert warn" role="status"><b>${esc(t("pf.pol.placeholders"))}</b>
        <ul>${LOCALES.map((l) => (report[l].length ? `<li>${esc(t("pf.pol.locale." + l))}: ${esc(report[l].join(", "))}</li>` : "")).join("")}</ul></div>` : "";
      const fill = !ro && report.all.length ? `<div class="card"><div class="card-head"><h2>${esc(t("pf.pol.fill"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.pol.fillHelp"))}</p>
          <div class="form-grid">
            <div class="field span-4"><label for="ppFillPick">${esc(t("pf.pol.fillWhich"))}</label><select id="ppFillPick">${report.all.map((p) => `<option ${p === fillPick ? "selected" : ""}>${esc(p)}</option>`).join("")}</select></div>
            <div class="field span-2"><label for="ppFill_fr">${esc(t("pf.pol.fillValue", { l: t("pf.pol.locale.fr") }))}</label><input type="text" id="ppFill_fr" autocomplete="off" ${report.fr.includes(fillPick) ? "" : "disabled"}></div>
            <div class="field span-2"><label for="ppFill_en">${esc(t("pf.pol.fillValue", { l: t("pf.pol.locale.en") }))}</label><input type="text" id="ppFill_en" autocomplete="off" ${report.en.includes(fillPick) ? "" : "disabled"}></div>
          </div><button type="button" class="btn" id="ppFillBtn">${esc(t("pf.pol.fillBtn"))}</button></div></div>` : "";
      const status = ro ? `<span class="badge yes">${esc(t("pf.pol.published"))}</span>${v.effectiveAt ? ` <span class="muted">${esc(t("legal.effective", { d: fmtDay(v.effectiveAt) }))}</span>` : ""}`
        : `<span class="badge warn">${esc(t("pf.pol.draftBadge"))}</span>${dirty ? ` <span class="muted">${esc(t("pf.pol.unsaved"))}</span>` : ""}`;
      const title = `${t("legal." + policy)} · ${v.version == null ? t("pf.pol.newVersion") : t("legal.version", { v: v.version })}`;
      const pv = preview ? `<div class="card"><div class="card-head"><h2>${esc(t("pf.pol.previewOf", { l: t("pf.pol.locale." + preview.locale) }))}</h2></div>
          ${(preview.placeholders || []).length ? `<div class="card-body"><div class="alert warn">${esc(t("pf.pol.previewPlaceholders", { list: preview.placeholders.join(", ") }))}</div></div>` : ""}
          ${legalFrame(preview.html, t("pf.pol.previewOf", { l: t("pf.pol.locale." + preview.locale) }), "legal-frame pf-preview")}</div>` : "";
      $("#view").innerHTML = pageHead(title, t("pf.pol.editorSub"), helpButtonOf(SCREEN), `<a href="${LIST}">${esc(t("menu.platform.policies"))}</a>`) + `
        <div class="card"><div class="card-body pf-status">${status}</div>
          <div class="tabs pf-tabs" role="tablist" aria-label="${esc(t("pf.pol.language"))}">${tabs}</div>
          <div class="card-body">
            <label for="ppText" class="sr-only">${esc(t("pf.pol.textOf", { l: t("pf.pol.locale." + tab) }))}</label>
            <textarea id="ppText" class="pf-editor" role="tabpanel" aria-labelledby="ppTab_${tab}" spellcheck="true" lang="${tab}" ${ro ? "readonly" : ""}>${esc(texts[tab])}</textarea>
            <p class="help">${esc(t("pf.pol.editorHelp"))}</p></div></div>
        ${warn}${fill}
        <div class="card"><div class="card-head"><h2>${esc(ro ? t("pf.pol.preview") : t("pf.pol.publish"))}</h2></div><div class="card-body">
          ${ro ? "" : `<p class="help">${esc(t("pf.pol.publishHelp"))}</p>`}
          <div class="form-grid"><div class="field"><label for="ppEffective">${esc(t("pf.pol.effectiveAt"))}</label><input type="date" id="ppEffective" value="${esc(effectiveAt)}" ${ro ? "disabled" : ""}></div></div></div>
          <div class="form-bar">${ro || v.version == null ? "" : `<button type="button" class="btn danger" id="ppDelete">${icon("trash", 16)} ${esc(t("pf.pol.deleteDraft"))}</button>`}
            <span class="form-bar-gap"></span>
            <button type="button" class="btn" id="ppPreview">${esc(t(ro ? "pf.pol.preview" : "pf.pol.savePreview"))}</button>
            ${ro ? "" : `<button type="button" class="btn" id="ppSave">${icon("check", 16)} ${esc(t("pf.pol.saveDraft"))}</button>
            <button type="button" class="btn primary" id="ppPublish">${esc(t("pf.pol.publishBtn"))}</button>`}</div></div>
        ${pv}`;
      decorateScreen(SCREEN);
      const text = $("#ppText");
      text.addEventListener("input", () => { if (!dirty) { dirty = true; const st = $(".pf-status"); if (st) st.insertAdjacentHTML("beforeend", ` <span class="muted">${esc(t("pf.pol.unsaved"))}</span>`); } });
      $$("[data-loc]").forEach((a) => a.addEventListener("click", (e) => {
        e.preventDefault();
        keepTyped();
        tab = a.dataset.loc;
        self.render();
        if ($("#ppText")) $("#ppText").focus();
      }));
      $("#ppEffective").addEventListener("change", (e) => { effectiveAt = e.target.value; });
      const pick = $("#ppFillPick");
      if (pick) pick.addEventListener("change", (e) => { keepTyped(); fillPick = e.target.value; self.render(); });
      const fillBtn = $("#ppFillBtn");
      if (fillBtn) fillBtn.addEventListener("click", () => {
        keepTyped();
        const values = { fr: ($("#ppFill_fr") || {}).value || "", en: ($("#ppFill_en") || {}).value || "" };
        if (!values.fr.trim() && !values.en.trim()) { toast(t("err.form"), "error"); return; }
        texts = fillBoth(texts, fillPick, { fr: values.fr.trim(), en: values.en.trim() });
        dirty = true;
        toast(t("pf.pol.filled", { p: fillPick }), "success");
        self.render();
      });
      const guard = async (fn) => {
        if (busy) return;
        busy = true;
        $$(".form-bar .btn").forEach((b) => { b.disabled = true; });
        try { await fn(); } catch (err) {
          toast(errorText(err), "error", 9000);
          if (err.field === "contentFr" || err.field === "contentEn") { tab = err.field === "contentFr" ? "fr" : "en"; }
          if (err.field === "effectiveAt" && $("#ppEffective")) $("#ppEffective").focus();
        }
        busy = false;
        if (live()) self.render();
      };
      const saveBtn = $("#ppSave");
      if (saveBtn) saveBtn.addEventListener("click", () => guard(async () => { await self.save(); toast(t("pf.saved"), "success"); }));
      $("#ppPreview").addEventListener("click", () => guard(async () => {
        if (editable() && (dirty || v.version == null)) await self.save();
        const body = { locale: tab };
        if (effectiveAt) body.effectiveAt = effectiveAt;
        const r = await api(`platform/policies/${enc(policy)}/versions/${enc(v.version)}/preview`, { method: "POST", body });
        preview = { locale: tab, html: (r && r.html) || "", placeholders: (r && r.placeholders) || [] };
      }));
      const publish = $("#ppPublish");
      if (publish) publish.addEventListener("click", () => guard(async () => {
        keepTyped();
        if (!texts.fr.trim() || !texts.en.trim()) { tab = texts.fr.trim() ? "en" : "fr"; toast(t("pf.pol.bothNeeded"), "error", 7000); return; }
        if (!(await confirmDialog({ title: t("pf.pol.publishBtn"), text: t("pf.pol.publishSure", { d: effectiveAt || t("pf.pol.afterNotice") }), ok: t("pf.pol.publishBtn") }))) return;
        if (dirty || v.version == null) await self.save();
        const body = effectiveAt ? { effectiveAt } : {};
        const url = `platform/policies/${enc(policy)}/versions/${enc(v.version)}/publish`;
        let r;
        try { r = await api(url, { method: "POST", body }); } catch (err) {
          if (err.code !== "placeholders_left") throw err;
          if (!(await confirmDialog({ title: t("pf.pol.publishBtn"), text: t("pf.pol.confirmPlaceholders", { list: err.detail || "" }), ok: t("pf.pol.publishBtn") }))) return;
          r = await api(url, { method: "POST", body: { ...body, confirmPlaceholders: true } });
        }
        if (r) v = { ...v, ...r, status: "published" };
        toast(t("pf.pol.publishedOk"), "success", 7000);
      }));
      const del = $("#ppDelete");
      if (del) del.addEventListener("click", () => guard(async () => {
        if (!(await confirmDialog({ title: t("pf.pol.deleteDraft"), text: t("pf.pol.deleteSure"), ok: t("pf.pol.deleteDraft"), danger: true }))) return;
        await api(`platform/policies/${enc(policy)}/versions/${enc(v.version)}`, { method: "DELETE" });
        dirty = false;
        toast(t("pf.deleted"), "success");
        location.hash = LIST;
      }));
    },
  };
  return self;
}
