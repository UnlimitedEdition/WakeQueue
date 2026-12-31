# Synthetic ordered-workflow declaration composition

Partial roadmap item 24, offline preparation only. The reference correlates
an independently frozen sequence/prerequisite plan with caller-supplied
fictional step observations. A recorded step may contain one already-declared
v1 [common ordinal result envelope](README.md). The only runtime module
dependency is the explicitly named reviewed local `result_contract`
reference. There is no adapter discovery, generic report mapping, algorithm
that combines unrelated criteria, native CheckRun projection, task scheduling,
credentials, actual login/action, HTTP, database, live browser, collection or
execution. No end-to-end behavior, feasibility or product quality is verified.

Run after integration alongside the reviewed common reference:

```sh
python3 -B workflow_composition.py < fixtures/workflow-positive.json
python3 -B -m unittest discover -s tests -v
```

In the isolated development stage, set PYTHONPATH explicitly to the existing
reviewed common-contract directory. The module does not add dynamic module
search paths or execute any input. Exit 0 means valid synthetic declarations
compared (including discrepancies or incomplete evidence), exit 1 invalid/
unavailable/over-limit declaration, exit 2 unsupported arguments. Every report
retains `verification: "offline_unverified_input"`, `gate: "indeterminate"`,
`actual_workflow_execution: "not_performed"` and
`actual_e2e_coverage: "not_established"`.

## Version 1 independently frozen input

Every object has exactly the specified keys; unknown fields and duplicate
JSON members reject input. See [workflow-positive.json](fixtures/workflow-positive.json)
and the other examples.

- Top level: integer `schema_version: 1`, `workflow_plan`,
  `workflow_plan_sha256`, `observations` array.
- Plan: `source_kind: "synthetic"`, private opaque `run_id`, ordered
  nonempty `steps` array. Freeze this plan independently **before**
  observations, not generated from observed results. Its digest is
  SHA-256 of canonical ASCII JSON of
  `{"schema_version":1,"workflow_plan":<validated plan>}` with sorted
  object keys, unchanged arrays, comma/colon separators and no trailing
  newline. This binds the supplied declaration, not truthful collection
  or an authenticated run.
- Each step exactly: `ordinal` equal to its one-based array position,
  boolean `required`, `prerequisites` array of distinct strictly
  increasing prior step ordinals (no self/forward edges or cycles),
  `source_plan_sha256`, `expected_criteria_count` (1–1000),
  `required_criteria_count` (0 through expected). At least one step must
  be explicitly required. The common-plan digest and counts must be
  independently frozen in advance, including for steps without observations.
  Common-plan SHA binds the validated common plan, not results or evidence.
  Repeating a plan hash on different steps is allowed and not proof of
  separate actual execution or shared authentic evidence.
- Observation: `step`, `run_id` (null when unknown),
  `workflow_plan_sha256` (null when unknown), `capture` (`recorded`,
  `blocked`, `not_run`), `start_sequence`, `end_sequence`
  (each null or integer 1–1,000,000), `source_envelope` (null or full
  v1 common result envelope). Unknown/duplicate step ordinals reject input.
  Absent observation is missing. Blocked/not-run requires both sequence
  fields and source_envelope null. Recorded may have an unknown sequence,
  absent source or insufficient source declaration.
- Each supplied common envelope must pass the existing reference parser,
  including its own full plan digest and result semantic rules. It is
  canonicalized and parsed as a bounded nested input; the outer decoder
  has already rejected duplicates and non-integer numeric syntax.
  **All submitted source evidence origins must be demo** with validity
  unverified/missing/stale as accepted by that common contract; non-demo
  or verified claims reject this synthetic wrapper. A valid source envelope
  is not considered correlated merely because its own hash is valid.

Every step observation requires the exact plan run alias and full workflow
digest. A recorded observation additionally requires the source envelope,
its independently validated/recomputed common-plan digest and expected/
required criterion counts to match the frozen step. Unknown/mismatch in
any association suppresses **both chronology and criterion attribution**
for that step. Even a known fictional failure in the wrong scope is not
attributed to this workflow. Source shape/semantics and overall input
limits are checked before correlation; malformed supplied data still rejects
input. Neither matched IDs/digests nor common context proves authenticity.

## Declared chronology

Sequence values are producer-assigned logical order labels within one run,
not timestamps, durations, latency, physical action records or actual
dependency success. Only fully correlated recorded observations participate.
Non-null sequence labels of those observations must be globally distinct
(including start and end); any duplicate is a fixed structural rejection,
not a fabricated temporal verdict. Labels on uncorrelated observations
cannot collide with or invalidate the correlated comparison scope.

