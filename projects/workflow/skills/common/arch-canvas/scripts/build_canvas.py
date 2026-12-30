#!/usr/bin/env python3
"""Validate an arch-canvas data file and inject it into the HTML template.

Usage:
  build_canvas.py <canvas.json> [--repo DIR] [--template PATH] [--out FILE]
                  [--check] [--strict] [--force]

Exit codes: 0 ok, 1 validation errors, 2 usage / IO errors.
Python standard library only.
"""
import argparse
import json
import re
import sys
from pathlib import Path

TOKEN = "__CANVAS_DATA__"
MARKER = 'id="canvas-data"'
DEFAULT_H = 64
OVERLAP_GAP = 8
KINDS = {"ui", "api", "mod", "store", "ext"}
SEVERITIES = {"high", "medium", "low"}
ISSUE_SOURCES = {"code", "engram", "docs"}
SOURCES = {"code", "cbm", "engram"}
LANGS = {"es", "en"}
TRIGGERS = {"user", "job", "webhook", "other"}
MAX_SYMBOL_BYTES = 2 * 1024 * 1024
NOTE_NO_TRIGGER = ("NOTE: no flow declares trigger job or webhook; check that scheduled "
                   "jobs and inbound webhooks were considered (or listed in unresolved[])")
LINE_RE = re.compile(r"^[0-9]+(-[0-9]+)?(,[0-9]+(-[0-9]+)?)*$")
SECRET_FILE_RE = re.compile(
    r"(^|/)(\.env(\..*)?|id_[^/]*|[^/]*\.pem|[^/]*\.key)$", re.IGNORECASE)
SECRET_TEXT_RE = re.compile(
    r"AKIA[0-9A-Z]{8,}|-----BEGIN|password\s*=|passwd\s*=|secret\s*=\s*\S|"
    r"api[_-]?key\s*=\s*\S", re.IGNORECASE)


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def err(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)


# ---------- structural helpers ----------

def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def need(rep, obj, key, types, where):
    """Check obj[key] exists with the given type(s); return value or None."""
    if not isinstance(obj, dict) or key not in obj:
        rep.err(f"{where}: missing required field '{key}'")
        return None
    val = obj[key]
    ok = is_num(val) if types == "num" else (
        isinstance(val, types) and not (types is int and isinstance(val, bool)))
    if types == (int, str):
        ok = isinstance(val, (int, str)) and not isinstance(val, bool)
    if not ok:
        rep.err(f"{where}.{key}: wrong type ({type(val).__name__})")
        return None
    return val


def check_enum(rep, val, allowed, where):
    if val is not None and val not in allowed:
        rep.err(f"{where}: unknown value '{val}' (allowed: {', '.join(sorted(allowed))})")


def check_evidence(rep, ev, where, required):
    if not isinstance(ev, list):
        rep.err(f"{where}: evidence must be an array")
        return []
    if required and not ev:
        rep.err(f"{where}: evidence must contain at least one entry")
    out = []
    for i, e in enumerate(ev):
        w = f"{where}[{i}]"
        f = need(rep, e, "file", str, w)
        if f is None:
            continue
        line = e.get("line")
        if line is not None and (not isinstance(line, str) or not LINE_RE.match(line)):
            rep.err(f"{w}.line: must be a string like '87-341' or '129-143,147'")
        if "symbol" in e and not isinstance(e["symbol"], str):
            rep.err(f"{w}.symbol: must be a string")
        check_evidence_path(rep, f, w)
        out.append(e)
    return out


def check_evidence_path(rep, f, where):
    if ".." in Path(f).parts or f.startswith(("/", "~")) or re.match(r"^[A-Za-z]:[\\/]", f):
        rep.err(f"{where}.file: must be relative without '..': {f}")
    if SECRET_FILE_RE.search(f.replace("\\", "/")):
        rep.err(f"{where}.file: looks like a secret file: {f}")


def scan_secrets(rep, node, where="$"):
    if isinstance(node, str):
        if SECRET_TEXT_RE.search(node):
            rep.err(f"{where}: string matches a secret pattern")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            scan_secrets(rep, v, f"{where}[{i}]")
    elif isinstance(node, dict):
        for k, v in node.items():
            scan_secrets(rep, v, f"{where}.{k}")


