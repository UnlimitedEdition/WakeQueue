# Protocol: when is a deferred task ready to retry?

**Decision unit:** one task at a frozen commit, evaluated against one written acceptance contract. A case is not an independent software project; eight published cases for one task still count as one task.

## 1. Register the decision before looking at results

Write down why the task is safe to defer, its owner and deadline, the cost of waiting (or **unknown**), what would trigger another attempt, and who decides whether an output may ship. Never defer an urgent outage or security repair for a benchmark. Keep estimates separate from measurements.

Record the exact commit, task and verifier versions, acceptance rules, task packet digest, environment and dependency/runtime versions. Snapshot input data or document why it cannot be shared. A mutable branch name alone is not a snapshot. For the starter lab, the [manifest](../lab/manifest.json) covers every task brief, starter, case set, protocol driver and scorer. File hashes normalize CRLF to LF; the suite fingerprint hashes the compact sorted manifest. Hash comparison establishes consistency, **not authenticity**.

## 2. Predeclare the comparison

| Fixed across arms | Recorded for each attempt |
|---|---|
| Task snapshot, prompt and acceptance rules | Actual model/version, adapter and settings |
| Tool permissions and isolated runtime | Start/end time, elapsed time and environment failures |
| Maximum time, tokens, money, retries | Actual usage/cost or null; never turn missing into zero |
| Available context, assistance and commands | Candidate revision or patch digest; verifier and raw-output digests |
| Pass/fail policy and sampling rule | Individual outcomes including failures; no silent best-of-N |

Start both arms with a fresh context and worktree, no old patches or answers and no privileged network access. Compare equal *limits*, not assumed equal consumption. If possible, interleave attempts across arms and randomize order. Set a repetition count in advance (e.g. three independent trials per arm); publication of all trials matters more than a best run. If only one attempt, call it a pilot. If a model is stochastic, do not promise byte-identical patches.

## 3. Separate the maker from the judge

Build a packet with `lab/wqlab.py prepare`. The solver sees the contract and starting implementation. A separate trusted operator executes the candidate in a dedicated sandbox, captures outputs and hands **data only** to `lab/wqlab.py grade`. Keep expected answers and repository history out of the solver's context. A public pack is by definition exposed; permit independent reproduction but **do not describe these as hidden or contamination-proof tests**. For stronger evidence add a precommitted private holdout controlled by the evaluator, then release it after the comparison if rights allow.

Exit 0 means all declared cases passed. Exit 1 means valid input with failed/missing cases. Exit 2 means invalid data, wrong suite or infrastructure error; repair the test environment, not the recorded verdict. Log attempts that were not run. Track flaky tests and exclude or rerun per a rule declared in advance. Reject a patch that changes the verifier instead of the candidate.

## 4. Publish a receipt with verifiable limits

Keep per-task raw outputs, inputs and suite hashes, score breakdown, test revision, run count, resource budgets, patch and runtime versions. Record model cost from actual billing or measured usage with a versioned tariff; otherwise null. A starter verifier's wall time measures the verification process, not model latency, human implementation time, cloud compute price or total delivery time.

Before connecting to a public repository remove secrets, proprietary source, personal data and unrelated prompts. Prefer a public synthetic task over “anonymized” customer data. If an artifact cannot be published, name what is unavailable and why the result cannot be independently reproduced. Never invent a run, estimate billed usage silently, or claim a fixture as work completed by a named model.

## 5. Interpret the evidence conservatively

- Count fully accepted tasks first; publish case totals as diagnostic detail. Report paired results by task (old/new passes, regressions and unchanged failures).
- Compare actual cost, wall time, human review/fix time and elapsed time waiting. If the delay cost is unknown, the economic conclusion is **unknown**, even when more tests pass.
- “New candidate passed this contract” is not “all new models are better” or “waiting caused an improvement.” One model, a tiny public suite and one favorable trial cannot establish general performance. A passing patch still requires code review and deployment approval.
- A policy can recommend trying a task again; it cannot know whether it is now solved. Measure a new attempt under the same conditions. Revisit critical tasks explicitly, independently of any test result.

The [starter receipt](../lab/evidence/starter-v1.json) captures a genuine execution of the eight **unchanged shipped starters**. It is neither an AI model comparison nor evidence that deferring a task saved time. To reproduce from scratch see the [lab guide](../lab/README.md).
