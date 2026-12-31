# Offline data-quality declaration evaluator (experimental)

Partial roadmap **#4** (declared scalar validity, uniqueness and reference
invariants) and **#71** (normalized import-row disposition and reconciliation).
This is a standalone standard-library Python reference implementation, not a
database adapter, importer, authentication/authorization audit, CSV parser,
SQL engine, or native verified WakeQueue evidence integration. No records are
written, deleted or imported. All example records are invented.

## Run the controls

Use Python 3.10 or later, with no additional dependencies or network access:

```sh
python3 -B data_quality.py fixtures/partial.json
python3 -B data_quality.py fixtures/reject-batch.json
python3 -B data_quality.py fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The normalized 11-row fixture is identical under both batch policies. Under
`partial`, 2 rows are accepted and 9 rejected; under `reject_batch`, all 11
are rejected, of which 9 have intrinsic row errors and 2 are valid rows
rejected by batch policy. The malformed duplicate-key fixture is inconclusive
and no row is evaluated. The contradictory-policy fixture simultaneously
requires an ID to belong to and be absent from the same declared set; this
policy is inconclusive and is not evaluated. These controls verify the evaluator, not any external
system, database, or actual import.

## Input contract v1

Provide a bounded, local UTF-8 JSON object conforming to the exact fields in
`fixtures/partial.json`. CSV or other source formats must first be normalized
by a separately reviewed process using an explicit policy; this evaluator
does not parse CSV, guess whether an empty cell is null, coerce strings to
numbers, or infer rules from column names. The source declaration is
`synthetic` or `recorded_redacted`; it is not independently verified. The
input has:

- `schema_version`: integer 1.
- `policy`: all five fields required. `batch_mode` is `partial` or
  `reject_batch`; `duplicate_ids` must explicitly be `reject_all`;
  `unknown_fields` must explicitly be `reject`; `id_field` refers to a
  declared field; `id_existing_set` is a declared reference set or null
  (no existing-identity conflict check requested).
- `fields`: ordered array, each exact object contains `name`, `required`,
  `nullable`, `type` (string, integer, boolean), `integer_min`,
  `integer_max`, `enum`, and `reference_set`. Required means field is
  present, not necessarily non-null; null is separately allowed only when
  nullable. Integers need explicit inclusive min/max within signed 64-bit
  range; both bound fields must be null for other types. Enum is null or a
  nonempty typed, nonduplicated value list. Allowed null is independent of
  enum membership. Reference set is null or its explicit name, and the
  field must have the same type. The ID field must be required, non-null,
  integer or nonempty string. Empty strings are permitted as ordinary string
  values; they are not IDs. Distinct code-point sequences are distinct:
  no trim, case folding, Unicode normalization, rounding, or implicit null.
- `reference_sets`: array of exact `name`, `type` (string or integer),
  and `values` objects. Each value is a unique nonempty typed ID (signed
  64-bit for integer), frozen by the producer. There is no live lookup, no
  proof that the set is complete/current, no inference of unlisted relations,
  and no recognition of parent rows within the same batch unless a separate
  pre-established reference set contains them.
- `records`: complete ordered array of normalized record candidates.
  An object with unlisted keys is rejected by explicit policy. Nonobjects are
  rejected. Compare typed values exactly; a boolean is not an integer,
  decimal numbers are not integers even when mathematically whole, and
  strings that look numeric are still strings.

Duplicate checking rejects **every** occurrence of an identical valid typed
identifier, even when one occurrence has another row-level error. Missing,
null, ill-typed and empty IDs fail the appropriate declared checks rather
than selecting an arbitrary duplicate winner. Existing-ID conflict checks
occur only when the policy declares the corresponding set. An unknown,
unsupported declaration or an identifier simultaneously required in and
outside the same declared reference set is inconclusive; no row acceptance
is asserted. Other deliberately empty/limiting sets can validly reject all
supplied records. This prototype does not attempt general constraint satisfiability.

## Results and boundaries

Output has `status=evaluated` or `inconclusive` and
`evidence=offline_declaration_unverified`. Evaluated row dispositions are
`accepted` or `rejected` *under this declaration only*. The invariant is
`accepted + rejected = input`, one row result per input item. Empty batches
are explicitly empty, not proof of successful real import. Inconclusive
input has zero dispositions, with `not_evaluated=input` when the bounded
record count is known; otherwise both unknown counts are null.

Issue codes are fixed categories: invalid record shape, unknown field,
required field missing, null not allowed, type mismatch, integer bounds,
enum mismatch, missing declared reference, invalid ID, duplicate ID, existing
ID conflict and batch rejection. A row may have multiple issues; issue
counts therefore need not equal rejected-row counts. The renderer emits only
row and field ordinal references (1-based source-array order), aggregate
counts, fixed status and reason categories. It never emits input IDs, column
names, raw record values, reference-set names or user-controlled paths. Keep
the original redacted input locally to recover ordinal mapping. Counts and
patterns can still be sensitive; review before sharing.

Input caps: 2 MiB, 32 nesting levels, 150,000 parsed values, 1,000 records,
64 fields, 16 reference sets of 5,000 IDs each, 128 enum values and 4,096
characters per string/key. Integers are lexically bounded at 20 digits before
conversion; decimal tokens have bounded precision/exponents, but no decimal
field type is supported. Duplicate JSON object keys, invalid Unicode scalar
values, invalid UTF-8 and nonfinite numbers are refused before interpretation.
Output is capped at 8 MiB. The CLI accepts local bounded regular files only,
rejects final symlinks and Windows reparse points, explicit UNC/device/ADS
paths, checks opened descriptor identity/type/size, and uses nonblocking and
no-follow flags where available. This is **not** filesystem confinement;
parent-directory links, mapped drives, same-inode changes and underlying
filesystem races are not prevented by these checks. The lower-level evaluate
function expects the validated decoded representation from the bounded reader.

Exit 0 means declaration evaluated, including all-rejected data. Exit 2 means
inconclusive. Neither a zero exit nor accepted rows authorizes mutation. A
future import layer must preserve exact private source, ordered record and
schema/policy identities and verified per-criterion results, rather than
converting this synthetic summary into product pass evidence.
