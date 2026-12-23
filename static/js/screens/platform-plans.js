/* PowerERP: Platform > Plans (decision 0038 §5 and §7): the plans sold on the online service, the modules each one
   opens, its limits and its prices. A price whose amount or period changes becomes a new price on the server (the
   accounts already subscribed keep what they bought); a price is never deleted, only deactivated. */
import { $, $$, api, decimalText, enc, esc, lang, money, roundText, t, toast } from "../core.js";
import { confirmDialog } from "../dialog.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { navGuard } from "../state.js";
import { pageHead } from "../views.js";
import { LIMITS, MODULES, intervalText, moduleName } from "./plan.js";
import { errorText, localName, rowsOf } from "./platform-common.js";

const SCREEN = "platform.plans"; // its help page: help/<lang>/platform.plans.md
export const UNITS = ["day", "week", "month", "year"];
const LIST = "#/platform/plans";

export const emptyPrice = (sort = 1) => ({ id: null, labelFr: "", labelEn: "", interval: { unit: "month", count: 1 }, amount: "", currency: "CAD", active: true, sort, stripePriceId: "" });
export const emptyPlan = () => ({ id: null, code: "", nameFr: "", nameEn: "", descFr: "", descEn: "", public: true, active: true, sort: 0, modules: [], limits: {}, prices: [emptyPrice()] });

// A limit as typed: empty = not set by the plan (the catalog default), else an integer (-1 = unlimited); a text
// that is not an integer is sent as it is (the server answers invalid_value/limits)
const limitValue = (v) => { const s = String(v == null ? "" : v).trim(); return /^-?\d+$/.test(s) ? Number(s) : s; };
// The body of POST / PUT /api/platform/plans from the form: codes in capitals, money as a text with 2 decimals,
// a price keeps its id (a new one has none)
export function planBody(p) {
  const limits = {};
  Object.entries(p.limits || {}).forEach(([k, v]) => { if (String(v == null ? "" : v).trim() !== "") limits[k] = limitValue(v); });
  return {
    code: String(p.code || "").trim().toUpperCase(),
    nameFr: String(p.nameFr || "").trim(), nameEn: String(p.nameEn || "").trim(),
    descFr: String(p.descFr || "").trim(), descEn: String(p.descEn || "").trim(),
    public: !!p.public, active: !!p.active, sort: Number(p.sort) || 0,
    modules: [...(p.modules || [])],
    limits,
    prices: (p.prices || []).map((x, i) => ({
      ...(x.id != null ? { id: x.id } : {}),
      labelFr: String(x.labelFr || "").trim(), labelEn: String(x.labelEn || "").trim(),
      interval: { unit: (x.interval && x.interval.unit) || "month", count: Number(x.interval && x.interval.count) || 0 },
      amount: String(x.amount == null ? "" : x.amount).trim() === "" ? "" : roundText(decimalText(x.amount), 2),
      currency: x.currency || "CAD", active: !!x.active, sort: x.sort === "" || x.sort == null ? i + 1 : Number(x.sort) || 0,
      stripePriceId: x.stripePriceId || "",
    })),
  };
}

function listHtml(plans) {
  const rows = plans.map((p) => {
    const prices = (p.prices || []).filter((x) => x.active);
    const first = prices[0];
    return `<tr data-open="${esc(p.id)}" tabindex="0" class="clickable">
      <td data-label="${esc(t("pf.code"))}"><b>${esc(p.code)}</b></td>
      <td data-label="${esc(t("pf.name"))}">${esc(localName(p.nameFr, p.nameEn, lang))}</td>
      <td data-label="${esc(t("plan.modules"))}" class="wrap">${esc((p.modules || []).map(moduleName).join(", "))}</td>
      <td data-label="${esc(t("pf.prices"))}">${first ? esc(`${money(first.amount, first.currency)} ${intervalText(first.interval)}`) + (prices.length > 1 ? ` <span class="muted">+${prices.length - 1}</span>` : "") : `<span class="badge no">${esc(t("pf.noPrice"))}</span>`}</td>
      <td data-label="${esc(t("pf.public"))}"><span class="badge ${p.public ? "yes" : "off"}">${esc(t(p.public ? "common.yes" : "common.no"))}</span></td>
      <td data-label="${esc(t("pf.active"))}"><span class="badge ${p.active ? "yes" : "off"}">${esc(t(p.active ? "common.yes" : "common.no"))}</span></td></tr>`;
  }).join("");
  const head = ["pf.code", "pf.name", "plan.modules", "pf.prices", "pf.public", "pf.active"].map((k) => `<th>${esc(t(k))}</th>`).join("");
  return `<div class="card">${plans.length ? `<div class="table-wrap"><table class="grid list-grid"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`
    : `<div class="empty">${esc(t("pf.plans.none"))}</div>`}</div>`;
}

