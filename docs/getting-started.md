# Your first queue

This walkthrough does not need an account, a model key, or a running model.
The two example attempts are **fictional**. They teach the workflow; they are
not evidence of a model's performance.

## 1. Build the command

Install stable Rust and Git, then run:

```sh
git clone https://github.com/UnlimitedEdition/WakeQueue.git
cd WakeQueue
cargo install --path . --locked
wakequeue --help
```

If your shell cannot find the newly installed command, use
`cargo run --locked --` in place of `wakequeue` in every example. Run the
commands from the repository root so the example paths resolve.

## 2. Freeze a task

```sh
wakequeue init
wakequeue add --file examples/task.json
wakequeue list
```

Open [the task](../examples/task.json). It fixes the starting revision, requirements,
acceptance criteria, review date, and budget before anyone attempts the work.
The example uses an illustrative revision; do not try to check it out.

The default queue lives at `.wakequeue/queue.json`. For a separate experiment,
put the global option `--queue PATH` before the command. Use a fresh queue for
this walkthrough instead of adding the same task twice to your working queue.

## 3. Record the previous attempt

```sh
wakequeue record retry-parser --file examples/attempt.json
wakequeue wake --model demo-model-v2 --date 2026-12-31
```

The first command records a failure by the *previous* candidate. The next
command asks a different question: “Which task is worth looking at for the
specified candidate and date?” It does not contact or run the candidate.

## 4. See the evidence change

```sh
wakequeue report --model demo-model-v2 --date 2026-12-31 --out before.json
wakequeue record retry-parser --file examples/attempt-passed.json
wakequeue report --model demo-model-v2 --date 2026-12-31 --out after.json
```

Compare the decision, its reason, and the attempts in both reports. Both
runs remain illustrative even after the second file says “passed”. Passing a
test is not the same as an accepted change.

## 5. Open the report

Open [the dashboard](../dashboard/index.html) in a browser from your local
checkout and select **Import report** to open `before.json`, then
`after.json`. For a loopback preview on macOS or Linux, copy only the public viewer files to a temporary directory:

```sh
preview="$(mktemp -d)"
cp -R dashboard assets "$preview/"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$preview"
```

Visit `http://127.0.0.1:8000/dashboard/`. The bundled example and your local report must
not be confused with results from a live model. Treat exported reports as
potentially sensitive: titles, notes, model names, revisions, and evidence
locations can disclose private work.

For a single task in a larger queue, use `wakequeue report --model demo-model-v2 --task retry-parser --out report.json`. The export identifies the task scope; the source queue is unchanged.

## 6. Compare recorded attempts

```sh
wakequeue compare --baseline demo-model-v1 --candidate demo-model-v2 --date 2026-12-31 --include-demo --json
```

This uses each model's latest recorded attempt at the specified UTC date on the
same frozen task. A failed-to-passed pair is an observation, not proof of
causality or a guarantee of production readiness. Missing attempts, mixed
evidence, and unresolved outcomes are reported separately; unknown usage stays
null rather than zero. Omit `--include-demo` for ordinary non-synthetic queues.

## From an example to a real task

- Give the task a new ID, a real base commit, testable criteria, and a review date.
- Record the decision to defer separately from the assumption that a future
  model will improve. If users are blocked or time is short, give the work
  to a person now.
- Specify the candidate version and the same run budget before every attempt.
  Keep unknown costs unknown.
- Use an isolated checkout you control for any actual verifier command. Start
  with `wakequeue verify --help` and the [trust boundaries](security-model.md).
  Do not run commands from someone else's task or report.
- Have a maintainer review any candidate patch. WakeQueue does not grant approval
  or merge the patch.

For a repeatable experiment, continue with the [lab protocol](experiment-protocol.md).
For an optional report inside GitHub, see the [integration guide](github-integration.md).
No workflow is enabled; following this walkthrough does not start GitHub Actions.

## Optional: measure a check you actually ran

Unlike the walkthrough above, this is a local control with a real Git commit
and real verifier exit status. It does not involve a model. On macOS or Linux,
start in the WakeQueue repository root with `wakequeue`, Git, and Python 3
available. Use a disposable directory so the queue is outside the checkout
being verified.

```sh
work="$(mktemp -d)"
git init -q "$work/candidate"
printf '%s\n' '"A,B",C' > "$work/candidate/sample.csv"
git -C "$work/candidate" add sample.csv
git -C "$work/candidate" -c user.name="WakeQueue Control" \
  -c user.email="control@example.invalid" -c commit.gpgSign=false \
  commit -qm "Freeze local control input"

python3 - "$work" <<'PY'
import datetime, json, pathlib, subprocess, sys

work = pathlib.Path(sys.argv[1])
rev = subprocess.check_output(
    ["git", "-C", str(work / "candidate"), "rev-parse", "HEAD"], text=True
).strip()
task = {
    "id": "quoted-cell", "title": "Read a quoted comma",
    "description": "A local control for the verifier; no model is involved.",
    "base_revision": rev, "requirements": ["Use the committed CSV fixture."],
    "acceptance_criteria": ["The row contains the two cells A,B and C."],
    "risk": "low", "review_on": datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
    "deadline": None,
    "budget": {"max_runtime_seconds": 15, "max_cost_micros": 0, "max_tokens": 0},
    "demo": False
}
(work / "task.json").write_text(json.dumps(task), encoding="utf-8")
PY

wakequeue --queue "$work/queue.json" init
wakequeue --queue "$work/queue.json" add --file "$work/task.json"
wakequeue --queue "$work/queue.json" verify quoted-cell --model local-control \
  --trusted --cwd "$work/candidate" --timeout-seconds 10 -- \
  python3 -I -c 'import csv; from pathlib import Path; assert next(csv.reader(Path("sample.csv").read_text().splitlines())) == ["A,B", "C"]'
wakequeue --queue "$work/queue.json" report --model local-control --out "$work/report.json"
```

Inspect `"$work/report.json"`. Look for the **measured** evidence kind and the
actual candidate revision. The test checks one CSV input using Python's standard
library. It demonstrates the recording path, not the correctness of an arbitrary
parser or the abilities of a model. The label `local-control` is entered by the
operator.

For a valid `verify` invocation, exit **0** means the check ran and passed;
exit **2** means it ran and recorded a non-pass. Operational rejections such
as refusing a command without `--trusted` exit **1**. Command-line usage
errors can also exit 2 *without* a record, so automation should validate the
attempt emitted by `--json` rather than interpret status 2 alone.
