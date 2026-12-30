---
name: context-lean
description: >
  Keeps large tool output and long waits out of the model context by processing
  data in code first. Use BEFORE reading or printing bulk data, and BEFORE
  polling. Trigger: reading or analyzing logs, journalctl/docker logs, CSV/TSV,
  large JSON, SQL result sets, grep/find/ls over big trees, API responses with
  many items, or any output expected over ~100 lines; also when waiting for a
  build, CI run, deploy, container/service start, webhook, or file to appear.
  Spanish: logs largos, volcado grande, esperar el build, esperar el deploy,
  no meter datos crudos en el contexto.
---

# context-lean

Two rules. Apply them only when they pay off; for small outputs a direct call is cheaper.

## 1. Filter before context

Never print raw bulk data into the conversation.

- Expected output over ~100 lines or ~5 KB: write a short script (Python, `jq`, `awk`, `rg`) that filters, groups, or counts, and print only the result.
- Save raw output to a file in the scratchpad directory and read only the slice needed.
- Return the answer plus how it was derived (command, filter, row count), not the data.
- Report totals alongside the sample (for example "5 of 10,432 rows matched"), so the filter is verifiable.
- If the filter might hide what matters, print a small unfiltered sample (head) as a sanity check.

## 2. Wait in code, not in turns

Never poll by spending one model turn per check.

- Use a single command with a loop and a timeout, for example:
  `timeout 600 bash -c 'until <check>; do sleep 5; done'`
- Print only the final state (success, failure, or timeout) plus the last relevant lines.
- Always set a timeout; never write an unbounded loop.
- Prefer the harness primitives when available (background command with completion notification, Monitor) over manual loops.

## Not covered on purpose

- PII masking: needs a deterministic layer outside the model; a prompt rule is not a control.
- Tool-as-file wrappers (`./servers`): requires real infrastructure, treat as a separate project.
- Token-saving figures: do not promise specific percentages.
