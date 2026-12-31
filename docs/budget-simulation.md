# Declared budget reservation simulation

Partial development catalog item 109. This Rust module replays a bounded,
explicit local manifest. It does **not** spend money, start an attempt, call a
provider, estimate prices, meter tokens/runtime, stop any execution, make a
billing claim, authenticate usage, persist a ledger, or provide an atomic
multi-process reservation service. Its independent gate always remains
`indeterminate`, and verification is always `unverified_import`.
A simulated admission is never permission to start work.

## Contract

See `schemas/budget-manifest.schema.json` and the wholly synthetic
`examples/budget-manifest.json`. The public APIs are
`parse_budget_manifest(&[u8]) -> Result<BudgetManifest>` and
`evaluate_budget(&BudgetManifest) -> Result<BudgetSummary>`.
Both enforce semantic limits; the parser additionally rejects alternate JSON
encodings and duplicate object members before returning a typed declaration.
Input stays unchanged.

The version 1 manifest has exactly four members:

- `schema_version`: integer 1.
- `total_cap` and `per_attempt_cap`: each explicitly names `tokens`,
  `usd_micros` and `runtime_ms`. All three units are independent.
  US dollars are represented as integer millionths of a dollar; runtime is
  declared milliseconds, not elapsed wall-clock time. The meaning of token
  counting must be consistent in the producer's declarations. No exchange
  rates, per-token prices or runtime estimates are invented.
