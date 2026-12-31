# Declared route coverage matrix (offline preparation)

Partial roadmap item 17. Standard-library Python 3.10+ compares an
explicit **declared** route/role/device/locale/state universe, a test
planning matrix, and a declaration of capture occurrences. It does not
discover routes, read framework code, navigate, collect evidence, execute
authentication or authorization checks, resolve role permissions, test
devices, inspect localization, or run a browser or network request.

This differs from responsive and browser-observation evaluators: it asks
which declared combinations are planned and recorded, not what a page
looked like or which events it produced. A recorded cell is a producer's
claim of an occurrence. It is not a test assertion or a verified success.

```sh
python3 -I -B -S route_coverage.py < fixtures/positive.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means valid input was evaluated, including discrepancies and unknowns.
Exit 1 means invalid/unsupported/unavailable/over-limit input. Exit 2 means
unsupported CLI arguments. Every report retains verification
`unverified_input` and gate `indeterminate`, regardless of verdict.

## Version 1 manifest

All objects have exactly the fields described. Unknown keys and duplicate
JSON members are invalid. Optional exclusion reason is represented by null.
See [fixtures](fixtures/) for complete examples.

- Top level: `schema_version: 1`, `source` (`synthetic` or
  `recorded_declaration`), `universe`, `matrix`, `observations`.
  Source is a producer declaration, not attestation.
- Universe: `completeness` and five nonempty unique opaque ID arrays:
  `route`, `role`, `device`, `locale`, `state`. These are logical
  coverage labels, not URL, browser/device, permission or locale validation.
  Identifiers are exact and case sensitive within each axis; an ID may
  happen to recur in another independent axis. The evaluated cell universe
  is the full Cartesian product of these arrays; no listed combination is
  silently omitted. A producer must choose the finite axes that reflect
  its intended test scope. Unlisted real routes/states/roles/devices/
  locales remain outside the evaluator's knowledge.
- Matrix: `completeness`, `cells` array. Each cell has exactly
  `route_id`, `role_id`, `device_id`, `locale_id`, `state_id`,
  `policy` (`required`, `advisory`, `excluded`) and
  `exclusion_reason`. The exact combination must exist in the universe;
  each combination occurs at most once. Required/advisory reason must be
  null. Excluded reason must be one of `not_applicable`,
  `outside_declared_scope`, `unsupported_configuration`, `deferred`,
  `covered_by_other_plan`. Those labels are explicit producer decisions
  and do not establish inaccessibility or coverage elsewhere. Deferred
  and covered_by_other_plan are not counted as recorded in this matrix.
  For an entirely excluded declared route, every cell of that route
  must be explicitly excluded.
- Observations: `completeness`, `cells` array. Each has the same five
  key fields and `capture` (`recorded`, `blocked`, `not_run`).
  Duplicate or out-of-universe keys reject input. No actual capture file,
  browser trace, network request or permission result is accepted as
  proof by this comparator. Observation arrays are declarations, one per
  combination, not an event stream.
- Each of the three completeness fields is independently
  `declared_complete`, `declared_partial` or `unknown`. Completeness
  applies to the declared finite scope, not to the real application.
  Any partial/unknown completeness declaration adds global uncertainty
  even when all currently listed combinations have records.

## Cell interpretation and report

| Matrix policy | Observation | Cell state / comparison |
| --- | --- | --- |
| Required/advisory | Recorded | `declared_recorded` / covered declaration |
| Required/advisory | Blocked or not_run | `capture_blocked` or `capture_not_run` / known declared coverage gap |
| Required/advisory | No record; capture list declared complete | `capture_missing` / gap in declared coverage |
| Required/advisory | No record; capture completeness partial/unknown | `capture_unknown` / unknown |
| Excluded | No record | `excluded` / explicit exclusion |
| Excluded | Any capture record | `excluded_observation` / plan–capture discrepancy, not recorded coverage |
| No policy row; matrix declared complete | Any or no record | `policy_missing` / plan gap |
| No policy row; matrix partial/unknown | Any or no record | `policy_unknown` / policy unknown |

The reported capture label is independently preserved in every cell.
An observation without a policy is counted separately but never counted
as covered. Exclusions and their reasons are counted separately from
required/advisory coverage. Neither a gap nor an exclusion is evidence
that a real route or authorization check failed or succeeded.

Overall `verdict` summarizes all cells and global uncertainty: gap =
fail; otherwise unknown = indeterminate; otherwise pass means only that
there are no discrepancies or unknowns in the declared comparison.
A required cell's known gap determines `required_verdict=fail`; otherwise
required unknown cells, undeclared policies (which might hide required
cells), any excluded-observation discrepancy, or a global uncertainty
make required verdict indeterminate. An advisory-only known gap may leave
the required verdict pass when scope is otherwise determinate. A matrix
with zero declared required cells always carries global uncertainty;
all-excluded and advisory-only plans cannot pass. `evaluation=complete`
means no overall unknowns within the stated comparison; known gaps may
remain and required scope can remain indeterminate because of a known
policy discrepancy. This is deliberately not an approval gate.

Output includes the exact evaluated matrix in private one-based **axis
ordinals**, with a cell ordinal in Cartesian order (state varies fastest).
Matrix/observation array order cannot alter output; registry order defines
the ordinal lookup. Each cell includes only policy, exclusion reason,
capture label, coverage state and comparison result. Aggregate totals,
policy/capture/state/exclusion counts, required/advisory counts and
per-axis ordinal summaries are exact. The denominator is the declared
finite universe, not the number of actual routes, tests or permissions.
In axis summaries, `excluded` counts exclusion policy rows, including
those with contradictory observations; `declared_recorded` counts only
included policy rows with a recorded declaration. `gap` and `unknown`
count cell states, not global unknowns. `required_scope_unknown_count`
counts global uncertainty, undeclared policies and excluded-observation
discrepancies independent of known required gaps. No conversion to shared
check evidence or merging into a verified gate is performed.

## Privacy, bounds and examples

Output uses fixed codes, enum values, counts, and ordinal-only axis/cell
references. It copies no raw route/role/device/locale/state IDs, URLs, file
paths, error messages or exception text. Hold the private input to correlate
ordinals. Count structure can still reveal product structure; review before
sharing or publishing.

Limits: 8 MiB UTF-8 JSON input, 16 value levels, 500,000 JSON values,
20-digit integers, no float/exponent/non-finite literals. Up to 512
declared route IDs and 64 per other axis; every axis nonempty; at most
20,000 Cartesian cells and at most 20,000 records in either cell array.
Identifiers at most 80 safe ASCII characters with no '..' or trailing dot.
Maximum output 8 MiB. Limits are independent; an input satisfying record
counts must still meet the byte/structure bounds. Malformed/unsupported
input receives a fixed reason and indeterminate verdicts, not a zero-gap
success. No file/path dereferencing or dynamic code from input.

The positive fixture explicitly classifies and records a 32-cell
synthetic universe, with exclusion reasons. The negative fixture includes
missing policy, missing capture, blocked/not-run and observation on an
excluded cell. The partial fixture preserves known blocks/discrepancies
but distinguishes unspecified policy/capture coverage from declared-complete
gaps. Full roadmap item 17 needs discovered and authenticated route inventories,
independently collected execution evidence, exact route/state/role and
device/locale verification, and review against actual project behavior.
