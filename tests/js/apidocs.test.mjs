// The API documentation, #/api-docs (docs/decisions/0036): the renderer of the OpenAPI document
// (static/js/screens/apidocs.js). Everything the document says is escaped; the search filters the index.
// Run from the PowerERP folder: node --test tests/js/apidocs.test.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(ROOT, "static");
globalThis.window = { addEventListener() {} };
const files = readdirSync(STATIC).filter((f) => /^i18n.*\.js$/.test(f)).sort((a, b) => (a === "i18n.js" ? -1 : b === "i18n.js" ? 1 : a.localeCompare(b)));
for (const f of files) vm.runInThisContext(readFileSync(join(STATIC, f), "utf-8"), { filename: f });
globalThis.localStorage = { getItem: () => null, setItem() {} };
const I18N = globalThis.window.ERP_I18N;
const A = await import(pathToFileURL(join(STATIC, "js", "screens", "apidocs.js")).href);

const BAD = "<img src=x onerror=alert(1)>";
const SPEC = {
  openapi: "3.1.0",
  info: { title: "T", version: "1", description: "## Start\n\nHello" },
  tags: [{ name: "Purchase orders", description: "POs" }, { name: "PowerWARE services", description: `XML ${BAD}` }],
  "x-tagGroups": [{ name: "PowerERP API", tags: ["Purchase orders"] }, { name: "PowerWARE-compatible services (SkyAI)", tags: ["PowerWARE services"] }],
  paths: {
    "/api/purchase-orders": {
      get: { tags: ["Purchase orders"], summary: "List purchase orders", operationId: "getPurchaseOrders", security: [{ Session: [] }, { AgentKey: [] }, { ApiKey: [] }], responses: {} },
      post: {
        tags: ["Purchase orders"], summary: `Create ${BAD}`, operationId: "postPurchaseOrders",
        description: `Creates a PO. ${BAD} \`code\` **bold**\n\n**Access**\n\n- Session: x`,
        security: [{ Session: [], Csrf: [] }, { AgentKey: [] }, { ApiKey: [] }],
        "x-powererp-access": { session: "the permission `pur.po:create`", agentKey: "allowed", apiKey: `refused: 403 \`forbidden\` ${BAD}` },
        requestBody: { content: { "application/json": { schema: { type: "object", properties: { cPO: { type: "string", description: BAD } } }, example: { cPO: "50'0", note: BAD } } } },
        responses: {
          201: { description: "Created.", content: { "application/json": { example: { cPO: BAD } } } },
          400: { description: "`required`", content: { "application/json": { examples: { required: { summary: "A field is missing", value: { error: "required", field: BAD } } } } } },
          401: { $ref: "#/components/responses/Unauthorized" },
        },
      },
    },
    "/api/purchase-orders/{cpo}": {
      delete: { tags: ["Purchase orders"], summary: "Delete a purchase order", operationId: "deletePurchaseOrdersByCpo", parameters: [{ name: "cpo", in: "path", required: true, schema: { type: "string" }, example: "500101" }], security: [{ Session: [], Csrf: [] }], responses: {} },
    },
    "/cgi-bin/x/getPODetails.p": {
      get: {
        tags: ["PowerWARE services"], summary: "Purchase order details", operationId: "getGetPODetailsP", security: [{ ApiKey: [] }, { AgentKey: [] }],
        parameters: [{ $ref: "#/components/parameters/company" }, { name: "PO", in: "query", required: true, schema: { type: "string" }, example: "500101" }],
        responses: { 200: { description: "OK.", content: { "application/xml": { example: `<dsPOdetail>${BAD}</dsPOdetail>` } } } },
      },
    },
  },
  components: {
    parameters: { company: { name: "COMPANY", in: "query", required: true, schema: { type: "string" }, example: "MA2" } },
    responses: { Unauthorized: { description: "No key", content: { "application/json": { examples: { unauthorized: { value: { error: "unauthorized" } } } } } } },
  },
};

