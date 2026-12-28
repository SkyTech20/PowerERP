/* PowerERP: What the user changed on a form and has not saved (decision 0052). Only what the user typed, picked, added or
   removed counts: a default of a new record, a total, a price or a name filled by the server or by a pick does not. A
   value typed, then typed back as it was, is no change. Pure (no page): the generic form (screens/form.js) calls it. */
import { decimalText } from "./core.js";

const copy = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));
const isObject = (v) => v !== null && typeof v === "object";
const plain = (v) => (v == null || v === false || Number.isNaN(v) ? "" : String(v).trim());

// The same value for the user: empty, null, NaN (parseInt of an emptied field) and an unticked box are one; a number field compares the numbers ("12,5" is
// "12.50"), but empty is not 0
export function sameValue(a, b, numeric = false) {
  if (isObject(a) || isObject(b)) return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  const x = plain(a), y = plain(b);
  if (x === y) return true;
  if (!numeric || !x || !y) return false;
  const n = decimalText(x, ""), m = decimalText(y, "");
  return n !== "" && m !== "" && Number(n) === Number(m);
}

export function changeTracker() {
  let base = {}; // the record as it was read or sent: what is typed is compared with it
  let known = {}; // the record as the server last gave it: tells whether somebody else changed it
  let typed = new Map(); // field the user changed -> is it a number
  let cells = new WeakMap(); // line -> { orig, added, typed: Map(field -> number?) }
  let cut = new Set(); // grids that lost a line of the record

  const gridsOf = (model) => Object.keys(model || {}).filter((k) => Array.isArray(model[k]));
  const meta = (ln, added = false) => {
    if (!cells.has(ln)) cells.set(ln, { orig: copy(ln), added, typed: new Map() });
    return cells.get(ln);
  };
  // the lines the tracker does not know yet (just read, filled or calculated): as they are now
  const adopt = (model) => gridsOf(model).forEach((k) => model[k].forEach((ln) => { if (isObject(ln)) meta(ln); }));
  const lineChanged = (ln) => {
    const m = isObject(ln) && cells.get(ln);
    return !!m && [...m.typed].some(([f, n]) => !sameValue(m.orig[f], ln[f], n));
  };
  const fields = (model) => [...typed].filter(([f, n]) => !sameValue(base[f], model[f], n)).map(([f]) => f);
  const grids = (model) => gridsOf(model).filter((k) => cut.has(k) || model[k].some(lineChanged));

  return {
    // the record just read or saved: nothing changed
    start(model) {
      base = copy(model) || {};
      known = base;
      typed = new Map();
      cells = new WeakMap();
      cut = new Set();
      adopt(model);
    },
    field(f, numeric = false) { typed.set(f, numeric); },
    cell(ln, f, numeric = false) { meta(ln).typed.set(f, numeric); },
    added(ln) { meta(ln, true); }, // an empty line added: nothing typed yet
    removed(key, ln) { const m = cells.get(ln); if (!m || !m.added) cut.add(key); },
    replaced(key) { cut.add(key); }, // a pick replaced the lines
    adopt,
    // the server's answer to a calculation: its line i is the line sent at i
    carry(sent, res) {
      Object.keys(sent).forEach((k) => {
        if (!Array.isArray(res[k])) return;
        sent[k].forEach((ln, i) => { const m = isObject(ln) && cells.get(ln); if (m && isObject(res[k][i])) cells.set(res[k][i], m); });
      });
      adopt(res);
    },
    dirty: (model) => !!model && (fields(model).length > 0 || grids(model).length > 0),
    // is something typed that an answer does not hold? (an action may have sent the form itself: closing a nonconformance)
    missing(model, res) {
      if (fields(model).some((f) => !sameValue(model[f], res[f], typed.get(f)))) return true;
      const blank = (ln) => { const m = isObject(ln) && cells.get(ln); return !!m && m.added && !lineChanged(ln); };
      return grids(model).some((k) => {
        const mine = model[k].filter((ln) => !blank(ln)), theirs = res[k] || [];
        if (mine.length !== theirs.length) return true;
        return mine.some((ln, i) => lineChanged(ln) && [...cells.get(ln).typed].some(([f, n]) => !sameValue(ln[f], theirs[i][f], n)));
      });
    },
    // the form is being sent: call the answer with the form of then once it is saved. What was typed before the sending is
    // saved; what was typed since is still a change.
    sending(model) {
      const sent = copy(model) || {};
      const lines = gridsOf(model).map((k) => [k, model[k].filter(isObject).map((ln) => [meta(ln), copy(ln)])]);
      return (now, res) => {
        base = sent;
        known = { ...sent, ...copy(res) };
        typed = new Map([...typed].filter(([f, n]) => !sameValue(base[f], now[f], n)));
        cut = new Set();
        lines.forEach(([k, metas]) => {
          const left = new Set((now[k] || []).map((ln) => cells.get(ln))); // (a calculation keeps the meta of a line)
          metas.forEach(([m, orig]) => {
            m.orig = orig;
            m.added = false;
            if (!left.has(m)) cut.add(k); // sent, then removed
          });
          (now[k] || []).forEach((ln) => {
            const m = cells.get(ln);
            if (m) m.typed = new Map([...m.typed].filter(([f, n]) => !sameValue(m.orig[f], ln[f], n)));
          });
        });
      };
    },
    // another version of the record (the answer of an action): what is typed and not saved is put over it. When somebody
    // else changed the same field or grid, the version read before stays: the next save is refused (409), not theirs lost.
    rebase(res, model) {
      const keepF = fields(model), keepG = grids(model), was = typed;
      const clash = [...keepF, ...keepG].filter((k) => !sameValue(known[k], res[k], !!was.get(k)));
      base = copy(res);
      known = { ...base, ...Object.fromEntries(clash.map((k) => [k, known[k]])) };
      if (clash.length && model.iVersion != null) res.iVersion = model.iVersion;
      typed = new Map(keepF.map((f) => [f, was.get(f)]));
      cut = new Set([...cut].filter((k) => keepG.includes(k)));
      keepF.forEach((f) => { res[f] = model[f]; });
      keepG.forEach((k) => { res[k] = model[k]; });
      adopt(res);
      return res;
    },
  };
}

// What differs between the form and the record as another user saved it. fields: [{ f, l, numeric, show(v) }] (l: the
// label, show: the text of a value); grids: [{ key, title, cols: [as fields] }]. -> [{ label, mine, theirs }]; a line
// added or removed: mine and theirs are the numbers of lines.
export function differences(fields, grids, mine, theirs, lineLabel) {
  const out = [];
  const add = (label, c, a, b) => { if (!sameValue(a, b, c.numeric)) out.push({ label, mine: c.show(a), theirs: c.show(b) }); };
  fields.forEach((c) => add(c.l, c, mine[c.f], theirs[c.f]));
  grids.forEach((g) => {
    const a = mine[g.key] || [], b = theirs[g.key] || [];
    if (a.length !== b.length) out.push({ label: g.title, mine: lineLabel(a.length), theirs: lineLabel(b.length) });
    else a.forEach((ln, i) => g.cols.forEach((c) => add(`${g.title} ${i + 1}, ${c.l}`, c, ln[c.f], b[i][c.f])));
  });
  return out;
}
