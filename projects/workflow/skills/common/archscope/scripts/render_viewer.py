#!/usr/bin/env python3
"""Render the archscope viewer from architecture.json. Standard library only.

Usage:
    render_viewer.py <architecture.json> [--out=<index.html>] [--template=<path>]

Exit codes: 0 = written, 1 = invalid input or unsafe result, 2 = usage/IO error.

The viewer is a projection of `architecture.json`, never a second source: the
template is already built and verified, and rendering only substitutes the data
into it. Doing that by hand is how the page gets broken, because the graph lands
inside a `<script>` block and one `</script>` anywhere in it — a file path, a
symbol, a parser message — closes the tag early and leaves a blank page. This
script owns that escaping so no caller has to remember it.
"""

import json
import sys
from pathlib import Path

PLACEHOLDER = "__ARCHITECTURE_JSON__"
OUT_DIR_NAME = "archscope"
DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "viewer.template.html"


def escape(data):
    """Make the JSON inert to the HTML tokenizer without changing its meaning.

    Every `<` in a JSON document sits inside a string — the structural
    characters are only `{}[],:` and whitespace — so `<\\/` reaches JavaScript
    as the same text while `</script>` never appears in the markup.
    """
    return data.replace("</", "<\\/")


def main(argv):
    options = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
    flags = {a for a in argv if a.startswith("-") and "=" not in a}
    args = [a for a in argv if not a.startswith("-")]

    unknown = flags | {"--" + o for o in set(options) - {"out", "template"}}
    if unknown or len(args) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    source = Path(args[0])
    template_path = Path(options.get("template", DEFAULT_TEMPLATE))
    target = Path(options.get("out", source.resolve().parent / "index.html"))

    if target.parent.name != OUT_DIR_NAME:
        print("ERROR: el viewer se escribe dentro de un directorio %r, y este es %r.\n"
              "       archscope no escribe fuera de docs/archscope/."
              % (OUT_DIR_NAME, target.parent.name), file=sys.stderr)
        return 2

    try:
        data = source.read_text(encoding="utf-8")
        template = template_path.read_text(encoding="utf-8")
    except OSError as exc:
        print("ERROR leyendo la entrada: %s" % exc, file=sys.stderr)
        return 2

    # A viewer built from the wrong file would look empty rather than broken,
    # which is the harder failure to notice.
    try:
        doc = json.loads(data)
    except json.JSONDecodeError as exc:
        print("ERROR: %s no es JSON válido: %s" % (source, exc), file=sys.stderr)
        return 1
    if not isinstance(doc, dict) or "nodes" not in doc or "edges" not in doc:
        print("ERROR: %s no parece un architecture.json (faltan 'nodes' o 'edges')"
              % source, file=sys.stderr)
        return 1

    found = template.count(PLACEHOLDER)
    if found != 1:
        print("ERROR: la plantilla debe contener exactamente un %s, y contiene %d"
              % (PLACEHOLDER, found), file=sys.stderr)
        return 1

    page = template.replace(PLACEHOLDER, escape(data))

    # The whole point of the escaping, checked on the result rather than trusted:
    # the template closes its script exactly once.
    closings = page.count("</script>")
    if closings != 1:
        print("ERROR: la página resultante contiene %d cierres de <script> en vez de 1; "
              "no se escribe nada" % closings, file=sys.stderr)
        return 1

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")
    except OSError as exc:
        print("ERROR escribiendo %s: %s" % (target, exc), file=sys.stderr)
        return 2

    print("Renderizado %s · %d nodos, %d aristas, %d flujos"
          % (target, len(doc.get("nodes", [])), len(doc.get("edges", [])),
             len(doc.get("flows", []))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
