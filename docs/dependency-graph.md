# Dependency graph (offline preparation)

This is a partial implementation of development item 102. It analyzes one
explicit dependency declaration; it never executes, schedules, completes or
modifies tasks, runs adapters, or changes the existing WakeQueue v1 queue.

## Version 1 input

```json
{
  "schema_version": 1,
  "nodes": [
    {"id": "setup", "state": "completed", "depends_on": []},
    {"id": "check", "state": "pending", "depends_on": ["setup"]},
    {"id": "review", "state": "pending", "depends_on": ["check"]}
  ]
}
```

See the [manifest schema](../schemas/dependency-manifest.schema.json). The
strict importer additionally rejects duplicate object keys, duplicate node IDs,
and duplicate dependency IDs within a node; array encodings of objects or enum
objects are not accepted. Limits: 1 MiB original JSON, 1–1,000 nodes, at most
100 dependencies per node and 10,000 declared dependency references overall.
Identifiers are lowercase ASCII alphanumeric tokens with `.`/`_`/`-` after the
first character, at most 80 bytes, with no `..` or trailing dot. IDs are not paths.
Structural malformation rejects the whole document. An absent referenced node,
a self-edge, or a cycle is an accepted **finding**, not a reason to silently
ignore that edge. The `edge_count` includes every declared reference, including
missing references and self-edges. Unknown references are counted per node and
in total without echoing their identifiers.

## Deterministic report

Every `ordinal` starts at 1 and corresponds to node order in the original
private manifest. The user can map an ordinal locally to that manifest. The
mapping is not stable if the manifest is reordered; no identifiers or raw
values are returned. Known prerequisite ordinal lists are sorted. Counts and
ordinals can still expose aspects of organizational structure, so aggregated
reports should be reviewed before sharing.

`cycles` contains strongly connected components that really have cycles (a
single node only counts if it has a self-edge). For each `members` list, `path`
is one deterministic actual closed walk, following node-to-prerequisite edges;
it is not an exhaustive list of all simple cycles. `self_edge` is also reported
per node. Structural faults propagate to dependents: neither a node with a
missing/cyclic path nor its dependents appear in `topological_order`. Unrelated
resolvable components are retained. The order is prerequisites first, selecting
the smallest available input ordinal at each step, independently of dependency
array order. `topology_complete` refers to structure, not task execution.
Topological order may therefore include blocked, waiting or inconsistent
nodes. **It is not an execution order.**

Each node reports its declared state and separate effective status:

| Status | Meaning under this declaration |
|---|---|
| `cyclic` | Node belongs to a cyclic component, including a self-edge. |
| `missing_dependency` | At least one referenced ID does not exist (unless cyclic, whose primary status takes precedence). |
| `invalid_dependency` | A structurally invalid or inconsistent prerequisite prevents a sound proposal. |
| `completed` | Declared completed and all prerequisites effectively complete. |
| `inconsistent` | Declared completed despite an unmet prerequisite in the structurally resolvable graph. |
| `blocked` | Declared blocked, with no invalid prerequisite. |
| `blocked_by_dependency` | Pending node blocked transitively by a blocked prerequisite. |
| `waiting` | Pending node with unmet but not invalid/blocked prerequisite. |
| `ready` | Pending node with every prerequisite effectively complete. |

`inconsistent_completion` independently flags every declared completed node
that is not effectively completed, including those with structural faults.
This prevents an impossible completion claim from unblocking another task.
`analysis` is `issues_detected` for a missing edge, cycle or inconsistent
completion and its effects; otherwise `valid_declaration`. A pending or blocked
task alone does not make the graph structurally invalid.

`ready_ordinals` contains only pending nodes whose prerequisites are effectively
completed, in the stable topological order. In the example, setup is effectively
completed, check is proposed, and review is waiting. Check is not implicitly
completed when proposed. Every result is derived from an imported declaration:
`verification` is `unverified_import` and `gate` is `indeterminate`. Even an
apparently completed graph does not establish actual task completion, authorize
any command or permit release. No external scheduler or runner is supplied.

## Local CLI

```sh
wakequeue dependency-graph --input examples/dependency-manifest.json
```

Exit 0 means an imported declaration was analyzed, even if graph issues exist;
it never means a task was executed or completed. Invalid input exits 1 with a
fixed sanitized message. Select a local regular file; the same bounded reader
and filesystem caveats as [check evidence](check-evidence.md) apply.
