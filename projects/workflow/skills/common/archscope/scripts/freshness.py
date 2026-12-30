#!/usr/bin/env python3
"""Stamp an architecture.json with its source revision, and check it is still true.

Usage:
    freshness.py --stamp <architecture.json> [--repo=<path>]
    freshness.py --check <architecture.json> [--repo=<path>] [-v]

Exit codes:
    0 = stamped, or still current
    1 = stale: files the map cites have changed since it was generated
    2 = not verifiable (no git, no meta.commit, unknown commit, IO error)

A map that cannot say when it was true is read as if it were true now, and a
stale architecture map does not fail loudly: it gets consulted and believed.
`--stamp` fills `meta` from git instead of leaving it to be typed by hand;
`--check` answers whether the map still describes what it claims to describe.

The check is deliberately narrow. "The repository changed" is always true and
never useful. What matters is whether the *cited* files changed — the ones in
`edges[].evidence.file` and `nodes[].files[]` — because those are what every
claim in the documentation rests on. Paths that are not repository files
(`db://schema.routine`, absolute paths outside the repo) are ignored and
reported as skipped, never silently counted as unchanged.
"""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

NON_FILE_PREFIXES = ("db://", "http://", "https://")


class GitError(Exception):
    """Git is unavailable, the path is not a repository, or a rev is unknown."""


def git(repo, *args):
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError("git is not usable: %s" % exc)
    if proc.returncode != 0:
        raise GitError((proc.stderr or proc.stdout).strip() or "git failed")
    return proc.stdout


def cited_files(doc):
    """Repository paths the map's claims rest on, plus the ones we cannot check."""
    raw = set()
    for edge in doc.get("edges", []):
        path = (edge.get("evidence") or {}).get("file")
        if path:
            raw.add(path)
    for node in doc.get("nodes", []):
        raw.update(p for p in (node.get("files") or []) if p)
    for flow in doc.get("flows", []):
        for step in flow.get("steps", []):
            path = (step.get("evidence") or {}).get("file")
            if path:
                raw.add(path)

    files, skipped = set(), set()
    for path in raw:
        (skipped if path.startswith(NON_FILE_PREFIXES) else files).add(path)
    return files, skipped


def working_changes(repo):
    """Paths modified in the working tree, one per file.

    `--untracked-files=all` matters: without it git collapses an untracked
    directory into a single `dir/` entry, and a cited file inside it would
    never match. `-z` avoids the quoting git applies to unusual paths.
    """
    raw = git(repo, "status", "--porcelain", "--untracked-files=all", "-z")
    records = [r for r in raw.split("\0") if r]
    paths, skip_next = set(), False
    for record in records:
        if skip_next:  # rename/copy origin, emitted right after its target
            skip_next = False
            continue
        if len(record) < 4:
            continue
        status, path = record[:2], record[3:]
        if status[0] in ("R", "C"):
            skip_next = True
        paths.add(path)
    return paths


def stamp(doc, repo):
    head = git(repo, "rev-parse", "HEAD").strip()
    dirty = bool(working_changes(repo))
    toplevel = git(repo, "rev-parse", "--show-toplevel").strip()

    meta = doc.setdefault("meta", {})
    meta["commit"] = head
    meta["dirty"] = dirty
    meta["repo"] = Path(toplevel).name
    meta["generated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return meta


def check(doc, repo, verbose):
    meta = doc.get("meta") or {}
    commit = meta.get("commit")
    if not commit:
        print("NO VERIFICABLE  el mapa no registra meta.commit; séllalo con --stamp "
              "al generarlo", file=sys.stderr)
        return 2

    head = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "cat-file", "-e", "%s^{commit}" % commit)  # raises if unknown

    files, skipped = cited_files(doc)
    if commit == head:
        changed = set()
    else:
        changed = {
            line.strip() for line in git(repo, "diff", "--name-only", commit, head).splitlines()
            if line.strip()
        } & files

    # An uncommitted change to a cited file makes the map stale too.
    working = working_changes(repo) & files

    stale = sorted(changed | working)

    print("mapa sellado en  %s%s" % (commit[:12], "  (árbol sucio)" if meta.get("dirty") else ""))
    print("HEAD actual      %s" % head[:12])
    print("ficheros citados %d comprobables · %d no comprobables (%s)"
          % (len(files), len(skipped), "catálogo o rutas externas" if skipped else "ninguna"))

    if verbose and skipped:
        for path in sorted(skipped):
            print("      sin comprobar: %s" % path)

    if not stale:
        print("\nOK  ningún fichero citado ha cambiado; el mapa sigue siendo válido.")
        return 0

    print("\nCADUCADO  %d fichero(s) citado(s) han cambiado desde que se generó:" % len(stale))
    for path in stale[:40]:
        origin = "sin confirmar" if path in working and path not in changed else "confirmado"
        print("      %s  (%s)" % (path, origin))
    if len(stale) > 40:
        print("      … y %d más" % (len(stale) - 40))
    print("\nRegenera el mapa antes de apoyar una decisión en él.")
    return 1


def main(argv):
    flags = {a for a in argv if a.startswith("-") and "=" not in a}
    options = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
    args = [a for a in argv if not a.startswith("-")]

    unknown = (flags - {"--stamp", "--check", "-v"}) | {
        "--" + o for o in set(options) - {"repo"}}
    if unknown or len(args) != 1 or ({"--stamp", "--check"} & flags) in ({"--stamp", "--check"}, set()):
        print(__doc__.strip(), file=sys.stderr)
        return 2

    target = Path(args[0])
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print("ERROR leyendo %s: %s" % (target, exc), file=sys.stderr)
        return 2

    repo = Path(options.get("repo", target.resolve().parent))

    try:
        if "--stamp" in flags:
            meta = stamp(doc, repo)
            target.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
                              encoding="utf-8")
            print("sellado  commit %s%s · %s"
                  % (meta["commit"][:12],
                     "  (árbol sucio)" if meta["dirty"] else "",
                     meta["generated_at"]))
            return 0
        return check(doc, repo, "-v" in flags)
    except GitError as exc:
        print("NO VERIFICABLE  %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
