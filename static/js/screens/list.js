/* PowerERP: Generic list screen of a resource. */
import { cardLayout, cardTitleOf } from "../cards.js";
import { $, $$, api, enc, esc, fmtInt, localDate, t, toast } from "../core.js";
import { csvText, downloadText, listRows } from "../csv.js";
import { decorateHelp, helpButton } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { busy } from "../motion.js";
import { bindPager, pagerHtml } from "../pager.js";
import { RES } from "../registry.js";
import { canOn, canOpen } from "../routes.js";
import { debouncer, navGuard } from "../state.js";
import { listState, loadErrorHtml, pageHead, tabsHtml } from "../views.js";

// The CSV export reads the list 500 records at a time (the server's largest page) and stops at EXPORT_MAX records
const EXPORT_PAGE = 500;
const EXPORT_MAX = 20000;
// the lists whose export is running (resource keys): a render meanwhile draws their button disabled
const exporting = new Set();
// the number of records of each list as last drawn: an export that ends gives the button of the list on the page
// (maybe drawn by another visit of it) its state again
const lastTotal = new Map();

// ---------- Generic list
export function listView(key) {
  const R = RES[key];
  const st = listState[key] = listState[key] || { q: "", page: 1, size: 25, sort: R.sort, dir: R.dir || "asc", filters: {} };
  let data = null;
  let lookupOpts = {}; // filter -> its options, for the filters whose options come from a lookup (e.g. the warehouses)
  let seq = 0; // the latest load: an older answer that arrives later is dropped (decision 0002)
  let reloads = 0; // the latest reload(): it alone says that the rows are up to date
  const live = navGuard(); // false once the user has moved to another screen
  const debounce = debouncer(live);
  const optionsOf = (f) => f.options || lookupOpts[f.f] || [];
  // the query of the list (search, filters, sort: of `s`, the list's state or a snapshot of it) for one page
  const query = (page, size, s = st) => {
    const params = new URLSearchParams({ q: s.q, page, size, sort: s.sort || "", dir: s.dir });
    Object.entries(s.filters).forEach(([k, v]) => { if (v !== "") params.set("f_" + k, v); });
    return params.toString();
  };
  // Export CSV: every record of the search, filters and sort shown when the button was clicked (a snapshot: a change
  // made while the pages are read does not mix two lists), the columns of the list as it shows them. Nothing is
  // downloaded once the user has left the screen.
  const exportCsv = async () => {
    const snap = { q: st.q, sort: st.sort, dir: st.dir, filters: { ...st.filters } };
    const items = [];
    let total = 0;
    for (let page = 1; ; page++) {
      const r = await api(R.api + "?" + query(page, EXPORT_PAGE, snap));
      if (!live()) return;
      total = r.total;
      items.push(...r.items);
      if (!r.items.length || items.length >= Math.min(total, EXPORT_MAX)) break;
    }
    const kept = items.slice(0, EXPORT_MAX);
    const rows = listRows(R.columns, kept, (c) => t(c.l));
    downloadText(`${key}-${localDate()}.csv`, csvText(rows));
    if (total > kept.length) toast(t("common.exportCapped", { n: fmtInt(kept.length), total: fmtInt(total) }), "", 9000);
  };
  const tabs = () => (R.tabset ? tabsHtml(R) : "");
  return {
    // while the first page is out (router.js): the head and the shape of the list, with as many bars as columns
    loading() {
      const cells = R.columns.slice(0, 6).map(() => '<td><span class="sk"></span></td>').join("");
      return pageHead(t(R.title), t(R.sub)) + tabs()
        + `<p class="sr-only" role="status">${esc(t("common.loading"))}</p>
          <div class="card" aria-hidden="true"><div class="toolbar"><span class="sk sk-search"></span></div>
          <div class="table-wrap"><table class="grid sk-grid"><tbody>${`<tr>${cells}</tr>`.repeat(8)}</tbody></table></div></div>`;
    },
    async load() {
      const n = ++seq;
      let r, opts = {};
      try {
        // the lookup lists go through the lookup cache (cleared when a form opens and on logout), not onto the resource
        await Promise.all((R.filters || []).filter((f) => f.lookup && !f.options).map(async (f) => {
          // the name next to the code ("EAST — East team", B-28), the code alone when the row has no name
          opts[f.f] = (await lookupRows(f.lookup)).map((x) => [x.code, x.label && x.label !== x.code ? `${x.code} — ${x.label}` : x.code]);
        }));
        r = await api(R.api + "?" + query(st.page, st.size));
      } catch (e) {
        if (n !== seq || !live()) return false; // a stale failure: a newer load is on its way
        throw e;
      }
      if (n !== seq || !live()) return false;
      // a page past the last one (records deleted, a narrower search kept the page): the last page instead
      const last = Math.max(1, Math.ceil(r.total / r.size));
      if (st.page > last && !r.items.length && r.total > 0) { st.page = last; return this.load(); }
      data = r;
      lookupOpts = opts;
      return true;
    },
    render() {
      if (!live()) return; // the user has moved to another screen
      const pages = Math.max(1, Math.ceil(data.total / data.size));
      const head = R.columns.map((c) => {
        const arrow = st.sort === c.f ? `<span class="arrow">${icon(st.dir === "desc" ? "chevron-down" : "chevron-up", 13)}</span>` : "";
        return `<th class="sortable ${c.num ? "num" : ""}" data-sort="${c.f}" ${st.sort === c.f ? `aria-sort="${st.dir === "desc" ? "descending" : "ascending"}"` : ""}>${esc(t(c.l))}${arrow}</th>`;
      }).join("");
      const ownHref = (r) => (R.rowHref ? R.rowHref(r) : R.route + "/" + String(R.id(r)).split("/").map(enc).join("/"));
      const href = (r) => { const h = ownHref(r); return R.rowHref && !canOpen(h) ? "" : h; }; // a link to a screen the role may not open: none
      // data-label: the column's title, shown before the value when a phone shows the rows as cards; an empty cell is
      // left out of the card (blank). The card's title is R.cardTitle (a column's field: when the first column is a
      // badge, e.g. a status), else the first column. A row that opens a record is reached with Tab, opened with Enter.
      // On a phone a card shows its title and at most 4 fields (cardLayout: R.cardTitle, R.cardFields); data-card is
      // a field's place on the card, the other cells are hidden there (card-hide).
      const card = cardLayout(R);
      const cardCls = (f, titleF) => (f === titleF ? "card-title" : card.fields.includes(f) ? "" : "card-hide");
      const cardAt = (f) => (card.fields.includes(f) ? ` data-card="${card.fields.indexOf(f) + 1}"` : "");
      const rows = data.items.map((r) => {
        const open = !R.noClick && href(r);
        const titleF = cardTitleOf(card, r);
        return `<tr class="${open ? "clickable" : ""}" data-href="${esc(open || "")}" ${open ? 'tabindex="0"' : ""}>${R.columns.map((c) => {
          const v = r[c.f];
          const cell = c.fmt ? c.fmt(v, r) : esc(v);
          return `<td class="${c.num ? "num" : ""} ${c.wrap ? "wrap" : ""} ${cardCls(c.f, titleF)} ${String(cell).trim() === "" ? "blank" : ""}" data-label="${esc(t(c.l))}"${cardAt(c.f)}>${cell}</td>`;
        }).join("")}</tr>`;
      }).join("");
      // the sort of the cards on a phone (the headers are hidden there): one option per column and direction; "Sort by"
      // while the list is sorted on something that is no column (e.g. "id")
      const sortedOnColumn = R.columns.some((c) => c.f === st.sort);
      const sortSel = `<select id="listSort" class="list-sort" aria-label="${esc(t("common.sortBy"))}">${sortedOnColumn ? "" : `<option value="" selected>${esc(t("common.sortBy"))}</option>`}${R.columns.map((c) => ["asc", "desc"].map((d) => `<option value="${esc(c.f)}:${d}" ${st.sort === c.f && st.dir === d ? "selected" : ""}>${esc(t(d === "asc" ? "common.sortAsc" : "common.sortDesc", { c: t(c.l) }))}</option>`).join("")).join("")}</select>`;
      const filters = (R.filters || []).map((f) => `<select data-filter="${f.f}" aria-label="${esc(t(f.l))}" style="width:auto">
          <option value="">${esc(t("common.filterAll", { f: t(f.l) }))}</option>
          ${optionsOf(f).map(([v, l]) => `<option value="${esc(v)}" ${st.filters[f.f] === v ? "selected" : ""}>${esc(f.raw || !f.options ? l : t(l))}</option>`).join("")}
        </select>`).join("");
      // R.listActions: buttons of the list (e.g. add the standard conversions), next to "New"
      // (a.icon: an icon of icons.js before the text)
      const listActions = (R.listActions || []).filter((a) => canOn(R, a.perm || "create")).map((a) => `<button class="btn" data-list-action="${a.id}">${a.icon ? icon(a.icon, 16) : ""} ${esc(t(a.l))}</button>`).join("");
      // Export CSV: whoever sees the list (R.noExport: not on this list)
      lastTotal.set(key, data.total);
      const exportBtn = R.noExport ? "" : `<button type="button" class="btn" id="exportCsv" data-list="${esc(key)}" ${data.total && !exporting.has(key) ? "" : "disabled"}>${icon("download", 16)} ${esc(t("common.exportCsv"))}</button>`;
      $("#view").innerHTML = pageHead(t(R.title), t(R.sub), helpButton(R) + listActions + exportBtn + (R.noNew || !canOn(R, "create") ? "" : `<a class="btn primary" href="#${R.route}/new">${icon("plus", 16)} ${esc(t("common.new"))}</a>`))
        + tabs()
        + `<div class="card"><div class="toolbar"><span class="search-box">${icon("search", 16)}<input type="search" id="q" placeholder="${esc(t("common.search"))}" aria-label="${esc(t("common.search"))}" value="${esc(st.q)}"></span>${filters}${data.items.length ? sortSel : ""}
            <span class="count">${esc(t("common.records", { n: fmtInt(data.total) }))}</span></div>
          <div class="table-wrap">${data.items.length ? `<table class="grid list-grid"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>` : `<div class="empty">${esc(t("common.empty"))}</div>`}</div>
          ${R.footer ? R.footer(data) : ""}
          ${pagerHtml(data.page, pages)}</div>`;

      // true when the answer was rendered (false: stale, or the user left the screen)
      // a slow answer: after 150 ms the rows shown are dimmed (they are the previous ones), until the new ones are drawn
      const reload = async () => {
        const wrap = $("#view .table-wrap"), mine = ++reloads;
        const late = setTimeout(() => { if (wrap) { wrap.classList.add("is-loading"); wrap.setAttribute("aria-busy", "true"); } }, 150);
        try {
          if (!(await this.load()) || !live()) return false;
        } catch (e) { // the rows shown are no longer those of the search: the error in their place, and "Retry"
          if (mine === reloads && live() && wrap) {
            wrap.innerHTML = loadErrorHtml(e);
            const again = $("[data-retry]", wrap);
            if (again) again.addEventListener("click", () => reload());
          }
          return false;
        } finally {
          clearTimeout(late);
          if (wrap && mine === reloads) { wrap.classList.remove("is-loading"); wrap.removeAttribute("aria-busy"); }
        }
        this.render();
        return true;
      };
      const q = $("#q");
      q.addEventListener("input", () => {
        debounce(async () => {
          st.q = q.value; st.page = 1;
          if (!(await reload())) return;
          const nq = $("#q"); nq.focus(); nq.setSelectionRange(nq.value.length, nq.value.length);
        }, 250);
      });
      $$("select[data-filter]").forEach((s) => s.addEventListener("change", () => { st.filters[s.dataset.filter] = s.value; st.page = 1; reload(); }));
      if ($("#listSort")) $("#listSort").addEventListener("change", async (e) => {
        const [f, d] = e.target.value.split(":");
        if (!f) return;
        st.sort = f; st.dir = d; st.page = 1;
        if ((await reload()) && $("#listSort")) $("#listSort").focus();
      });
      $$("th[data-sort]").forEach((th) => th.addEventListener("click", () => {
        const f = th.dataset.sort;
        if (st.sort === f) st.dir = st.dir === "asc" ? "desc" : "asc"; else { st.sort = f; st.dir = "asc"; }
        reload();
      }));
      // a link or button inside the line (e.g. the product of a stock line) does its own thing
      $$("tr[data-href]").forEach((tr) => {
        if (!tr.dataset.href) return;
        tr.addEventListener("click", (e) => { if (!e.target.closest("a, button, input")) location.hash = "#" + tr.dataset.href; });
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === tr) location.hash = "#" + tr.dataset.href; });
      });
      $$("[data-list-action]").forEach((b) => b.addEventListener("click", async () => {
        const a = R.listActions.find((x) => x.id === b.dataset.listAction);
        b.disabled = true;
        const done = busy(b);
        try {
          const msg = await a.run();
          if (msg) toast(msg, "success");
          await reload();
          done(true);
        } catch (e) {
          done();
          toast(t("err." + e.code) !== "err." + e.code ? t("err." + e.code) : t("err.generic"), "error");
          b.disabled = false;
        }
      }));
      if ($("#exportCsv")) $("#exportCsv").addEventListener("click", async (e) => {
        if (exporting.has(key)) return;
        exporting.add(key);
        e.currentTarget.disabled = true;
        const done = busy(e.currentTarget);
        let ok = false;
        try {
          await exportCsv();
          ok = true;
        } catch (err) {
          if (live()) toast(t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic"), "error");
        } finally {
          exporting.delete(key);
          done(ok);
          // the button on the page now, also when the user left and came back meanwhile (a render during the export
          // drew it disabled): only if it is this list's (another list has no export running, its button is as drawn)
          const b = $("#exportCsv");
          if (b && b.dataset.list === key) b.disabled = !lastTotal.get(key);
        }
      });
      // the focus stays on the pager, on the page now shown
      bindPager($("#view"), data.page, async (p) => {
        st.page = p;
        if (!(await reload())) return;
        const cur = $('.pager [aria-current="page"]');
        if (cur) cur.focus();
      });
      decorateHelp(R);
    },
  };
}
