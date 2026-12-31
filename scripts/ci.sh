#!/usr/bin/env bash
# Intentionally manual. Nothing in this repository starts a hosted workflow.
set -euo pipefail
cd "$(dirname "$0")/.."
export CARGO_TERM_COLOR=never
local_gate_incomplete=0
if [[ -d .github/workflows ]] && find .github/workflows -type f \( -name '*.yml' -o -name '*.yaml' \) -print -quit | grep -q .; then
  echo 'An active workflow exists. WakeQueue v0.1 uses local checks only.' >&2
  exit 1
fi
printf '\n[1/6] Format\n'
cargo fmt --all -- --check
printf '\n[2/6] Lint\n'
cargo clippy --workspace --locked --all-targets -- -D warnings
printf '\n[3/6] Rust tests\n'
cargo test --workspace --locked --all-targets
cargo test --workspace --locked --doc
printf '\n[4/6] Integration boundaries, archives and evidence\n'
python3 -B scripts/check_development_catalog.py
if python3 -B scripts/check_offline_adapters.py; then
  :
else
  rc=$?
  if [[ "$rc" == 2 ]]; then
    local_gate_incomplete=1
  else
    exit "$rc"
  fi
fi
python3 -B -I scripts/ci_tests.py
python3 -B scripts/bench_compare_tests.py
python3 -B -m unittest discover -s lab -p test_wqlab.py -v
python3 -B lab/wqlab.py check
python3 -B lab/wqlab.py audit lab/evidence/starter-v1.json
if [[ "${WQ_BROWSER_TEST:-0}" == 1 ]]; then
  node --test dashboard/tests/browser.test.cjs
  node --test dashboard/checks/tests/browser.test.cjs
else
  echo 'Browser gate not requested (set WQ_BROWSER_TEST=1 with local Playwright and Chromium).'
fi
printf '\n[5/6] Release build and CLI smoke test\n'
cargo build --locked --release --bin wakequeue
scratch="$(mktemp -d)"
trap 'rm -f "$scratch/report.json"; rmdir "$scratch" 2>/dev/null || true' EXIT
manifest="$(cargo metadata --locked --no-deps --format-version 1)"
target="$(python3 -c 'import json,sys;print(json.load(sys.stdin)["target_directory"])' <<<"$manifest")"
"$target/release/wakequeue" --help >/dev/null
python3 -B -I scripts/check_result_projection.py --binary "$target/release/wakequeue"
if python3 -B tests/check-conformance/check_conformance.py --binary "$target/release/wakequeue"; then
  :
else
  rc=$?
  if [[ "$rc" == 2 ]]; then
    local_gate_incomplete=1
  else
    exit "$rc"
  fi
fi
WQ_CLI_PATH="$target/release/wakequeue" node --test dashboard/checks/tests/summary.test.cjs dashboard/checks/tests/controller.test.cjs dashboard/checks/tests/cli-compat.test.cjs
"$target/release/wakequeue" --queue examples/demo/queue.json report --model demo-model-v2 --date 2026-12-31 --out "$scratch/report.json"
python3 -c 'import json,sys; assert isinstance(json.load(open(sys.argv[1], encoding="utf-8")),dict)' "$scratch/report.json"
printf '\n[6/6] Distribution file manifest\n'
cargo package --locked --list --allow-dirty >/dev/null
if [[ "$local_gate_incomplete" == 1 ]]; then
  echo 'No unexpected failures; local coverage is incomplete due to missing, skipped, empty or expected-failure checks. No hosted job was triggered.'
  exit 2
fi
echo 'Local quality gate passed. No hosted job, publication, or deployment was triggered.'
