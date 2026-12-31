# Alpha 3 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.3. The stable main
release is unchanged; this is not a full implementation of the 113-item plan.

## Scope and review

- #102: offline imported dependency graph with actual representative closed
  cycle paths, missing references and inconsistent declared completion,
  deterministic dependency/ready ordinals, no command or task execution.
  Independent reference checks covered 110,592 small graph combinations
  and a 1,000-node cycle. No result can open the verified gate.
- #23: narrow static locale dictionary parity, duplicates, simple named-brace
  placeholders and declared fallback. Unsupported dialect or unknown values
  remain unknown. Not language quality or a real application traversal.
  Review exercised 31 extra adversarial cases and 97,656 placeholder grammar
  examples; explicit bounded integer parsing was added and re-reviewed.
- #77: Cargo.lock v3/v4 declared graph projection, ordinal transitions and
  reachability. Source, checksums and graph dependencies are supplied values,
  not authenticated packages or actually selected features/targets. Independent
  review covered 19 extra cases, then sanitized CLI argument errors and checked
  the hardened implementation.
- #30: LCOV declared-source accounting with separate line, branch and legacy
  function metrics; no percentage for missing or incomplete metrics.
  Independent review covered 41 extra controls, including offsetting per-source
  totals. No underlying instrumentation or real coverage measurement.
- #57/#58: exact declared money/discount policy using integer minor units,
  explicit rounding and tax/coupon rules. Independent Decimal oracle exercised
  80,160 rounding examples and 12,000 declared scenarios. No inferred tax law,
  provider, actual payment or real commerce audit.

All these reference modules are partial implementations; none implies that a
full roadmap item, deployment, compliance or verified runtime test is complete.
Input and output contracts, limits and local tests are documented in
[adapters](../adapters/README.md) and [dependency-graph](dependency-graph.md).
Stage W2 remains blocked for real HTTP/PostgreSQL server measurements.

## Native synthetic DB observation

The separate native PostgreSQL 17.12 investigation verified official Debian
package fingerprints and archive checks before private extraction; there was
no system install or service registration. A resource-bounded, non-root,
network-denied single-user process initialized an ephemeral synthetic database
and counted **3** initial fixture rows. A second isolated attempt's authorization
negative control did not meet expectations in single-user context, and the
harness stopped. This mode is not a suitable proof of authenticated client
authorization, concurrency or RLS isolation. There was no RLS pass, actual API
request, production vulnerability finding, query performance result or SQL
collector claim. Both private data instances were removed; read-only
independent review corroborated the staged package hashes and absence of
remaining database markers, without rerunning the process or inspecting live
systems. No server listener or production access was used. The #91 laboratory
item remains partial, not passed. AF_UNIX/IP listening remains blocked and was
not circumvented.

## Integrated local quality gate

Linux x86_64, Rust 1.85.0 locked/offline, trusted local Chromium, Python 3.12.
No hosted workflow. Separate reviewer repetitions/oracles above are not added to
integrated test counts.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust unit/integration | 92 | 0 | 0 |
| PostgreSQL offline projection | 40 | 0 | 0 |
| API synthetic snapshots | 41 | 0 | 0 |
| Locale dictionary parity | 27 | 0 | 0 |
| Cargo lock-graph projection | 24 | 0 | 0 |
| LCOV projection | 35 | 0 | 0 |
| Declared pricing policy | 23 | 0 | 0 |
| Existing Python integration/lab | 27 | 0 | 0 |
| Original and new browser suites (Node reported counters) | 24 | 0 | 0 |
| Independent release CLI conformance | 98 | 0 | 0 |
| Viewer parser/controller/CLI compatibility | 21 | 0 | 0 |
| **Total** | **452** | **0** | **0** |

Formatter, strict Clippy, catalog validation, release build, report smoke and
distribution file listing passed. Local Linux alpha.3 release binary SHA-256:
`2f3a2175e999255f0798ce061e6344120b02bafacace52b1cbeb336eb72ed52e`.
Native Windows alpha.3 is not tested. Current register: 21 partial, 92 planned,
zero fully verified items. No paid or hosted services, production changes, or
automatic release gate promotion.
