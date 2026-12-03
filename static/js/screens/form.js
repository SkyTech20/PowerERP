/* PowerERP: Generic form screen of a resource (create / edit). */
import { $, $$, api, decimalShown, enc, esc, isDecimalField, money, num, numOnly, sourceBadge, t, toast } from "../core.js";
import { bindDatalist, bindLookup, lookupOptions, lookupRows } from "../lookups.js";
import { decorateHelp, helpButton } from "../helpui.js";
import { canOn } from "../routes.js";
import { RES } from "../registry.js";
import { clearLookups, formTab, navGuard, prefill, returnTo, setFormTab, setPrefill, setReturnTo } from "../state.js";
import { listRoute, pageHead, tabLabel } from "../views.js";

// Where a successful Save goes (docs/decisions/0022): back to the list (home: the list, or the parent of a child),
// like Cancel and Delete; a resource whose next step exists only once created (stayAfterCreate: post, release,
// print, its Locations tab...) opens the new record's form after Create, and an edit of it goes back to the list.
export function afterSave(R, isNew) {
  return isNew && R.stayAfterCreate ? "record" : "home";
}

// A grid where the user already typed something: a line with one of `keys` filled. A fill from another record
// (onPick as a function: a supplier invoice from its PO) asks before replacing such lines.
export function hasTyped(lines, keys) {
  return (lines || []).some((ln) => (keys || []).some((k) => String(ln[k] == null ? "" : ln[k]).trim() !== ""));
}

// What a fill from another record (onPick as a function: { values, lines, empty }) does to the record. With lines
// coming back and lines already typed (`typed` fields), ask() is asked first: when the user keeps the lines typed,
// nothing of the record picked is applied and the field picked (`f`) gets back its value from before the pick
// (`before`), so the form does not show a PO whose lines it does not have. Returns { applied, empty }: empty, the
// text key to show when no line came back ("" for none).
export function applyFill(model, f, before, res, typed, ask) {
  if (!res) return { applied: false, empty: "" };
  const lines = res.lines && res.lines.length ? res.lines : null;
  if (lines && hasTyped(model.lines, typed) && !ask()) {
    model[f] = before == null ? "" : before;
    return { applied: false, empty: "" };
  }
  Object.assign(model, res.values || {});
  if (lines) model.lines = lines;
  return { applied: true, empty: lines ? "" : res.empty || "" };
}

// The lines of a reception filled from its PO (onPick "fillFromPo"): each PO line, received in full. Its GL account,
// cost center and project are not copied: the server's recalculation fills them from the PO line, then the product,
// leaving out what is no longer usable (an inactive account...: docs/decisions/0026)
export function receptionLinesFromPo(lines) {
  return (lines || []).map((l) => ({
    CodeArticle: l.cProductcode, Description: l.cProductDesc, QuantiteCommandee: l.dQuantity, QuantiteRecue: l.dQuantity, PrixUnitaire: l.dUnitCost,
  }));
}

// The lines with a product and no GL account (numbers from 1): the server leaves the GL empty when the product has
// none for this kind of line (decision 0026). glWarnings: the message under the totals (a warning: saving and
// posting still work), for totals.noGL (the product field of the lines) and the sales invoice's totals panel.
const blank = (v) => String(v == null ? "" : v).trim() === "";
export function linesWithoutGL(lines, productField) {
  return (lines || []).map((ln, i) => (!blank(ln[productField]) && blank(ln.cGL) ? i + 1 : 0)).filter(Boolean);
}
export function glWarnings(lines, productField) {
  const missing = productField ? linesWithoutGL(lines, productField) : [];
  return missing.length ? [t("common.noGL", { list: missing.join(", ") })] : [];
}

// The answer of a recalculation (R.recalc) with what the user typed while it was out put back: edits.fields are
// fields of the record, edits.lines [grid key, line, field] cells of a line; sent[key] holds the lines of each grid
// as they were sent (the answer's line i is the line sent at i). cur is the record as it is now.
// The cost center of a line is one value: a department or sub-department typed meanwhile puts both back, so the
// answer never pairs the user's CC1 with the CC2 the server filled (decision 0026).
const PAIRED = { cCC1: ["cCC1", "cCC2"], cCC2: ["cCC1", "cCC2"] };
export function mergeEdits(res, cur, edits, sent) {
  edits.fields.forEach((f) => { res[f] = cur[f]; });
  edits.lines.forEach(([key, ln, f]) => {
    const i = (sent[key] || []).indexOf(ln);
    if (i >= 0 && Array.isArray(res[key]) && res[key][i]) (PAIRED[f] || [f]).forEach((x) => { res[key][i][x] = ln[x]; });
  });
  return res;
}

// The focus across a redraw (render() after a recalculation): focusKey(el) says which field had it, by what the
// form draws again the same way (a line cell: grid key + line index + data-lf, or the panel of a grid with a detail;
// a field or a total: data-f; else its id), with its selection; focusSelector(key) finds that field again in the new
// form. null: nothing to restore.
export function focusKey(el) {
  if (!el || !el.dataset) return null;
  const up = (sel) => (el.closest ? el.closest(sel) : null);
  const sel = { start: el.selectionStart == null ? null : el.selectionStart, end: el.selectionEnd == null ? null : el.selectionEnd };
  if (el.dataset.lf) {
    const grid = up("[data-grid]");
    const tr = up("tr[data-line]");
    if (!grid || (!tr && !up("[data-panel]"))) return null;
    return { grid: grid.dataset.grid, line: tr ? tr.dataset.line : null, lf: el.dataset.lf, ...sel };
  }
  if (el.dataset.f) return { f: el.dataset.f, totals: !!up("#totals"), ...sel };
  if (el.id) return { id: el.id, ...sel };
  return null;
}

