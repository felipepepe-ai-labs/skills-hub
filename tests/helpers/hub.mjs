// Hub de usar y tirar para probar los scripts con un catálogo mínimo.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const REPO_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
export const EXTERNAL_ROOT = "external/skills-casa/projects/casa";
export const MANIFEST = ".skills-hub-manifest";
const tempDirs = [];

export function tempDir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "skills-hub-test-"));
  tempDirs.push(dir);
  return dir;
}

export function cleanupTempDirs() {
  while (tempDirs.length) fs.rmSync(tempDirs.pop(), { recursive: true, force: true });
}

export function write(file, content) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
}

export function addSkill(dir, name, extra = "") {
  write(path.join(dir, name, "SKILL.md"), `---\nname: ${name}\n${extra}---\n`);
}

function project(id, root, extra = {}) {
  return { id, root, skillSources: { common: `${root}/skills/common` }, ...extra };
}

const APP = {
  id: "agents",
  installPath: { linux: "~/.agents/skills" },
  detectPaths: { linux: ["~/.agents"] },
  projects: ["casa", "workflow"],
  skillVariants: ["common"],
  configFiles: [
    { source: "behavior/agents.md", target: { linux: "~/.agents/AGENTS.md" }, strategy: "copy" },
  ],
};

// Minimal hub: real scripts, throwaway catalog with one external project.
export function makeHub({ withExternal, externalFlag = true, apps = [APP] }) {
  const root = tempDir();
  fs.cpSync(path.join(REPO_DIR, "scripts"), path.join(root, "scripts"), { recursive: true });

  write(path.join(root, "config/apps.json"), JSON.stringify({ apps }));
  write(
    path.join(root, "config/projects.json"),
    JSON.stringify({
      projects: [
        project("casa", EXTERNAL_ROOT, externalFlag ? { external: true } : {}),
        project("workflow", "projects/workflow"),
      ],
    }),
  );
  write(path.join(root, "config/sync-map.sh"), "SYNC_PAIRS=()\n");

  write(path.join(root, "behavior/agents.md"), "hub version\n");
  addSkill(path.join(root, "projects/workflow/skills/common"), "portable");
  if (withExternal) addSkill(path.join(root, EXTERNAL_ROOT, "skills/common"), "intranet");
  return root;
}

export function runSync(root, home, ...args) {
  return execFileSync("bash", [path.join(root, "scripts/sync.sh"), ...args], {
    env: { ...process.env, HOME: home },
    stdio: "pipe",
    encoding: "utf8",
  });
}

export function makeHome(installed) {
  const home = tempDir();
  // El directorio debe existir para que sync detecte la app.
  fs.mkdirSync(path.join(home, ".agents/skills"), { recursive: true });
  for (const name of installed) addSkill(path.join(home, ".agents/skills"), name);
  return home;
}
