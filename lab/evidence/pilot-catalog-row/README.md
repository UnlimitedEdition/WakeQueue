# One-attempt pilot: catalog row

This is a recorded pilot of the evaluation workflow, **not a model comparison**.
The unchanged starter passed **2 of 8** public cases; the candidate produced in
one fresh, isolated model conversation passed **8 of 8** on the same inputs and
grader. The task was selected after creating the suite, so this is not a
randomized sample. No claim is made about the other seven tasks, improvements
between model generations, savings, or production readiness.

- [Exact prompt](prompt.txt) and [candidate source](solution.py)
- [Raw answers](answers.jsonl), [grader result](grade.json), and
  [metadata and SHA-256 digests](metadata.json)
- [Full unchanged-starter baseline](../starter-v1.json)

The recorded provider/model identifier refers to the **candidate under test**.
No provider instrumentation was available for model token usage, model latency,
or cost, so those fields are null. The measured execution time includes starting
Python and running the eight fixture inputs; it is not model latency.

Re-grade the recorded output without executing candidate code:

```sh
python3 -B lab/wqlab.py grade catalog-row lab/evidence/pilot-catalog-row/answers.jsonl
```

The grader accepts data only. If reproducing the candidate execution, inspect
its source and use a disposable unprivileged environment as described in the
[lab protocol](../../../docs/experiment-protocol.md). This is public, synthetic
fixture data. The candidate was not supplied with expected answers or grader
fixtures in its task prompt; the instruction not to use tools was not a
separately audited execution boundary.
