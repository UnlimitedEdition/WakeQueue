# Offline synthetic export comparison

Partial roadmap **#67 (data export)**. This standalone Python 3.10+
standard-library comparator examines an explicitly supplied synthetic
expected row/field manifest against an explicitly supplied synthetic
export observation. The program does not generate or download an export,
open an artifact, parse CSV/ZIP or other file formats, discover actual
records, access databases, execute SQL, test permissions, use the
network, or determine legal data-access rights. #66 checks declared
documentation references; #6 checks declared table counts/digests and
restore steps. This narrower module compares literal synthetic records
and field presence/typed values in one already-declared export scope.

```sh
python3 -B export_observation.py < fixtures/synthetic.json
python3 -B export_observation.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The fixture is invented. Five declared expected records and six declared
observed records have seven union aliases: four shared, one missing and
two unexpected; one record matches, six have known differences, and one
of those also has incomplete evidence. There are two matched fields, one
changed typed value, two forbidden observed fields, two missing required
fields, one missing optional expected field, one unexpected optional
presence, one unknown comparison, and two fields not value-compared
because their entire record is unexpected. The declared record count
comparison differs. The builder emits only invented manifests to stdout.

## Version 1 manifest

Exactly four root keys: `schema_version` integer 1, `source` exactly
`synthetic`, `plan`, and `observation`. No recorded production-data
source is supported, even if asserted redacted. A caller declaring
synthetic input is responsible for using entirely invented aliases and
values; the parser cannot authenticate provenance or detect every
inappropriate use of an otherwise valid scalar. Never pass real or
personal data.

The plan has `run_id`, `scope_id`, `dataset_id`, `profile_id`,
`field_policy`, and `expected`. The four IDs identify one declared
attempt, scope, logical dataset, and normalization/profile. Scope and
profile must describe the same intended record selection and field
identity mapping for both sides. The nonempty policy is an explicit
allowlist of distinct `id` + boolean `required` pairs. Required means
the field is expected present in every record under this policy, not
necessarily non-null; optional means permitted, not permission to
change presence or values relative to the declared complete expected
record. Fields outside the policy are forbidden by this synthetic
contract, not inferred to be private or illegal.

The observation is null (missing), or has exactly `capture`
(`recorded`, `blocked`, `not_run`), `identity` (the same four IDs),
`plan_sha256`, and `inventory`. Its inventory must be null when
blocked or not_run; recorded must supply the inventory. The plan digest
is 64 lowercase hexadecimal characters representing SHA-256 of the
entire structurally validated plan object serialized by sorted object
keys, unchanged array order, separators comma/colon with no whitespace,
ASCII-escaped strings, ordinary JSON literals, and no nonfinite values.
The fixture builder illustrates this encoding. The digest binds the
literal ordered policy/record/field lists, identity, coverage, expected
values and counts. Reordering arrays changes the plan identity even if
the comparison would otherwise be order-independent. This is an
association check, not a signature, authentic source attestation,
receipt validation, or verified request identity. The digest is never
returned in the report.

Both expected and recorded inventories have `coverage` (complete,
partial, or unknown), `total_count` (integer 0 through 2^63−1, or null
unknown), and `records`. Coverage describes membership-list completeness
as asserted by the producer. An unknown listing must be empty but may
carry a separately declared aggregate count. A complete list with a
non-null count must have exactly that many entries; a partial list
cannot exceed a declared total. These contradictions are invalid
declarations, not evidence of actual export failure. When total_count
is null and coverage complete, the supplied list cardinality is the
declared count basis. Otherwise count remains unknown. A numeric count
does not promote a partial list into complete membership evidence or
identify missing/extra record identities.

A record has unique opaque `id` within its inventory,
`field_coverage` (complete, partial, or unknown) and `fields`, a list
of distinct field `id`/literal `value` pairs. Unknown field coverage
must have an empty list. Required fields must occur in complete
expected records and expected fields must be in the explicit policy;
contradictory expected declarations are inconclusive. A partial
expected field list may omit required fields. The observed field list
can include fields outside the policy so that the comparator can
record a known contract difference. Values may be only null, exact
boolean, signed 64-bit integer, or invented opaque ASCII alias
(not arbitrary text). No arrays, nested values, floating point,
coercion, case normalization, timestamp parsing, row ordering, type
conversion, synthetic record generation from a schema, or raw export
format normalization is attempted. Null is a present value, not
absence and not a declaration of column nullability.

## Comparison policy

All observation data comparisons require structurally valid input,
recorded capture, exact four-ID correlation and exact plan digest.
Missing/blocked/not-run/wrong-correlation observations are
indeterminate, no table/field/count verdicts. In particular even a
forbidden field in the wrong run is **not** attributed to this plan.
An invalid structural declaration is inconclusive; no data diagnosis
is made.

The independent declared total count comparison is matched/different/
unknown, with each count's declared/complete-listing/unknown basis.
Known count differences survive partial membership evidence, but
neither count equality nor a count difference establishes which
identities are present. Raw total values are not echoed.

For the union of record identities, membership is shared when both
lists contain a record. Missing or unexpected membership is a known
declaration difference only when the opposite list is known complete;
otherwise unpaired membership is unknown. There are no fabricated
child field judgments for an absent entire observed record.

For a present observed row, an explicit field outside the allowlist
is forbidden, including on an unpaired record or a partial listing.
A required policy field absent from a complete observed field listing
is missing_required, even if source membership or some expected
properties are unknown. Incomplete observed listing does not establish
absence. For shared records, fields present at both endpoints are
matched or changed by exact type and value (e.g. Boolean true is not
integer 1). A known expected field missing from complete observed
fields is missing_expected (or missing_required if required); a
recorded allowed field missing from a complete expected listing is
unexpected_presence. Incomplete opposite field listing leaves
presence unknown. Required fields not present at either endpoint of
incomplete listings remain unknown. Optional fields absent at both
ends need no separate row; incomplete record field coverage still
remains visible. Allowed observed fields in a definitely unexpected
record are not_compared with nonexistent expected values; with
unresolved membership they are unknown. No field value verdict is
invented against an absent source record.

Per-record difference, unknown and declared_match dispositions remain
separate from membership and field findings. Known differences are
retained even when the same record has uncertainty; the separate
has_uncertainty flag and counts preserve that. A missing entire record
does not fabricate separate required-field omissions. Aggregate outcome:

- declared_difference if at least one known count, membership or
  field difference exists;
- indeterminate if incomplete evidence, unknowns or no represented
  records and no known difference;
- declared_match only for a nonempty complete declared comparison,
  with matching counts, record memberships and field presence/values.

Zero-row complete declarations still cannot establish a positive
outcome. Complete_declared_comparison means the supplied inventories
and field observations were sufficient for this literal contract, not
that the export was actually run or that rights were fulfilled. It may
contain known differences. Exit 0 indicates valid declaration evaluated
or observation unavailable/correlation mismatch; exit 2 indicates
invalid or unsupported declaration. Evidence stays
`offline_synthetic_unverified`, whole_scope_verdict not_established,
all execution/access/legal verification flags false. No native verified
WakeQueue result is implied.

## Bounded transport and privacy

One stdin UTF-8 JSON document, no path arguments or file discovery.
Input cap 2 MiB, depth 24, 100,000 values; 128 policy/row fields,
512 records per inventory, 8,192 combined field entries, 19-digit
integer tokens before conversion, 8 MiB output cap. Duplicate
keys/IDs, unknown structural fields, malformed types, unsupported
numeric literals and invalid aliases are refused. Failed input reads
return fixed diagnostic, never the original exception. Lower-level
functions expect the bounded parser's representation.

IDs and string-valued scalars are invented opaque ASCII aliases,
1–80 characters beginning with a letter, containing only letters,
digits, period, underscore, colon and hyphen. Never use real names,
record IDs, personal attributes, raw values, export filenames, SQL or
credentials. Output contains ordinal record and field aliases,
fixed categories, coverage, counts and comparison dispositions only;
no supplied identities, values, digest, raw total-count values,
filenames or input excerpts. Record ordinals are sorted across the
union of private record aliases; field ordinals across the policy and
supplied field aliases. These are local to this comparison and no
private mapping is emitted. Counts/patterns may still be sensitive;
review before publishing. Actual export execution, artifact integrity,
scope authorization, legal rights and production behavior require
independent evidence beyond this program.
