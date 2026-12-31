# API / database evidence contract and safe W2 path

## Responsibility split

- Core owns the stable run identity, criteria, execution state, evidence kind,
  validity, comparability and immutable input digests.
- API module owns the declared request target, expected response contract,
  expected operation/effects, comparison logic and scenario verdicts.
- DB module owns isolation, fixture initialization, snapshot capture and
  restoration. It provides independent before/after state without using
  the values claimed by the API response.
- Infrastructure owns enforced process/network/mount/resource controls.
  A local address or naming convention is not an isolation mechanism.
- Independent QA checks the frozen acceptance matrix and validates integration.

## W1 import-only boundary

The comparator consumes already supplied synthetic JSON. It does not even
attempt to enforce an external command sandbox because it launches no command.
No active runner may be enabled based on this comparator or its passing tests.
A future import bridge should emit one explicit result per previously declared
criterion, not turn the composite JSON blob into a pass just because its
process exited successfully. Suggested semantic bridge, to be verified
against the final core schema:

| Standalone outcome | Candidate core execution / criterion | Note |
|---|---|---|
| PASS | completed / pass | Demo fixture comparison only; not independently established product behavior. |
| FAIL | completed / fail | Only each correlated, verified discrepancy; incomplete siblings keep their own states. |
| BLOCKED | blocked / indeterminate | Explicit unavailable input or environment, with missing evidence as appropriate. |
| NOT_RUN | not_run / indeterminate | No executed criterion. |
| INCONCLUSIVE | completed / indeterminate, or blocked / indeterminate if execution could not start | Invalid/missing/correlation failure stays indeterminate. |

Input provenance for the included controls is **demo**. Native import must
use the core's actual check IDs, fixture and criterion hashes, environment
fingerprint, source revision, evidence validity and reason code. No model
comparison or measured product behavior is claimed here. The public-safe summary deliberately omits those identities and cannot be used
alone to synthesize this envelope. Preserve the private inputs and use a reviewed
bridge. If the full required identity is absent, do not import a synthesized
CheckRun. A future
core gate should reject empty, duplicated, extra, or otherwise incompatible
criterion sets. A complete standalone result proves no more than this
comparator's scoped judgment; it does not grant the `verified` trust state.

## Future W2 demonstrator and gate

1. **Before execution:** infrastructure must prove required isolation (#105):
   restricted mounts, no production secrets or external network, bounded
   resources/time/child-process cleanup. If controls are unverified, remain
   import-only; no HTTP service or write test is authorized here.
2. Freeze check plan, expected criteria and fixture hashes, versions of
   application/database/test tools, environment constraints, target tuple and
   initial data. A known-good starting state and explicit one-writer laboratory
   assumption are required. Use only disposable synthetic tenants.
3. DB module resets and verifies a fresh fixture. Supply the complete synthetic
   before-snapshot independently through a narrowly scoped snapshot contract,
   with both the canonical plan and initial fixture fingerprints. This initial
   state is a required prerequisite for evaluating a subsequent response or effect.
4. Authorized isolated API adapter sends exactly one declared synthetic
   request under a unique request ID. Capture status and typed response, with
   observed target and metadata. Use explicit status for transport failure.
5. DB module independently collects the after-snapshot with the same correlation
   ID/fingerprints and the scope fixed in the plan. No state copied from the
   HTTP payload. Ensure transaction completion and absence of unintended writers.
6. Compare the expected HTTP contract and expected row delta; independently
   compare other declared effect channels before claiming anything about them.
   Example: one reading inserted with the correct target/cents-of-an-hour
   value, no other row changed. No implication about unrelated channels unless
   captured by their own criteria.
7. Include positive and negative controls: correct insert, HTTP 200 but wrong
   target/value, missing or repeated insert, unrelated tenant mutation, missing
   snapshot, unavailable database, no scenario run, incomplete/changed fixture,
   and changed plan/criterion despite unchanged fixture.
8. Restore/reset the disposable fixture, verify restoration and explicitly
   report failure. Only independently captured observations of a real *local*
   API and test DB execution qualify as measured scenario evidence. Synthetic
   controls stay demo. Neither the comparator nor this document implements or
   establishes those execution steps.

The Python module is intentionally narrow: success response and one insert
against a fixed reading-row schema; future contracts for denial, update,
transactions, general JSON schema, multiple tables and additional observed
channels require independent schema versioning and tests. Never extrapolate
this demonstrator to full database or API coverage.
