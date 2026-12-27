/* PowerERP: CRM > Pipeline (decisions 0039 §2 and task 7, 0041 §2). Two views of the leads and opportunities:
   - the kanban (#/crm/pipeline): the stages of a team as columns, the open opportunities as cards, the count and the
     expected / weighted revenue per currency of each stage. A card moves by drag and drop, or from the keyboard
     (Shift + ← / →). Entering a won stage wins the opportunity and leaving one reopens it: both need the close
     permission (crm.pipeline:close); without it the move is refused here, with the same message as the server's 403.
     Folded stages are drawn narrow until opened. An inactive stage that still has cards and the cards without a usable
     stage ("No stage", cCode "") have a column that cards leave and none enters (decision 0045 §C6).
   - the list (#/crm/pipeline?view=list): every lead and opportunity, filtered (type, team, stage, salesperson,
     status, archived, tag, text), sorted and paged by the server.
   The form of one lead is screens/lead.js (#/crm/pipeline/<no>, #/crm/pipeline/new).
   - Saved views (wave W2 task B, decision 0041 §2.3): a selector in the toolbar of both views; a view keeps the filters,
     the sort and the columns of the list (or the team / owner of the kanban), private or shared with the company or a
     team (crm.pipeline:edit_shared_views). The default view opens the first time the pipeline is opened. The score
     (task C) and the duplicates count (task A) are drawn as badges when the server gives them. */
