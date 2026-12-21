/* PowerERP: the API documentation, #/api-docs (docs/decisions/0036): no menu entry, opened by typing its address;
   administrators only. Reads the OpenAPI document the server builds
   from its routes (GET /api/admin/api-docs/openapi.json) and shows it: an index of the groups, tags and operations with
   a search box, the guide, and each operation with its access, parameters, examples and errors. No Swagger UI, no CDN:
   this module renders the document itself. Every text of the document goes through esc() (md() escapes first). */
import { $, $$, api, enc, esc, t, toast } from "../core.js";
import { decorateScreen, helpButtonOf } from "../helpui.js";
import { icon } from "../icons.js";
import { navGuard } from "../state.js";
import { pageHead } from "../views.js";

const SCREEN = "apiDocs"; // its help page (help/<lang>/apiDocs.md), not listed in the Help contents
const BASE = "#/api-docs";
export const ACCESS_MARK = "\n\n**Access**"; // powererp/apidocs/builder.py: the access table follows it
const METHODS = ["get", "post", "put", "patch", "delete"];
const DOWNLOADS = [
  ["openapi.json", "ad.dl.openapi"],
  ["postman-collection.json", "ad.dl.collection"],
  ["postman-environment.json", "ad.dl.environment"],
];
let cached = null; // the document, read once per session (about 1 MB); forgotten at sign-out (login.js)
export const forgetApiDocs = () => { cached = null; };

