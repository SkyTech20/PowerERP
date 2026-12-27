/* PowerERP: Motion helpers (docs/decisions/0046 D2). A leaf module: it imports nothing. The look of what moves is in
   styles.css; an animation never delays an input, and "reduce motion" (system setting) turns it off here and there. */

const DONE_MS = 900; // the check left on a button once its request has succeeded
const COUNT_MS = 700;
const COUNT_LATE = 250; // a hidden tab draws no frame: the figure is put back this long after its time

export function reducedMotion() {
  return typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
}

const running = new WeakMap(); // button -> the token of its last busy(): an older done() no longer touches it

function clear(button) {
  button.classList.remove("is-busy", "is-done");
  button.removeAttribute("aria-busy");
  const mark = button.querySelector(".btn-state");
  if (mark) mark.remove();
}

// A request of this button is out: a spinner over its text (which stays under it, so the width does not change) and
// aria-busy. Returns done(ok): true shows a check for 900 ms, anything else puts the button back at once. It neither
// disables the button nor stops a second click: the screen's own guard does. No button (a screen drawn over): nothing.
export function busy(button) {
  if (!button) return () => {};
  const token = {};
  if (running.has(button)) clear(button);
  running.set(button, token);
  button.classList.add("is-busy");
  button.setAttribute("aria-busy", "true");
  button.insertAdjacentHTML("beforeend", '<span class="btn-state" aria-hidden="true"></span>');
  let over = false;
  return (ok = false) => {
    if (over || running.get(button) !== token) return;
    over = true;
    clear(button);
    if (!ok || !button.isConnected) return;
    button.classList.add("is-done");
    button.insertAdjacentHTML("beforeend", '<span class="btn-state" aria-hidden="true"></span>');
    setTimeout(() => { if (running.get(button) === token) clear(button); }, DONE_MS);
  };
}

// A figure that counts up to `value` once. The final text is already in `el` (the HTML of the screen): it is put back as
// it was at the end, and a screen reader is given that text only, never the figures in between.
export function countUp(el, value, format = String) {
  const end = Number(value);
  if (!el || !Number.isFinite(end) || end === 0 || reducedMotion() || typeof requestAnimationFrame !== "function") return;
  const final = el.innerHTML;
  let start = null, shown = null, over = false;
  const finish = () => {
    if (over) return;
    over = true;
    if (shown && shown.parentNode === el) el.innerHTML = final; // drawn over meanwhile: left alone
  };
  const frame = (now) => {
    if (over || !el.isConnected) return;
    if (start == null) {
      start = now;
      const said = document.createElement("span");
      said.className = "sr-only";
      said.innerHTML = final;
      shown = document.createElement("span");
      shown.setAttribute("aria-hidden", "true");
      el.textContent = "";
      el.appendChild(said);
      el.appendChild(shown);
    }
    if (shown.parentNode !== el) { over = true; return; }
    const k = Math.min(1, (now - start) / COUNT_MS);
    if (k >= 1) { finish(); return; }
    shown.textContent = format(end * (1 - (1 - k) ** 3));
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
  setTimeout(finish, COUNT_MS + COUNT_LATE);
}
