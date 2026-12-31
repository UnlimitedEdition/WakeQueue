# W1.1 / W2 offline preparation evidence

Date: 2026-12-31. Development preview: 0.2.0-alpha.2.
Prior reviewed preview: `a4af3e0a6f4d7f84ef687f7ef0a49113ea9f747b`.

## Added scope

- Read-only comparison of two bounded CheckRun declarations: seven context
  mismatch categories, including exact required/optional case maps. The local
  command emits no submitted context values and cannot prove comparability,
  name a winner or open a verified gate. Item 87 remains partial.
- Offline PostgreSQL projection evaluator: duplicate-index candidate signatures,
  declared zero-scan windows, restricted plan records, repeated request/query
  correlation. Strict, bounded input and ordinal-only public output; no live
  collection or SQL. Items 1, 2, 92 partial.
- Offline API snapshot comparator: correlates complete frozen plan/fixture
  identity, independent before/after snapshots, declared response and side
  effects. HTTP 200 alone is insufficient. Items 9, 94 partial.
- All 113 catalog IDs remain present; 14 partial, 99 planned, none marked fully
  verified. This development branch does not alter the stable main branch.

## Review findings and closure

1. Initial SQL projection echoed syntactically valid input identifiers; replaced
   with ordinal references and checked all identifier categories. Empty query
   event series now remains unknown rather than fabricating zero measurements.
   Exact decimal/rational threshold comparison prevents boundary error such as
   0.14 × 50 = 7. Hardened regular-file opening and bounded number tokens;
   separately reviewed and tested.
2. API comparator initially bound captures only to a starting fixture, and a
   wrong baseline could induce an unjustified product failure. Now every capture
   is correlated with the full frozen plan and fixture (not authenticated by
   these fingerprints); incorrect baseline is inconclusive before dependent
   checks. Removed raw identifiers and digests from output, bounded file input.
   Both reproduced issues closed in independent re-review.
3. Context comparison reviewed independently including all 128 combinations
   of its seven mismatch flags; no metadata leakage or trust escalation.
   Native CLI tests exercise both invalid input sides and absence of artifacts.
4. **Retained unsuccessful gate:** first full integration gate failed on the
   Chromium keyboard filechooser event timeout. Investigation reproduced
   19/30 successful and 11/30 timed-out runs while Enter, trusted button click
   and input click had actually occurred. A subscription race in the test
   harness was isolated: arm the native filechooser observer at page creation,
   then await the event with the keyboard activation and assert exactly one
   event for the expected file input. No app source, timeout, skip or retry
   changed. Fixed reproduction 30/30, and five separately run complete browser
   suites 45/45. Independent review of the test diff confirmed unchanged
   application code and stronger real keyboard/filechooser assertions, then
   ran two additional complete suites (18/18, no skips). The entire local gate was then rerun; the earlier failure is
   not removed from the review record.

## Integrated local rerun

Rust 1.85.0 on Linux x86_64, locked Cargo offline; trusted local Chromium profile.
No Actions. The reported test counters include suite parents where Node counts
them; repeated and adversarial reviewer runs are additional, not double-counted.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust unit/integration | 75 | 0 | 0 |
| Offline PostgreSQL projection | 40 | 0 | 0 |
| Offline API snapshots | 41 | 0 | 0 |
| Existing Python local tests | 27 | 0 | 0 |
| Existing browser suite | 15 | 0 | 0 |
| Corrected check-browser suite | 9 | 0 | 0 |
| Independent release CLI conformance | 98 | 0 | 0 |
| Viewer parser/controller/compatibility | 21 | 0 | 0 |
| **Total on this complete rerun** | **326** | **0** | **0** |

Formatting, strict lint, release build, legacy demo report, catalog validation
and package listing passed. Local Linux release binary SHA-256:
`5bd5be2097efaaca99a26c053d9071fd64a4bbf0cefd60af850fa8e81908eb38`.

## Active laboratory boundary

OS capability probes established a limited private user/mount/PID/network
namespace, private data, read-only fixture/runtime, no ambient/effective/
permitted/inheritable/bounding capabilities, and resource-limited trusted
canary process execution. IP loopback setup and AF_UNIX listening sockets are
blocked by the managed environment (operation not permitted). No bypass or
escalation was used. Hence the actual HTTP/PostgreSQL server vertical W2
demonstrator remains blocked; no production or external plugin execution.
A separately scoped trusted single-user local database investigation may
exercise native PostgreSQL SQL in isolation but cannot establish HTTP,
database-authentication or concurrent tenant isolation. It is not included
in this report's test totals.

Windows cross-compiled alpha.2 using Rust 1.101 and the pinned msvcrt
LLVM-MinGW 20261215 artifact, whose SHA-256 matched the official release
metadata. Initial Zig-based link attempts failed due to missing import
libraries; the alternative build succeeded. Windows executable SHA-256:
`5367d5d7072b9f816fc3d45f4e78319214f3dad5816a2ecfdc47683cd83a6d43`.
Native Windows execution remains pending at the time of this checkpoint.
Build is unsigned and internal QA only. No paid tools, credentials or
production connections were used.
