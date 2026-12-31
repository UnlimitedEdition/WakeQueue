# Alpha 7 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.7; prior verified
development checkpoint `1c10394b2d6e6aac3a9e43e0fad658754a0e2759`.
No stable-main merge, release publication, production audit or hosted Actions.

## Reviewed slices

- **#65, schema/documentation drift:** compare two declared, normalized
  inventories. Known comparable differences are retained; an incomplete
  listing does not prove that a table, column or constraint was removed.
  Explicit unknown attributes and mismatched scopes remain inconclusive.
  23 owner tests repeated independently, plus 3,408 independent combinations
  and controls. No database catalog collection, SQL execution, RLS test or
  guarantee that normalization is correct.
- **#21, console and link observations:** exact declared route/state/occurrence
  matrix and explicit category policies classify reported normal, expected,
  issue and unknown outcomes. Missing, blocked, incomplete and unmapped reports
  do not establish success; known issues remain visible. 27 owner tests
  repeated independently, plus 4,644 category combinations and controls.
  No browser launch, URL request, real application coverage or observed
  production result.
- **#109, aggregate budget:** bounded, ordered replay of reserve, settle and
  release declarations. Known valid usage is accounted, unknown dimensions
  retain unresolved holds and lock subsequent admission; invalid terminal
  transitions cannot release another hold. 20 owner Rust tests; independent
  oracle of 8,197 manifests covering 39,139 ordered transitions, and eight
  malformed input rejection controls. These are synthetic state-machine
  exercises, not measurement, concurrency, real billing, or permission to
  execute a task. Native CLI uses the same bounded file import path and
  redacts input/parser errors. Independent integrated CLI review: help,
  three valid and thirteen invalid controls, source/fixture identity and no
  queue/input mutation. Aggregated amounts are not anonymized.

## Integrated Linux gate

Rust 1.85.0, locked offline Cargo, Python standard library and local Chromium.
One full gate completed:

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 146 | 0 | 0 |
| Python | 519 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **808** | **0** | **0** |

Independent oracle cases are not added to this count. Format, strict lint,
catalog validation, release build, CLI smoke and source package listing
passed. Local release executable SHA-256:
`f860bb936b980657f670f5ba9fc55befec05552972cae6e831b3cf5269eea2cb`.

The 113-item register now has 35 partial and 78 planned items. No item is
represented as fully verified. Native Windows evidence remains limited to
alpha.2; active isolated PostgreSQL/HTTP evidence, complete permission
coverage, a shared adapter result/provenance contract and real collection,
cross-platform verification and release readiness remain open.
