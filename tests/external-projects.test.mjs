import { describe, it, afterEach } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { loadCatalog, resolveSkillSources, validateCatalog } from "../scripts/lib/catalog.mjs";

const REPO_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const EXTERNAL_ROOT = "external/skills-casa/projects/casa";
const tempDirs = [];

function tempDir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "skills-hub-test-"));
  tempDirs.push(dir);
  return dir;
}

function write(file, content) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
}

function addSkill(dir, name) {
  write(path.join(dir, name, "SKILL.md"), `---\nname: ${name}\n---\n`);
}

function project(id, root, extra = {}) {
  return { id, root, skillSources: { common: `${root}/skills/common` }, ...extra };
}

// Minimal hub: real scripts, throwaway catalog with one app and one external project.
function makeHub({ withExternal, externalFlag = true }) {
  const root = tempDir();
  fs.cpSync(path.join(REPO_DIR, "scripts"), path.join(root, "scripts"), { recursive: true });

  const app = {
    id: "agents",
    installPath: { linux: "~/.agents/skills" },
    detectPaths: { linux: ["~/.agents"] },
    projects: ["casa", "workflow"],
    skillVariants: ["common"],
    configFiles: [
      { source: "behavior/agents.md", target: { linux: "~/.agents/AGENTS.md" }, strategy: "copy" },
    ],
  };
  write(path.join(root, "config/apps.json"), JSON.stringify({ apps: [app] }));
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

function sourcesFor(root) {
  const { apps, projectsById } = loadCatalog(root);
  return resolveSkillSources(apps[0], projectsById, root);
}

const MANIFEST = ".skills-hub-manifest";

function manifest(home) {
  const file = path.join(home, ".agents/skills", MANIFEST);
  return fs.existsSync(file) ? fs.readFileSync(file, "utf8").split("\n").filter(Boolean) : null;
}

function runSync(root, home, ...args) {
  execFileSync("bash", [path.join(root, "scripts/sync.sh"), ...args], {
    env: { ...process.env, HOME: home },
    stdio: "pipe",
  });
}

function makeHome(installed) {
  const home = tempDir();
  // El directorio debe existir para que sync detecte la app.
  fs.mkdirSync(path.join(home, ".agents/skills"), { recursive: true });
  for (const name of installed) addSkill(path.join(home, ".agents/skills"), name);
  return home;
}

function installedSkills(home) {
  return fs
    .readdirSync(path.join(home, ".agents/skills"))
    .filter((name) => name !== MANIFEST)
    .sort();
}

afterEach(() => {
  while (tempDirs.length) fs.rmSync(tempDirs.pop(), { recursive: true, force: true });
});

describe("catalog with external projects", () => {
  it("resolves the external source when the repo is present", () => {
    const root = makeHub({ withExternal: true });

    assert.deepEqual(sourcesFor(root), [
      `${EXTERNAL_ROOT}/skills/common`,
      "projects/workflow/skills/common",
    ]);
  });

  it("omits the external source when the repo is absent", () => {
    const root = makeHub({ withExternal: false });

    assert.deepEqual(sourcesFor(root), ["projects/workflow/skills/common"]);
    assert.doesNotThrow(() => validateCatalog(root));
  });

  it("still fails when a non external project is missing", () => {
    const root = makeHub({ withExternal: false, externalFlag: false });

    assert.throws(() => validateCatalog(root), /inexistente/);
  });
});

describe("sync.sh with external projects", () => {
  it("installs external skills and keeps skills it never installed", () => {
    const home = makeHome(["orphan"]);

    runSync(makeHub({ withExternal: true }), home);

    assert.deepEqual(installedSkills(home), ["intranet", "orphan", "portable"]);
  });

  it("keeps the synced folder that the agent manages itself", () => {
    const home = makeHome(["synced", "orphan"]);

    runSync(makeHub({ withExternal: true }), home);

    assert.deepEqual(installedSkills(home), ["intranet", "orphan", "portable", "synced"]);
  });

  it("does not delete installed skills when the external repo is absent", () => {
    const home = makeHome(["intranet", "orphan"]);

    runSync(makeHub({ withExternal: false }), home);

    assert.deepEqual(installedSkills(home), ["intranet", "orphan", "portable"]);
  });
});

describe("sync.sh with behavior files", () => {
  const behaviorFile = (home) => path.join(home, ".agents/AGENTS.md");

  it("keeps a behavior file that already exists", () => {
    const home = makeHome([]);
    write(behaviorFile(home), "my version\n");

    runSync(makeHub({ withExternal: true }), home);

    assert.equal(fs.readFileSync(behaviorFile(home), "utf8"), "my version\n");
  });

  it("installs a behavior file that is missing", () => {
    const home = makeHome([]);

    runSync(makeHub({ withExternal: true }), home);

    assert.equal(fs.readFileSync(behaviorFile(home), "utf8"), "hub version\n");
  });
});

describe("shared folder used by skills", () => {
  const shared = (root) => path.join(root, "projects/workflow/skills/common/_shared/phase.md");
  const installed = (home, file) => path.join(home, ".agents/skills", file);

  function makeHubWithShared() {
    const root = makeHub({ withExternal: true });
    write(shared(root), "hub phase\n");
    return root;
  }

  it("installs _shared and replaces a stale copy", () => {
    const home = makeHome([]);
    write(installed(home, "_shared/phase.md"), "stale phase\n");

    runSync(makeHubWithShared(), home);

    assert.equal(fs.readFileSync(installed(home, "_shared/phase.md"), "utf8"), "hub phase\n");
  });

  it("neither copies nor prunes other underscore folders", () => {
    const home = makeHome(["_local"]);
    const root = makeHubWithShared();
    write(path.join(root, "projects/workflow/skills/common/_draft/note.md"), "draft\n");

    runSync(root, home);

    assert.deepEqual(installedSkills(home), ["_local", "_shared", "intranet", "portable"]);
  });

  it("makes check.sh report a _shared that differs", () => {
    const home = makeHome([]);
    const root = makeHubWithShared();
    runSync(root, home);
    write(installed(home, "_shared/phase.md"), "edited by hand, longer than the hub\n");

    const result = spawnSync("bash", [path.join(root, "scripts/check.sh")], {
      env: { ...process.env, HOME: home },
      encoding: "utf8",
    });

    assert.notEqual(result.status, 0);
    assert.match(result.stdout, /DRIFT: agents\/_shared/);
  });
});

describe("sync.sh manifest", () => {
  const retire = (root, name) =>
    fs.rmSync(path.join(root, "projects/workflow/skills/common", name), { recursive: true });

  function hubWithRetired() {
    const root = makeHub({ withExternal: true });
    addSkill(path.join(root, "projects/workflow/skills/common"), "retired");
    return root;
  }

  it("records only the skills it installed", () => {
    const home = makeHome(["mine"]);

    runSync(makeHub({ withExternal: true }), home);

    assert.deepEqual(manifest(home), ["intranet", "portable"]);
  });

  it("prunes a skill it installed once the hub drops it, and keeps local ones", () => {
    const home = makeHome(["mine"]);
    const root = hubWithRetired();
    runSync(root, home);
    retire(root, "retired");

    runSync(root, home);

    assert.deepEqual(installedSkills(home), ["intranet", "mine", "portable"]);
    assert.deepEqual(manifest(home), ["intranet", "portable"]);
  });

  it("keeps entries while a source is missing, and prunes them when it returns", () => {
    const home = makeHome([]);
    const root = hubWithRetired();
    runSync(root, home);
    retire(root, "retired");
    const external = path.join(root, EXTERNAL_ROOT);
    fs.renameSync(external, `${external}.away`);

    runSync(root, home);

    assert.deepEqual(installedSkills(home), ["intranet", "portable", "retired"]);
    assert.deepEqual(manifest(home), ["intranet", "portable", "retired"]);

    fs.renameSync(`${external}.away`, external);
    runSync(root, home);

    assert.deepEqual(installedSkills(home), ["intranet", "portable"]);
  });

  it("does not write the manifest on a dry run", () => {
    const home = makeHome([]);

    runSync(makeHub({ withExternal: true }), home, "--dry-run");

    assert.equal(manifest(home), null);
  });
});
