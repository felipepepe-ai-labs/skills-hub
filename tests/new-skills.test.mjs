import { describe, it, afterEach } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { MANIFEST, addSkill, cleanupTempDirs, makeHome, makeHub, runSync, write } from "./helpers/hub.mjs";

const HEADER = /Skills nuevas fuera del catálogo \((\d+)\)/;
const skillsDir = (home, app = ".agents") => path.join(home, app, "skills");
const ignoreFile = (home) => path.join(home, ".config/skills-hub/ignored-skills");

function app(id) {
  return {
    id,
    installPath: { linux: `~/.${id}/skills` },
    detectPaths: { linux: [`~/.${id}`] },
    projects: ["workflow"],
    skillVariants: ["common"],
  };
}

function runIgnore(root, home, ...args) {
  return spawnSync("bash", [path.join(root, "scripts/ignore-skill.sh"), ...args], {
    env: { ...process.env, HOME: home },
    encoding: "utf8",
  });
}

afterEach(cleanupTempDirs);

describe("sync reports new skills", () => {
  it("lists a skill that is outside the catalog, with author and commands", () => {
    const root = makeHub({ withExternal: true });
    const home = makeHome([]);
    addSkill(skillsDir(home), "mine", 'metadata:\n  author: "Ada"\n');
    addSkill(skillsDir(home), "anon");

    const out = runSync(root, home);

    assert.equal(out.match(HEADER)?.[1], "2");
    assert.match(out, /mine\s+~\/\.agents\/skills\/mine\s+autor: Ada/);
    assert.match(out, /anon\s+~\/\.agents\/skills\/anon\s+autor: desconocido/);
    assert.match(out, /skills-hub publish <skill> --to=hub\|casa/);
    assert.match(out, /skills-hub ignore <skill>/);
  });

  it("stays quiet for everything that is not a new skill", () => {
    const root = makeHub({ withExternal: true });
    // En el catálogo, pero en una variante que esta app no instala.
    addSkill(path.join(root, "projects/workflow/skills/claude-only"), "only-claude");
    write(
      path.join(root, "config/projects.json"),
      fs.readFileSync(path.join(root, "config/projects.json"), "utf8").replace(
        '"common":"projects/workflow/skills/common"',
        '"common":"projects/workflow/skills/common","claude-only":"projects/workflow/skills/claude-only"',
      ),
    );
    const home = makeHome(["portable", "intranet", "only-claude", "retired", "synced", "_private", ".hidden"]);
    fs.writeFileSync(path.join(skillsDir(home), MANIFEST), "retired\n");
    write(path.join(skillsDir(home), "no-skill-file/notes.md"), "notes\n");
    addSkill(path.join(home, "elsewhere"), "linked");
    fs.symlinkSync(path.join(home, "elsewhere/linked"), path.join(skillsDir(home), "linked"));
    addSkill(skillsDir(home), "third-party");
    write(ignoreFile(home), "third-party\n");

    assert.doesNotMatch(runSync(root, home), HEADER);
  });

  it("reports a skill once when several apps have it", () => {
    const root = makeHub({ withExternal: false, apps: [app("agents"), app("claude")] });
    const home = makeHome([]);
    addSkill(skillsDir(home), "mine");
    addSkill(skillsDir(home, ".claude"), "mine");

    assert.equal(runSync(root, home).match(HEADER)?.[1], "1");
  });

  it("also reports them in a dry run", () => {
    const root = makeHub({ withExternal: true });
    const home = makeHome(["mine"]);

    assert.equal(runSync(root, home, "--dry-run").match(HEADER)?.[1], "1");
  });
});

describe("ignore-skill", () => {
  it("silences the named skills without duplicating them", () => {
    const root = makeHub({ withExternal: true });
    const home = makeHome(["one", "two"]);

    assert.equal(runIgnore(root, home, "one").status, 0);
    assert.equal(runIgnore(root, home, "one", "two").status, 0);

    assert.equal(fs.readFileSync(ignoreFile(home), "utf8"), "one\ntwo\n");
    assert.doesNotMatch(runSync(root, home), HEADER);
  });

  it("ignores every current new skill with --all", () => {
    const root = makeHub({ withExternal: true });
    const home = makeHome(["one", "two"]);

    assert.equal(runIgnore(root, home, "--all").status, 0);

    assert.equal(fs.readFileSync(ignoreFile(home), "utf8"), "one\ntwo\n");
  });

  it("rejects a name that is not a skill folder name", () => {
    const root = makeHub({ withExternal: true });
    const home = makeHome([]);

    assert.equal(runIgnore(root, home, "../x").status, 2);
    assert.equal(runIgnore(root, home).status, 2);
    assert.equal(fs.existsSync(ignoreFile(home)), false);
  });
});
