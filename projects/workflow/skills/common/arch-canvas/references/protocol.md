# arch-canvas protocol

Conventions for writing `canvas.json`. The schema in `assets/canvas.schema.json`
is authoritative for field names, enums and required fields; the validator
`scripts/build_canvas.py` enforces them. See
`assets/example.demo-notes.json` for a complete example.

## 1. Column layout

`cols` is an ordered list of headings; `node.col` is the index. Default five
columns (adapt the titles to the project, keep the order):

| col | Content |
|---|---|
| 0 | Client: UI, CLI, scheduled triggers, webhooks entering the system |
| 1 | API / entry layer: routes, controllers, handlers, app bootstrap |
| 2 | Domain modules and services |
| 3 | Persistence: databases, files, caches, queues |
| 4 | External services and documentation |

Rules:

- `y` spacing between nodes in the same column is at least 84 (default node
  height `h` is 64; the validator rejects overlaps below `h + 8`).
- Order nodes top to bottom roughly by the order a main flow touches them, so
  edges rarely cross backwards.
- A column may be unused; do not invent nodes to fill it.
- `pathAliases` maps short prefixes to real paths (`"B/": "backend/src/"`).
  Evidence `file` values may start with an alias; `--repo` expands them.

## 2. Node granularity

One node per module, service, route group, store or external system. Never one
per function or class. Fields:

- `t` short title; `s` optional subtitle (route, port, engine).
- `d` what it does in 1-3 sentences, grounded in what the code shows.
- `kind`: `ui`, `api`, `mod`, `store`, `ext`.
- `evidence`: at least one `{file, line?, symbol?}`. `line` is a string such as
  `"87-341"` or `"129-143,147"`. Prefer the narrowest range that proves the
  claim. Globs with `*` are allowed in `file` for groups of files.
- `symbol` is optional. With `--repo`, the validator checks that the symbol text
  appears as a plain substring in the cited file (for a glob, in at least one
  matching file) and WARNS if not (fails under `--strict`). Binary files and
  files over 2 MB are skipped silently. Without `--repo` it is not checked.

## 3. Writing flows

- A flow is an ordered list of `steps`; each step is one edge `a -> b`.
- `l`: short label, at most 24 characters (what travels or what is called).
- `t`: the detail, with `file:line` cites in the text, and inferences marked
  ("Inferido de ..." / "Inferred from ...").
- Put `evidence` on every step. Empty evidence is a warning and fails
  `--strict`; if a step cannot be proven, split it out to `unresolved[]`.
- `trigger` (optional): what starts the flow: `user` (a person or client call),
  `job` (scheduler, cron, queue worker), `webhook` (inbound call from an
  external system), `other`. Unknown values are errors. When no flow is `job`
  or `webhook`, the validator prints a NOTE (exit code unchanged, not promoted
  by `--strict`) reminding you to check for scheduled jobs and inbound webhooks
  or list them in `unresolved[]`. Never required.
- `note`: the outcome of the flow in one or two sentences.
- `extra`: node ids to highlight that are not on any step. A flow with only
  `extra` and no steps is allowed (used for entity or storage overviews).
- Cover the main user path, every background or scheduled job, every inbound
  webhook, and the failure path of anything that can lose data.

## 4. Issues

`issues[]` entries: `id`, `t`, `d`, `nodes[]` (existing ids), `severity`,
`source`.

| Severity | Use for |
|---|---|
| high | Breaks behavior, hides failures, loses data, or opens a security hole |
| medium | Inconsistency between layers, duplicated logic, missing validation or tests on a risky path |
| low | Naming, stale docs or comments, dead options |

`source`: `code` (observed in code), `engram` (an Engram claim contradicted by
code), `docs` (docs disagree with code). State in `d` what was verified and
what was not executed ("No verificado en ejecucion" / "Not verified at runtime").

## 5. Engram observations

1. Search the project's decisions, bugfixes and discoveries; read full content.
2. Treat each claim as a hypothesis. Locate the code it refers to.
3. Confirmed: cite the code in node/step evidence. The observation itself is
   never evidence.
4. Contradicted or stale: add an issue with `source: "engram"`, referencing the
   nodes involved, quoting what memory said and what the code shows.
5. Cannot locate the code: `unresolved[]` with the reason.

## 6. Explore-agent output contract

When 4+ files must be understood, delegate ONE read-only Explore agent and ask
for exactly this compact JSON-ish report (every item with `file:line`):

```
{
  "nodes":  [{"id","kind","t","d","evidence":[{"file","line"}]}],
  "steps":  [{"flow","a","b","l","t","evidence":[{"file","line"}]}],
  "issues": [{"t","d","severity","nodes":[],"evidence":[{"file","line"}]}],
  "unresolved": [{"what","reason"}]
}
```

The agent must not write files, must not return anything without a citation,
and must separate observed facts from inferences. The parent merges and still
verifies a sample of cited lines before building.

## 7. Minimal valid skeleton

```json
{
  "meta": {
    "project": "demo", "repo": "demo", "commit": "abc1234",
    "generated": "2026-01-01", "lang": "en", "sources": ["code"],
    "pathAliases": {"S/": "src/"},
    "summary": "One paragraph: what the system is and its main shape."
  },
  "cols": [{"t": "Client"}, {"t": "API"}, {"t": "Modules"}, {"t": "Storage"}, {"t": "External"}],
  "nodes": [
    {"id": "ui", "col": 0, "y": 70, "kind": "ui", "t": "Web UI", "d": "Calls the API.",
     "evidence": [{"file": "S/ui.js", "line": "1-40"}]},
    {"id": "api", "col": 1, "y": 70, "kind": "api", "t": "REST API", "d": "Routes requests.",
     "evidence": [{"file": "S/app.js", "line": "10-60"}]}
  ],
  "flows": [
    {"id": "main", "name": "1 - Main", "note": "Outcome of the flow.", "extra": [],
     "steps": [{"a": "ui", "b": "api", "l": "GET /items", "t": "S/ui.js:12 calls the route.",
                "evidence": [{"file": "S/ui.js", "line": "12"}]}]}
  ],
  "issues": [],
  "unresolved": [{"what": "Runtime behavior of cron job", "reason": "Not executed"}]
}
```

## 8. Pre-delivery checklist

- [ ] Every node and every step has real `file:line` evidence that was read.
- [ ] No Engram claim is used as evidence; contradictions are issues.
- [ ] No secrets, tokens or `.env` values anywhere in the JSON.
- [ ] Unproven items are in `unresolved[]`, inferences are marked in the text.
- [ ] Node `y` spacing >= 84, labels `l` <= 24 characters.
- [ ] `build_canvas.py canvas.json --check --strict --repo <repo>` exits 0.
- [ ] HTML built with `--out`, outside the analyzed repo unless told otherwise.
- [ ] Report lists counts, unresolved, sources used, output path, validator result.
- [ ] One `mem_save` under `arch-canvas/<project>` done before the final answer.
