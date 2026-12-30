// La página de arch-canvas debe cargar con los campos opcionales del esquema ausentes.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import vm from "node:vm";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SKILL = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "../projects/workflow/skills/common/arch-canvas",
);

// Sin `s` en los nodos ni `note` en el flujo: ambos son opcionales.
const CANVAS = {
  meta: { project: "demo", repo: "demo", commit: "0000000", generated: "2026-01-01", lang: "en", sources: ["code"], summary: "Demo." },
  cols: [{ t: "Client" }, { t: "API" }],
  nodes: [
    { id: "ui", col: 0, y: 70, kind: "ui", t: "Web UI", d: "Calls the API.", evidence: [{ file: "ui.js" }] },
    { id: "api", col: 1, y: 70, kind: "api", t: "REST API", d: "Answers.", evidence: [{ file: "app.js" }] },
  ],
  flows: [{ id: "main", name: "Main", trigger: "job", steps: [{ a: "ui", b: "api", l: "GET /", t: "Call.", evidence: [{ file: "ui.js" }] }] }],
  issues: [],
  unresolved: [],
};

function buildHtml(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "arch-canvas-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const input = path.join(dir, "canvas.json");
  const out = path.join(dir, "canvas.html");
  fs.writeFileSync(input, JSON.stringify(CANVAS));
  execFileSync("python3", [path.join(SKILL, "scripts/build_canvas.py"), input, "--strict", "--out", out], {
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" },
    stdio: "pipe",
  });
  return fs.readFileSync(out, "utf8");
}

/** Ejecuta el script de la página con un DOM mínimo y devuelve los elementos creados. */
function render(html) {
  const data = html.match(/id="canvas-data">([\s\S]*?)<\/script>/)[1];
  const script = html.match(/<script>\n([\s\S]*?)<\/script>/)[1];
  const elements = [];
  const element = () => {
    const node = {
      attrs: {},
      children: [],
      listeners: {},
      textContent: "",
      innerHTML: "",
      clientWidth: 1200,
      clientHeight: 800,
      classList: { add() {}, remove() {} },
      setAttribute: (k, v) => { node.attrs[k] = v; },
      getAttribute: (k) => node.attrs[k],
      appendChild: (child) => { node.children.push(child); },
      addEventListener: (type, fn) => { node.listeners[type] = fn; },
      getBoundingClientRect: () => ({ left: 0, top: 0 }),
    };
    elements.push(node);
    return node;
  };
  const byId = { "canvas-data": Object.assign(element(), { textContent: data }) };
  const document = {
    documentElement: {},
    getElementById: (id) => (byId[id] ??= element()),
    createElement: element,
    createElementNS: element,
  };
  vm.runInNewContext(script, { document, window: { addEventListener() {} } });
  return { byId, elements };
}

const texts = (elements) => elements.flatMap((e) => [String(e.textContent), e.innerHTML]);

test("arch-canvas renders nodes and flows without their optional fields", (t) => {
  const { byId, elements } = render(buildHtml(t));
  const click = (nodeId) =>
    byId.stage.listeners.click({ target: { closest: () => ({ getAttribute: () => nodeId }) } });
  const openFlow = byId.bar.children.find((b) => b.textContent === "Main");

  assert.ok(texts(elements).includes("Web UI"), "node tooltip has no trailing dash");

  openFlow.onclick();
  assert.ok(!byId.side.innerHTML.includes("undefined"), "flow panel");

  click("ui");
  assert.ok(!byId.side.innerHTML.includes('<span class="tag"></span>'), "no empty tag");
  assert.ok(texts(elements).every((s) => !s.includes("undefined")));
});
