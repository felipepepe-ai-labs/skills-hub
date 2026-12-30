---
name: archscope
description: "Trigger: archscope, arquitectura por escenarios, architecture explorer, onboarding docs. Evidence-backed code+data architecture map in docs/archscope/."
license: Apache-2.0
metadata:
  author: "felipepepe"
  version: "1.6"
---

## Activation Contract

Load when asked to map, document or onboard onto a real codebase end-to-end,
especially when the database is part of the story (routines, scheduled jobs,
which flow writes which table). Needs source and/or a reachable database; never
activate on an empty repository. For a code-only map, use `codemap`.

## Hard Rules

1. No static evidence (`file` + `symbol`) → the element does not exist. It goes
   to `unresolved[]` with a reason. Never invent a node, edge, step or claim.
2. Read the reference for a phase in full before running it.
3. The model never parses. Code comes from codebase-memory-mcp (or Read/Grep),
   data from the engine catalog, access classification from `classify_sql.py`.
   Never degrade SQL classification to regex — emit `no-sql-parser` instead.
   Keep the write subtype the parser found in `ops`; omit the field when it is
   unknown, never write an empty array.
4. Every step must reference an existing Phase 1 edge, matched on
   `(from, to, call)`, and cite that edge's `evidence.file`. A `branch` step
   forks only from a node the flow already reached. If one step fails, discard
   the whole flow.
5. Generate artifacts from `assets/` and `scripts/`; never hand-write the HTML,
   the doc tree or the assembled graph, and never improvise a generator for them. `validate_architecture.py` and `generate_docs.py --check`
   must both exit 0 before reporting done.
6. Writes are confined to `docs/archscope/` (or `<path>/archscope` in a
   monorepo) and `generate_docs.py` enforces it: a destination whose directory
   is not named `archscope` is refused before anything is created. Never touch
   product code, and never aim at the repository's `docs/` root — the names
   archscope treats as its own (`README.md`, `glosario.md`…) exist in a real
   `docs/` too, and it would overwrite them without asking.
7. In Phase 4 prose, mark every inference in place ("Inferido de las aristas X
   e Y"), and verify risk candidates by reopening **only** the `evidence.file`
   entries the flow already cites.

## Decision Gates

| Condition | Action |
|---|---|
| No CBM index | Offer `index_repository`; else Read/Glob/Grep and note the weaker evidence |
| Relational engine | Use `assets/catalog/{engine}.sql`, then classify bodies with the parser |
| Document / key-value store | Collections only; writes from application code; `engine-exposes-no-logic` |
| No DB credentials | Phase 1B empty, declared `no-db-credentials`. Never guess a schema |
| `sqlglot` missing | Run via `uvx --with sqlglot python …`; if impossible, every access → `no-sql-parser` |
| Routine `CALL`/`EXEC` the parser cannot resolve | `classify_sql.py` emits `dynamic-dispatch`; keep it, never drop the invocation |
| Oracle PL/SQL | Expect low coverage: measured over 10 representative constructs, sqlglot recovered 2 of 16 tables. Blocks, cursors, `EXCEPTION`, `BULK COLLECT` and functions with `RETURN` fail to parse; triggers and `MERGE` parse but yield nothing. A low `pct_resolved` **is the finding** — report it, never explain it away as misconfiguration |
| Routine parses but yields no access | `opaque-routine-body`. Declare its accesses by hand or document the routine as a black box; never infer its contents |
| No job or webhook flow | Report the WARNING as a finding. Never fabricate one for coverage |
| Output dir holds files archscope did not write | `--force` only after confirming they are expendable; archscope's own artifacts never need it |
| Risk candidate unsettled by cited files | Write "no verificable desde la evidencia citada". Never widen the search |

## Execution Steps

1. Read the reference for the phase you are about to run.
2. Phases 1A/1B/1C per the extraction contract. Emit each phase's partial JSON
   before starting the next. Pass `--schema=<default>` to `classify_sql.py` so
   its `deps[].to` matches the table node ids, and `--verbose` when a run needs
   to be traced routine by routine (it logs to stderr, never to stdout).
3. Build 6–10 flows per the scenario contract, covering at least one scheduled
   job and one external webhook. Validate; discard failures.
4. Assemble the partials with `assemble_architecture.py`, then
   `validate_architecture.py <path> --fix-stats` and `freshness.py --stamp <path>`.
   **Never write your own generator for this step.** Assembling by hand or with
   an improvised script is where filling creeps in: a node without `files`, an
   edge without evidence, and a plausible default that makes the validator pass.
   The assembler refuses instead of completing. If it falls short for a case,
   that is a defect to report, not to route around.
5. Render `index.html` with `render_viewer.py`; it owns the `</` escaping that
   keeps a `</script>` in the data from blanking the page. Confirm it loads.
6. Run `generate_docs.py`. It coexists with `architecture.json` and
   `index.html` without `--force`, and deletes the pages of any flow or node a
   previous run had but this one does not. Fill every `[[FILL]]` marker per the
   documentation contract, then pass `generate_docs.py --check`.
7. Before trusting an existing map — yours or someone else's — run
   `freshness.py --check <path>`. It names the cited files that changed since
   the map was generated; exit 1 means regenerate before deciding anything.

## Output Contract

Under `docs/archscope/`, always regenerated together: `architecture.json`,
`index.html`, and the doc tree (`README.md`, `01-vision-general.md`,
`escenarios/`, `componentes/`, `datos/modelo.md`, `integraciones.md`,
`huecos.md`, `glosario.md`).

Report: node/edge/flow counts, the resolved-vs-dynamic data-access percentage,
`unresolved[]` grouped by reason, any flow discarded in validation with the
step that broke it, and that zero `[[FILL]]` markers remain.

## References

- `references/extraction-contract.md` — Phases 1A/1B/1C, model, enums.
- `references/scenario-contract.md` — Phase 2 flows, validation, stats.
- `references/viewer-spec.md` — Phase 3 rendering and how to check it.
- `references/documentation-contract.md` — Phase 4 tree, writing rules, risk boundary.
- `assets/` — `architecture.schema.json` (authoritative shape),
  `viewer.template.html`, `catalog/*.sql` per engine.
- `scripts/` — `classify_sql.py`, `assemble_architecture.py`,
  `validate_architecture.py`, `render_viewer.py`, `generate_docs.py`,
  `freshness.py`.
- `tests/run_tests.py` — regression suite; run it after touching any script.