test("md: the text is escaped before the Markdown: a description never adds HTML", () => {
  const html = A.md(`Hello ${BAD} \`<b>x</b>\` **bold** *it*\n\n- one\n- \`two\`\n\n| a | b |\n| --- | --- |\n| ${BAD} | 2 |\n\n\`\`\`\n<script>alert(1)</script>\n\`\`\``);
  assert.doesNotMatch(html, /<img|<script|<b>x/);
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.match(html, /<code>&lt;b&gt;x&lt;\/b&gt;<\/code>/);
  assert.match(html, /<b>bold<\/b> <i>it<\/i>/);
  assert.match(html, /<ul><li>one<\/li><li><code>two<\/code><\/li><\/ul>/);
  assert.match(html, /<table class="ad-table"><thead><tr><th>a<\/th><th>b<\/th><\/tr><\/thead><tbody><tr><td>&lt;img/);
  assert.match(html, /<pre class="ad-pre"><code>&lt;script&gt;alert\(1\)&lt;\/script&gt;<\/code><\/pre>/);
  assert.equal(A.md("## Title\n\ntext"), '<h3 class="ad-h">Title</h3><p>text</p>');
  assert.equal(A.md("1. one\n2. `two`\n\n```\nx\n```\n\n3. three"), '<ol><li>one</li><li><code>two</code></li></ol><pre class="ad-pre"><code>x</code></pre><ol start="3"><li>three</li></ol>');
});

test("the access lines the builder adds are cut from the description (shown as a table)", () => {
  assert.equal(A.ownDescription("Does it.\n\n**Access**\n\n- Session: x"), "Does it.");
  assert.equal(A.ownDescription("No access part"), "No access part");
  assert.match(A.accessCell("refused: 403 `forbidden`"), /^<span class="badge no">Refused<\/span> 403 <code>forbidden<\/code>$/);
  assert.match(A.accessCell("allowed"), /^<span class="badge yes">Accepted<\/span>$/);
  assert.doesNotMatch(A.accessCell(`refused: ${BAD}`), /<img/);
});

test("the index follows the groups and tags of the document", () => {
  const index = A.indexOf(SPEC);
  assert.deepEqual(index.map((g) => g.name), ["PowerERP API", "PowerWARE-compatible services (SkyAI)"]);
  assert.deepEqual(index[0].tags[0].ops.map((o) => `${o.method} ${o.path}`), ["get /api/purchase-orders", "post /api/purchase-orders", "delete /api/purchase-orders/{cpo}"]);
  const html = A.indexHtml(index, "op/postPurchaseOrders");
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /class="ad-op active" href="#\/api-docs\/op\/postPurchaseOrders"/);
  assert.match(html, /href="#\/api-docs\/tag\/Purchase%20orders"/);
});

test("the search keeps the operations whose path, method, name or id has every word", () => {
  const index = A.indexOf(SPEC);
  const ids = (q) => A.filterIndex(index, q).flatMap((g) => g.tags.flatMap((tag) => tag.ops.map((o) => o.id)));
  assert.deepEqual(ids(""), ["getPurchaseOrders", "postPurchaseOrders", "deletePurchaseOrdersByCpo", "getGetPODetailsP"]);
  assert.deepEqual(ids("delete"), ["deletePurchaseOrdersByCpo"]);
  assert.deepEqual(ids("POST purchase"), ["postPurchaseOrders"]);
  assert.deepEqual(ids("{cpo}"), ["deletePurchaseOrdersByCpo"]);
  assert.deepEqual(ids("podetails"), ["getGetPODetailsP"]);
  assert.deepEqual(ids("powerware"), ["getGetPODetailsP"]); // the tag's name: all its operations
  assert.deepEqual(ids("nothing-like-this"), []);
  assert.match(A.indexHtml(A.filterIndex(index, "zzz")), /No operation matches this search/);
});

