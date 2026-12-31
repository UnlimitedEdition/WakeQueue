# W0/W1 development evidence — initial import preview

Date: 2026-12-31. Baseline: `a5f9e9cea2e18b7d76463cb0933381b9b39d5ad2`.
Development branch only; no production change or release tag.

## Implemented boundary

- **W0:** catalog and ownership, 113 unique IDs; architecture decision, gates,
  hard prerequisite versus collaboration links. Independent review accepted.
- **W1 import slice:** strict object-only CheckRun v1 schema/parser, bounded
  regular-file loading, separate case execution, criterion and declared evidence
  validity; expected versus observed case accounting; summary-only redaction;
  unverified external import and independent indeterminate gate. Separate local
  CheckSummary viewer. Existing queue data contracts were not changed.
- Partial development items: 79, 81, 84, 85, 87, 89, 105, 106, 107.
  Full item acceptance remains open. In particular, no runtime execution
  isolation, trusted attestation, full requirement ledger, stale dependency graph
  or verified cross-run comparability is provided by this slice.

## Review and corrections

1. Independent review reproduced six positional JSON object alternatives
   accepted by the initial Serde parser and five object-form enum alternatives
   accepted despite a string-only schema. Fixed through explicit structural
   preflight followed by typed parsing of original bytes; independently repeated.
2. Four inconsistent summary count/verdict combinations accepted by the initial
   viewer were rejected after adding necessary bounds and cardinality checks;
   declared PASS never promotes trust.
3. The file boundary was hardened to reject final symlinks and nonregular files
   (Unix no-follow/nonblocking plus same device/inode); Windows rejects explicit
   UNC/device/verbatim and final reparse points by source-level review. This does
   not confine parent links or mapped/mounted filesystems.
4. Error output was restricted to a constant string; syntactically valid private
   identifiers and digests were withheld from the public aggregate.
5. Documentation, examples, source package and offline viewer include lists were
   reviewed and synchronized. The CI gate remains manual and local.

## Local integrated quality gate

Rust 1.85.0, locked dependencies, Linux x86_64, offline Cargo after toolchain and
dependency preparation. Browser: Chromium 143.0.7499.0 with Playwright 1.62.1,
trusted local HTML, no observed external page requests. No GitHub Actions.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust unit/integration (including 34 prior regression cases) | 64 | 0 | 0 |
| Existing Python archive/adapter and laboratory checks | 27 | 0 | 0 |
| Existing browser suite (Node counters) | 15 | 0 | 0 |
| New real browser suite (Node counters, including suite parent) | 9 | 0 | 0 |
| Independent CLI conformance, release binary | 98 | 0 | 0 |
| Viewer parser/controller and CLI compatibility | 21 | 0 | 0 |
| **Total reported test counters** | **234** | **0** | **0** |

Formatter, strict Clippy, frozen catalog validation, release build, report smoke
and distribution file listing also passed. Browser checks sampled 11 viewport
widths from 320 to 3840 CSS px, keyboard and errors. Separate independent
contract probes evaluated 3,220 synthetic schema/parser cases with zero
discrepancies and 15,625 combinations of five small summary counts and verdicts
with zero discrepancies against the considered reference model. These
additional probes are not counted in the 234 suite counters.

Release binary SHA-256 (local Linux build):
`1e9adf96e36c43da0c3b2af77d5fffdfbb20066282b5c1a0bdc79dd5cb62eec7`.
This identifies bytes, not a cryptographic assertion of publisher identity.
Scope excludes native Windows source-preview execution, other OS/device profiles,
production checks, verified external evidence and paid/provider calls. The 113
item catalog must not be interpreted as 113 implemented features.
