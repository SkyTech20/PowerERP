// The ES modules of static/js import each other without a cycle (CONTRIBUTING.md: avoid import cycles; core.js
// imports no other module). A cycle makes the evaluation order depend on which module is loaded first: a module can
// then use an export of another one before it is set. Run from the PowerERP folder: node --test tests/js/*.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const JS = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "static", "js");

const walk = (dir) => readdirSync(dir).flatMap((f) => {
  const p = join(dir, f);
  return statSync(p).isDirectory() ? walk(p) : p.endsWith(".js") ? [p] : [];
});
const name = (p) => relative(JS, p).split("\\").join("/");

// the modules a file imports: import ... from "x", import "x", export ... from "x" (static ones; comments removed)
export function importsOf(src) {
  const code = src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  const out = [];
  const re = /(?:^|[;\s])(?:import|export)\s*(?:[\w*{}\s,$]+?\s*from\s*)?["']([^"']+)["']/g;
  for (const m of code.matchAll(re)) out.push(m[1]);
  return out;
}

const GRAPH = Object.fromEntries(walk(JS).map((p) => [name(p), importsOf(readFileSync(p, "utf-8"))
  .filter((s) => s.startsWith("."))
  .map((s) => name(resolve(dirname(p), s)))]));

// every cycle, as the list of modules it goes through (depth-first search, each cycle reported once)
export function cyclesOf(graph) {
  const cycles = [], seen = new Set(), stack = [], on = new Set();
  const visit = (n) => {
    seen.add(n); stack.push(n); on.add(n);
    for (const m of graph[n] || []) {
      if (on.has(m)) cycles.push([...stack.slice(stack.indexOf(m)), m]);
      else if (!seen.has(m)) visit(m);
    }
    stack.pop(); on.delete(n);
  };
  Object.keys(graph).sort().forEach((n) => { if (!seen.has(n)) visit(n); });
  return cycles;
}

test("the import scanner finds every form of static import", () => {
  const src = `import { a, $$ } from "./a.js";\nimport "./b.js";\nexport { c } from "../c.js";\nexport * from "./d.js";\n// import { x } from "./no.js";\n/* import "./no2.js" */\nconst s = "import";`;
  assert.deepEqual(importsOf(src), ["./a.js", "./b.js", "../c.js", "./d.js"]);
});

test("the cycle finder sees a cycle", () => {
  assert.deepEqual(cyclesOf({ a: ["b"], b: ["c"], c: ["a"], d: ["a"] }), [["a", "b", "c", "a"]]);
  assert.deepEqual(cyclesOf({ a: ["b"], b: [], c: ["a", "b"] }), []);
});

test("static/js has no import cycle", () => {
  assert.ok(Object.keys(GRAPH).length > 20, "the modules were found");
  for (const [mod, deps] of Object.entries(GRAPH)) {
    for (const d of deps) assert.ok(d in GRAPH, `${mod} imports ${d}, which does not exist`);
  }
  const cycles = cyclesOf(GRAPH);
  assert.deepEqual(cycles.map((c) => c.join(" -> ")), []);
});

test("core.js, state.js, registry.js, icons.js, theme.js and routes.js stay leaves", () => {
  assert.deepEqual(GRAPH["core.js"], []);
  assert.deepEqual(GRAPH["state.js"], []);
  assert.deepEqual(GRAPH["registry.js"], []);
  assert.deepEqual(GRAPH["icons.js"], []); // drawn by menu.js and main.js, imports nothing (decision 0032)
  assert.deepEqual(GRAPH["theme.js"], []);
  assert.deepEqual([...GRAPH["routes.js"]].sort(), ["registry.js", "state.js", "views.js"]);
  assert.deepEqual([...GRAPH["views.js"]].sort(), ["core.js", "registry.js"]);
});
