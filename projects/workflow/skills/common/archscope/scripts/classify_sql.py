#!/usr/bin/env python3
"""Classify routine-body table accesses as read | write | call, from the SQL AST.

The engine catalog records that routine R depends on table T, but never whether
it reads or writes it. This script recovers that by parsing each routine body
with sqlglot and walking the tree. There is no regex fallback: a body that does
not parse becomes an `unresolved` entry, never a guess.

Usage:
    classify_sql.py [--schema=<default>] [--dialect=<name>] [--verbose] < in.json > out.json
    uvx --with sqlglot python classify_sql.py < input.json

Options:
    --schema=<default>  Qualify bare table names with this schema so `orders`
                        and `public.orders` become the same node id. Without it
                        names are emitted exactly as written in the body.
    --dialect=<name>    Override the `dialect` field of the payload.
    --verbose           One line per routine on stderr (never on stdout):
                        parse outcome and the read/write/call counts. Use it to
                        see which routine broke a run.

Input (stdin, JSON):
    {
      "dialect": "postgres",
      "schema": "public",
      "routines": [
        {"id": "public.sp_close_day", "schema": "public", "name": "sp_close_day",
         "kind": "procedure", "source": "CREATE PROCEDURE ...", "file": "db://..."}
      ]
    }

Output (stdout, JSON):
    {
      "deps": [{"from": "<routine id>", "to": "<table or routine>", "type": "read|write|call"}],
      "unresolved": [{"file": "...", "symbol": "...", "reason": "sql-parse-error", "detail": "..."}],
      "stats": {"routines": 12, "parsed": 10, "opaque": 1, "failed": 1}
    }

Identifier matching is case-insensitive: `Orders` and `orders` are one table.
Every engine archscope supports either folds unquoted identifiers or ignores
case outright, so treating them as two would invent a node and split one
write into a phantom read.

`deps[].to` carries the name as written in the body (qualified with `--schema`
when given). Joining it to a node id is the caller's job and must be done
case-insensitively.

Exit codes: 0 = done, 2 = bad input, 3 = sqlglot unavailable.
"""

import json
import re
import sys

try:
    import sqlglot
    from sqlglot import exp
except ImportError:
    json.dump(
        {
            "error": "sqlglot-unavailable",
            "hint": "install it (pip install sqlglot) or run via `uvx --with sqlglot python ...`. "
                    "Do NOT fall back to regex: emit every access as unresolved "
                    "with reason 'no-sql-parser' instead.",
        },
        sys.stdout,
    )
    sys.stdout.write("\n")
    sys.exit(3)


# DML nodes whose target table is written, each with the operation it performs.
# The distinction survives into `ops`: for maintenance work, "who deletes from
# this table" and "who inserts into it" are different questions.
WRITE_OPS = (
    (exp.Insert, "insert"),
    (exp.Update, "update"),
    (exp.Delete, "delete"),
    (exp.Merge, "merge"),
)
WRITE_TARGETS = tuple(cls for cls, _ in WRITE_OPS)

# Statements sqlglot degrades to an opaque Command when it cannot model them.
# `CALL p()` is the common one and it carries a real routine-to-routine edge.
CALL_VERBS = {"CALL", "EXEC", "EXECUTE"}

# TRUNCATE is a mass delete, and exactly the kind of write a maintainer wants
# named. sqlglot models it as its own node with the tables in `expressions`;
# older versions and some dialects still degrade it to a Command, so both paths
# are covered.
TRUNCATE_VERB = "TRUNCATE"
TRUNCATE_NODE = getattr(exp, "TruncateTable", None)

# Leading qualified identifier of a degraded `CALL schema.proc(args)` payload.
CALL_NAME = re.compile(r"^\s*([A-Za-z_][\w$]*(?:\s*\.\s*[A-Za-z_][\w$]*)*)")

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def canon(name):
    """Case-insensitive identity of an identifier."""
    return str(name or "").strip().lower()


