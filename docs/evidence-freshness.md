# Declared evidence freshness (offline preparation)

Partial development item 89. This evaluator compares **supplied declarations**
of frozen dependency digests against supplied current artifact digests. It does
not discover repository state, compute a hash of actual files, inspect Git,
prove the dependency scope is complete, or attest to evidence authenticity.
Original evidence is never mutated. There is no wake, test execution, scheduling,
queue update, external API or automatic remediation.

## Version 1 manifest

```json
{
  "schema_version": 1,
  "artifacts": [
    {"id": "schema", "digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
    {"id": "fixtures", "digest": null}
  ],
  "evidence": [
    {
      "id": "api-case",
      "scope": "declared",
      "dependencies": [
        {"artifact_id": "schema", "digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
        {"artifact_id": "fixtures", "digest": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
      ]
    }
  ]
}
```

See the [manifest schema](../schemas/evidence-freshness.schema.json).
`artifacts` describes the current declaration; its list may be empty.
`evidence` is a nonempty list of frozen records. `scope: "declared"` states
that the producer declares the dependency list complete; `scope: "unknown"`
means the scope is not known to be complete. An unknown scope may still list
partial known references, but can never be declared fresh. Each digest is a
required field containing a 64-character lowercase hexadecimal SHA-256 string
or explicit `null` for unknown; null does not match another null or a digest
of all zeroes. Even syntactically valid hash strings, including all zeroes,
are merely declared metadata.

Limits: 1 MiB JSON, 0–1,000 current artifacts, 1–1,000 evidence records, at
most 100 dependencies per record and 10,000 dependency references total.
Identifiers are opaque lowercase ASCII tokens at most 80 bytes, starting with
an alphanumeric character and allowing dots, underscores and hyphens thereafter,
without `..` or trailing dot. They are never file paths. Artifact and evidence
IDs each have their own namespace with unique IDs; dependencies within each
record must have unique artifact references. Exact known object fields and
leaf types are required. Duplicate JSON keys, alternate array/tagged enum forms,
invalid digests or duplicate identities reject the manifest. A dependency on
an absent artifact is accepted as a report finding, never as a match.

## Evaluation

For each dependency reference:

- `match`: both digests known and exactly equal.
- `mismatch`: both known and unequal; reason `digest_mismatch`.
- `indeterminate`: current artifact absent (`artifact_missing`), frozen digest
  unknown (`frozen_digest_unknown`), or current digest unknown
  (`current_digest_unknown`). Multiple reasons are preserved when relevant.
  A missing artifact is distinguished from an artifact present with null digest.

For each evidence record:

- `stale` if any supplied reference mismatches, even if another reference is
  unknown or the full scope is unknown. A mismatch is not hidden by uncertainty.
- `indeterminate` if no known mismatch exists but the scope is unknown,
  dependencies are empty, or any reference is indeterminate.
- `declared_fresh` only if scope is declared, at least one reference exists,
  and every supplied reference matches. This does **not** independently verify
  the evidence or demonstrate that every real dependency was listed.

All applicable fixed record reasons (`unknown_scope`, `empty_dependencies`,
`dependency_mismatch`, `dependency_indeterminate`) and per-reference reasons
remain present. Unrelated artifacts do not change a record's declared status.
At the report level stale takes precedence over indeterminate; only a nonempty
set of entirely declared-fresh records gives the declared-fresh aggregate.
Counts and individual records are preserved regardless of aggregate status.
The example gives indeterminate because `fixtures` is present but unknown.

## Output and boundaries

The fixed report contains counts, statuses, record/reference ordinal numbers
and reason codes. Artifact ordinal maps to its 1-based input list position,
evidence ordinal to the evidence list position, and reference ordinal to the
corresponding record's dependencies list position. An absent artifact has null
ordinal. Keep the original manifest private for this local mapping; ordinals
are not durable identities across reordered manifests. Neither IDs, hash values,
paths, logs nor raw parser errors are echoed. Even aggregate records can expose
project structure and should be reviewed before public sharing.

Every successful report includes `verification: "unverified_import"` and
`gate: "indeterminate"`, even when every declared dependency matches. The
status is not a general guarantee, not the independent verification status of
an existing WakeQueue attempt, and does not modify or supersede prior evidence.
A future provenance-aware evaluator requires a separate verified contract and
an explicitly authorized source of actual dependency measurements.

## Local CLI

```sh
wakequeue evidence-freshness --input examples/evidence-freshness.json
```

Exit 0 means the declaration was summarized, including stale or indeterminate
results. It does not establish fresh real evidence. Invalid input exits 1 with
a fixed sanitized diagnostic. No file or Git traversal, digest computation,
queue writes, task wake or execution occurs; only the explicit local manifest
is read with the bounded reader described in [check evidence](check-evidence.md).
