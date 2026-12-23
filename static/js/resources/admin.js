/* PowerERP: Administration of the account (decision 0038): companies, branches, and the companies / branches a
   sub-user works in (the users form). Loaded after resources/erp.js (main.js), whose users form it completes.
   Lists of companies and branches: screens/companies.js; forms: the generic form of these resources. */
import { $, $$, api, esc, t } from "../core.js";
import { RES } from "../registry.js";
import { allowedCompanies, currentCompany, hasContext, isSaas } from "../state.js";

// Canada only (decision 0038): the provinces and territories, and the time zones of the country
export const PROVINCES = ["QC", "ON", "NB", "NS", "PE", "NL", "MB", "SK", "AB", "BC", "YT", "NT", "NU"];
export const TIMEZONES = [
  "America/Toronto", "America/Halifax", "America/Moncton", "America/St_Johns", "America/Winnipeg", "America/Regina",
  "America/Edmonton", "America/Vancouver", "America/Whitehorse", "America/Yellowknife", "America/Iqaluit", "America/Blanc-Sablon",
];
const provinceOptions = PROVINCES.map((p) => [p, "prov." + p]);
const tzOptions = (blank) => [["", blank], ...TIMEZONES.map((z) => [z, z])];

// The formats of the legal numbers (the server checks them again: 422 invalid_value/<field>)
export const FORMATS = {
  bn: /^\d{9}$/, // business number
  gstNumber: /^\d{9}RT\d{4}$/, // GST / HST account: BN + RT + 4 digits
  qstNumber: /^\d{10}TQ\d{4}$/, // Quebec QST: 10 digits + TQ + 4 digits
  neq: /^\d{10}$/, // Quebec enterprise number
  docPrefix: /^[A-Z0-9]{0,6}$/,
};
// A number typed with spaces or dashes ("123 456 789 RT 0001") as the server reads it
export const compact = (v) => String(v == null ? "" : v).replace(/[\s-]/g, "").toUpperCase();
// The fields whose format is wrong: { field: "invalid_value" } (empty ones are left to `required`)
export function badFormats(model) {
  const out = {};
  for (const [f, re] of Object.entries(FORMATS)) {
    const v = f === "docPrefix" ? String(model[f] == null ? "" : model[f]).trim() : compact(model[f]); // a prefix is taken as typed
    if (v && !re.test(v)) out[f] = "invalid_value";
  }
  return out;
}

const activeBadge = (v) => `<span class="badge ${v ? "yes" : "no"}">${esc(t(v ? "opt.active" : "opt.inactive"))}</span>`;
export const companyName = (id) => {
  const c = allowedCompanies().find((x) => String(x.id) === String(id));
  return c ? c.name || c.code : id == null ? "" : String(id);
};

// ------------------------------------------------------------------ Companies
RES.companies = {
  api: "companies", route: "/admin/companies", admin: true, title: "co.title", sub: "co.subtitle", one: "co.one", newTitle: "co.new",
  id: (r) => r.id, label: (r) => `${r.code} — ${r.name || ""}`, sort: "code", noDelete: true,
  columns: [
    { f: "code", l: "f.cCode" }, { f: "name", l: "co.name", wrap: true }, { f: "legalName", l: "co.legalName", wrap: true },
    { f: "neq", l: "co.neq" }, { f: "province", l: "co.province" }, { f: "active", l: "f.active", fmt: activeBadge },
  ],
  defaults: () => ({ province: "QC", currency: "CAD", timezone: "", active: true }),
  warnings: async (m) => Object.fromEntries(Object.entries(badFormats(m)).filter(([f]) => f !== "docPrefix").map(([f]) => [f, t("co.format." + f)])),
  sections: [
    { t: "co.identity", help: "co.identity.help", fields: [
      { f: "code", l: "f.cCode", req: true, key: true, autocomplete: "off" },
      { f: "name", l: "co.name", req: true, span: 2 },
      { f: "legalName", l: "co.legalName", span: 2 },
      { f: "active", l: "opt.active", type: "check" },
    ] },
    { t: "co.registration", help: "co.registration.help", fields: [
      { f: "bn", l: "co.bn", inputmode: "numeric", help: "co.bn.help" },
      { f: "gstNumber", l: "co.gstNumber", help: "co.gstNumber.help" },
      { f: "qstNumber", l: "co.qstNumber", help: "co.qstNumber.help" },
      { f: "neq", l: "co.neq", inputmode: "numeric", help: "co.neq.help" },
    ] },
    { t: "co.settings", fields: [
      { f: "province", l: "co.province", type: "select", options: provinceOptions },
      { f: "currency", l: "co.currency", type: "select", options: [["CAD", "CAD"]], raw: true },
      { f: "timezone", l: "co.timezone", type: "select", options: tzOptions("co.timezone.default"), help: "co.timezone.help" },
    ] },
  ],
};

