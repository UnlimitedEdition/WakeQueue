# Offline declared schema drift comparison

Partial roadmap **#65**: compare a producer-supplied normalized documentation
manifest and a producer-supplied normalized observed metadata manifest. Python
3.10+ standard library only. No documentation parser, database connection,
catalog queries, SQL execution, migrations, roles, RLS tests, network, real
configuration or automatic schema correction. Every fixture is invented.
Differences are **between these declarations**, not established bugs.

```sh
python3 -B schema_drift.py < fixtures/synthetic.json
python3 -B schema_drift.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The hand-authored fixture has matched, added, removed and incomplete tables,
different type/nullability/default fingerprints, missing/new/changed
constraints and unknown attributes. A deliberately partial column and
constraint listing must remain unknown, not be reported as removal.
Known differences in independently supplied comparable attributes remain
visible even when another attribute or listing is unknown.

## Manifest v1

Exactly four root keys: schema_version=1, source (synthetic or
recorded_redacted), documented, and observed. Both snapshots have exactly
scope_id, table_coverage and tables. Scope ID is an opaque caller-assigned
alias for the same comparison population, or null if unknown; a mismatch
or unknown scope is inconclusive. The source and metadata are producer
assertions, not independent live evidence.

Coverage vocabulary at each listing is complete, partial, unknown. Complete
means the producer declares all members of that listing are present, partial
means listed members can be compared but absence is not established, and
unknown means no items are listed. Unknown listing with members is invalid;
use partial. An empty complete list is explicitly an observed empty listing,
never proof of an actually empty database. A partial global table listing
still permits comparing explicitly shared tables and their declared complete
child listings.

Every table object has exactly id, column_coverage, constraint_coverage,
columns and constraints. Every column has exactly:

- id: opaque stable alias for a column;
- type_id: opaque normalized type alias, null unknown, incorporating every
  type property relevant to the comparison (e.g. size, precision) according
  to the producer's versioned normalization;
- nullable: true/false, null unknown;
- default_kind: none, fingerprint or unknown;
- default_sha256: lowercase 64-hex fingerprint only when default_kind is
  fingerprint; otherwise null. A known absence of a default is not an
  unknown default and need not be equivalent to a default expression
  yielding NULL.

Every constraint object has exactly id, kind (primary_key, unique,
foreign_key, check, not_null, exclusion, other, unknown), column_ids
(ordered unique array of local column aliases or null unknown), and
definition_sha256 (lowercase 64-hex fingerprint, null unknown). Known column
references absent from an explicitly complete column listing invalidate the
snapshot; partial column coverage can omit referenced members. Producers
must normalize full relevant constraints (including referenced target/actions,
ordered keys, check semantics, deferred/validated flags if relevant to their
scope) to stable fingerprints. The evaluator only compares supplied metadata;
it does not claim SQL-semantic expression equivalence.

Aliases are bounded ASCII strings. Table IDs must be unique per snapshot;
column and constraint IDs unique within their own table/collection.
The producer must keep stable alias mapping for corresponding items across
the two manifests. A rename cannot be inferred from differently declared IDs.
No raw SQL/default/check expressions, personal values, database connection
strings, credentials, document text or paths are needed or accepted.
Even fingerprints may be sensitive; keep the exact source private.

## Comparison

For every union member, added means listed only in the observed manifest
and absent from a complete corresponding documented listing; removed is the
inverse. These words indicate declared differences, not actual DDL or observed
retirement. A missing member with incomplete opposite listing is unknown,
not a change. For an absent table, the table-level disposition is recorded,
without fabricating separate child-level judgments against an unavailable
table. Explicit matched columns and constraints are compared field by field.
Unknown on either side is unknown; nullability false and known no default
are ordinary known values, not unknown. Known unequal values are changed.
The matched/changed/unknown attribute results are retained even if a single
child has a mixture of known differences and unknown fields. The table-level
status summarizes only the declared child findings. Unknown coverage remains
visible independently. No matched item or empty list establishes database
health or documentation completeness.

## Bounds and privacy

The CLI reads one bounded stdin JSON document. Input limit 2 MiB, depth 24,
100,000 parsed values; 256 tables per snapshot, 256 columns and constraints
per table, 8,000 combined table/column/constraint entries. The parser
rejects duplicate JSON object keys, invalid UTF-8, unsupported numeric values,
integer tokens beyond 3 digits, invalid shapes, unknown enum values and
malformed identifiers/fingerprints. Output has an 8 MiB cap. The lower-level
evaluator expects a bounded decoder's representation.

The report contains only table/column/constraint ordinal references,
fixed attribute names and status/reason categories, listing coverage and
aggregate counts. Ordinals are one-based in sorted union alias order,
columns/constraints scoped to their parent table. No actual aliases,
scope IDs, fingerprint strings, data values or raw expressions appear.
Original private manifests are required to reconstruct the ordinal mapping.
Aggregate counts themselves may be sensitive; review before sharing.

Invalid declaration yields inconclusive (exit 2). Exit 0 indicates the
supplied declaration was evaluated, even when differences or unknowns
exist. Evidence is always offline_manifest_unverified and whole_scope_verdict
always not_established. This prototype is not a native verified WakeQueue
report, complete #65 implementation, or basis for making database changes.