import { $, $$, api, enc, esc, fmtInt, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { lookupRows } from "../lookups.js";
import { bindPager, pagerHtml } from "../pager.js";
import { can, debouncer, navGuard, user } from "../state.js";
import { keptState, pageHead } from "../views.js";
import { confirmDialog, formDialog } from "./crm-dialog.js";
import {
  API, LEAD_ROUTE, PIPELINE, SALESPERSONS, STATUSES, TYPES, acceptsCards, colon, crmErrorText, crmMoney, dayText, initials, lookupLabel, moment,
  moveCard, moveCheck, moveRefusalText, neighbourStage, nextActivityOf, nextActivityText, probText, redraw, stageColors, stageName, stars, statusBadgeCrm,
  totalsText, typeLabel, userControl, userName,
} from "./crm-common.js";
import {
  LIST_COLUMNS, VIEWS_API, applyView, defaultView, duplicateBadge, duplicatesOf, scoreBadge, viewColumns, viewDialogFields,
  viewPayload, viewsBarHtml,
} from "./crm-views.js";

// What the user chose, kept until another user or company (back from a lead: the same team, filters, page)
export const boardState = keptState(() => ({ team: null, salesperson: "", unfolded: new Set() }));
export const listFilters = keptState(() => ({ type: "", team: "", stage: "", salesperson: "", status: "", active: "true", tag: "", q: "", sort: "-iNo", page: 1, size: 25 }));
export const SORTS = ["-iNo", "iNo", "cName", "-dExpectedRevenue", "dExpectedClose", "-dCreated", "cStage", "-cPriority", "cSalesperson"];
// The saved views (task B): the list of the server, the one applied, its columns; `applied`: the default view was
// opened once (it is not forced again when the user comes back)
export const viewState = keptState(() => ({ views: null, error: null, current: null, columns: null, applied: false }));
const routeOfMode = (m) => (m === "list" ? `#${LEAD_ROUTE}?view=list` : `#${LEAD_ROUTE}`);

export async function loadViews() {
  try {
    viewState.views = (await api(`${VIEWS_API}?screen=${PIPELINE}`)).items || [];
    viewState.error = null;
  } catch (e) {
    // a role without the saved views (403) simply has none; another error: shown with a retry
    viewState.views = e && e.status === 403 ? [] : viewState.views;
    viewState.error = e && e.status === 403 ? null : e;
  }
}
// The default view, the first time the pipeline opens: the mode it needs when it is not this one (the caller goes
// there), else null
export function openDefault(mode) {
  if (viewState.applied || !viewState.views) return null;
  viewState.applied = true;
  const d = defaultView(viewState.views);
  if (!d) return null;
  viewState.current = d;
  viewState.columns = d.columns || null;
  const m = applyView(d, listFilters, boardState);
  return m !== mode ? m : null;
}
// The selector and its buttons; reload(): draw the screen again with the new filters
function bindViews(mode, reload, rerender) {
  const canShare = can(PIPELINE, "edit_shared_views");
  const sel = $("#crmView");
  if (sel) sel.addEventListener("change", () => {
    const v = (viewState.views || []).find((x) => String(x.id) === sel.value) || null;
    viewState.current = v;
    if (!v) { viewState.columns = null; rerender("#crmView"); return; }
    viewState.columns = v.columns || null;
    const m = applyView(v, listFilters, boardState);
    if (m !== mode) { location.hash = routeOfMode(m); return; }
    reload("#crmView");
  });
  if ($("#crmViewsRetry")) $("#crmViewsRetry").addEventListener("click", async () => { await loadViews(); rerender("#crmView"); });
  const save = async (view) => {
    const teams = canShare ? await lookupRows("crm_teams") : [];
    const r = await formDialog({
      title: t(view ? "crm.views.updateTitle" : "crm.views.saveTitle"), ok: t("common.save"),
      text: t(mode === "list" ? "crm.views.saveText" : "crm.views.saveTextBoard"),
      fields: viewDialogFields({ mode, view, canShare, teams, columns: viewState.columns || (view && view.columns) }),
      submit: (values) => api(view ? `${VIEWS_API}/${view.id}` : VIEWS_API, { method: view ? "PUT" : "POST", body: viewPayload(values, mode, listFilters, boardState) }),
    });
    if (!r) return;
    toast(t("crm.views.saved", { n: r.name }), "success");
    viewState.current = r;
    viewState.columns = r.columns || null;
    await loadViews();
    rerender("#crmView");
  };
  if ($("#crmViewSave")) $("#crmViewSave").addEventListener("click", () => save(null));
  if ($("#crmViewUpdate")) $("#crmViewUpdate").addEventListener("click", () => save(viewState.current));
  if ($("#crmViewDelete")) $("#crmViewDelete").addEventListener("click", async () => {
    const v = viewState.current;
    if (!v || !(await confirmDialog({ title: t("crm.views.deleteOne", { n: v.name }), text: t("crm.views.deleteAsk", { n: v.name }), ok: t("common.delete"), danger: true }))) return;
    try {
      await api(`${VIEWS_API}/${v.id}`, { method: "DELETE" });
      viewState.current = null;
      viewState.columns = null;
      await loadViews();
      toast(t("crm.views.deleted"), "success");
      rerender("#crmView");
    } catch (e) { toast(crmErrorText(e), "error", 5000); }
  });
}
const viewsBar = (mode) => viewsBarHtml({ views: viewState.views, mode, current: viewState.current, error: viewState.error, canShare: can(PIPELINE, "edit_shared_views") });

// The query of the list (only the filters that are set)
export function listQuery(f = listFilters) {
  return ["type", "team", "stage", "salesperson", "status", "active", "tag", "q", "sort", "page", "size"]
    .filter((k) => f[k] !== "" && f[k] != null).map((k) => `${k}=${enc(f[k])}`).join("&");
}

export function pipelineView(params) {
  const mode = params && params.get("view") === "list" ? "list" : "board";
  return mode === "list" ? leadListView() : boardView();
}

const viewSwitch = (mode) => `<span class="seg crm-switch" role="group" aria-label="${esc(t("crm.pipe.view"))}">
  <a class="btn small ${mode === "board" ? "on" : ""}" href="#${LEAD_ROUTE}" ${mode === "board" ? 'aria-current="page"' : ""}>${esc(t("crm.pipe.board"))}</a>
  <a class="btn small ${mode === "list" ? "on" : ""}" href="#${LEAD_ROUTE}?view=list" ${mode === "list" ? 'aria-current="page"' : ""}>${esc(t("crm.pipe.list"))}</a></span>`;
const newButton = (q = "") => (can(PIPELINE, "create") ? `<a class="btn primary" href="#${LEAD_ROUTE}/new${q}">${icon("plus", 16)} ${esc(t("common.new"))}</a>` : "");
const errorCard = (e) => `<div class="card"><div class="empty crm-error" role="alert"><p>${esc(crmErrorText(e))}</p>
  <button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div></div>`;

// ------------------------------------------------------------------ the kanban
// A card (decision 0046 §D4): title, company, amount and owner, the next activity on one line, the probability as a thin
// bar under its figure. Its accessible name says it all, the owner by the full name. land, since: the class and the style
// of a card that has just been moved.
export function cardHtml(c, s, { people = [], canEdit = false, land = "", since = "" } = {}) {
  const next = nextActivityOf(c.nextActivity);
  const owner = c.cSalesperson ? userName(people, c.cSalesperson) : "";
  const prob = probText(c.dProbability), amount = c.dExpectedRevenue ? crmMoney(c.dExpectedRevenue, c.cCurrency) : "";
  const share = Math.max(0, Math.min(100, Number(c.dProbability) || 0)) / 100;
  const partner = c.cPartnerName || c.cCustomer || "";
  const label = [c.cName, stageName(s), partner, amount, prob ? t("crm.pipe.prob", { p: prob }) : "", nextActivityText(next),
    owner ? t("crm.pipe.ownedBy", { u: owner }) : ""].filter(Boolean).join(", ");
  return `<a class="crm-card ${land}" ${since} href="#${LEAD_ROUTE}/${c.iNo}" draggable="${canEdit}" data-card="${c.iNo}" data-stage="${esc(s.cCode)}"
      aria-describedby="crmMoveHint" aria-label="${esc(label)}">
    <b class="crm-card-name">${esc(c.cName)}</b>
    ${partner ? `<span class="crm-card-partner">${esc(partner)}</span>` : ""}
    ${scoreBadge(c) || duplicatesOf(c) ? `<span class="crm-card-badges">${scoreBadge(c)}${duplicateBadge(duplicatesOf(c))}</span>` : ""}
    ${amount || owner ? `<span class="crm-card-meta">${amount ? `<span class="crm-money">${esc(amount)}</span>` : ""}
      ${owner ? `<span class="crm-owner" title="${esc(t("crm.pipe.ownedBy", { u: owner }))}">${esc(initials(owner))}</span>` : ""}</span>` : ""}
    ${next ? `<span class="crm-card-next ${next.cls}">${icon(next.icon, 14)}${next.state ? `<b>${esc(next.state)}</b>` : ""}<span class="crm-card-act" title="${esc(next.summary)}">${esc(next.summary)}</span>${next.day ? `<span class="crm-card-day">${esc(next.day)}</span>` : ""}</span>` : ""}
    <span class="crm-card-foot">${stars(c.cPriority)}${c.dExpectedClose ? `<span class="muted" title="${esc(t("crm.lead.dExpectedClose"))}">${esc(dayText(c.dExpectedClose))}</span>` : ""}
      ${prob ? `<span class="crm-card-prob">${esc(prob)}</span>` : ""}</span>
    ${prob ? `<span class="crm-prob" aria-hidden="true"><i style="--p:${share}"></i></span>` : ""}</a>`;
}

function boardView() {
  let board = null, teams = [], people = [], error = null, loading = false, busy = false;
  let dragged = null; // the card being dragged: { no, from }
  let seq = 0;
  const landed = moment(320), won = moment(400); // the card just moved, the stage just won (decision 0046 §D2)
  const live = navGuard();
  const canEdit = () => can(PIPELINE, "edit");
  const canClose = () => can(PIPELINE, "close");
  const stageOf = (code) => (board ? board.stages.find((s) => s.cCode === code) : null);
  // What no toast says (a toast is read aloud by itself)
  const announce = (msg) => { const el = $("#crmLive"); if (el) el.textContent = msg; };
  return {
    async load() {
      const n = ++seq;
      loading = true;
      try {
        if (!viewState.views) await loadViews();
        const goTo = openDefault("board");
        if (goTo) { location.hash = routeOfMode(goTo); return false; }
        [teams, people] = await Promise.all([lookupRows("crm_teams"), lookupRows(SALESPERSONS)]); // people: the owners' full names
        if (!Array.isArray(people)) people = [];
        if (boardState.team === null) boardState.team = teams.length ? teams[0].code : "";
        const r = await api(`${API}pipeline?team=${enc(boardState.team)}&salesperson=${enc(boardState.salesperson)}`);
        if (n !== seq || !live()) return false;
        board = r;
        error = null;
      } catch (e) {
        if (n !== seq || !live()) return false;
        error = e;
      }
      loading = false;
      return true;
    },
    render() {
      if (!live()) return;
      const mine = !!boardState.salesperson && user && boardState.salesperson.toLowerCase() === String(user.username || "").toLowerCase();
      const head = pageHead(t("crm.pipe.title"), t("crm.pipe.subtitle"), helpButtonOf(PIPELINE) + viewSwitch("board") + newButton(boardState.team ? `?type=opportunity&team=${enc(boardState.team)}` : "?type=opportunity"));
      const tools = `<div class="card crm-tools"><div class="toolbar">
        <label class="crm-inline">${esc(t("crm.lead.cTeam"))} <select id="crmTeam" data-help-f="team">${`<option value="" ${boardState.team === "" ? "selected" : ""}>${esc(t("crm.pipe.allTeams"))}</option>`}${teams.map((r) => `<option value="${esc(r.code)}" ${r.code === boardState.team ? "selected" : ""}>${esc(r.label || r.code)}</option>`).join("")}</select></label>
        <span class="seg" role="group" aria-label="${esc(t("crm.lead.cSalesperson"))}" data-help-f="salesperson">
          <button type="button" id="crmAll" class="${mine ? "" : "on"}" aria-pressed="${!mine}">${esc(t("crm.pipe.everyone"))}</button>
          <button type="button" id="crmMine" class="${mine ? "on" : ""}" aria-pressed="${mine}">${esc(t("crm.pipe.mine"))}</button></span>
        ${viewsBar("board")}
        ${loading ? `<span class="count" role="status">${esc(t("common.loading"))}</span>` : ""}</div></div>`;
      if (error) {
        $("#view").innerHTML = head + tools + errorCard(error);
        decorateScreen(PIPELINE);
        this.bind();
        return;
      }
      const stages = board.stages;
      const colors = stageColors(stages);
      const drawCard = (c, s) => cardHtml(c, s, { people, canEdit: canEdit(), land: landed.cls(c.iNo, "crm-land"), since: landed.style(c.iNo) });
      const column = (s) => {
        const folded = s.lFold && !boardState.unfolded.has(s.cCode);
        const name = stageName(s);
        const add = can(PIPELINE, "create") && !s.lWon && acceptsCards(s) ? `<a class="btn small crm-add" href="#${LEAD_ROUTE}/new?type=opportunity&team=${enc(boardState.team)}&stage=${enc(s.cCode)}" aria-label="${esc(t("crm.pipe.addIn", { s: name }))}" title="${esc(t("crm.pipe.addIn", { s: name }))}">${icon("plus", 14)}</a>` : "";
        const fold = s.lFold ? `<button type="button" class="btn small crm-fold" data-fold="${esc(s.cCode)}" aria-expanded="${!folded}" aria-label="${esc(t(folded ? "crm.pipe.unfold" : "crm.pipe.fold", { s: name }))}">${icon(folded ? "chevron-right" : "chevron-left", 14)}</button>` : "";
        return `<section class="crm-col ${folded ? "folded" : ""} ${s.lWon ? "won" : ""} ${acceptsCards(s) ? "" : "closed"} ${colors[s.cCode]} ${won.cls(s.cCode, "just-won")}" ${won.style(s.cCode)} data-col="${esc(s.cCode)}" aria-label="${esc(name)}">
          <header class="crm-col-head"><div><h2>${esc(name)}${s.lWon ? ` <span class="badge crm-won">${esc(t("crm.status.won"))}</span>` : ""}${s.lActive === false ? ` <span class="badge off">${esc(t("crm.pipe.inactive"))}</span>` : ""}</h2>
            ${acceptsCards(s) || folded ? "" : `<p class="crm-col-note">${esc(t(s.cCode === "" ? "crm.pipe.noStageHelp" : "crm.pipe.inactiveHelp"))}</p>`}
            <div class="crm-col-sum"><span class="crm-count">${esc(t("crm.pipe.count", { n: fmtInt(s.count) }))}</span>
            ${s.totals.length && !folded ? `<span class="crm-col-total" title="${esc(t("crm.pipe.weighted") + colon() + " " + totalsText(s.totals, "dWeighted"))}">${esc(totalsText(s.totals))}</span><span class="sr-only">${esc(t("crm.pipe.weighted") + colon() + " " + totalsText(s.totals, "dWeighted"))}</span>` : ""}</div></div>
            <div class="crm-col-tools">${folded ? "" : add}${fold}</div></header>
          ${folded ? "" : `<div class="crm-col-body" data-drop="${esc(s.cCode)}">${s.cards.map((c) => drawCard(c, s)).join("") || `<p class="crm-col-empty muted">${esc(t(s.lWon ? "crm.pipe.wonHere" : "crm.pipe.emptyStage"))}</p>`}</div>`}
        </section>`;
      };
      const body = !stages.length
        ? `<div class="card"><div class="empty"><p>${esc(t(boardState.team ? "crm.pipe.noStages" : "crm.pipe.noStagesAll"))}</p>
            ${can("crm.teams") ? `<a class="btn" href="#/crm/stages">${esc(t("crm.pipe.setStages"))}</a>` : ""}</div></div>`
        : `<p class="sr-only" id="crmMoveHint">${esc(t(canEdit() ? "crm.pipe.moveHint" : "crm.pipe.openHint"))}</p>
           <div class="crm-board" role="list">${stages.map((s) => `<div role="listitem" class="crm-col-wrap ${s.lFold && !boardState.unfolded.has(s.cCode) ? "folded" : ""}">${column(s)}</div>`).join("")}</div>
           ${stages.every((s) => !s.cards.length) ? `<p class="help crm-board-empty">${esc(t("crm.pipe.noCards"))}</p>` : ""}`;
      $("#view").innerHTML = head + tools + body + `<div class="sr-only" id="crmLive" aria-live="polite"></div>`;
      decorateScreen(PIPELINE);
      this.bind();
    },
    // Move the card `no` to the stage `to`: refused here when the role may not (close permission for a won stage);
    // drawn at once, put back with the server's message when it refuses.
    async move(no, to, focusAfter) {
      if (busy) return;
      const card = board.stages.flatMap((s) => s.cards).find((c) => c.iNo === no);
      if (!card) return;
      const from = board.stages.find((s) => s.cards.includes(card)), target = stageOf(to);
      const why = moveCheck(from, target, { canEdit: canEdit(), canClose: canClose() });
      if (why === "same") return;
      if (why) { toast(moveRefusalText(why), "error", 5000); return; }
      const before = board, asked = seq;
      board = moveCard(board, no, to);
      busy = true;
      landed.mark(no);
      // moved from the keyboard: the focus follows the card, else (a folded stage, a won card) its column's button
      const draw = () => redraw(() => this.render(), { to: focusAfter ? `[data-card="${no}"]` : "", or: [`[data-fold="${CSS.escape(to)}"]`, "#crmTeam"] });
      draw();
      try {
        await api(`${API}leads/${no}/stage`, { method: "POST", body: { cStage: to } });
        busy = false;
        if (!live()) return;
        if (target.lWon) { toast(t("crm.pipe.wonMsg", { n: card.cName }), "success"); won.mark(to); }
        // the server computed the probability and the totals again
        if (!(await this.load())) return;
        draw();
        // said on the screen just drawn: the previous live region is gone
        if (!target.lWon) announce(t("crm.pipe.moved", { n: card.cName, s: stageName(target) }));
      } catch (e) {
        busy = false;
        if (!live()) return;
        // another team or filter was chosen meanwhile: its own answer (come or coming) is the board, not the one before
        if (asked === seq) {
          board = before;
          landed.mark(no);
          redraw(() => this.render(), { to: focusAfter ? `[data-card="${no}"]` : "" });
        }
        toast(crmErrorText(e), "error", 5000);
      }
    },
    bind() {
      const draw = (to) => redraw(() => this.render(), { to: to || "", or: "#crmTeam" });
      const reload = async (sel) => { loading = true; draw(sel); if (await this.load()) draw(sel); };
      bindViews("board", reload, draw);
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload());
      $("#crmTeam").addEventListener("change", (e) => { boardState.team = e.target.value; reload(); });
      $("#crmAll").addEventListener("click", () => { if (boardState.salesperson) { boardState.salesperson = ""; reload(); } });
      $("#crmMine").addEventListener("click", () => { const me = user ? user.username : ""; if (boardState.salesperson !== me) { boardState.salesperson = me; reload(); } });
      $$("[data-fold]").forEach((b) => b.addEventListener("click", () => {
        const code = b.dataset.fold;
        if (boardState.unfolded.has(code)) boardState.unfolded.delete(code); else boardState.unfolded.add(code);
        draw(`[data-fold="${CSS.escape(code)}"]`);
      }));
      // drag and drop (a mouse, a pen): the columns that refuse the card are marked while it is dragged
      $$("[data-card]").forEach((el) => {
        el.addEventListener("dragstart", (e) => {
          if (!canEdit()) { e.preventDefault(); return; }
          dragged = { no: Number(el.dataset.card), from: el.dataset.stage };
          e.dataTransfer.effectAllowed = "move";
          try { e.dataTransfer.setData("text/plain", el.dataset.card); } catch (x) { /* old browsers */ }
          el.classList.add("dragging");
          $$("[data-col]").forEach((col) => {
            const why = moveCheck(stageOf(dragged.from), stageOf(col.dataset.col), { canEdit: true, canClose: canClose() });
            col.classList.toggle("drop-no", !!why && why !== "same");
            col.classList.toggle("drop-ok", !why);
          });
        });
        el.addEventListener("dragend", () => {
          dragged = null;
          el.classList.remove("dragging");
          $$("[data-col]").forEach((col) => col.classList.remove("drop-no", "drop-ok", "drop-over"));
        });
        // from the keyboard: Shift + ← / → moves the card to the previous / next stage
        el.addEventListener("keydown", (e) => {
          if (!e.shiftKey || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
          e.preventDefault();
          if (!canEdit()) { announce(t("crm.pipe.noEdit")); return; }
          const to = neighbourStage(board.stages, el.dataset.stage, e.key === "ArrowLeft" ? -1 : 1);
          if (to) this.move(Number(el.dataset.card), to.cCode, true);
        });
      });
      $$("[data-col]").forEach((col) => {
        col.addEventListener("dragover", (e) => {
          if (!dragged) return;
          e.preventDefault(); // allows the drop; a refused stage still gets it, to say why
          e.dataTransfer.dropEffect = col.classList.contains("drop-no") ? "none" : "move";
          col.classList.add("drop-over");
        });
        col.addEventListener("dragleave", (e) => { if (!col.contains(e.relatedTarget)) col.classList.remove("drop-over"); });
        col.addEventListener("drop", (e) => {
          e.preventDefault();
          col.classList.remove("drop-over");
          if (!dragged) return;
          const { no } = dragged;
          dragged = null;
          this.move(no, col.dataset.col, false);
        });
      });
    },
  };
}


// ------------------------------------------------------------------ the list
function leadListView() {
  let data = null, teams = [], stages = [], tags = [], people = [], error = null, loading = false;
  let seq = 0;
  const live = navGuard();
  const debounce = debouncer(live);
  const f = listFilters;
  return {
    async load() {
      const n = ++seq;
      loading = true;
      try {
        if (!viewState.views) await loadViews();
        const goTo = openDefault("list");
        if (goTo) { location.hash = routeOfMode(goTo); return false; }
        [teams, stages, tags, people] = await Promise.all(["crm_teams", "crm_stages", "crm_tags", SALESPERSONS].map((k) => lookupRows(k)));
        if (!Array.isArray(people)) people = [];
        const r = await api(`${API}leads?${listQuery(f)}`);
        if (n !== seq || !live()) return false;
        data = r;
        error = null;
      } catch (e) {
        if (n !== seq || !live()) return false;
        error = e;
      }
      loading = false;
      return true;
    },
    render() {
      if (!live()) return;
      const opt = (v, l, cur) => `<option value="${esc(v)}" ${String(v) === String(cur) ? "selected" : ""}>${esc(l)}</option>`;
      const sel = (id, key, label, options) => `<select id="${id}" data-filter="${key}" data-help-f="${key}" aria-label="${esc(label)}">${opt("", label + colon() + " " + t("common.all"), f[key])}${options}</select>`;
      const filters = `<div class="toolbar crm-filters">
        <div class="search-box">${icon("search", 16)}<input type="search" id="crmQ" data-help-f="search" aria-label="${esc(t("crm.list.search"))}" placeholder="${esc(t("crm.list.search"))}" value="${esc(f.q)}"></div>
        ${sel("crmFType", "type", t("crm.lead.cType"), TYPES.map((v) => opt(v, typeLabel(v), f.type)).join(""))}
        ${sel("crmFTeam", "team", t("crm.lead.cTeam"), teams.map((r) => opt(r.code, r.label || r.code, f.team)).join(""))}
        ${sel("crmFStage", "stage", t("crm.lead.cStage"), stages.map((r) => opt(r.code, r.label || r.code, f.stage)).join(""))}
        ${sel("crmFStatus", "status", t("crm.lead.cStatus"), STATUSES.map((v) => opt(v, t("crm.status." + v), f.status)).join(""))}
        <select id="crmFActive" data-filter="active" data-help-f="active" aria-label="${esc(t("crm.list.archived"))}">${opt("true", t("crm.list.activeOnly"), f.active)}${opt("false", t("crm.list.archivedOnly"), f.active)}${opt("", t("crm.list.activeAll"), f.active)}</select>
        ${tags.length ? sel("crmFTag", "tag", t("crm.lead.tags"), tags.map((r) => opt(r.code, r.label || r.code, f.tag)).join("")) : ""}
        ${userControl({ id: "crmFSales", rows: people, value: f.salesperson, empty: t("crm.lead.cSalesperson") + colon() + " " + t("common.all"),
          attrs: `data-help-f="salesperson" aria-label="${esc(t("crm.lead.cSalesperson"))}" ${people.length ? "" : `placeholder="${esc(t("crm.lead.cSalesperson"))}"`}` })}
        <select id="crmSort" data-help-f="sort" aria-label="${esc(t("common.sortBy"))}">${SORTS.map((s) => opt(s, t("crm.sort." + s), f.sort)).join("")}${SORTS.includes(f.sort) ? "" : opt(f.sort, f.sort, f.sort)}</select>
        ${viewsBar("list")}
        <span class="count" role="status">${loading ? esc(t("common.loading")) : data ? esc(t("common.records", { n: fmtInt(data.total) })) : ""}</span></div>`;
      let body;
      if (error) body = `<div class="empty crm-error" role="alert"><p>${esc(crmErrorText(error))}</p><button type="button" class="btn primary" id="crmRetry">${icon("rotate", 16)} ${esc(t("crm.retry"))}</button></div>`;
      else if (!data.items.length) {
        const filtered = ["type", "team", "stage", "salesperson", "status", "tag", "q"].some((k) => f[k]);
        body = `<div class="empty"><p>${esc(t(filtered ? "crm.list.noneFound" : "crm.list.none"))}</p>${!filtered && can(PIPELINE, "create") ? `<a class="btn primary" href="#${LEAD_ROUTE}/new">${icon("plus", 16)} ${esc(t("crm.list.first"))}</a>` : ""}</div>`;
      } else {
        const th = (l, cls = "") => `<th class="${cls}" scope="col">${esc(t(l))}</th>`;
        const td = (l, v, cls = "") => `<td class="${cls}" data-label="${esc(t(l))}">${v}</td>`;
        const cols = viewColumns(viewState.columns);
        const meta = Object.fromEntries(LIST_COLUMNS.map(([k, l, num]) => [k, { l, cls: num ? "num" : "" }]));
        const cell = {
          iNo: (r) => `<a href="#${LEAD_ROUTE}/${r.iNo}">${esc(r.iNo)}</a>`,
          cName: (r) => `<b>${esc(r.cName)}</b>${r.cPartnerName ? `<div class="muted">${esc(r.cPartnerName)}</div>` : ""}${scoreBadge(r)}${duplicateBadge(duplicatesOf(r))}`,
          cType: (r) => esc(typeLabel(r.cType)),
          cTeam: (r) => esc(r.cTeam ? lookupLabel(teams, r.cTeam) : "—"),
          cStage: (r) => esc(r.cStage ? lookupLabel(stages, r.cStage) : "—"),
          cSalesperson: (r) => esc(r.cSalesperson || "—"),
          cCustomer: (r) => esc(r.cCustomer || "—"),
          dExpectedRevenue: (r) => (r.dExpectedRevenue ? esc(crmMoney(r.dExpectedRevenue, r.cCurrency)) : ""),
          dProbability: (r) => esc(probText(r.dProbability)),
          dExpectedClose: (r) => esc(dayText(r.dExpectedClose)),
          cPriority: (r) => stars(r.cPriority),
          cSource: (r) => esc(r.cSource || ""),
          dCreated: (r) => esc(dayText(r.dCreated)),
          cStatus: (r) => statusBadgeCrm(r.cStatus) + (r.lActive ? "" : ` <span class="badge off">${esc(t("crm.list.archivedOne"))}</span>`),
        };
        const rows = data.items.map((r) => `<tr class="clickable" data-href="#${LEAD_ROUTE}/${r.iNo}">
          ${cols.map((k) => td(meta[k].l, cell[k](r), k === "cName" ? "crm-wrap" : meta[k].cls)).join("")}</tr>`).join("");
        body = `<div class="table-wrap"><table class="grid crm-table"><thead><tr>${cols.map((k) => th(meta[k].l, meta[k].cls)).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
          ${pagerHtml(f.page, Math.ceil(data.total / f.size))}`;
      }
      $("#view").innerHTML = pageHead(t("crm.pipe.title"), t("crm.list.subtitle"), helpButtonOf(PIPELINE) + viewSwitch("list") + newButton()) + `<div class="card">${filters}${body}</div>`;
      decorateScreen(PIPELINE);
      this.bind();
    },
    bind() {
      // the focus stays where it is (a filter, a page button), with what is typed in the search meanwhile
      const draw = (to) => {
        const typed = $("#crmQ") ? $("#crmQ").value : "";
        redraw(() => this.render(), { to: to || "", or: ["[data-page]", "#crmSort"] });
        if ($("#crmQ") && document.activeElement === $("#crmQ") && $("#crmQ").value !== typed) $("#crmQ").value = typed;
      };
      const reload = async (to) => {
        loading = true;
        if (await this.load()) draw(to);
      };
      if ($("#crmRetry")) $("#crmRetry").addEventListener("click", () => reload());
      bindViews("list", reload, draw);
      $$("[data-filter]").forEach((s) => s.addEventListener("change", () => { f[s.dataset.filter] = s.value; f.page = 1; reload(); }));
      $("#crmSort").addEventListener("change", (e) => { f.sort = e.target.value; f.page = 1; reload(); });
      $("#crmQ").addEventListener("input", (e) => debounce(() => { f.q = e.target.value; f.page = 1; reload(); }, 350));
      const bySales = (e) => { f.salesperson = e.target.value.trim(); f.page = 1; reload(); };
      if (people.length) $("#crmFSales").addEventListener("change", bySales);
      else $("#crmFSales").addEventListener("input", (e) => debounce(() => bySales(e), 450));
      bindPager($("#view"), f.page, (p) => { f.page = p; reload(); });
      $$("tr[data-href]").forEach((tr) => tr.addEventListener("click", (e) => { if (!e.target.closest("a")) location.hash = tr.dataset.href; }));
    },
  };
}
