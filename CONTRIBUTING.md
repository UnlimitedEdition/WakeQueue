# Contributing

A good contribution makes a decision easier to reproduce. Small corrections to
documentation, real failure cases reduced to synthetic fixtures, and new independent
task verifiers are especially useful.

## Before opening an issue

First check whether the question concerns the **task**, the **attempt**, or the
**decision**:

- **Task:** was the starting commit fixed and the acceptance criterion unambiguous?
- **Attempt:** did the verifier actually complete? A runner failure is not a failed solution.
- **Decision:** did the recommendation follow the documented policy for that task,
  model, and review date?

Include the version or commit you ran, your OS and architecture, an exact command,
and expected versus actual output. Use a minimal synthetic example, not your
real queue. Redact secrets, full local paths, private issue URLs, and customer data.
For a vulnerability, follow [the private reporting instructions](SECURITY.md).

## Making a change

1. Choose one behavior to change. For format or decision-policy changes, explain
   compatibility with existing queues first.
2. Include a regression test at the smallest useful boundary. For CLI changes,
   also exercise the actual binary against a temporary queue.
3. Update help, examples, and documentation together. Do not silently reinterpret
   an old run using a different meaning of “passed”.
4. Format and test from the repository root:

   ```sh
   cargo fmt --all -- --check
   cargo clippy --locked --all-targets -- -D warnings
   cargo test --locked
   ```

5. Describe what you ran, where you ran it, and anything you could not verify.
   For a dashboard change, include the narrow-screen and keyboard behavior.

## Submitting experiment evidence

Follow [the experiment protocol](docs/experiment-protocol.md). A result needs a
starting revision, fixed tests, run conditions, and a trace someone else can check.
Report unfavorable and inconclusive attempts, not only successful ones. Never label
a fixture, control, or self-reported result as a measured model comparison. Missing
cost is unknown, not zero.

Never submit private repositories, prompts, proprietary data, or vendor output you
cannot redistribute. The [MIT license](LICENSE) applies to this project; it does
not override another source's license. Keep third-party notices with their material.

## Who decides

The repository owner reviews changes to the public contract, default permissions,
and the meaning of an evidence level. Contributors can propose a change in an
issue or pull request; a green test suite is necessary evidence, not approval to
merge. Additions to the lab must include repeatable checks and a clear statement
of what the task does **not** measure.

Before proposing a release, run the local quality gate in the
[GitHub integration guide](docs/github-integration.md), run the walkthrough on
a fresh queue, and list any platforms not tested. Packaging a local binary and
publishing a public release are separate decisions. There is no scheduled hosted CI.
