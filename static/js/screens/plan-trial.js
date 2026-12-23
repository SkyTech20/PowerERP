/* PowerERP: My plan, the Business trial and the seats of the company (decision 0040 §4-§5; GET /api/account/trial,
   POST /api/account/trial, PUT /api/account/seats). The plan of the company (Free / trial), the Start trial button of
   the owner, the countdown banner with the notice of the day (7: help, 23 and 28: reminders), the read / export mode
   after the trial, and the owner's choice of who keeps a seat. Only the owner of the account (`isOwner`, 0040 §16
   wave 6) gets Start trial and the seat choice; the others see who the owner is. A single-client server answers {}:
   nothing is drawn. */
import { $, $$, api, esc, t, toast } from "../core.js";
import { confirmDialog } from "../dialog.js";
import { icon } from "../icons.js";
import { isAdmin } from "../state.js";

const NOTICE_TEXT = { d7: "trial.notice.d7", d23: "trial.notice.reminder", d28: "trial.notice.reminder" };

const errorText = (err) => (t("err." + err.code) !== "err." + err.code ? t("err." + err.code) : t("err.generic"));

// The banner above My plan: { kind, text } while the trial runs (the countdown, then the notice of the day) or in
// read / export mode after it; null otherwise. fmtDay: how a day is written (plan.js)
export function trialBanner(st, fmtDay) {
  const tr = st && st.trial;
  if (!tr) return null;
  if (tr.status === "trialing") {
    const text = [t("trial.banner", { plan: tr.planName || tr.plan || "", n: tr.daysLeft, d: fmtDay(tr.endsAt) })];
    if (tr.notice && NOTICE_TEXT[tr.notice]) text.push(t(NOTICE_TEXT[tr.notice], { n: tr.daysLeft }));
    return { kind: Number(tr.daysLeft) <= 7 ? "warn" : "info", text: text.join(" ") };
  }
  if (st.readOnlyReason === "trial_expired") {
    return { kind: "warn", text: t("trial.ended", { d: fmtDay(tr.endedAt), u: fmtDay(st.readOnlyUntil) }) };
  }
  return null;
}

// The body of PUT /api/account/seats: the members checked, the owner always (the server refuses a list without it)
export function keepBody(seats, checkedIds) {
  const ids = new Set((checkedIds || []).map(Number));
  if (seats && seats.ownerId != null) ids.add(Number(seats.ownerId));
  return { keepUserIds: [...ids].sort((a, b) => a - b) };
}

// Is the signed-in user the owner of the account (GET /api/account/trial `isOwner`)? Only the owner starts the trial
// and chooses the seats (the server answers 403 forbidden/owner to anyone else)
export const isOwner = (st) => !!(st && st.isOwner === true);
// "The owner of the account: Marie Tremblay" ("" when the server names nobody)
export function ownerText(st) {
  const name = st && st.owner && st.owner.name;
  return name ? t("trial.ownerIs", { name }) : "";
}

// The plan the trial gives, named as the server names it in the user's language (GET /api/account/trial `trialPlan`;
// the catalog's names: Business / Opérations, decision 0040), and its days
export const trialPlanName = (st) => (st && st.trialPlan && (st.trialPlan.name || st.trialPlan.code)) || t("trial.defaultPlan");
export const trialDays = (st) => (st && st.trialPlan && Number(st.trialPlan.days)) || 30;

// "2 / 10 seats", "4 / unlimited"
export function seatText(seats) {
  if (!seats) return "";
  const max = seats.limit == null ? t("plan.unlimited") : String(seats.limit);
  return t("trial.seatsUsed", { used: seats.used, max });
}

function planCard(st, fmtDay) {
  const tr = st.trial;
  const badge = st.kind === "trial"
    ? `<span class="badge warn">${esc(t("trial.status.trialing"))}</span>`
    : `<span class="badge yes">${esc(t("plan.status." + (st.status || "active")))}</span>`;
  const lines = [];
  if (tr && tr.status === "trialing") {
    lines.push(t("trial.endsOn", { d: fmtDay(tr.endsAt) }));
    if (tr.aiRuns) lines.push(t("trial.runs", { used: tr.aiRuns.used, allowance: tr.aiRuns.allowance }));
  } else if (tr) {
    lines.push(t("trial.used", { d: fmtDay(tr.endedAt) }));
  }
  const owner = ownerText(st);
  const start = st.trialAvailable
    ? isOwner(st)
      ? `<p class="help">${esc(t("trial.offer", { plan: trialPlanName(st), n: trialDays(st) }))}</p><button type="button" class="btn primary" id="trialStart">${icon("star", 16)} ${esc(t("trial.start"))}</button>`
      : `<p class="help">${esc(owner ? t("trial.offerOwnerOnly", { name: st.owner.name, plan: trialPlanName(st), n: trialDays(st) }) : t("trial.offerAdminOnly", { plan: trialPlanName(st), n: trialDays(st) }))}</p>`
    : "";
  return `<div class="card" id="trialCard"><div class="card-head"><h2>${esc(t("trial.title"))}</h2></div><div class="card-body">
    <p><b>${esc(st.planName || st.plan)}</b> ${badge}</p>
    ${lines.map((l) => `<p class="help">${esc(l)}</p>`).join("")}
    ${st.seats ? `<p class="help">${esc(seatText(st.seats))}</p>` : ""}
    ${owner && !isOwner(st) ? `<p class="help" id="trialOwner">${esc(owner)}</p>` : ""}
    ${start}</div></div>`;
}

