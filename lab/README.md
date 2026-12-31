# WakeQueue Lab

Eight small coding tasks. Sixty-four observable cases. One question: **can a new attempt satisfy the same contract that an old attempt missed?**

Each task starts with plausible but incomplete code. The public pack is an instrument for reproducible comparisons, **not a leaderboard**. The starter baseline contains measured outputs of unchanged programs: **0/8 tasks fully pass, 28/64 cases pass**. No model was involved in those baseline runs. A separate [one-attempt catalog-row pilot](evidence/pilot-catalog-row/README.md) records an actual candidate and its 8/8 result against the same 2/8 starter cases; it does not rank models or establish an advantage from waiting.

## Run the receipt, not just the claim

Requires Python 3.10+ (standard library). From the repository root:

```sh
python3 -B lab/wqlab.py check
python3 -B lab/wqlab.py list
python3 -B lab/wqlab.py audit lab/evidence/starter-v1.json
python3 -B -m unittest discover -s lab -p 'test_wqlab.py' -v
```

`audit` does not run code. It reads each captured JSONL output, scores it anew against the frozen expectations and checks the score and summary. To independently run the shipped starters, use `python3 -B lab/wqlab.py baseline` or append `--out NEW-FILE.json`. Actual durations vary between machines; case results and raw-output fingerprints should reproduce for a given line-ending convention.

| Task | Contract under test | Starter cases passed |
|---|---|---:|
| catalog-row | Quoting, empty fields and invalid input | 2 / 8 |
| cooldown-gate | Retry windows, time and budget precedence | 5 / 8 |
| ledger-replay | Duplicate deliveries vs conflicting records | 4 / 8 |
| locale-choice | Ordered locale fallback and specificity | 4 / 8 |
| revision-fold | Gaps, retransmission and out-of-order events | 3 / 8 |
| seat-offers | Expiring reservations and stable queue ordering | 3 / 8 |
| split-cents | Exact proportional allocation and tie breaking | 3 / 8 |
| window-union | Clipped, overlapping half-open time intervals | 4 / 8 |

## Give a solver a clean packet

```sh
python3 -B lab/wqlab.py prepare window-union /tmp/wq-window-task
```

The fresh output folder contains exactly three files: a task brief, `solution.py` to edit and a small stdin/stdout driver. Give the solver only this folder. Do **not** include `cases.json`, the receipt, previous patches, the main repository or its Git history. Use a fresh session for every independent attempt. Published cases cannot be considered secret; this packet reduces accidental leakage but cannot rule out prior exposure.

## Score without executing candidate code

```sh
python3 -B lab/wqlab.py inputs window-union > inputs.jsonl
# Execute the reviewed candidate separately, in your own isolated environment.
# Pipe inputs.jsonl to its main.py. Collect stdout only as answers.jsonl.
python3 -B lab/wqlab.py grade window-union answers.jsonl
```

The grader accepts UTF-8 data, not an executable path. One input line has `{"case":"c01","input":...}`; return one `{"case":"c01","value":...}` per case, in any order. An exception is `{"case":"c01","exception":true}`. Missing cases fail. Extra, duplicate or malformed records invalidate the run. JSON booleans are not interchangeable with integers; object key order does not matter. A correct result contains a score for each case and digests of the suite, inputs and raw answers. Exit codes: **0 = all passed; 1 = valid but one or more failed; 2 = invalid input/infrastructure**. Keep stderr and output artifacts; do not score infrastructure errors as model failures.

**Boundary:** the standalone `main.py` executes `solution.py` with the operator's privileges. Neither Python isolated mode nor this kit is a security sandbox. Do not run untrusted submissions on a developer's machine or a privileged CI job. In a genuine experiment use a disposable isolated runtime with network disabled, no secrets or host mounts, and bounded CPU, memory, runtime and output. The built-in baseline command runs only the known starters from the selected checkout; review and trust that checkout first.

## Put the measured starter back in your queue

For an installed Rust CLI, a clean committed checkout and a POSIX shell:

```sh
work=$(mktemp -d)
python3 -B lab/queue_card.py task window-union --review-on 2027-01-15 \
  --seconds 600 --tokens 8000 --cost-micros 500000 > "$work/task.json"
python3 -B lab/queue_card.py starter window-union > "$work/control.json"
wakequeue --queue "$work/queue.json" init
wakequeue --queue "$work/queue.json" add --file "$work/task.json"
wakequeue --queue "$work/queue.json" record lab-window-union --file "$work/control.json"
wakequeue --queue "$work/queue.json" wake --model next-candidate --date 2027-01-15
```

The date and ceilings above are **example policy choices**, not results or promises. Replace them for your experiment. The bridge reads the exact commit ID from Git and rejects a modified suite. The exported task is marked demo because it is a synthetic exercise. The starter receipt is imported as an **externally reported control**, not as a model, a hypothetical example, or a run measured by the Rust process. No API tokens were used; cost and token fields remain null (no model billing record).

For an actual external run, `python3 -B lab/queue_card.py attempt --help` exports a record from the captured answers plus the actual runner, UTC timestamp and elapsed duration you supply. Known usage and candidate revision may be supplied; unknowns remain null. The grade verifies outputs, not the runner identity or claimed costs.

See the [experiment protocol](../docs/experiment-protocol.md) for how to compare runs without confusing tests passed with business value or evidence of time saved.
