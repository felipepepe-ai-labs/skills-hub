---
name: arch-canvas
description: "Trigger: architecture canvas, visual architecture map, how does it really work, trace the flows, interactive architecture diagram, lienzo de arquitectura, mapa visual de la arquitectura, como funciona realmente, trazar flujos. Evidence-backed interactive architecture canvas (single HTML, zoom/pan, numbered flows, inconsistencies layer) built from source code + codebase-memory + Engram."
license: Apache-2.0
metadata:
  author: "Felipe Perez"
  version: "1.0"
---

## Activation Contract

Load when asked for a visual, explorable map of how a real codebase works:
components, numbered flows, storage, external services and the inconsistencies
found along the way. Needs real source; never activate on an empty repository.
This skill is independent from `archscope`. For a markdown doc tree with a
database catalog use `archscope` instead. If `docs/archscope/` already exists it
may be read as an extra source, never required.

## Hard Rules

1. No `file:line` evidence → the element does not exist. It goes to
   `unresolved[]` with a reason. Never invent a node, step or claim.
2. Engram is context and hypothesis, NEVER evidence. Verify every Engram claim
   against code: confirmed → cite the code; contradicted → create an issue with
   `source: "engram"`.
3. codebase-memory (CBM) results are leads. Cite the real `file:line` obtained
   from `get_code_snippet` or a direct Read.
4. The model never hand-writes the HTML. It writes only `canvas.json`, then
   `scripts/build_canvas.py` produces the page. `--check --strict --repo <repo>`
   must exit 0 before reporting done.
5. Never write inside the analyzed repo unless the user says so. Default output:
   `<cwd>/arch-canvas-<project>.html` plus the JSON next to it.
6. If CBM is connected and the analyzed repo is not indexed, index it with
   `index_repository` (no confirmation needed; the user authorized this).
   Index only the analyzed repo path, never any other path. Never re-index an
   already indexed project (a stale index only gets a warning).
7. Never put secrets (.env values, keys, tokens, credentials) in the JSON.
   Secure by default: cite files and symbols, never values.
8. Mark inferences in the text ("Inferido de ..." / "Inferred from ..."), and
   record whatever was not executed or observed as `unresolved[]`.

## Inputs (Phase 0)

- Repo path, flows to trace, output path, language (`es` or `en`).
- Language defaults to the user's language. Assume defaults for anything else
  and state them in one line.
- If the user gives no flows, identify entry points, triggers and background
  jobs from code, show the chosen flows and wait for confirmation (one question
  only, then stop).

## Decision Gates

| Condition | Action |
|---|---|
| CBM not connected / timeouts | Say so, continue with Read/Grep, note the weaker evidence in `meta.sources` |
| CBM project not indexed | Run `index_repository` on the repo path, poll `index_status` until ready, then use the graph. Say in the report that this run created the index |
| Indexing fails, times out or the project never becomes ready | Say so, continue with Read/Grep, note the weaker evidence in `meta.sources` (no `cbm`) |
| CBM index behind HEAD | Warn with the commit gap, do not re-index; verify cited lines by Read |
| Engram unavailable | Skip it and say so; `meta.sources` omits `engram` |
| Engram project ambiguous (`ambiguous_project`) | Ask the user to pick one of `available_projects`; never guess |
| 4+ files needed to understand a part | Delegate ONE read-only Explore agent with the output contract from `references/protocol.md` |
| No flows identifiable | Report it; never invent flows to fill the canvas |
| Output dir inside the analyzed repo | Ask or refuse |
| Validation fails | Fix the data; never loosen the validator |

## Execution Steps

0. **Inputs.** Resolve repo, flows, output and language as above.
1. **CBM.** `list_projects`; if the repo is missing, run `index_repository`
   with `async: true` and default `persistence: false` (never write
   `.codebase-memory/` into the analyzed repo), then poll `index_repository`
   with `status: true` (same `repo_path`) until `succeeded`, `failed` or
   `cancelled`. Then `index_status` / `check_index_coverage`, then
   `get_architecture`, `search_graph`, `trace_path`, `get_code_snippet`. Tools
   are `mcp__codebase-memory-mcp__*` or the gateway `cbm_*` equivalents,
   whichever is connected.
2. **Engram.** `mem_current_project`, `mem_search` for the project's decisions,
   bugfixes and discoveries, `mem_get_observation` for full content. Also search
   topic `arch-canvas/<project>` for a previous run and diff against it.
3. **Mapping.** Trace each flow step by step with `file:line`; list entities and
   their relations, external services, storage locations and inconsistencies.
   Read `references/protocol.md` for layout and writing conventions first.
4. **Write and build.** Write `canvas.json`, then:
   `python3 <skill>/scripts/build_canvas.py canvas.json --check --strict --repo <repo>`
   Fix every error and warning (unfound `symbol` is a warning; a NOTE about
   missing `job`/`webhook` flow triggers is advisory: set `flows[].trigger` or
   list the gap in `unresolved[]`), then rerun with `--out <file>.html` (drop
   `--check`). Report.
5. **Memory.** One `mem_save` with `topic_key` `arch-canvas/<project>`: output
   path, commit, counts, top issues, structured What / Why / Where / Learned.
   Save before composing the final answer; a memory failure never replaces it.

## Output Contract

Report: node / edge / flow / issue counts; `unresolved[]` grouped by reason;
validator warnings; the sources actually used (`code`, `cbm`, `engram`); the
HTML path and how to open it (`file://` or open directly; serving over http is
an option only with user approval because it opens a network port); and that
the validator passed (`--check --strict --repo`).

## References

- `references/protocol.md`: layout, flow writing, issue taxonomy, Engram
  verification, Explore contract, skeleton, delivery checklist
- `assets/canvas.schema.json`: authoritative data shape
- `assets/canvas.template.html`: fixed renderer (never edited per run)
- `assets/example.demo-notes.json`: invented example to imitate
- `scripts/build_canvas.py`: validator and HTML builder (stdlib only)
