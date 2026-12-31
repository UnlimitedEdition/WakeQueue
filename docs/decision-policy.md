# Deciding when to wake a task

WakeQueue's policy is a triage aid for **nonurgent, reversible engineering work**. “Ready” means *worth another attempt*, not ready to ship. A model label is an identifier, not evidence that one model is stronger than another.

## Before putting work to sleep

1. Specify the full base commit, the work to be done, and acceptance criteria that a reviewer can actually test.
2. Separate the cost of **doing** the task from the cost of **delaying** it. A cheap future implementation is not a saving if customers lost useful time waiting for it.
3. Set a review date and optional hard deadline; make someone accountable for that date. Use a conservative risk classification. If people are blocked, security or data integrity is at stake, or a contractual commitment is due, escalate outside this queue now.
4. Set a budget for each attempt and record which quantities can actually be measured. Unknown token usage or cost is not zero. A reported expenditure is not a billing record.

## Reading the decision

| Status | What to do |
| --- | --- |
| `blocked` | Stop the automated decision path; have an owner address the stated risk or budget issue. |
| `due` | A deadline was reached. Make a human scheduling decision; do not wait for a model upgrade. |
| `ready` | A first attempt can be scheduled under the recorded conditions. No work has run just because the task appears here. |
| `retry` | An earlier attempt did not settle the task. Inspect the reason and decide whether a new attempt is justified. |
| `waiting` | The policy has not found a reason to spend another attempt. This does not prevent a person from acting. |
| `review` | An attempt reports a pass. Inspect the evidence, rerun the independent checks, review the actual change, and use the normal release process. |

### Which rule wins?

1. High or critical risk is always `blocked`. Otherwise a deadline on or before the evaluation date is `due`, even when an earlier attempt passed.
2. Ignore attempts dated after the evaluation date. Look at the latest attempt for each recorded model: a current pass from **any** model sends the task to human `review`. The reason flags over-budget or unknown usage; a pass never grants automatic approval.
3. Without a pass, check the selected model's latest attempt. A known overrun is `blocked`; a failed attempt is `waiting`; an inconclusive result or execution error can be retried once the review date arrives.
4. Without an attempt for the selected model, another model's unsuccessful attempt makes the task eligible for `retry`. With no attempts at all, the review date decides between `waiting` and `ready`.

Read the per-task reason, not just the count on the dashboard. To recreate a past decision, keep the original queue snapshot as well as its date: task definitions and prior records are not an immutable ledger.

## Comparing two attempts

Keep the task, base revision, acceptance tests, tooling and limits fixed; record the candidate revision and environment separately. Retain unsuccessful and inconclusive attempts. Do not compare a corrected prompt and a different model and then attribute the entire difference to the model. Separate command runtime from human engineering time, vendor charges, and elapsed calendar time. Demonstration fixtures illustrate the workflow; they are not a model evaluation.

A useful decision record is short: *what changed, what was observed, what remains unknown, and why the owner chose to try now rather than wait.* A passing command by itself does not establish return on investment.
