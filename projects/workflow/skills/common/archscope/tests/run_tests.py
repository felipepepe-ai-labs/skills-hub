#!/usr/bin/env python3
"""Regression suite for the archscope skill. Standard library only.

Usage:
    python3 tests/run_tests.py [-v] [--only=<substring>]

Exit codes: 0 = every case passed (skips are not failures), 1 = a case failed.

Every case here exists because the corresponding defect was once real. Each one
must fail when its fix is reverted — a green test that survives the revert
proves nothing. When you fix something in this skill, add the case with it.

Cases that need sqlglot or Chromium are SKIPPED, never failed, so the suite
stays useful offline. The scripts are exercised through their CLI, in a
temporary directory, exactly as SKILL.md invokes them.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent
SCRIPTS = SKILL / "scripts"
FIXTURES = TESTS / "fixtures"
TEMPLATE = SKILL / "assets" / "viewer.template.html"

MARKER_RE = re.compile(r"\[\[FILL:[^\]]+\]\]")
LINK_RE = re.compile(r"\]\(([^)]+)\)")


class Skip(Exception):
    """Raised by a case whose external dependency is unavailable."""


CASES = []


def case(name):
    def register(fn):
        CASES.append((name, fn))
        return fn
    return register


# ------------------------------------------------------------------ helpers

def run(*args, stdin=None, cwd=None, timeout=300):
    """Run a command and return (code, stdout, stderr)."""
    proc = subprocess.run(
        [str(a) for a in args], input=stdin, cwd=cwd, timeout=timeout,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def validate(*args, **kw):
    return run(sys.executable, SCRIPTS / "validate_architecture.py", *args, **kw)


def docs_cmd(*args, **kw):
    return run(sys.executable, SCRIPTS / "generate_docs.py", *args, **kw)


_sqlglot_cmd = []


def classify(*args, stdin=None):
    """Invoke classify_sql.py through whichever launcher can import sqlglot."""
    if not _sqlglot_cmd:
        try:
            import sqlglot  # noqa: F401
            _sqlglot_cmd.append([sys.executable])
        except ImportError:
            uvx = shutil.which("uvx")
            _sqlglot_cmd.append(
                [uvx, "--with", "sqlglot", "python"] if uvx else None)
    launcher = _sqlglot_cmd[0]
    if launcher is None:
        raise Skip("sqlglot no está instalado y no hay uvx para proporcionarlo")
    return run(*launcher, SCRIPTS / "classify_sql.py", *args, stdin=stdin)


def freshness(*args, **kw):
    return run(sys.executable, SCRIPTS / "freshness.py", *args, **kw)


def git_repo(tmp, files):
    """A throwaway git repo with `files` committed. Returns its path."""
    if not shutil.which("git"):
        raise Skip("git no está disponible")
    repo = tmp / "repo"
    (repo / "src").mkdir(parents=True)
    for name, body in files.items():
        (repo / name).write_text(body, encoding="utf-8")
    # El entorno puede traer hooks o plantillas globales (por ejemplo, uno que
    # exige pull request para ramas protegidas). El repo de prueba tiene que ser
    # inmune a la configuración de la máquina.
    isolate = ["-c", "core.hooksPath=/dev/null", "-c", "init.templateDir=",
               "-c", "commit.gpgsign=false",
               "-c", "user.name=archscope tests", "-c", "user.email=tests@archscope.local"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "--no-verify", "-qm", "base"]):
        code, _, err = run("git", "-C", repo, *isolate, *cmd)
        if code != 0:
            raise Skip("git no utilizable en este entorno: %s" % err.strip()[:120])
    return repo


def chromium():
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise Skip("no hay Chromium para comprobar el DOM renderizado")


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def write_json(path, doc):
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return Path(path)


def render(doc_path, out_path):
    """Render the viewer through the real script, never a copy of its logic."""
    code, out, err = run(sys.executable, SCRIPTS / "render_viewer.py", doc_path,
                         "--out=%s" % out_path)
    eq(code, 0, "render_viewer" + (err and " — " + err))
    return Path(out_path)


def render_unescaped(doc_path, out_path):
    """The naive substitution, kept only to prove the escaping case is real."""
    tpl = TEMPLATE.read_text(encoding="utf-8")
    data = Path(doc_path).read_text(encoding="utf-8")
    Path(out_path).write_text(tpl.replace("__ARCHITECTURE_JSON__", data), encoding="utf-8")
    return Path(out_path)


def eq(actual, expected, what):
    if actual != expected:
        raise AssertionError("%s: esperado %r, obtenido %r" % (what, expected, actual))


def has(haystack, needle, what):
    if needle not in haystack:
        raise AssertionError("%s: no aparece %r en:\n%s" % (what, needle, haystack[:800]))


def hasnt(haystack, needle, what):
    if needle in haystack:
        raise AssertionError("%s: aparece %r y no debería" % (what, needle))


def deps_of(payload, kind):
    return {d["to"] for d in payload["deps"] if d["type"] == kind}


def build_tree(tmp, doc=None, name="architecture.json"):
    """Write a graph and generate its doc tree. Returns (root, doc_path)."""
    root = tmp / "docs" / "archscope"
    root.mkdir(parents=True, exist_ok=True)
    path = write_json(root / name, doc if doc is not None else fixture("architecture.valid.json"))
    code, out, err = docs_cmd(path, "--out=%s" % root)
    eq(code, 0, "generate_docs debería generar el árbol%s" % (err and " — " + err))
    return root, path, out


# -------------------------------------------------------------- validator

@case("validate: el grafo válido pasa, y el WARNING de webhook no lo bloquea")
def t_validate_ok(tmp):
    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    code, out, err = validate(path)
    eq(code, 0, "código de salida" + (err and " — " + err))
    has(out, "OK", "resumen")
    has(out, "WARN", "el warning de cobertura de trigger se informa, no bloquea")


@case("validate: una FK que apunta a un nodo inexistente es un error")
def t_validate_fk(tmp):
    doc = fixture("architecture.valid.json")
    for node in doc["nodes"]:
        if node.get("fks"):
            node["fks"][0]["references"]["node"] = "public.fantasma"
            break
    else:
        raise AssertionError("el fixture perdió su FK: el caso ya no prueba nada")
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "código de salida")
    has(out, "is not a known node id", "mensaje")
    has(out, "user_id", "el mensaje nombra la columna culpable")


@case("validate: dos aristas con la misma tripleta (from, to, call) son un error")
def t_validate_dup_edge(tmp):
    doc = fixture("architecture.valid.json")
    twin = dict(doc["edges"][1], id="e-twin")
    doc["edges"].append(twin)
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "código de salida")
    has(out, "duplicates the triple", "mensaje")
    has(out, "e-twin", "el mensaje nombra la arista duplicada")


@case("validate: un flag mal escrito falla en vez de ignorarse")
def t_validate_unknown_flag(tmp):
    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    code, _, err = validate(path, "--fixstats")
    eq(code, 2, "código de salida")
    has(err, "unknown option", "mensaje")


@case("validate: el fixture con branches legítimos sigue pasando")
def t_validate_branch_ok(tmp):
    doc = fixture("architecture.valid.json")
    branches = [s for f in doc["flows"] for s in f["steps"] if s.get("branch")]
    assert len(branches) >= 2, "el fixture perdió sus branches: el control ya no controla nada"
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 0, "un fan-out desde un nodo ya alcanzado es legítimo y no puede fallar")


@case("validate: un branch desde un nodo que el flujo nunca alcanzó es un error")
def t_validate_branch_dangling(tmp):
    doc = fixture("architecture.valid.json")
    flow = doc["flows"][0]
    step = next(s for s in flow["steps"] if s.get("branch"))
    # Una arista real, pero que sale de un nodo al que este flujo nunca llega.
    step.update({"from": "job1", "to": "api", "call": "run_nightly",
                 "evidence": {"file": "cron.yaml", "symbol": "nightly"}})
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "código de salida")
    has(out, "branches from", "mensaje")
    has(out, "step %d" % step["n"], "el mensaje nombra el paso")


@case("validate: el paso 1 no puede declararse branch")
def t_validate_branch_first(tmp):
    doc = fixture("architecture.valid.json")
    doc["flows"][0]["steps"][0]["branch"] = True
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "código de salida")
    has(out, "step 1 cannot be a branch", "mensaje")


@case("validate: un paso no puede citar un fichero distinto al de su arista")
def t_validate_evidence_mismatch(tmp):
    doc = fixture("architecture.valid.json")
    step = doc["flows"][0]["steps"][1]
    step["evidence"] = dict(step["evidence"], file="api/inventado.py")
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "código de salida")
    has(out, "one of the two citations is invented", "mensaje")
    has(out, "api/inventado.py", "el mensaje nombra el fichero del paso")
    has(out, "api/main.py", "el mensaje nombra el fichero de la arista")


@case("validate --fix-stats: recalcula stats y los escribe en disco")
def t_validate_fix_stats(tmp):
    doc = fixture("architecture.valid.json")
    doc["stats"] = {"nodes_by_lane": {}, "edges_by_access": {},
                    "data_access": {"resolved": 99, "dynamic": 99, "pct_resolved": 1.0}}
    path = write_json(tmp / "a.json", doc)
    code, out, err = validate(path, "--fix-stats")
    eq(code, 0, "código de salida" + (err and " — " + err))
    da = json.loads(path.read_text(encoding="utf-8"))["stats"]["data_access"]
    eq(da["resolved"], 3, "accesos a datos resueltos")
    eq(da["dynamic"], 1, "accesos dinámicos")
    eq(da["pct_resolved"], 75.0, "porcentaje resuelto")


# ------------------------------------------------------------- ensamblado

def assemble(*args, **kw):
    return run(sys.executable, SCRIPTS / "assemble_architecture.py", *args, **kw)


def phase_partials(tmp):
    """Split the fixture into the partials phases 1A/1B/1C/2 would emit."""
    doc = fixture("architecture.valid.json")
    code_lanes = {"client", "frontend", "backend", "infra", "external"}
    parts = {
        "1a": {"nodes": [n for n in doc["nodes"] if n["lane"] in code_lanes],
               "edges": [e for e in doc["edges"] if not e["to"].startswith("public.")]},
        "1b": {"nodes": [n for n in doc["nodes"] if n["lane"] == "data"]},
        "1c": {"edges": [e for e in doc["edges"] if e["to"].startswith("public.")],
               "unresolved": doc["unresolved"]},
        "2": {"flows": doc["flows"]},
    }
    folder = tmp / "parciales"
    folder.mkdir()
    for name, part in parts.items():
        write_json(folder / ("%s.json" % name), part)
    return folder, doc


@case("assemble: los parciales por fase vuelven a formar el grafo original")
def t_assemble_roundtrip(tmp):
    folder, original = phase_partials(tmp)
    target = tmp / "architecture.json"
    code, out, err = assemble("--dir=%s" % folder, "--out=%s" % target)
    eq(code, 0, "ensamblado" + (err and " — " + err))

    built = json.loads(target.read_text(encoding="utf-8"))
    for key in ("nodes", "edges", "flows", "unresolved"):
        eq(sorted(map(json.dumps, built[key])), sorted(map(json.dumps, original[key])),
           "la colección %r no sobrevivió al ensamblado" % key)

    # Y el resultado tiene que pasar el validador, no solo parecerse.
    code, _, _ = validate(target, "--fix-stats")
    eq(code, 0, "el grafo ensamblado debe validar")


@case("assemble: no rellena un campo ausente, lo rechaza")
def t_assemble_no_filling(tmp):
    doc = fixture("architecture.valid.json")
    doc["nodes"][0].pop("files")
    partial = write_json(tmp / "1a.json", {"nodes": doc["nodes"]})
    target = tmp / "architecture.json"
    code, out, _ = assemble(partial, "--out=%s" % target)

    eq(code, 1, "completar un campo ausente es exactamente lo que no debe pasar")
    has(out, "no rellena campos", "el error explica dónde va lo que falta")
    assert not target.exists(), "escribió un grafo pese al elemento incompleto"


@case("assemble: un id repetido con contenido distinto es un conflicto")
def t_assemble_conflict(tmp):
    doc = fixture("architecture.valid.json")
    uno = write_json(tmp / "uno.json", {"nodes": [doc["nodes"][0]]})
    otro = write_json(tmp / "otro.json",
                      {"nodes": [dict(doc["nodes"][0], label="Otro nombre")]})
    code, out, _ = assemble(uno, otro, "--out=%s" % (tmp / "a.json"))
    eq(code, 1, "código de salida")
    has(out, "contenido distinto", "mensaje")
    has(out, "label", "el error nombra el campo que difiere")


@case("assemble: un id repetido idéntico se deduplica")
def t_assemble_dedup(tmp):
    doc = fixture("architecture.valid.json")
    partial = write_json(tmp / "1a.json", {"nodes": [doc["nodes"][0]]})
    target = tmp / "architecture.json"
    code, _, err = assemble(partial, partial, "--out=%s" % target)
    eq(code, 0, "el mismo elemento dos veces no es un conflicto" + (err and " — " + err))
    eq(len(json.loads(target.read_text(encoding="utf-8"))["nodes"]), 1, "nodos")


@case("assemble: una clave desconocida no se ignora en silencio")
def t_assemble_unknown_key(tmp):
    partial = write_json(tmp / "1a.json", {"nodos": []})
    code, out, _ = assemble(partial, "--out=%s" % (tmp / "a.json"))
    eq(code, 1, "una errata en el nombre de la colección perdería datos sin avisar")
    has(out, "clave desconocida", "mensaje")


@case("assemble: no inventa stats ni meta")
def t_assemble_no_stats(tmp):
    folder, _ = phase_partials(tmp)
    target = tmp / "architecture.json"
    eq(assemble("--dir=%s" % folder, "--out=%s" % target)[0], 0, "ensamblado")
    built = json.loads(target.read_text(encoding="utf-8"))
    eq(built.get("stats"), None, "stats es de validate --fix-stats")
    eq(built.get("meta"), None, "meta es de freshness --stamp")


# -------------------------------------------------------------- frescura

def _stamped(tmp):
    """A repo, a map citing one of its files, and the map already stamped."""
    repo = git_repo(tmp, {"src/app.py": "def handler():\n    return 1\n"})
    doc = fixture("architecture.valid.json")
    doc["edges"][0]["evidence"]["file"] = "src/app.py"
    doc["flows"][0]["steps"][0]["evidence"]["file"] = "src/app.py"
    path = write_json(tmp / "a.json", doc)
    code, out, err = freshness("--stamp", path, "--repo=%s" % repo)
    eq(code, 0, "sellado" + (err and " — " + err))
    return repo, path


@case("freshness --stamp: rellena meta desde git, no a mano")
def t_freshness_stamp(tmp):
    repo, path = _stamped(tmp)
    meta = json.loads(path.read_text(encoding="utf-8"))["meta"]
    head = run("git", "-C", repo, "rev-parse", "HEAD")[1].strip()
    eq(meta["commit"], head, "commit sellado")
    eq(meta["dirty"], False, "árbol limpio")
    assert meta.get("generated_at"), "no se registró la fecha de generación"


@case("freshness --check: un mapa recién sellado sigue vigente")
def t_freshness_current(tmp):
    repo, path = _stamped(tmp)
    code, out, _ = freshness("--check", path, "--repo=%s" % repo)
    eq(code, 0, "código de salida")
    has(out, "sigue siendo válido", "mensaje")


@case("freshness --check: detecta que un fichero citado ha cambiado")
def t_freshness_stale(tmp):
    repo, path = _stamped(tmp)
    (repo / "src" / "app.py").write_text("def handler():\n    return 2\n", encoding="utf-8")
    code, out, _ = freshness("--check", path, "--repo=%s" % repo)
    eq(code, 1, "un cambio en un fichero citado caduca el mapa")
    has(out, "CADUCADO", "mensaje")
    has(out, "src/app.py", "el informe nombra el fichero")


@case("freshness --check: detecta un cambio en un fichero citado ya commiteado")
def t_freshness_stale_committed(tmp):
    repo, path = _stamped(tmp)
    (repo / "src" / "app.py").write_text("def handler():\n    return 3\n", encoding="utf-8")
    isolate = ["-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
               "-c", "user.name=archscope tests", "-c", "user.email=tests@archscope.local"]
    run("git", "-C", repo, *isolate, "add", "-A")
    code, _, err = run("git", "-C", repo, *isolate, "commit", "--no-verify", "-qm", "cambio")
    eq(code, 0, "commit de la prueba" + (err and " — " + err.strip()[:120]))

    code, out, _ = freshness("--check", path, "--repo=%s" % repo)
    eq(code, 1, "el mapa quedó atrás respecto a HEAD")
    has(out, "src/app.py", "el informe nombra el fichero")
    has(out, "confirmado", "un cambio commiteado se marca como confirmado")


@case("freshness --check: un cambio en un fichero NO citado no caduca el mapa")
def t_freshness_unrelated(tmp):
    repo, path = _stamped(tmp)
    (repo / "src" / "otro.py").write_text("# nadie lo cita\n", encoding="utf-8")
    code, out, _ = freshness("--check", path, "--repo=%s" % repo)
    eq(code, 0, "«el repo ha cambiado» siempre es cierto y no dice nada")


@case("freshness --check: sin meta.commit o sin git, no verificable")
def t_freshness_unverifiable(tmp):
    repo, path = _stamped(tmp)
    stamped = json.loads(path.read_text(encoding="utf-8"))

    sin_meta = write_json(tmp / "sin-meta.json", {k: v for k, v in stamped.items()
                                                 if k != "meta"})
    code, _, err = freshness("--check", sin_meta, "--repo=%s" % repo)
    eq(code, 2, "sin meta.commit no se puede afirmar nada")
    has(err, "NO VERIFICABLE", "mensaje")

    code, _, err = freshness("--check", path, "--repo=%s" % (tmp / "no-es-un-repo"))
    eq(code, 2, "fuera de un repositorio git")
    has(err, "NO VERIFICABLE", "mensaje")


@case("validate: un cuerpo opaco cuenta como acceso no resuelto")
def t_validate_opaque_counts(tmp):
    doc = fixture("architecture.valid.json")
    doc["unresolved"].append({"file": "db://pkg_x", "symbol": "pkg_x",
                              "reason": "opaque-routine-body"})
    path = write_json(tmp / "a.json", doc)
    code, _, err = validate(path, "--fix-stats")
    eq(code, 0, "código de salida" + (err and " — " + err))
    da = json.loads(path.read_text(encoding="utf-8"))["stats"]["data_access"]
    eq(da["dynamic"], 2, "el cuerpo opaco se suma a los accesos no resueltos")
    eq(da["pct_resolved"], 60.0, "y por tanto baja la cobertura declarada")


# ----------------------------------------------------------- doc generator

@case("generate_docs: convive con architecture.json e index.html sin --force")
def t_docs_coexist(tmp):
    root = tmp / "docs" / "archscope"
    root.mkdir(parents=True)
    path = write_json(root / "architecture.json", fixture("architecture.valid.json"))
    render(path, root / "index.html")
    code, out, err = docs_cmd(path, "--out=%s" % root)
    eq(code, 0, "los artefactos propios de las fases 4-5 no deben exigir --force"
                + (err and " — " + err))
    has(out, "Escritos", "resumen")


@case("generate_docs: no escribe en un docs/ que no sea suyo, y no destruye lo que hay")
def t_docs_out_guard(tmp):
    docs = tmp / "docs"
    docs.mkdir()
    real = docs / "README.md"
    original = "# Documentación del proyecto\n\nEsto lo escribió una persona.\n"
    real.write_text(original, encoding="utf-8")

    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    code, _, err = docs_cmd(path, "--out=%s" % docs)

    eq(code, 2, "un destino que no se llama archscope debe rechazarse")
    # Lo que importa no es que avise, sino que no destruya: README.md está en
    # OWN_FILES y apuntando a un docs/ real se sobrescribiría en silencio.
    eq(real.read_text(encoding="utf-8"), original,
       "la documentación escrita por una persona fue modificada")
    has(err, "archscope", "el error dice cuál es el destino correcto")


@case("generate_docs: acepta cualquier profundidad mientras el directorio sea archscope")
def t_docs_out_depth(tmp):
    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    deep = tmp / "apps" / "api" / "docs" / "archscope"
    code, out, err = docs_cmd(path, "--out=%s" % deep)
    eq(code, 0, "un monorepo necesita un mapa por aplicación" + (err and " — " + err))
    assert (deep / "README.md").is_file(), "no se generó el árbol en la ruta profunda"


@case("generate_docs: un destino rechazado no llega a crearse")
def t_docs_out_no_mkdir(tmp):
    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    target = tmp / "sitio" / "equivocado"
    code, _, _ = docs_cmd(path, "--out=%s" % target)
    eq(code, 2, "código de salida")
    assert not target.exists(), "se creó un directorio en un destino inválido"


@case("generate_docs: un fichero ajeno en el destino sigue exigiendo --force")
def t_docs_foreign(tmp):
    root = tmp / "docs" / "archscope"
    root.mkdir(parents=True)
    (root / "MI_DOC.md").write_text("documentación real del proyecto\n", encoding="utf-8")
    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    code, _, err = docs_cmd(path, "--out=%s" % root)
    eq(code, 1, "código de salida")
    has(err, "MI_DOC.md", "el error nombra el fichero ajeno")


@case("generate_docs: regenerar borra la página de un flujo que ya no existe")
def t_docs_orphans(tmp):
    root, path, _ = build_tree(tmp)
    assert (root / "escenarios" / "f2.md").is_file()

    doc = fixture("architecture.valid.json")
    doc["flows"] = [f for f in doc["flows"] if f["id"] != "f2"]
    write_json(path, doc)
    code, out, err = docs_cmd(path, "--out=%s" % root)
    eq(code, 0, "código de salida" + (err and " — " + err))
    assert not (root / "escenarios" / "f2.md").exists(), \
        "la página del flujo descartado sobrevivió a la regeneración"
    has(out, "huérfana", "el informe declara el barrido")


@case("generate_docs: dos ids que colisionan producen dos páginas distintas")
def t_docs_slug(tmp):
    doc = fixture("architecture.valid.json")
    doc["nodes"] += [
        {"id": "svc:pay", "label": "PayA", "lane": "backend", "kind": "service", "files": ["a.py"]},
        {"id": "svc-pay", "label": "PayB", "lane": "backend", "kind": "service", "files": ["b.py"]},
    ]
    root, _, out = build_tree(tmp, doc)
    pages = sorted((root / "componentes").glob("svc-pay*.md"))
    eq(len(pages), 2, "una de las dos fichas pisó a la otra")
    titles = {p.read_text(encoding="utf-8").splitlines()[0] for p in pages}
    eq(titles, {"# PayA", "# PayB"}, "títulos de las fichas")
    has(out, "colisión", "el informe declara la desambiguación")


@case("generate_docs --check: bloquea con marcadores y pasa cuando se rellenan")
def t_docs_check(tmp):
    root, _, _ = build_tree(tmp)
    code, out, _ = docs_cmd("--check", "--out=%s" % root)
    eq(code, 1, "con marcadores pendientes debe fallar")
    has(out, "[[FILL]]", "mensaje")

    for page in root.rglob("*.md"):
        page.write_text(MARKER_RE.sub("resuelto", page.read_text(encoding="utf-8")),
                        encoding="utf-8")
    code, out, _ = docs_cmd("--check", "--out=%s" % root)
    eq(code, 0, "sin marcadores debe pasar")


@case("generate_docs: todo enlace relativo resuelve a un fichero existente")
def t_docs_links(tmp):
    root, _, _ = build_tree(tmp)
    broken = []
    for page in sorted(root.rglob("*.md")):
        for target in LINK_RE.findall(page.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "#")):
                continue
            if not (page.parent / target.split("#")[0]).resolve().exists():
                broken.append("%s -> %s" % (page.relative_to(root), target))
    eq(broken, [], "enlaces rotos")


@case("R1 · la ficha de una tabla separa quién la toca desde aplicación y desde paquete")
def t_docs_origin_split(tmp):
    root, _, _ = build_tree(tmp)
    page = (root / "componentes" / "public.orders.md").read_text(encoding="utf-8")
    has(page, "Escritores desde aplicaciones (1)", "escritores de aplicación")
    has(page, "Escritores desde paquetes y procedimientos (1)", "escritores de paquete")
    has(page, "API", "el escritor de aplicación aparece")
    has(page, "pkg_pedidos", "el escritor de paquete aparece")


@case("R1 · la ficha declara qué porcentaje del acceso a datos se resolvió")
def t_docs_coverage(tmp):
    root, _, _ = build_tree(tmp)
    page = (root / "componentes" / "public.orders.md").read_text(encoding="utf-8")
    has(page, "75.0%", "porcentaje resuelto en la propia ficha")
    has(page, "no aparecen", "la advertencia sobre los accesos dinámicos")


@case("R2 · la ficha dice si insertan, modifican o borran")
def t_docs_ops_shown(tmp):
    root, _, _ = build_tree(tmp)
    page = (root / "componentes" / "public.orders.md").read_text(encoding="utf-8")
    has(page, "inserta, borra", "operaciones del escritor con ops")
    has(page, "sin determinar", "el escritor sin ops no se deja en blanco")


@case("R2 · ops solo puede calificar una escritura")
def t_validate_ops_on_read(tmp):
    doc = fixture("architecture.valid.json")
    read_edge = next(e for e in doc["edges"] if e["access"] != "write")
    read_edge["ops"] = ["insert"]
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "código de salida")
    has(out, "ops qualifies a write", "mensaje")


@case("R2 · un ops vacío afirma un conocimiento que no se tiene")
def t_validate_ops_empty(tmp):
    doc = fixture("architecture.valid.json")
    next(e for e in doc["edges"] if e["access"] == "write")["ops"] = []
    code, out, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 1, "un ops vacío debe rechazarse; la ausencia del campo es lo correcto")


@case("R2 · una escritura sin ops sigue siendo válida")
def t_validate_ops_absent(tmp):
    doc = fixture("architecture.valid.json")
    for edge in doc["edges"]:
        edge.pop("ops", None)
    code, _, _ = validate(write_json(tmp / "a.json", doc))
    eq(code, 0, "el subtipo desconocido es un resultado legítimo, no un error")


# ----------------------------------------------------------------- viewer

@case("viewer: la plantilla es texto limpio con un único marcador")
def t_template_hygiene(tmp):
    raw = TEMPLATE.read_bytes()
    eq(raw.count(b"\x00"), 0,
       "bytes NUL literales: el fichero pasa a ser binario para grep y file")
    eq(raw.count(b"__ARCHITECTURE_JSON__"), 1, "marcadores de inyección")


@case("viewer: un </script> en los datos no puede cerrar el <script> de la página")
def t_viewer_injection(tmp):
    doc = fixture("architecture.valid.json")
    doc["unresolved"].append({
        "file": "api/evil.py", "symbol": "x", "reason": "dynamic-sql",
        "detail": "rompe </script><h1>PWNED</h1> aquí",
    })
    out = tmp / "archscope"
    out.mkdir()
    path = write_json(out / "architecture.json", doc)

    escaped = render(path, out / "index.html").read_text(encoding="utf-8")
    eq(escaped.count("</script>"), 1, "el render debe dejar un solo cierre de script")

    # Sin escapar el fallo es real, no teórico: si esto deja de ser 2, el caso
    # ya no está probando nada.
    raw = render_unescaped(path, tmp / "raw.html").read_text(encoding="utf-8")
    eq(raw.count("</script>"), 2, "sin escapar los datos romperían la página")


@case("render_viewer: rechaza un fichero que no es un grafo, sin escribir nada")
def t_render_bad_input(tmp):
    out = tmp / "archscope"
    out.mkdir()
    bad = write_json(tmp / "cualquiera.json", {"cualquier": "cosa"})
    code, _, err = run(sys.executable, SCRIPTS / "render_viewer.py", bad,
                       "--out=%s" % (out / "index.html"))
    eq(code, 1, "un viewer construido del fichero equivocado parecería vacío, no roto")
    assert not (out / "index.html").exists(), "escribió una página pese al error"


@case("render_viewer: no escribe el viewer fuera de un directorio archscope")
def t_render_out_guard(tmp):
    path = write_json(tmp / "a.json", fixture("architecture.valid.json"))
    target = tmp / "otro" / "index.html"
    code, _, err = run(sys.executable, SCRIPTS / "render_viewer.py", path,
                       "--out=%s" % target)
    eq(code, 2, "código de salida")
    assert not target.parent.exists(), "creó un directorio en un destino inválido"


@case("render_viewer: una plantilla sin marcador es un error, no una página muda")
def t_render_bad_template(tmp):
    out = tmp / "archscope"
    out.mkdir()
    path = write_json(out / "architecture.json", fixture("architecture.valid.json"))
    plantilla = tmp / "sin-marcador.html"
    plantilla.write_text("<html><body>nada</body></html>", encoding="utf-8")
    code, _, _ = run(sys.executable, SCRIPTS / "render_viewer.py", path,
                     "--out=%s" % (out / "index.html"), "--template=%s" % plantilla)
    eq(code, 1, "código de salida")


@case("render_viewer: si el resultado tuviera dos cierres de script, no se escribe")
def t_render_result_guard(tmp):
    out = tmp / "archscope"
    out.mkdir()
    path = write_json(out / "architecture.json", fixture("architecture.valid.json"))
    # Una plantilla con un cierre de más: la red de seguridad se comprueba sobre
    # el resultado, no sobre la confianza en el escape.
    plantilla = tmp / "doble.html"
    plantilla.write_text("<script>const DATA = __ARCHITECTURE_JSON__;</script>\n</script>",
                         encoding="utf-8")
    code, _, err = run(sys.executable, SCRIPTS / "render_viewer.py", path,
                       "--out=%s" % (out / "index.html"), "--template=%s" % plantilla)
    eq(code, 1, "una página con el script cerrado dos veces no debe escribirse")
    assert not (out / "index.html").exists(), "escribió la página pese al error"


@case("viewer: el DOM renderizado no dibuja ninguna arista sin selección")
def t_viewer_dom(tmp):
    binary = chromium()
    out = tmp / "archscope"
    out.mkdir()
    path = write_json(out / "architecture.json", fixture("architecture.valid.json"))
    page = render(path, out / "index.html")
    code, out, _ = run(binary, "--headless=new", "--no-sandbox", "--disable-gpu",
                       "--virtual-time-budget=3000", "--window-size=1500,900",
                       "--dump-dom", "file://%s" % page, timeout=120)
    eq(code, 0, "chromium")
    eq(len(re.findall(r'class="node', out)), 7, "tarjetas dibujadas")
    eq(len(re.findall(r'class="edge', out)), 0, "aristas dibujadas sin selección")
    eq(len(re.findall(r'class="flow', out)), 2, "escenarios listados")


# ------------------------------------------------------------- classify_sql

@case("classify_sql: `Orders` y `orders` son una sola tabla, escrita")
def t_sql_case(tmp):
    code, out, err = classify("--schema=public", stdin=(FIXTURES / "routines.postgres.json")
                              .read_text(encoding="utf-8"))
    eq(code, 0, "código de salida" + (err and " — " + err[-400:]))
    payload = json.loads(out)
    writes = deps_of(payload, "write")
    reads = deps_of(payload, "read")
    lower = {w.lower() for w in writes}
    assert "public.orders" in lower, "la escritura sobre Orders se perdió: %s" % writes
    assert not any(r.lower() == "public.orders" for r in reads), \
        "la misma tabla aparece como lectura y escritura: %s" % reads
    eq(len([d for d in payload["deps"] if d["to"].lower() == "public.orders"]), 1,
       "accesos distintos a la misma tabla")


@case("classify_sql: un CALL resuelto es una arista; uno sin resolver es un hueco")
def t_sql_call(tmp):
    code, out, err = classify(stdin=(FIXTURES / "routines.postgres.json")
                              .read_text(encoding="utf-8"))
    eq(code, 0, "código de salida" + (err and " — " + err[-400:]))
    payload = json.loads(out)
    assert "public.sp_close_day" in deps_of(payload, "call"), \
        "el CALL a una rutina conocida no produjo arista"
    ghosts = [u for u in payload["unresolved"] if u["reason"] == "dynamic-dispatch"]
    eq(len(ghosts), 1, "invocaciones sin resolver declaradas")
    has(ghosts[0]["detail"], "sp_ghost", "detalle del hueco")


@case("classify_sql: EXEC no inventa una tabla leída con el nombre del procedimiento")
def t_sql_exec(tmp):
    code, out, err = classify(stdin=(FIXTURES / "routines.tsql.json").read_text(encoding="utf-8"))
    eq(code, 0, "código de salida" + (err and " — " + err[-400:]))
    payload = json.loads(out)
    assert "dbo.sp_inner" in deps_of(payload, "call"), "el EXEC no produjo arista de llamada"
    reads = {r.lower() for r in deps_of(payload, "read")}
    assert "dbo.sp_inner" not in reads, "el procedimiento invocado se contó como tabla leída"
    # sp_inner escribe dbo.clients y lee DBO.CLIENTS: un solo acceso, el write.
    inner = [d for d in payload["deps"]
             if d["from"] == "dbo.sp_inner" and d["to"].lower() == "dbo.clients"]
    eq(len(inner), 1, "dbo.clients y DBO.CLIENTS deben ser un solo acceso")
    eq(inner[0]["type"], "write", "la escritura manda sobre la lectura de la misma tabla")


@case("classify_sql: los detalles de error no arrastran secuencias ANSI")
def t_sql_ansi(tmp):
    code, out, err = classify(stdin=(FIXTURES / "routines.postgres.json")
                              .read_text(encoding="utf-8"))
    eq(code, 0, "código de salida" + (err and " — " + err[-400:]))
    payload = json.loads(out)
    failures = [u for u in payload["unresolved"] if u["reason"] == "sql-parse-error"]
    assert failures, "el fixture debe incluir un cuerpo que no parsea"
    for entry in failures:
        hasnt(entry["detail"], "\x1b", "detalle de %s" % entry["symbol"])


@case("classify_sql: el esquema por defecto cualifica los nombres desnudos")
def t_sql_schema(tmp):
    payload = fixture("routines.postgres.json")
    payload.pop("schema", None)  # sin esquema por defecto, ni en el payload ni en la CLI
    raw = json.dumps(payload)

    bare = json.loads(classify(stdin=raw)[1])
    assert any("." not in d["to"] for d in bare["deps"]), \
        "sin esquema por defecto debe quedar algún nombre sin cualificar"

    # La opción de CLI y la clave `schema` del payload deben ser equivalentes.
    for args, stdin in ((("--schema=public",), raw), ((), json.dumps(fixture("routines.postgres.json")))):
        out = json.loads(classify(*args, stdin=stdin)[1])
        assert all("." in d["to"] for d in out["deps"]), \
            "todo destino debe venir cualificado (args=%s)" % (args,)


@case("classify_sql: cada escritura sale con la operación que la produjo")
def t_sql_ops(tmp):
    code, out, err = classify(stdin=(FIXTURES / "routines.ops.json").read_text(encoding="utf-8"))
    eq(code, 0, "código de salida" + (err and " — " + err[-400:]))
    ops = {d["to"].lower(): d.get("ops") for d in json.loads(out)["deps"]}
    eq(ops.get("public.orders"), ["delete", "insert"],
       "INSERT y DELETE sobre la misma tabla son un acceso con dos operaciones")
    eq(ops.get("public.clientes"), ["update"], "UPDATE")
    eq(ops.get("public.staging"), ["truncate"], "TRUNCATE es una escritura, no una lectura")
    assert "public.catalogo" in ops and ops["public.catalogo"] is None, \
        "una lectura no lleva ops"


@case("classify_sql: un cuerpo que parsea sin recuperar nada se declara opaco")
def t_sql_opaque(tmp):
    payload = json.dumps({"dialect": "oracle", "routines": [
        {"id": "TRG_PEDIDOS", "name": "trg_pedidos", "kind": "procedure",
         "source": "CREATE OR REPLACE TRIGGER trg_pedidos AFTER INSERT ON pedidos "
                   "FOR EACH ROW BEGIN INSERT INTO historico (id) VALUES (:NEW.id); END;"}]})
    code, out, err = classify(stdin=payload)
    eq(code, 0, "código de salida" + (err and " — " + err[-300:]))
    result = json.loads(out)
    eq([u["reason"] for u in result["unresolved"]], ["opaque-routine-body"],
       "una rutina de la que no se extrae nada no puede pasar en silencio")
    eq(result["stats"]["parsed"], 0, "no cuenta como analizada")
    eq(result["stats"]["opaque"], 1, "cuenta como opaca")


@case("classify_sql: una rutina que sí se entiende no se marca como opaca")
def t_sql_not_opaque(tmp):
    code, out, err = classify(stdin=(FIXTURES / "routines.ops.json").read_text(encoding="utf-8"))
    eq(code, 0, "código de salida" + (err and " — " + err[-300:]))
    result = json.loads(out)
    eq([u for u in result["unresolved"] if u["reason"] == "opaque-routine-body"], [],
       "marcar como opaca una rutina bien analizada haría inútil la señal")
    eq(result["stats"]["opaque"], 0, "ninguna opaca")


@case("classify_sql: ninguna rutina PL/SQL queda en silencio")
def t_sql_no_silence(tmp):
    payload = (FIXTURES / "routines.plsql.json").read_text(encoding="utf-8")
    code, out, err = classify(stdin=payload)
    eq(code, 0, "código de salida" + (err and " — " + err[-300:]))
    result = json.loads(out)

    routines = {r["id"] for r in json.loads(payload)["routines"]}
    with_access = {d["from"] for d in result["deps"]}
    declared = {u["symbol"] for u in result["unresolved"]}
    silent = sorted(routines - with_access - declared)

    # La cobertura de sqlglot sobre PL/SQL es baja y eso es un hecho del
    # entorno. Lo que no se tolera es que una rutina desaparezca sin dejar ni
    # un acceso ni un hueco: la ficha de su tabla diría que nadie la escribe.
    eq(silent, [], "rutinas que no producen ni accesos ni huecos")


@case("classify_sql: una opción desconocida falla")
def t_sql_unknown_flag(tmp):
    code, _, err = classify("--schemas=public", stdin='{"routines": []}')
    eq(code, 2, "código de salida")
    has(err, "unknown option", "mensaje")


# -------------------------------------------------------------------- main

def main(argv):
    verbose = "-v" in argv
    only = next((a.split("=", 1)[1] for a in argv if a.startswith("--only=")), "")

    passed, failed, skipped = 0, [], []
    for name, fn in CASES:
        if only and only not in name:
            continue
        with tempfile.TemporaryDirectory(prefix="archscope-test-") as tmp:
            try:
                fn(Path(tmp))
            except Skip as exc:
                skipped.append((name, str(exc)))
                print("SKIP  %s — %s" % (name, exc))
                continue
            except Exception as exc:  # noqa: BLE001 — a case failing is data, not a crash
                failed.append((name, exc))
                print("FAIL  %s\n      %s" % (name, str(exc).replace("\n", "\n      ")))
                continue
        passed += 1
        if verbose:
            print("ok    %s" % name)

    print("\n%d pasados · %d fallados · %d saltados" % (passed, len(failed), len(skipped)))
    if skipped and not verbose:
        print("(usa -v para el detalle de los saltados)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