// ------------------------------------------------------------------ text
const inline = (s) => s
  .replace(/`([^`]+)`/g, "<code>$1</code>")
  .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
  .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");

// A small Markdown of the descriptions: paragraphs, lists, ## / ### titles, tables, ``` blocks, `code`, **bold**,
// *italic*. The text is escaped first: a description can never add HTML of its own.
export function md(text) {
  const lines = esc(text || "").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const code = [];
      for (i += 1; i < lines.length && !lines[i].startsWith("```"); i += 1) code.push(lines[i]);
      out.push(`<pre class="ad-pre"><code>${code.join("\n")}</code></pre>`);
      i += 1;
    } else if (/^#{2,3} /.test(line)) {
      const level = line.startsWith("### ") ? 4 : 3;
      out.push(`<h${level} class="ad-h">${inline(line.replace(/^#+ /, ""))}</h${level}>`);
      i += 1;
    } else if (line.startsWith("|")) {
      const rows = [];
      for (; i < lines.length && lines[i].startsWith("|"); i += 1) rows.push(lines[i]);
      const cells = (r) => r.replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
      const body = rows.filter((r, n) => n !== 1 || !/^\|[\s:|-]+\|$/.test(r));
      out.push(`<div class="table-wrap"><table class="ad-table"><thead><tr>${cells(body[0]).map((c) => `<th>${c}</th>`).join("")}</tr></thead>`
        + `<tbody>${body.slice(1).map((r) => `<tr>${cells(r).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
    } else if (/^\d+\. /.test(line)) {
      const items = [];
      for (; i < lines.length && /^\d+\. /.test(lines[i]); i += 1) items.push(`<li>${inline(lines[i].replace(/^\d+\. /, ""))}</li>`);
      const start = Number(line.match(/^(\d+)/)[1]);
      out.push(`<ol${start > 1 ? ` start="${start}"` : ""}>${items.join("")}</ol>`);
    } else if (/^\s*[-*] /.test(line)) {
      const items = [];
      for (; i < lines.length && /^\s*[-*] /.test(lines[i]); i += 1) items.push(`<li>${inline(lines[i].replace(/^\s*[-*] /, ""))}</li>`);
      out.push(`<ul>${items.join("")}</ul>`);
    } else if (!line.trim()) {
      i += 1;
    } else {
      const para = [];
      for (; i < lines.length && lines[i].trim() && !/^(```|#{2,3} |\||\s*[-*] |\d+\. )/.test(lines[i]); i += 1) para.push(lines[i]);
      out.push(`<p>${inline(para.join(" "))}</p>`);
    }
  }
  return out.join("");
}

// The description written for the operation, without the access lines the builder adds (shown as a table)
export const ownDescription = (d) => String(d || "").split(ACCESS_MARK)[0];

// ------------------------------------------------------------------ the index
const tagGroups = (spec) => spec["x-tagGroups"] || [{ name: "", tags: (spec.tags || []).map((x) => x.name) }];

// [{ name, tags: [{ name, description, ops: [{ id, method, path, summary, deprecated }] }] }] in the document's order
export function indexOf(spec) {
  const byTag = new Map((spec.tags || []).map((x) => [x.name, { name: x.name, description: x.description || "", ops: [] }]));
  for (const [path, item] of Object.entries(spec.paths || {})) {
    for (const method of METHODS) {
      const op = item[method];
      if (!op) continue;
      const tag = (op.tags || [""])[0];
      if (!byTag.has(tag)) byTag.set(tag, { name: tag, description: "", ops: [] });
      byTag.get(tag).ops.push({ id: op.operationId, method, path, summary: op.summary || "" });
    }
  }
  return tagGroups(spec).map((g) => ({ name: g.name, tags: g.tags.map((n) => byTag.get(n)).filter((x) => x && x.ops.length) }));
}

// The index cut to what the search finds: an operation whose path, method, summary or id contains every word; a tag
// whose name contains them keeps all its operations.
export function filterIndex(index, q) {
  const words = String(q || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return index;
  const has = (text) => words.every((w) => text.toLowerCase().includes(w));
  return index.map((g) => ({
    ...g,
    tags: g.tags.map((tag) => (has(tag.name) ? tag : { ...tag, ops: tag.ops.filter((o) => has(`${o.method} ${o.path} ${o.summary} ${o.id}`)) }))
      .filter((tag) => tag.ops.length),
  })).filter((g) => g.tags.length);
}

export const methodBadge = (m) => `<span class="ad-m ad-m-${esc(m)}">${esc(String(m).toUpperCase())}</span>`;

export function indexHtml(index, current = "") {
  if (!index.length) return `<p class="muted ad-none">${esc(t("ad.noMatch"))}</p>`;
  return index.map((g) => `<div class="ad-group">${g.name ? `<div class="ad-group-name">${esc(g.name)}</div>` : ""}
    ${g.tags.map((tag) => `<div class="ad-tag"><a class="ad-tag-name ${current === "tag/" + tag.name ? "active" : ""}" href="${BASE}/tag/${enc(tag.name)}">${esc(tag.name)}<span class="ad-n">${tag.ops.length}</span></a>
      ${tag.ops.map((o) => `<a class="ad-op ${current === "op/" + o.id ? "active" : ""}" href="${BASE}/op/${enc(o.id)}" title="${esc(o.method.toUpperCase() + " " + o.path)}">${methodBadge(o.method)}<span>${esc(o.summary)}</span></a>`).join("")}</div>`).join("")}</div>`).join("");
}

// ------------------------------------------------------------------ one operation
const refName = (ref) => String(ref).split("/").pop();
export const deref = (spec, x) => {
  let out = x;
  for (let n = 0; out && out.$ref && n < 5; n += 1) {
    const [, , kind, name] = out.$ref.split("/"); // #/components/<kind>/<name>
    out = ((spec.components || {})[kind] || {})[name];
  }
  return out || {};
};
export function findOp(spec, id) {
  for (const [path, item] of Object.entries(spec.paths || {})) {
    for (const method of METHODS) if (item[method] && item[method].operationId === id) return { path, method, op: item[method] };
  }
  return null;
}
export const exampleText = (v) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));
const typeOf = (s) => {
  if (!s) return "";
  if (s.$ref) return refName(s.$ref);
  const type = Array.isArray(s.type) ? s.type.join(" | ") : s.type || (s.enum ? "string" : "object");
  if (type === "array") return t("ad.arrayOf", { type: typeOf(s.items) || "object" });
  return s.format ? `${type} (${s.format})` : type;
};
const copyBtn = (target, label = t("ad.copy")) => `<button type="button" class="btn small ad-copy" data-copy="${esc(target)}">${icon("file", 14)} ${esc(label)}</button>`;
const block = (id, value, lang) => `<div class="ad-example"><div class="ad-example-bar"><span class="muted">${esc(lang)}</span>${copyBtn(id)}</div><pre class="ad-pre" id="${esc(id)}"><code>${esc(exampleText(value))}</code></pre></div>`;

// The examples of a media type: [name, value]
const examplesOf = (content) => {
  if (!content) return [];
  if (content.example !== undefined) return [["", content.example]];
  return Object.entries(content.examples || {}).map(([name, ex]) => [ex.summary && ex.summary !== name ? `${name}: ${ex.summary}` : name, ex.value]);
};

// A curl command of the operation, with the key of the schemes it accepts (an environment variable, never a key)
export function curlOf(spec, path, method, op, base) {
  const params = (op.parameters || []).map((p) => deref(spec, p));
  const sample = (p) => (p.example !== undefined ? p.example : p.schema && p.schema.enum ? p.schema.enum[0] : `{${p.name}}`);
  let url = base.replace(/\/$/, "") + path.replace(/\{(\w+)\}/g, (all, name) => {
    const p = params.find((x) => x.in === "path" && x.name === name);
    return p && p.example !== undefined ? enc(p.example) : (p && p.schema && p.schema.enum ? p.schema.enum[0] : `{${name}}`);
  });
  const query = params.filter((p) => p.in === "query" && p.required).map((p) => `${p.name}=${enc(sample(p))}`);
  if (query.length) url += "?" + query.join("&");
  // the first way the operation lists (the PowerWARE services: X-API-Key; the others: the Agent Key, else the session)
  const reqs = (op.security || []).map((s) => Object.keys(s)).filter((k) => k.length);
  const first = reqs.find((k) => !k.includes("Session")) || reqs[0] || [];
  const schemes = new Set(first);
  const lines = [`curl -X ${method.toUpperCase()} '${url}'`];
  if (schemes.has("AgentKey")) lines.push(`-H "Authorization: Bearer $PERP_AGENT_KEY"`);
  else if (schemes.has("ApiKey")) lines.push(`-H "X-API-Key: $ERP_API_KEY"`);
  else if (schemes.has("Session")) {
    lines.push("-b cookies.txt");
    if (schemes.has("Csrf")) lines.push(`-H "X-Requested-With: PowerERP"`);
  }
  const content = op.requestBody && op.requestBody.content;
  if (content) {
    const [media, c] = Object.entries(content)[0];
    const body = examplesOf(c)[0];
    lines.push(`-H "Content-Type: ${media}"`);
    if (body) lines.push(`-d '${exampleText(body[1]).replace(/'/g, "'\\''")}'`);
  }
  return lines.join(" \\\n  ");
}

// "refused: 403 `forbidden`" -> a red badge and the reason; anything else is accepted (with its condition)
export const accessCell = (v) => {
  const text = String(v || "");
  const refused = text.startsWith("refused");
  const rest = text.replace(/^(refused|allowed)(: )?/, "");
  return `<span class="badge ${refused ? "no" : "yes"}">${esc(t(refused ? "ad.refused" : "ad.accepted"))}</span>${rest ? " " + inline(esc(rest)) : ""}`;
};

const accessHtml = (op) => {
  const a = op["x-powererp-access"];
  if (!a) return "";
  const rows = [["ad.session", a.session], ["ad.agentKey", a.agentKey], ["ad.apiKey", a.apiKey]];
  const perms = op["x-powererp-permissions"] || [];
  return `<h3 class="ad-h">${esc(t("ad.auth"))}</h3><div class="table-wrap"><table class="ad-table ad-access"><tbody>
    ${rows.map(([k, v]) => `<tr><th>${esc(t(k))}</th><td>${accessCell(v)}</td></tr>`).join("")}
    </tbody></table></div>${perms.length ? `<p class="muted ad-small">${esc(t("ad.permissions"))}: ${perms.map((p) => `<code>${esc(p)}</code>`).join(" ")}</p>` : ""}`;
};

const paramsHtml = (spec, op) => {
  const params = (op.parameters || []).map((p) => deref(spec, p));
  if (!params.length) return "";
  return `<h3 class="ad-h">${esc(t("ad.params"))}</h3><div class="table-wrap"><table class="ad-table"><thead><tr><th>${esc(t("ad.name"))}</th><th>${esc(t("ad.in"))}</th><th>${esc(t("ad.type"))}</th><th>${esc(t("ad.description"))}</th></tr></thead><tbody>
    ${params.map((p) => `<tr><td><code>${esc(p.name)}</code>${p.required ? ` <span class="ad-req">${esc(t("ad.required"))}</span>` : ""}</td><td>${esc(p.in)}</td>
      <td>${esc(typeOf(p.schema))}${p.schema && p.schema.enum ? `<div class="ad-enum">${p.schema.enum.map((v) => `<code>${esc(v)}</code>`).join(" ")}</div>` : ""}</td><td>${md(p.description)}</td></tr>`).join("")}
    </tbody></table></div>`;
};

const fieldsHtml = (spec, schema) => {
  const s = deref(spec, schema);
  const props = Object.entries(s.properties || {});
  if (!props.length) return s.description ? `<div class="muted">${md(s.description)}</div>` : "";
  const required = new Set(s.required || []);
  return `<details class="ad-fields"><summary>${esc(t("ad.fields", { n: props.length }))}</summary><div class="table-wrap"><table class="ad-table"><tbody>
    ${props.map(([name, p]) => `<tr><td><code>${esc(name)}</code>${required.has(name) ? ` <span class="ad-req">${esc(t("ad.required"))}</span>` : ""}</td><td>${esc(typeOf(p))}${p.enum ? `<div class="ad-enum">${p.enum.map((v) => `<code>${esc(v)}</code>`).join(" ")}</div>` : ""}</td><td>${md(p.description || "")}</td></tr>`).join("")}
    </tbody></table></div></details>`;
};

const bodyHtml = (spec, op) => {
  const content = op.requestBody && op.requestBody.content;
  if (!content) return "";
  const [media, c] = Object.entries(content)[0];
  const ex = examplesOf(c)[0];
  return `<h3 class="ad-h">${esc(t("ad.requestBody"))} <span class="muted ad-small">${esc(media)}</span></h3>${fieldsHtml(spec, c.schema)}${ex ? block("ad-req-ex", ex[1], t("ad.example")) : ""}`;
};

const statusCls = (s) => (s < 300 ? "yes" : s < 500 ? "warn" : "no");
const responsesHtml = (spec, op) => `<h3 class="ad-h">${esc(t("ad.responses"))}</h3>${Object.entries(op.responses || {}).map(([status, r0], n) => {
  const r = deref(spec, r0);
  const parts = Object.entries(r.content || {}).flatMap(([media, c]) => examplesOf(c).map(([name, v], k) => {
    const id = `ad-res-${n}-${k}`;
    return Number(status) < 400 || typeof v !== "object"
      ? `${name ? `<div class="ad-ex-name">${esc(name)}</div>` : ""}${block(id, v, media)}`
      : `<li><code>${esc(v && v.error)}</code>${v && v.field ? ` <span class="muted">${esc(t("ad.field"))}</span> <code>${esc(v.field)}</code>` : ""}${name.includes(": ") ? ` <span class="muted">${inline(esc(name.split(": ").slice(1).join(": ")))}</span>` : ""}</li>`;
  }));
  const errors = parts.filter((p) => p.startsWith("<li>"));
  const blocks = parts.filter((p) => !p.startsWith("<li>"));
  return `<div class="ad-resp"><div class="ad-resp-head"><span class="badge ${statusCls(Number(status))}">${esc(status)}</span><span>${md(r.description || "").replace(/^<p>|<\/p>$/g, "")}</span></div>
    ${errors.length ? `<ul class="ad-errors">${errors.join("")}</ul>` : ""}${blocks.join("")}</div>`;
}).join("")}`;

export function opHtml(spec, path, method, op, base) {
  return `<article class="ad-opview"><div class="ad-op-head">${methodBadge(method)}<code class="ad-path">${esc(path)}</code></div>
    <h2 class="ad-title">${esc(op.summary || "")}</h2>
    <div class="ad-desc">${md(ownDescription(op.description))}</div>
    ${accessHtml(op)}${paramsHtml(spec, op)}${bodyHtml(spec, op)}
    <h3 class="ad-h">curl</h3>${block("ad-curl", curlOf(spec, path, method, op, base), "shell")}
    ${responsesHtml(spec, op)}</article>`;
}

export function tagHtml(index, name) {
  const tag = index.flatMap((g) => g.tags).find((x) => x.name === name);
  if (!tag) return `<p class="muted">${esc(t("ad.noMatch"))}</p>`;
  return `<h2 class="ad-title">${esc(tag.name)}</h2><div class="ad-desc">${md(tag.description)}</div>
    <ul class="ad-list">${tag.ops.map((o) => `<li><a href="${BASE}/op/${enc(o.id)}">${methodBadge(o.method)} <code>${esc(o.path)}</code> <span>${esc(o.summary)}</span></a></li>`).join("")}</ul>`;
}

const guideHtml = (spec) => `<h2 class="ad-title">${esc(spec.info.title)} <span class="muted ad-small">${esc(spec.info.version)} · OpenAPI ${esc(spec.openapi)}</span></h2>
  <p class="note">${esc(t("ad.englishNote"))}</p><div class="ad-desc ad-guide">${md(spec.info.description)}</div>`;

// ------------------------------------------------------------------ the screen
const baseUrl = () => new URL(".", location.href).href.replace(/\/$/, "");

export function apiDocsView(where = "") {
  const live = navGuard();
  let q = "";
  let navOpen = !where;
  return {
    async load() {
      if (!cached) cached = await api("admin/api-docs/openapi.json");
      return live();
    },
    render() {
      if (!live()) return;
      const spec = cached;
      const index = indexOf(spec);
      const count = index.reduce((n, g) => n + g.tags.reduce((m, x) => m + x.ops.length, 0), 0);
      const downloads = DOWNLOADS.map(([f, k]) => `<a class="btn" href="api/admin/api-docs/${f}" download="${f === "openapi.json" ? "openapi.json" : "powererp." + f.replace("-", "_")}">${icon("download", 16)} ${esc(t(k))}</a>`).join("");
      $("#view").innerHTML = pageHead(t("ad.title"), t("ad.subtitle", { n: count }), helpButtonOf(SCREEN) + downloads) + `
        <div class="ad-layout"><nav class="ad-nav ${navOpen ? "open" : ""}" aria-label="${esc(t("ad.index"))}">
          <button type="button" class="btn ad-nav-toggle" id="adToggle" aria-expanded="${navOpen}">${icon("menu", 16)} ${esc(t("ad.index"))}</button>
          <div class="ad-nav-body"><span class="search-box">${icon("search", 16)}<input type="search" id="adQ" data-help-f="search" placeholder="${esc(t("ad.search"))}" aria-label="${esc(t("ad.search"))}" value="${esc(q)}"></span>
            <a class="ad-intro ${where ? "" : "active"}" href="${BASE}">${icon("book", 16)} ${esc(t("ad.guide"))}</a>
            <div id="adIndex">${indexHtml(filterIndex(index, q), where)}</div></div></nav>
          <div class="ad-main card"><div class="card-body" id="adMain" tabindex="-1">${this.mainHtml(spec, index)}</div></div></div>`;
      decorateScreen(SCREEN);
      $("#adQ").addEventListener("input", (e) => { q = e.target.value; $("#adIndex").innerHTML = indexHtml(filterIndex(index, q), where); });
      $("#adToggle").addEventListener("click", () => { navOpen = !navOpen; $(".ad-nav").classList.toggle("open", navOpen); $("#adToggle").setAttribute("aria-expanded", String(navOpen)); });
      $$("[data-copy]").forEach((b) => b.addEventListener("click", () => this.copy(b.dataset.copy)));
      const active = $(".ad-nav .active");
      if (active && active.scrollIntoView && where) active.scrollIntoView({ block: "center" });
      if (where) $("#adMain").focus(); // an operation or a tag was chosen: the reader (and a screen reader) goes on there
    },
    mainHtml(spec, index) {
      if (where.startsWith("op/")) {
        const hit = findOp(spec, where.slice(3));
        return hit ? opHtml(spec, hit.path, hit.method, hit.op, baseUrl()) : `<p class="muted">${esc(t("ad.noMatch"))}</p>`;
      }
      if (where.startsWith("tag/")) return tagHtml(index, where.slice(4));
      return guideHtml(spec);
    },
    async copy(id) {
      const el = document.getElementById(id);
      if (!el) return;
      let ok = false;
      try { await navigator.clipboard.writeText(el.textContent); ok = true; } catch (e) { ok = false; }
      toast(t(ok ? "ad.copied" : "ad.copyFailed"), ok ? "success" : "error");
    },
  };
}
