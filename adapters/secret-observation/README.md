# Fictional canary observation accounting (offline preparation)

Partial roadmap **26**. A narrow standard-library Python 3.10+ exercise in
**fictional secret-exposure observation semantics and redaction**, not a
secret scanner or an actual exposure assessment. It evaluates explicitly
supplied lists of invented control markers under a fixed fictional policy.
The source kind is the required producer declaration `synthetic`; that label
is not attestation. The only accepted marker syntax is reserved for this
exercise. It is not a pattern for any real credential or provider token.

**Do not supply real credentials, source files, logs or captured product
material.** The reference accepts no source text, raw log fields, file paths,
provider secret patterns, credential validation, repository/history scan,
network or external service. It does not find secrets, verify whether a
marker was actually present in an artifact, establish which real surfaces
are public, or authorize distribution. All results distinguish fictional
policy cases and retain `real_secret_scan=not_performed`,
`actual_exposure_assessment=not_established`,
`verification=offline_unverified_input`, `gate=indeterminate`.

```sh
python3 -I -B -S canary_observations.py < fixtures/synthetic.json
python3 -B -m unittest discover -s tests -v
```

The wholly invented fixture has four catalog controls, ten expected fictional
surfaces (seven required), nine declared observations and ten listed marker
occurrences. Four fictional policy-violation occurrences across three surfaces
refer to two distinct catalog controls; three of these occurrences are on
required surfaces. Two listed public markers and one private-fixture marker
are not violations under this fictional policy. One marker has unknown type,
one unknown surface policy and one is not listed in the supplied catalog.
There are missing, blocked, not-run and partial capture declarations as well
as complete lists. The aggregate is a partial-or-unknown declaration, with
known fictional violations preserved. None is a real secret or exposure
finding.

## Version 1 input

All keys are required, including keys permitting an explicit JSON null.
Unknown fields and duplicate JSON members are rejected. See the complete
[synthetic fixture](fixtures/synthetic.json).

- Root: `schema_version: 1`, `source_kind: "synthetic"`, `canaries`,
  `expected_surfaces`, `observations`.
- Catalog entry: `id` (opaque private alias), `token` (exact invented
  marker), `kind` (`restricted_canary`, `public_canary`, `unknown`).
  A marker must be exactly the reserved artificial prefix
  `WQ-FICT-CANARY-` followed by twelve uppercase ASCII letters/digits.
  Literal comparison is exact and case sensitive. This vocabulary is only
  for the synthetic exercise; it has no relationship to actual secret
  formats. The aliases and marker values must be individually unique
  in the supplied catalog; a duplicate with a different type rejects
  the declaration rather than letting either override the other.
- Expected surface entry: `id`, `kind` (`client_bundle`, `repo_snapshot`,
  `runtime_log`, `private_fixture`, `unknown`), `required` (true/false).
  These are fictional location labels, not discovery or a real access
  policy. Expected IDs are unique; at least one expected surface must be
  declared, but it may consist entirely of optional surfaces.
- Observation entry: `surface_id` (one exact expected alias), `capture` and
  `tokens`. `capture` is `complete`, `partial`, `unknown`, `blocked` or
  `not_run`; `tokens` is null or an ordered array of the reserved fictional
  marker syntax only. Complete requires an explicit list, possibly empty.
  Partial and unknown capture may supply a list or null. Blocked and not-run
  must have null lists. An absent observation is `missing`, not a fabricated
  skip or empty capture. Observations cannot introduce undeclared surfaces or
  duplicate a surface. A repeated marker in a list denotes another supplied
  **occurrence**, not another distinct catalog marker.

Aliases are 1–80 canonical lowercase ASCII letter/digit/dot/underscore/hyphen
characters starting with a letter/digit, excluding `..` and trailing dot.
Alias values and marker strings are never interpreted as paths, URLs,
commands, identities of real users, or genuine credentials. Catalog type,
surface kind and capture completeness are assertions from the producer;
there is no independent validation of actual classification or capture. A
marker not in the catalog remains unknown even if its invented spelling is
well-formed.

