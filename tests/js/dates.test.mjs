// The date filters (static/js/core.js: dateComplete, onDateFilter): checks that need no browser.
// Run from the PowerERP folder (the CI runs the same):
//   node --test tests/js/forms.test.mjs tests/js/access.test.mjs tests/js/help.test.mjs tests/js/dates.test.mjs tests/js/core.test.mjs tests/js/nav.test.mjs tests/js/imports.test.mjs
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import test, { mock } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static");
globalThis.window = { ERP_I18N: { en: {} }, addEventListener() {} };
globalThis.localStorage = { getItem: () => "en", setItem() {} };
const { dateComplete, onDateFilter, reloadKeepingFocus, renderKeepingFocus } = await import(pathToFileURL(join(STATIC, "js", "core.js")).href);

// a stand-in for an <input type="date">: fire(value) dispatches "change" as the browser would, emit(ev, e) any other event
// defaultValue is the value the screen rendered (its value="..." attribute)
function fakeInput(defaultValue = "") {
  const handlers = {};
  const el = { value: defaultValue, defaultValue, isConnected: true, validity: { badInput: false }, addEventListener: (ev, h) => { (handlers[ev] = handlers[ev] || []).push(h); } };
  el.emit = (ev, e = {}) => (handlers[ev] || []).forEach((h) => h({ target: el, ...e }));
  el.fire = (value, badInput = false) => { el.value = value; el.validity.badInput = badInput; el.emit("change"); };
  return el;
}

// runs body(el, seen, tick, hows) with fake timers: tick(ms) moves the clock, seen the values sent, hows their 2nd arg
function withInput(body, { delay, rendered = "" } = {}) {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const el = fakeInput(rendered), seen = [], hows = [];
    onDateFilter(el, (v, how) => { seen.push(v); hows.push(how); }, delay);
    body(el, seen, (ms) => mock.timers.tick(ms), hows);
  } finally {
    mock.timers.reset();
  }
}

test("dateComplete: a full ISO date with a 4-digit year is complete", () => {
  for (const v of ["2026-01-31", "1000-01-01", "1999-12-31", "9999-06-15"]) assert.equal(dateComplete(v), true, v);
});

test("dateComplete: the years seen while typing 2026 digit by digit are not complete", () => {
  for (const v of ["0002-11-28", "0020-11-28", "0202-11-28", "0999-12-31"]) assert.equal(dateComplete(v), false, v);
});

test("dateComplete: empty, partial or malformed values are not complete", () => {
  for (const v of ["", null, undefined, "2026", "2026-11", "2026-1-5", "26-11-28", "2026-13-01", "2026-00-10", "2026-11-00", "2026-11-32", "abcd-ef-gh", "2026-11-28T00:00"]) {
    assert.equal(dateComplete(v), false, String(v));
  }
});

test("onDateFilter: typing the year calls back only once the date is complete, after the delay", () => withInput((el, seen, tick) => {
  for (const v of ["0002-11-28", "0020-11-28", "0202-11-28"]) { el.fire(v); tick(100); }
  tick(1000);
  assert.deepEqual(seen, [], "a partial year is never sent");
  el.fire("2026-11-28");
  tick(499);
  assert.deepEqual(seen, []);
  tick(1);
  assert.deepEqual(seen, ["2026-11-28"]);
}));

test("onDateFilter: several quick changes give one call with the last value", () => withInput((el, seen, tick) => {
  el.fire("2026-01-28"); tick(200); // retyping the month 12: 01 first
  el.fire("2026-12-28"); tick(200);
  el.fire("2026-12-03"); tick(200); // then the day 31: 03 first
  el.fire("2026-12-31");
  tick(500);
  assert.deepEqual(seen, ["2026-12-31"]);
}));

test("onDateFilter: a value that is not eligible cancels the pending call", () => withInput((el, seen, tick) => {
  el.fire("2026-11-28"); tick(100);
  el.fire("0002-11-28");
  tick(1000);
  el.emit("blur");
  assert.deepEqual(seen, []);
}));

test("onDateFilter: blur and Enter send the pending value at once, only once", () => withInput((el, seen, tick) => {
  el.fire("2026-03-15");
  el.emit("blur");
  assert.deepEqual(seen, ["2026-03-15"]);
  tick(1000);
  el.emit("blur");
  assert.deepEqual(seen, ["2026-03-15"], "nothing left to send");
  el.fire("2026-03-16");
  el.emit("keydown", { key: "Tab" });
  assert.deepEqual(seen, ["2026-03-15"]);
  el.emit("keydown", { key: "Enter" });
  assert.deepEqual(seen, ["2026-03-15", "2026-03-16"]);
}));

test("onDateFilter: with a delay of 0, a date picked in the calendar is sent on the next tick", () => withInput((el, seen, tick) => {
  el.fire("2026-03-15");
  tick(0);
  assert.deepEqual(seen, ["2026-03-15"]);
}, { delay: 0 }));

