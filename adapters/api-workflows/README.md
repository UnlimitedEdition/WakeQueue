# API snapshot comparator (W2 preparation)

Scope: partial roadmap items **9** (API response validation) and **94**
(observed side effects). Python standard library only. No server, HTTP,
database connection, credentials, real transaction, external command, or
file mutation is performed by the comparator. The deliberately fictional
fixture models insertion of one machine reading. It is independent of any
application's live schema or actual records. This preparation is **not** the
full W2 demonstrator, a PostgreSQL adapter, or a general OpenAPI validator.

## Use locally

From this directory, with a supported Python 3 installation (3.10 or later):

```sh
python3 -B api_snapshot_check.py fixtures/plan.json fixtures/pass.json
python3 -B api_snapshot_check.py fixtures/plan.json fixtures/http200-wrong-counter.json
python3 -B -m unittest discover -s tests -v
```

The first comparison passes. The second returns a failing *synthetic*
scenario even though the supplied response status is 200. Other controls:

| Evidence fixture | Expected status | Meaning |
|---|---|---|
| `pass.json` | PASS | Response schema/value and complete row delta agree with the frozen plan. |
| `http200-wrong-counter.json` | FAIL | Supplied response is correct but the synthetic inserted row has a wrong counter. |
| `http200-missing-effect.json` | FAIL | Expected inserted row absent. |
| `http200-duplicate-effect.json` | FAIL | Additional row duplicates the intended semantic effect under a new ID. |
| `http200-unintended-effect.json` | FAIL | An unrelated tenant's row changed. |
| `database-unavailable.json` | BLOCKED | Required after-snapshot explicitly unavailable; no effect verdict. |
| `not-run.json` | NOT_RUN | No observation was performed. |

These inputs are hand-constructed controls. Passing them demonstrates the
comparator's behavior on those inputs, not that an API was contacted or a
real database operated correctly. `metrics` counts only fixture observations,
not transactions executed by this program.

## Input and correlation

Both inputs are UTF-8 JSON, version 1, with a 1 MiB read ceiling, 32 nesting
levels and 25,000 JSON values, no duplicate object keys or nonfinite numbers,
strict known field sets, and at most 1,000 rows. The CLI accepts regular files
only, rejects final symlinks at metadata validation and uses no-follow and
nonblocking flags where available. It checks opened file metadata and size
again. This is not filesystem confinement; mapped drives, parent links, and
filesystem races are outside the guarantee. Select local files only.
The plan specifies a fixture/request/check ID, trusted expected HTTP success
status (200–299), strict expected object with typed fields, one target tuple
(tenant/asset/counter), an initial fixture row set, and a precise expected row
insertion. All IDs are short safe strings. Hours are integer hundredths, not
floating point. The expected body and effect must agree with the declared
target; the planned inserted row ID must not exist in the initial fixture.
See `fixtures/plan.json` for the complete v1 contract.

Each response or snapshot claims capture status, request ID, fixture SHA-256,
full plan SHA-256 and target. The fixture fingerprint is calculated over
canonical ASCII JSON of the fixture ID, scope `synthetic_fixture_full`, and
starting rows sorted by reading ID. The plan fingerprint covers the entire
validated plan (including check ID, request ID, target, expected HTTP status,
body, insert, and fixture data), with initial rows normalized the same way.
Both fingerprints must match across captured evidence, not merely the original
fixture. These are correlation fingerprints, not signatures or proof of origin.
The actual before snapshot must match the independent frozen starting rows
before reaching **either** a response or effect verdict: if the baseline is
wrong, HTTP 409 might be expected and cannot demonstrate a failed scenario.
An evaluator may report a confirmed response failure despite a subsequent
missing after-snapshot only after validating the initial fixture.
Captured observations must state their distinct source (`synthetic_api_capture`
versus `synthetic_database_capture`), and each snapshot must correctly state
its phase (`before`/`after`) and complete synthetic scope. The comparator
checks the entire observed synthetic row set, including unrelated rows.
An observed wrong target in a correlated captured row is a discrepancy; a
mismatch in the capture's target metadata cannot establish correlation and
makes that evidence indeterminate instead. A declared unavailable or not-run
capture has no data payload. The evaluator never fills a hole with expected
values or derives an after-snapshot from the API response.

## Verdicts and limits

- `PASS`: every planned comparison passed, including both independent
  synthetic snapshots and the API response. Scope is the supplied fixture only.
- `FAIL`: a correlated captured observation demonstrates an expected-value,
  schema, status, expected-effect, duplicate, or unrelated-row discrepancy.
- `BLOCKED`: a required input was explicitly unavailable; dependent analyses
  are blocked. CLI treats an unavailable evidence file as blocked.
- `NOT_RUN`: the scenario or required capture was explicitly not run.
- `INCONCLUSIVE`: malformed, uncorrelated or missing capture, wrong starting
  fixture, incomplete/mismatched scope, or unsupported evidence kind/version.
  Invalid plans instead return an operational error; they are not failures of
  the product.

Once the baseline has been validated, a confirmed discrepancy in correlated
synthetic input takes precedence over incomplete sibling evidence, but
`complete=false` and component-level statuses remain visible. An incomplete
otherwise non-failing scenario is never a pass. An invalid or unavailable
before snapshot blocks response and effect conclusions.
Malformed evidence files produce indeterminate verdicts. Duplicate row IDs
in a captured final state count as observed discrepancies; duplicate IDs in
the initial fixture invalidate the baseline. Comparing whole snapshots cannot
attribute incidental concurrent effects to one causal request; the fixture
must have a single controlled writer to support attribution. No inference is
made about unobserved tables, files, email, queues, or other side effects.

Exit codes: 0 PASS, 2 FAIL, 3 BLOCKED/NOT_RUN/INCONCLUSIVE, 1 invalid or
unavailable plan. The result JSON has `format=wakequeue.api_snapshot_result`,
`schema_version=1`, `evidence_kind=synthetic_snapshot`, `status`, `complete`,
per-component `findings`, and numeric `metrics`. It deliberately does not echo
body contents, rows, input identifiers, targets, input fingerprints or arbitrary
capture text. The evaluation is bound to the full plan during comparison; the
output is a minimal summary and cannot establish standalone identity or
provenance. Keep the exact plan and evidence privately together for reproduction.
Counts and outcomes themselves may convey sensitive aggregate information;
review before sharing. It is an **internal standalone format**, not
an accepted WakeQueue `CheckRun` or verified integration. See
[`API-DB-contract.md`](API-DB-contract.md) for W1/W2 boundaries and mapping.
