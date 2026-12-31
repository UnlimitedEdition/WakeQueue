# Synthetic distribution notice inventory (offline preparation)

Scope: a small portion of roadmap **31**. Compare an explicitly supplied
intended component inventory with an explicitly supplied notice inventory
using exact identities, a caller-declared notice requirement, literal
license-token declarations and optional declared notice digests. All
example data is fictional. Python 3.10+ standard library only.

This is **not legal advice, an SPDX validator, a license obligations
engine, evidence that a notice file exists, a redistribution approval,
or a verified software/asset inventory**. It does not read a repository,
archive, lockfile, notice file, supplier website, or source path; resolve
licenses; alter notices; install packages; contact an external system; or
verify the authenticity, ownership, contents, validity, or completeness of
any declaration. An actual distribution decision requires its own review.

```sh
python3 -I -B -S notice_inventory.py < fixtures/synthetic.json
python3 -B -m unittest discover -s tests -v
```

The supplied fixture has 11 intended components and 11 notice records.
The declared policy marks eight components required, two not required and
one unknown. Three required digest declarations match; one required
record is not listed in the producer's declared-complete notice inventory;
one required digest is unknown; one required identity conflicts, one is
ambiguous and one has unknown metadata. The remaining three have a
not-required or unknown policy. This is a partial comparison and does not
make a legal finding about the fictional components.

## Version 1 wire contract

All object fields are required; an optional value is represented by JSON
`null`, not by omitting the key. All unknown keys and duplicate JSON
members are rejected. See [the fixture](fixtures/synthetic.json) for the
complete input object.

- Top-level `schema_version: 1`, `source_kind: "synthetic"`, `inventory`,
  `notices`. The source kind is a caller declaration, not attestation.
- `inventory`: `schema_version: 1`, `completeness`, `components` array.
- `notices`: `schema_version: 1`, `completeness`, `records` array.
- Each completeness is `declared_complete`, `declared_partial` or
  `unknown`. This is the producer's claim about the supplied list,
  not measured coverage of the real distribution.
- Both component and notice records carry `name`, `version`, `supplier`,
  `source`, `asset_kind`. Only name/version are mandatory non-null.
  Exact, case-sensitive ASCII name/version tokens are 1–128 characters
  (names can have a single `@scope/name` form); version tokens may include
  `.`, `_`, `+`, `!`, `-` but not range operators or whitespace. No
  normalization, ecosystem interpretation or actual package validation.
  `supplier` and `source` are opaque printable-ASCII declarations of up
  to 160 and 256 characters respectively. Source strings are not opened,
  even if they look like a path or URL. `asset_kind` is null or one of
  `library`, `source_code`, `font`, `image`, `audio`, `video`,
  `documentation`, `data`, `tool`, `other`.
- Component records also contain `license_expression` (null or bounded
  1–256 character printable-ASCII declaration), `license_choice` (null or
  single bounded SPDX-like token), `notice_required` (true / false / null).
  This requirement is supplied by the producer; it is independent of the
  license identifier and is **never inferred** from it.
- Notice records also contain `digest` (null or lowercase 64-character
  hex declaration). Digest presence is reported as declared presence only;
  there is no file/hash computation, content validation, signature, or
  completeness verification. Null is unknown, not evidence of absence.

These restrictions implement a deliberately narrow bounded wire subset.
The `(name, version)` tuple must be unique in the intended inventory; two
versions of one name are separate components. Multiple full metadata
identities for one pair are permitted in the supplied notice inventory,
but exact duplicate notice identities are invalid even if digests differ.
This model does not represent multiple notice files for the same full
identity, package source hashes, multi-supplier builds with one name and
version, or compound attribution obligations. Do not collapse such real
inventories to fit this subset and then assert completeness.

## License declaration evaluation (separate from notice policy)

A single SPDX-like token consists of an initial ASCII alphanumeric and
up to 79 following alphanumeric/dot/hyphen characters with optional final
`+`. Reserved operators and `UNKNOWN`, `NOASSERTION`, `NONE` (case
insensitive) are not identifiers. Identifier spelling and case are
preserved for exact comparison, not resolved against the SPDX catalogue.

| License status | Restricted interpretation |
|---|---|
| `single_declared` | A single token, with no choice or an exactly identical choice. |
| `explicit_choice_declared` | Between 2 and 16 distinct single tokens separated **exactly** by uppercase ` OR `, with an exactly listed explicit token chosen. |
| `ambiguous_choice` | Such an OR declaration without an explicit choice. |
| `choice_not_declared` | A supplied valid choice is not literally among the supported options. |
| `unknown_expression` | Null or one of the reserved unknown placeholders without a choice. |
| `unknown_expression_with_choice` | Unknown expression but an explicit token is claimed; no resolution. |
| `unsupported_expression` | Anything not supported above, e.g. AND/WITH, parentheses, mixed/nested expressions, noncanonical operators, repeated options or an oversized option count. A choice cannot override this unsupported interpretation. |

