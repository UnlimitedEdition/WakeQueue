# Synthetic control-flow graph complexity

Partial development item 28. This standard-library Python 3.10+ evaluator
performs exact graph arithmetic on an explicitly supplied **fictional
normalized control-flow multigraph**. It does not discover source files,
parse a programming language, infer transitions, verify source coverage,
establish path feasibility or prove termination. It does not measure
cognitive complexity, runtime, maintainability or actual code quality.
No input-controlled code, subprocess, database, file discovery or network
access is initiated by the evaluator. Every result remains offline unverified and cannot open
a release gate.

```sh
python3 -B complexity_metrics.py < fixtures/synthetic.json
python3 -B complexity_metrics.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The invented fixture has ten expected functions (seven required, three
advisory). Five provided normalized graphs have complexity 1, 2, 2, 2 and 3.
Two provided graphs are noncomputable under this normalization contract:
one reachable branch cannot reach the exit, another has an incoming
transition to the entry. One blocked observation, one explicit not-run
and one missing observation remain distinct. The declared threshold 2 is
met by four functions; one advisory exceeds it. In particular, the
parallel-transition graph and loop graph both have complexity 2; the
other configurations are mathematical examples, not measurements.
`fixture_builder.py` emits the fictional manifest to stdout only.

## Version 1 input

The root object has exactly `schema_version: 1`,
`source_kind: "synthetic"`, `expected_functions`, `policy`, and
`observations`. The caller independently declares the expected functions
before providing observations; this tool cannot establish that any real
source inventory was complete or that the expectation preceded capture.

- Expected list: unique objects with `id` and boolean `required`. At least
  one function must be required. Position is its public ordinal. IDs are
  opaque lowercase ASCII characters (a–z, 0–9, period, underscore, hyphen),
  length 1–80, starting alphanumeric, no double dots or terminal dot.
- `policy` has exactly `max_cyclomatic` (integer 1–2000, or explicit null
  when no comparison threshold is declared). This is a user-supplied
  threshold, not an endorsed complexity limit.
- Each observation has exactly `function_id`, `capture` and `graph`.
  ID must be expected and unique. Capture is `provided` with a graph
  object, or `blocked` / `not_run` with null graph. Absence is a distinct
  missing observation. Invalid supplied graph structure rejects the whole
  declaration, not a partial successful-computation result.
- Graph: `entry`, `exit` (distinct IDs in `nodes`), `nodes` (unique opaque
  IDs), and ordered `edges` (objects of exactly `id`, `from`, `to`).
  Edge IDs are unique within that graph; endpoints must reference known
  nodes. IDs have the same canonical token constraints. Different IDs may
  declare parallel transitions, including identical ordered endpoints.
  They count as distinct edges; repeated edge IDs are invalid. An internal
  self-loop can be a legitimate declared transition. There is no inference
  from node/transition names, ordering, or source syntax.

Graph normalization and arithmetic operate on the declared directed
**multigraph**. The reported N and E are node and transition counts, not
source statement or executed path counts. Maximum out-degree and the
number of nodes with more than one outgoing transition count edge
multiplicity, not unique successor IDs. These are graph characteristics,
not source-level decision counts.

## Exact complexity and normalization contract

A provided graph yields a cyclomatic graph complexity only when the
following declared graph conditions all hold:

1. Entry has no incoming transitions.
2. Exit has no outgoing transitions.
3. Every node is graph-reachable from entry.
4. Every node has a directed graph path to the designated exit.

These conditions establish a connected, normalized single-entry,
single-exit graph for the declared arithmetic. They do **not** assert
that paths are semantically executable, mutually feasible or that a loop
terminates at runtime. Loops with an exit path are permitted. The exact
single-component McCabe graph value is:

```text
M = E - N + 2
branch_excess = sum(out_degree(v) - 1 for every non-exit vertex v)
M = 1 + branch_excess
```

The implementation independently checks the equivalent branch-excess
identity. The entry/exit normalization and exit reachability ensure that
every non-exit node has at least one outgoing transition. Thus M is
at least one. Counts use exact integers; no floating point or weights.
Parallel edges contribute with multiplicity even if their endpoints
match; a supplier might normalize these differently, so this does not
establish comparability with a particular language analyzer.

A structurally well-formed but non-normalized graph retains known
node/transition counts, reachability counts, incoming entry/outgoing exit
counts, maximum out-degree, multi-transition node count and fixed
normalization issue codes. M and branch_excess are explicitly null, and
threshold comparison is not evaluated. An unreachable node or a node
without a graph path to exit is a reason this arithmetic contract is
unmet, not a confirmed program defect or proof of a real nonterminating
function. Invalid identity/reference/shape declarations instead reject
the whole input.

For a computable graph, M less than or **equal to** the declared threshold
is `within_declared_threshold`; exceeding it is
`exceeds_declared_threshold`. Null policy gives `threshold_unknown`;
missing capture or noncomputable graph gives `not_evaluated`, never
a fabricated zero or threshold success. Arithmetic and threshold
comparison coverage are separately reported. An arithmetic-complete
scope can still exceed its declared threshold, or have no threshold.
All-function, required-function and advisory-function projections count
states and normalization reasons without merging or hiding required
gaps; an empty advisory scope reports none_declared, not positive
coverage. No aggregate product verdict or recommendation is synthesized.

## Bounded transport and redaction

Single UTF-8 JSON document on stdin only. Required known object/list/leaf
types and unique JSON object members. Reject floats, NaN/infinity,
integer tokens longer than ten digits (before conversion), bool integers,
extra members, invalid UTF-8, malformed IDs and references.
Limits: 2 MiB input, 24 structural value levels, 100,000 values,
256 expected functions and observations, 2–500 nodes and 0–2000
transitions per graph, 12,000 total graph nodes plus edges across
observations; 2 MiB output. The public byte entrypoint validates the
input before evaluation; lower-level typed structures expect validated
data. Oversized inputs or outputs return fixed invalid diagnostics;
no successful output is silently truncated.

Report contains only expected-function positions, required flags,
fixed classifications/reasons, integer graph metrics and threshold
counts, never private labels, node/edge IDs, topology, raw source text,
paths, arguments or parser diagnostics. Counts and structure can still
be sensitive; review before sharing. No path supplied by a document is
opened. Only the caller's declared synthetic graphs are compared.

Exit 0 means the declaration was processed; it does not imply all graphs
were computable or below the threshold. Exit 1 means invalid/unavailable
declaration; exit 2 unsupported arguments. The gate always stays
`indeterminate` and verification `offline_unverified_input`.
Full roadmap item 28 still needs independently verified source discovery,
language-specific normalized CFG extraction and provenance; code metrics
would need separate validated conventions and a trusted scope. This
evaluator provides none of those capabilities.
