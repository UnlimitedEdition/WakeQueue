# Affected-history retry advisory

Partial development item 37: compose the existing v1 review policy with the
declared evidence-freshness and dependency-graph evaluators. The advisory
answers a narrow additional question: *has a declared dependency of the
latest relevant candidate attempt changed, and should the owner reassess that
attempt?* It does not discover changed files, create a new base policy, alter
review dates, execute, schedule, queue work, send notifications or establish
a durable wake-once ledger.

Public Rust APIs:

- `parse_retry_bindings(&[u8]) -> Result<RetryBindings>`
- `evaluate_retry_recommendations(queue_bytes, freshness_bytes,
  dependency_bytes, &RetryBindings) -> Result<RetrySummary>`

The evaluator is pure and uses the supplied evaluation date, not the system
clock. No file or network access occurs here.

## Explicit snapshots and bindings

Four separate JSON documents are supplied:

1. An exact immutable-in-this-evaluation v1 queue snapshot.
2. The v1 [freshness declaration](evidence-freshness.md) containing current
   artifact digests and frozen dependency references.
3. The v1 [dependency graph](dependency-graph.md) declaration.
4. The [retry binding manifest](../schemas/retry-bindings.schema.json).

The binding manifest supplies `schema_version: 1`, an
`evaluation_date` (the v1 YYYY-MM-DD format, 1970–9999), the exact
`candidate_model` identifier, SHA-256 digests `queue_sha256`,
`freshness_sha256`, `dependency_sha256` of the **original bytes** of the
three snapshots, and `bindings`.

Each binding has a one-based `task_ordinal` (position in queue.tasks),
`attempt_ordinal` (position in that task's original attempts array),
`node_ordinal` (position in graph.nodes), and a nonempty list of
`evidence_ordinals` (positions in freshness.evidence). A task, graph node
and freshness record may each be bound at most once in the entire manifest;
a shared artifact may occur in separate frozen evidence records. Every
bound ordinal must exist, and the graph node ID must exactly equal the
corresponding v1 task ID. The graph has a narrower canonical lowercase ID
contract than the v1 queue; tasks outside that overlap cannot be bound by
this slice. No ID normalization, alias inference or cross-queue mapping is
attempted.

Any changed snapshot bytes, including different JSON formatting, fail the
binding digest comparison. The caller must deliberately rebuild associations
for a new snapshot. These digests prevent accidental ordinal drift; they are
not signatures or proofs of a truthful capture, real dependency relation,
or evidence provenance. The producer is responsible for the actual
relationship between attempt and frozen evidence. Reusing the same
position in a different snapshot is not a durable attempt identity.

The existing v1 queue model/validation and optional field defaults are
preserved. This import additionally enforces object encodings, primitive
leaf kinds, strict known fields and duplicate JSON member rejection on the
original bytes. The existing strict freshness and dependency parsers also
receive their original bytes. Binding errors, invalid snapshots and incorrect
identity/range relationships reject the evaluation with fixed diagnostics,
never parse the erroneous input as a successful result.

Bounds: binding, graph and freshness documents each at most 1 MiB; queue
snapshot at most 2 MiB, 1,000 tasks, 10,000 total attempts (the v1 per-task
1,000 limit still applies); up to 1,000 bindings, at most 100 linked evidence
records per binding, at most 10,000 declared binding references in total
(and the stricter global uniqueness and 1,000-record freshness limits).
The binding schema expresses structural bounds; original byte limits,
UTF-8 model-byte/control/whitespace rules, date validity, strict integer
syntax, duplicate members, global ordinal uniqueness, digest and reference
checks are enforced in Rust. An empty binding list is valid, but establishes
no change or unchanged association.

## Advisory rules

Every input queue task is visible in the report, even if unbound or
illustrative. Each receives the actual existing `decision::decide` status.
In particular, high/critical risk, deadline, current passing attempt of
**any** model, and known budget overrun are assessed by the existing policy;
none is overruled by a linked mismatch. The rationale text itself is not
copied.

The linked attempt must be the latest relevant attempt with exactly the
selected model identifier and a UTC calendar day no later than the supplied
date. Select the latest timestamp; last original occurrence wins a tie,
matching the v1 policy's stable sort and reverse selection. A binding to an
older, future, or different-model attempt gives no linked change advice.
The base decision remains visible independently.

For a valid latest-attempt binding, compute freshness using the existing
evaluator. A change exists only if a bound reference has an actual
`mismatch` between two known declared digests. Missing artifacts, missing
digests, an empty scope, and unknown completeness are not themselves a
change. At least one known mismatch remains visible even if other references
are unknown. A no-declared-change result requires that every linked record
have a nonempty declared scope, fully known matching references. An unrelated
record or artifact never changes the result.

The recommendations deliberately differ from policy status:

| Recommendation | Meaning |
| --- | --- |
| `no_new_advice` | No relevant candidate without a binding, a fully matching declared linked scope, or an explicitly demo task. Base decision remains visible. |
| `review_binding` | Missing/superseded association or uncertain linked evidence without a known mismatch. Check the declarations; no linked retry advice. |
| `human_reassessment` | A linked declared mismatch exists, but at least one safeguard for a retry review is not met. Base waiting, due, blocked, or review stays as it was. |
| `review_bounded_retry` | A linked mismatch, all linked evidence scopes declared with no unresolved references, graph node actually classified `ready` by the declared graph evaluator, base status already `retry`, review date reached, and prior tokens/cost both reported. A person may review the prospect of a bounded retry; no automatic eligibility change or permission to execute. |

A known prior cost/token count is not a future budget reservation or
authorization. This advisory does not replace the budget simulator or estimate
the new attempt's cost. Dependency graph readiness is based on the supplied
declaration, not actual completion. Demo tasks are explicitly excluded from
change-triggered advice (their base status still appears).

One row per task and deterministic ordinal order deduplicate advice **within
this evaluation**. Multiple linked changes never create multiple actionable
items for the same task. Reevaluation of identical input produces the same
report; no persistent delivery, notification deduplication, wake ledger or
retry scheduling guarantee exists. No base task or historical attempt is
modified, even when apparently stale.

## Output and limitations

Reports contain only input-local ordinals, fixed base status, classified
change/recommendation, declared graph status, linked freshness classifications
and counts. No task/model/attempt identifiers, raw rationale, dates, digests,
requirements, evidence locations, filenames or arbitrary text are emitted.
Counts and mapping patterns may still be sensitive. Binding diagnostics are
fixed codes/messages without untrusted parser text.

Every report is `unverified_import` with gate `indeterminate`.
Neither a matching hash, classified change, ready graph, prior pass, nor review
recommendation provides independent verification. The actual operational
workflow remains out of scope: verified artifact provenance, durable identity
and change-event deduplication, owners/authorization, scheduler/executor,
budgets enforced across processes, fresh acceptance checks and release review
would need separate contracts and verification.

Synthetic unit tests cover the existing decision precedence (including passes
from other models), UTC-day filtering and ties, all graph gating outcomes,
known/unknown/mixed dependency evidence, absent/superseded association,
unbound/demo tasks, duplicate ordinals, wrong snapshot byte hashes, exact
identity, original JSON parsing, limits and redacted results. No actual
retry, local command or service call is performed.

The four `examples/retry-*.json` documents form one entirely invented
fixture. Its ordinary-task branch uses `demo:false` solely to exercise the
advisory rather than the demo-exclusion branch. It is not a real queue or
actual model run. Its one task has a base `retry`, one declared mismatch,
and `review_bounded_retry` as a review proposal. Format the files only
before computing hashes; any byte change invalidates the saved binding.