- `events`: input order defines declared event order. Each event has a unique
  `event_id`, an `attempt_id` (reused to associate that attempt's events),
  `kind` and an `amount` object naming all three resource dimensions.

Event kinds:

| Kind | Meaning | Amount |
|---|---|---|
| `reserve` | Request a declared allocation | All three integers known |
| `settle` | One declared terminal consumption observation for an open accepted reservation | Each amount is an integer or explicitly null (unknown) |
| `release` | Declare an open accepted reservation unused, with no consumption | All three integers explicitly zero; null is forbidden |

A release is not a generic refund or correction: it represents the producer's
specific assertion of zero consumption for all dimensions. No assertion here
is independently verified.

Input limits: 1 MiB, up to 1,000 events (empty history accepted, not a completed
result), each integer amount/cap from 0 through 1,000,000,000,000 inclusive.
Zero means an explicit zero limit, not unlimited. Event and attempt IDs are
1–80 lowercase ASCII letter/digit/safe dot/underscore/hyphen characters,
start alphanumeric, with neither double dots nor a trailing dot. All keys are
required; no additional fields, positional arrays or tagged enum objects.
Quantities and schema version must be JSON integer literals, not floats or
exponents; this lexical requirement, duplicate-member/event-ID rejection and
the original byte limit are enforced by the parser beyond JSON Schema. The
schema covers structural validity, not whether a transition or budget request
will be accepted.

## Replay and accounting

Each attempt may request reservation exactly once, whether admitted or denied.
Event IDs must be globally unique even for identical events; duplicate IDs
reject the whole manifest, never silently replay or collapse it. Separate
event IDs cannot reserve the same attempt twice. A denied attempt cannot be
reintroduced under the same attempt ID. An attempt referred to before any
reservation has likewise already appeared in this declaration.

For a new reservation, admission requires all of:

1. no prior reconciliation lock;
2. the requested amount is within each per-attempt cap;
3. the current known spent + all open reservations + unresolved holds +
   proposed reservation are within every total dimension.

At equality the reservation can be admitted. Otherwise it is denied in the
simulation; no new hold is created, no existing hold reduced. A simulated
denial is not an actual expense or a provider response.

An accepted reservation remains open until one valid settlement or release.
A release subtracts that hold only and counts no consumption. A valid
settlement subtracts the old **open** reservation once, adds each known
declared consumption amount to known spent and keeps the original reservation
as an unresolved hold for each **unknown** dimension. Unknown is not free,
even when the reserved amount was zero. An unknown settlement is terminal as
far as this replay is concerned: successive settlement/release events cannot
overwrite it or release its unresolved hold. No corrections, refunds, retries
of a terminal attempt, incremental metering or reconciliation across separate
manifests are supported. Review/correct the source declaration before a
separate replay if needed.

Known consumption greater than an individual reservation is a declared overrun
even when still within the broader caps. Known consumption greater than a
per-attempt cap and post-settlement total commitment greater than a total cap
are distinct findings. Known consumption is accounted even when it exceeds a
reservation or cap. The commitment can exceed a cap following a reported
overrun; the simulator does not pretend it retrospectively prevented usage.
A total commitment finding describes that post-event state; it is not always
a newly caused crossing of the limit.

Unknown consumption, observed overrun or an uncorrelated/duplicate terminal
event locks further simulated admissions for the rest of the replay. No
amount, including zero, can restore admission. This lock does not stop
already admitted attempts from reaching their explicitly valid terminal
event. Failed settlement/release has reason `attempt_not_reserved` or
`attempt_not_open`; its declared amounts cannot safely be attributed to
known spending, so the replay does not apply that event to totals and marks
reconciliation failed. It may represent unaccounted consumption, not a
confirmation of no cost. Existing holds and prior consumption remain intact.
A subsequent valid release or settlement never erases an earlier overrun or
failed reconciliation.

All resource additions and subtractions are checked integer arithmetic.
Totals may exceed a legal input cap (for example multiple independently
declared overruns). The bounded event count keeps aggregate integer amounts
within the exact common JavaScript-number range, without floating-point
calculations in the implementation.

## Report and verdict

The output uses stable fixed codes, per-event one-based manifest positions,
and attempt positions in first-appearance order. No raw IDs, raw per-event
amounts, timestamps, provider details, parser errors or arbitrary text are
returned. Keep the input privately to correlate the positions.

- `known_spent`: sum only of known dimensions of valid settlements. It is
  neither a provider invoice nor a complete accounting of unknown/failed
  reconciliation.
- `open_reservations`: holds of admitted attempts still open.
- `unresolved_holds`: retained reservation amounts for unknown consumption
  of valid terminal settlements. This retained amount is not an upper bound
  on actual unknown costs.
- `declared_commitment`: sum of the preceding three fields.
- `remaining_declared_capacity`: total cap minus declared commitment while
  unlocked, otherwise null. This avoids interpreting unknown spending as
  remaining capacity; even a non-null value isn't authorization to execute.
- Unknown-dimension counts, open/unresolved attempt counts, failed
  reconciliation count and event outcomes/reasons remain distinct.
  `settlements_observing_overrun` counts valid settlement events with any
  overrun reason, including a continuing exceeded commitment; it is not a
  count of distinct real incidents.

The declared verdict has exact precedence:

1. `overrun` if any valid settlement observed a known overrun; preserved
   even if subsequent releases reduce the declared commitment.
2. `indeterminate` for any reconciliation lock, open attempt or empty
   history when no known overrun was observed.
3. `denied` if any reservation was denied and neither condition above
   applies.
4. `within_declared_caps` otherwise (nonempty fully accounted accepted
   history without a denial or observed overrun).

In all four cases, verification and the independent gate remain unchanged.
Even a report with complete known declared consumption is not an audited bill.
Reports reveal aggregate amounts and event/attempt counts; review before
sharing, especially for a small number of attempts.

The sample manifest declares fictional reservations and contains no actual
provider usage. Expected aggregate known spend is 3,500 tokens, 280,000
USD micros and 30,000 ms; both holds are zero, remaining declared capacity is
6,500 tokens, 720,000 USD micros and 90,000 ms. The declared verdict is
`within_declared_caps`, but the independent gate is `indeterminate`.

## Validation and future boundaries

Synthetic unit tests cover exact thresholds, independent resource caps,
spent-plus-reserved accounting, unused releases, duplicate IDs and attempts,
invalid transitions, unknown and overrun reconciliation, maximum values,
bounded input, strict shape and privacy. They do not exercise provider
invoices, live concurrency or external services.

Actual budget enforcement would require a separately reviewed durable,
transactional reservation store with a trustworthy measurement producer,
explicit retry/idempotency semantics across processes and restarts,
authorization boundaries, reconciliation of late and unknown usage, billing
rules/versioning, and operational monitoring. No provider cost optimization
or multi-process reservation capability is claimed by this preparation.
