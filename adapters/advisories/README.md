# Synthetic exact advisory matching (offline preparation)

Scope: a limited part of roadmap **25**, offline comparison of explicitly
declared locked packages with an explicitly supplied **synthetic** advisory
snapshot. Python 3.10+ standard library only. No advisory feed, registry,
actual repository discovery, dependency installation, package execution,
exploit content, network calls, production access, or secret access.

This is **not** an actual vulnerability scanner, an OSV/RustSec integration,
a range solver, a current advisory database, or a proof of package safety.
The field `source_kind: "synthetic"` is a required caller declaration,
not independently authenticated provenance. Only invented data is provided.
All matches are exact literal associations inside the supplied data.

```sh
python3 -B advisory_match.py < fixtures/synthetic-current.json
python3 -B -m unittest discover -s tests -v
```

The supplied fixture has five locked packages, two advisory rows and three
affected exact-version declarations. At the explicitly chosen time and age
boundary it reports two packages with exact matches, one with no exact match
in the supplied list, and two with unknown coverage. Its evaluation is
partial and its independent gate remains indeterminate. No real advisory
or package is being represented by these invented examples.

## Version 1 input

See [synthetic fixture](fixtures/synthetic-current.json) for the complete
object. All fields are required and unknown fields are rejected.

- Manifest: `schema_version: 1`, `as_of` (controlled UTC timestamp),
  `max_snapshot_age_seconds` (explicit nonnegative integer 0–31,622,400),
  `snapshot` and `lock`.
- Snapshot: `schema_version: 1`, `source_kind: "synthetic"`,
  `captured_at` (controlled UTC timestamp), `coverage` list, and
  `advisories` list. Empty coverage/advisories are accepted as declarations,
  not as evidence that packages are safe.
- Coverage entries: `ecosystem`, `claim` equal to
  `declared_complete` or `declared_partial`. A complete claim means
  only that the producer *declares* complete coverage of the listed exact
  snapshot data for that ecosystem. It is unverified. An absent row is
  undeclared coverage, not complete coverage. Never infer coverage from
  ecosystem name, network, registry, or presence of an advisory.
- Advisory entries: private `id`, `ecosystem`, nonempty `affected`
  array of objects with `name` and nonempty `versions`. Versions are
  individual exact literal tokens, not affected-version ranges. An advisory
  can specify multiple names and exact versions; a package match is one
  advisory ordinal regardless of the number of other versions it lists.
- Lock: `schema_version: 1` and nonempty `packages` list. Every entry is
  exactly `ecosystem`, `name`, `version`. Package identities are
  unique literal tuples. Multiple versions of one name are independent
  entries; no source or dependency graph is inferred.

Identifiers are bounded ASCII tokens: ecosystem 1–40 lowercase characters,
advisory ID 1–80 alphanumeric/underscore/hyphen/dot characters, package
name and version 1–128 characters. Names can include a single scoped
`@scope/name` form. Versions allow common exact-token punctuation
(`.`, `_`, `+`, `!`, `-`) but reject wildcards, comparator/range
operators, whitespace and path separators. Identifiers cannot contain
`..` or a trailing dot. These restrictions are a safe bounded wire subset,
not validation against a particular ecosystem's rules. Equality is exact,
including case, build notation and punctuation. Do not normalize names or
versions, infer SemVer/Python ranges, compare versions by precedence, or
assume that a literal token is meaningful to the actual ecosystem.

Duplicate object members, duplicate advisory IDs, duplicate coverage
ecosystems, repeated names in one advisory, duplicate versions in one
affected name, and duplicate locked identities reject the manifest. A
duplicate declaration does not increase match counts. Different advisories
may legitimately declare the same exact affected tuple; their ordinals
remain distinct. Strict parsing rejects invalid UTF-8/JSON, numeric floats,
exponent literals, booleans in integer fields and unsupported versions.

## Temporal interpretation and statuses

All times must be real UTC calendar seconds in `YYYY-MM-DDTHH:MM:SSZ`
format. There is no wall-clock sampling, timezone conversion or default
freshness rule. The age limit belongs to this supplied snapshot policy,
not a universal recommendation.

- If `captured_at > as_of`, the snapshot is **future**.
- Otherwise age is the exact difference in seconds; age less than or equal
  to the declared limit is **fresh**, and greater age is **stale**.

The report records literal matches for every locked tuple, even when a
snapshot is stale/future or coverage is missing. In those situations the
match counts and advisory ordinals are merely *declarations from the
supplied snapshot*, not claims that those advisories were valid/current at
the requested time. No positive or negative present-day conclusion follows
from stale/future data. For each locked package, the primary status is:

| Status | Meaning |
|---|---|
| `exact_match_in_supplied_snapshot` | Fresh snapshot, at least one exact literal tuple match; positive association retained even if coverage is undeclared or partial. |
| `no_exact_match_in_supplied_snapshot` | Fresh snapshot, no literal match, producer declares complete coverage. Not a security conclusion. |
| `unknown_partial_coverage` | Fresh snapshot, no literal match, producer declares only partial coverage. |
| `unknown_missing_ecosystem_coverage` | Fresh snapshot, no literal match, coverage is undeclared. |
| `unknown_stale_snapshot` | Snapshot too old for the declared limit, regardless of exact matches. |
| `unknown_future_snapshot` | Snapshot later than the chosen as-of time, regardless of exact matches. |

`evaluation=complete` means no package received an unknown status *under
this restricted literal comparison*. It is not a verified complete advisory
database. Unknowns make the report partial. No report has a security pass
verdict. Every valid or invalid report keeps
`verification=offline_unverified_input` and `gate=indeterminate`.
The CLI exits 0 when a manifest was evaluated (including matches,
unknowns, stale and future snapshots), 1 for invalid input, and 2 for usage
errors. Do not use exit 0 as a release or security gate.

## Output, bounds and privacy

The shareable projection contains only fixed enums/categories, counts,
one-based package and advisory ordinals, snapshot state and the fixed trust
labels. It does **not** copy raw package names, versions, ecosystems, advisory
identifiers, dates, source descriptions, URLs, filesystem paths, argument
strings or diagnostics. Input tokens may nevertheless be sensitive and the
counts/ordinals may describe private project structure. Review before
sharing; keep original inputs private. Ordinals refer to the private input
order, not stable or authenticated IDs. `declared_match_count` counts
package-advisory pairs; `declared_matched_package_count` counts distinct
locked packages with at least one literal association. These may include
stale/future snapshot matches and must not be treated as confirmed current
vulnerabilities.

The importer reads one bounded stdin stream only. It does not open paths
from JSON, execute commands or save output. Bounds are 1 MiB original bytes,
24 levels/150,000 JSON values, 20 integer digits, 5,000 locked packages,
2,500 advisories, 100 coverage ecosystems, 100 affected names per advisory,
100 versions per affected name, and 50,000 affected exact-version references
overall; output capped at 2 MiB. A bounded invalid-input report with fixed
reason code replaces malformed or unsupported input. It never prints the
parser's raw text.

Full item 25 still requires independently authenticated, maintained advisory
sources, verified freshness and coverage, ecosystem-specific identity and
version-range semantics, actual lock/target/feature extraction, provenance
and review of real findings. No automatically declared safe state, action
on a package, external update or live scan is implemented. A later
WakeQueue bridge must bind input/criteria/environment provenance without
converting these imported assertions into independently verified evidence.