def clean(text):
    """Parser messages carry ANSI colour codes; they must not reach the JSON."""
    return ANSI.sub("", str(text)).replace("\n", " ")


def target_table(node):
    """Return the Table a DML node writes to, unwrapping INSERT INTO t (cols)."""
    this = node.this
    if isinstance(this, exp.Schema):  # INSERT INTO t (a, b)
        this = this.this
    return this if isinstance(this, exp.Table) else None


def write_op(node):
    """Which write operation a DML node performs."""
    for cls, name in WRITE_OPS:
        if isinstance(node, cls):
            return name
    return None


def cte_names(tree):
    """Names bound by WITH clauses — these are not real tables."""
    names = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            names.add(canon(alias))
    return names


def literal_text(node):
    """Return the raw SQL text of a routine body carried as a string node."""
    if isinstance(node, exp.Heredoc) or (isinstance(node, exp.Literal) and node.is_string):
        inner = node.this
        if isinstance(inner, str):
            return inner
        if inner is not None and isinstance(getattr(inner, "this", None), str):
            return inner.this
    return None


def body_statements(statement, dialect):
    """Split a routine into (body statements, names that are the routine itself).

    Engines return routine sources in two shapes. Postgres/MySQL hand back the
    body only, or a CREATE whose body is a dollar-quoted string that sqlglot
    keeps as an opaque Heredoc — that text must be parsed separately or every
    access inside it is lost. SQL Server/Oracle inline the body in the AST, so
    the wrapper itself is walkable; there only the routine's own identifier has
    to be filtered out, since sqlglot models it as a Table.
    """
    if not isinstance(statement, exp.Create):
        return [statement], set()

    own = set()
    if statement.this is not None:
        for t in statement.this.find_all(exp.Table):
            full = exp.table_name(t)
            own.add(canon(full))
            own.add(canon(full.rsplit(".", 1)[-1]))

    text = literal_text(statement.args.get("expression"))
    if text and text.strip():
        return [s for s in sqlglot.parse(text, dialect=dialect) if s], own

    return [statement], own


def command_target(node, verbs):
    """Leading identifier of a Command whose verb is one of `verbs`.

    sqlglot falls back to an opaque Command for statements it cannot model —
    `CALL p()`, `TRUNCATE TABLE t` — and the name we need sits in its payload.
    """
    if canon(node.this).upper() not in verbs:
        return None
    text = literal_text(node.args.get("expression"))
    if text is None:
        text = str(node.args.get("expression") or "")
    text = re.sub(r"^\s*TABLE\s+", "", text, flags=re.IGNORECASE)
    match = CALL_NAME.match(text)
    return re.sub(r"\s*", "", match.group(1)) if match else None


