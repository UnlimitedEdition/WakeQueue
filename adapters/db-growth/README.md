# Offline database size snapshot comparison

Partial roadmap **#8**. The standard-library Python 3.10+ evaluator compares
already supplied synthetic or producer-redacted size observations. It never
connects to a database, reads a system clock, runs SQL, discovers databases,
edits files, performs maintenance, predicts growth, or recommends changes.
The input's recorded measurements and their completeness are not independently
verified. The control fixture is entirely invented.

```sh
python3 -B db_growth.py < fixtures/synthetic.json
python3 -B db_growth.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The seven-snapshot fixture covers growth, zero change, decreases, missing
relations, declared maintenance, reset, unknown coverage, schema changes and
an observation gap. Its first compatible growing relation changes 120 table
bytes and 30 index bytes over 3,600 seconds. The exact historical combined
net rate is 1/24 byte per second; this is an arithmetic observation, not a
forecast or claim about any database. The unchanged and decreasing controls
are evaluated independently. The maintenance interval records a net change
but omits the rate; the reset and missing observations remain unknown.

## Version 1 input

An exact top-level JSON declaration contains `schema_version=1`, `source`
(`synthetic` or `recorded_redacted`), explicit `as_of_utc`, `policy` and
ordered `snapshots`. The policy requires positive integer
`max_gap_seconds` and `max_staleness_seconds`. These are the caller's
rules, not recommended monitoring intervals. All timestamps are exact UTC
seconds with a trailing Z, within years 1900–2199, and must not exceed the
declared as-of. Nonmonotonic or repeated timestamps yield inconclusive and
are not silently sorted. No current time is used.

Every snapshot declares its timestamp, `scope_id`, `schema_id`, `units`,
`coverage`, `maintenance` and `relations` array. The scope and schema IDs
are stable producer-assigned aliases for the compared population and schema
definition. Null denotes an unknown scope/schema. Supported units are
`bytes` and `unknown`; no conversions or assumed units. Snapshot and
relation coverage is `measured` or `unknown`. A measured row requires
measured snapshot coverage and byte units. Unknown row coverage requires both
byte values null. Presence is not assumed across missing observations.

Each relation has a unique stable logical ID within the snapshot,
`identity_id` (producer-assigned alias for relation definition/physical
identity, null if unknown), coverage, and `table_bytes` and `index_bytes`.
Measurements are nonnegative integers no greater than 2^60−1 each, including
valid zero. The caller must define table/index measurement methods consistently
within the declared scope/schema and preserve stable IDs; changing alias
mappings invalidates comparison. There is no inference from relation names,
no summing of unobserved relations, and no attempt to establish identity from
metadata outside the input.

The first snapshot must declare `maintenance=initial`; each later
snapshot describes the interval **since the immediately previous** recorded
snapshot using `none`, `maintenance`, `reset`, or `unknown`.
Missing policy or unsupported values invalidate the declaration.

## Interpretation

Only *adjacent* supplied snapshots are compared, never bridging an unknown
or stale gap. A relation is comparable when present at both endpoints with
known measured bytes and identical known scope, schema and relation identity,
within the declared elapsed interval limit, and neither a reset nor unknown
maintenance status. Otherwise the fixed reason codes identify the unknown
comparison and no delta/rate is provided. A relation absent at an endpoint
has unknown size there, not zero and not proof of deletion.

For comparable intervals, signed integer table, index and total byte deltas
are exact differences of the supplied values. Direction refers to the total
net change, independent of component changes. With maintenance=none the
reported rate is a reduced rational **historical net bytes per elapsed
second**, numerator/denominator, not floating point, not future growth and
not causation. With declared maintenance the comparable net change is still
reported separately as `observed_after_maintenance`, never used as a rate.
A decrease is an observation, not diagnosis of corruption, cleanup success,
or business activity. Reset invalidates the interval; a subsequent compatible
adjacent pair can establish a new baseline.

Latest freshness describes the declared latest timestamp age against
`as_of_utc`, not database availability or completeness of all relation
measurements. An exceeded age threshold is stale, unknown latest
scope/schema/coverage is unknown, and insufficient snapshots are explicit.
Historical comparable intervals remain observations even if the latest is
stale. An interval with no comparable relation is unknown, and mixed
observations/unknowns are partial. `status=evaluated` means evaluation took
place, not a pass or a complete audit. No forecast is produced.

## Privacy and bounded transport

The CLI reads one stdin document, no automatic filesystem or network scan.
Strict UTF-8 JSON, 2 MiB byte cap, 24 nesting levels, 100,000 values,
64 snapshots, 512 relations per snapshot and 4,000 relation observations
overall. Integer tokens are bounded at 20 digits before conversion; fractional
and nonfinite numbers, duplicate JSON keys and unknown structural fields
are refused. Output is capped at 8 MiB. The lower-level evaluator expects
the bounded parser's representation. Only ordinal relation/snapshot/interval
references, fixed codes, numeric deltas, elapsed durations, counts and
declared numeric limits appear in the report. Raw IDs, timestamps, paths,
measurements at individual endpoints and SQL text are not echoed. Ordinal
relation mapping is ascending original alias order, scoped to this private
manifest and reconstructible only with the input; no public map is emitted.
Numbers and patterns themselves may be sensitive, so review before sharing.

Invalid input returns inconclusive (exit 2) with fixed categories only.
Evaluated or insufficient-observation output returns exit 0; that means
only that the declared computation completed, not a product pass. The
format is standalone/unverified, not native WakeQueue evidence or a real
monitoring integration.
