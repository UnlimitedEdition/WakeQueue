# Offline data-purpose reference inventory

Partial roadmap **#66**. This standalone Python 3.10+ standard-library
evaluator checks the completeness and consistency of caller-declared
documentation references for a data-field inventory. It does not
discover or classify actual data, read databases, inspect documents or
code, invoke handlers, perform export, erasure or retention, make
network requests, determine lawful basis, or assess legal compliance.
Roadmap #67 and #68 require separate evidence of export and
retention/erasure behavior. This module only checks declared mappings,
not whether any cited policy or handler actually exists or works.

```sh
python3 -B data_purpose.py < fixtures/synthetic.json
python3 -B data_purpose.py < fixtures/malformed.json
python3 -B -m unittest discover -s tests -v
```

The invented fixture has seven field aliases: three declared-complete,
two with mapping gaps, two unknown. Three fields and four slots contain
uncertainty (including a field with both gaps and uncertainty). Three
fields have a caller-declared personal category, three non-personal and
one unknown; these are synthetic category labels, not discovered data.
The controls include a required empty slot, a wrong-kind reference,
missing references in a complete registry, a missing reference in a
partial registry, unknown expectation, explicit optional/N/A and known
reference in an incomplete listing. The builder emits this fixture to
stdout; it reads no actual schema or documentation.

## Manifest v1

Exactly six root keys: `schema_version` integer 1, `source`
(`synthetic` or `recorded_redacted`), `scope_id`, `inventory`,
`purposes`, and `controls`. Every collection has exactly
`scope_id`, `coverage`, and `entries`. Scope IDs must match; they
are producer-assigned aliases for the same population and documentation
scope, not verified identity. Coverage is complete, partial or unknown.
Complete is the producer's assertion that all relevant members of this
collection are listed. Partial may omit members; unknown must have an
empty list. Complete empty is not proof of an empty real system.

- `inventory.entries`: field records with `id`, `category` and
  `slots`. Field aliases are distinct inside this collection.
  Category is deliberately only `declared_personal`,
  `declared_non_personal`, or `unknown`, chosen by the caller.
  No category is inferred from a field name and no obligations are
  inferred from any category.
- `purposes.entries`: distinct opaque IDs of declared purpose
  documentation. No purpose description, lawful-basis claim or actual
  document contents belong here.
- `controls.entries`: distinct records with `id` and `kind`.
  The kind is `retention`, `export`, `erasure`, or `unknown`.
  These are only declared documentation-reference types, not proof of
  the existence or execution of a rule, endpoint or handler. An
  unknown kind remains unresolved even if its alias is listed.

Purpose and control aliases are separate namespaces. Field aliases
are independent. A listed control in the wrong declared lifecycle
kind does not resolve a reference of another kind. An alias common
to a purpose and a control is not ambiguous; the slot chooses the
namespace. No relationship is inferred from alias spelling.

Every field's slots object has exactly `purpose`, `retention`,
`export` and `erasure` entries. Each slot has exactly:

- `expectation`: required, optional, not_applicable, or unknown,
  the owner's explicit reference-documentation expectation, not a
  determination of law or actual operational requirements.
- `coverage`: complete, partial, or unknown, specifically for this
  slot's declared reference list.
- `references`: distinct opaque IDs in the corresponding namespace.
  Unknown requires an empty array. not_applicable requires complete
  coverage and an explicitly empty list; contradictory declarations
  are inconclusive. A truly optional slot may be empty, or list
  optional but still expected-to-resolve references. Unknown
  expectation does not make a slot automatically mapped.

## Evaluation policy

For each reference, a listed ID in the expected registry and with the
correct kind is resolved, a listed control of another known kind is
wrong_kind, a missing ID in a complete registry is absent, and a missing
ID in a partial/unknown registry or a listed control with unknown kind
is unknown. Known references can resolve against partial registries
without establishing complete registry coverage. Resolution means
literal agreement between supplied aliases and types, **not**
validation of a document, implementation, or handler effect.

For each slot:

- gap: required and complete reference list empty, or at least one
  absent/wrong-kind reference. A dangling reference is a declared
  inconsistency irrespective of optional/unknown expectation.
- unknown: no known gap, but unknown expectation, incomplete slot
  list, or unknown reference resolution.
- not_applicable: explicit N/A declaration with known empty list.
- optional_empty: explicit optional declaration with known empty list.
- mapped: known required/optional expectation, complete nonempty
  reference list, every reference resolved.

Gap and uncertainty codes remain separate, including when one slot has
both or gap occurs alongside an unknown sibling. A field's state is gap
when any slot has a known gap; otherwise unknown when category or any
slot is uncertain; otherwise declared_complete. Explicit optional and
N/A contribute declared coverage but are not mapped references, nor
permission to omit an actual required business or legal control.
Category does not supply a missing expectation. Aggregate
`fields_with_uncertainty` and `slots_with_uncertainty` may overlap
known gaps. All per-slot dispositions and declared counts remain visible.

`complete_declared_references` means a nonempty field inventory,
complete listings of all three collections, and no categorized
uncertainties. Known gaps can still exist in this complete **declared
assessment**. It is neither a successful audit nor a legal conclusion.
Incomplete listings, unknown categories/expectations/references or no
fields give partial coverage; an empty inventory is never reported as
complete. Every result has evidence `offline_manifest_unverified`,
whole_scope_verdict not_established, and all discovery/classification/
handler/legal verification flags false. Exit 0 means the supplied
declaration was evaluated (even if it has gaps); exit 2 means invalid
or incompatible input. This is not native verified WakeQueue evidence.

Future work requires independently collected actual inventories,
documented policy review, actual handler/business outcomes and
appropriate authorized isolated runtime checks. This reference
comparison cannot establish data processing necessity, lawful basis,
retention reasonableness, actual rights fulfillment or legal compliance.

## Privacy and bounded transport

One stdin document, no path argument or file discovery. Strict UTF-8
JSON, 2 MiB; maximum depth 24 and 100,000 values; at most 512 fields,
1,024 purpose IDs, 1,536 control IDs, 32 references per slot and
8,192 total references. Unknown fields, duplicate JSON keys/IDs/list
references, malformed declarations, noninteger/nonfinite JSON numbers,
and integer tokens beyond three digits are refused. Output cap 8 MiB.
Failed input reads receive fixed diagnostics, not original exceptions.
Lower-level functions expect the bounded parser's representation.

Opaque caller-redacted IDs contain 1–80 ASCII characters, starting
with a letter, limited to letters/digits/period/underscore/colon/
hyphen. Never supply actual personal data, subject identifiers, field
names, purpose text, SQL, policy text, handler code, paths or secrets.
Only fixed categories, expectation/coverage/status/reason codes,
ordinal references and aggregate counts are output. Field and registry
ordinals are one-based in sorted private alias order, and reference
ordinals local to a slot; no original mapping is emitted. The private
input allows local reconstruction. Categories, structure and counts
may themselves be sensitive; review before publishing even a summary.