def classify(tree, known_routines, excluded, qualify):
    """Return (reads, writes, calls, unknown_calls).

    reads/writes map a case-folded key to the name as written, so a table
    touched as `Orders` and `orders` collapses into a single access.
    """
    locals_ = cte_names(tree) | excluded
    writes, reads = {}, {}
    calls, unknown = set(), set()

    def record(store, raw, op=None):
        """Store an access unless the name is a CTE or the routine itself.

        Each entry is `{name, ops}`: one table touched as `Orders` and `orders`
        is a single access, and a routine that inserts *and* deletes in the same
        table is still one access carrying both operations.

        Returns the case-folded key so the caller can cross-check the other
        store.
        """
        if canon(raw) in locals_:
            return None
        full = qualify(raw)
        key = canon(full)
        if key in locals_:
            return None
        entry = store.setdefault(key, {"name": full, "ops": set()})
        if op:
            entry["ops"].add(op)
        return key

    # Routines invoked through EXEC: sqlglot models the target as a Table, so
    # they must be claimed here or they surface later as a phantom table read.
    invoked = set()

    def invoke(raw):
        """Claim `raw` as a routine invocation and resolve it if we know it."""
        if not raw:
            return
        full, short = canon(raw), canon(str(raw).rsplit(".", 1)[-1])
        invoked.update({full, short})
        routine = known_routines.get(full) or known_routines.get(short)
        if routine:
            calls.add(routine)
        else:
            unknown.add(full)

    for node in tree.find_all(exp.Execute):
        this = node.this
        if isinstance(this, exp.Table):
            invoke(exp.table_name(this))

    for node in tree.find_all(exp.Command):
        invoke(command_target(node, CALL_VERBS))
        truncated = command_target(node, {TRUNCATE_VERB})
        if truncated:
            record(writes, truncated, "truncate")

    truncated_tables = set()
    if TRUNCATE_NODE is not None:
        for node in tree.find_all(TRUNCATE_NODE):
            for table in node.find_all(exp.Table):
                name = exp.table_name(table)
                truncated_tables.add(canon(name))
                record(writes, name, "truncate")

    for node in tree.find_all(*WRITE_TARGETS):
        table = target_table(node)
        if table is not None:
            record(writes, exp.table_name(table), write_op(node))

    # TRUNCATE / CREATE TABLE AS / DROP arrive as Command or DDL nodes.
    for node in tree.find_all(exp.Create, exp.Drop):
        if isinstance(node.this, (exp.Table, exp.Schema)):
            table = node.this.this if isinstance(node.this, exp.Schema) else node.this
            if isinstance(table, exp.Table):
                record(writes, exp.table_name(table))  # DDL: write with no subtype

    for table in tree.find_all(exp.Table):
        name = exp.table_name(table)
        if canon(name) in invoked or canon(name.rsplit(".", 1)[-1]) in invoked:
            continue  # an invoked routine, not a table
        if canon(name) in truncated_tables:
            continue  # already claimed as a truncate
        key = record(reads, name)
        if key is not None and key in writes:
            reads.pop(key, None)

    for node in tree.find_all(exp.Anonymous, exp.Func):
        name = canon(getattr(node, "name", ""))
        if name and name in known_routines:
            calls.add(known_routines[name])

    return reads, writes, calls, unknown


