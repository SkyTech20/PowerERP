/* PowerERP: The terms of service and the privacy policy (decision 0038 §4b) as the pages show them: the text the
   server sanitized, drawn in a sandboxed iframe (no script, no access to the page; its links open in a new tab), and
   the placeholders in brackets an operator still has to fill. Used by the public pages (signup.js), the blocking
   "accept the new version" page (policygate.js) and Platform > Legal policies. Imports only core.js. */
import { esc, lang } from "./core.js";

export const POLICIES = ["terms", "privacy"]; // legal.REQUIRED of the server: both are accepted
export const LOCALES = ["fr", "en"]; // French first (Charter of the French language)
export const EFFECTIVE_DATE = "[EFFECTIVE DATE]"; // replaced by the server at preview and publish, not a placeholder

// The colors of the page, for the text in the frame (light or dark theme); only plain color values are kept
const COLOR = /^[#\w(),.%\s-]{1,40}$/;
export function themeColors() {
  try {
    const css = getComputedStyle(document.documentElement);
    const v = (name) => css.getPropertyValue(name).trim();
    return { text: v("--text"), bg: v("--surface"), link: v("--primary-text"), border: v("--border") };
  } catch (e) { return {}; }
}

// The document of the frame: the sanitized HTML of the server, with the page's fonts and colors; <base target>
// opens its links outside the frame
export function legalDoc(html, colors = {}) {
  const c = (k, d) => (colors[k] && COLOR.test(colors[k]) ? colors[k] : d);
  return `<!DOCTYPE html><html lang="${esc(lang)}"><head><meta charset="utf-8"><base target="_blank">`
    + `<style>body{font:15px/1.6 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color:${c("text", "#0E141A")};background:${c("bg", "#FFFFFF")};margin:16px 20px;}`
    + `a{color:${c("link", "#086588")}}h1{font-size:1.45em}h2{font-size:1.2em}h3,h4{font-size:1.05em}`
    + `table{border-collapse:collapse}td,th{border:1px solid ${c("border", "#E2E7EB")};padding:4px 8px;text-align:left}</style>`
    + `</head><body>${html == null ? "" : String(html)}</body></html>`;
}

// The iframe: sandbox without allow-scripts nor allow-same-origin (the text can run nothing and reach nothing);
// popups only so its links open in a new tab
export function legalFrame(html, title, cls = "legal-frame") {
  return `<iframe class="${esc(cls)}" title="${esc(title)}" sandbox="allow-popups allow-popups-to-escape-sandbox" referrerpolicy="no-referrer"
    srcdoc="${esc(legalDoc(html, themeColors()))}"></iframe>`;
}

// The placeholders of a text: every text in brackets but [EFFECTIVE DATE], once each, in the order of the text
export function placeholdersOf(text) {
  const out = [];
  for (const m of String(text || "").matchAll(/\[[^\[\]<>\n]{1,80}\]/g)) {
    if (m[0] !== EFFECTIVE_DATE && !out.includes(m[0])) out.push(m[0]);
  }
  return out;
}
// The text with every occurrence of a placeholder replaced by a value (as it is: the value may hold "$&")
export function fillPlaceholder(text, placeholder, value) {
  return String(text || "").split(placeholder).join(value);
}