export function plansListView() {
  const live = navGuard();
  let plans = [];
  return {
    async load() { plans = rowsOf(await api("platform/plans")).slice().sort((a, b) => (Number(a.sort) || 0) - (Number(b.sort) || 0) || String(a.code).localeCompare(String(b.code))); },
    render() {
      if (!live()) return;
      $("#view").innerHTML = pageHead(t("pf.plans.title"), t("pf.plans.subtitle"), helpButtonOf(SCREEN) + `<a class="btn primary" href="${LIST}/new">${icon("plus", 16)} ${esc(t("pf.plans.new"))}</a>`) + listHtml(plans);
      decorateScreen(SCREEN);
      $$("[data-open]").forEach((tr) => {
        const go = () => { location.hash = `${LIST}/${enc(tr.dataset.open)}`; };
        tr.addEventListener("click", go);
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      });
    },
  };
}

const check = (id, label, on, attrs = "") => `<label class="check"><input type="checkbox" id="${id}" ${on ? "checked" : ""} ${attrs}> ${esc(label)}</label>`;
const field = (id, label, value, span = 2, attrs = "") => `<div class="field span-${span}"><label for="${id}">${esc(label)}</label><input type="text" id="${id}" value="${esc(value == null ? "" : value)}" autocomplete="off" ${attrs}></div>`;
const area = (id, label, value) => `<div class="field span-2"><label for="${id}">${esc(label)}</label><textarea id="${id}" rows="3">${esc(value || "")}</textarea></div>`;

function priceRows(prices) {
  return prices.map((x, i) => {
    const unit = (x.interval && x.interval.unit) || "month";
    const units = UNITS.map((u) => `<option value="${u}" ${u === unit ? "selected" : ""}>${esc(t("pf.unit." + u))}</option>`).join("");
    const n = i + 1;
    return `<tr data-price="${i}" class="${x.active ? "" : "pf-inactive"}">
      <td data-label="${esc(t("pf.labelFr"))}"><input type="text" data-k="labelFr" value="${esc(x.labelFr)}" aria-label="${esc(t("pf.labelFr"))} ${n}"></td>
      <td data-label="${esc(t("pf.labelEn"))}"><input type="text" data-k="labelEn" value="${esc(x.labelEn)}" aria-label="${esc(t("pf.labelEn"))} ${n}"></td>
      <td data-label="${esc(t("pf.every"))}" class="nowrap"><input type="text" inputmode="numeric" class="pf-count" data-k="count" value="${esc(x.interval ? x.interval.count : 1)}" aria-label="${esc(t("pf.count"))} ${n}">
        <select data-k="unit" aria-label="${esc(t("pf.unit"))} ${n}">${units}</select></td>
      <td data-label="${esc(t("pf.amount"))}"><input type="text" inputmode="decimal" class="num" data-k="amount" value="${esc(x.amount)}" aria-label="${esc(t("pf.amount"))} ${n}"></td>
      <td data-label="${esc(t("pf.sort"))}"><input type="text" inputmode="numeric" class="pf-count" data-k="sort" value="${esc(x.sort)}" aria-label="${esc(t("pf.sort"))} ${n}"></td>
      <td data-label="${esc(t("pf.active"))}"><input type="checkbox" data-k="active" ${x.active ? "checked" : ""} aria-label="${esc(t("pf.active"))} ${n}"></td>
      <td>${x.id == null ? `<button type="button" class="btn small" data-remove="${i}" aria-label="${esc(t("pf.priceRemove"))} ${n}">${icon("trash", 14)}</button>` : `<span class="muted" title="${esc(t("pf.priceKept"))}">#${esc(x.id)}</span>`}</td></tr>`;
  }).join("");
}