// ------------------------------------------------------------------ Branches (établissements)
RES.branches = {
  api: "branches", route: "/admin/branches", admin: true, title: "br.title", sub: "br.subtitle", one: "br.one", newTitle: "br.new",
  id: (r) => r.id, label: (r) => `${r.code} — ${r.name || ""}`, sort: "code",
  columns: [
    { f: "companyId", l: "ctx.company", fmt: (v) => esc(companyName(v)) },
    { f: "code", l: "f.cCode" }, { f: "name", l: "br.name", wrap: true }, { f: "city", l: "f.cCity" },
    { f: "docPrefix", l: "br.docPrefix" },
    { f: "isMain", l: "br.isMain", fmt: (v) => (v ? `<span class="badge yes">${esc(t("br.main"))}</span>` : "") },
    { f: "active", l: "f.active", fmt: activeBadge },
  ],
  defaults: () => ({ companyId: currentCompany() ? currentCompany().id : null, province: "QC", timezone: null, isMain: false, active: true }),
  warnings: async (m) => (badFormats(m).docPrefix ? { docPrefix: t("br.format.docPrefix") } : {}),
  sections: [
    { t: "common.general", fields: [
      // the company of a branch never changes (its documents keep their numbers)
      { f: "companyId", l: "ctx.company", type: "select", int: true, req: true, raw: true, readonly: (m) => !!m.id,
        get options() { return allowedCompanies().map((c) => [String(c.id), c.name || c.code]); } },
      { f: "code", l: "f.cCode", req: true, key: true, autocomplete: "off", help: "br.code.help" },
      { f: "name", l: "br.name", req: true, span: 2 },
      { f: "docPrefix", l: "br.docPrefix", help: "br.docPrefix.help" },
      { f: "timezone", l: "co.timezone", type: "select", options: tzOptions("br.timezone.company"), help: "br.timezone.help" },
      { f: "isMain", l: "br.isMain", type: "check", help: "br.isMain.help" },
      { f: "active", l: "opt.active", type: "check" },
    ] },
    { t: "br.address", help: "br.address.help", fields: [
      { f: "address1", l: "f.cAddress1", span: 2 }, { f: "address2", l: "f.cAddress2", span: 2 },
      { f: "city", l: "f.cCity" }, { f: "province", l: "co.province", type: "select", options: provinceOptions },
      { f: "postalCode", l: "f.cZipCode" },
    ] },
  ],
};

// ------------------------------------------------------------------ Users: the companies and branches of a sub-user
// The API gives { allCompanies, companies: [{ companyId, branchIds }] } (branchIds [] = every branch of that company).
// Only a server that knows companies shows them (hasContext); the administrators of the account always have them all.
export function setCompany(model, companyId, on) {
  const list = (model.companies || []).filter((c) => String(c.companyId) !== String(companyId));
  if (on) list.push({ companyId: Number(companyId), branchIds: [] });
  model.companies = list;
  return model;
}
export function setBranch(model, companyId, branchId, on) {
  const c = (model.companies || []).find((x) => String(x.companyId) === String(companyId));
  if (!c) return model;
  const ids = new Set((c.branchIds || []).map(Number));
  if (on) ids.add(Number(branchId)); else ids.delete(Number(branchId));
  c.branchIds = [...ids];
  return model;
}