A step's sequence is ordered exactly when start < end; reversed endpoints
are a known fictional declaration discrepancy. Equality is refused by
the unique-label rule. Unknown/unavailable sequence gives unknown. A
prerequisite edge is ordered when the predecessor and current step both
have known ordered internal sequence and predecessor.end < current.start.
A reversed edge under these conditions is a known fictional discrepancy.
An absent, blocked, not-run, uncorrelated, internally reversed or otherwise
unknown predecessor/current interval gives unknown edge order; no temporal
failure is inferred from missing evidence. Earlier ordinal defines the
planned edge, not observed timing. These comparisons do **not** require
or infer successful prerequisite execution, which is outside the chronology
claim. Non-edge steps are not required to occur in ordinal order.

## Fictional source declarations, not actual criteria

Each correlated step returns the unchanged redacted common public
summary. In that reference, demo outcomes remain demo outcomes and
cannot resolve real criteria or the independently indeterminate gate.
The wrapper never generates a new common envelope, projects into
CheckRun, or sums unrelated source criterion counts into a verified
workflow result.

Separately, within each step only, the wrapper counts known *fictional*
completed pass/fail declarations, missing required/optional declarations,
explicit optional not-run, and unresolved submitted declarations.
Common validation ensures completed pass/fail has present declared
evidence. A required declaration that is absent, skipped, not-applicable,
blocked, cancelled, timeout, stale, indeterminate or otherwise not a
completed fictional pass/fail remains unresolved. Optional absence or
explicit optional not-run is separately counted and exempt; submitted
optional not-applicable or other uncertainty remains unresolved (synthetic
demo applicability is not promoted), and optional fictional failures
remain visible. A source plan with no required criteria independently
introduces uncertainty. These are fictional declarations, not claimed
resolution of real criteria.

Step status is `fictional_discrepancy_declared` if any known fictional
source failure, reversed internal sequence or reversed prerequisite edge
is present; `incomplete_declaration` if unknown/unavailable evidence
without such discrepancy; otherwise `no_fictional_discrepancy_listed`.
A known discrepancy can coexist with uncertainty (retained separately).
Across steps, the all-step and required-scope projections report matching
step/edge counters, not pooled criterion verdicts. Required workflow scope
includes every explicitly required step and all its prerequisite ancestors,
even if declared advisory; original required flags and effective scope flags
are separate. Optional-only discrepancies remain visible in all-step
summary. Unknown prerequisites or observations remain incomplete in the
applicable scope. Coverage is partial/unknown whenever any included
step is uncertain; complete synthetic declaration can include known
fictional discrepancies. No projection establishes a real end-to-end pass.

## Bounds and privacy

4 MiB original UTF-8 wrapper; 32 value levels and 200,000 values; maximum
64 expected steps/observations, 512 prerequisite edges, 1000 total
predeclared source criteria and 1000 total supplied common expected criteria
(including wrong-correlation sources). Each normalized embedded common
envelope must fit the existing common 1 MiB cap and its own deeper bounds.
Sequence values are bounded integers. Identifiers are 1–80 safe ASCII
characters excluding '..' and trailing dot, digests lowercase 64 hex;
reject bool integers, malformed/floating/nonfinite numbers and 20+ digit
overflow literals (at most 20 digits allowed before conversion). Output
cap 2 MiB. Input read failures and invalid arguments give fixed diagnostics.
No path supplied in data is dereferenced.

The public result contains only step/criterion/edge ordinal references,
fixed classifications, counts, flags and the reviewed common redacted
summary; it reproduces no run alias, source plan/context hashes,
raw sequence values, paths, adapter identity, input text or caller
diagnostics. Counts and structure may still convey sensitive information.
Keep the original manifest privately to correlate ordinals.

Positive fixture: four correlated steps, one advisory prerequisite ancestor,
sequential order and completed fictional comparisons, optional missing
declaration allowed. Negative: linked fictional failure, reversed prerequisite
edge and independent reversed optional step, plus an unresolved submitted
optional source criterion. Incomplete: missing prerequisite, blocked/not-run,
wrong run, wrong source plan, all-optional source and unknown sequence.
Full roadmap item 24 requires independently recorded real workflows,
actual role/state/step outcome and ordering evidence, authorized isolated
capture/execution, review of causal prerequisites and business effects,
and a verified execution boundary. None is provided by this tool.
