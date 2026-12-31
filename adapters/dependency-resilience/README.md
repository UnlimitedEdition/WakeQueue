# Synthetic dependency-condition and fallback declaration comparison

Partial WakeQueue roadmap **#15**. This standalone Python 3.10+
standard-library reference compares an independently frozen fictional
dependency scenario and expected fallback/application result with separately
supplied fictional observations. No dependency is contacted, no actual
outage or fault is injected, no timeout is measured, no request is sent,
no commands, authentication, database, payment, retry, circuit breaker,
backoff, or external service is used. This is not a product resilience
collector, load test, API side-effect check, field-validation checker or
release gate. Only synthetic declarations are accepted; the source label
is not authenticated.

```sh
python3 -B resilience_check.py < fixtures/hand-declared.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means valid declarations were compared, including mismatches and
uncertainty; exit 1 malformed/unavailable/over-limit input or output
failure; exit 2 unsupported arguments. All reports have
`verification: "offline_unverified_input"` and `gate: "indeterminate"`.
No result proves a dependency or application is operationally resilient.

## Frozen manifest v1

Top-level fields exactly `schema_version: 1`, `plan`, `plan_sha256`,
and `observations`. The plan must be independently supplied before
fictional observation declarations. It has exactly `source: "synthetic"`
and `cases`. Each case has `ordinal` (one-based position in this plan),
`dependency_id` (opaque alias), `scenario` (one of the configured
scenario labels below), `expected_fallback`, `expected_outcome`, and
`expected_status`. Dependency aliases may recur in different fictional
cases; the case ordinal, alias and plan digest identify the declaration,
not actual dependency identity or an authenticated response.

The expected fallback marker is explicitly chosen from `none`,
`cached_result`, `alternate_result`, `defer_work`, `controlled_error`.
Expected application outcome is independently chosen from `normal_success`,
`degraded_success`, `deferred`, `controlled_error`. There is **no**
automatically inferred fallback policy or recommended result for a fault
classification. A cache label does not establish freshness, correctness or
safe fallback. A deferred marker does not prove a queue or retry exists.
The expected status is explicit null (not configured, no criterion) or an
exact integer 200–599, not a success/error-range wildcard. The literal HTTP
code and declared outcome are separate comparisons; a matching status does
not establish a meaningful business result.

`plan_sha256` is lowercase SHA-256 hex of canonical
`{"schema_version":1,"plan":<validated plan>}`, encoded by
`json.dumps(...,sort_keys=True,separators=(",",":"),ensure_ascii=True)`
as ASCII bytes without trailing newline. It binds all explicit plan fields
and array order, not result authenticity, actual fault conditions or
semantic policy identity. A producer can fabricate a plan and hash.
Retain the exact independently maintained private mapping to case ordinals.

### Observations

An observation has exactly `ordinal`, `dependency_id`, `plan_sha256`,
`upstream`, `fallback`, and `result`. Every submitted observation must
have a valid unique plan ordinal and structurally consistent component
declarations, even if its claimed correlation is wrong. A missing
observation or a validly shaped observation with different alias/digest
attributes no observed condition or behavior. It cannot cause a matching
or failed downstream criterion under an unrelated expected setup.

Each component carries explicit capture state: `recorded`, `blocked`,
`not_run`, `collection_timeout`, `cancelled`. Non-recorded capture
requires its observed fields to be null. In particular,
`collection_timeout` does not imply a timeout of the dependency or a
known application response. Recorded fields may themselves be unknown.

Upstream component exactly `capture`, `event`, `status`,
`payload_validity`. A recorded event is `unavailable`, `timeout`,
`response`, or null. Non-response events, including a recorded unknown
event, have null status and payload validity. A response event has null
or exact integer 100–599 status, and payload validity null or one of
`valid`, `invalid`, `unknown`. This is a supplied assertion about a
synthetic result, not body parsing or validation. No raw response body,
URL, actual traffic or timing is needed or accepted.

Classify the recorded declaration using this narrow deterministic rule:

| Supplied upstream declaration | Configured scenario |
| --- | --- |
| unavailable event | unavailable |
| timeout event | timeout |
| response 2xx with explicitly valid payload | successful_response |
| response 2xx with explicitly invalid payload | invalid_success_payload |
| response 429 | rate_limited |
| other response 4xx | upstream_client_error |
| response 5xx | upstream_server_error |

Null status/event, unknown or null 2xx validity, a literal 1xx interim
status, 3xx redirect, and missing/non-recorded collection are indeterminate;
there is no configured scenario for these declarations. Do not follow a
redirect, infer 204 payload validity, inspect a body, assume all 4xx are
permanent/all 5xx transient, or prescribe any retry. For 4xx/5xx the
classification uses the declared status, not the provided body-validity
label. The status bounds and the classification labels are not inputs
to real fault injection.

Fallback component exactly `capture`, `marker` (one of the configured
fallback enum labels or null). Final result component exactly `capture`,
`outcome`, `status` (one of the configured application outcome labels
or null, and independent literal integer 100–599 or null status).
A non-recorded component cannot carry observed values. A literal
observed 1xx code on the supplied final response declaration differs
from an expected 2xx–5xx code, but is not evidence of an actual final
network response. An expected null status is not configured, even if
an observed literal is supplied.

## Comparison and attribution

Only after exact alias/plan correlation and a known observed upstream
classification matching the configured scenario may the fallback,
application outcome and optional literal response status be independently
compared. A known different classification is a **setup discrepancy**, not
a failed fallback or a real resilience defect; dependent comparisons are
`not_evaluated` (configured-null status is not applicable). If setup is
unknown, dependent behavior is likewise not attributed. A matching setup
is a matching declaration, not a verified outage or injected failure.

When the declared setup matches, compare each configured behavior
criterion independently: known equal marker/code matches, known unequal
mismatches, missing/null/uncaptured value remains unknown. A known fallback
or outcome mismatch remains visible despite other unknown components.
A status match with a different outcome marker is not successful
application behavior under the chosen contract. Status is compared
literally, never used to infer outcome or the appropriateness of a
fallback. A null expected status has no configured criterion; it does not
create an unknown status or requirement on its own.

Each case's verdict is `setup_discrepancy`, `behavior_discrepancy`,
`indeterminate`, or `no_declared_discrepancy`. Report evaluation is
partial unless the setup matched and all configured behavioral criteria
are known; complete comparisons can include known mismatches. Aggregate
`issues_declared` preserves a setup or behavior discrepancy even when
another dimension is unresolved, with setup vs behavior case counts
**separate**. Otherwise incomplete coverage gives `indeterminate`;
complete comparison with no known discrepancy gives
`no_declared_issues`. These labels refer only to the fictional
declarations and never open a release gate.

Public output contains only case ordinals, fixed scenario/marker/capture
labels, comparison states, Boolean configured-status flags, counts and
fixed reason codes. It does not reproduce the original dependency alias,
plan digest, HTTP code, payload value, raw diagnostic, input data or
paths. In a mismatched/unknown setup, observed behavior markers are
not echoed as attributed findings. Counts and positions may still reveal
private structure; retain the private input to reproduce comparisons.

## Bounds and tests

Single bounded UTF-8 JSON stdin, 1 MiB original bytes, 16 levels,
100,000 JSON values, 256 expected cases and observations, integer
literals at most 20 digits prior to conversion, opaque identifiers
up to 80 restricted ASCII characters (no consecutive dots/trailing dot).
SHA declaration must be exactly 64 lowercase hex. Boolean ordinals or
statuses, floats/exponents/nonfinite numbers, duplicate JSON keys,
unknown fields, contradictory capture states and unknown enumerations
invalidate input. Separate 1 MiB serialized-output cap, fixed read
and malformed-input diagnostics. No path dereferencing, dynamic
execution, or actual runner/sandbox is provided.

The independent hand-declared fixture has 20 fictional cases: seven
explicit known scenario/behavior matches, setup discrepancy and
uncertain setups (including 204 with unknown payload validity,
collection timeout, redirect, interim and missing status), known fallback
mismatch with unknown result, status/outcome mismatch independence,
unconfigured final status, unrelated/missing observations and incomplete
fallback with known outcome mismatch. Tests cover exact status boundaries
199/200/299/300/399/400/428/429/430/499/500/599, capture contradictions,
digest/ordinal binding, required exact markers, privacy canaries and
bounded CLI behavior. The fixture builder never calls the evaluator or
any service. Remaining #15 work requires independently authorized
isolated failure injection, real scenario capture, measured response,
and actual resilience/recovery semantics; none is claimed here.