# ---------- section validators ----------

def validate_meta(rep, meta):
    if not isinstance(meta, dict):
        rep.err("meta: must be an object")
        return {}
    for k in ("project", "repo", "commit", "generated", "summary"):
        need(rep, meta, k, str, "meta")
    check_enum(rep, need(rep, meta, "lang", str, "meta"), LANGS, "meta.lang")
    srcs = need(rep, meta, "sources", list, "meta")
    if srcs is not None:
        if not srcs:
            rep.err("meta.sources: must not be empty")
        for s in srcs:
            check_enum(rep, s, SOURCES, "meta.sources")
    al = meta.get("pathAliases", {})
    if not isinstance(al, dict) or not all(isinstance(v, str) for v in al.values()):
        rep.err("meta.pathAliases: must map prefixes to strings")
        return {}
    return al


def validate_cols(rep, cols):
    if not isinstance(cols, list) or not cols:
        rep.err("cols: must be a non-empty array")
        return 0
    for i, c in enumerate(cols):
        need(rep, c, "t", str, f"cols[{i}]")
    return len(cols)


def validate_nodes(rep, nodes, ncols):
    ids, entries = set(), []
    if not isinstance(nodes, list) or not nodes:
        rep.err("nodes: must be a non-empty array")
        return ids, entries
    for i, n in enumerate(nodes):
        w = f"nodes[{i}]"
        nid = need(rep, n, "id", str, w)
        if nid is not None:
            w = f"nodes[{nid}]"
            if nid in ids:
                rep.err(f"{w}: duplicate node id")
            ids.add(nid)
        col = need(rep, n, "col", int, w)
        if col is not None and not 0 <= col < ncols:
            rep.err(f"{w}.col: {col} out of range (0..{ncols - 1})")
        y = need(rep, n, "y", "num", w)
        check_enum(rep, need(rep, n, "kind", str, w), KINDS, f"{w}.kind")
        need(rep, n, "t", str, w)
        need(rep, n, "d", str, w)
        h = n.get("h", DEFAULT_H) if isinstance(n, dict) else DEFAULT_H
        if not is_num(h) or h <= 0:
            rep.err(f"{w}.h: must be a positive number")
            h = DEFAULT_H
        ev = need(rep, n, "evidence", list, w)
        if ev is not None:
            check_evidence(rep, ev, f"{w}.evidence", True)
        if nid is not None and col is not None and y is not None:
            entries.append((nid, col, y, h))
    return ids, entries


def check_overlaps(rep, entries):
    for i, (a, ca, ya, ha) in enumerate(entries):
        for b, cb, yb, hb in entries[i + 1:]:
            if ca == cb and abs(ya - yb) < max(ha, hb) + OVERLAP_GAP:
                rep.err(f"nodes '{a}' and '{b}' overlap in column {ca} "
                        f"(|dy|={abs(ya - yb)} < {max(ha, hb) + OVERLAP_GAP})")


def validate_flows(rep, flows, ids):
    fids, edges, evs = set(), 0, []
    if not isinstance(flows, list):
        rep.err("flows: must be an array")
        return edges, evs
    for i, f in enumerate(flows):
        fid = need(rep, f, "id", str, f"flows[{i}]")
        w = f"flows[{fid if fid is not None else i}]"
        if fid is not None:
            if fid in fids:
                rep.err(f"{w}: duplicate flow id")
            fids.add(fid)
        need(rep, f, "name", str, w)
        if isinstance(f, dict) and "trigger" in f:
            check_enum(rep, f["trigger"], TRIGGERS, f"{w}.trigger")
        for x in (f.get("extra", []) if isinstance(f, dict) else []):
            if x not in ids:
                rep.err(f"{w}.extra: unknown node id '{x}'")
        steps = need(rep, f, "steps", list, w)
        if steps is not None and not steps and not f.get("extra"):
            rep.err(f"{w}: flow needs steps or extra nodes to highlight")
        for j, s in enumerate(steps or []):
            sw = f"{w}.steps[{j}]"
            for k in ("a", "b"):
                v = need(rep, s, k, str, sw)
                if v is not None and v not in ids:
                    rep.err(f"{sw}.{k}: unknown node id '{v}'")
            need(rep, s, "l", str, sw)
            need(rep, s, "t", str, sw)
            ev = need(rep, s, "evidence", list, sw)
            ev = check_evidence(rep, ev, f"{sw}.evidence", False) if ev is not None else []
            if not ev:
                rep.warn(f"{sw}: step has empty evidence")
            evs.extend((f"{sw}.evidence", e) for e in ev)
            edges += 1
    return edges, evs