def main(argv):
    argv = argv[1:]
    flags = {a for a in argv if a.startswith("--") and "=" not in a}
    options = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)

    unknown_flags = flags - {"--verbose"}
    unknown_opts = set(options) - {"schema", "dialect"}
    if unknown_flags or unknown_opts:
        print("ERROR: unknown option(s): %s"
              % ", ".join(sorted(unknown_flags | {"--" + o for o in unknown_opts})),
              file=sys.stderr)
        return 2

    verbose = "--verbose" in flags

    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print("ERROR: stdin is not valid JSON: %s" % exc, file=sys.stderr)
        return 2

    dialect = options.get("dialect") or payload.get("dialect") or None
    default_schema = options.get("schema") or payload.get("schema") or ""
    routines = payload.get("routines", [])
    if not isinstance(routines, list):
        print("ERROR: 'routines' must be a list", file=sys.stderr)
        return 2

    def qualify(name):
        name = str(name)
        return "%s.%s" % (default_schema, name) if default_schema and "." not in name else name

    known = {}
    for routine in routines:
        rid = routine.get("id")
        for alias in (routine.get("name"), rid):
            if alias:
                known[canon(alias)] = rid

    deps, unresolved = [], []
    parsed_count = 0
    opaque_count = 0

    def log(rid, message):
        if verbose:
            print("classify_sql: %s — %s" % (rid, message), file=sys.stderr)

    for routine in routines:
        rid = routine.get("id")
        source = routine.get("source") or ""
        origin = routine.get("file") or "db://%s" % rid

        if not source.strip():
            # An empty body is only a property of the engine when the engine
            # exposes no logic at all; otherwise it is a body we could not read
            # (encrypted, wrapped, truncated) and that is a parse failure.
            engine_less = bool(payload.get("engine_exposes_no_logic"))
            unresolved.append({
                "file": origin,
                "symbol": rid,
                "reason": "engine-exposes-no-logic" if engine_less else "sql-parse-error",
                "detail": "catalog returned an empty routine body",
            })
            log(rid, "empty body -> unresolved")
            continue

        try:
            statements = [s for s in sqlglot.parse(source, dialect=dialect) if s]
        except Exception as exc:  # sqlglot raises several distinct error types
            unresolved.append({
                "file": origin,
                "symbol": rid,
                "reason": "sql-parse-error",
                "detail": clean("%s: %s" % (type(exc).__name__, exc))[:300],
            })
            log(rid, "parse error: %s" % clean(exc)[:120])
            continue

        parsed_count += 1
        reads, writes, calls, unknown = {}, {}, set(), set()

        def merge(store, more):
            """Fold one statement's accesses into the routine's, keeping ops."""
            for key, entry in more.items():
                target = store.setdefault(key, {"name": entry["name"], "ops": set()})
                target["ops"] |= entry["ops"]

        try:
            for statement in statements:
                body, own = body_statements(statement, dialect)
                for inner in body:
                    r, w, c, u = classify(inner, known, own, qualify)
                    merge(reads, r)
                    merge(writes, w)
                    calls |= c
                    unknown |= u
        except Exception as exc:
            parsed_count -= 1
            unresolved.append({
                "file": origin,
                "symbol": rid,
                "reason": "sql-parse-error",
                "detail": clean("body: %s: %s" % (type(exc).__name__, exc))[:300],
            })
            log(rid, "walk error: %s" % clean(exc)[:120])
            continue

        for key in list(reads):
            if key in writes:  # a table written in the body counts as a write
                reads.pop(key)
        calls.discard(rid)  # ignore self-recursion

        # The parser accepted the body and recovered nothing from inside it.
        # A routine that touches no table and calls nothing is vanishingly rare
        # in a real system, so this is not a routine without accesses: it is a
        # body we could not read. Reporting it as analysed would delete a real
        # writer from the map and leave the table's page claiming nobody writes
        # to it — a false answer wearing the face of a complete one.
        if not (reads or writes or calls):
            parsed_count -= 1
            opaque_count += 1
            unresolved.append({
                "file": origin,
                "symbol": rid,
                "reason": "opaque-routine-body",
                "detail": "the parser accepted the body but recovered no access from it "
                          "(typical of PL/SQL blocks, cursors and triggers)",
            })
            log(rid, "opaque body -> unresolved")
            continue

        for key in sorted(writes):
            entry = writes[key]
            dep = {"from": rid, "to": entry["name"], "type": "write"}
            if entry["ops"]:
                # Absent means "a write of unknown kind" — never an empty list,
                # which would claim knowledge we do not have.
                dep["ops"] = sorted(entry["ops"])
            deps.append(dep)
        for key in sorted(reads):
            deps.append({"from": rid, "to": reads[key]["name"], "type": "read"})
        for target in sorted(t for t in calls if t):
            deps.append({"from": rid, "to": target, "type": "call"})

        # A CALL to something no routine in the payload matches is a real hole:
        # dropping it silently would understate the graph.
        for name in sorted(unknown):
            unresolved.append({
                "file": origin,
                "symbol": rid,
                "reason": "dynamic-dispatch",
                "detail": "invokes '%s', which is not in the extracted routine set" % name,
            })

        log(rid, "parsed: %d read, %d write, %d call, %d unresolved call"
                 % (len(reads), len(writes), len(calls), len(unknown)))

    json.dump(
        {
            "deps": deps,
            "unresolved": unresolved,
            "stats": {
                "routines": len(routines),
                "parsed": parsed_count,
                "opaque": opaque_count,
                "failed": len(routines) - parsed_count - opaque_count,
            },
        },
        sys.stdout,
        indent=2,
        ensure_ascii=False,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
