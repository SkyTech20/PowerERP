// My plan: the Business trial and the seats (decision 0040 §4-§5, static/js/screens/plan-trial.js): the countdown
// banner and its notices, the read / export mode after the trial, the seats kept (the owner always), and nothing on a
// single-client server. Run from the PowerERP folder: node --test tests/js/
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { addEventListener() {}, scrollTo() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => "en", setItem() {} };
globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.document = { querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, documentElement: { classList: { contains: () => false } } };
globalThis.location = { hash: "#/", href: "http://x/#/" };

const load = (p) => import(pathToFileURL(join(STATIC, "js", ...p.split("/"))).href);
const S = await load("state.js");
const T = await load("screens/plan-trial.js");
const day = (v) => (v ? String(v).slice(0, 10) : "—");

const TRIAL = {
  plan: "BUSINESS", planName: "Business", kind: "trial", status: "trialing", trialAvailable: false,
  trial: { plan: "BUSINESS", planName: "Business", status: "trialing", startedAt: "2026-12-22T15:04:00Z", endsAt: "2027-01-21T15:04:00Z", endedAt: null, daysLeft: 7, notice: "d23", aiRuns: { allowance: 30, used: 4, reserved: 0 } },
  readOnlyReason: null, readOnlyUntil: null,
  seats: { limit: 10, used: 2, suspended: 0, choiceNeeded: false, ownerId: 1, members: [] },
};
const ADMIN = { username: "ana", name: "Ana", role: "ADMIN", isAdmin: true, permissions: [] };

test("the banner: the countdown with the notice of the day, then the read / export mode", () => {
  const b = T.trialBanner(TRIAL, day);
  assert.equal(b.kind, "warn"); // 7 days or less
  assert.match(b.text, /^Business trial: 7 days left, it ends on 2027-01-21\. Pick a plan before the end/);
  assert.equal(T.trialBanner({ ...TRIAL, trial: { ...TRIAL.trial, daysLeft: 20, notice: "d7" } }, day).kind, "info");
  assert.match(T.trialBanner({ ...TRIAL, trial: { ...TRIAL.trial, notice: "d7" } }, day).text, /One week in/);
  const ended = { ...TRIAL, kind: "tier", plan: "FREE", trial: { ...TRIAL.trial, status: "expired", endedAt: "2027-01-21T15:04:00Z" }, readOnlyReason: "trial_expired", readOnlyUntil: "2028-01-21T15:04:00Z" };
  assert.match(T.trialBanner(ended, day).text, /^The trial ended on 2027-01-21: .* read and export only until 2028-01-21/);
  assert.equal(T.trialBanner({ ...ended, readOnlyReason: null }, day), null);
  assert.equal(T.trialBanner({ plan: "FREE", trial: null }, day), null);
});

test("the seats kept: the members checked and the owner always; the count with its limit", () => {
  assert.deepEqual(T.keepBody({ ownerId: 1 }, ["8", 4]), { keepUserIds: [1, 4, 8] });
  assert.deepEqual(T.keepBody({ ownerId: null }, []), { keepUserIds: [] });
  assert.equal(T.seatText({ limit: 1, used: 2 }), "Seats: 2 / 1");
  assert.equal(T.seatText({ limit: null, used: 4 }), "Seats: 4 / unlimited");
});

test("the cards: nothing on a single-client server; Start trial for the administrator; the seat choice after the trial", () => {
  assert.equal(T.trialCards({}, day), "");
  S.setUser(ADMIN);
  const free = { plan: "FREE", planName: "Free", kind: "tier", status: "active", trialAvailable: true, trial: null, isOwner: true, seats: { limit: 1, used: 1, suspended: 0, ownerId: 1, members: [] } };
  assert.match(T.trialCards(free, day), /id="trialStart"/);
  assert.doesNotMatch(T.trialCards({ ...free, trialAvailable: false }, day), /trialStart/);
  assert.doesNotMatch(T.trialCards(free, day), /seatsCard/); // nobody suspended: no choice to make
  const after = {
    ...free, trialAvailable: false, trial: { ...TRIAL.trial, status: "expired", endedAt: "2027-01-21T15:04:00Z" }, readOnlyReason: "trial_expired", readOnlyUntil: "2028-01-21T15:04:00Z",
    seats: { limit: 1, used: 1, suspended: 1, choiceNeeded: true, ownerId: 1, members: [
      { userId: 1, name: "Ana", owner: true, seatState: "active", lastLogin: "2027-01-20T10:00:00Z" },
      { userId: 8, name: "Luc", owner: false, seatState: "suspended", lastLogin: null },
    ] },
  };
  const html = T.trialCards(after, day);
  assert.match(html, /id="trialBanner"/);
  assert.match(html, /id="seatsCard"/);
  assert.match(html, /value="1"[^>]*checked disabled/); // the owner keeps a seat
  assert.match(html, /value="8"(?![^>]*checked)/);
  S.setUser({ ...ADMIN, isAdmin: false, role: "USER" });
  assert.doesNotMatch(T.trialCards(after, day), /seatsCard|trialStart/);
});

