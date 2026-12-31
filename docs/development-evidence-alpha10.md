# Alpha 10 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.10; prior verified GitHub
checkpoint `005a74413e8c6355c850744e2f51c74f50c2eace`; equivalent local
parent `8f79e5ea3e98304f43a088ffcb73a4339e661064` shares the identical
source tree `16857c33a8348045df74b1f67ce1ce2b56589814`. Different Git
commit metadata do not imply identical commit objects.

## Reviewed slices

- **#7:** declared transaction and lock-wait chronology, exact and
  lower-bound elapsed time, explicit unknown carry-in/end states and
  threshold semantics. 26/26 owner tests repeated; independent 280 endpoint/
  threshold, 12,696 waiter/sample chronology and 4,140 blocker/reference
  declarations. Actual maximum-size synthetic CLI control and one
  out-of-limit rejection. No real DB access, monitoring, blocker root-cause
  or deadlock diagnosis.
- **#37:** affected-history human review advisory composing the actual
  existing policy, declared freshness and graph functions. Exact supplied
  snapshots and ordinal bindings tie claims to original bytes, not authentic
  provenance. Base policy remains unchanged; retry review requires the actual
  Retry state plus known linked mismatch, resolved scope, graph readiness,
  review date and known prior usage. Independent 19/19 tests, 18,000 policy
  and 3,000 date/tie combinations; three example snapshot digests checked.
  No scheduling, execution, durable wake identity or spending authority.
  Independent integrated CLI review covered 59 additional controls on all
  four files, including exact byte binding, fixed errors and no queue writes.


- **#21 explicit producer mapping:** two ordinal criteria per independently
  declared browser case, separating known issues from incomplete evidence.
  Three inconsistent diagnostic-detail cases were independently found in
  earlier attempts; reworked necessary category/case/omitted-capacity
  checks and retained regression fixtures. The first three mapper drafts
  are not integrated; final v4 was independently approved: 26/26 owner
  tests, 482 actual fictional source-generated declarations (105 capped,
  2,400 cases), independent replay of all three earlier contradictions,
  and 24 native CLI projections (88 expected criteria). Only necessary
  consistency bounds are checked, not exhaustive recovery of omitted
  diagnostic details, origin authentication or real browser evidence.
  No automatic adapter execution; all mapped and native projections
  remain unverified and cannot open a gate.

## Integrated Linux gate

Rust 1.85.0, locked offline Cargo, Python standard library and local Chromium.
All counters from one complete final gate after v4 mapping integration.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 168 | 0 | 0 |
| Python | 737 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| Native result projection | 5 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **1,053** | **0** | **0** |

Independent oracle cases and preliminary reruns are separate. Format, lint,
catalog and evidence-index consistency, release build, smoke and 280-entry
source package listing passed. Local normal release binary SHA-256:
`80b6df4ab68e9876e822ba2c8ff038b14e8cc45b0fad58fee9f0e0a8ad69bd40`.

Catalog: 42 partially implemented, 71 planned, zero fully verified. No
production requests, hosted Actions, spending or stable-main merge. The native
Windows evidence is still limited to alpha.2. Real collection, isolated live
DB/HTTP tests, verified provenance and release readiness remain open.