test("onDateFilter: clearing the field calls back with an empty value, a half-typed date does not", () => withInput((el, seen, tick) => {
  el.fire("", true); // some segments still blank
  tick(1000);
  assert.deepEqual(seen, []);
  el.fire("");
  tick(500);
  assert.deepEqual(seen, [""]);
}));

test("onDateFilter: the call after the pause says fromTimer, blur and Enter do not", () => withInput((el, seen, tick, hows) => {
  el.fire("2026-03-15");
  tick(500);
  el.fire("2026-03-16");
  el.emit("blur");
  el.fire("2026-03-17");
  el.emit("keydown", { key: "Enter" });
  assert.deepEqual(seen, ["2026-03-15", "2026-03-16", "2026-03-17"]);
  assert.deepEqual(hows.map((h) => h.fromTimer), [true, false, false]);
}));

test("onDateFilter: emptying a rendered date from the keyboard clears the filter on blur", () => withInput((el, seen, tick) => {
  el.fire("", true); // the first Backspace: the other segments still hold a value, and no more "change" follows
  tick(1000);
  assert.deepEqual(seen, []);
  el.emit("blur");
  assert.deepEqual(seen, [""]);
  el.emit("blur");
  assert.deepEqual(seen, [""], "sent once");
}, { rendered: "2026-03-15" }));

test("onDateFilter: Enter in an emptied field clears the filter too", () => withInput((el, seen) => {
  el.fire("", true);
  el.emit("keydown", { key: "Enter" });
  assert.deepEqual(seen, [""]);
}, { rendered: "2026-03-15" }));

test("onDateFilter: blur on an input rendered empty sends nothing", () => withInput((el, seen, tick) => {
  el.emit("blur");
  el.fire("", true);
  tick(1000);
  el.emit("blur");
  assert.deepEqual(seen, []);
}));

test("onDateFilter: nothing is sent once the input has left the page", () => withInput((el, seen, tick) => {
  el.fire("2026-03-15");
  el.isConnected = false; // the user opened another screen before the pause ended
  tick(1000);
  el.emit("blur");
  assert.deepEqual(seen, []);
}));

// reloadKeepingFocus: a fake page whose render() replaces the inputs, as the screens' render does with #view
function fakePage() {
  const page = { body: { name: "body" }, inputs: {}, renders: 0 };
  const make = (id) => { const el = { id: id.slice(1), focus: () => { page.activeElement = el; } }; page.inputs[id] = el; return el; };
  page.make = make;
  page.render = () => { page.renders += 1; const was = page.activeElement; Object.keys(page.inputs).forEach(make); if (Object.values(page.inputs).indexOf(was) < 0) page.activeElement = page.body; };
  page.activeElement = page.body;
  globalThis.document = { get activeElement() { return page.activeElement; }, body: page.body, querySelector: (id) => page.inputs[id] || null, getElementById: (id) => page.inputs["#" + id] || null };
  make("#from"); make("#other");
  return page;
}

test("reloadKeepingFocus: the date input keeps the focus when the user stayed in it", async () => {
  const page = fakePage();
  page.inputs["#from"].focus();
  assert.equal(await reloadKeepingFocus("#from", async () => true, page.render), true);
  assert.equal(page.renders, 1);
  assert.equal(page.activeElement, page.inputs["#from"], "the new input has the focus");
});

test("reloadKeepingFocus: no focus is stolen when the user moved to another control during the load", async () => {
  const page = fakePage();
  page.inputs["#from"].focus();
  await reloadKeepingFocus("#from", async () => { page.inputs["#other"].focus(); return true; }, page.render);
  assert.notEqual(page.activeElement, page.inputs["#from"]);
});

test("reloadKeepingFocus: no focus when the input did not have it, or no input is named", async () => {
  const page = fakePage();
  page.inputs["#other"].focus();
  await reloadKeepingFocus("#from", async () => true, page.render);
  assert.notEqual(page.activeElement, page.inputs["#from"]);
  await reloadKeepingFocus(false, async () => true, page.render);
  assert.equal(page.renders, 2);
});

test("reloadKeepingFocus: a stale load renders nothing", async () => {
  const page = fakePage();
  page.inputs["#from"].focus();
  assert.equal(await reloadKeepingFocus("#from", async () => false, page.render), false);
  assert.equal(page.renders, 0);
});

test("renderKeepingFocus: the control the user moved to keeps the focus after the render", () => {
  const page = fakePage();
  page.inputs["#other"].focus();
  renderKeepingFocus(page.render, "#from");
  assert.equal(page.renders, 1);
  assert.equal(page.activeElement, page.inputs["#other"], "the new #other has the focus");
});

test("renderKeepingFocus: the skipped date input and the page body get no focus back", () => {
  const page = fakePage();
  page.inputs["#from"].focus();
  renderKeepingFocus(page.render, "#from");
  assert.equal(page.activeElement, page.body);
  renderKeepingFocus(page.render, "#from");
  assert.equal(page.activeElement, page.body);
  assert.equal(page.renders, 2);
});
