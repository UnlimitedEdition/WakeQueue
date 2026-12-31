# Alpha 13 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.13; previous verified
GitHub checkpoint `875f3a2f978bf44da44c2a4de896a5bc610fb1bb`;
local parent `ab11f5d5186d7085d71702b8e5f9630110d53e9f` shares the same
source tree `cf625d454949c547f330b24f9ad6d7dd2e8e461a`.

## Reviewed slices

- **#13:** synthetic declared replay response, effect attribution and
  successful-result stability evaluated independently under explicit
  frozen correlation. Distinct attributed effect IDs count as declared
  effects, not independently observed real duplicates; repeated identical
  records are deduplicated and conflicting IDs remain uncertain.
  Known differences survive incomplete evidence; timeout/cancellation
  does not establish missing or successful effects. Independent review
  repeated 25/25 tests and 25,920 response/stability/correlation plus
  804 effect attribution controls. No actual replay, payment, database,
  concurrency or execution.

The previous published alpha.12 branch was independently fetched in a
clean source checkout. A complete local gate with separate target cache
passed again (1,209/1,209); the different default build path produced a
different normal release binary digest, which is not a bitwise reproducible
build claim. Separate runs are not added to the current gate.

- **#24:** explicit synthetic ordered workflow composition over predeclared
  common envelopes. Exact correlation before attribution, required and
  ancestor coverage separate, known chronology contradictions and source
  demonstration outcome labels remain visible alongside unknowns.
  Independent review repeated 28/28 tests and 2,600 generated declarations:
  2,063 valid, 537 expected duplicate-correlated chronology refusals; 9,451
  steps, 7,965 edges and 2,547 correlated observations. Actual maximum
  synthetic graph accepted and over-limit/non-demo controls rejected.
  No actual workflow execution, real behavior, criteria verification,
  authenticated source or native projection claim.


- **Actual paired benchmark (separate from the synthetic reference):**
  exact stable main and alpha.12 source built in the cloud with Rust 1.85;
  same fixture generator and input bytes, output bytes identical for
  1, 100 and 1,000 tasks. Five warmups and 30 alternating fresh-process
  samples per binary per size. Median processing times remain close;
  tails varied on the shared host. Raw measurements and digests in
  [the benchmark record](benchmarks/alpha12-paired.json) and method in
  [performance](performance.md). A portable manual paired harness and
  eight deterministic unit tests are included; initial test mock
  intercepted a platform metadata helper, replaced by direct host
  identity access before the corrected focused suite passed; a later review added explicit direct API bounds and
input/binary drift checks outside timings. Neither
  the actual timings nor count of independent oracle cases contributes
  to the normal integrated test count. No causal performance or
  throughput guarantee.

- **#28:** exact graph arithmetic on supplied synthetic directed
  multigraphs, computable only when normalized entry/exit and reachability
  requirements hold. Unknown/unavailable graph/policy states stay distinct.
  Independent review repeated 34/34 tests, 85,219 graph oracles and 4,536
  aggregate combinations, plus actual CLI privacy controls. No actual
  source parsing, runtime paths, termination or code quality proof.
- **#74:** directional structural inclusion of explicitly declared flat
  request and response domains (old requests ⊆ new, new responses ⊆ old).
  Partial metadata remains uncertain; known incompatibility retained.
  Independent review repeated 29/29 tests, 13,122 typed object inclusion
  comparisons, 441 partial-state pairs, 1,089 endpoint and 1,024 status
  permutations, plus strict CLI controls. No real client, OpenAPI
  parsing, network, authentication or release certification.
- **#39:** separate synthetic descriptive performance-series reference.
  Exact medians, nearest-rank p95, declared comparable context, warmups,
  sample completeness, zero/relative spread rules and absolute deltas.
  18 new tests independently repeated with 6,575 manifests (15,601
  series, 9,026 comparisons), plus 14 malformed refusals. Null or
  contradictory identity, insufficient observations and high descriptive
  range do not establish performance direction. No causal speedup,
  significance, statistical confidence, benchmark ancestry or actual
  benchmark claim from this module.

- **#15:** synthetic upstream scenario setup, fallback and final outcome
  comparisons; captured timeout is not a recorded upstream timeout.
  Exact literal response classification, complete versus unknown
  capture, and independently known mismatch separate from setup
  discrepancy. Independent review repeated 21/21 tests, 34,540 valid
  synthetic manifests and 28 malformed controls, actual cap checks
  included. No actual fault injection, network, circuit breaker,
  retry, payment, execution or real service resilience claim.


## Integrated Linux gate

Rust 1.85.0, locked offline Cargo, Python standard library and local Chromium.
One complete final gate after all independently reviewed slices and native
performance import integration:

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 209 | 0 | 0 |
| Python (including eight benchmark-harness unit tests) | 1,016 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| Native result projection | 6 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **1,374** | **0** | **0** |

Separate integrated native performance CLI review exercised 16 additional
controls, including renamed private digests, zero/noise, exact bounds and
fixed errors. The corrected portable benchmark harness additionally passed
14 independent deliberate-input/binary drift and direct API boundary
controls. None of these repeated/oracle controls, actual benchmark timings
or the prior clean-source gate is added to the total.

Format, strict lint, catalog/index validation, release build, smoke and the
353-entry source package listing passed. Local normal release binary SHA-256:
`3f32de32c36f9bbdd18e4355db10008ea8c6f12a9eaff1fcaf0686b95aa5b45b`.

Catalog: 54 partially implemented and 59 planned, zero fully verified.
Actual native Windows controls remain limited to alpha.10. No hosted
Actions, stable-main merge, production access, actual external API or
workflow tests, verified performance regression claim or release approval.
