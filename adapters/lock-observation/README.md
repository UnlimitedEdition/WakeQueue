# Offline transaction and lock-wait observations

Partial roadmap **#7 (lock and transaction analysis)**. This standalone
Python 3.10+ standard-library evaluator checks chronology and explicit
duration thresholds in an already supplied synthetic or producer-redacted
declaration. It does not collect a database observation, connect to a
database, query activity/locks, run SQL, execute workloads, monitor real
time, infer a deadlock or its cause, alter transactions, or perform any
operational action. No production changes or optimization advice.

```sh
python3 -B lock_observation.py < fixtures/synthetic.json
python3 -B lock_observation.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The invented 1,000 ms window has seven transaction and eight wait episodes.
Transactions: two exact durations, three lower bounds, two unknown; two
reach the declared threshold, one exact duration is below it, four
threshold states unknown. Waits: four exact, three lower bounds, one
unknown; five reach the threshold, one exact duration is below it, two
unknown. Four waiter associations fit their known declared bounds, four
are unknown. Three blocker samples declare complete observations, three
remain partial, two are missing. These are artificial arithmetic controls,
not measurements. `fixture_builder.py` emits the invented manifest to
stdout only.

## Manifest v1

The root has precisely `schema_version` (integer 1), `source`
(`synthetic` or `recorded_redacted`), `window`, `policy`,
`transactions`, and `waits`.

`window` has `scope_id`, `window_id`, a positive `duration_ms` up to
31 days, and separate `transaction_coverage` and `wait_coverage`.
Coverage is complete, partial, or unknown. A complete inventory is the
producer's assertion that all relevant transaction or wait episodes in
the declared scope are listed; for complete transaction inventory this
includes every referenced waiter and blocker in every sample. Partial
coverage may omit those records; unknown inventory must be empty.
No actual completeness or capture identity is independently verified.
Both aliases are repeated in each episode's `correlation` object and
must match the stated window. All times are caller-defined relative
integer milliseconds in the **same** window, from 0 through duration,
not dates, wall-clock timestamps, or a real clock. No unit conversions.

The required policy contains positive integer `transaction_threshold_ms`
and `wait_threshold_ms` through 31 days, set by the caller, not recommended
database limits. Every episode declares exactly:

- `id`, unique within its collection, and `correlation` (scope/window).
- `start_state`: observed, before_window, or unknown.
- `start_ms`: an explicit in-window offset only for observed, otherwise
  null. before_window asserts that the episode began strictly before
  the window and was active at the window start; its actual start time
  is unknown. unknown does not even establish presence at time zero.
- `end_state`: completed, open_at_window_end, or unknown.
- `end_ms`: in-window offset for a timed completed record, or null when
  the completion time is unknown; other end states require null.
  open_at_window_end asserts presence through the window endpoint, not
  actual completion. unknown establishes no ending boundary.

Transactions may represent any declared logical transaction aliases;
waits additionally contain `waiter_tx_id` and `blocker_sample`, which may
be null/missing sample. A present sample contains `sample_ms` (one
in-window instant), `coverage`, and a distinct array of
`transaction_ids` for the declared blocker list at that instant.
An unknown list is empty, but missing/unknown/partial lists do **not**
establish zero blockers. An explicitly empty complete sample is only a
declared empty list at that instant. It is not a proof of actual absence,
deadlock absence, or a diagnosis of why the wait exists. Samples are not
interpreted as a continuous blocking relation or a graph of simultaneous
waits. The waiter ID cannot occur in its own declared distinct-blocker
list; this is a contract consistency check, not a model of every
possible backend lock mechanism.

## Chronology and duration

The evaluator rejects reversed known endpoints, times outside the
window, contradictory start/end state fields, mismatched scope/window,
duplicate IDs, missing referenced transactions in a complete declared
transaction inventory, and known chronology contradictions:

- A carry-in wait cannot start before an explicitly observed in-window
  start of its waiter.
- Known wait endpoints (including the beginning/end of the window for
  carry-in/open episodes) cannot fall outside known bounds of the
  listed waiter transaction.
- Sample times cannot be outside known wait, waiter or listed blocker
  bounds.

Endpoint comparisons allow equality at the declared millisecond
resolution, without establishing ordering within a tick. An open wait
and a completed waiter with the same declared end-of-window tick leave
ending order unknown. Two carry-in starts cannot establish their actual
order before the window. Missing referenced transactions in a partial
inventory retain an unknown association; they do not invent a
transaction, and independent declared wait durations remain visible.
Known bounds are checked only where available. `within_declared_bounds`
asserts adequate declared waiter start/end ordering for these checks,
not real ownership, synchronization, privilege or lock validity.
No exclusive-thread or nonoverlap assumption is applied to different
episodes.

For an observed start and timed completed endpoint, elapsed duration
is exact subtraction. If a start is before_window, use 0 only as the
start of a **lower-bound** interval, never as the actual start. If end
state is open_at_window_end, use window duration only for the lower
bound, never as actual completion. With both such bounds known, but
actual start/end not both observed, the result is lower_bound. Otherwise
duration is unknown (null), not zero. The evaluator deliberately derives
duration only from the episode's own declared endpoint fields, not from
blocker samples or other episodes. Zero observed duration is valid at
the supplied resolution.

Threshold comparison uses exact integers: elapsed **greater than or
equal to** the chosen threshold is reached, including a known lower
bound that reaches it. An exact duration below threshold is not_reached;
a lower bound below threshold says nothing about eventual duration and
is unknown. A reached lower bound is still not an exact duration.
Threshold observations do not establish workload performance, health,
an actual database issue, or the absence of other long waits.

The report shows declared relative elapsed durations, ordinal
transaction/wait references, association states and sample counts.
Sample_state declared_complete means sample coverage complete, all
supplied blocker transaction references resolved, and known sample
bounds for the wait, its waiter and listed blockers. Partial, unknown
and missing samples remain separate. A partial inventory cannot be
upgraded by a complete sample. This is solely comparison of supplied
declarations, not confirmation that all actual blockers were captured.
Output sample-bound attributes are true only when both declared bounding
endpoints are available, otherwise null; contradictions yield invalid
input, never a statement about an actual system. The same-relative-time
samples are not combined into a deadlock/cycle finding. No conclusion
about blocker root cause, transaction isolation or deadlock is supported.

`complete_declared_observations` means both inventories declare
completeness, the union is nonempty, every episode has an exact duration,
and all listed waiter bounds and samples are complete by this contract.
Incomplete inventory, lower bounds, missing duration/associations or
sample gaps yield partial. An empty complete declaration has no
positive verdict. Every report remains `offline_manifest_unverified`,
`whole_scope_verdict=not_established`. Exit 0 means computation took
place, not approval. Exit 2 means inconclusive input.

## Privacy and bounded transport

The CLI consumes a single stdin JSON document, no path argument, file
discovery or external collection. Strict UTF-8, 2 MiB, 24 nesting levels,
100,000 values, 512 transactions, 1,024 waits, 64 blocker references per
sample and 8,000 total blocker references, 10-digit integer tokens before
conversion. Unknown fields, duplicate JSON keys, noninteger/nonfinite
numbers and malformed declarations are refused. Output limit 8 MiB.
Input read errors receive fixed diagnostics. Lower-level functions
expect the bounded parser's representation.

IDs are opaque caller-redacted ASCII aliases, 1–80 characters, beginning
with a letter and containing only letters/digits/period/underscore/
colon/hyphen. Never supply raw queries, parameters, process IDs, actual
transaction IDs, credentials or real data values. No original aliases,
raw sample/start/end offsets, paths or diagnostic payloads are emitted.
Only fixed categories, aggregate counts, declared thresholds, elapsed
durations and ordinal references appear. Ordinals are one-based in
sorted alias order within each independent collection; only the private
input reconstructs the mapping. Counts, elapsed times and patterns can
still be sensitive; review before sharing. This is not native verified
WakeQueue evidence or a complete #7 implementation.
