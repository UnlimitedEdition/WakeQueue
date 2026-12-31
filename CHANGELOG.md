# Changelog

## Unreleased

- `wakequeue plan <file>` reports which open `- [ ]` items of a Markdown plan name
  files that have new commits since the item was written.
- Optional task `paths` and `wake --repo` report committed changes since each task's base revision.

## 0.1.0 — 2026-12-31 (first public preview)

- Rust CLI for local queues, versioned task inputs, attempt recording, and
  date- and candidate-specific review decisions.
- An explicit trusted-command verifier, distinct from imported results.
- JSON reports and a dependency-free dashboard with an illustrative dataset.
- Read-only paired comparison of recorded outcomes, keeping missing and mixed
  evidence separate. Synthetic tasks are excluded by default.
- An experimental lab with fixed tasks and independent checks.
- Opt-in GitHub integration examples. There are no active workflows in this repository.

This preview does not run model inference, publish a leaderboard, or guarantee
that a deferred task is safe to ship.
