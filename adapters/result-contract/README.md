# Shared offline ordinal result contract (reference)

This is a standalone, standard-library Python 3.10+ preparatory reference for
one adapter's declared result envelope. It does **not** run an adapter, discover
plugins, interpret previous adapters' aggregate report shapes, convert a
synthetic control outcome into a real application outcome, or combine counts
from unrelated criteria. No filesystem scan, external tool, database, network,
clock, scheduling, queue operation or evidence authentication is performed.
Existing adapters continue to have their own formats; connecting any adapter
requires explicit criteria, identity mapping and separately reviewed producers.
The demonstration pack's expected-negative controls are deliberately not an
adapter format in this contract.

```sh
python3 -B result_contract.py < fixtures/mixed.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means a valid declaration was summarized, not a passing test or gate.
Exit 1 means rejected/unreadable input; exit 2 means unsupported arguments.
There is no CLI mode that exports private metadata. All public reports always
say `verification: "offline_unverified_input"` and `gate: "indeterminate"`.
No producer-controlled field can change either value.

## Envelope v1

Exactly four top-level fields: `schema_version` (integer 1), `plan`,
`plan_sha256`, and `results`. See [result-envelope.schema.json](result-envelope.schema.json)
for structural fields and the independently constructed
[synthetic example](fixtures/mixed.json) for all combinations. The schema does
not enforce the plan hash, positional ordinals, duplicate JSON keys, or all
semantic invariants; the reference parser is authoritative for this narrow
contract.

A plan contains:

- `adapter`: exact `id` and `version`. The fixed accepted ID vocabulary is
  listed in `ADAPTER_IDS`; version is the literal `ordinal-v1`. These are
  declared contract identity labels, **not a registration, an implementation
  version, a trust root, or proof that any existing adapter emits this
  envelope**. The fixed subset includes the 17 alpha7 evaluator labels,
  not a discovery of every present or future adapter. The schema-drift and
  browser-observations labels are allowed declarations, not implicit report
  mappers. An unsupported ID/version is rejected as indeterminate.
- `context`: explicit null if unavailable, otherwise exactly the native
  CheckRun context fields. `base_commit` is 40 or 64 lowercase hexadecimal
  characters; `criteria_sha256`, `input_sha256` and
  `environment_sha256` are each 64 lowercase hexadecimal characters. Never
  invent these identifiers to obtain a native projection. They are producer
  claims, not evidence that Git, inputs, or the environment were inspected.
- `expected`: a nonempty ordered array of records with `ordinal` and
  `required` (Boolean), containing exactly positions 1 through N in order.
  There must be a private stable mapping from those positions to the exact
  frozen criteria outside this report. An ordinal is not a global check ID.
  Identical counts or format versions do not establish identical criteria.

`plan_sha256` is the lowercase SHA-256 hex digest of canonical
`{"schema_version":1,"plan":<validated plan>}` encoded by Python
`json.dumps(..., sort_keys=True, separators=(",",":"), ensure_ascii=True)`
to ASCII bytes (equivalently UTF-8 for these bytes), **without a trailing
newline**. Object field ordering is canonicalized, expected-list ordering and
the supplied context are retained. Only bounded integers, booleans, null and
fixed ASCII strings enter the canonical plan. The digest binds the declaration
to its stated plan; it does not hash results, authenticate the producer, prove
capture completeness, or guarantee the private ordinal mapping is truthful.
A changed plan with equal case counts still requires a new digest. A producer
can fabricate both a plan and its digest, or change results without changing
that digest. Neither is prevented or independently detected by this format.

`results` may be empty. Each record has exactly `ordinal`, `execution`,
`criterion`, `evidence`, and `reason_code` (explicit null is allowed
where specified). Results are identified by the declared plan ordinal, not
list order. Every ordinal must be in 1..N with no repeats. The parser rejects
unknown records, out-of-range or Boolean ordinals, duplicate JSON members and
inconsistent combinations without evaluating a partial malformed envelope.

### Execution, criterion, and evidence

The result describes claims about one criterion, not a decision to run
anything. `evidence` contains exactly `origin` (measured/reported/demo) and
`declared_validity` (verified/unverified/missing/stale). These are **producer
declarations**; a local producer may describe its assertion as verified but
the reference always treats its effective validity as unverified. Missing and
stale remain missing and stale, not upgraded. Measured is likewise a claimed
origin, not independent verification. No evidence artifact is read.

| Declared execution | Declared criterion | Required reason / evidence |
| --- | --- | --- |
| completed | pass | null; present declared evidence (verified/unverified) |
| completed | fail | criterion_failed; present declared evidence |
| completed | not_applicable | not_applicable; present declared evidence |
| completed | indeterminate | stale_evidence iff declared stale; otherwise insufficient_evidence or invalid_evidence. invalid_evidence cannot simultaneously claim verified |
| blocked | indeterminate | tool_unavailable, environment_unavailable or input_unavailable |
| cancelled | indeterminate | cancelled |
| timeout | indeterminate | timeout |
| not_run | indeterminate | skipped; declared validity missing |

A measured interrupted attempt may have evidence about the attempt but
cannot assert a finished criterion. A completed missing/stale declaration
cannot assert pass, fail or applicability. Noncompleted execution and
criterion are distinct; an absent result is not fabricated as an explicit
skipped or failed attempt. A completed indeterminate declaration may still
have partial present evidence, but it establishes no resolved criterion.

### Public summary

The public summary contains only one-based case ordinals, flags, fixed status
and reason labels, and bounded counts. No raw adapter identity/version, plan
digest, context digest, input identifiers, paths, free text or parser messages
are emitted. Retain the exact private envelope to recover ordinal meanings;
counts and ordinals can still convey sensitive structure and should be reviewed
before sharing.

`declared_criterion_counts`, `execution_counts`, `declared_origin_counts`,
and `declared_validity_counts` include every submitted result. Effective
validity counts never include verified. The non-demo execution and criterion
counts exclude every declared demo origin. Positive and deliberately negative
synthetic outcomes remain visible under declared counts; **demo outcomes do
not resolve any real criterion or create a non-demo issue verdict**. A demo
reported failure with an actual-looking name cannot become a real failure.
The fixed registry does not authenticate origin; a false declaration remains
possible.

Only non-demo, completed pass/fail declarations resolve required items.
Required missing, not-run, not-applicable, blocked, cancelled, timeout,
indeterminate, and demo items remain unresolved. Optional missing results are
counted separately, as are submitted optional unresolved results. Explicit
optional skips and non-demo optional applicability decisions are exempt from
coverage, but optional failures remain visible and submitted optional
uncertainty is not hidden. A declaration with zero required items is never
complete. `complete_declaration` means only that required/optional declaration
coverage rule was satisfied, not evidence quality or complete system coverage.

`declared_verdict` has a narrow, deliberately different interpretation from
a native CheckRun:

1. `issues_declared`: at least one **non-demo declared** completed failure,
   even if another case is absent, blocked or indeterminate.
2. `blocked`: no such failure, but a non-demo blocked declaration.
3. `not_run`: no submitted results, or all explicitly not-run.
4. `no_issues_declared`: complete declaration and none of the above.
5. `indeterminate`: all other valid, incomplete declarations.

Even present unverified evidence can support these *declaration labels*; none
is a verified result or the native Rust `declared_verdict`. Unknown format,
malformed or inconsistent declarations return `invalid_input`,
`declared_verdict: "indeterminate"`, a fixed reason code, and no case rows or
coverage counts. The gate and verification labels are invariant.

## Explicit private CheckRun projection

The library function `private_check_run(data: bytes)` revalidates the entire
envelope, its declared plan digest and context. It refuses projection for null
context (`native_context_unavailable`). It returns an in-memory native
CheckRun v1 dictionary, without invocation or persistence, for a **private**
caller. By design the public CLI cannot call this function.

The projection generates native case IDs `case-0001` through `case-1000`
from the ordinal positions. Their meaning depends on the exact private
criterion mapping; comparison of unlike plans with equal ordinals is not
valid. The supplied adapter labels and exact context declarations are retained
only in this private object, and must be protected. The library does not
calculate, authenticate or verify these four context values. Native
`evidence.validity` is downgraded from producer-claimed verified to unverified;
reported missing/stale remain unchanged, and declared origin is retained.
Thus this projection cannot claim native current pass or fail. Rust CheckRun
import's stricter current-evidence summary is intentionally weaker than the
standalone declaration labels (e.g., a declared non-demo failure may import
as indeterminate or blocked); its independent gate must remain indeterminate.
No source of independent trust is implemented here. Do not pass this private
object as a public summary or call a release/promotion operation.

## Bounds and controls

Input is a single bounded UTF-8 JSON document on stdin: 1 MiB original bytes,
maximum depth 24, maximum 100,000 JSON values, maximum 1,000 expected and
1,000 submitted results, integers at most 20 digits prior to conversion.
Floats, nonfinite numbers, duplicate keys (including escaped-equivalent
keys), unknown fields and noncanonical digest syntax are rejected. The
public CLI also bounds serialized output to 1 MiB; the bounded fixed summary
shape makes the normal maximum substantially smaller. A private projection is
a bounded in-memory object with the same case caps. The reference does not
claim this is a general untrusted-code sandbox.

Tests exercise independently calculated plan hashing; changed plan with
same counts; valid and invalid execution/criterion/reason combinations;
missing, stale, cancelled, timeout, explicit skip, optional absence/NA and
required absence; demo failure mixed with non-demo block; claimed verified
downgrade and native projection; no-context refusal; unknown adapters; maximum
case and input limits; duplicate JSON keys; privacy canaries; and CLI exits.
The mixed fixture is fictional, including its context hashes and all claimed
origins/validities; it is not data from a real adapter or production
measurement.
