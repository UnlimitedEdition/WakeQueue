# WakeQueue

WakeQueue is a local-first Rust CLI for coding tasks you **deliberately deferred**.
It keeps each task's starting commit, acceptance criteria, attempts, and budget.
Given a candidate model and a review date, it says which tasks may be retried,
which stay parked, and which need a person now. It does not call a model provider,
read private repositories, merge patches, or decide that a change should ship.

## Install and build

Requires Rust 1.85 or newer, Cargo, and Git.

```sh
git clone https://github.com/UnlimitedEdition/WakeQueue.git
cd WakeQueue
cargo install --path . --locked
```

Run the tests from the repository root with `cargo test --locked`.
See [CONTRIBUTING.md](CONTRIBUTING.md) for the full check list.

## Quick start

Runs offline, with no API key and no model tokens. The task and attempts are
synthetic examples from `examples/`.

```sh
wakequeue init
wakequeue add --file examples/task.json
wakequeue record retry-parser --file examples/attempt.json
wakequeue wake --model demo-model-v2 --date 2026-12-31
```

`wake` prints `retry-parser [retry, demo]`: a different candidate may retry the
task, which has not run yet. Record the passing example and write a report:

```sh
wakequeue record retry-parser --file examples/attempt-passed.json
wakequeue report --model demo-model-v2 --date 2026-12-31 --out report.json
```

Open `dashboard/index.html` in a browser and import `report.json`. The decision
is **review**, not “ship”: a person still has to inspect the change. Both
attempts are illustrative, not results for any real model.

Compare recorded outcomes for two exact model IDs. `--include-demo` is needed
because synthetic tasks are excluded by default:

```sh
wakequeue compare --baseline demo-model-v1 --candidate demo-model-v2 --date 2026-12-31 --include-demo
```

Optional `paths` in a task list repository-relative files or directories. With
`wakequeue wake --repo <dir>`, each task prints the listed paths that have
committed changes since its base revision; uncommitted edits are ignored, and a
failed check makes the command exit non-zero. `--repo` cannot be combined with `--json`.

## Lab receipts

The [starter receipt](lab/evidence/starter-v1.json) records raw answers for eight
deliberately incomplete programs: 28 of 64 cases pass, and none passes its whole
task. The [pilot receipt](lab/evidence/pilot-catalog-row/) is one candidate on one
task (2 of 8 cases for the starter, 8 of 8 for the candidate). It is not a model comparison.

Check both without running a model:

```sh
python3 lab/wqlab.py audit lab/evidence/starter-v1.json
python3 lab/wqlab.py grade catalog-row lab/evidence/pilot-catalog-row/answers.jsonl
```

See the [lab guide](lab/README.md) and the [experiment protocol](docs/experiment-protocol.md).

## Limits

- `wakequeue verify` runs a test command you choose, in your checkout. **It is not a sandbox.** Do not run an untrusted command or checkout on a machine with credentials.
- A passing check answers only whether the check passed. A maintainer decides whether the patch is acceptable.
- The repository ships no active GitHub workflow, so pushing or opening a pull request does not start CI. The [GitHub integration](docs/github-integration.md) is opt-in.
- Incidents, security fixes, and urgent customer issues stay on your normal escalation path.

## More

[Getting started](docs/getting-started.md) · [Architecture](docs/architecture.md) ·
[Decision policy](docs/decision-policy.md) · [Security model](docs/security-model.md) ·
[Contributing](CONTRIBUTING.md) · [Roadmap](docs/roadmap.md)

## License

MIT. See [LICENSE](LICENSE). Maintained by [Milan Tošić](https://github.com/UnlimitedEdition).