def validate_issues(rep, issues, ids, nodes_ev):
    iids = set()
    if not isinstance(issues, list):
        rep.err("issues: must be an array")
        return
    for i, it in enumerate(issues):
        iid = need(rep, it, "id", (int, str), f"issues[{i}]")
        w = f"issues[{iid if iid is not None else i}]"
        if iid is not None:
            if iid in iids:
                rep.err(f"{w}: duplicate issue id")
            iids.add(iid)
        need(rep, it, "t", str, w)
        need(rep, it, "d", str, w)
        check_enum(rep, need(rep, it, "severity", str, w), SEVERITIES, f"{w}.severity")
        src = need(rep, it, "source", str, w)
        check_enum(rep, src, ISSUE_SOURCES, f"{w}.source")
        refs = need(rep, it, "nodes", list, w) or []
        for r in refs:
            if r not in ids:
                rep.err(f"{w}.nodes: unknown node id '{r}'")
        if src == "engram" and not any(nodes_ev.get(r) for r in refs):
            rep.warn(f"{w}: source=engram but no referenced node carries evidence")


def validate_unresolved(rep, items):
    if not isinstance(items, list):
        rep.err("unresolved: must be an array")
        return
    for i, u in enumerate(items):
        need(rep, u, "what", str, f"unresolved[{i}]")
        need(rep, u, "reason", str, f"unresolved[{i}]")


# ---------- repo existence checks ----------

def expand_alias(path, aliases):
    for prefix in sorted(aliases, key=len, reverse=True):
        if path.startswith(prefix):
            return aliases[prefix] + path[len(prefix):]
    return path


def resolve_files(repo, rel):
    if "*" in rel:
        return [p for p in repo.glob(rel) if p.is_file()]
    p = repo / rel
    return [p] if p.exists() else []


def count_lines(p):
    try:
        with open(p, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)


def file_has_symbol(p, symbol):
    """True if symbol occurs in p; None when the file is skipped (binary or too big)."""
    try:
        if p.stat().st_size > MAX_SYMBOL_BYTES:
            return None
        data = p.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return symbol in data.decode("utf-8", errors="replace")


def check_symbol(rep, where, e, rel, found):
    symbol = e.get("symbol")
    if not isinstance(symbol, str) or not symbol:
        return
    results = [file_has_symbol(p, symbol) for p in found]
    if any(r is None for r in results) or any(results):
        return
    rep.warn(f"{where}: symbol '{symbol}' not found in {rel}")


def check_repo(rep, repo, aliases, ev_list):
    for where, e in ev_list:
        rel = expand_alias(e["file"], aliases)
        if ".." in Path(rel).parts or rel.startswith("/"):
            rep.err(f"{where}: alias expands to an unsafe path: {rel}")
            continue
        found = resolve_files(repo, rel)
        if not found:
            rep.err(f"{where}: file not found under repo: {rel} (from '{e['file']}')")
            continue
        check_symbol(rep, where, e, rel, found)
        line = e.get("line")
        if line and len(found) == 1 and found[0].is_file():
            first = int(re.match(r"\d+", line).group())
            total = count_lines(found[0])
            if total is not None and first > total:
                rep.err(f"{where}: line {first} beyond end of {rel} ({total} lines)")


# ---------- orchestration ----------