export function userCompaniesHtml(m) {
  if (!hasContext() || m.allCompanies) return "";
  const rows = allowedCompanies().map((c) => {
    const mine = (m.companies || []).find((x) => String(x.companyId) === String(c.id));
    const branches = mine ? (c.branches || []).map((b) => `<label class="check uc-branch"><input type="checkbox" data-ub="${esc(b.id)}" data-uc-of="${esc(c.id)}" ${(mine.branchIds || []).map(String).includes(String(b.id)) ? "checked" : ""}> ${esc(b.code)} — ${esc(b.name || "")}</label>`).join("") : "";
    return `<div class="uc-company"><label class="check"><input type="checkbox" data-uc="${esc(c.id)}" ${mine ? "checked" : ""}> <b>${esc(c.name || c.code)}</b></label>
      ${mine ? `<div class="uc-branches"><p class="help">${esc(t("usr.branchesHelp"))}</p>${branches}</div>` : ""}</div>`;
  }).join("");
  return `<div class="card" id="userCompanies"><div class="card-head"><h2>${esc(t("usr.companiesSection"))}</h2></div>
    <div class="card-body"><p class="help">${esc(t("usr.companiesHelp"))}</p>${rows}</div></div>`;
}
function bindUserCompanies(m) {
  $$("[data-uc]").forEach((el) => el.addEventListener("change", () => { setCompany(m, el.dataset.uc, el.checked); redraw(m); }));
  $$("[data-ub]").forEach((el) => el.addEventListener("change", () => { setBranch(m, el.dataset.ucOf, el.dataset.ub, el.checked); }));
}
function redraw(m) {
  const host = $("#userCompanies");
  if (!host) return;
  host.outerHTML = userCompaniesHtml(m);
  bindUserCompanies(m);
}

const U = RES.users;
if (U) {
  const general = U.sections[0].fields;
  const email = general.find((fd) => fd.f === "email");
  // SaaS: the e-mail is the login and where the invitation goes
  if (email) Object.defineProperty(email, "req", { get: () => isSaas(), configurable: true });
  general.push({ f: "allCompanies", l: "usr.allCompanies", type: "check", rerender: true, help: "usr.allCompanies.help", show: () => hasContext() });
  // SaaS: a new user is invited and sets the password (POST /api/users without password)
  const pw = U.sections.flatMap((s) => s.fields).find((fd) => fd.f === "password");
  if (pw) pw.show = (m, isNew) => !(isNew && isSaas());
  // SaaS: creating the user sends the invitation, and the toast says so (UI report A-18)
  U.createdText = () => (isSaas() ? "usr.invited" : "");
  const baseDefaults = U.defaults;
  U.defaults = () => Object.assign(baseDefaults(), hasContext()
    ? { allCompanies: false, companies: currentCompany() ? [{ companyId: currentCompany().id, branchIds: [] }] : [] } : {});
  // the invitation sent again to a user who has not verified the e-mail yet (link lost or expired): a new 7-day link,
  // the old ones stop working (POST /api/users/<id>/invite -> 202; the form keeps its record). Single deployment: only
  // for a user without a password (409 password_set otherwise: the administrator sets the password in the form)
  U.actions = [
    ...(U.actions || []),
    { id: "invite", l: "usr.resendInvite",
      show: (m, isNew) => !isNew && m.active && !!m.email && m.emailVerified === false && (isSaas() || m.hasPassword === false),
      confirm: "usr.resendInviteConfirm", done: "usr.inviteSent",
      run: async (m, ctx) => { await api(ctx.path + "/invite", { method: "POST", body: {} }); } },
  ];
  U.panels = [
    ...(U.panels || []),
    { onNew: true, html: (m) => (isSaas() && !m.id ? `<div class="alert info">${esc(t("usr.inviteNotice"))}</div>` : "") },
    { onNew: true, html: userCompaniesHtml, bind: bindUserCompanies },
  ];
  const baseColumns = U.columns;
  Object.defineProperty(U, "columns", {
    configurable: true,
    get: () => (hasContext() ? [...baseColumns.slice(0, 4), {
      f: "allCompanies", l: "usr.companiesCol",
      fmt: (v, r) => esc(v ? t("usr.allCompaniesShort") : (r.companies || []).map((c) => companyName(c.companyId)).join(", ")),
    }, ...baseColumns.slice(4)] : baseColumns),
  });
}
