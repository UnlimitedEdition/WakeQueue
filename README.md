# WakeQueue

**Don't guess when AI is ready. Test it.**

![A deferred task moves from a frozen baseline to a new attempt, passing checks, and human review.](assets/banner.svg)

WakeQueue is a local-first Rust CLI for coding tasks you **deliberately deferred**.
It keeps the starting commit, acceptance criteria, previous attempts, and budget
together. Give it a candidate model and a review date. It tells you which tasks
are worth revisiting, which should stay parked, and which need a person now.

Imagine trying a parser change in June. The candidate handles every ordinary
input but fails the one case your users actually have. Six weeks later you do
not want to reconstruct the prompt, the tests, or why you stopped. You want
to try the **same problem** and see what changed. That is what the queue is for.

[Run the walkthrough](docs/getting-started.md) · [Explore the dashboard](dashboard/)
· [Try the lab](lab/) · [See the decision rules](docs/decision-policy.md)

## Try it without an API key

With Rust 1.85 or newer, Cargo, and Git:

```sh
git clone https://github.com/UnlimitedEdition/WakeQueue.git
cd WakeQueue
cargo install --path . --locked
wakequeue init
wakequeue add --file examples/task.json
wakequeue record retry-parser --file examples/attempt.json
wakequeue wake --model demo-model-v2 --date 2026-12-31
```

The output includes `retry-parser [retry, demo]`: a different candidate is eligible
to try the parser, but has not run. Now record the example's second attempt:

```sh
wakequeue record retry-parser --file examples/attempt-passed.json
wakequeue report --model demo-model-v2 --date 2026-12-31 --out report.json
```

Open `dashboard/index.html` from your checkout and import `report.json`.
The decision is now **review**, not “ship”: someone still needs to inspect
the change. Both attempts are **illustrative**, not a result for any real model.
It needs no service account and does not spend model tokens.

Compare the latest recorded outcomes on the same frozen task:

```sh
wakequeue compare --baseline demo-model-v1 --candidate demo-model-v2 --date 2026-12-31 --include-demo
```

Comparison excludes synthetic tasks by default; the explicit demo flag is only
for this walkthrough. Deltas are observations, not predictions or savings.

![Offline review desk showing illustrative decisions, searchable tasks, and the evidence for a selected task.](assets/review-desk.png)

## Inspect an actual experiment receipt

The [starter receipt](lab/evidence/starter-v1.json) includes the raw answers
and per-case verdicts for eight deliberately incomplete programs. The starters
pass **28 of 64 cases; none passes its whole task**. Those are starter results,
not model results. The dashboard's fictional examples never enter that count.

**One candidate, same fixture.** On the catalog-row task, the unchanged starter
passed **2 of 8** cases; one fresh candidate passed **8 of 8** on those same
inputs. The [pilot receipt](lab/evidence/pilot-catalog-row/) includes its exact
prompt, source, raw answers, grade, and candidate metadata. This is one selected
task and one attempt, **not** a model comparison, a claim of savings, or proof
that the change should ship.

To check both receipts without running a model or even building Rust:

```sh
python3 lab/wqlab.py audit lab/evidence/starter-v1.json
python3 lab/wqlab.py grade catalog-row lab/evidence/pilot-catalog-row/answers.jsonl
```

