# Declared technical-debt triage (offline preparation)

Partial development item 36. This is a deterministic review-order proposal
from explicit declarations, not a portfolio optimizer or a replacement for
WakeQueue v1 decision policy. No estimated impact, expected savings, effort
score, model ranking or inferred business value is created. No task is
executed, scheduled, deferred, marked complete or changed automatically.

## Version 1 declaration

```json
{
  "schema_version": 1,
  "evaluation_date": "2026-12-31",
  "tasks": [
    {"id": "review-database", "risk": "high", "status": "open", "urgency": "routine", "deadline": null, "impact": null, "blocking_dependencies": []},
    {"id": "documentation", "risk": "low", "status": "open", "urgency": "soon", "deadline": "2027-01-10", "impact": "medium", "blocking_dependencies": ["review-database"]}
  ]
}
```

See the [manifest schema](../schemas/debt-triage.schema.json). The evaluation
date must be supplied explicitly; there is no wall-clock sampling. Dates are
real Gregorian dates `YYYY-MM-DD` in years 0001–9999. A deadline of null is
not declared; an impact of null is unknown, never a low or zero estimate.
Risk (`low`, `medium`, `high`, `critical`), urgency (`routine`, `soon`,
`urgent`) and any impact (`low`, `medium`, `high`) are supplied categories,
not measurements or calculated scores. Status is `open`, `blocked` or
`completed`, as declared by the producer.

Blocking dependencies are the **declared current blockers**, not the full
dependency graph. An explicit `blocked` status or any declared blocker makes
the row effectively blocked. The analyzer never clears a blocker even when
the referenced task declares itself completed. References to a missing task,
to the task itself, or to a declared completed task are highlighted for human
review; a completed task with blockers is inconsistent. Transitive discovery,
cycle detection and actual task completion verification are outside this
helper's scope. Use the separate dependency-graph analysis for structural graph
questions. A blocked task never becomes executable through ranking.

Input limits: 1 MiB original JSON; 1–1,000 tasks; at most 100 blocker references
per task and 10,000 overall. Task and blocker IDs are opaque canonical lowercase
ASCII tokens up to 80 bytes, beginning with an alphanumeric character, with
`.`/`_`/`-` allowed thereafter but no `..` or trailing dot. Duplicate object
keys, duplicate task IDs, duplicate blocker references within a task, unknown
fields, malformed dates, and alternate positional/tagged enum JSON forms are
rejected. Missing blocker references are explicit findings rather than silently
removed from the declaration.

## Human-review lanes

1. `human_review_required`: active high/critical risk, urgent, due today or
   overdue, or an inconsistent blocker declaration. This takes priority even
   for explicitly blocked tasks. A completed declaration with blockers also
   requires human review, rather than being treated as resolved.
2. `routine_review`: other active unblocked tasks.
3. `blocked_review`: other effectively blocked active tasks. This is a separate
   review lane, not a direction to defer indefinitely.
4. `completed_excluded`: consistent completed declarations are shown for
   context but excluded from `ranked_ordinals`. Their actual completion is not
   established by this tool.

Within each of the three review lanes, sort lexicographically by descending
risk, descending urgency, earliest declared deadline (no declared deadline
last), descending declared impact (unknown last only among otherwise tied
priority), and finally original input ordinal. Thus equal declared priorities
always preserve input order. No values are multiplied or added. The impact
ordering distinguishes unassessed impact from low impact and makes no numeric
claim; the unknown flag remains visible for human assessment. Deadline status
is `overdue`, `due_today`, `upcoming` or `not_declared`; exact dates remain
private. All applicable reasons remain visible even when one reason already
places a task in the highest lane.

## Report boundaries

Output contains fixed review lanes, categories and reason codes, aggregate
counts, ordinal blocker references, unknown/completed blocker counts and the
ranked ordinal proposals. A one-based ordinal refers to the task's position
in the exact private input order; reordering invalidates that mapping. The
`tasks` rows stay in manifest order and the `ranked_ordinals` array is the
review ordering. Raw IDs, exact dates, parser diagnostics, paths or input text
never enter the report. Aggregates may still describe project structure.

All output remains `verification: "unverified_import"`,
`gate: "indeterminate"`. The caller must review the declarations and decide
what to do; ranking alone never authorizes execution, delay, scheduling or
release. Input records are unchanged. There is no network operation or live
project analysis.

## Local CLI

```sh
wakequeue debt-triage --input examples/debt-triage.json
```

Exit 0 means a declaration was ranked for review, not that it is safe to
defer or execute. No queue updates or external commands occur. Invalid input
returns exit 1 with a fixed diagnostic. Select an explicit local regular
file; the bounded reader and filesystem limitations are the same as
[check evidence](check-evidence.md).
