# Offline index-shape compatibility contract

Partial roadmap **#5 (migration compatibility)** only: compare two supplied
PostgreSQL index metadata projections against explicit, caller-defined shape
requirements. The original PostgreSQL adapter's partial #1 already examines
exact-definition duplicate groups and recorded zero scans; this separate
adapter checks preservation of **declared literal B-tree prefix and column
presence** across catalog snapshots. It neither performs a migration nor
decides whether a migration is safe or compatible. Roadmap #6 (backup and
isolated restore) is unrelated and is not implemented here.

Use an already available Python 3.10+; standard library only:

```sh
python3 -B index_contract.py < fixtures/synthetic.json
python3 -B index_contract.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The eleven-requirement fixture is invented. Its before snapshot has six
present and five absent declared shapes; after, five present, five absent,
one unknown. One is retained, four lost, four gained, one absent at both
endpoints, and one unknown. Changing an index ID while preserving an exact
prefix and moving a needed column from INCLUDE to an extra key demonstrates
a retained **shape**, not preserved performance. Other examples exercise
key order, missing witnesses, unknown definitions, exact partial-predicate
identity, invalid flags, expressions versus ordinary columns, partitioned
indexes, collation and options. `fixture_builder.py` emits that manifest to
stdout without writing files.

## Declaration v1

The exact top-level object contains:

- `schema_version`: integer 1; `source`: `synthetic` or `recorded_redacted`.
- `policy`: exactly `literal_btree_prefix_v1`, explicitly chosen by the caller.
- Nonempty `requirements`, at most 128, and `before` and `after` snapshots.

A requirement has a unique opaque `id`, `relation_id`, nonempty ordered
`keys`, a set-like array of distinct `required_columns` (may be empty),
`predicate_id` (null means known unfiltered), and `options_id` (known opaque
identity). It describes the required shape, not a statement, query, runtime
workload, uniqueness constraint, execution plan, or optimization request.

Every key has `kind` (`column` or `expression`), `identity`, `opclass_id`,
`collation_id` (null means no applicable collation), `order` (`asc` or
`desc` for B-tree), and `nulls` (`first` or `last` for B-tree). For a known
non-B-tree index, `na` can be used for ordering attributes. Expression
identity is caller-normalized and literal; no expression parsing or semantic
equivalence is attempted. There are at most 64 keys or included/required
columns in each list.

A snapshot has `scope_id`, `server_major`, `normalization` (exactly
`opaque-catalog-v1`), `coverage` (`complete`, `partial`, `unknown`),
and at most 512 `indexes`. The declared scope and major version must both
be known and identical between snapshots. Supported major **labels** are
integers 10–99; this does not claim working integration with every version.
`coverage=unknown` has an empty listing; partial listings can contain
observations. A complete listing claims inclusion of all relevant indexes
in this scope, not completeness of every individual definition.

Every index has a unique `id` inside its snapshot, `relation_id`,
`method` (`btree`, `hash`, `gist`, `spgist`, `gin`, `brin`, `other`,
`unknown`), `topology` (`ordinary`, `partitioned`, `unknown`),
`keys`, `includes`, `predicate_id`, `options_id`,
`definition_complete` (boolean), and `valid`, `ready`, `live` (each
boolean or null/unknown). The shape policy targets a single ordinary
physical index on the exact declared relation, not a partition hierarchy.
An ordinary child index is not a witness for its parent relation.

The normalization uses the same key attribute names as the existing
`postgres_offline` catalog projection, but has its own snapshot envelope
and topology/completeness/unknown-state contract. It is **not** a drop-in
parser for an existing projection or raw database catalog row. Opaque
identity mapping (including relations, columns, expression/option/predicate
semantics, operator classes and collations) must be stable across both
snapshots and requirements. The caller must use `other` only for a known
non-B-tree method and `unknown` where the method is not established. The
options alias describes the same normalized option policy across shapes,
not a hash of the entire definition or a guarantee about storage costs.
The producer is responsible for accurate identities, scope equality,
topology/flags/completeness and ordering of the snapshots.

For `definition_complete=true`, relation, method and options must be known,
and the key list nonempty. A null predicate/collation is interpreted as
known absent in this complete shape. Use `definition_complete=false` if
any shape property or alias mapping is absent or untrustworthy. Unknown
components of incomplete definitions may be omitted through an empty key/
include list and null relationship/options/predicate aliases; supplied
keys themselves must obey the documented structure. A partial definition
can never be a positive witness. Usability flags and topology are
independent and must be explicitly known for a positive witness. This is a
literal declaration format, not a PostgreSQL DDL or catalog-authenticity
validator. The list cap is a transport bound, not a claimed server-specific
index attribute limit. It does not independently reject an overlap between
a key column and an INCLUDE column or prove that the supplied definition
could be created on the stated server.

## Decision policy and boundaries

For each requirement, an index witnesses the shape when all of:

1. Identical relation ID, B-tree method, ordinary topology, complete
   definition, valid/ready/live flags all true.
2. The required ordered key tuples equal the literal leftmost prefix of
   the index keys. Direction, NULL ordering, kind, identity, operator class
   and collation all compare exactly.
3. Predicate and options identities equal the requirement literally.
4. Every required ordinary-column ID occurs among ordinary key columns or
   included columns. An expression key is not counted as a plain column
   even if it shares the same opaque alias. INCLUDE never supplies a key
   position.

Any known witness gives `shape_present`, including in partial listings.
Known other relations, non-B-tree methods, partitioned topology and false
usability flags are exclusions for this policy. A complete shape with a
known literal mismatch is also excluded, even if a usability flag is
unknown. Otherwise a potentially relevant incomplete or unresolved
definition gives unknown. With no witness, `shape_absent` is only allowed
in a complete declared listing with no unresolved possible witness.
Absence means *no matching shape under this literal policy*, not a missing
database index in the general sense.

Two endpoint states produce retained/lost/gained/absent-both transitions
only if neither is unknown. If either is unknown, the transition is
`unknown_comparison`. An added/lost shape does not identify a cause.
The output includes a first matching ordinal witness, a count of matching
indexes and potentially unresolved candidates, per-phase state counts, and
transition counts. An overall complete declared-requirement decision only
means both listings declare completeness and all requirements have known
endpoint states (a known witness can dominate other unresolved indexes);
it does not validate every index nor any real observation.
An explicit requirement must exist: an empty policy is inconclusive.

No uniqueness enforcement, constraint support, index-only-scan eligibility,
reverse-scan equivalence, equality-prefix ordering cases, predicate
implication (including an unfiltered index versus a partial requirement),
range behavior, skip-scan, functional dependencies, selectivity, runtime
cost, partition coverage or actual planner behavior is inferred. Multiple witnesses do not constitute
redundancy or permission to remove one. Even a loss is not evidence of a
runtime regression or a recommendation to create/modify/drop an index.
Future migration verification also needs application/data invariants,
constraints, effective permissions, fresh and upgrade paths and controlled
runtime evidence, all outside this program. No SQL, DB access, network,
credentials, file discovery, mutation, DDL or automatic advice is included.

## Bounded input and report

The CLI takes one bounded stdin JSON document (no path arguments), strict
UTF-8, 2 MiB, maximum depth 24 and 100,000 values. Unknown fields,
duplicate JSON keys/IDs, invalid enum/type declarations, unsupported shapes,
noninteger/nonfinite JSON numbers and integer tokens over three digits are
rejected. The total number of keys and column entries across all three
collections is limited to 8,000. Output is capped at 8 MiB. All IDs are
opaque, caller-redacted aliases of 1–80 ASCII letters/digits/period/
underscore/colon/hyphen, starting with a letter. Never supply raw schema
names, SQL, predicate text, query parameters or credentials.

Only fixed codes, ordinal references, structural counts and fixed evidence
flags are emitted; no raw IDs, paths or input excerpts. Requirement ordinals
are sorted by original ID within the manifest; witness ordinals are sorted
inside each phase and cannot identify an index across phases. The private
mapping is reconstructible from the caller's own input and not emitted.
Counts and patterns may themselves be sensitive and should be reviewed
before sharing. The lower-level evaluator expects the bounded parser's
representation.

Exit 0 means evaluation occurred, not product pass. Exit 2 means
inconclusive input. Every outcome remains `offline_projection_unverified`;
database, execution, mutation, planner and migration-compatibility flags
are false. No native WakeQueue integration or independent provenance check
is implied.