[Import one graded starter into your queue](lab/README.md#put-the-measured-starter-back-in-your-queue)
when you want to connect the lab to an actual decision. The [experiment protocol](docs/experiment-protocol.md)
explains how to submit a different candidate under the same criteria and which
comparisons are fair.

## Where the decision comes from

| You provide | WakeQueue gives you |
| --- | --- |
| A task pinned to a base revision, with requirements and acceptance criteria | A stable definition of the work, independent of tomorrow's branch tip |
| A review date, optional deadline, risk level, and attempt budget | A decision with a reason, not just another stale-issue label |
| Dated attempts, outcomes, and evidence for a named candidate | A history that keeps failures visible alongside passes |
| A candidate identifier and an evaluation date | A portable JSON report and an offline dashboard for reviewing the queue |

There are three different questions here: **did the check pass, is the patch
acceptable, and was waiting worth it?** A verifier can answer only the first.
A maintainer answers the second. The third requires real costs, including
the cost of delay. Unknown cost is not a saving.

## Development preview: check evidence

The development branch adds an import-only check-report protocol. It exposes
missing required cases and uninferable results without asserting that reported
claims are independently verified. It is not a live API or database scanner.
See [check evidence](docs/check-evidence.md) and the
[development program](docs/development-plan.md) and
[local preview evidence](docs/development-evidence-w1.md).

Compare declared contexts with [check-compare](docs/check-comparison.md) and try
the separately scoped [offline adapter prototypes](adapters/). These are
source-checkout tools, not a live server/database auditing interface.
See [offline preparation evidence](docs/development-evidence-w2-prep.md).
Run the [synthetic demo pack](adapters/demo-pack/README.md) from the source checkout
to see fixed reference controls across six offline modules in one report.
Analyze a declared task graph with [dependency-graph](docs/dependency-graph.md);
ready ordinals are proposals only, never automatic execution.
See [alpha 3 evidence](docs/development-evidence-alpha3.md) and
[debt-triage](docs/debt-triage.md) for transparent declared human-review priorities.
Use [evidence-freshness](docs/evidence-freshness.md) for explicit declared
artifact digests, not real Git or file provenance. See
[alpha 4 evidence](docs/development-evidence-alpha4.md) and
[alpha 5 evidence](docs/development-evidence-alpha5.md) and
[alpha 6 evidence](docs/development-evidence-alpha6.md) and
[alpha 7 evidence](docs/development-evidence-alpha7.md) and
[alpha 8 evidence](docs/development-evidence-alpha8.md) and
[alpha 9 evidence](docs/development-evidence-alpha9.md) and
[alpha 10 evidence](docs/development-evidence-alpha10.md) and
[alpha 11 evidence](docs/development-evidence-alpha11.md) and
[alpha 12 evidence](docs/development-evidence-alpha12.md) and
[alpha 13 evidence](docs/development-evidence-alpha13.md).
The [local performance notes](docs/performance.md) include actual paired
main/alpha.12 measurements and raw sample data, without a speedup guarantee.
Separate [alpha.10 native Windows evidence](docs/native-windows-alpha10.md)
records actual platform controls, with two explicit skips; it does not
certify later releases.
See the [development evidence index](docs/development-evidence-index.csv)
for every progressed item and outstanding proof.
The [shared ordinal result contract](adapters/result-contract/README.md)
provides a reviewed declaration format with an explicit private projection to
the native check importer. It does not execute or automatically discover
adapters, and cannot elevate assertions into verified evidence. A reviewed
[browser observation mapping](adapters/result-contract/BROWSER-MAPPING.md)
converts that adapter’s declared results under an independently supplied
plan; other adapters do not implicitly gain this mapping.
Replay declared reservations with [budget-simulation](docs/budget-simulation.md);
this never authorizes actual spending or execution.

```sh
wakequeue budget-simulation --input examples/budget-manifest.json
```

Exit 0 means the local declaration was replayed, not that a budget was
verified or a task is authorized. Invalid or unreadable input exits 1
with a fixed error. The import uses the [bounded regular-file
rules](docs/check-evidence.md); the global queue option has no effect.

Use [retry-recommendations](docs/retry-recommendations.md) to review linked
declared dependency changes against the unchanged decision policy:

```sh
wakequeue retry-recommendations --bindings examples/retry-bindings.json \
  --queue-snapshot examples/retry-queue.json \
  --freshness-snapshot examples/retry-freshness.json \
  --dependency-snapshot examples/retry-dependencies.json
```

Each snapshot is read as an explicitly selected bounded regular file and
bound to its original bytes. The global queue option is ignored; no work is
scheduled or changed. Exit 0 means the declaration was evaluated, not an
authorization to retry; invalid or unreadable input exits 1 with fixed text.

Summarize [declared review evidence](docs/review-evidence.md) locally:

```sh
wakequeue review-evidence --input examples/review-evidence.json
```

Coverage and approval claims are separate, as are unresolved findings.
The global queue option is ignored. Exit 0 means a declaration was evaluated;
nothing is approved or authenticated. Invalid input exits 1 with fixed text.

Analyze [synthetic declared latency series](docs/performance-revisions.md):

```sh
wakequeue performance-revisions --input examples/performance-manifest.json
```

Comparisons require matching declared context and complete observations;
zero median or high descriptive spread suppresses direction. Exit 0 is
an import result, not a measured speedup or permission to release.
Invalid input is rejected with a fixed error, and the queue is untouched.

## The boundary

WakeQueue does not call a model provider, ingest private repositories, merge
patches, or confer permission to ship. It can record a verifier you explicitly
choose to run; it is **not** a sandbox. Do not use an untrusted command or checkout
on a machine with credentials. Keep incidents, security fixes, and urgent
customer issues on your normal escalation path.

The repository ships **no active GitHub workflow**. Opening a pull request or
pushing a commit does not start this project's CI or spend Actions minutes.
The [GitHub integration](docs/github-integration.md) is opt-in.

## Project guide

| If you want to… | Start here |
| --- | --- |
| Run a first comparison | [Getting started](docs/getting-started.md) |
| Understand the queue and report | [Architecture](docs/architecture.md) |
| Inspect the verification record | [Local release checks](docs/release-evidence.md) |
| Understand the original idea | [Background and related work](docs/background.md) |
| Measure CLI report latency on your machine | [Local performance harness](docs/performance.md) |
| Decide whether to retry | [Policy and status definitions](docs/decision-policy.md) |
| Compare runs without cherry-picking | [Experiment protocol](docs/experiment-protocol.md) and [lab](lab/) |
| Use the project in your own GitHub workflow | [GitHub integration](docs/github-integration.md) |
| Assess what can safely be shared or executed | [Security model](docs/security-model.md) |
| Add a task or improve the tool | [Contribution guide](CONTRIBUTING.md) and [roadmap](docs/roadmap.md) |
| Maintain it across releases | [Maintenance and release checklist](docs/maintenance.md) |

## Why a queue, not another leaderboard?

The [discussion about deferring work for better tools](https://benchmark.rs/vesti/softver-i-servisi/sta-je-sleep-theory-oko-koje-se-u-poslednje-vreme-podigla-velika-prasina-u-strucnoj-javnosti/)
raises a practical question: how would you know waiting was the right choice?
A benchmark such as [SWE-bench](https://github.com/SWE-bench/SWE-bench) measures
software-engineering tasks under a common setup. WakeQueue records why **your**
task was deferred and when the evidence warrants revisiting it. It is useful
even if a new candidate fails and the task stays parked.

## License

WakeQueue is available under the [MIT license](LICENSE). Maintained by
[Milan Tošić](https://github.com/UnlimitedEdition).
