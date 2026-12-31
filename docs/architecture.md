# Anatomy of a wake decision

WakeQueue separates four records that are easy to conflate in a spreadsheet:

| Record | What it answers | What it cannot prove |
| --- | --- | --- |
| Task | What must work, from which revision, within which constraints? | Whether the task is worth postponing. |
| Attempt | What was tried, with which candidate, and what happened? | That another run will behave identically. |
| Decision | Why is this task waiting, due, eligible for a retry, or ready for a person's attention? | That a model is available or has actually run. |
| Report | What did this queue say for the selected date and model? | That the underlying queue or imported evidence is authentic. |

## Data flow

1. A maintainer adds a task to a local queue. The base revision belongs to the
   task, not to the current branch tip on the day someone opens the report.
2. Attempts are recorded against that task. A new attempt adds evidence; it
   does not replace the old outcome.
3. The policy reads the task and its attempts at an explicit date and candidate
   identifier. The CLI returns a status **and** a reason. For the status
   definitions and precedence, see [decision policy](decision-policy.md).
4. The report is a portable view, not the source of truth for subsequent runs.
   A static dashboard can read it without access to the queue or the repository.
   See [the GitHub integration](github-integration.md) to produce one in CI.

The CLI does not install a model, route API credentials, or open a pull request
because a task became eligible. A verifier establishes what one trusted command
did on the recorded checkout. It cannot establish model identity, code ownership,
or completeness of the tests.

## Evidence levels

- **Demo:** explicitly illustrative input used to show how a decision changes.
- **Reported:** a person or external runner supplied the result.
- **Measured:** the local verifier recorded a real command's outcome. This does
  not turn that command into a trustworthy or independent judge.

A SHA-256 digest is an identifier for content, not an endorsement of it. A
model label is a label, not cryptographic provider attestation.

## Why explicit dates?

“Will we review this next week?” and “Did a run pass?” are separate questions.
Pinning the evaluation date and candidate lets a reviewer reconstruct the decision
instead of relying on what the dashboard happens to show today. Preserve the
queue snapshot as well if future attempts will be appended.

## What is outside the trust boundary?

Task files, queues, imported reports, candidate patches, and verifier commands
can all come from someone you do not trust. Opening a report is not permission
to execute a command. Keep keys, real customer data, and private repository
URLs out of public examples. See [security model](security-model.md) for the
operational boundary and [experiment protocol](experiment-protocol.md) before
publishing performance claims.

## Compatibility and long-lived queues

Machine-readable JSON Schemas describe the [task](../schemas/task.schema.json),
[attempt](../schemas/attempt.schema.json), [queue](../schemas/queue.schema.json),
[report](../schemas/report.schema.json), and [comparison](../schemas/comparison.schema.json) contracts. The CLI also validates
cross-record rules that a single-object schema cannot enforce.

The current CLI bounds input JSON at 32 MiB, a queue at 10,000 tasks, and each
task at 1,000 attempts. Generated reports have a separate 40 MiB output ceiling; the viewer accepts
up to 32 MiB and 10,000 tasks. If an export is too large for the viewer, use
`wakequeue report --model MODEL --task TASK-ID --out report.json` to create a
scoped view without changing the source queue. The report identifies its scope.

The queue and report each carry a top-level `schema_version`. They are
different documents: pass the queue to the CLI, and the report to the dashboard.
Use task and attempt input files for `add` and `record`; they are not complete
queues. The command verifies the known schema instead of guessing what an
unrecognized field means.

For a long-lived comparison, retain the program version, the full queue
snapshot, and any referenced evidence artifacts together. The queue does not
embed every external artifact. Keep a separate backup before a future upgrade;
this preview does not ship an automated migration tool. A future incompatible
change requires an explicit migration with before/after fixtures, not a silent
reinterpretation of archived attempts.

When extending the format, propose a compatibility plan in the pull request:
what older readers do, how unknown values are handled, which examples must be
updated, and how an older result can still be audited. Do not edit a published
receipt in place merely to make it pass the latest checker.
