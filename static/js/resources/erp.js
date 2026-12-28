/* PowerERP: General ledger, suppliers, purchasing, invoices and users: list / form definitions. */
import { CURRENCIES, api, esc, fmtDateTime, lang, localDate, money, num, roleName, sourceBadge, statusBadge, t, yesNo } from "../core.js";
import { icon } from "../icons.js";
import { RES } from "../registry.js";
import { canOpen } from "../routes.js";
import { receptionLinesFromPo } from "../screens/form.js";
import { setPrefill } from "../state.js";

// General ledger: the type of an account, the descriptions in the language of the screen (English: else French)
export const GL_TYPES = ["asset", "liability", "equity", "revenue", "expense"];
const glDesc = (r) => (lang === "en" && r.cDescEN) || r.cDesc || "";
const ccCode = (r) => `${r.cCC1}${r.cCC2 ? "-" + r.cCC2 : ""}`;
const activeFilter = { f: "lActive", l: "opt.active", options: [["true", "common.yes"], ["false", "common.no"]] };
// The cost center of a purchase line: the department, then one of its sub-departments (codes: the save errors of the
// AccountingCheck that point at it, see form.js lineErrorAt)
export const CC_COLS = [
  { f: "cCC1", l: "f.lCC1", w: "w-sm", lookup: "cc1", sub: true, codes: ["unknown_cc", "no_department", "cc_required"] },
  { f: "cCC2", l: "f.lCC2", w: "w-sm", lookup: "cc2", lookupParams: (m, ln) => ({ cc1: ln.cCC1 || "-" }), sub: true },
];
// The accounting of a document line (docs/decisions/0026): GL account, cost center, project. The empty ones are
// filled by the server from the line's product (on each recalculation and on Save); a value typed is kept.
// sub: not columns of the grid but the row under each line, opened by its ⚙ (a ⚠ when the GL account is empty).
export const PROJECT_COL = { f: "cProject", l: "f.cProject", w: "w-sm", lookup: "projects", sub: true, codes: ["unknown_project"] };
// The lines with a product and no GL account are listed under the totals (totals.noGL, form.js glWarnings).
export const ACCOUNT_COLS = [{ f: "cGL", l: "f.cGL", w: "w-sm", lookup: "gl", sub: true, flag: "common.noGLLine", codes: ["unknown_gl"] }, ...CC_COLS, PROJECT_COL];

// Receptions: put into the stock (Check shows what goes in; Put in stock posts it, then the reception is locked)
const recBadge = (posted) => `<span class="badge ${posted ? "yes" : ""}">${esc(t(posted ? "rec.badge.posted" : "rec.badge.pending"))}</span>`;

const recSaveThen = async (m, ctx, step) => {
  const saved = await api(ctx.path, { method: "PUT", body: m });
  const res = await api(ctx.path + "/" + step, { method: "POST" });
  return step === "check" ? { ...saved, _check: res } : res;
};

// Picking the PO of a reception: its supplier, its currency (the prices are the PO's: docs/decisions/0047) and, while no
// line is typed, its lines received in full. An unknown PO leaves the form as typed.
export const recFill = async (code, m) => {
  if (!code) return null;
  let p;
  try { p = await api("purchase-orders/" + encodeURIComponent(code)); } catch (e) { return null; }
  const values = {};
  if (!m.CodeFournisseur) Object.assign(values, { CodeFournisseur: p.cSupplierCode, Fournisseur: p.cSupplierName });
  if (p.cDevise) values.Devise = p.cDevise;
  const typed = (m.lines || []).some((l) => l.CodeArticle || l.Description);
  return { values, lines: typed ? null : receptionLinesFromPo(p.lines) };
};

const poClose = (m, ctx, closed) => api(ctx.path, { method: "PUT", body: { lClosed: closed, iVersion: m.iVersion } });

