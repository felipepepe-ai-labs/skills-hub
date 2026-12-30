import { describe, it, afterEach } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import {
  EXTERNAL_ROOT, addSkill, cleanupTempDirs, makeHome, makeHub, tempDir, write,
} from "./helpers/hub.mjs";

const BRANCH = "feature/add-skill-mine";
const HUB_SKILL = "projects/workflow/skills/common/mine/SKILL.md";
const META = 'description: "Trigger: demo. Does a demo."\n';

// Sin configuración global: ni hooks ni identidad de quien ejecuta los tests.
const gitEnv = {
  GIT_CONFIG_NOSYSTEM: "1",
  GIT_CONFIG_GLOBAL: "/dev/null",
  GIT_AUTHOR_NAME: "t",
  GIT_AUTHOR_EMAIL: "t@example.invalid",
  GIT_COMMITTER_NAME: "t",
  GIT_COMMITTER_EMAIL: "t@example.invalid",
};

function git(cwd, ...args) {
  return execFileSync("git", args, { cwd, env: { ...process.env, ...gitEnv }, encoding: "utf8", stdio: "pipe" }).trim();
}

function repo(dir) {
  const bare = tempDir();
  git(bare, "init", "-q", "--bare");
  git(dir, "init", "-q", "-b", "develop");
  git(dir, "add", "-A");
  git(dir, "commit", "-qm", "chore: init");
  git(dir, "remote", "add", "origin", bare);
  git(dir, "push", "-q", "origin", "develop");
  return bare;
}

function setup() {
  const root = makeHub({ withExternal: true });
  write(path.join(root, "CHANGELOG.md"), "# Changelog\n\n## [Sin publicar]\n\n## [1.0.0]\n\n### Añadido\n\n- Old.\n");
  write(path.join(root, ".gitignore"), "external\n");
  const casa = path.join(root, "external/skills-casa");
  const casaBare = repo(casa);
  const hubBare = repo(root);

  const home = makeHome([]);
  const bin = tempDir();
  const ghLog = path.join(bin, "gh.log");
  write(path.join(bin, "gh"), `#!/bin/sh\necho "$PWD :: $*" >> "${ghLog}"\necho https://example.invalid/pr/1\n`);
  // ssh simulado: ejecuta la orden en el HOME de la "otra máquina".
  const remote = tempDir();
  write(
    path.join(bin, "ssh"),
    `#!/bin/sh\nwhile :; do case "$1" in -o|-l) shift 2 ;; *) break ;; esac; done\nshift\ncd "${remote}" && HOME="${remote}" exec sh -c "$*"\n`,
  );
  fs.chmodSync(path.join(bin, "gh"), 0o755);
  fs.chmodSync(path.join(bin, "ssh"), 0o755);

  const publish = (...args) =>
    spawnSync("bash", [path.join(root, "scripts/publish-skill.sh"), ...args], {
      env: { ...process.env, ...gitEnv, HOME: home, PATH: `${bin}:${process.env.PATH}` },
      encoding: "utf8",
    });
  const skill = (body = "", at = home) => {
    addSkill(path.join(at, ".agents/skills"), "mine", META);
    if (body) fs.appendFileSync(path.join(at, ".agents/skills/mine/SKILL.md"), body);
    return path.join(at, ".agents/skills/mine");
  };
  const prs = () => (fs.existsSync(ghLog) ? fs.readFileSync(ghLog, "utf8") : "");
  return { root, casa, casaBare, hubBare, home, remote, publish, skill, prs };
}

function assertUntouched(root) {
  assert.equal(git(root, "branch", "--show-current"), "develop");
  assert.equal(git(root, "status", "--porcelain"), "");
  assert.equal(git(root, "worktree", "list").split("\n").length, 1);
  assert.equal(git(root, "branch", "--list", "feature/*"), "");
}

const branches = (bare) => git(bare, "branch", "--list", "--format=%(refname:short)").split("\n");

afterEach(cleanupTempDirs);

