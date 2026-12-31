# Alpha 4 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.4. Prior remote development
checkpoint `8f80cbe0e44aa1110243a8c97b1cdf6c0ae991d5` (alpha.3).
No stable main merge, release tag, paid provider or hosted workflow.

## Added and reviewed scope

- **#89** — declared freshness using explicit frozen dependency and current
  artifact digests. Known mismatch remains stale even when other dependencies
  are unknown, null is not evidence of equality, unknown scope or missing
  references cannot become fresh. Original evidence is not mutated; no real
  filesystem/Git digest calculation or automatic wake. Independent review:
  15 existing tests, four additional controls including 1,152 two-reference
  and 27 aggregate combinations, plus the bounded 10,000-reference case.
  Integrated CLI review checked both declared stale and unknown, malformed
  input, constant diagnostics and no queue access or raw digest output.
- **#25** — synthetic exact advisory-list matcher. Stale/future lists and
  missing/partial coverage are inconclusive where no exact association is
  established. No current advisory feed, version-range evaluation, real
  vulnerability scanner, exploit, or assurance that a package is secure.
  25 owner tests and 81 independent adversarial synthetic controls.
- **#96** — declared calendar arithmetic with explicit recurrence and local
  ZoneInfo policies. 22 owner tests, 25 independently calculated synthetic
  examples and eight extra reviewer controls (including half-hour folds and a
  skipped calendar day). Missing time-zone data or unsupported policy is
  blocked/indeterminate; no actual job was scheduled. Local time-zone database
  provenance/version is not independently frozen.
- Updated [native Windows evidence for alpha.2](native-windows-alpha2.md):
  96/98 passed, 0 failed, 2 platform skips, actual exit 2. The alpha.2 test
  package was not installed over v0.1, and this does not verify alpha.4 Windows.

The alpha.3 remote tree was also fetched in a fresh checkout and its complete
452-counter local gate repeated successfully. Separate Rust stable 1.101
test run: 92 passed. A check of 80 relative documentation links found zero
missing target files on that clean checkout. These are additional results,
not part of the following table.

## Integrated local quality gate (alpha.4)

Linux x86_64, Rust 1.85.0, locked/offline build after toolchain preparation,
trusted local Chromium, Python standard library.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust unit/integration | 109 | 0 | 0 |
| Six previously reviewed offline adapters | 190 | 0 | 0 |
| Exact advisory matcher | 25 | 0 | 0 |
| Calendar evaluator | 22 | 0 | 0 |
| Existing Python integration/lab | 27 | 0 | 0 |
| Browser suites (Node reported counters) | 24 | 0 | 0 |
| Independent release CLI conformance | 98 | 0 | 0 |
| Viewer parser/controller/CLI compatibility | 21 | 0 | 0 |
| **Total** | **516** | **0** | **0** |

Formatter, strict Clippy, development catalog validation, release build, report
smoke and package listing passed. Binary SHA-256:
`83f448cf16a63d6e16a0d3c0828ea55247dfcc2cfc316a7752bfb53a9f3cbe78`.
No hosted Actions jobs. No verified external gate or actual live audit.

Catalog: **23 partial, 90 planned**. The full active HTTP/PostgreSQL server
laboratory remains blocked by the current permitted execution environment.
Single-user native DB observation is limited to the isolated initial fixture;
authorization/HTTP/concurrency remain unverified and no retry was attempted
after the unsupported negative control. This is not a finding about any
production application.