const recStock = {
  html: (m) => {
    const check = m._check;
    if (!check && !m.lStockPosted) return "";
    const problems = check && check.problems.length
      ? `<div class="alert error"><b>${esc(t("rec.stock.problems"))}</b><ul>${check.problems.map((p) =>
        `<li>${p.iLine ? `${esc(t("rec.stock.line"))} ${esc(p.iLine)}${p.cProduct ? " (" + esc(p.cProduct) + ")" : ""}: ` : ""}${esc(t("err." + p.code))}`
        + `${p.field && p.field !== "lines" ? " — " + esc(t(REC_FIELD_LABEL[p.field] || p.field)) : ""}${p.detail ? " — " + esc(p.detail) : ""}</li>`).join("")}</ul></div>`
      : check ? `<div class="alert success">${esc(t("rec.stock.ready"))}</div>` : "";
    const told = (check || m).warnings || []; // of the check, or of the entry into the stock just made
    const warnings = told.length
      ? `<div class="alert">${told.map((w) => esc((w.iLine ? `${t("rec.stock.line")} ${w.iLine}${w.cProduct ? " (" + w.cProduct + ")" : ""}: ` : "")
        + t("rec.warn." + w.code, { d: w.detail || "" }))).join("<br>")}</div>` : "";
    const head = (cols) => `<thead><tr>${cols.map(([l, n]) => `<th${n ? ' class="num"' : ""}>${esc(t(l))}</th>`).join("")}</tr></thead>`;
    let body;
    if (check) {
      const rows = check.entries;
      body = rows.length ? `<div class="table-wrap"><table class="grid">${head([["rec.stock.line"], ["f.CodeArticle"], ["f.Description"], ["rec.stock.qty", 1], ["f.mv.cLocation"], ["f.rec.cLot"], ["f.rec.cSupplierLot"], ["f.rec.dExpiry"], ["f.rec.cSerial"]])}
        <tbody>${rows.map((e) => `<tr${e.cSkip ? ' class="muted"' : ""}><td>${esc(e.iLine)}</td><td>${esc(e.cProduct)}</td><td>${esc(e.cDescription)}</td>
        <td class="num">${esc(e.dQty)} ${esc(e.cUOM)}</td>${e.cSkip ? `<td colspan="5">${esc(t("rec.skip." + e.cSkip))}</td>`
          : `<td>${esc(e.cLocation)}</td><td>${esc(e.cLot)}</td><td>${esc(e.cSupplierLot)}</td><td>${esc(e.dExpiry)}</td><td>${esc(e.cSerial)}</td>`}</tr>`).join("")}</tbody></table></div>`
        : `<p class="help">${esc(t("rec.stock.none"))}</p>`;
    } else {
      const rows = m.movements || [];
      body = rows.length ? `<div class="table-wrap"><table class="grid">${head([["rec.stock.movement"], ["f.CodeArticle"], ["rec.stock.qty", 1], ["f.mv.cLocation"], ["f.rec.cLot"], ["f.rec.dExpiry"], ["f.rec.cSerial"], ["rec.stock.value", 1]])}
        <tbody>${rows.map((mv) => `<tr><td><a href="#/inv/movements/${esc(mv.iNo)}">${esc(mv.iNo)}</a></td><td>${esc(mv.cProduct)}</td>
        <td class="num">${esc(mv.dQty)}</td><td>${esc(mv.cLocation)}</td><td>${esc(mv.cLot)}</td><td>${esc(mv.dExpiry || "")}</td><td>${esc(mv.cSerial)}</td>
        <td class="num">${esc(money(mv.dValue || 0))}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="help">${esc(t("rec.stock.none"))}</p>`;
    }
    return `<div class="card"><div class="card-head"><h2>${esc(t(check ? "rec.stock.plan" : "rec.stock.done"))}</h2>
      <span class="help muted">${esc(t(check ? "rec.stock.help" : "rec.stock.helpDone"))}</span></div><div class="card-body">${problems}${warnings}${body}</div></div>`;
  },
};

// Supplier invoices from their PO and receptions (docs/decisions/0024): the server says what is received and not
// invoiced yet (invoices/billable), matches each line (PO x reception x invoice) and proposes the TPS / TVQ (invoices/calc).
// A fill (onPick): the PO or the reception picked gives the supplier, the currency and the lines left to invoice.
// "Bring a reception" keeps showing the reception picked (not saved: the server ignores it); a PO picked clears it.
const invFill = (params, keepReception = false) => async (code, m) => {
  if (!code) return null;
  const q = new URLSearchParams({ ...params(code, m), ...(m.id ? { inv: m.id } : {}) });
  const res = await api("invoices/billable?" + q.toString());
  return {
    values: { cNoCommAch: res.cNoCommAch, cNoFourn: res.cNoFourn, cNomFourn: res.cNomFourn, cDevise: res.cDevise, cFromReception: keepReception ? code : "" },
    lines: res.lines, empty: "inv.nothingLeft",
  };
};
// The receptions left to invoice, of the invoice's supplier and PO (the invoice's own lines do not count)
const billableReceptions = (m) => ({ supplier: m.cNoFourn || "", po: m.cNoCommAch || "", inv: m.id || "" });

// The match of an invoice line (the server's, matching.py) as text: a check mark, or its issues. "" when not matched.
export function matchText(match) {
  if (!match) return "";
  if (match.ok) return t("inv.match.ok");
  return match.issues.map((i) => {
    if (i.code === "qty") return t("inv.match.qty", { d: i.dOpen });
    if (i.code === "price") return i.dPct === "" ? t("inv.match.priceZero") : t("inv.match.price", { d: (Number(i.dPct) > 0 ? "+" : "") + i.dPct });
    if (i.code === "rec_price") return t("inv.match.rec_price", { d: i.dRecPrice });
    return t("inv.match." + i.code);
  }).join(" · ");
}
const matchCell = (v) => (!v ? "" : v.ok
  ? `<span class="ok" role="img" title="${esc(t("inv.match.okLabel"))}" aria-label="${esc(t("inv.match.okLabel"))}">${icon("check", 16)}</span>`
  : `<span class="warn">${icon("alert", 13)} ${esc(matchText(v))}</span>`);

// The amount of a line: the server's (dMontantCalc of the last calculation, else the one saved) while the quantity and
// the unit cost still give it, to the rounding of the unit cost shown (a supplier's price may have more decimals than
// the form keeps: docs/decisions/0047); else quantity x unit cost.
export function invoiceLineAmount(l) {
  const qty = num(l.dQuantite);
  const calc = qty * num(l.dCoutUnitaire);
  const kept = l.dMontantCalc || l.dMontant;
  return kept && Math.abs(num(kept) - calc) <= Math.abs(qty) * 0.005 + 0.005 ? num(kept) : calc;
}

// The summary under the title ("" for an invoice without a PO, or without a line to match)
export function matchSummaryText(m) {
  const s = m && m.matchSummary;
  if (!s || !s.iChecked) return "";
  const p = { n: s.iChecked, ok: s.iOk, b: s.iBlocking, tol: s.dTolerance };
  return t(s.iOk === s.iChecked ? "inv.match.allOk" : "inv.match.summary", p);
}

// Under the totals: a tax typed that differs from the calculated one by more than 0.02, a tax without a rate, an invoice
// in another currency than its receptions or its PO (it is saved, not posted: decision 0047)
export function invoiceTaxWarnings(m) {
  const out = (m.taxDiff || []).map((d) => t("inv.taxDiff", { f: t("f." + d.f), c: money(d.dCalc, m.cDevise) }));
  if ((m.taxWarnings || []).length) out.push(t("common.taxWarnings", { list: m.taxWarnings.join(", ") }));
  if (m.currencyGap && !m.lPosted) out.push(t("inv.currencyGap", { d: m.currencyGap.cDevise, e: m.currencyGap.cExpected }));
  return out;
}

// What posting the invoice did to the stock cost (decision 0025): one line per piece (invoice line x reception line),
// the part the stock absorbed and the purchase price variance (company currency, the stock's); and why lines were not
// adjusted. Posted / Paid only.
const movementLink = (no) => (canOpen(`/inv/movements/${no}`) ? `<a href="#/inv/movements/${esc(no)}">${esc(no)}</a>` : esc(no));
export function invoiceCostHtml(m) {
  if (!m || !m.lPosted) return "";
  const rows = m.costAdjustments || [];
  const warns = m.costWarnings || [];
  if (!rows.length && !warns.length) return "";
  const num = (l) => `<th class="num">${esc(t(l))}</th>`;
  const table = rows.length ? `<div class="table-wrap"><table class="grid"><thead><tr><th>${esc(t("inv.cost.line"))}</th>
    <th>${esc(t("f.iNoReception"))}</th><th>${esc(t("f.cCodeProduit"))}</th>${num("f.dQuantite")}${num("inv.cost.booked")}${num("inv.cost.invoiced")}
    ${num("inv.cost.diff")}${num("inv.cost.stock")}${num("inv.cost.ppv")}${num("inv.cost.avg")}<th>${esc(t("inv.cost.movement"))}</th></tr></thead>
    <tbody>${rows.map((r) => `<tr><td>${esc(r.iLine)}</td><td>${esc(r.cReception)}-${esc(r.iReceptionLine)}</td>
      <td>${esc(r.cProduct)}${r.cCostMethod === "std" ? ` <span class="badge">${esc(t("o.cost.std"))}</span>` : ""}</td>
      <td class="num">${esc(r.dQty)}</td><td class="num">${esc(r.dBookedUnitCost)}</td><td class="num">${esc(r.dInvoiceUnitCost)}</td>
      <td class="num">${esc(money(r.dTotalDiff))}</td><td class="num">${esc(money(r.dStockAmount))}</td>
      <td class="num">${esc(money(r.dAmount))}</td><td class="num">${esc(r.dAvgBefore)} → ${esc(r.dAvgAfter)}</td>
      <td>${r.iMovement ? movementLink(r.iMovement) : ""}</td></tr>`).join("")}</tbody></table></div>`
    : "";
  const list = warns.length ? `<div class="alert"><ul>${warns.map((w) => `<li>${esc(t("inv.cost.line"))} ${esc(w.iLine)}${w.cProduct ? " (" + esc(w.cProduct) + ")" : ""}: `
    + `${esc(t("inv.costWarn." + w.code, { d: w.detail || "", r: w.cReception || "" }))}</li>`).join("")}</ul></div>` : "";
  return `<div class="card"><div class="card-head"><h2>${esc(t("inv.cost.title"))}</h2><span class="help muted">${esc(t("inv.cost.help"))}</span></div>
    <div class="card-body">${list}${table}</div></div>`;
}
const invCosts = { html: invoiceCostHtml };

// The label of a field named in a problem
const REC_FIELD_LABEL = {
  Entrepot: "f.Entrepot", CodeArticle: "f.CodeArticle", QuantiteRecue: "f.QuantiteRecue", cLocation: "f.rec.cLocation",
  cLot: "f.rec.cLot", dExpiry: "f.rec.dExpiry", cSerial: "f.rec.cSerial", dTauxChange: "f.dTauxChange",
};

Object.assign(RES, {
  gl: {
    api: "gl-accounts", route: "/gl/accounts", menu: "/gl", title: "gl.title", sub: "gl.subtitle", one: "gl.account", newTitle: "gl.newAccount",
    tabset: "gl", id: (r) => r.cCode, label: (r) => `${r.cCode} — ${glDesc(r)}`, sort: "cCode",
    filters: [{ f: "cType", l: "f.gl.cType", options: GL_TYPES.map((k) => [k, "o.gl." + k]) }, activeFilter],
    columns: [
      { f: "cCode", l: "f.cCode" }, { f: "cDesc", l: "f.cDesc", wrap: true, fmt: (v, r) => esc(glDesc(r)) },
      { f: "cType", l: "f.gl.cType", fmt: (v) => (v ? `<span class="badge gl-${esc(v)}">${esc(t("o.gl." + v))}</span>` : "") },
      { f: "lRequiresCC", l: "f.gl.lRequiresCC", fmt: (v) => (v ? esc(t("common.yes")) : "") },
      { f: "lActive", l: "opt.active", fmt: yesNo },
    ],
    defaults: { cType: "", lActive: true },
    sections: [
      { t: "common.general", help: "gl.help", fields: [
        { f: "cCode", l: "f.cCode", req: true, key: true, help: "f.gl.cCode.help" },
        { f: "cType", l: "f.gl.cType", type: "select", options: [["", "o.gl.guess"], ...GL_TYPES.map((k) => [k, "o.gl." + k])], help: "f.gl.cType.help" },
        { f: "lActive", l: "opt.active", type: "check" },
        { f: "cDesc", l: "f.cDescFR", req: true, span: 2 }, { f: "cDescEN", l: "f.cDescEN", span: 2 },
      ] },
      { t: "gl.rules", fields: [
        { f: "lRequiresCC", l: "f.gl.lRequiresCC", type: "check", help: "f.gl.lRequiresCC.help", span: 2 },
      ] },
    ],
  },
  cc: {
    api: "cost-centers", route: "/gl/cc", menu: "/gl", title: "gl.title", sub: "gl.subtitle", one: "gl.cc", newTitle: "gl.newCc",
    tabset: "gl", id: (r) => (r.cCC2 ? r.cCC1 + "/" + r.cCC2 : r.cCC1), label: (r) => `${ccCode(r)} — ${glDesc(r)}`, sort: "cCC1",
    oneOf: (m) => (m.cCC2 ? "gl.sub" : "gl.dept"),
    filters: [activeFilter],
    // a department, then its sub-departments under it (the list comes in cCC1, cCC2 order)
    columns: [
      { f: "cCC1", l: "gl.cc", fmt: (v, r) => (r.cCC2 ? `<span class="cc-sub">↳ ${esc(ccCode(r))}</span>` : `<b>${esc(r.cCC1)}</b>`) },
      { f: "cDesc", l: "f.cDesc", wrap: true, fmt: (v, r) => (r.cCC2 ? esc(glDesc(r)) : `<b>${esc(glDesc(r))}</b>`) },
      { f: "cCC2", l: "gl.level", fmt: (v) => esc(t(v ? "gl.sub" : "gl.dept")) },
      { f: "lActive", l: "opt.active", fmt: yesNo },
    ],
    defaults: { lActive: true },
    sections: [{ t: "common.general", help: "gl.cc.help", fields: [
      { f: "cCC1", l: "f.cCC1", req: true, key: true, help: "f.cCC1.help" },
      { f: "cCC2", l: "f.cCC2", key: true, help: "f.cCC2.help" },
      { f: "lActive", l: "opt.active", type: "check" },
      { f: "cDesc", l: "f.cDescFR", req: true, span: 2 }, { f: "cDescEN", l: "f.cDescEN", span: 2 },
    ] }],
    actions: [
      { id: "addSub", l: "gl.addSub", icon: "plus", show: (m, isNew) => !isNew && !m.cCC2,
        run: (m) => { setPrefill({ key: "cc", values: { cCC1: m.cCC1 } }); location.hash = "#/gl/cc/new"; } },
    ],
  },
  // Projects (decision 0026): from the accounting system, like the GL accounts; their own screen and permission
  projects: {
    api: "projects", route: "/gl/projects", title: "gl.proj.title", sub: "gl.proj.subtitle", one: "gl.proj.one", newTitle: "gl.proj.new",
    id: (r) => r.cCode, label: (r) => `${r.cCode} — ${glDesc(r)}`, sort: "cCode",
    filters: [activeFilter],
    columns: [
      { f: "cCode", l: "f.cCode" }, { f: "cDesc", l: "f.cDesc", wrap: true, fmt: (v, r) => esc(glDesc(r)) },
      { f: "lActive", l: "opt.active", fmt: yesNo },
    ],
    defaults: { lActive: true },
    sections: [{ t: "common.general", help: "gl.proj.help", fields: [
      { f: "cCode", l: "f.cCode", req: true, key: true, help: "gl.proj.cCode.help" },
      { f: "lActive", l: "opt.active", type: "check" },
      { f: "cDesc", l: "f.cDescFR", req: true, span: 2 }, { f: "cDescEN", l: "f.cDescEN", span: 2 },
    ] }],
  },
  suppliers: {
    api: "suppliers", route: "/suppliers", title: "sup.title", sub: "sup.subtitle", one: "sup.one", newTitle: "sup.new",
    // the card of a phone: its title, then these fields (docs/decisions/0032)
    cardFields: ["cName", "cCity", "cTermCode", "iStatutAch"],
    id: (r) => r.cCode, label: (r) => `${r.cCode} — ${r.cName}`, sort: "cName",
    filters: [{ f: "iStatutAch", l: "f.iStatutAch", options: [["1", "opt.active"], ["0", "opt.inactive"]] }],
    columns: [
      { f: "cCode", l: "f.sup.cCode" }, { f: "cName", l: "f.cName", wrap: true }, { f: "cCity", l: "f.cCity" },
      { f: "cProvince", l: "f.cProvince" }, { f: "cTermCode", l: "f.cTermCode" }, { f: "cDescAch", l: "f.cDescAch" },
      { f: "iStatutAch", l: "f.iStatutAch", fmt: (v) => `<span class="badge ${v === 1 ? "yes" : "no"}">${esc(t(v === 1 ? "opt.active" : "opt.inactive"))}</span>` },
    ],
    defaults: { cCountry: "CA", cProvince: "QC", cTermCode: "n30", cTermDesc: "net 30 jours", iTypePO: 1, iStatutAch: 1 },
    sections: [
      { t: "common.general", fields: [
        { f: "cCode", l: "f.sup.cCode", req: true, key: true },
        { f: "cName", l: "f.cName", req: true, span: 3 },
      ] },
      { t: "sup.address", fields: [
        { f: "cAddress1", l: "f.cAddress1", span: 2 }, { f: "cAddress2", l: "f.cAddress2", span: 2 },
        { f: "cCity", l: "f.cCity" }, { f: "cProvince", l: "f.cProvince" }, { f: "cCountry", l: "f.cCountry" }, { f: "cZipCode", l: "f.cZipCode" },
      ] },
      { t: "sup.terms", fields: [
        { f: "cTermCode", l: "f.cTermCode", lookup: "terms", free: true, fill: "cTermDesc" }, { f: "cTermDesc", l: "f.cTermDesc" },
        { f: "cNoTPS", l: "f.cNoTPS" }, { f: "cNoTVQ", l: "f.cNoTVQ" },
      ] },
      { t: "sup.purchasing", fields: [
        { f: "cCodeAch", l: "f.cCodeAch", lookup: "buyers", free: true, fill: "cDescAch" }, { f: "cDescAch", l: "f.cDescAch" },
        { f: "cDeptSauv", l: "f.cDeptSauv" },
        { f: "iStatutAch", l: "f.iStatutAch", type: "select", int: true, options: [["1", "opt.active"], ["0", "opt.inactive"]] },
        { f: "iTypePO", l: "f.iTypePO", type: "select", int: true, options: [["1", "opt.poType1"], ["2", "opt.poType2"], ["3", "opt.poType3"]] },
      ] },
    ],
  },
  invoices: {
    api: "invoices", route: "/invoices", title: "inv.title", sub: "inv.subtitle", one: "inv.one", newTitle: "inv.new",
    // the card of a phone: its title, then these fields (docs/decisions/0032)
    cardFields: ["cNomFourn", "dDateFacture", "dTotalFacture", "cStatut"],
    id: (r) => r.id, label: (r) => `${r.cNoFacture} — ${r.cNomFourn || r.cNoFourn}`, sort: "id", dir: "desc",
    filters: [
      { f: "cStatut", l: "f.cStatut", options: ["Draft", "Approved", "Posted", "Paid"].map((s) => [s, "status." + s]) },
      { f: "cSource", l: "f.cSource", options: [["ERP", "source.ERP"], ["SkyAI", "source.SkyAI"]] },
    ],
    columns: [
      { f: "cNoFacture", l: "f.cNoFacture" }, { f: "cNoFourn", l: "f.cNoFourn" }, { f: "cNomFourn", l: "f.cNomFourn", wrap: true },
      { f: "dDateFacture", l: "f.dDateFacture" }, { f: "cNoCommAch", l: "f.cNoCommAch" },
      { f: "dTotalFacture", l: "f.dTotalFacture", num: true, fmt: (v, r) => esc(money(v, r.cDevise)) },
      { f: "cStatut", l: "f.cStatut", fmt: statusBadge }, { f: "cSource", l: "f.cSource", fmt: sourceBadge },
    ],
    defaults: () => ({ cDevise: "CAD", cStatut: "Draft", dDateFacture: localDate(), dTransport: "0.00", dTotalTPS: "0.00", dTotalTVP: "0.00", lines: [{ dQuantite: "1" }] }),
    // the 3-way match of the invoice (the server's), under the title
    sub2: (m) => matchSummaryText(m),
    // Posted / Paid (lPosted: the status saved, from the server): in the books, read only; a Posted one can only be
    // marked Paid (decision 0008), with the action below
    locked: (m, isNew) => !isNew && !!m.lPosted,
    actions: [
      { id: "pay", l: "inv.pay", perm: "edit", primary: true, show: (m, isNew) => !isNew && m.lPosted && m.cStatut === "Posted",
        confirm: "inv.pay.confirm", done: "inv.pay.done", run: (m, ctx) => api(ctx.path, { method: "PUT", body: { ...m, cStatut: "Paid" } }) },
    ],
    panels: [invCosts],
    sections: [{ t: "common.general", fields: [
      { f: "cNoFourn", l: "f.cNoFourn", req: true, lookup: "suppliers", fill: "cNomFourn", recalc: true },
      { f: "cNomFourn", l: "f.cNomFourn", readonly: true, span: 2 },
      { f: "cStatut", l: "f.cStatut", type: "select", options: ["Draft", "Approved", "Posted", "Paid"].map((s) => [s, "status." + s]) },
      { f: "cNoFacture", l: "f.cNoFacture", req: true },
      { f: "dDateFacture", l: "f.dDateFacture", req: true, type: "date", recalc: true },
      // picking the PO fills the supplier, the currency and the lines received and not invoiced yet
      { f: "cNoCommAch", l: "f.cNoCommAch", lookup: "po", lookupParams: (m) => ({ supplier: m.cNoFourn || "" }), onPick: invFill((code) => ({ po: code })) },
      { f: "cDevise", l: "f.cDevise", type: "select", options: CURRENCIES.map((c) => [c, c]), raw: true },
      // or one reception only (not saved: it fills the lines)
      { f: "cFromReception", l: "f.inv.cFromReception", lookup: "billable_receptions", lookupParams: billableReceptions,
        onPick: invFill((code, m) => ({ reception: code, po: m.cNoCommAch || "" }), true), help: "f.inv.cFromReception.help" },
    ] }],
    currency: (m) => m.cDevise,
    lines: {
      cols: [
        { f: "cCodeProduit", l: "f.cCodeProduit", w: "w-prod", recalc: true }, { f: "cDescription", l: "f.cDescription", w: "w-desc" },
        { f: "dQuantite", l: "f.dQuantite", w: "w-sm", n: true, recalc: true }, { f: "dCoutUnitaire", l: "f.dCoutUnitaire", w: "w-sm", n: true, recalc: true },
        ...ACCOUNT_COLS,
        { f: "iNoReception", l: "f.iNoReception", w: "w-sm", lookup: "billable_receptions", lookupParams: (m) => billableReceptions(m), recalc: true },
        { f: "match", l: "f.inv.match", w: "w-md", fmt: matchCell, show: (m) => !!m.cNoCommAch || !!(m.matchSummary && m.matchSummary.iChecked) },
      ],
      amountLabel: "f.dMontant", amount: invoiceLineAmount,
      newLine: () => ({ dQuantite: "1" }),
      typed: ["cCodeProduit", "cDescription", "dCoutUnitaire", "iNoReception"], // a fill asks before replacing these lines
      product: "cCodeProduit", // a line with a product and no GL account shows ⚠ (as the totals list it)
      recalcOnRemove: true,
    },
    // TPS / TVQ proposed by the server and editable (the supplier's paper invoice may differ): they follow the
    // calculation until an amount is typed (matching.follow_tax); a typed amount that differs is shown, not refused
    totals: { sub: "dSousTotal", extras: ["dTransport", "dTotalTPS", "dTotalTVP"], total: "dTotalFacture", recalc: ["dTransport", "dTotalTPS", "dTotalTVP"], note: "inv.taxNote", warnings: invoiceTaxWarnings, noGL: "cCodeProduit" },
    recalc: (m) => api("invoices/calc", { method: "POST", body: m }),
    // an existing Draft / Approved invoice shows its match and the taxes calculated (nothing saved until Save); a
    // Posted / Paid one shows what was saved (the server's view: its taxes, its total, its match)
    recalcOnOpen: (m) => !["Posted", "Paid"].includes(m.cStatut),
  },
  po: {
    api: "purchase-orders", route: "/po", title: "po.title", sub: "po.subtitle", one: "po.one", newTitle: "po.new",
    // the card of a phone: its title, then these fields (docs/decisions/0032)
    cardFields: ["cSupplierName", "dCreationDate", "dTotalAmount", "lUnbilled"],
    id: (r) => r.cPO, label: (r) => `${r.cPO} — ${r.cSupplierName}`, sort: "dCreationDate", dir: "desc",
    filters: [
      { f: "lUnbilled", l: "f.lUnbilled", options: [["true", "common.yes"], ["false", "common.no"]] },
      { f: "lClosed", l: "f.lClosed", options: [["true", "common.yes"], ["false", "common.no"]] },
    ],
    columns: [
      { f: "cPO", l: "f.cPO" }, { f: "dCreationDate", l: "f.dCreationDate" }, { f: "cSupplierCode", l: "f.cSupplierCode" },
      { f: "cSupplierName", l: "f.cSupplierName", wrap: true }, { f: "cBuyerName", l: "f.cBuyerName" },
      { f: "lineCount", l: "common.lineCount", num: true },
      { f: "dTotalAmount", l: "f.dTotalAmount", num: true, fmt: (v, r) => esc(money(v, r.cDevise)) },
      { f: "lBlanketOrder", l: "f.lBlanketOrder", fmt: yesNo }, { f: "lUnbilled", l: "f.lUnbilled", fmt: yesNo },
      { f: "lClosed", l: "f.lClosed", fmt: yesNo },
    ],
    defaults: () => ({ COMPANY: "MA2", dCreationDate: localDate(), lUnbilled: true, lBlanketOrder: false, dFreight: "0.00", dGST: "0.00", dPST: "0.00", lines: [{ cUnique: "1", dQuantity: "1" }] }),
    currency: (m) => m.cDevise,
    badge: (m, isNew) => (isNew ? "" : (m.cSource ? sourceBadge(m.cSource) : "") + (m.lClosed ? `<span class="badge">${esc(t(["migration", "import"].includes(m.cClosedReason) ? "po.closed.auto" : "po.closed"))}</span>` : "")),
    // the rest that will not come (docs/decisions/0047): no longer on order. Only the flag is sent, nothing else is saved
    actions: [
      { id: "close", l: "po.close", perm: "edit", show: (m, isNew) => !isNew && !m.lClosed && !!m.lToReceive,
        confirm: "po.close.confirm", done: "po.close.done", run: (m, ctx) => poClose(m, ctx, true) },
      { id: "reopen", l: "po.reopen", perm: "edit", show: (m, isNew) => !isNew && !!m.lClosed,
        confirm: "po.reopen.confirm", done: "po.reopen.done", run: (m, ctx) => poClose(m, ctx, false) },
    ],
    sections: [{ t: "common.general", fields: [
      { f: "cPO", l: "f.cPO", req: true, key: true },
      { f: "dCreationDate", l: "f.dCreationDate", type: "date", recalc: true },
      { f: "cSupplierCode", l: "f.cSupplierCode", req: true, lookup: "suppliers", fill: "cSupplierName", recalc: true },
      { f: "cSupplierName", l: "f.cSupplierName" },
      { f: "cBuyerCode", l: "f.cBuyerCode", lookup: "buyers", free: true, fill: "cBuyerName" },
      { f: "cBuyerName", l: "f.cBuyerName" },
      { f: "cApplicantCode", l: "f.cApplicantCode" },
      // empty: the company's on a new PO; not known on a PO older than the field
      { f: "cDevise", l: "f.cDevise", type: "select", options: [["", "—"], ...CURRENCIES.map((c) => [c, c])], raw: true, help: "f.po.cDevise.help" },
      { f: "COMPANY", l: "f.COMPANY", readonly: true },
      { f: "lBlanketOrder", l: "f.lBlanketOrder", type: "check" },
      // set by the supplier invoices (decision 0024): read only, the server keeps it as it is on a save
      { f: "lUnbilled", l: "f.lUnbilled", type: "check", readonly: true, help: "f.po.lUnbilled.help" },
    ] }],
    lines: {
      cols: [
        { f: "cUnique", l: "#", w: "w-xs", raw: true }, { f: "cProductcode", l: "f.cProductcode", w: "w-prod", recalc: true },
        { f: "cProductDesc", l: "f.cProductDesc", w: "w-desc" }, { f: "dQuantity", l: "f.dQuantity", w: "w-sm", n: true, recalc: true },
        { f: "dUnitCost", l: "f.dUnitCost", w: "w-sm", n: true, recalc: true },
        ...ACCOUNT_COLS,
      ],
      amountLabel: "f.lineTotal", amount: (l) => num(l.dQuantity) * num(l.dUnitCost),
      newLine: (m) => ({ cUnique: String((m.lines || []).length + 1), dQuantity: "1" }),
      product: "cProductcode", // a line with a product and no GL account shows ⚠ (as the totals list it)
      recalcOnRemove: true,
    },
    // The TPS / TVQ are the server's (decision 0023): asked again when the supplier, the date, a product, a quantity,
    // a unit cost or the freight changes (or a line is removed), and calculated again when the PO is saved.
    totals: { sub: "dSubTotal", extras: ["dFreight", "dGST", "dPST"], total: "dTotalAmount", readonly: ["dGST", "dPST"], recalc: ["dFreight"], note: "common.taxAuto", warnings: "taxWarnings", noGL: "cProductcode" },
    recalc: (m) => api("purchase-orders/calc", { method: "POST", body: m }),
    recalcOnOpen: true, // an existing PO shows the taxes its next save stores (nothing is saved until then)
  },
  receptions: {
    stayAfterCreate: true, // after Create its form opens: check / post exist only once the reception is saved (an edit goes back to the list)
    api: "receptions", route: "/receptions", title: "rec.title", sub: "rec.subtitle", one: "rec.one", newTitle: "rec.new",
    // the card of a phone: its title, then these fields (docs/decisions/0032)
    cardFields: ["Fournisseur", "DateReception", "MontantTotal", "Statut"],
    id: (r) => r.NoReception, label: (r) => `${r.NoReception} — ${r.Fournisseur}`, sort: "DateReception", dir: "desc",
    filters: [
      { f: "lUnbilled", l: "f.lUnbilled", options: [["true", "common.yes"], ["false", "common.no"]] },
      { f: "lStockPosted", l: "f.lStockPosted", options: [["true", "common.yes"], ["false", "common.no"]] },
    ],
    columns: [
      { f: "NoReception", l: "f.NoReception" }, { f: "DateReception", l: "f.DateReception" }, { f: "NoBonCommande", l: "f.NoBonCommande" },
      { f: "CodeFournisseur", l: "f.CodeFournisseur" }, { f: "Fournisseur", l: "f.Fournisseur", wrap: true }, { f: "Statut", l: "f.Statut" },
      { f: "lineCount", l: "common.lineCount", num: true },
      { f: "MontantTotal", l: "f.MontantTotal", num: true, fmt: (v, r) => esc(money(v, r.Devise)) },
      { f: "lUnbilled", l: "f.lUnbilled", fmt: yesNo },
      { f: "lStockPosted", l: "f.lStockPosted", fmt: recBadge },
    ],
    locked: (m) => !!m.lStockPosted,
    badge: (m, isNew) => (isNew ? "" : recBadge(m.lStockPosted)),
    defaults: () => ({ COMPANY: "MA2", DateReception: localDate(), Statut: "Reçu", Entrepot: "ENT-01", Devise: "CAD", lUnbilled: true, Transport: "0.00", TPS: "0.00", TVQ: "0.00", lines: [] }),
    sections: [{ t: "common.general", fields: [
      { f: "NoReception", l: "f.NoReception", req: true, key: true, inputmode: "numeric" },
      { f: "DateReception", l: "f.DateReception", req: true, type: "date", recalc: true },
      { f: "NoBonCommande", l: "f.NoBonCommande", req: true, lookup: "po", lookupParams: (m) => ({ supplier: m.CodeFournisseur || "" }), onPick: recFill },
      { f: "Statut", l: "f.Statut", suggestions: ["Reçu", "En cours", "Partiellement reçu"] },
      { f: "CodeFournisseur", l: "f.CodeFournisseur", lookup: "suppliers", fill: "Fournisseur", recalc: true },
      { f: "Fournisseur", l: "f.Fournisseur" },
      { f: "Entrepot", l: "f.Entrepot", lookup: "warehouses" },
      { f: "ResponsableReception", l: "f.ResponsableReception" },
      { f: "Devise", l: "f.Devise", type: "select", options: CURRENCIES.map((c) => [c, c]), raw: true },
      { f: "dTauxChange", l: "f.dTauxChange", type: "number", help: "f.dTauxChange.help" },
      // set by the supplier invoices (decision 0024): read only, the server keeps it as it is on a save
      { f: "lUnbilled", l: "f.lUnbilled", type: "check", readonly: true, help: "f.rec.lUnbilled.help" },
      { f: "Commentaires", l: "f.Commentaires", type: "textarea", span: 4 },
      { f: "dStockPosted", l: "f.dStockPosted", readonly: true, show: (m) => !!m.lStockPosted },
      { f: "cStockPostedBy", l: "f.cStockPostedBy", readonly: true, show: (m) => !!m.lStockPosted },
    ] }],
    currency: (m) => m.Devise,
    actions: [
      { id: "check", l: "rec.check", show: (m, isNew) => !isNew && !m.lStockPosted, run: (m, ctx) => recSaveThen(m, ctx, "check") },
      { id: "post", l: "rec.post", perm: "post", show: (m, isNew) => !isNew && !m.lStockPosted, confirm: "rec.post.confirm", done: "rec.post.done",
        run: (m, ctx) => recSaveThen(m, ctx, "post") },
    ],
    panels: [recStock],
    lines: {
      help: "rec.lines.help",
      cols: [
        { f: "CodeArticle", l: "f.CodeArticle", w: "w-prod", recalc: true }, { f: "Description", l: "f.Description", w: "w-desc" },
        { f: "QuantiteCommandee", l: "f.QuantiteCommandee", w: "w-sm", n: true }, { f: "QuantiteRecue", l: "f.QuantiteRecue", w: "w-sm", n: true, recalc: true },
        { f: "PrixUnitaire", l: "f.PrixUnitaire", w: "w-sm", n: true, recalc: true },
        { f: "cSupplierLot", l: "f.rec.cSupplierLot", w: "w-md" }, { f: "cLot", l: "f.rec.cLot", w: "w-md", ph: "rec.auto" },
        { f: "dExpiry", l: "f.rec.dExpiry", w: "w-md", type: "date" },
        { f: "cLocation", l: "f.rec.cLocation", w: "w-md", lookup: "locations", lookupParams: (m) => ({ wh: m.Entrepot }) },
        { f: "cSerial", l: "f.rec.cSerial", w: "w-md" },
        ...ACCOUNT_COLS,
      ],
      amountLabel: "f.Montant", amount: (l) => num(l.QuantiteRecue) * num(l.PrixUnitaire),
      product: "CodeArticle", // a line with a product and no GL account shows ⚠ (as the totals list it)
      recalcOnRemove: true,
    },
    // The TPS / TVQ are the server's (decision 0023), as on the PO
    totals: { sub: "SousTotal", extras: ["Transport", "TPS", "TVQ"], total: "MontantTotal", readonly: ["TPS", "TVQ"], recalc: ["Transport"], note: "common.taxAuto", warnings: "taxWarnings", noGL: "CodeArticle" },
    recalc: (m) => api("receptions/calc", { method: "POST", body: m }),
    recalcOnOpen: true, // not when posted (locked)
  },
});

RES.users = {
  api: "users", route: "/admin/users", admin: true, title: "usr.title", sub: "usr.subtitle", one: "usr.one", newTitle: "usr.new",
  // the card of a phone: its title, then these fields (docs/decisions/0032)
  cardFields: ["name", "role", "active", "last_login"],
  id: (r) => r.id, label: (r) => `${r.username} — ${r.name}`, sort: "username",
  filters: [
    { f: "role", l: "f.role", lookup: "roles" },
    { f: "active", l: "f.active", options: [["true", "opt.active"], ["false", "opt.inactive"]] },
  ],
  columns: [
    { f: "username", l: "f.username" }, { f: "name", l: "f.userName", wrap: true }, { f: "email", l: "f.email" },
    { f: "role", l: "f.role", fmt: (v) => esc(roleName(v)) },
    { f: "lang", l: "f.lang", fmt: (v) => esc(String(v || "").toUpperCase()) },
    { f: "active", l: "f.active", fmt: (v) => `<span class="badge ${v ? "yes" : "no"}">${esc(t(v ? "opt.active" : "opt.inactive"))}</span>` },
    { f: "last_login", l: "f.lastLogin", fmt: (v) => esc(fmtDateTime(v)) },
    { f: "locked", l: "usr.locked", fmt: (v, r) => (v ? `<span class="badge no" title="${esc(t("usr.lockedUntil", { d: fmtDateTime(r.locked_until) }))}">${esc(t("usr.lockedBadge"))}</span>` : "") },
    // created by an Agent Key: no password until an administrator sets one (docs/decisions/0034)
    { f: "hasPassword", l: "usr.passwordCol", fmt: (v) => (v === false ? `<span class="badge warn">${esc(t("usr.noPasswordBadge"))}</span>` : "") },
  ],
  // locked after too many failed sign-ins (the server refuses it for a while): the administrator lets the user in
  actions: [
    { id: "unlock", l: "usr.unlock", primary: true, show: (m, isNew) => !isNew && m.locked, done: "usr.unlocked",
      run: (m, ctx) => api(ctx.path + "/unlock", { method: "POST", body: {} }) },
  ],
  panels: [
    { html: (m) => (m.locked ? `<div class="alert warn">${esc(t("usr.lockedNotice", { d: fmtDateTime(m.locked_until) }))}</div>` : "") },
    { html: (m) => (m.hasPassword === false ? `<div class="alert warn">${esc(t("usr.noPasswordNotice"))}</div>` : "") },
  ],
  defaults: () => ({ role: "USER", lang, active: true }),
  sections: [
    { t: "common.general", fields: [
      { f: "username", l: "f.username", req: true, key: true, autocomplete: "off" },
      { f: "name", l: "f.userName", req: true, span: 2 },
      { f: "email", l: "f.email", type: "email" },
      { f: "role", l: "f.role", req: true, lookup: "roles" },
      { f: "lang", l: "f.lang", type: "select", options: [["en", "English"], ["fr", "Français"]], raw: true },
      { f: "active", l: "opt.active", type: "check" },
    ] },
    { t: "usr.passwordSection", fields: [
      { f: "password", l: "f.password", type: "password", reqNew: true, help: "usr.passwordHelp" },
    ] },
  ],
};
