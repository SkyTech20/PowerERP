// A small DOM for the tests that drive a screen for real (no dependency: the project has none): innerHTML is parsed,
// querySelector(All) works on the tree, the controls have a value, a focus and events that go up to the window.
// Only what the screens use. The focus follows the browser: a disabled, hidden or inert control does not take it, and it is
// lost (back to the body) when its element leaves the page.
const VOID = new Set(["input", "br", "hr", "img", "meta", "link", "col", "source"]);
const TEXT_ONLY = new Set(["textarea", "script", "style", "title"]);
const ENT = { amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'", nbsp: "\u00a0" };
const decode = (s) => s.replace(/&(amp|lt|gt|quot|#39|nbsp);/g, (_, k) => ENT[k]);
const encode = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
const dashed = (s) => s.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase());

function target(o) {
  const on = [];
  o.addEventListener = (type, fn, opt) => { on.push({ type, fn, capture: opt === true || !!(opt && opt.capture) }); };
  o.removeEventListener = (type, fn, opt) => {
    const i = on.findIndex((l) => l.type === type && l.fn === fn && l.capture === (opt === true || !!(opt && opt.capture)));
    if (i >= 0) on.splice(i, 1);
  };
  o.listeners = on;
  // capture null: every listener, in the order they were added
  o.hear = (e, capture) => { for (const l of [...on]) if (!e.stopped && l.type === e.type && (capture === null || l.capture === capture)) e.results.push(l.fn.call(o, e)); };
  return o;
}

class El {
  constructor(tag, doc) {
    target(this);
    this.tagName = tag.toUpperCase(); this.doc = doc; this.attrs = new Map(); this.childNodes = []; this.parentNode = null; this.style = {}; this.scrollLeft = 0;
    this.dataset = new Proxy({}, {
      get: (_, k) => (typeof k === "string" ? this.getAttribute("data-" + dashed(k)) ?? undefined : undefined),
      set: (_, k, v) => { this.setAttribute("data-" + dashed(k), v); return true; },
      has: (_, k) => this.attrs.has("data-" + dashed(String(k))),
      deleteProperty: (_, k) => { this.attrs.delete("data-" + dashed(k)); return true; },
      ownKeys: () => [...this.attrs.keys()].filter((a) => a.startsWith("data-")).map((a) => camel(a.slice(5))),
      getOwnPropertyDescriptor: () => ({ enumerable: true, configurable: true }),
    });
    const list = () => (this.getAttribute("class") || "").split(/\s+/).filter(Boolean);
    const put = (a) => this.setAttribute("class", a.join(" "));
    this.classList = {
      contains: (c) => list().includes(c), add: (...c) => put([...new Set([...list(), ...c])]), remove: (...c) => put(list().filter((x) => !c.includes(x))),
      toggle: (c, on = !list().includes(c)) => { if (on) this.classList.add(c); else this.classList.remove(c); return on; },
    };
  }
  get localName() { return this.tagName.toLowerCase(); }
  getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
  setAttribute(k, v) { this.attrs.set(k, String(v)); }
  hasAttribute(k) { return this.attrs.has(k); }
  removeAttribute(k) { this.attrs.delete(k); }
  get children() { return this.childNodes.filter((n) => n instanceof El); }
  get firstElementChild() { return this.children[0] || null; }
  get parentElement() { return this.parentNode instanceof El ? this.parentNode : null; }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === this.doc.documentElement; }
  contains(n) { for (let x = n; x; x = x.parentNode) if (x === this) return true; return false; }
  // ---- content
  get textContent() { return this.childNodes.map((n) => (typeof n === "string" ? n : n.textContent)).join(""); }
  set textContent(v) { this.clear(); if (v !== "" && v != null) this.childNodes.push(String(v)); }
  get innerHTML() { return this.childNodes.map((n) => (typeof n === "string" ? encode(n) : n.outerHTML)).join(""); }
  set innerHTML(html) { this.clear(); parse(String(html), this); }
  get outerHTML() {
    const a = [...this.attrs].map(([k, v]) => ` ${k}="${encode(v).replace(/"/g, "&quot;")}"`).join("");
    return `<${this.localName}${a}>` + (VOID.has(this.localName) ? "" : `${this.innerHTML}</${this.localName}>`);
  }
  clear() { this.childNodes.forEach((n) => { if (n instanceof El) { n.lostFocus(); n.parentNode = null; } }); this.childNodes = []; }
  lostFocus() { if (this.contains(this.doc.activeElement)) this.doc.activeElement = this.doc.body; }
  appendChild(n) { if (n.parentNode) n.remove(); n.parentNode = this; this.childNodes.push(n); return n; }
  remove() { if (!this.parentNode) return; this.lostFocus(); this.parentNode.childNodes = this.parentNode.childNodes.filter((x) => x !== this); this.parentNode = null; }
  insertAdjacentHTML(where, html) {
    const box = new El("div", this.doc);
    parse(html, box);
    const kids = box.childNodes, inside = where === "beforeend" || where === "afterbegin", host = inside ? this : this.parentNode;
    kids.forEach((n) => { if (n instanceof El) n.parentNode = host; });
    const i = inside ? (where === "beforeend" ? this.childNodes.length : 0) : host.childNodes.indexOf(this) + (where === "afterend" ? 1 : 0);
    host.childNodes.splice(i, 0, ...kids);
  }
  // ---- controls
  get options() { return this.localName === "select" ? this.querySelectorAll("option") : undefined; }
  add(o) { this.appendChild(o); }
  get type() { return this.localName === "select" ? "select-one" : this.localName === "textarea" ? "textarea" : this.getAttribute("type") || (this.localName === "button" ? "submit" : "text"); }
  set type(v) { this.setAttribute("type", v); }
  get value() {
    if (this.localName === "option") return this.getAttribute("value") ?? this.textContent;
    if (this.localName === "select") {
      const o = this.options;
      return this.picked !== undefined ? this.picked : ((o.filter((x) => x.hasAttribute("selected")).pop() || o[0] || { value: "" }).value);
    }
    if (this.typed !== undefined) return this.typed;
    return this.localName === "textarea" ? this.textContent.replace(/^\n/, "") : this.getAttribute("value") ?? "";
  }
  set value(v) {
    if (this.localName === "select") this.picked = this.options.some((o) => o.value === String(v)) ? String(v) : "";
    else this.typed = String(v);
  }
  get checked() { return this.ticked !== undefined ? this.ticked : this.hasAttribute("checked"); }
  set checked(v) { this.ticked = !!v; }
  get selectionStart() { return this.typed !== undefined || ["text", "textarea"].includes(this.type) ? this.caret ?? 0 : null; }
  get selectionEnd() { return this.selectionStart; }
  setSelectionRange(a) { this.caret = a; }
  get visible() { for (let x = this; x; x = x.parentElement) if (x.hidden || x.hasAttribute("inert")) return false; return true; }
  focus() {
    const can = ["input", "select", "textarea", "button"].includes(this.localName) || (this.localName === "a" && this.hasAttribute("href")) || this.hasAttribute("tabindex");
    if (can && !this.disabled && this.isConnected && this.visible) this.doc.activeElement = this;
  }
  click() { fire(this, "click"); }
  blur() { if (this.doc.activeElement === this) this.doc.activeElement = this.doc.body; }
  // ---- search
  matches(sel) { return parseSel(sel).some((s) => matchAll(this, s)); }
  closest(sel) { for (let x = this; x; x = x.parentElement) if (x.matches(sel)) return x; return null; }
  querySelectorAll(sel) {
    const s = parseSel(sel), out = [];
    const walk = (n) => n.children.forEach((c) => { if (s.some((x) => matchAll(c, x))) out.push(c); walk(c); });
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
  scrollIntoView() {}
}
for (const p of ["disabled", "hidden"]) Object.defineProperty(El.prototype, p, {
  get() { return this.hasAttribute(p); }, set(v) { if (v) this.setAttribute(p, ""); else this.removeAttribute(p); },
});
for (const [p, a] of [["id", "id"], ["className", "class"], ["title", "title"], ["href", "href"]]) Object.defineProperty(El.prototype, p, {
  get() { return this.getAttribute(a) ?? ""; }, set(v) { this.setAttribute(a, v); },
});

function parse(html, root) {
  const re = /<!--[\s\S]*?-->|<\/([\w-]+)\s*>|<([a-zA-Z][\w-]*)/g;
  const attr = /\s*(?:(\/?>)|([^\s=>/"']+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+)))?|\/)/y;
  let at = root, i = 0, m;
  const text = (s) => { if (s) at.childNodes.push(decode(s)); };
  while ((m = re.exec(html))) {
    text(html.slice(i, m.index));
    i = re.lastIndex;
    if (m[1]) {
      let x = at;
      while (x !== root && x.localName !== m[1].toLowerCase()) x = x.parentNode;
      if (x !== root) at = x.parentNode;
    } else if (m[2]) {
      const el = new El(m[2], root.doc);
      let a, end = "";
      attr.lastIndex = i;
      while (!end) {
        a = attr.exec(html);
        if (!a) throw new Error("minidom: broken tag: " + html.slice(m.index, m.index + 200));
        if (a[1]) end = a[1];
        else if (a[2] && !el.attrs.has(a[2])) el.setAttribute(a[2], decode(a[3] ?? a[4] ?? a[5] ?? ""));
      }
      i = re.lastIndex = attr.lastIndex;
      el.parentNode = at;
      at.childNodes.push(el);
      if (end === "/>" || VOID.has(el.localName)) continue;
      if (TEXT_ONLY.has(el.localName)) {
        const close = html.toLowerCase().indexOf(`</${el.localName}`, i);
        const stop = close < 0 ? html.length : close;
        if (stop > i) el.childNodes.push(decode(html.slice(i, stop)));
        i = re.lastIndex = html.indexOf(">", stop) + 1 || html.length;
      } else at = el;
    }
  }
  text(html.slice(i));
}

const cache = new Map();
function parseSel(sel) {
  if (cache.has(sel)) return cache.get(sel);
  const out = [[]];
  const re = /\s*(,)\s*|\s*(>)\s*|(\s+)|([\w-]+|\*)|#((?:\\.|[\w-])+)|\.((?:\\.|[\w-])+)|\[([\w-]+)(?:="((?:\\.|[^"\\])*)"|=([\w-]+))?\]|:(not|has)\(([^()]*)\)|:([\w-]+)/y;
  let cur = null, rel = " ";
  const part = () => { if (!cur) { cur = { rel, tests: [] }; out[out.length - 1].push(cur); } return cur.tests; };
  const plain = (s) => s.replace(/\\(.)/g, "$1");
  const src = sel.trim();
  re.lastIndex = 0;
  while (re.lastIndex < src.length) {
    const m = re.exec(src);
    if (!m) throw new Error("minidom: selector not supported: " + sel);
    if (m[1]) { out.push([]); cur = null; rel = " "; } else if (m[2]) { cur = null; rel = ">"; } else if (m[3]) { cur = null; rel = " "; }
    else if (m[4]) { const tag = m[4].toLowerCase(); part().push((e) => tag === "*" || e.localName === tag); }
    else if (m[5]) { const v = plain(m[5]); part().push((e) => e.id === v); }
    else if (m[6]) { const v = plain(m[6]); part().push((e) => e.classList.contains(v)); }
    else if (m[7]) { const k = m[7], v = m[8] !== undefined ? plain(m[8]) : m[9]; part().push((e) => (v === undefined ? e.hasAttribute(k) : e.getAttribute(k) === v)); }
    else if (m[10]) { const [how, inner] = [m[10], m[11]]; part().push((e) => (how === "not" ? !e.matches(inner) : !!e.querySelector(inner))); }
    else { const p = m[12]; part().push((e) => (p === "checked" ? e.checked : p === "disabled" ? e.disabled : false)); }
  }
  cache.set(sel, out);
  return out;
}
function matchAll(e, parts, i = parts.length - 1) {
  if (i < 0) return true;
  if (!parts[i].tests.every((f) => f(e))) return false;
  if (i === 0) return true;
  for (let up = e.parentElement; up; up = up.parentElement) {
    if (matchAll(up, parts, i - 1)) return true;
    if (parts[i].rel === ">") return false;
  }
  return false;
}

// An event on an element (or the window), as the browser sends it. Resolves once the async handlers have ended.
export function fire(el, type, init = {}) {
  const e = { type, target: el, defaultPrevented: false, stopped: false, results: [], ...init,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, stopImmediatePropagation() { this.stopped = true; } };
  const path = [];
  for (let x = el; x instanceof El; x = x.parentNode) path.push(x);
  if (el instanceof El) path.push(el.doc, el.doc.defaultView);
  else path.push(el);
  if (type === "click" && el.disabled) return Object.assign(Promise.resolve(e), { event: e });
  if (path.length === 1) path[0].hear(e, null); // sent to the window itself (hashchange): capture does not count there
  else {
    for (const x of [...path].reverse()) x.hear(e, true);
    for (const x of path) x.hear(e, false);
  }
  if (type === "click" && !e.defaultPrevented && el instanceof El && el.localName === "button" && el.type === "submit") {
    const form = el.closest("form");
    if (form) e.results.push(fire(form, "submit"));
  }
  return Object.assign(Promise.all(e.results).then(() => e), { event: e });
}

// A page with #view and #toasts, in place of the globals `document` and `window`; restore() puts them back.
export function openPage() {
  const before = { document: globalThis.document, window: globalThis.window, CSS: globalThis.CSS, Option: globalThis.Option, history: globalThis.history, location: globalThis.location };
  const doc = target({});
  const win = target({ scrollTo() {}, dispatchEvent() {}, matchMedia: () => ({ matches: false, addEventListener() {} }), ERP_I18N: before.window.ERP_I18N });
  doc.defaultView = win;
  doc.documentElement = new El("html", doc);
  doc.head = doc.documentElement.appendChild(new El("head", doc));
  doc.body = doc.documentElement.appendChild(new El("body", doc));
  doc.activeElement = doc.body;
  doc.createElement = (tag) => new El(tag, doc);
  doc.querySelector = (s) => doc.documentElement.querySelector(s);
  doc.querySelectorAll = (s) => doc.documentElement.querySelectorAll(s);
  doc.getElementById = (id) => doc.querySelector("#" + id);
  doc.body.innerHTML = '<main id="view"></main><div id="toasts"></div>';
  globalThis.document = doc;
  globalThis.window = win;
  globalThis.CSS = { escape: (s) => String(s).replace(/[^\w-]/g, "\\$&").replace(/^(\d)/, "\\$1") };
  globalThis.Option = function Option(label, value) { const o = new El("option", doc); o.setAttribute("value", value); o.textContent = label; return o; };
  return { doc, win, restore() { Object.assign(globalThis, before); if (!before.CSS) delete globalThis.CSS; if (!before.Option) delete globalThis.Option; } };
}

// The session history of a browser, in place of the fake `location` and `history` of the page p (openPage, whose
// restore() puts them back): a new hash adds an entry and drops those after it, go(n) moves, each one sends hashchange
// a little later. navigation: false for a browser without the Navigation API.
export function withHistory(p, urls, { navigation = true } = {}) {
  let keys = 0;
  const entry = (hash) => ({ hash, key: "k" + ++keys });
  const h = { entries: urls.map(entry), index: urls.length - 1 };
  const changed = () => setTimeout(() => fire(p.win, "hashchange"), 0);
  globalThis.location = {
    href: "http://x/", pathname: "/", search: "",
    get hash() { return h.entries[h.index].hash; },
    set hash(v) {
      const to = v.startsWith("#") ? v : "#" + v;
      if (to === this.hash) return;
      h.entries = [...h.entries.slice(0, h.index + 1), entry(to)];
      h.index += 1;
      changed();
    },
  };
  globalThis.history = {
    get length() { return h.entries.length; },
    replaceState(_, __, url) { h.entries[h.index].hash = url; },
    go(n) {
      setTimeout(() => {
        const to = h.index + n, was = location.hash;
        if (to < 0 || to >= h.entries.length) return;
        h.index = to;
        if (location.hash !== was) changed();
      }, 0);
    },
  };
  if (navigation) p.win.navigation = { entries: () => h.entries.map((e, index) => ({ key: e.key, index })), get currentEntry() { return { key: h.entries[h.index].key, index: h.index }; } };
  return { urls: () => h.entries.map((e) => e.hash), at: () => h.index, back: () => history.go(-1), forward: () => history.go(1) };
}