// The seats of the company once some are suspended: the owner chooses who keeps one (check boxes and Save); another
// administrator reads the list and who the owner is (no choice: the server would answer 403 forbidden/owner)
function seatsCard(st, fmtDay) {
  const seats = st.seats;
  if (!seats || !isAdmin() || !(seats.suspended > 0 || seats.choiceNeeded)) return "";
  const owner = isOwner(st);
  const rows = (seats.members || []).map((m) => `<tr>
      ${owner ? `<td><input type="checkbox" class="seat-keep" data-help-f="keepUserIds" value="${esc(m.userId)}" aria-label="${esc(t("trial.keep"))}"
        ${m.seatState === "active" ? "checked" : ""} ${m.owner ? "checked disabled" : ""}></td>` : ""}
      <td data-label="${esc(t("trial.member"))}"><b>${esc(m.name || m.username)}</b>${m.owner ? ` <span class="badge yes">${esc(t("trial.owner"))}</span>` : ""}</td>
      <td data-label="${esc(t("trial.lastLogin"))}">${esc(m.lastLogin ? fmtDay(m.lastLogin) : t("trial.never"))}</td>
      <td data-label="${esc(t("plan.status"))}"><span class="badge ${m.seatState === "active" ? "yes" : "no"}">${esc(t("trial.seat." + m.seatState))}</span></td></tr>`).join("");
  const name = (st.owner && st.owner.name) || "";
  return `<div class="card" id="seatsCard"><div class="card-head"><h2>${esc(t("trial.seats"))}</h2></div><div class="card-body">
    ${seats.choiceNeeded ? `<div class="alert warn">${esc(t(owner ? "trial.chooseSeats" : "trial.chooseSeatsOwner", { n: seats.limit == null ? "∞" : seats.limit, name }))}</div>` : ""}
    <p class="help">${esc(t("trial.seatsHelp"))} ${esc(seatText(seats))}</p>
    ${owner ? "" : `<p class="help">${esc(name ? t("trial.seatsOwnerOnly", { name }) : t("trial.seatsOwnerOnlyAnon"))}</p>`}
    <div class="table-wrap"><table class="grid list-grid"><tbody>${rows}</tbody></table></div>
    ${owner ? `<div class="form-actions"><button type="button" class="btn primary" id="seatsSave">${icon("check", 16)} ${esc(t("trial.saveSeats"))}</button></div>` : ""}</div></div>`;
}

// The cards of the trial and the seats ("" on a single-client server: GET /api/account/trial answered {})
export function trialCards(st, fmtDay) {
  if (!st || !st.plan) return "";
  const banner = trialBanner(st, fmtDay);
  return (banner ? `<div class="alert ${banner.kind}" id="trialBanner">${esc(banner.text)}</div>` : "") + planCard(st, fmtDay) + seatsCard(st, fmtDay);
}

// The buttons of the cards; reload(): read the plan again and draw the screen; live(): the screen is still shown
export function bindTrial(st, reload, live) {
  const start = $("#trialStart");
  if (start) start.addEventListener("click", async () => {
    const ok = await confirmDialog({ title: t("trial.start"), text: t("trial.startSure", { plan: trialPlanName(st), n: trialDays(st) }), ok: t("trial.start") });
    if (!ok || !live()) return;
    start.disabled = true;
    try {
      await api("account/trial", { method: "POST", body: {} });
      toast(t("trial.started"), "success", 6000);
      await reload();
    } catch (err) {
      toast(errorText(err), "error");
      if (live()) start.disabled = false;
    }
  });
  const save = $("#seatsSave");
  if (save) save.addEventListener("click", async () => {
    const checked = [...$$(".seat-keep")].filter((b) => b.checked).map((b) => Number(b.value));
    save.disabled = true;
    try {
      await api("account/seats", { method: "PUT", body: keepBody(st.seats, checked) });
      toast(t("trial.seatsSaved"), "success");
      await reload();
    } catch (err) {
      const info = err.info || {};
      toast(errorText(err) + (info.limit != null ? ` (${info.used} / ${info.limit})` : ""), "error");
      if (live()) save.disabled = false;
    }
  });
}