export function focusSelector(key) {
  if (!key) return null;
  const q = (v) => String(v).replace(/["\\]/g, "\\$&");
  if (key.lf) {
    const where = key.line == null ? "[data-panel]" : `tr[data-line="${q(key.line)}"]`;
    return `[data-grid="${q(key.grid)}"] ${where} [data-lf="${q(key.lf)}"]`;
  }
  if (key.f) return `${key.totals ? "#totals" : "#form"} [data-f="${q(key.f)}"]`;
  return `[id="${q(key.id)}"]`;
}

// fd.fillBlank (a list of fields, or a function of the record giving it): the fields of the lookup row picked that
// fill the form when they are empty, e.g. the expiry and serial of a lot picked. A value the user typed is kept; a
// value the previous pick filled (prev: field -> value it filled, kept by the form for the field) is replaced by
// the new row's, or cleared when the new row has none. No row (the code cleared, or typed past the one picked: not a
// code of the list) clears only what the previous pick filled. Returns the fields changed; prev is updated.
export function fillBlanks(model, row, fields, prev = {}) {
  const done = [];
  if (!fields) return done;
  row = row || {};
  for (const f of fields) {
    const cur = model[f] == null ? "" : String(model[f]).trim();
    const ours = cur !== "" && f in prev && String(prev[f]) === cur;
    if (cur !== "" && !ours) { delete prev[f]; continue; } // typed by the user: kept
    const v = row[f] == null ? "" : String(row[f]);
    if (v === cur) continue;
    model[f] = v;
    done.push(f);
    if (v) prev[f] = v; else delete prev[f];
  }
  return done;
}
export const fillFields = (fd, model) => (typeof fd.fillBlank === "function" ? fd.fillBlank(model) : fd.fillBlank);
// A field a pick filled that fd.fillBlank no longer lists (e.g. the serial of a lot, once the movement brings stock in)
// is cleared when it still holds that value (a value typed since is kept). Returns the fields cleared; prev is updated.
export function dropFills(model, fields, prev) {
  const done = [];
  for (const f of Object.keys(prev)) {
    if ((fields || []).includes(f)) continue;
    if (String(model[f] == null ? "" : model[f]).trim() === String(prev[f])) { model[f] = ""; done.push(f); }
    delete prev[f];
  }
  return done;
}

// The tab a form opens on (R.formTabs): the one the screen that opened it asked for (setFormTab), else the record's own
// (R.defaultTab(model), e.g. the shop floor of a production order in progress), else the first. null: no tabs.
export function initialTab(R, asked, model) {
  if (!R.formTabs) return null;
  const known = (k) => R.formTabs.some(([x]) => x === k);
  if (asked && known(asked)) return asked;
  const own = model && R.defaultTab ? R.defaultTab(model) : null;
  return own && known(own) ? own : R.formTabs[0][0];
}

// fd.free may be a function of the record: a typed code is allowed only in some cases (e.g. the lot of a movement
// that brings stock in), else the user picks from the list
export const isFree = (fd, model) => (typeof fd.free === "function" ? !!fd.free(model) : !!fd.free);

// ---------- Generic form
// Field options: req, reqNew, key (read-only once saved), readonly, type (text | number | date | select | check |
// textarea | password | email), lookup (+ fill, fillBlank (see fillBlanks), free (true or a function of the record: a
// text input with the list as suggestions; the lists that depend on it follow when it is left, not at each key),
// pickInto(row, model) -> true when it changed the record (the row picked, or the row of a new record's default, sets
// other values of the record; the form is drawn again only then; a value given by the screen that opened the form
// (prefill) does not run it until it is picked again; not for a field whose onPick is async: the redraw would come
// before its answer), lookupParams(model, line), onPick: "fillFromPo", or a function
// (code, model) -> Promise of { values, lines, empty } | null that fills the form from the record picked: values are
// set, lines replace the lines (after a confirmation when R.lines.typed fields were typed), empty: the text key shown
// when no line comes back; then R.recalc), show(model, isNew), rerender (redraw on change),
// fmt(value) (how a read-only value is shown). R.defaultTab(model): the tab a saved record opens on (see initialTab).
// Resource options: parent(model) (the route that Back / Cancel / Delete go to, e.g. a location's warehouse; else
// R.route; parentTab: the tab of the parent's form to open, parentLabel(model): its name in the crumbs), lines (recalcOnRemove: R.recalc after a line is removed), grids (other child lists: [{ key, title, help, cols, newLine, show, tab }]), totals ({ sub, extras, total, readonly: extras only shown (calculated by the server), recalc: extras whose change calls R.recalc, note: key of a help text under them, warnings: field of the record with the warnings of the server's calculation }), recalcOnOpen (R.recalc once when a saved, editable record opens; true or a function of the record),
// a line column's ph (placeholder text key), a line column's fmt(value, line, model) -> HTML (a value calculated by the
// server, shown and never typed: e.g. the match of a supplier invoice line), lines.minWidth (px: a wide grid scrolls instead of squeezing its columns), locked(model, isNew), actions (a field's readonly and a line column's show can be functions of the record), panel { html(model), bind(model, { path, live(), reload(record) -> drawn (bool), error(e), action(id) }), tab, onNew } and panels (more of them); stayAfterCreate (afterSave: open the record after Create instead of going back to the list).
// warnings(model) -> Promise of { field: message }: shown under those fields (not errors: saving still decides),
// checked again on every change of the form (e.g. a product unit with no conversion to its stock unit).
// recalc(model, { path, field, line }) -> Promise of the model calculated by the server: called when a field or a
// line column marked recalc: true changes (e.g. the prices and taxes of a sales invoice); its errors are shown.
// A grid with a detail (G.detail) is shown as a list of its lines (G.cols: what a line shows, with fmt) and a panel
// to edit the selected one: detail { sections(line, model) -> [{ t, help, fields }], order(lines) -> indexes,
// group(line, model) -> heading, errorAt(detail, lines, code) -> { i, f }, focus }; fields are field options
// (rerender: redraw the panel when it changes, int).
export function formView(key, id) {
  const R = RES[key];
  const isNew = id == null;
  let model = null;
  let errors = {};
  let missing = false;
  let locked = false;
  // R.formTabs: sections shown as tabs; the screen that opened the form may ask for one (setFormTab)
  const askedTab = formTab;
  let activeTab = initialTab(R, askedTab, null);
  setFormTab(null);
  // opened from another screen (setReturnTo): Back / Cancel / Save / Delete go back there, on its tab
  const opener = returnTo && returnTo.key === key ? returnTo : null;
  setReturnTo(null);
  const homeTab = opener ? opener.tab : R.parentTab;
  let refreshers = []; // lookups whose list depends on other fields
  const pickFills = {}; // field with fillBlank -> { field: value its last pick filled } (fillBlanks)
  const picked = {}; // grid with a detail -> index of the line shown in its panel
  let lineError = null; // { key, i, f, code }: the line (and its field) refused on save
  clearLookups();
  const live = navGuard(); // false once the user has moved to another screen: nothing is drawn any more
  let openRecalcDone = false; // R.recalcOnOpen: asked once, at the first drawing of the record
  let busy = false; // a save or a delete is out: its buttons are disabled, a second click does nothing
  // While a recalculation is out: what the user changes meanwhile (merged into its answer, see mergeEdits)
  let pending = null;
  const touch = (f) => { if (pending) pending.fields.add(f); };
  const touchLine = (key, ln, f) => { if (pending) pending.lines.push([key, ln, f]); };
  const touchRows = () => { if (pending) pending.rows = true; };

  const cur = () => (R.currency ? R.currency(model) : "CAD");
  // where Back / Cancel / Save / Delete go: the screen that opened the form, the parent of a child, or the list
  const home = () => (opener && opener.route) || (R.parent && model && R.parent(model)) || listRoute(R);
  // The key fields of the record from its address (cWarehouse, cCode of a location): Back of a record not found
  // still goes to its parent (the location's warehouse)
  const keyModel = () => {
    const parts = String(id == null ? "" : id).split("/");
    const keys = R.sections.flatMap((s) => s.fields).filter((fd) => fd.key);
    return Object.fromEntries(keys.map((fd, i) => [fd.f, parts[i] || ""]));
  };
  const visible = (fd) => !fd.show || fd.show(model, isNew);

  function fieldHtml(fd) {
    if (!visible(fd)) return "";
    const v = model[fd.f];
    const ro = locked || (typeof fd.readonly === "function" ? fd.readonly(model) : fd.readonly) || (fd.key && !isNew);
    const required = !locked && (fd.req || (fd.reqNew && isNew));
    const label = `<label for="f-${fd.f}">${esc(t(fd.l))}${required ? '<span class="req">*</span>' : ""}</label>`;
    const err = errors[fd.f] ? `<span class="err">${esc(t("err." + errors[fd.f]))}</span>` : "";
    const help = fd.help ? `<span class="help">${esc(t(fd.help))}</span>` : "";
    const cls = `field ${fd.span === 4 ? "span-4" : fd.span >= 2 ? "span-2" : ""} ${errors[fd.f] ? "invalid" : ""}`;
    if (fd.type === "check") {
      return `<div class="${cls}"><label class="check"><input type="checkbox" id="f-${fd.f}" data-f="${fd.f}" ${v ? "checked" : ""} ${ro ? "disabled" : ""}> ${esc(t(fd.l))}</label>${help}${err}</div>`;
    }
    let input;
    const blank = (x) => (x == null ? "" : String(x));
    if (fd.lookup && isFree(fd, model) && !ro) {
      // a code typed freely, with the codes already used as suggestions (e.g. payment terms)
      input = `<input type="text" id="f-${fd.f}" data-f="${fd.f}" value="${esc(v)}" list="dl-${fd.f}" autocomplete="off"><datalist id="dl-${fd.f}"></datalist>`;
    } else if (fd.lookup && !ro) {
      input = `<select id="f-${fd.f}" data-f="${fd.f}">${lookupOptions([], v)}</select>`;
    } else if (fd.suggestions && !ro) {
      const opts = ["", ...fd.suggestions, ...(blank(v) && !fd.suggestions.includes(blank(v)) ? [blank(v)] : [])];
      input = `<select id="f-${fd.f}" data-f="${fd.f}">${opts.map((o) => `<option value="${esc(o)}" ${blank(v) === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    } else if (fd.type === "select") {
      input = `<select id="f-${fd.f}" data-f="${fd.f}" ${ro ? "disabled" : ""}>${fd.options.map(([ov, ol]) => `<option value="${esc(ov)}" ${String(v == null ? "" : v) === ov ? "selected" : ""}>${esc(fd.raw ? ol : t(ol))}</option>`).join("")}</select>`;
    } else if (fd.type === "textarea") {
      input = `<textarea id="f-${fd.f}" data-f="${fd.f}" ${ro ? "readonly" : ""}>${esc(v)}</textarea>`;
    } else {
      const type = ["date", "time", "password", "email"].includes(fd.type) ? fd.type : "text";
      const auto = fd.type === "password" ? 'autocomplete="new-password"' : fd.autocomplete ? `autocomplete="${fd.autocomplete}"` : "";
      const mode = fd.type === "number" ? 'inputmode="decimal" style="text-align:right"' : fd.inputmode ? `inputmode="${fd.inputmode}"` : "";
      // fmt: how a read-only value is shown (e.g. a date and time); a decimal field with its decimals (decimalShown)
      const shown = ro && fd.fmt ? fd.fmt(v) : fd.type === "number" && !fd.int && isDecimalField(fd.f) ? decimalShown(v) : v;
      input = `<input type="${type}" id="f-${fd.f}" data-f="${fd.f}" value="${esc(shown)}" ${ro ? "readonly" : ""} ${auto} ${mode}>`;
    }
    const warn = R.warnings ? `<span class="warn" data-warn="${fd.f}" hidden></span>` : "";
    return `<div class="${cls}">${label}${input}${help}${warn}${err}</div>`;
  }

  // The warnings of the resource, under their fields; an older answer that comes back late is ignored
  let warnSeq = 0;
  function showWarnings() {
    if (!R.warnings || locked) return;
    const seq = ++warnSeq;
    Promise.resolve(R.warnings(model)).then((w) => {
      if (seq !== warnSeq || !live()) return;
      $$("[data-warn]").forEach((el) => {
        const msg = (w || {})[el.dataset.warn] || "";
        el.textContent = msg ? "⚠ " + msg : "";
        el.hidden = !msg;
      });
    }).catch(() => {});
  }

  function lineCell(c, ln) {
    if (c.fmt) return `<span class="cell-calc" data-cell="${c.f}">${c.fmt(ln[c.f], ln, model)}</span>`;
    const ro = locked || c.ro;
    const aria = `aria-label="${esc(c.raw ? c.l : t(c.l))}"`;
    if (c.type === "check") return `<input type="checkbox" data-lf="${c.f}" ${ln[c.f] ? "checked" : ""} ${ro ? "disabled" : ""} ${aria}>`;
    if (c.type === "select") {
      return `<select data-lf="${c.f}" ${ro ? "disabled" : ""} ${aria}>${c.options.map(([ov, ol]) => `<option value="${esc(ov)}" ${String(ln[c.f] == null ? "" : ln[c.f]) === ov ? "selected" : ""}>${esc(c.rawOpt ? ol : t(ol))}</option>`).join("")}</select>`;
    }
    if (c.lookup && !ro) return `<select data-lf="${c.f}" data-lookup="${c.lookup}" ${aria}>${lookupOptions([], ln[c.f])}</select>`;
    return `<input type="${c.type === "date" || c.type === "time" ? c.type : "text"}" data-lf="${c.f}" value="${esc(c.n && isDecimalField(c.f) ? decimalShown(ln[c.f]) : ln[c.f])}" ${c.n ? 'inputmode="decimal" data-num="1" style="text-align:right"' : ""} ${c.ph && !ro ? `placeholder="${esc(t(c.ph))}"` : ""} ${ro ? "readonly" : ""} ${aria}>`;
  }

  // A field of the line shown in the panel of a grid with a detail
  function detailFieldHtml(key, fd, ln, i) {
    const v = ln[fd.f];
    const ro = locked || fd.readonly;
    const id = `d-${key}-${fd.f}`;
    const bad = lineError && lineError.key === key && lineError.i === i && lineError.f === fd.f;
    const label = `<label for="${id}">${esc(t(fd.l))}${fd.req && !locked ? '<span class="req">*</span>' : ""}</label>`;
    const err = bad ? `<span class="err">${esc(t("err." + lineError.code))}</span>` : "";
    const help = fd.help ? `<span class="help">${esc(t(fd.help))}</span>` : "";
    const cls = `field ${fd.span === 4 ? "span-4" : fd.span >= 2 ? "span-2" : ""} ${bad ? "invalid" : ""}`;
    if (fd.type === "check") {
      return `<div class="${cls}"><label class="check"><input type="checkbox" id="${id}" data-lf="${fd.f}" ${v ? "checked" : ""} ${ro ? "disabled" : ""}> ${esc(t(fd.l))}</label>${help}${err}</div>`;
    }
    let input;
    if (fd.type === "select") {
      const cur = String(v == null ? "" : v);
      const known = fd.options.some(([ov]) => ov === cur);
      const label = ([ov, ol]) => (fd.raw || !known && ov === cur ? ol : t(ol)); // a value not in the list is shown as is
      const options = known ? fd.options : [...fd.options, [cur, cur]];
      input = `<select id="${id}" data-lf="${fd.f}" ${ro ? "disabled" : ""}>${options.map((o) => `<option value="${esc(o[0])}" ${cur === o[0] ? "selected" : ""}>${esc(label(o))}</option>`).join("")}</select>`;
    } else if (fd.type === "textarea") {
      input = `<textarea id="${id}" data-lf="${fd.f}" rows="2" ${ro ? "readonly" : ""}>${esc(v)}</textarea>`;
    } else {
      const mode = fd.type === "number" ? 'inputmode="decimal" data-num="1" style="text-align:right"' : "";
      const shown = fd.type === "number" && !fd.int && isDecimalField(fd.f) ? decimalShown(v) : v;
      input = `<input type="text" id="${id}" data-lf="${fd.f}" value="${esc(shown)}" ${ro ? "readonly" : ""} ${mode}>`;
    }
    return `<div class="${cls}">${label}${input}${help}${err}</div>`;
  }

  // What a line of a grid with a detail shows in its list
  const detailLabel = (L, ln) => L.cols.map((c) => `<span class="dl-${c.f}">${esc(c.fmt ? c.fmt(ln[c.f], ln, model) : ln[c.f])}</span>`).join(" ");

  // A grid with a detail: the list of its lines (grouped, in order) and the panel of the selected line
  function detailHtml(L, key) {
    const D = L.detail;
    const rows = model[key] || [];
    if (picked[key] == null || picked[key] >= rows.length) picked[key] = rows.length ? (D.order ? D.order(rows)[0] : 0) : -1;
    const sel = picked[key];
    const order = D.order ? D.order(rows) : rows.map((_, i) => i);
    let lastGroup = null;
    const list = order.map((i) => {
      const ln = rows[i];
      const g = D.group ? D.group(ln, model) : null;
      const head = g != null && g !== lastGroup ? `<div class="dl-group">${esc(g)}</div>` : "";
      lastGroup = g;
      const bad = lineError && lineError.key === key && lineError.i === i;
      return `${head}<div class="dl-row ${i === sel ? "active" : ""} ${bad ? "invalid" : ""}" data-pick="${i}" role="button" tabindex="0" aria-pressed="${i === sel}">
        <span class="dl-label">${detailLabel(L, ln)}</span>
        ${locked ? "" : `<button type="button" class="link-btn" data-remove="${i}" title="${esc(t("common.removeLine"))}">✕</button>`}</div>`;
    }).join("");
    const addBtn = locked ? "" : `<button type="button" class="btn small" data-add style="margin-left:auto">＋ ${esc(t(D.addLabel || "common.addLine"))}</button>`;
    const panel = sel < 0 ? "" : D.sections(rows[sel], model).filter((s) => s.fields.length || s.help).map((s) => {
      const fields = s.fields.map((fd) => detailFieldHtml(key, fd, rows[sel], sel)).join("");
      return `<div class="dl-section"><h3>${esc(t(s.t))}</h3>${s.help ? `<p class="help muted section-help">${esc(t(s.help))}</p>` : ""}${fields ? `<div class="form-grid">${fields}</div>` : ""}</div>`;
    }).join("");
    return `<div class="card" data-grid="${key}" data-detail="1"><div class="card-head"><h2>${esc(t(L.title || "common.lines"))}</h2>${L.help ? `<span class="help muted">${esc(t(L.help))}</span>` : ""}${addBtn}</div>
      ${rows.length ? `<div class="detail-grid"><div class="dl-list">${list}</div><div class="dl-panel" data-panel>${panel}</div></div>` : `<div class="empty">${esc(t("common.noLines"))}</div>`}</div>`;
  }

  // A grid of child lines: R.lines (model.lines, with amounts and totals) or one of R.grids (model[G.key]).
  function linesHtml(L = R.lines, key = "lines") {
    if (L.detail) return detailHtml(L, key);
    const rows = model[key] || [];
    const amount = key === "lines" && L.amount;
    const cols = L.cols.filter((c) => !c.show || c.show(model)); // a column can depend on the record (show)
    const head = cols.map((c) => `<th class="${c.n ? "num" : ""}" data-col="${c.f}">${esc(c.raw ? c.l : t(c.l))}</th>`).join("")
      + (amount ? `<th class="num">${esc(t(L.amountLabel))}</th>` : "") + (locked ? "" : "<th></th>");
    const body = rows.map((ln, i) => `<tr data-line="${i}" class="${L.rowClass ? L.rowClass(ln) : ""}">${cols.map((c) => `<td class="${c.w}">${lineCell(c, ln)}</td>`).join("")}
      ${amount ? `<td class="num" data-amount>${esc(money(L.amount(ln), cur()))}</td>` : ""}
      ${locked ? "" : `<td><button type="button" class="link-btn" data-remove="${i}" title="${esc(t("common.removeLine"))}">✕</button></td>`}</tr>`).join("");
    const addBtn = locked ? "" : `<button type="button" class="btn small" ${key === "lines" ? 'id="addLine"' : ""} data-add style="margin-left:auto">＋ ${esc(t("common.addLine"))}</button>`;
    const help = L.helpOf ? L.helpOf(model) : L.help;
    return `<div class="card" data-grid="${key}"><div class="card-head"><h2>${esc(t(L.title || "common.lines"))}</h2>${help ? `<span class="help muted">${esc(t(help))}</span>` : ""}${addBtn}</div>
      <div class="table-wrap"><table class="grid lines" ${L.minWidth || cols.length > 8 ? `style="min-width:${L.minWidth || cols.length * 115}px"` : ""}><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
      ${rows.length ? "" : `<div class="empty">${esc(t("common.noLines"))}</div>`}</div>
      ${key === "lines" && R.totals ? '<div class="totals" id="totals"></div>' : ""}</div>`;
  }

  function totalsFigures() {
    const sub = (model.lines || []).reduce((s, l) => s + R.lines.amount(l), 0);
    return { sub, total: sub + R.totals.extras.reduce((s, f) => s + num(model[f]), 0) };
  }

  // The warnings of the server's calculation (totals.warnings: the field of the record that holds them, e.g. a tax
  // without a rate at the date: not charged), then the lines without a GL account (totals.noGL: their product field)
  function totalsWarnHtml() {
    const p = (m) => `<p class="help warn">${esc(m)}</p>`;
    const gl = glWarnings(model.lines, R.totals.noGL).map(p).join("");
    // a function: the messages to show, already translated (e.g. the taxes of a supplier invoice typed by hand)
    if (typeof R.totals.warnings === "function") return (R.totals.warnings(model) || []).map(p).join("") + gl;
    const w = R.totals.warnings && model[R.totals.warnings];
    return (Array.isArray(w) && w.length ? p(t("common.taxWarnings", { list: w.join(", ") })) : "") + gl;
  }

  function totalsHtml() {
    const T = R.totals;
    const shownOnly = (f) => (T.readonly || []).includes(f); // calculated by the server (the taxes of a PO)
    const { sub, total } = totalsFigures();
    // the field being typed in keeps its text, the others show their decimals
    const typing = document.activeElement && document.activeElement.id;
    const shown = (f) => (typing === "t-" + f ? model[f] : decimalShown(model[f]));
    return `<table><tr><td>${esc(t("f." + T.sub))}</td><td data-total-sub>${esc(money(sub, cur()))}</td></tr>
      ${T.extras.map((f) => `<tr><td><label for="t-${f}">${esc(t("f." + f))}</label></td><td><input type="text" id="t-${f}" data-f="${f}" inputmode="decimal" value="${esc(shown(f))}" ${shownOnly(f) ? "readonly" : ""}></td></tr>`).join("")}
      <tr class="grand"><td>${esc(t("f." + T.total))}</td><td data-total-grand>${esc(money(total, cur()))}</td></tr></table>
      <div data-total-warn>${totalsWarnHtml()}</div>
      ${T.note ? `<p class="help tax-note">${esc(t(T.note))}</p>` : ""}`;
  }

  // The amounts and totals after a key typed: updated in place. The totals' inputs are never replaced here, so the
  // one being typed in keeps its focus, its caret and its value at focus: its change event (formatDecimal, recalc of
  // the freight) fires when it is left, in every browser, and Tab moves on to the next field.
  function refreshAmounts() {
    if (!R.lines) return;
    if (R.lines.amount) {
      $$('[data-grid="lines"] tr[data-line]').forEach((tr) => {
        const ln = model.lines[+tr.dataset.line];
        $("[data-amount]", tr).textContent = money(R.lines.amount(ln), cur());
      });
    }
    const totals = $("#totals");
    if (!totals) return;
    if (!$("[data-total-grand]", totals)) { // not drawn yet
      totals.innerHTML = totalsHtml();
      bindTotals();
      decorateHelp(R);
      return;
    }
    const { sub, total } = totalsFigures();
    $("[data-total-sub]", totals).textContent = money(sub, cur());
    $("[data-total-grand]", totals).textContent = money(total, cur());
    $$("input[data-f]", totals).forEach((el) => {
      if (el !== document.activeElement) el.value = decimalShown(model[el.dataset.f]);
    });
    $("[data-total-warn]", totals).innerHTML = totalsWarnHtml();
  }

  function bindTotals() {
    $$("#totals input[data-f]").forEach((el) => {
      const save = () => { model[el.dataset.f] = numOnly(el); touch(el.dataset.f); refreshAmounts(); };
      el.addEventListener("input", save);
      // leaving the field: the same number, only shown with its decimals; the totals are not drawn again here
      // (that would replace the field while the focus moves on to the next one). A total the server's calculation
      // depends on (totals.recalc: the freight of a PO, for its taxes) asks for it. The input is never replaced
      // while it has the focus (refreshAmounts updates in place), so this change event does fire.
      el.addEventListener("change", () => {
        formatDecimal(el, () => { model[el.dataset.f] = numOnly(el); touch(el.dataset.f); });
        if ((R.totals.recalc || []).includes(el.dataset.f)) recalc(el.dataset.f, null);
      });
    });
  }

  async function fillFromPo(po) {
    if (!po) return;
    try {
      const p = await api("purchase-orders/" + enc(po));
      if (!live()) return;
      if (!model.CodeFournisseur) { model.CodeFournisseur = p.cSupplierCode; model.Fournisseur = p.cSupplierName; }
      if (!(model.lines || []).some((l) => l.CodeArticle || l.Description)) {
        model.lines = receptionLinesFromPo(p.lines);
      }
      render();
      recalc("NoBonCommande", null); // the server's taxes of the lines just filled in
    } catch (e) { /* unknown PO: leave the form as typed */ }
  }

  // fd.onPick as a function: the record picked fills the form (see the field options above and applyFill: kept
  // lines put the field back to `before`, its value before the pick); then the server calculates it again (R.recalc),
  // also when nothing came back (e.g. the PO was cleared: no match any more)
  async function fillFrom(fd, code, before) {
    let res = null;
    try { res = await fd.onPick(code, model); } catch (e) { if (live()) showError(e); return; }
    if (!live()) return;
    if (res) {
      const done = applyFill(model, fd.f, before, res, R.lines && R.lines.typed, () => confirm(t("common.replaceLines")));
      // declined: the field is back to its value, so it is no longer an edit made during a recalculation
      if (!done.applied && pending) pending.fields.delete(fd.f);
      if (done.empty) toast(t(done.empty));
      render();
    }
    recalc(fd.f, null);
  }

  function render() {
    if (!live()) return; // an answer that arrived once the user had moved to another screen
    if (missing) {
      const back = (opener && opener.route) || (R.parent && R.parent(keyModel())) || listRoute(R);
      $("#view").innerHTML = pageHead(t(R.one), "", `<a class="btn" href="#${back}" data-home>← ${esc(t("common.back"))}</a>`) + `<div class="card"><div class="empty">${esc(t("common.notFound"))}</div></div>`;
      if (homeTab) $$("[data-home]").forEach((a) => a.addEventListener("click", () => setFormTab(homeTab)));
      return;
    }
    // what a pick filled that its field no longer fills (e.g. the type changed): cleared before it is drawn
    R.sections.flatMap((s) => s.fields).forEach((fd) => {
      if (fd.fillBlank && pickFills[fd.f]) dropFills(model, fillFields(fd, model), pickFills[fd.f]).forEach(touch);
    });
    // read-only: the record says so (e.g. a posted invoice), or the role may not change it
    locked = !!(R.locked && R.locked(model, isNew)) || (!isNew && !canOn(R, "edit"));
    const title = isNew ? t(R.newTitle) : `${t(R.oneOf ? R.oneOf(model) : R.one)} ${R.label(model)}`;
    const crumbs = R.parent && R.parentLabel
      ? `<a href="#${listRoute(R)}">${esc(t(R.title))}</a> / <a href="#${home()}" data-home>${esc(R.parentLabel(model))}</a>${R.tabset ? " / " + esc(tabLabel(R)) : ""}`
      : `<a href="#${listRoute(R)}">${esc(t(R.title))}</a>${R.tabset ? " / " + esc(tabLabel(R)) : ""}`;
    // a.perm: the action of the role it needs (post, print, approve…); without it the button is not shown
    const extra = (R.actions || []).filter((a) => (!a.show || a.show(model, isNew)) && (!a.perm || canOn(R, a.perm)))
      .map((a) => `<button class="btn ${a.primary ? "primary" : ""}" data-action="${a.id}" ${busy ? "disabled" : ""}>${esc(t(a.l))}</button>`).join("");
    const actions = helpButton(R) + (locked
      ? `<a class="btn" href="#${home()}" data-home>← ${esc(t("common.back"))}</a>${extra}`
      : `<a class="btn" href="#${home()}" data-home>${esc(t("common.cancel"))}</a>
      ${isNew || R.noDelete || !canOn(R, "delete") ? "" : `<button class="btn danger" id="deleteBtn" ${busy ? "disabled" : ""}>${esc(t("common.delete"))}</button>`}
      ${extra}<button class="btn primary" id="saveBtn" ${busy ? "disabled" : ""}>${esc(t("common.save"))}</button>`);
    const badge = R.badge ? R.badge(model, isNew) : (!isNew && model.cSource ? sourceBadge(model.cSource) : "");
    // Tabs: each section / the lines / the panel says its tab; the tab with an error is opened
    const tabOf = (x) => (R.formTabs ? x.tab || R.formTabs[0][0] : null);
    const wrap = (tab, html) => (R.formTabs && html ? `<div class="ftab" data-tab="${tab}" ${tab === activeTab ? "" : "hidden"}>${html}</div>` : html);
    const tabHasError = (k) => R.sections.some((s) => tabOf(s) === k && s.fields.some((fd) => errors[fd.f]));
    if (R.formTabs && Object.keys(errors).length) {
      const bad = R.sections.find((s) => s.fields.some((fd) => errors[fd.f]));
      const badGrid = (R.grids || []).find((G) => errors[G.key]);
      if (bad) activeTab = tabOf(bad); else if (errors.lines && R.lines) activeTab = tabOf(R.lines); else if (badGrid) activeTab = tabOf(badGrid);
    }
    const sections = R.sections.map((s, i) => {
      const fields = s.fields.map(fieldHtml).join("");
      if (!fields) return "";
      return wrap(tabOf(s), `<div class="card"><div class="card-head"><h2>${esc(t(s.t))}</h2>${i === 0 ? badge : ""}</div>
        <div class="card-body">${s.help ? `<p class="help muted section-help">${esc(t(s.help))}</p>` : ""}<div class="form-grid">${fields}</div></div></div>`);
    }).join("");
    const lines = (R.lines && (!R.lines.show || R.lines.show(model, isNew)) ? wrap(tabOf(R.lines), linesHtml()) : "")
      + (R.grids || []).filter((G) => !G.show || G.show(model, isNew)).map((G) => wrap(tabOf(G), linesHtml(G, G.key))).join("");
    const panelList = [R.panel, ...(R.panels || [])].filter(Boolean);
    const shownPanels = panelList.filter((P) => !isNew || P.onNew);
    const panel = shownPanels.map((P) => wrap(tabOf(P), P.html(model))).join("");
    const present = (sections + lines + panel).match(/data-tab="[^"]+"/g) || [];
    if (R.formTabs && present.length && !present.includes(`data-tab="${activeTab}"`)) activeTab = R.formTabs[0][0];
    const tabBar = R.formTabs ? `<div class="tabs form-tabs" role="tablist">${R.formTabs.filter(([k]) => present.includes(`data-tab="${k}"`))
      .map(([k, l]) => `<a href="#" role="tab" data-ftab="${k}" class="${k === activeTab ? "active" : ""}">${esc(t(l))}${tabHasError(k) ? ' <span class="req">●</span>' : ""}</a>`).join("")}</div>` : "";
    $("#view").innerHTML = pageHead(title, R.sub2 ? R.sub2(model, isNew) : "", actions, crumbs)
      + tabBar + `<form id="form" novalidate>${sections}${lines}</form>${panel}`;
    if (homeTab) $$("[data-home]").forEach((a) => a.addEventListener("click", () => setFormTab(homeTab)));
    $$("[data-ftab]").forEach((a) => a.addEventListener("click", (e) => {
      e.preventDefault();
      activeTab = a.dataset.ftab;
      $$("[data-ftab]").forEach((x) => x.classList.toggle("active", x === a));
      $$(".ftab").forEach((d) => { d.hidden = d.dataset.tab !== activeTab; });
    }));
    if ($("#totals")) { $("#totals").innerHTML = totalsHtml(); bindTotals(); }
    bind();
    // a panel's bind gets the record and what it may do: its API path, show the record the server sent back, show an error
    // reload(res): false (nothing drawn) when the user has moved to another screen meanwhile (decision 0016), else true;
    // the panel shows its success message only on true. live(): is the screen still the one on view.
    // action(id): runs the action of R.actions with that id (its confirm and done toast), when shown and allowed
    const panelCtx = {
      path: isNew ? null : apiPath(),
      live,
      reload: (res) => { if (!live()) return false; model = res; render(); return true; },
      error: (e) => { if (live()) showError(e); },
      action: (id) => runAction(shownAction(id)),
    };
    shownPanels.forEach((P) => P.bind && P.bind(model, panelCtx));
    decorateHelp(R);
    // R.recalcOnOpen: a saved record that can be edited shows, once opened, what a save would store (the taxes of a
    // PO calculated again); nothing is saved until Save. Not for a new, locked or read-only record.
    if (!openRecalcDone) {
      openRecalcDone = true;
      // recalcOnOpen may be a function of the record (e.g. not for a posted invoice: it shows what was saved)
      const onOpen = typeof R.recalcOnOpen === "function" ? R.recalcOnOpen(model) : R.recalcOnOpen;
      if (onOpen && R.recalc && !isNew && !locked) recalc(null, null);
    }
  }

  // A decimal input left (change): shown with its decimals (decimalShown) and saved as shown, before the other
  // change handlers (recalc, rerender) run
  function formatDecimal(el, save) {
    const shown = decimalShown(el.value);
    if (shown === el.value) return;
    el.value = shown;
    save();
  }

  function bind() {
    refreshers = [];
    const refresh = () => refreshers.forEach((f) => f());
    const allFields = R.sections.flatMap((s) => s.fields);
    allFields.forEach((fd) => {
      if (!visible(fd)) return; // a hidden field may share its name with a visible one (e.g. a lookup per type)
      const el = $(`[data-f="${fd.f}"]`, $("#form"));
      if (!el) return;
      const free = fd.lookup && isFree(fd, model);
      // a code typed freely: the lists that depend on it are asked again when it is left, not at each key
      const typedCode = free && el.tagName === "INPUT";
      const update = () => {
        model[fd.f] = fd.type === "check" ? el.checked : fd.int ? parseInt(el.value, 10) : fd.type === "number" ? numOnly(el) : el.value;
        touch(fd.f);
        if (fd.f === "cDevise" || fd.f === "Devise") refreshAmounts();
        if (fd.rerender) render(); else if (!typedCode) refresh();
      };
      el.addEventListener(fd.type === "check" || el.tagName === "SELECT" ? "change" : "input", update);
      if (typedCode && !fd.rerender) el.addEventListener("change", refresh);
      if (fd.type === "number" && !fd.int && isDecimalField(fd.f)) el.addEventListener("change", () => formatDecimal(el, update));
      if (fd.recalc && !(fd.lookup && !free && el.tagName === "SELECT")) el.addEventListener("change", () => recalc(fd.f, null));
      // the fields fd.fillBlank of the row picked, when still empty; the lists that depend on them follow
      const fillRow = (row) => {
        const done = fillBlanks(model, row, fillFields(fd, model), (pickFills[fd.f] = pickFills[fd.f] || {}));
        done.forEach((f) => { touch(f); const target = $(`[data-f="${f}"]`, $("#form")); if (target) target.value = model[f]; });
        if (done.length) refresh();
      };
      const dl = free && $(`#dl-${fd.f}`);
      if (dl) {
        const fill = bindDatalist(el, dl, fd.lookup, (code, label, row) => {
          const target = fd.fill && $(`[data-f="${fd.fill}"]`);
          if (label && target) { model[fd.fill] = label; target.value = label; touch(fd.fill); }
          fillRow(row);
        }, fd.lookupParams ? () => fd.lookupParams(model) : null);
        if (fd.lookupParams) refreshers.push(fill);
      }
      if (fd.lookup && !free && el.tagName === "SELECT") {
        const fill = bindLookup(el, fd.lookup, (code, label, row) => {
          const before = model[fd.f]; // a fill the user declines puts it back (applyFill)
          model[fd.f] = code;
          touch(fd.f);
          if (fd.fill && label) {
            model[fd.fill] = label;
            touch(fd.fill);
            const target = $(`[data-f="${fd.fill}"]`);
            if (target) target.value = label;
          }
          fillRow(row);
          const redraw = !!(fd.pickInto && fd.pickInto(row, model));
          if (fd.onPick === "fillFromPo") fillFromPo(code);
          if (typeof fd.onPick === "function") fillFrom(fd, code, before);
          else if (fd.recalc) recalc(fd.f, null);
          if (redraw) render();
        }, fd.lookupParams ? () => fd.lookupParams(model) : null);
        if (fd.lookupParams) refreshers.push(fill);
      }
    });
    if (R.lines) bindGrid(R.lines, "lines");
    (R.grids || []).forEach((G) => bindGrid(G, G.key));
    if (R.warnings) { $("#form").addEventListener("change", showWarnings); showWarnings(); }
    $("#form").addEventListener("submit", (e) => { e.preventDefault(); if (!locked) save(); });
    const sv = $("#saveBtn");
    if (sv) sv.addEventListener("click", save);
    const del = $("#deleteBtn");
    if (del) del.addEventListener("click", remove);
    $$("[data-action]").forEach((b) => b.addEventListener("click", () => { if (!b.disabled) runAction(R.actions.find((x) => x.id === b.dataset.action)); }));
  }

  // The action with this id, when the record shows it and the role may run it (else null)
  const shownAction = (id) => (R.actions || []).find((a) => a.id === id && (!a.show || a.show(model, isNew)) && (!a.perm || canOn(R, a.perm))) || null;

  async function runAction(a) {
    if (!a || busy) return;
    if (a.confirm && !confirm(t(a.confirm))) return;
    setBusy(true); // one request at a time: no save, delete or other action while this one is out
    try {
      const res = await a.run(model, { path: apiPath() });
      if (!live()) return;
      if (res && typeof res === "object") {
        // an action that moved the record to a status with another tab of its own (R.defaultTab: Release -> the shop
        // floor, Complete -> the order) opens that tab; else (and for a panel's reload) the tab stays
        const before = model;
        model = res;
        if (R.formTabs && R.defaultTab && before && res.cStatus !== before.cStatus) {
          const was = R.defaultTab(before);
          const now = R.defaultTab(res);
          if (now !== was && R.formTabs.some(([k]) => k === now)) activeTab = now;
        }
      }
      if (a.done) toast(t(a.done), "success");
      setBusy(false);
      render();
    } catch (e) {
      if (!live()) return;
      setBusy(false);
      showError(e);
    }
  }

  // Events of a grid with a detail: pick a line, edit the fields of its panel, remove a line, add a line
  function bindDetail(L, key, card) {
    const D = L.detail;
    $$("[data-pick]", card).forEach((row) => {
      const pick = () => { picked[key] = +row.dataset.pick; render(); };
      row.addEventListener("click", (e) => { if (!e.target.closest("[data-remove]")) pick(); });
      row.addEventListener("keydown", (e) => { if (e.target === row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); pick(); } });
    });
    const panel = $("[data-panel]", card);
    const i = picked[key];
    if (panel && i >= 0) {
      const ln = model[key][i];
      const fields = D.sections(ln, model).flatMap((s) => s.fields);
      const relabel = () => { const el = $(`[data-pick="${i}"] .dl-label`, card); if (el) el.innerHTML = detailLabel(L, ln); };
      $$("[data-lf]", panel).forEach((el) => {
        const fd = fields.find((x) => x.f === el.dataset.lf) || {};
        if (el.type === "checkbox" || el.tagName === "SELECT") {
          el.addEventListener("change", () => {
            ln[fd.f] = el.type === "checkbox" ? el.checked : fd.int ? parseInt(el.value, 10) || 0 : el.value;
            touchLine(key, ln, fd.f);
            if (fd.rerender) render(); else relabel();
          });
        } else {
          const onInput = () => { ln[fd.f] = el.dataset.num ? numOnly(el) : el.value; touchLine(key, ln, fd.f); relabel(); };
          el.addEventListener("input", onInput);
          if (el.dataset.num && !fd.int && isDecimalField(fd.f)) el.addEventListener("change", () => formatDecimal(el, onInput));
          if (fd.rerender) el.addEventListener("change", render);
        }
      });
    }
    $$("[data-remove]", card).forEach((b) => b.addEventListener("click", () => {
      const r = +b.dataset.remove;
      model[key].splice(r, 1);
      touchRows();
      if (picked[key] > r || picked[key] >= model[key].length) picked[key] -= 1;
      if (lineError && lineError.key === key) lineError = null;
      render();
    }));
    const add = $("[data-add]", card);
    if (add) {
      add.addEventListener("click", () => {
        model[key] = model[key] || [];
        model[key].push(L.newLine ? L.newLine(model, model[key][picked[key]]) : {});
        touchRows();
        picked[key] = model[key].length - 1;
        render();
        const first = $(`[data-grid="${key}"] [data-panel] ${D.focus ? `[data-lf="${D.focus}"]` : "input[data-lf]:not([readonly])"}`);
        if (first) first.focus();
      });
    }
  }

  // Events of one grid of child lines (edit a cell, lookups, remove a line, add a line)
  function bindGrid(L, key) {
    const card = $(`[data-grid="${key}"]`);
    if (!card) return;
    if (L.detail) { bindDetail(L, key, card); return; }
    $$("tr[data-line]", card).forEach((tr) => {
      const ln = model[key][+tr.dataset.line];
      $$("[data-lf]", tr).forEach((el) => {
        const col = L.cols.find((c) => c.f === el.dataset.lf) || {};
        if (el.type === "checkbox" || el.tagName === "SELECT") {
          el.addEventListener("change", () => { ln[el.dataset.lf] = el.type === "checkbox" ? el.checked : el.value; touchLine(key, ln, el.dataset.lf); });
        } else {
          const onInput = () => { ln[el.dataset.lf] = el.dataset.num ? numOnly(el) : el.value; touchLine(key, ln, el.dataset.lf); refreshAmounts(); };
          el.addEventListener("input", onInput);
          if (el.dataset.num && !col.int && isDecimalField(el.dataset.lf)) el.addEventListener("change", () => formatDecimal(el, onInput));
        }
        if (col.recalc && !el.dataset.lookup) el.addEventListener("change", () => recalc(el.dataset.lf, ln));
        if (el.dataset.lookup) {
          const fill = bindLookup(el, el.dataset.lookup, (code, label) => {
            ln[el.dataset.lf] = code;
            touchLine(key, ln, el.dataset.lf);
            if (col.fill && label) {
              ln[col.fill] = label;
              touchLine(key, ln, col.fill);
              const target = $(`[data-lf="${col.fill}"]`, tr);
              if (target) target.value = label;
            }
            if (col.recalc) recalc(el.dataset.lf, ln);
            else refreshers.forEach((f) => f()); // e.g. the units of the product just picked on this line
          }, col.lookupParams ? () => col.lookupParams(model, ln) : null);
          if (col.lookupParams) refreshers.push(fill);
        }
      });
    });
    $$("[data-remove]", card).forEach((b) => b.addEventListener("click", () => {
      model[key].splice(+b.dataset.remove, 1);
      touchRows();
      render();
      if (L.recalcOnRemove) recalc(null, null); // e.g. the taxes of a PO without that line
    }));
    const add = $("[data-add]", card);
    if (add) {
      add.addEventListener("click", () => {
        model[key] = model[key] || [];
        model[key].push(L.newLine ? L.newLine(model) : {});
        touchRows();
        render();
        const rows = $$("tr[data-line]", $(`[data-grid="${key}"]`));
        const first = rows.length && $("input[data-lf]:not([data-lf=cUnique]):not([readonly])", rows[rows.length - 1]);
        if (first) first.focus();
      });
    }
  }

  // The server recalculates the record (R.recalc) after a change of a field or line column marked recalc. What the
  // user types while it is out is kept (merged into the answer); when lines were added or removed meanwhile, the
  // answer is for other lines: the record is sent again.
  let recalcToken = 0;
  async function recalc(field, line) {
    if (!R.recalc || locked) return;
    const token = ++recalcToken;
    const sent = {};
    Object.keys(model).forEach((k) => { if (Array.isArray(model[k])) sent[k] = [...model[k]]; });
    const edits = pending = { fields: new Set(), lines: [], rows: false };
    try {
      const res = await R.recalc(model, { path: isNew ? null : apiPath(), field, line });
      if (token !== recalcToken || !live()) return;
      pending = null;
      if (!res) return;
      if (edits.rows) {
        const still = line && Object.values(model).some((v) => Array.isArray(v) && v.includes(line));
        recalc(field, still ? line : null);
        return;
      }
      model = mergeEdits(res, model, edits, sent);
      errors = {};
      lineError = null;
      // the user went on typing (Tab to the next field): the redraw keeps the focus and the selection there
      const active = document.activeElement;
      const form = $("#form");
      const keep = form && active && form.contains(active) ? focusKey(active) : null;
      render();
      restoreFocus(keep);
    } catch (e) {
      if (token !== recalcToken || !live()) return;
      pending = null;
      showError(e);
    }
  }

  // After a redraw: the field that had the focus (focusKey) gets it back, with its selection; only on this screen
  // (live) and only when nothing else took the focus meanwhile (a menu, a dialog: the focus is on the page body).
  function restoreFocus(keep) {
    if (!keep || !live()) return;
    const active = document.activeElement;
    if (active && active !== document.body && !($("#form") && $("#form").contains(active))) return;
    const el = $(focusSelector(keep));
    if (!el) return;
    el.focus();
    if (keep.start != null) { try { el.setSelectionRange(keep.start, keep.end == null ? keep.start : keep.end); } catch (e) { /* not a text field */ } }
  }

  function apiPath() {
    return R.api + "/" + String(id).split("/").map(enc).join("/");
  }

  function showError(e) {
    // a line of a grid with a detail refused on save: its panel is opened, on the field named in the detail
    const G = e.field && (R.grids || []).find((g) => g.key === e.field && g.detail && g.detail.errorAt);
    const at = G && e.detail ? G.detail.errorAt(e.detail, model[G.key] || [], e.code) : null;
    if (at && at.i >= 0) { picked[G.key] = at.i; lineError = { key: G.key, i: at.i, f: at.f, code: e.code }; }
    if (e.field) { errors[e.field] = e.code; render(); }
    let msg = t("err." + e.code) !== "err." + e.code ? t("err." + e.code) : t("err.generic");
    if (e.detail) msg += " (" + e.detail + ")";
    toast(msg, "error");
  }

  // A save, a delete or an action (release, complete...) in flight: Save, Delete and the action buttons are disabled
  // (and a second click, or Enter, does nothing)
  function setBusy(on) {
    busy = on;
    ["#saveBtn", "#deleteBtn"].forEach((sel) => { const b = $(sel); if (b) b.disabled = on; });
    $$("[data-action]").forEach((b) => { b.disabled = on; });
  }

  async function save() {
    if (busy) return;
    errors = {};
    lineError = null;
    R.sections.flatMap((s) => s.fields).filter(visible).forEach((fd) => {
      if ((fd.req || (fd.reqNew && isNew)) && !String(model[fd.f] == null ? "" : model[fd.f]).trim()) errors[fd.f] = "required";
    });
    if (Object.keys(errors).length) { render(); toast(t("err.form"), "error"); return; }
    recalcToken++; // a recalculation still out must not replace the record being saved
    pending = null;
    setBusy(true);
    try {
      const saved = await api(isNew ? R.api : apiPath(), { method: isNew ? "POST" : "PUT", body: model });
      toast(t(isNew ? "common.created" : "common.saved"), "success");
      if (!live()) return; // saved, but the user is on another screen now: leave them there
      // busy stays on: another screen opens, a second click must not save (or create) it again
      if (afterSave(R, isNew) === "record") {
        location.hash = "#" + R.route + "/" + String(R.id(saved)).split("/").map(enc).join("/");
      } else {
        model = saved; // home() of a child (a location) is its parent, from the record saved
        if (homeTab) setFormTab(homeTab);
        location.hash = "#" + home();
      }
    } catch (e) {
      if (!live()) return;
      setBusy(false);
      showError(e);
    }
  }

  async function remove() {
    if (busy) return;
    if (!confirm(t("common.confirmDelete"))) return;
    setBusy(true);
    try {
      await api(apiPath(), { method: "DELETE" });
      toast(t("common.deleted"), "success");
      if (!live()) return;
      if (homeTab) setFormTab(homeTab);
      location.hash = "#" + home();
    } catch (e) {
      if (!live()) return;
      setBusy(false);
      showError(e);
    }
  }

  // A default of a new record that is not in its list (e.g. the tax group QC after "Clear all data") is left
  // empty, rather than shown and refused on save. Values given by the screen that opened the form are kept.
  async function dropUnknownDefaults(given) {
    const fields = R.sections.flatMap((s) => s.fields).filter((fd) => fd.lookup && !fd.free && !fd.lookupParams && !(fd.f in given));
    await Promise.all(fields.map(async (fd) => {
      const v = model[fd.f] == null ? "" : String(model[fd.f]);
      if (!v) return;
      const rows = await lookupRows(fd.lookup);
      const row = rows.find((r) => r.code === v);
      if (!row) model[fd.f] = "";
      else if (fd.pickInto) fd.pickInto(row, model); // the default is picked: what it sets is set too
    }));
  }

  return {
    async load() {
      if (isNew) {
        model = Object.assign({}, typeof R.defaults === "function" ? R.defaults() : R.defaults || {});
        const given = prefill && prefill.key === key ? prefill.values : {};
        if (prefill && prefill.key === key) { Object.assign(model, prefill.values); setPrefill(null); }
        await dropUnknownDefaults(given);
        return;
      }
      try { model = await api(apiPath()); } catch (e) { if (e.status === 404) missing = true; else throw e; }
      if (model) activeTab = initialTab(R, askedTab, model); // the record's own tab, unless the opener asked for one
    },
    render,
  };
}
