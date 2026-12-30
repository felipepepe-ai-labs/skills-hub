#!/usr/bin/env python3
"""Merge the per-phase partial JSONs into one architecture.json. Stdlib only.

Usage:
    assemble_architecture.py <partial.json>... [--out=<architecture.json>]
    assemble_architecture.py --dir=<folder> [--out=<architecture.json>]

Exit codes: 0 = assembled, 1 = conflict or incomplete element, 2 = usage/IO.

Phases 1A, 1B, 1C and 2 each emit their own partial; this joins them. It exists
so nobody has to improvise a generator for the largest, most structured file in
the process — and, more importantly, so the assembling step cannot invent.

A hand-rolled generator written under the pressure of "make the validator pass"
fills things in: a node without `files`, an edge without `evidence`, a missing
required field get a plausible default, the JSON validates, and the map lies
with a straight face. So this script refuses instead of completing. The place
for what is not known is `unresolved[]`, never a default value.

`stats` belongs to `validate_architecture.py --fix-stats` and `meta` to
`freshness.py --stamp`; neither is computed here.
"""

import json
import sys
from pathlib import Path

# Collections merged by identity, with the field that identifies each element.
COLLECTIONS = {
    "nodes": lambda e: e.get("id"),
    "edges": lambda e: e.get("id"),
    "flows": lambda e: e.get("id"),
    "unresolved": lambda e: (e.get("file"), e.get("symbol"), e.get("reason")),
}

# Required by the schema. Checked here so the failure names the partial it came
# from, which the schema validator cannot do once everything is merged.
REQUIRED = {
    "nodes": ("id", "label", "lane", "kind", "files"),
    "edges": ("id", "from", "to", "call", "access", "evidence"),
    "flows": ("id", "title", "entrypoint", "steps"),
    "unresolved": ("file", "reason"),
}

KNOWN_KEYS = set(COLLECTIONS) | {"stats", "meta"}


def load(path, errors):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append("%s: no se pudo leer (%s)" % (path, exc))
        return None
    if not isinstance(doc, dict):
        errors.append("%s: el parcial debe ser un objeto JSON" % path)
        return None
    for key in doc:
        if key not in KNOWN_KEYS:
            errors.append("%s: clave desconocida %r (¿errata?); las válidas son %s"
                          % (path, key, ", ".join(sorted(KNOWN_KEYS))))
    return doc


def differing_fields(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def assemble(paths, errors):
    merged = {name: {} for name in COLLECTIONS}
    origin = {name: {} for name in COLLECTIONS}

    for path in paths:
        doc = load(path, errors)
        if doc is None:
            continue

        for name, identify in COLLECTIONS.items():
            items = doc.get(name, [])
            if not isinstance(items, list):
                errors.append("%s: %r debe ser una lista" % (path, name))
                continue

            for item in items:
                if not isinstance(item, dict):
                    errors.append("%s: %s contiene un elemento que no es un objeto"
                                  % (path, name))
                    continue

                missing = [f for f in REQUIRED[name] if item.get(f) in (None, "")]
                if missing:
                    # Refusing beats completing: the gap belongs in unresolved[].
                    errors.append(
                        "%s: %s %r no trae %s. Ensamblar no rellena campos; si el "
                        "dato no existe, declara el hueco en unresolved[]"
                        % (path, name[:-1], identify(item), ", ".join(missing)))
                    continue

                key = identify(item)
                if key in merged[name]:
                    previous = merged[name][key]
                    if previous != item:
                        errors.append(
                            "%s: %s %r ya venía de %s con contenido distinto (difieren: %s)"
                            % (path, name[:-1], key, origin[name][key],
                               ", ".join(differing_fields(previous, item))))
                    continue  # identical duplicates collapse silently

                merged[name][key] = item
                origin[name][key] = path

    return {name: list(items.values()) for name, items in merged.items()}


def main(argv):
    options = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
    flags = {a for a in argv if a.startswith("-") and "=" not in a}
    args = [a for a in argv if not a.startswith("-")]

    unknown = flags | {"--" + o for o in set(options) - {"out", "dir"}}
    if unknown:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    if "dir" in options:
        folder = Path(options["dir"])
        if not folder.is_dir():
            print("ERROR: %s no es un directorio" % folder, file=sys.stderr)
            return 2
        paths = sorted(p for p in folder.glob("*.json") if p.name != "architecture.json")
    else:
        paths = [Path(a) for a in args]

    if not paths:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    errors = []
    doc = assemble(paths, errors)

    if errors:
        print("FAIL  %d problema(s) al ensamblar; no se escribe nada:" % len(errors))
        for error in errors[:40]:
            print("      " + error)
        if len(errors) > 40:
            print("      … y %d más" % (len(errors) - 40))
        return 1

    target = Path(options.get("out", "architecture.json"))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
    except OSError as exc:
        print("ERROR escribiendo %s: %s" % (target, exc), file=sys.stderr)
        return 2

    print("Ensamblado %s desde %d parcial(es): %d nodos, %d aristas, %d flujos, "
          "%d sin resolver"
          % (target, len(paths), len(doc["nodes"]), len(doc["edges"]),
             len(doc["flows"]), len(doc["unresolved"])))
    print("  falta calcular stats (validate_architecture.py --fix-stats) y "
          "sellar meta (freshness.py --stamp)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