describe("publish-skill", () => {
  it("pushes a branch with the skill and the changelog, and opens a PR", () => {
    const { root, hubBare, publish, skill, prs } = setup();
    const dir = skill();
    for (const junk of [".env", "node_modules/x.js", "__pycache__/x.pyc", ".git/config", "id.key"]) {
      write(path.join(dir, junk), "junk\n");
    }

    const result = publish("mine", "--to=hub");

    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(
      git(hubBare, "diff", "--name-only", "develop", BRANCH).split("\n"),
      ["CHANGELOG.md", HUB_SKILL],
    );
    assert.match(
      git(hubBare, "show", `${BRANCH}:CHANGELOG.md`),
      /## \[Sin publicar\]\n\n### Añadido\n\n- Skill `mine`\.\n\n## \[1\.0\.0\]/,
    );
    assert.equal(git(hubBare, "log", "-1", "--format=%s", BRANCH), "feat(skills): add mine skill");
    assert.match(prs(), /pr create --base develop --head feature\/add-skill-mine/);
    assertUntouched(root);
  });

  it("publishes to the private repo", () => {
    const { root, casa, casaBare, hubBare, publish, skill } = setup();
    skill("Servidor nas.casa en 192.168.0.9\n");

    const result = publish("mine", "--to=casa");

    assert.equal(result.status, 0, result.stderr);
    assert.ok(branches(casaBare).includes(BRANCH));
    assert.ok(!branches(hubBare).includes(BRANCH));
    assert.equal(git(casaBare, "diff", "--name-only", "develop", BRANCH), "projects/casa/skills/common/mine/SKILL.md");
    assertUntouched(casa);
    assertUntouched(root);
  });

  it("keeps private data out of the public repo unless allowed", () => {
    for (const secret of ["host nas.casa", "ip 192.168.0.9", "ip 10.1.2.3", "path /home/ada/x", "mail ada@corp.io"]) {
      const { root, hubBare, publish, skill } = setup();
      skill(`${secret}\n`);

      const blocked = publish("mine", "--to=hub");

      assert.equal(blocked.status, 1, secret);
      assert.ok(blocked.stderr.includes(secret), blocked.stderr);
      assert.ok(!branches(hubBare).includes(BRANCH));
      assertUntouched(root);
    }
    const { hubBare, publish, skill } = setup();
    skill("host nas.casa\n");
    assert.equal(publish("mine", "--to=hub", "--allow-private").status, 0);
    assert.ok(branches(hubBare).includes(BRANCH));
  });

  it("stops before the commit in a dry run", () => {
    const { root, hubBare, publish, skill, prs } = setup();
    skill();

    const result = publish("mine", "--to=hub", "--dry-run");

    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /SKILL\.md/);
    assert.deepEqual(branches(hubBare), ["develop"]);
    assert.equal(prs(), "");
    assertUntouched(root);
  });

  it("rejects invalid or duplicated skills", () => {
    const { root, hubBare, publish, skill, home } = setup();
    const dir = skill();
    const fails = (args, message) => {
      const result = publish(...args);
      assert.notEqual(result.status, 0, String(args));
      assert.match(result.stderr, message);
      assertUntouched(root);
    };

    fails(["mine"], /Uso:/);
    fails(["../mine", "--to=hub"], /Uso:/);
    fails(["absent", "--to=hub"], /No se encuentra/);
    fails(["mine", "--to=hub", "--from=-oProxyCommand=x"], /Uso:/);
    addSkill(path.join(home, ".agents/skills"), "portable", META);
    fails(["portable", "--to=hub"], /ya existe en el catálogo/);

    fs.symlinkSync("/etc/hostname", path.join(dir, "leak"));
    fails(["mine", "--to=hub"], /enlaces/);
    fs.rmSync(path.join(dir, "leak"));

    fs.appendFileSync(path.join(dir, "SKILL.md"), "line\n".repeat(300));
    fails(["mine", "--to=hub"], /300 líneas/);
    fs.writeFileSync(path.join(dir, "SKILL.md"), "---\nname: other\n---\n");
    fails(["mine", "--to=hub"], /name/);

    git(root, "push", "-q", "origin", `develop:${BRANCH}`);
    skill();
    fails(["mine", "--to=hub"], /Ya existe la rama/);
    assert.ok(branches(hubBare).includes(BRANCH));
  });

  it("cleans up when the catalog validation fails", () => {
    const { root, hubBare, publish, skill } = setup();
    skill("Run `rm -rf /` now.\n");

    const result = publish("mine", "--to=hub");

    assert.notEqual(result.status, 0);
    assert.ok(!branches(hubBare).includes(BRANCH));
    assertUntouched(root);
  });

  it("brings the skill from another machine over ssh", () => {
    const { hubBare, remote, publish, skill } = setup();
    skill("", remote);

    const result = publish("mine", "--to=hub", "--from=user@other");

    assert.equal(result.status, 0, result.stderr);
    assert.match(git(hubBare, "show", `${BRANCH}:${HUB_SKILL}`), /name: mine/);
  });
});
