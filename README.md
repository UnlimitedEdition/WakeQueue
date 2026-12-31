<p align="center">
  <img src="assets/banner.svg" alt="WakeQueue: deferred is not forgotten" width="100%">
</p>

# WakeQueue

**Your TODO list goes stale. WakeQueue shows which items the code has moved under.**

Point it at a Markdown plan in a Git repository. For every open `- [ ]` item that
names a file, it finds the commit that wrote the item and lists what has happened
to that file since. No setup, no config, no account, no network.

```console
$ wakequeue plan TODO.md
TODO.md: 4 open items: 2 changed, 1 unchanged, 1 without files

Changed since written
  line 3    Expire idle sessions (`src/auth/session.rs`)
            1 commit, latest 2026-11-20 a4243f7 Log out after 30 minutes of inactivity
  line 4    Sticky header in `Table.tsx`
            1 commit, latest 2026-12-04 d27406d Rework table layout for small screens

Unchanged
  line 5    Split the vendor chunk in `vite.config.ts`

No tracked file named
  line 6    Better onboarding copy
```

A "changed" item may already be done and never ticked off. Start there.

## Install

Requires Rust 1.85 or newer, Cargo, and Git. Linux and Windows are tested.

```sh
cargo install --git https://github.com/UnlimitedEdition/WakeQueue --locked
```

## Write items it can check

Name files in backticks on the item line or on indented lines below it:

```markdown
- [ ] Expire idle sessions (`src/auth/session.rs`)
- [ ] Sticky header in `Table.tsx`
- [ ] Drop the old handlers in `src/api/v1/`
```

A short name such as `Table.tsx` works when only one tracked file has it.
Checked items (`- [x]`) and fenced code blocks are ignored.

| Option | Effect |
| --- | --- |
| `--since <rev>` | Compare every item with one revision, for example a release tag |
| `--repo <dir>` | Check a repository other than the one holding the plan |
| `--json` | Machine-readable output |

**What a result means.** "Changed" means the file has new commits, not that the
task is done. "Unchanged" means these files have none; the work may still have
happened elsewhere. Only commits count, and editing an item's first line restarts
its clock. The command only reads.

## Deferred task queue

When a plan line is not enough, freeze a task with its starting commit,
acceptance criteria and budget, record who tried it, and ask what may be retried
with a given model. It does not call a model provider, merge patches, or decide
that a change should ship.

The example below runs offline, with no API key and no model tokens. The task and attempts are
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

## Limits of the queue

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
