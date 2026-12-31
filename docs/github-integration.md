# Local checks and GitHub integration

**This repository does not enable GitHub Actions.** Clone, commit or push normally:
there is no push, pull request, cron, release or manual-dispatch workflow here.
This avoids consuming hosted-runner minutes. `action.yml` describes a reusable
report reader; the file alone cannot start a job.

## Validate locally

From a trusted checkout with Rust, Cargo, rustfmt, Clippy and Python 3.10+:

```sh
bash scripts/ci.sh              # Linux or macOS with Bash
python3 scripts/ci_package.py  # build & package this machine's native release
```

On Windows, open a PowerShell terminal in the checkout:

```powershell
.\scripts\ci.ps1
py -3 scripts\ci_package.py
```

The local gate checks formatting, lints, Rust tests, action-boundary and archive
tests, lab receipt regrading, an optimized CLI build, a real report command on the illustrative queue,
and Cargo's proposed distribution manifest. The browser tests are opt-in. With an
existing local Node.js/Playwright/Chromium setup, set `WQ_BROWSER_TEST=1`
before invoking the gate. Optionally set `WQ_CHROMIUM_PATH` to a local browser
binary (and `NODE_PATH` if Playwright is outside the checkout). The tests open
the local `dashboard/index.html`, not a hosted site; the gate does not install
an npm package or browser. Without the flag the browser suite is explicitly skipped. The Linux-only report reader's
filesystem-boundary tests are skipped by design on other platforms. A native
release archive and its SHA-256 sidecar are written to `target/dist/` by
default (or `--out DIRECTORY`). Each bundle includes the binary, offline viewer,
illustrative queue/report, five data schemas, screenshot, matching policy and security
docs, the frozen offline lab with receipts, per-file digest manifest, project license and upstream
notices for the resolved build graph and Rust standard library. The default packager tests the host target. A cross build needs an installed
Rust target, a suitable linker and its runtime notices. Use `--target TRIPLE --toolchain-notices DIRECTORY`; by default this compiles
target tests without running them. For a directly runnable cross target (for
example x86-64 musl on an x86-64 Linux host), add `--test-target` to run both
the target tests and the tasks on the actual release executable. `PACKAGE.json` makes the host and target explicit. Test the resulting
binary on a real target machine before claiming native runtime support. A byte-identical archive is expected **for identical
input files**; reproducible compiler output across machines is not claimed.

The first Cargo build may download locked open-source dependencies. Once cached,
use `CARGO_NET_OFFLINE=true` to forbid dependency downloads. None of these steps
needs a model account, GitHub token, paid API, or subscription. Never run
development or packaging scripts from an unreviewed checkout with privileged
credentials: Cargo builds Rust code, including dependency build scripts.

## Read a report without Actions

```sh
cargo run --locked -- --queue examples/demo/queue.json report \
  --model demo-model-v2 --date 2026-12-31 --out report.json
```

Open `dashboard/index.html` in a browser and load `report.json`. This example
uses an illustrative queue. No model inference, pull request, benchmark timing,
or external publication takes place.

## Optional reusable action (disabled unless explicitly adopted)

A downstream maintainer may choose to call the report action from a **separate,
trusted workflow** if runner billing has been approved. This repository does
not install that workflow. Pin the reviewed **full commit SHA** of WakeQueue;
do not use a moving branch or the checked-out copy of code from a pull request.
Use a GitHub-hosted Linux runner or a clean, isolated Linux runner, Python
3.10+, a compatible default Rust toolchain and an unprivileged workspace.
If you do adopt it, set workflow permissions to **contents: read**, check
out without persisting credentials, and supply no secrets. Avoid privileged
events that can check out code from forks.

Action inputs:

| Input | Default | Meaning |
|---|---|---|
| `queue` | `.wakequeue/queue.json` | Relative path to one regular JSON file in the caller's checkout (8 MiB maximum). |
| `model` | required | Candidate identifier to evaluate. |
| `date` | current UTC day | Optional evaluation date, `YYYY-MM-DD`. |

The sole output, `report`, is an absolute path to a temporary JSON file on the
runner. It is **not** an artifact upload or a public URL. A workflow owner is
responsible for reviewing and authorizing disclosure of task descriptions,
evidence references, model names and any other report data. The checkout
itself is never written to by the action.

The action builds the pinned action source (Cargo.lock enforced) in a separate
temporary directory, stages only the selected queue and calls only `report`.
It does not run commands in tasks, contact a model provider, evaluate candidate
patches, open issues, publish comments, attach files or merge changes. Symlinks,
hardlinks, pipes, traversal and oversized inputs are rejected; queue values and
CLI diagnostics are not printed into a runner log.

## Optional RustSec review

The local gate is not a vulnerability certification and does not refresh a
network advisory feed. For a separate review from a trusted network, install
[Cargo Audit](https://github.com/RustSec/rustsec/tree/main/cargo-audit),
then run `cargo audit --file Cargo.lock`. Preserve the tool version, lockfile
digest and advisory database revision alongside the counts. A warning is not
the same as a confirmed vulnerability. For an offline second pass using an
already-downloaded database, use `cargo audit --no-fetch --file Cargo.lock`;
that result is only as current as the local database.
