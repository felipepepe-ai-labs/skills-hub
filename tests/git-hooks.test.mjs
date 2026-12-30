import { describe, it, afterEach } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const REPO_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SHA = "a".repeat(40);
const ZERO = "0".repeat(40);
const tempDirs = [];

// Git exports GIT_* to hooks; the throwaway repos must not inherit them.
const cleanEnv = Object.fromEntries(
  Object.entries(process.env).filter(([key]) => !key.startsWith("GIT_")),
);

function tempDir() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "skills-hub-hooks-"));
  tempDirs.push(dir);
  return dir;
}

function script(file, body) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `#!/usr/bin/env bash\n${body}\n`, { mode: 0o755 });
}

// Repo with the real hooks, a stub lint and a stub global hooks directory.
function makeRepo({ lintExit = 0, globalExit = 0 } = {}) {
  const root = tempDir();
  const globalHooks = tempDir();
  const log = path.join(root, "calls.log");
  const env = { ...cleanEnv, GIT_CONFIG_GLOBAL: path.join(globalHooks, "gitconfig") };

  fs.cpSync(path.join(REPO_DIR, ".githooks"), path.join(root, ".githooks"), { recursive: true });
  fs.cpSync(
    path.join(REPO_DIR, "scripts/validate-branch.sh"),
    path.join(root, "scripts/validate-branch.sh"),
  );
  script(path.join(root, "scripts/lint.sh"), `echo lint >> "${log}"\nexit ${lintExit}`);
  for (const hook of ["pre-commit", "commit-msg", "pre-push"]) {
    const read = hook === "pre-push" ? "cat" : 'echo "$*"';
    script(
      path.join(globalHooks, hook),
      `echo "${hook} $(${read})" >> "${log}"\nexit ${globalExit}`,
    );
  }
  execFileSync("git", ["init", "-q", root], { env });
  execFileSync("git", ["config", "--global", "core.hooksPath", globalHooks], { env });
  return { root, env, log };
}

function runHook(repo, hook, { input = "", args = [] } = {}) {
  return spawnSync(path.join(repo.root, ".githooks", hook), args, {
    cwd: repo.root,
    env: repo.env,
    input,
    encoding: "utf8",
  });
}

function calls(repo) {
  return fs.existsSync(repo.log) ? fs.readFileSync(repo.log, "utf8").trim().split("\n") : [];
}

const ref = (name, local = SHA) => `refs/heads/${name} ${local} refs/heads/${name} ${ZERO}\n`;

afterEach(() => {
  while (tempDirs.length) fs.rmSync(tempDirs.pop(), { recursive: true, force: true });
});

describe("validate-branch.sh", () => {
  const validate = (...args) =>
    spawnSync("bash", [path.join(REPO_DIR, "scripts/validate-branch.sh"), ...args]).status;

  it("accepts the GitFlow combinations", () => {
    assert.equal(validate("feature/x", "develop"), 0);
    assert.equal(validate("release/v1.2.3", "main"), 0);
    assert.equal(validate("hotfix/x", "main"), 0);
    assert.equal(validate("feature/x"), 0);
  });

  it("rejects a wrong base or an unknown branch name", () => {
    assert.equal(validate("feature/x", "main"), 1);
    assert.equal(validate("release/v1.2.3", "develop"), 1);
    assert.equal(validate("release/next"), 1);
    assert.equal(validate("fix/x"), 1);
  });
});

describe("pre-push hook", () => {
  it("runs the global hook with the pushed refs, then lint", () => {
    const repo = makeRepo();

    assert.equal(runHook(repo, "pre-push", { input: ref("feature/x") }).status, 0);
    assert.deepEqual(calls(repo), [`pre-push ${ref("feature/x").trim()}`, "lint"]);
  });

  it("stops when the global hook rejects the push", () => {
    const repo = makeRepo({ globalExit: 1 });

    assert.equal(runHook(repo, "pre-push", { input: ref("feature/x") }).status, 1);
    assert.equal(calls(repo).includes("lint"), false);
  });

  it("rejects a branch name outside GitFlow before linting", () => {
    const repo = makeRepo();

    assert.equal(runHook(repo, "pre-push", { input: ref("fix/x") }).status, 1);
    assert.equal(calls(repo).includes("lint"), false);
  });

  it("fails when lint fails", () => {
    const repo = makeRepo({ lintExit: 1 });

    assert.equal(runHook(repo, "pre-push", { input: ref("feature/x") }).status, 1);
  });

  it("skips the checks for tags and branch deletions", () => {
    const repo = makeRepo({ lintExit: 1 });
    const input = `refs/tags/v1 ${SHA} refs/tags/v1 ${ZERO}\n${ref("fix/x", ZERO)}`;

    assert.equal(runHook(repo, "pre-push", { input }).status, 0);
    assert.equal(calls(repo).includes("lint"), false);
  });
});

describe("delegating hooks", () => {
  for (const hook of ["pre-commit", "commit-msg"]) {
    it(`${hook} runs the global hook and keeps its exit code`, () => {
      const repo = makeRepo({ globalExit: 1 });

      assert.equal(runHook(repo, hook, { args: ["msg-file"] }).status, 1);
      assert.deepEqual(calls(repo), [`${hook} msg-file`]);
    });
  }
});