def validate(data, repo=None):
    rep = Report()
    if not isinstance(data, dict):
        rep.err("root: must be a JSON object")
        return rep, {}
    aliases = validate_meta(rep, data.get("meta"))
    for k in ("cols", "nodes", "flows", "issues", "unresolved"):
        if k not in data:
            rep.err(f"root: missing required section '{k}'")
    ncols = validate_cols(rep, data.get("cols"))
    ids, entries = validate_nodes(rep, data.get("nodes"), ncols)
    check_overlaps(rep, entries)
    nodes_ev = {n.get("id"): n.get("evidence") for n in data.get("nodes", [])
                if isinstance(n, dict)}
    edges, step_ev = validate_flows(rep, data.get("flows"), ids)
    validate_issues(rep, data.get("issues"), ids, nodes_ev)
    validate_unresolved(rep, data.get("unresolved"))
    scan_secrets(rep, data)
    if repo is not None:
        ev_list = list(step_ev)
        for n in data.get("nodes", []):
            if isinstance(n, dict) and isinstance(n.get("evidence"), list):
                ev_list += [(f"nodes[{n.get('id')}].evidence", e)
                            for e in n["evidence"] if isinstance(e, dict) and "file" in e]
        check_repo(rep, repo, aliases, ev_list)
    stats = {
        "nodes": len(data.get("nodes", [])) if isinstance(data.get("nodes"), list) else 0,
        "edges": edges,
        "flows": len(data.get("flows", [])) if isinstance(data.get("flows"), list) else 0,
        "issues": len(data.get("issues", [])) if isinstance(data.get("issues"), list) else 0,
        "unresolved": len(data.get("unresolved", [])) if isinstance(data.get("unresolved"), list) else 0,
    }
    stats["note"] = trigger_note(data)
    return rep, stats


def trigger_note(data):
    """Return the NOTE text when no flow declares trigger job or webhook, else None."""
    flows = data.get("flows")
    if not isinstance(flows, list):
        return None
    if any(isinstance(f, dict) and f.get("trigger") in ("job", "webhook") for f in flows):
        return None
    return NOTE_NO_TRIGGER


def serialize(data):
    s = json.dumps(data, ensure_ascii=False)
    return (s.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def build(data, template_path, out_path, force):
    tpl = Path(template_path).read_text(encoding="utf-8")
    if tpl.count(TOKEN) != 1:
        raise ValueError(f"template must contain {TOKEN} exactly once (found {tpl.count(TOKEN)})")
    out = Path(out_path)
    if out.exists() and not force:
        if MARKER not in out.read_text(encoding="utf-8", errors="replace"):
            raise ValueError(f"refusing to overwrite {out}: not a canvas file (use --force)")
    # str.replace is literal, so backslashes in the data are kept as-is.
    out.write_text(tpl.replace(TOKEN, serialize(data)), encoding="utf-8")


def parse_args(argv):
    ap = argparse.ArgumentParser(description="Validate canvas.json and build the HTML canvas.")
    ap.add_argument("canvas")
    ap.add_argument("--repo")
    ap.add_argument("--template", default=str(Path(__file__).resolve().parent.parent
                                              / "assets" / "canvas.template.html"))
    ap.add_argument("--out")
    ap.add_argument("--check", action="store_true", help="validate only")
    ap.add_argument("--strict", action="store_true", help="warnings become errors")
    ap.add_argument("--force", action="store_true", help="overwrite any --out file")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if not args.check and not args.out:
        print("error: --out is required unless --check is given", file=sys.stderr)
        return 2
    repo = Path(args.repo) if args.repo else None
    if repo is not None and not repo.is_dir():
        print(f"error: --repo is not a directory: {repo}", file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(args.canvas).read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        print(f"error: cannot read {args.canvas}: {ex}", file=sys.stderr)
        return 2
    rep, stats = validate(data, repo)
    note = stats.pop("note", None)
    errors = list(rep.errors) + (rep.warnings if args.strict else [])
    for e in errors:
        print(f"ERROR: {e}", file=sys.stderr)
    if not args.strict:
        for w in rep.warnings:
            print(f"WARNING: {w}")
    if errors:
        print(f"FAILED: {len(errors)} error(s)", file=sys.stderr)
        return 1
    print("OK: " + ", ".join(f"{v} {k}" for k, v in stats.items())
          + f", {len(rep.warnings)} warning(s)")
    if note:
        print(note)
    if args.check:
        return 0
    try:
        build(data, args.template, args.out, args.force)
    except (OSError, ValueError) as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