test("an operation: every text and example of the document is escaped", () => {
  const { path, method, op } = A.findOp(SPEC, "postPurchaseOrders");
  const html = A.opHtml(SPEC, path, method, op, "https://erp.example.com");
  assert.doesNotMatch(html, /<img/);
  assert.ok(html.split("&lt;img src=x onerror=alert(1)&gt;").length - 1 >= 5); // summary, description, field, examples...
  assert.doesNotMatch(html, /\*\*Access\*\*/);
  assert.match(html, /<span class="ad-m ad-m-post">POST<\/span>/);
  assert.match(html, /<code>required<\/code>/); // the 400 of the operation, and the shared 401 ($ref)
  assert.match(html, /<code>unauthorized<\/code>/);
  const xml = A.findOp(SPEC, "getGetPODetailsP");
  assert.match(A.opHtml(SPEC, xml.path, xml.method, xml.op, "http://h"), /&lt;dsPOdetail&gt;&lt;img/);
  assert.equal(A.tagHtml(A.indexOf(SPEC), "PowerWARE services").includes("<img"), false);
});

test("curl: the key comes from an environment variable, the body is quoted for the shell", () => {
  const post = A.findOp(SPEC, "postPurchaseOrders");
  const curl = A.curlOf(SPEC, post.path, post.method, post.op, "https://erp.example.com/");
  assert.match(curl, /^curl -X POST 'https:\/\/erp\.example\.com\/api\/purchase-orders'/);
  assert.match(curl, /-H "Authorization: Bearer \$PERP_AGENT_KEY"/);
  assert.match(curl, /-H "Content-Type: application\/json"/);
  assert.match(curl, /"cPO": "50'\\''0"/); // a ' of the example closes and reopens the shell quote
  const pw = A.findOp(SPEC, "getGetPODetailsP");
  assert.match(A.curlOf(SPEC, pw.path, pw.method, pw.op, "http://h"), /'http:\/\/h\/cgi-bin\/x\/getPODetails\.p\?COMPANY=MA2&PO=500101' \\\n {2}-H "X-API-Key: \$ERP_API_KEY"$/);
  const del = A.findOp(SPEC, "deletePurchaseOrdersByCpo");
  const session = A.curlOf(SPEC, del.path, del.method, del.op, "http://h");
  assert.match(session, /\/api\/purchase-orders\/500101'/);
  assert.match(session, /-b cookies\.txt \\\n {2}-H "X-Requested-With: PowerERP"/);
});

test("the committed document renders: every operation, every tag", () => {
  const spec = JSON.parse(readFileSync(join(ROOT, "docs", "api", "openapi.json"), "utf-8"));
  const index = A.indexOf(spec);
  const count = Object.values(spec.paths).reduce((n, item) => n + Object.keys(item).length, 0);
  assert.equal(index.reduce((n, g) => n + g.tags.reduce((m, tag) => m + tag.ops.length, 0), 0), count);
  for (const g of index) for (const tag of g.tags) for (const o of tag.ops) {
    const hit = A.findOp(spec, o.id);
    const html = A.opHtml(spec, hit.path, hit.method, hit.op, "http://localhost:5050");
    assert.ok(html.includes('class="ad-opview"') && !html.includes("undefined"), o.id);
  }
  assert.match(A.md(spec.info.description), /<h3 class="ad-h">Authentication<\/h3>/);
});

test("the labels of the screen are in English and in French", () => {
  const src = readFileSync(join(STATIC, "js", "screens", "apidocs.js"), "utf-8");
  const keys = [...new Set([...src.matchAll(/t\("((?:ad|menu\.admin)\.[A-Za-z.]+)"/g)].map((m) => m[1]))];
  for (const [, k] of src.matchAll(/\["[^"]+", "(ad\.[A-Za-z.]+)"\]/g)) keys.push(k);
  assert.ok(keys.length > 20);
  for (const k of keys) {
    assert.ok(I18N.en[k], `en: ${k}`);
    assert.ok(I18N.fr[k], `fr: ${k}`);
  }
});