This is exact declaration accounting only. An option label, even one
spelled like a known license, does not establish that the producer had the
right to choose or that all obligations are met. A trailing `+` is merely
part of the token, not a legal interpretation. Malformed choices outside
the literal token subset reject input instead of being interpreted.

## Notice identity, digest and requirement interpretation

Records are grouped by the exact primary `(name, version)` pair. Optional
metadata is compared literally. Any known-known differing supplier,
source or asset-kind value is a conflict and takes precedence over unknown
metadata. A value present on only one side makes identity unknown. Two
null optional values match **as omissions in the supplied declarations**,
not as proven real-world equality. The component report includes counts
of all candidates, compatible (no known conflict) candidates and known
conflicting candidates. These counts reconcile exactly.

| `notice_identity_status` | Restricted interpretation |
|---|---|
| `matched` | Exactly one compatible record and its optional declarations match literally. The notice ordinal is included. Conflicting candidates, if any, are still counted. |
| `not_listed` | No exact primary pair in the supplied notice array. No real-world absence inferred. |
| `conflicting` | Every supplied record for the pair conflicts on known optional metadata. A partial notice inventory may still omit a matching record. |
| `ambiguous` | More than one compatible record, even if one has a full literal metadata match. No chosen record. |
| `unknown_metadata` | Exactly one compatible record, but some optional metadata is known on only one side. No chosen record. |

Digest status for matched identity: `declared_present` or `unknown`.
For all other identity statuses, `not_established`; a digest on an
ambiguous/nonmatching record does not establish that component's notice.
Each notice has its own digest status independently of component matching.

Given the explicit per-component requirement policy, the report uses:

- Unknown policy: `unknown_required_policy` irrespective of digest.
- False policy: `not_required_by_policy`; this is not a legal exemption.
- True policy with matched identity and a digest: `required_digest_declared`;
  matched null digest: `unknown_notice_digest`.
- True policy and no record for primary pair: `required_notice_missing_from_complete_declaration`
  only when its producer declares notice coverage complete; otherwise
  `unknown_notice_completeness`.
- True policy with conflicting, ambiguous, or incompletely matched metadata:
  `conflicting_notice_identity`, `ambiguous_notice_identity`, or
  `unknown_notice_metadata` respectively.

Notice records are individually classified `metadata_matched`,
`metadata_conflict`, `metadata_unknown`, `not_in_declared_inventory`
(if no primary component and declared-complete intended inventory), or
`unknown_inventory_scope` (if intended inventory coverage is partial/unknown).
`metadata_matched` describes that record's literal identity only; it does
not mean the component had a unique match. This preserves orphan and
conflicting record evidence without asserting violations or legal duties.

## Completion, output, privacy and bounds

A valid input is `evaluation=complete` only with a nonempty component
list, both completeness declarations set to complete, every component's
license declaration resolved under this limited syntax, every requirement
comparison determinate and no ambiguous/one-sided component identity.
A complete comparison **can contain a missing or conflicting required
notice, unexplained additional records, and unknown digest declarations
for notices not needed to resolve the supplied policy**. It is not a
pass verdict. Empty input inventories, incomplete coverage, unresolved
license declarations, uncertain identities, unknown policy, or unknown
required digest make comparison partial. Every report retains
`verification=offline_unverified_input`, `gate=indeterminate`, and
`redistribution_assessment=not_evaluated`.

The CLI reads one bounded stdin stream only. Exit 0 means valid declarations
were compared (including disagreements or unknowns). Exit 1 is invalid or
unavailable input/over-limit output, with fixed reason code; unsupported
arguments produce a fixed usage message and exit 2. None of these is a
release/rights decision.

All output fields are fixed labels/categories, counts, one-based component
or notice ordinals, and null. No supplier, source, artifact path, name,
version, choice, license text/token, digest, CLI value or parser exception
is copied to output. This minimizes data disclosure but does not make the
ordinal/count structure public-safe by default. Keep source declarations
private and review the report's count structure before sharing. Ordinals
refer to private input order, not authenticated IDs.

Limits: 1 MiB raw UTF-8 JSON, 24 value levels / 150,000 JSON values,
20 digits per integer, 2,000 intended components and 2,000 notice records,
16 OR alternatives and the above field-length caps, 3 MiB output. Floats,
non-finite constants, exponent literals, invalid UTF-8, malformed JSON,
unknown fields and booleans in version fields are rejected. No network,
files pointed to by declarations, external process, environment discovery
or repository mutation occurs.

Full item 31 still needs separately authenticated complete material
inventories from actual release artifacts, provenance and content/hash
verification of notices and licenses, authoritative applicable license
terms, complete SPDX semantics, asset-specific requirements, independent
licensing review and release-governance evidence. No real redistribution
approval is implemented.