export function planFormView(id) {
  const live = navGuard();
  const isNew = !id || id === "new";
  let p = emptyPlan();
  let mods = MODULES.map((key) => ({ key, requires: key === "master" ? [] : ["master"] }));
  let limits = LIMITS.map((key) => ({ key, default: null }));
  let busy = false;
  const self = {
    async load() {
      const [plan, m, l] = await Promise.all([
        isNew ? null : api(`platform/plans/${enc(id)}`),
        api("platform/modules").catch(() => null),
        api("platform/limits").catch(() => null),
      ]);
      if (plan) p = { ...emptyPlan(), ...plan, prices: (plan.prices || []).map((x) => ({ ...emptyPrice(), ...x })) };
      if (Array.isArray(m) && m.length) mods = m;
      if (Array.isArray(l) && l.length) limits = l;
    },
    // What the form holds now, into p
    read() {
      const v = (s) => { const el = $(s); return el ? el.value : ""; };
      Object.assign(p, { code: v("#pf_code"), nameFr: v("#pf_nameFr"), nameEn: v("#pf_nameEn"), descFr: v("#pf_descFr"), descEn: v("#pf_descEn"), sort: v("#pf_sort") });
      p.public = !!($("#pf_public") && $("#pf_public").checked);
      p.active = !!($("#pf_active") && $("#pf_active").checked);
      p.modules = $$("[data-mod]").filter((c) => c.checked).map((c) => c.dataset.mod);
      p.limits = {};
      $$("[data-limit]").forEach((el) => { if (el.value.trim() !== "") p.limits[el.dataset.limit] = el.value.trim(); });
      $$("[data-price]").forEach((tr) => {
        const x = p.prices[Number(tr.dataset.price)];
        const get = (k) => tr.querySelector(`[data-k="${k}"]`);
        x.labelFr = get("labelFr").value; x.labelEn = get("labelEn").value; x.amount = get("amount").value; x.sort = get("sort").value;
        x.interval = { unit: get("unit").value, count: get("count").value };
        x.active = get("active").checked;
      });
    },
    render() {
      if (!live()) return;
      const modName = (m) => localName(m.nameFr, m.nameEn, lang) || moduleName(m.key);
      const modChecks = mods.map((m) => {
        const req = (m.requires || []).filter((r) => r !== m.key);
        return `<label class="pf-mod"><input type="checkbox" data-mod="${esc(m.key)}" ${p.modules.includes(m.key) ? "checked" : ""}>
          <span>${esc(moduleName(m.key) !== m.key ? moduleName(m.key) : modName(m))}${req.length ? ` <span class="muted">· ${esc(t("pf.requires", { m: req.map(moduleName).join(", ") }))}</span>` : ""}</span></label>`;
      }).join("");
      const limitInputs = limits.map((l) => {
        const def = l.default == null ? "" : Number(l.default) < 0 ? t("plan.unlimited") : String(l.default);
        return `<div class="field"><label for="pfl_${esc(l.key)}">${esc(t("plan.limit." + l.key) !== "plan.limit." + l.key ? t("plan.limit." + l.key) : l.key)}</label>
          <input type="text" inputmode="numeric" id="pfl_${esc(l.key)}" data-limit="${esc(l.key)}" value="${esc(p.limits && p.limits[l.key] != null ? p.limits[l.key] : "")}" placeholder="${esc(def ? t("pf.limitDefault", { n: def }) : "")}"></div>`;
      }).join("");
      const priceHead = ["pf.labelFr", "pf.labelEn", "pf.every", "pf.amount", "pf.sort", "pf.active", ""].map((k) => `<th>${k ? esc(t(k)) : ""}</th>`).join("");
      const title = isNew ? t("pf.plans.new") : `${t("pf.plans.plan")} ${p.code}`;
      $("#view").innerHTML = pageHead(title, t("pf.plans.subtitle"), helpButtonOf(SCREEN), `<a href="${LIST}">${esc(t("menu.platform.plans"))}</a>`) + `
        <form id="pfForm" novalidate>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.plans.general"))}</h2></div><div class="card-body"><div class="form-grid">
          ${field("pf_code", t("pf.code"), p.code, 2, 'maxlength="30" autocapitalize="characters"')}
          ${field("pf_sort", t("pf.sort"), p.sort, 2, 'inputmode="numeric"')}
          ${field("pf_nameFr", t("pf.nameFr"), p.nameFr)}${field("pf_nameEn", t("pf.nameEn"), p.nameEn)}
          ${area("pf_descFr", t("pf.descFr"), p.descFr)}${area("pf_descEn", t("pf.descEn"), p.descEn)}
          <div class="field span-2">${check("pf_public", t("pf.publicLong"), p.public)}</div>
          <div class="field span-2">${check("pf_active", t("pf.activeLong"), p.active)}</div>
        </div></div></div>
        <div class="card"><div class="card-head"><h2 id="pfModsTitle">${esc(t("plan.modules"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.modulesHelp"))}</p>
          <fieldset class="pf-mods" aria-labelledby="pfModsTitle">${modChecks}</fieldset></div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("plan.limits"))}</h2></div><div class="card-body">
          <p class="help">${esc(t("pf.limitsHelp"))}</p><div class="form-grid">${limitInputs}</div></div></div>
        <div class="card"><div class="card-head"><h2>${esc(t("pf.prices"))}</h2>
          <button type="button" class="btn small pf-push" id="pfAddPrice">${icon("plus", 14)} ${esc(t("pf.priceAdd"))}</button></div>
          <div class="card-body"><p class="help">${esc(t("pf.pricesHelp"))}</p></div>
          <div class="table-wrap"><table class="grid pf-prices"><thead><tr>${priceHead}</tr></thead><tbody>${priceRows(p.prices)}</tbody></table></div></div>
        <div class="form-bar">${isNew ? "" : `<button type="button" class="btn danger" id="pfDelete">${icon("trash", 16)} ${esc(t("common.delete"))}</button>`}
          <span class="form-bar-gap"></span><a class="btn" href="${LIST}">${esc(t("common.cancel"))}</a>
          <button type="submit" class="btn primary" id="pfSave">${icon("check", 16)} ${esc(t("common.save"))}</button></div>
        </form>`;
      decorateScreen(SCREEN);
      $("#pfAddPrice").addEventListener("click", () => { self.read(); p.prices.push(emptyPrice(p.prices.length + 1)); self.render(); });
      $$("[data-remove]").forEach((b) => b.addEventListener("click", () => { self.read(); p.prices.splice(Number(b.dataset.remove), 1); self.render(); }));
      $("#pfForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        self.read();
        busy = true; $("#pfSave").disabled = true;
        try {
          const saved = await api(isNew ? "platform/plans" : `platform/plans/${enc(id)}`, { method: isNew ? "POST" : "PUT", body: planBody(p) });
          toast(t("pf.saved"), "success");
          busy = false;
          if (isNew && saved && saved.id != null) { location.hash = `${LIST}/${enc(saved.id)}`; return; }
          if (saved) p = { ...emptyPlan(), ...saved, prices: (saved.prices || []).map((x) => ({ ...emptyPrice(), ...x })) };
          self.render();
        } catch (err) {
          busy = false;
          if (!live()) return;
          $("#pfSave").disabled = false;
          toast(errorText(err), "error", 7000);
          const map = { code: "#pf_code", modules: "#pfModsTitle", limits: "[data-limit]" };
          const el = err.field && $(map[err.field] || "#pf_" + err.field);
          if (el && el.focus) el.focus();
        }
      });
      const del = $("#pfDelete");
      if (del) del.addEventListener("click", async () => {
        if (busy || !(await confirmDialog({ title: t("common.delete"), text: t("pf.plans.deleteSure", { code: p.code }), ok: t("common.delete"), danger: true }))) return;
        if (busy) return; // a second click while the dialog was open
        busy = true; del.disabled = true;
        try {
          await api(`platform/plans/${enc(id)}`, { method: "DELETE" });
          toast(t("pf.deleted"), "success");
          location.hash = LIST;
        } catch (err) {
          toast(err.code === "in_use" ? t("pf.plans.inUse") : errorText(err), "error", 8000);
        }
        busy = false;
        if (live() && $("#pfDelete")) $("#pfDelete").disabled = false;
      });
    },
  };
  return self;
}
