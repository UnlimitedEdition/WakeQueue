# Alpha 12 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.12; previous verified
GitHub checkpoint `cd7ac1f5d01ac8319992a4feec55a97e10f2d265`;
local parent `9e36ffdc7d414680120cf7d244818a60184134f9` shares the same
source tree `3b02b8821029d86e13a893120de943f257c53f94`.

## Reviewed slices

- **#20:** numeric contrast calculation under the W3C relative-luminance
  formula using explicitly supplied opaque sRGB pairs and declared
  thresholds. Conservative rational interval comparisons, no rounding
  up near threshold; alpha/unknown categories remain indeterminate.
  Independent review repeated 21/21 tests, 256 channel intervals,
  65,536 gray and 50,000 random RGB pairs against a decimal oracle,
  18 boundary controls and 510 alpha controls. No real page, font,
  adjacency, accessibility audit or WCAG conformance claim.

- **Native Windows alpha.10**: separate [actual offline QA](native-windows-alpha10.md)
  on the operator's machine. 96/98 frozen conformance controls passed,
  zero failed and two unavailable platform cases; exit 2 incomplete.
  14/14 additional actual read-only CLI controls passed. All internal archive
  payload digests unchanged, no outside network from the operator's computer.
  These results do not verify alpha.12 native Windows or full native CI,
  and are not added to Linux counts.

- **#10:** synthetic scalar input reference and independently declared
  expected status/error comparison. Invalid reference, typed/null/absent
  distinctions, unknown fields, exact response statuses and partial error
  omissions remain separate; known differences persist. 23/23 owner tests
  independently repeated with 57,600 scalar/policy controls and 557 capture,
  correlation and surrogate controls. No actual endpoint execution, server
  security claim, data access or authentication probe.

- **#67:** synthetic normalized export records/fields compared with an
  independently frozen plan and exact declared identifiers/digest.
  Wrong correlation blocks comparison, complete and partial inventories
  distinguish absence from unknown and independent known count differences
  remain visible. Null and absent differ; Boolean and integer differ.
  30/30 owner tests, independently repeated with 2,715 controls including
  actual maximum cardinalities. No actual export, access, personal data
  or legal data-rights claim.

- **#38:** declared review history bound to frozen context, exact scope
  digest, per-label current/stale/superseded classifications, coverage and
  approval claims separate, explicit findings/rechecks and unresolved
  blocker conflicts. Independent F repeated all 19 new Rust tests (39
  including prior check-module tests), 4,656 generated histories with
  32,782 review records and 18,808 findings, plus eight strict malformed
  controls. Claimed reviewer labels do not establish real identity or
  independence; the gate never authorizes release or establishes closure
  of actual findings.

  The integrated CLI was independently exercised with 15 additional actual
  local controls, including all-private alias replacement, exact 1 MiB
  and plus-one limits, fixed errors, no queue/input mutation and re-opened
  blocking claim visibility.

## Integrated Linux gate

Rust 1.85.0, locked offline Cargo, Python standard library and local Chromium.
One complete final gate after #38 native import integration:

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 189 | 0 | 0 |
| Python | 871 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| Native result projection | 6 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **1,209** | **0** | **0** |

Earlier/preliminary, independent oracle and separate Windows native
results are not included in this count. Format, lint, catalog/index
validation, release build, smoke and the 315-entry source package listing
passed. Local normal release binary SHA-256:
`554fd3dbe71bf678346de09bb20f729ec8948e6d75bd2bbf5f9cd5d1b094e203`.

Catalog: 48 partially implemented, 65 planned, none fully verified.
No hosted Actions, stable-main merge or production access. The native
Windows test is for alpha.10 only; actual cross-platform, database/HTTP
collector, verified identity and legal/product release requirements remain
open.
