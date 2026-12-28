/* PowerERP: Leaving a screen with typed values that are not saved asks first (decisions 0045 C10, 0052): the generic form
   (screens/form.js) and the CRM's lead (screens/crm-dialog.js gives it its own words). */
import { t } from "./core.js";
import { confirmDialog } from "./dialog.js";
import { dropHints, onLeave, setLeaveGuard } from "./state.js";

export const askLeave = async () => !!(await confirmDialog({
  title: t("common.leave.title"), text: t("common.leave.text"), ok: t("common.leave.ok"), cancel: t("common.leave.stay"), danger: true,
}));

// Watches the screen shown until it is left. dirty(): something typed is not saved. Closing or reloading the page asks
// with the browser's own question (as platform-policies.js); a move inside the app (a link, Back) asks with the app's
// dialog and the screen stays, with its values, until the user says to leave; so do another company or branch and
// signing out (mayLeave() of state.js). stay(): draws the screen again.
// The history stays as it was: a refused move is undone by going back to the screen's own entry (not by writing over the
// one reached), and "Leave" makes the same move again.
// Returns allow(): the next move is the screen's own (saved, deleted...), it asks nothing.
// ask(): the question, Promise<true: leave> (the CRM has its own words).
export function guardLeave({ dirty, stay, ask: question = askLeave }) {
  const here = location.hash;
  const nav = typeof window !== "undefined" ? window.navigation : null; // the Navigation API: which entry is where
  const key = nav && nav.currentEntry ? nav.currentEntry.key : null;
  let length = history.length;
  let free = false, asking = false;
  let arrived = null; // set while the browser goes back to the screen's entry
  // How many entries to go to be on the screen's entry again; 0: unknown, or it was replaced
  const wayBack = () => {
    if (key) {
      const mine = nav.entries().findIndex((x) => x.key === key);
      return mine < 0 ? 0 : mine - nav.currentEntry.index;
    }
    if (typeof history.go !== "function") return 0;
    return history.length > length ? -1 : 1; // an older browser: a link adds an entry, Back does not
  };
  const goTo = (n) => new Promise((done) => {
    const end = (ok) => { arrived = null; clearTimeout(late); done(ok); };
    const late = setTimeout(() => end(false), 500);
    arrived = () => end(location.hash === here);
    history.go(n);
  });
  const ask = async () => {
    if (free || !dirty()) return true;
    if (asking) return false;
    asking = true;
    try { return await question(); } finally { asking = false; }
  };
  const onUnload = (e) => { if (!free && dirty()) { e.preventDefault(); e.returnValue = ""; } };
  // The address has changed: called by the app's hashchange listener before it draws another screen (onMove, state.js).
  // true: the screen stays.
  const move = () => {
    if (arrived) { arrived(); return true; } // back on the screen's entry: nothing to draw
    if (free || !dirty()) return false;
    if (location.hash === here) stay(); // the same address "again" (the policy gate): the values are kept
    else undo(location.hash);
    return true;
  };
  const undo = async (to) => {
    let n = wayBack();
    let back = n !== 0 && await goTo(n);
    // an older browser and a wrong guess (a link that replaced an entry ahead adds none): there was nothing that way
    if (!back && n !== 0 && !key && location.hash === to) { n = -n; back = await goTo(n); }
    if (!back) history.replaceState(null, "", here);
    length = history.length;
    if (asking || !(await ask())) { dropHints(); return; } // the screen that was to open is not opened
    free = true;
    if (back) history.go(-n); else location.hash = to;
  };
  window.addEventListener("beforeunload", onUnload);
  const allow = () => { free = true; };
  setLeaveGuard({ move, ask, allow });
  onLeave(() => {
    setLeaveGuard(null);
    window.removeEventListener("beforeunload", onUnload);
  });
  return { allow };
}