// Wave 6 (task E): only the owner of the account starts the trial and chooses the seats; the others see who it is
test("Start trial and the seat choice are the owner's; another administrator sees who the owner is", () => {
  const owner = { userId: 1, name: "Ana Tremblay" };
  const free = { plan: "FREE", planName: "Free", kind: "tier", status: "active", trialAvailable: true, trial: null, owner, isOwner: true, seats: { limit: 1, used: 1, suspended: 0, ownerId: 1, members: [] } };
  S.setUser(ADMIN);
  assert.equal(T.isOwner(free), true);
  assert.equal(T.isOwner({ ...free, isOwner: false }), false);
  assert.equal(T.isOwner({ ...free, isOwner: undefined }), false); // the server says it, or it is not the owner
  assert.equal(T.ownerText(free), "Owner of the account: Ana Tremblay.");
  assert.equal(T.ownerText({ ...free, owner: null }), "");
  assert.match(T.trialCards(free, day), /id="trialStart"/);
  assert.doesNotMatch(T.trialCards(free, day), /id="trialOwner"/); // the owner is not told about itself
  const other = { ...free, isOwner: false };
  const html = T.trialCards(other, day);
  assert.doesNotMatch(html, /trialStart/);
  assert.match(html, /Only the owner of the account, Ana Tremblay, can start the free 30-day trial of the Business plan\./);
  assert.match(html, /id="trialOwner">Owner of the account: Ana Tremblay\./);
  const after = {
    ...other, trialAvailable: false, trial: { ...TRIAL.trial, status: "expired", endedAt: "2027-01-21T15:04:00Z" }, readOnlyReason: "trial_expired", readOnlyUntil: "2028-01-21T15:04:00Z",
    seats: { limit: 1, used: 1, suspended: 1, choiceNeeded: true, ownerId: 1, members: [
      { userId: 1, name: "Ana Tremblay", owner: true, seatState: "active", lastLogin: "2027-01-20T10:00:00Z" },
      { userId: 8, name: "Luc", owner: false, seatState: "suspended", lastLogin: null },
    ] },
  };
  const seats = T.trialCards(after, day);
  assert.match(seats, /id="seatsCard"/); // the list stays readable
  assert.doesNotMatch(seats, /seat-keep|seatsSave/); // no check box, no Save
  assert.match(seats, /Only the owner of the account, Ana Tremblay, chooses who keeps a seat\./);
  assert.match(seats, /The owner of the account, Ana Tremblay, chooses who keeps it/);
  const mine = T.trialCards({ ...after, isOwner: true }, day);
  assert.match(mine, /class="seat-keep"/);
  assert.match(mine, /<div class="form-actions"><button type="button" class="btn primary" id="seatsSave">/);
  for (const l of ["en", "fr"]) for (const k of ["trial.ownerIs", "trial.offerOwnerOnly", "trial.chooseSeatsOwner", "trial.seatsOwnerOnly", "trial.seatsOwnerOnlyAnon"]) assert.ok(window.ERP_I18N[l][k], `${l} ${k}`);
});

test("the trial plan is named as the server names it, in each language (A-10), with its days", () => {
  const st = { plan: "FREE", planName: "Gratuit", kind: "tier", status: "active", trialAvailable: true, isOwner: true, trialPlan: { code: "BUSINESS", name: "Opérations", days: 30 } };
  assert.equal(T.trialPlanName(st), "Opérations");
  assert.equal(T.trialDays(st), 30);
  assert.match(T.trialCards(st, day), /Try the Opérations plan free for 30 days/);
  assert.equal(T.trialPlanName({}), "Business"); // an older server: the catalog's default name
});