## Fixed fictional policy and declaration accounting

| Occurrence classification | Restricted meaning |
|---|---|
| `fictional_policy_violation` | A catalog restricted canary is listed on a declared fictional client bundle, repository snapshot or runtime log surface. |
| `declared_public_canary` | The supplied catalog explicitly declares this invented marker public. |
| `declared_private_fixture_canary` | A restricted canary is listed on the specially defined private synthetic fixture surface; this is not real-world permission. |
| `unknown_surface_policy` | A known restricted canary is listed, but its fictional surface kind is unknown. |
| `unknown_canary_type` | The matching catalog entry's classification is unknown. |
| `unlisted_fictional_canary` | A supplied marker has valid fictional spelling but no matching catalog entry. |

No substring matching or heuristic scanner occurs, and the reserved marker
syntax rules only validate this narrow fixture format. A catalog declaration
of public/private does not verify that real-world data are public or private.
An unknown surface remains uncertain even if all its listed markers are
public or its list is empty. Unknown catalog classification is never treated
as a safe public marker. Each occurrence outputs the 1-based ordinal in
its surface list and, if found, the 1-based catalog ordinal.

Per surface, `coverage_uncertain` is true for any capture other than complete,
unknown surface kind or at least one unknown occurrence classification.
`fictional_violation_declared` takes precedence when there is at least one
known fictional violation, even with partial capture or other unknowns.
Without a known violation, an uncertain declaration is `indeterminate`;
otherwise it is `no_fictional_violation_listed`, **not** a security pass.
An explicitly complete empty list means only that the producer supplied no
listed markers for that fictional surface. An empty catalog adds no claim of
completeness to a real scan. A missing/blocked/not-run/partial observation
never becomes an inferred clean result.

The report has separate all-surfaces and required-surfaces projections.
Known optional violations remain visible even if required-only declarations
have no listed violation. Each projection contains the exact supplied
occurrence counts, unique known fictional violating-control count, capture
counts and per-surface statuses. Repeated observations of the same restricted
control do not inflate the unique control count. `complete_declaration`
coverage means every included fictional surface has a complete capture,
known surface type and classifiable listed markers; it can include fictional
violations. `partial_or_unknown_declaration` retains any uncertainty. If there
are no declared required surfaces, the required projection explicitly says
`no_required_surfaces_declared`, with coverage `not_established`; it is not a
required-scope pass. The ordinal rows stay in expected order, independent of
the submitted observation ordering.

## Privacy and bounds

The output contains only fixed status/policy labels, counts, flags and
ordinals referring to the private input. It never reproduces marker values,
IDs, hashes, locations, paths, URLs, raw logs, source text or argument/parser
messages. This is a limited redacted projection, not anonymity: counts and
ordinal mappings can still convey structure. Keep the original declaration
private and review before sharing.

The CLI reads one bounded stdin JSON document; no paths from input are opened.
Limit 1 MiB original UTF-8 JSON, 24 value levels, 100,000 parsed values and
20 integer digits. Reject invalid UTF-8, unknown keys, duplicate members,
floating-point/exponent/nonfinite numeric literals, invalid field types and
all marker strings outside the reserved fictional syntax. At most 1,000
catalog entries, 256 expected surfaces/observations, 1,024 marker occurrences
per surface and 10,000 total. Maximum output 2 MiB. Invalid/oversized input
gets a fixed reason and no result rows. Exit 0 indicates a valid comparison
of supplied fictional declarations (including disagreement/uncertainty);
exit 1 invalid/unavailable/over-limit input; exit 2 unsupported arguments.
No exit implies scan coverage or actual security.

Full item 26 still requires a separately authorized and isolated collector,
real source/distribution/history coverage, verified detector policy, false
positive/negative and sensitive-evidence handling, confirmation and
appropriate handling of actual exposures. None of those is implemented here.
