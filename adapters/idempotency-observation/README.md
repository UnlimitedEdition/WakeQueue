# Synthetic scoped idempotency replay declaration

Partial WakeQueue roadmap **#13**: compare a frozen fictional operation plan,
several correlated supplied response declarations, and an independent supplied
list of claimed creation-origin effect records. This is a reference comparison
of declarations, not a replay tester, live endpoint client, attack probe,
transaction executor, payment tool, database collector or automatic retry
mechanism. It does not request an endpoint, execute SQL, inspect a real
event stream, measure concurrency, change state, or calculate/verify a
payload/result digest from actual application data. Only the explicit
synthetic source declaration is supported; labels/identity are unauthenticated.

```sh
python3 -B idempotency_check.py < fixtures/hand-declared.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means a declaration was evaluated, including mismatches or uncertainty.
Exit 1 means malformed/unavailable/over-limit input or output failure.
Exit 2 means unsupported arguments. All reports retain
`verification: "offline_unverified_input"` and `gate: "indeterminate"`.
No declared effect ID proves the creation of an actual effect; no
declaration is a verified idempotency test or release authorization.

## Frozen manifest v1

Top level exactly `schema_version: 1`, `plan`, `plan_sha256`,
`responses` and `effect_captures`. The independently specified plan
has `source: "synthetic"` and nonempty ordered `cases`.
Each case has:

- `ordinal`: exactly its one-based plan position;
- `scope_id`, `replay_key`: opaque bounded aliases. The combination is
  unique within the manifest; the same key in another scope is independent.
  This is purely caller-defined grouping, not identity/access verification.
- `primary_payload_sha256`: producer-declared canonical payload
  fingerprint, lowercase 64-hex. No payload values are required or accepted.
- `expected_primary_effect_count`: independent expected count 0 or 1 of
  *newly attributed primary effects from the listed attempts*, not
  inferred from a response's success/failure. A missing/failed response
  can coexist with a declared effect, and a success need not create one.
  The contract does not count preexisting state or measure a total store.
- `expected_success_result_sha256`: explicit independent expected
  successful-result fingerprint, or null when unspecified. A nonnull
  expected hash requires at least one planned primary success; it is
  not calculated from later observed responses.
- `attempts`: 2–64 ordered records, each exactly `ordinal` (one-based in
  the case), `payload_sha256`, and `expected_disposition`
  (`success`, `failure`, `conflict`). First attempt must have the
  primary payload fingerprint. Subsequent attempts with the same scoped
  key and primary fingerprint may expect success/failure; differing
  fingerprints must expect conflict in this explicitly supported policy.
  This does not assume all systems have that particular conflict policy.
  An attempt ordinal denotes the independently declared plan order, not
  a timestamp, measured ordering, actual retry, or concurrency evidence.

`plan_sha256` is lowercase SHA-256 hex of
`{"schema_version":1,"plan":<validated full plan>}`, using
`json.dumps(..., sort_keys=True,separators=(",",":"),ensure_ascii=True)`
encoded as ASCII bytes without trailing newline. Order and all known
policy values, scoped keys, attempt payloads, result expectations and
effect count are bound into the declaration. The digest is not a
semantic equality check, authentication, capture identity verification or
proof that actual work used these keys. Keep the exact private plan.

### Response declarations

A response record has exactly `case`, `attempt`, `scope_id`,
`replay_key`, `payload_sha256`, `plan_sha256`, `capture`,
`disposition`, `success_result_sha256`.

Case/attempt ordinals must identify one expected attempt; duplicate
response positions are invalid. An absent position remains missing.
For a supplied response, all claimed scope/key/payload/plan fingerprint
values must match the position's frozen plan before its disposition or
result is attributed. A syntactically valid but different correlation
yields `mismatched_correlation` and unknown response, rather than
judging an unrelated response or discarding independent valid siblings.

Capture is `recorded`, `blocked`, `not_run`, `timeout`, or
`cancelled`. A non-recorded declaration must have null disposition and
successful-result fingerprint. These states **do not imply failed/no
effect**; a response and effect can be observed independently. A
recorded disposition is success/failure/conflict or null (unknown).
Only a declared success may have a nonnull success-result fingerprint,
which may also be absent. A recorded failure/conflict has no comparable
successful-result digest; error bodies are outside this scope.

Compare known correlated disposition with the expected disposition,
without inventing a real HTTP code or successful replay. Mismatch is
preserved even if successful-result evidence or effect capture is
unknown. Absent, interrupted, mismatched or recorded null responses
remain unknown.

### Independently supplied effect capture

One capture may be submitted per case, with exactly `case`, `scope_id`,
`replay_key`, `plan_sha256`, `coverage`, and `effects`.
A missing capture is distinct from an explicitly unknown capture. The
scope/key/plan fingerprint must match before using the records.
Coverage complete/partial/unknown is a **producer claim** about newly
attributed creation effect records from the listed attempt origins for
this scope/key, not a database snapshot or assurance of complete evidence.
Unknown requires an empty list. Complete may explicitly list zero
claimed effects; partial may list zero or more.

Each effect record has exactly `effect_id`, `origin_attempt`,
`payload_sha256`. An effect ID is a caller-assigned stable alias
scoped to the case, not an observed unique transaction or payment ID.
Its claimed origin is the attempt that **created** it, rather than a
later attempt that merely observed/referenced it. The alias can occur
in another case without inference of a global duplicate. The exact
same ID, origin ordinal and payload fingerprint repeated is counted
as repeated declaration records, not additional effects. Distinct
origin/payload declarations for one effect ID make that whole ID
ambiguous and exclude it from known counts; they do not erase other
distinct, correlated IDs. Unplanned origin or incorrect origin payload
fingerprint makes the attribution unknown. Only a valid exact origin
whose payload is primary is counted as a claimed primary effect.
An attributable origin with a planned differing payload is a separate
declared conflict-effect violation, even if its response was missing.

A known number of distinct attributable primary IDs greater than expected
(including more than one) is a declared mismatch, even with partial
capture or another ambiguous ID. Any known conflict effect is a mismatch.
A count **below** expected is a mismatch only with declared complete
capture and no unresolved ID/correlation contradictions. Partial, missing,
wrong-correlation, ambiguous or incomplete capture never establishes
absence. Equality with the expected count under partial coverage is
unknown, not a pass. Unknown/unattributed collections have null
known-effect counts; an explicit valid partial/complete empty list has
zero *known declared* IDs, with different coverage semantics.

## Two distinct successful-result comparisons

Only correlated recorded primary success responses with explicit known
successful-result fingerprints participate. Never use a different-payload
response, a timeout, a failure, or a noncorrelated record as a replay value.

- `expected_result_comparison`: when an independent expected result hash
  was specified, any known different primary successful-result hash is
  a declared mismatch, even a single result or an unexpected success.
  Otherwise a match requires all planned primary successes to have
  correlated observed successes with known hashes and every primary
  attempt disposition known (also all actual primary successful hashes
  known, including unexpected successes). A single such matching result
  can match the expected hash, **not** establish replay stability.
  Null expected hash means not applicable for this criterion.
- `replay_stability_comparison`: two or more distinct known primary
  successful-result fingerprints are a declared mismatch even if a
  third is missing or a response disposition was unexpected. A match
  requires at least two planned primary successes actually recorded as
  successes with their hashes, all primary attempt dispositions known,
  all observed primary success hashes known, all planned primary
  successes supplied, and no disagreement. Fewer than two planned
  successes cannot establish the planned stable-replay comparison.
  Not applicable only if no planned or observed primary successes,
  no expected hash, and all primary dispositions are known; otherwise
  uncertainty remains.

Expected-result and pairwise stability verdicts do not overwrite one
another. Ack/result equality does not prove side-effect equality; the
effect capture is evaluated independently. Completeness flags on empty
sets may be vacuously true; read them together with the planned, observed
and known-success counts.

### Report

Each case has one-based case/attempt ordinals, fixed capture and comparison
states, fixed reason codes, declared disposition labels, and bounded
counts. No opaque scope/key/ID, payload/result/plan digest, raw event,
timestamp, response text, paths or parser diagnostics are emitted. Counts
and ordinal structure may still be sensitive; review before sharing.

Known response, effect or expected-result/stability mismatch gives
`issues_declared`, even with other unknowns. Otherwise incomplete
coverage gives `indeterminate`, and only complete comparisons without
a known discrepancy give `no_issues_declared`. Evaluation remains
partial if any response, effect-origin coverage, or planned/observed
primary result evidence is unknown or incomplete, even if a mismatch is
already known. No verdict authenticates a producer, proves a transaction,
establishes real operation timing or opens the independent gate. No
automated retry or native CheckRun projection is enabled.

## Limits and reproducibility

Bounded UTF-8 stdin JSON 1 MiB, 16 nesting levels, 100,000 values,
integer tokens at most 20 digits before conversion; Boolean ordinals,
float/exponent/nonfinite numeric literals, duplicate JSON keys and unknown
fields are invalid. Up to 128 cases, 64 attempts per case/1,000 total,
256 effect records per case/2,000 total; identifiers 1–80 restricted
ASCII characters (no adjacent dots/trailing dot), SHA-256 exactly 64
lowercase hexadecimal. Bounded separate output 1 MiB, fixed read/malformed
errors. No path dereferencing, untrusted code execution or live access.

The 13-case hand-declared fixture illustrates stable replay of one ID
with repeated identical records, distinct IDs despite partial scope,
a conflicting-payload effect despite missing response, ambiguous ID,
timeout with a claimed effect, complete vs partial absence, unstable
successful-result digests with a missing sibling, same replay key in
another scope, unrelated evidence, known IDs retained alongside ambiguous
and invalid origins, one planned success and a missing possible success.
The fixture builder constructs these fictional expectations independently;
it never invokes the comparator or an external operation. Tests check
each condition, status/effect/result independence, exact correlation,
false-success controls, malformed input, coverage limits, privacy and
real local CLI exits.

Remaining #13 work is actual independently authorized isolated capture
with verified operation identity and system side-effect attribution,
failure injection/recovery semantics, real concurrent attempts and
transaction invariants. These are deliberately not performed or inferred
by this reference.
