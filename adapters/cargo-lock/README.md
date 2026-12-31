# Offline Cargo.lock graph diff (W3 preparatory slice)

Scope: part of roadmap **77**, dependency lock graph changes. Requires Python
3.11+ (`tomllib` from the standard library). No Cargo command, package code,
package download, URL connection, external installation, private project
scan, or file modification. It analyzes two individually selected,
operator-provided Cargo.lock files. It is not a general package-manager
adapter, vulnerability/compatibility scanner, measured application test, or a
verified WakeQueue `CheckRun` producer. All included data is synthetic and
all input assertions, including a lockfile's source and checksum values,
remain unverified.

## Example and controls

```sh
python3 -B cargo_lock_diff.py \
  --before fixtures/before/Cargo.lock \
  --after fixtures/transitive/Cargo.lock \
  --root-name project --before-root-version 1.0.0 --after-root-version 1.0.0
python3 -B -m unittest discover -s tests -v
```

| After fixture (before: `fixtures/before/Cargo.lock`) | Outcome |
|---|---|
| `transitive/Cargo.lock` | `observed`: one uniquely inferred transitive version transition and dependent edge change; root's direct identity edges unchanged. |
| `source-change/Cargo.lock` | `observed`: one uniquely inferred transitive source transition and dependent edge change. |
| `ambiguous/Cargo.lock` | `inconclusive`: name-only reference matches multiple package identities. No guess. |
| `malformed/Cargo.lock` | `inconclusive`: malformed TOML. |
| Nonexistent `absent/Cargo.lock` | `blocked`: missing input. |
| Same before file | `observed`: no declared graph differences. Not a product pass. |

Exit code 0 means an observed structural comparison, not that the packages,
software, dependency updates or release passed. Exit code 3 means blocked or
inconclusive. CLI usage errors use exit code 2 with a fixed diagnostic, without
printing supplied argument values. Still do not put secrets in command arguments. Never use this command's exit code as a
release gate. No report is automatically saved or transmitted.

## Supported projection

- Bounded UTF-8 Cargo.lock format v3/v4 with exactly `version` and one or more
  `[[package]]` entries. Package entries accept `name`, `version`, optional
  `source`, optional `checksum`, optional `dependencies` only. Unsupported
  sections (including unused patches/legacy metadata) produce inconclusive
  rather than silently ignoring data. TOML's duplicate keys are rejected by
  the parser. Package identity is the exact `(name, version, source-or-none)`
  tuple. Supported declared sources are opaque registry/git/sparse strings;
  no URL normalization, interpretation or resolution is performed.
- Exact package names, SemVer syntax and lowercase SHA-256-shaped checksum
  metadata, not external authenticity. Optional missing checksums remain
  missing, including legitimate local packages; no claim is made that absent
  or present checksums are evidence of either safety or corruption.
- Resolve each dependency reference as `name`, `name version`, or `name
  version (source)` against the locked package set. A reference must have
  exactly one matching package identity. Missing, multiple, unsupported or
  duplicate identities/references make the affected graph inconclusive.
  Resolve every included package, even if outside the selected root, rather
  than silently accepting a partly resolved lock. A workspace requires an
  explicit local root name and its version for each input. Never infer a root
  from package order. A declared local root has no `source` field.
- Given a resolved graph, `direct` means an explicit outgoing lock edge from
  the selected root. `transitive` means reachable but not direct nor root.
  A package reachable by both kinds of path is direct. `outside_root` means
  not reachable from that root; those packages are listed separately, not
  attributed to the selected project. Traversal tolerates cycles. A lock
  graph is **not** the actual target/features/dependency-kind/build graph:
  it does not distinguish toolchain target, optional feature activation,
  development or build use solely by these dependency strings.

## Comparing identities and changes

Exact package identities are matched first. When selected root versions
change, an explicit root transition is paired only if both identities are
otherwise unmatched, preserving exact matches from either input. Afterwards
an old and new package may be labeled `inferred_unique_name_transition`
only if each is the sole remaining unmatched identity of that name. This is
an inference of correspondence, not verified package identity or intent.
If multiple unmatched same-name replacements remain, the report is
inconclusive; it includes unpaired additions/removals rather than inventing
pairs. Exact graph differences in the resolved input remain visible.

- `version_changed` and `source_changed` compare literal metadata within a
  proposed or explicit pair. `checksum_value_changed` means both checksum
  values differ and `checksum_presence_changed` means one is absent. A new
  version's checksum changing is expected; the tool never labels this as
  tampering. Exact identity with a different checksum needs separate review
  of trusted source provenance. No checksum downloads or verification occur.
- `package_added`/`package_removed` are unpaired exact identity changes.
  `scope_changed` is a change in lock reachability class, not necessarily a
  package change. `dependency_edges_changed` separately counts differences
  of each package's direct reference identities. In the transitive fixture,
  the direct dependency's edge changes because it references a new transitive
  identity, but the direct package's identity is unchanged. Thus
  `*_identity_changes.direct` remains zero while the dependency-edge change
  is visible. Root direct edge counts specifically compare old/new exact
  package identities reached directly from the chosen root. Changing the
  chosen root version or reachability does not itself mean a source changed.
- `before_ordinal` / `after_ordinal` are one-based positions of package
  tables in those respective input files. They are not name hashes or stable
  global IDs. Keep original lockfiles privately to locate entries. Category
  counts may overlap: a single transition can change version/source/checksum
  simultaneously; don't add them as numbers of distinct packages.
- `status=observed` says all declared reference identities resolved and there
  was no ambiguous replacement matching. `complete` denotes this restricted
  comparison only. A file with valid but incomplete, incorrect or forged
  metadata can still satisfy the projection's structural rules. The output
  always states `offline_unverified_input`; no verdict about actual build,
  vulnerability, compatibility, provenance or performance follows.

## Input and reporting boundary

Only explicitly named `Cargo.lock` regular input files are accepted. Limits:
2 MiB per file, 5,000 package entries, 500 references per package and 50,000
references in one input, bounded names/versions/source/checksum; 4 MiB
summary output. The only accepted TOML integer field is the lock format
version (exactly 3 or 4); oversized or invalid numeric values are rejected
by parsing or structural validation. UTF-8/TOML/metadata errors become
bounded fixed reasons.
Final symlinks/reparse points are rejected on inspection, no-follow and
nonblocking options used where supported, opened-file identity and size
rechecked. This does not sandbox the filesystem: mapped network drives,
parent links, filesystem race behavior and native Windows operation are not
verified by this prototype. Use trusted, stable local paths only; no directory
walk or remote requests are performed by the module.

The JSON summary emits fixed categories, ordinal references, small counts and
states; no package name/version/source/checksum, raw lock content or path is
echoed. Numeric lock format version is safe structural metadata, not package
version. Fixed diagnostic codes omit all input text. Aggregates and positional
references can nonetheless disclose information about a project; review before
sharing. This is an internal standalone format and cannot establish a trusted
import, complete evidence identity, or verified execution. Any later core
bridge must separately bind the private input and criteria fingerprints,
version, environment and declared case set without promoting origin or
validity claims.

## Remaining before #77 can be complete

Independent review and integration are required. General package-manager
coverage, Cargo workspace/metadata semantics beyond the declared subset,
actual feature/target/build resolution, trusted source/checksum verification,
version-to-source authority, vulnerability and compatibility checks are not
implemented. No live registry, production service or installation should be
introduced merely to demonstrate a passing offline fixture. Active execution
remains blocked until the explicit runner isolation gate is established.
