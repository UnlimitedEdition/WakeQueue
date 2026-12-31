# Alpha 8 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.8; previous verified branch
checkpoint `768a1ae2b5e1b6d592b08a64ec798924e9a9dfa7`.
No production audit or stable-main merge, native release publication or
hosted Actions.

## Reviewed slices

- **#5, literal index shape:** compare two declared B-tree inventories and
  predeclared path requirements, preserving partial/unknown metadata. A
  literal match does not establish an actual valid database index, query
  planner choice, performance or migration success; no DDL advice. Initial
  independent review repeated 28/28 tests, 40,824 declarations, 729 phase
  comparisons and 23 additional controls. The narrow stdin read-error
  correction was independently rechecked: 29/29 tests and four injected
  read-error controls, no raw traceback.
- **#17, route coverage:** exact bounded declared route/role/device/locale/state
  coverage matrix; separate required, advisory and explicit exclusion policy,
  preserving known gaps and unknowns. 26/26 repeated with 673 independent
  manifests and 28,445 cells, including a real 20,000-cell CLI projection.
  This is declaration consistency, not actual route discovery, application
  behavior, permission testing or device coverage.
- **Shared ordinal result contract (#106 preparation):** bounded versioned
  envelope with explicit plan digest, required flags, separate execution,
  criterion and declared validity, and safe ordinal output. A hash binds
  the declared plan, not authenticity; demo results cannot resolve non-demo
  criteria. Private projection downgrades claimed verified validity and
  requires explicitly supplied context, never fabricating commit or digests.
  Independent review: 2,880 wire combinations, 27,000 aggregate combinations,
  five registry/hash/privacy controls, 99 valid combinations in one native
  import. Registry-only revision adds two fixed declaration labels, not
  dynamic registration; 27/27 tests repeated. The fixed local projection
  harness exercises five real CLI controls with fictional input, including
  producer-claimed verified pass/failure, absent, blocked and demo cases.
  Independent integrated review exercised 198 actual native projections and
  three private-projection refusals; no evidence trust or queue mutation.
  No automatic mapping of existing adapter reports is asserted; it requires
  its own reviewed producer mapping. No queue writes, network or tool
  execution from report contents.

## Integrated Linux gate

Rust 1.85.0, locked offline Cargo, Python standard library and local Chromium.
A full final gate was run after tightening bridge assertions to require the
exact eight native fields and types, and sanitize projection errors.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 146 | 0 | 0 |
| Python | 601 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| Native result projection | 5 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **895** | **0** | **0** |

The earlier gate interrupted by loss of the cloud connection is not counted.
Independent oracle counts are separate. Format, lint, catalog, release build,
CLI smoke and source distribution listing passed. Local release binary
SHA-256:
`80f776ce1423ea00f0ac08d5f688e63eca0064480d5497f0457b4fe6af3a455d`.

The development register has 37 partial and 76 planned items; none is marked
fully verified. Native Windows evidence is still limited to alpha.2; the
PowerShell gate was reviewed but not executed on Windows for this version.
A shared reference envelope is not a full integration platform. Actual
collectors, per-adapter mapping, independent provenance, live isolated
database/HTTP verification, production safety and release acceptance remain
unverified.
