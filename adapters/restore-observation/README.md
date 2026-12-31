# Offline declared restore observations

Partial roadmap **#6 (backup and isolated restore)**: evaluate already
supplied synthetic or producer-redacted step and table-data observations.
This is neither backup execution nor restore execution. It does not open
backup artifacts, compute stored-byte integrity (#76), inspect schema
definitions (#65), connect to a database, run SQL, probe roles/permissions,
verify isolation, make network requests, or measure RPO/RTO. A well-formed
matching declaration is **not** proof of a recoverable backup.

Run with an already available Python 3.10+ (standard library only):

```sh
python3 -B restore_observation.py < fixtures/synthetic.json
python3 -B restore_observation.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The fixture is invented. It has ten distinct table aliases across the two
inventories: two matched, four changed, one added, one removed, two unknown.
Equal declared row count with different fingerprints demonstrates why count
alone is insufficient. Other controls include reordered rows, known empty
tables, missing digest, unknown count, a deliberately inconsistent equal
digest/different count, and missing/extra tables. `fixture_builder.py`
generates the fixture using made-up UTF-8 rows only; it emits stdout, reads
no database or artifact, and is not a general-purpose fingerprint producer.

## Manifest v1

Exactly seven root keys: `schema_version` (integer 1), `source`
(`synthetic` or `recorded_redacted`), `digest_scheme` (exactly
`length_framed_rows_sha256_v1`), `plan`, `steps`, `before`, `after`.
Every observation repeats the full plan correlation. The plan has these
eight non-null opaque IDs:

- `run_id` identifies a single declared attempt, not retries or another run.
- `artifact_id` identifies the declared same backup consumed by the restore.
- `scope_id` defines a stable population/table and row selection.
- `profile_id` identifies the same caller-defined canonical row encoding,
  including type, column order, NULL handling, encoding, and any selection
  or normalization assumptions.
- `source_instance_id` and `target_instance_id` identify different
  declared source and restored instances; equal aliases are rejected.
- `source_snapshot_id` and `target_snapshot_id` identify the corresponding
  different declared captures; equal aliases are rejected.

IDs must be stable within the private input and consistent with the
producer's actual observations. Reusing the same ID is a producer
assertion, not cryptographic identity, artifact provenance, freshness,
attestation, or proof of actual isolation. Different instance aliases
also do not prove separate instances or authorization. Scope/profile
mismatches are inconclusive, not data differences.

The optional listed steps (at most four, no duplicate or reordered stage)
have precisely `stage`, `state`, and `correlation`. Stages must occur in
the supplied declaration order source_capture, backup, restore,
target_capture. A step state is completed, failed, not_run, or unknown.
Missing stages are separately reported as missing. This order is a
contract for the manifest, not confirmation of real timing. A completed
step states successful completion as claimed by the producer. All four
must be completed under the exact repeated correlation before table
comparison is allowed. Any correlated failed step remains a declared
step failure and prevents data comparison, even if later stages say
completed. There is no inferred retry or recovery. A missing, unknown or
not-run step blocks comparison without asserting a failed restore.

The snapshots may be explicitly null to indicate a missing capture.
Otherwise each has exactly `correlation` (same eight-ID tuple),
`instance_id`, `snapshot_id`, `coverage`, and `tables`. The declared
actual capture IDs must correspond to the source or target in that plan;
the before/after slot cannot substitute for this identity check.

Coverage is complete, partial, or unknown. Unknown requires an empty
list. Complete means the producer declares every in-scope table listed,
not that it captured all tables in the actual database. Partial may omit
members and never establishes absence. Table IDs are unique per snapshot
and stable across the two inventories. No rename inference. Every table
has exactly `id`, `row_count` (nonnegative integer through 2^63−1, or
null/unknown), and `row_digest_sha256` (64 lowercase hexadecimal
characters or null/unknown).

### Row digest declaration

The fixed scheme describes a hash of a **multiset of canonical row byte
strings** for one declared table. The producer independently encodes each
row under the same profile, sorts row bytes lexicographically, and
concatenates every row as its unsigned eight-byte big-endian byte length
followed by those bytes, preserving duplicates. The SHA-256 is over the
framed stream, not an unordered set or the raw backup artifact. The
empty inventory of rows yields SHA-256 of the empty byte stream; even a
single empty row encoding has an eight-byte length frame and therefore
is not an empty stream.

The evaluator checks only the declared fingerprints' shape and consistency
with known emptiness. A known zero row count with a known nonempty digest,
or known positive count carrying the empty-stream digest, is contradictory
under this contract and is refused. Null remains unknown and is never
silently converted to empty. The caller's profile must properly preserve
all intended row values and multiplicity; this evaluator does not implement
or verify database type serialization, completeness, cryptographic
collision resistance for a specific observed input, source data identity,
or actual capture correctness. The scheme is not a suggestion to scan a
production database or compute real digests in an unapproved environment.

## Interpretation

On invalid or mismatched input, `status=inconclusive`, exit 2, no row
comparison. On a syntactically and correlationally valid declaration,
`status=evaluated`, exit 0, means this evaluation took place. The
separate outcome matters:

- `declared_step_failed`: at least one correlated declared step failed,
  no table verdict. This is not independently established execution.
- `indeterminate`: incomplete step/capture evidence, or incomplete or
  empty comparison with no known discrepancy.
- `declared_difference`: at least one known inventory or count/digest
  difference under the declarations. Partial coverage remains visible.
- `declared_match`: nonempty union, complete declared inventories,
  all steps completed, and every table has both known matching count and
  matching digest. This is **only declarative agreement**.

Missing tables from complete opposite inventories are reported as added
or removed; from incomplete opposite inventories they remain unknown.
There are no fabricated row/digest comparisons for absent tables.
Known count/digest differences remain visible independently from unknown
attributes. A matching fingerprint alongside a differing known count
is not taken as corroboration: the count difference is preserved and
the digest comparison becomes unknown with a fixed inconsistency reason.
Matching counts without known digests cannot establish content agreement.
Complete/empty inventories on both sides cannot establish a positive
verdict without any table observation.

The coverage label `complete_declared_inventory` means complete
inventory disposition for the supplied union, including explicitly
added/removed tables whose row attributes are not compared. Unknown
attributes or partial inventories give partial coverage; no correlation/
step/capture evidence gives not compared. No outcome measures recovery
time, consistency at an actual transaction boundary, schema, sequences,
extensions, credentials, roles, access, application behavior or successful
operation after a real restore. All verification and execution flags stay
false. Real restoration testing requires independently established isolated
runtime, scope, artifact/fixture identity, capture integrity, cleanup and
broader recovery checks; this adapter cannot authorize such a test.

## Bounded transport and privacy

The CLI consumes one explicit stdin document, no path arguments or
filesystem discovery. UTF-8 JSON, 2 MiB, maximum depth 24 and 100,000
values; 512 tables per snapshot and four steps. Duplicate keys, unknown
fields, invalid enum/typed values, noninteger/nonfinite JSON numerics and
integer tokens exceeding 19 digits are refused. Failed stdin reads return
a fixed inconclusive reason without a raw diagnostic. Output up to 8 MiB.
The lower-level evaluator expects the bounded parser's representation.

IDs are opaque redacted ASCII aliases, 1–80 characters, beginning with a
letter, allowing only letters/digits/period/underscore/colon/hyphen.
Never supply raw source data, names, SQL, DSNs, backup paths or secrets.
The report contains only fixed status/reason/step labels, table ordinals,
aggregate disposition counts and fixed boolean scope flags. No supplied
identities, digests, individual row counts or raw values. Ordinal table
references are one-based in sorted union-alias order, reconstructible
from the private source but not emitted. Aggregates/patterns can still be
sensitive; review before sharing. Evidence remains
`offline_manifest_unverified`; no native WakeQueue verified report or
complete #6 implementation is implied.
