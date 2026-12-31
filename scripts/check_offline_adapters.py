#!/usr/bin/env python3
"""Run only built-in offline adapter tests; skipped checks are incomplete."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = (
    "postgres", "api-workflows", "i18n", "cargo-lock", "coverage", "pricing",
    "advisories", "calendar", "data-quality", "seo", "demo-pack", "db-growth",
    "job-observation", "doc-links", "license-inventory", "responsive", "schema-drift", "browser-observations", "index-compatibility", "result-contract", "route-coverage", "restore-observation", "distribution-integrity", "visual-regression", "lock-observation", "data-purpose", "secret-observation", "accessibility-contrast", "server-validation", "export-observation", "idempotency-observation", "complexity-metrics", "api-compatibility", "dependency-resilience",
)
# unittest's command-line runner ordinarily exits 0 on skips. This fixed
# built-in test driver retains the textual results and reports incomplete
# separately, without executing commands obtained from imported reports.
DRIVER = """import sys, unittest
suite = unittest.defaultTestLoader.discover('tests', pattern='test_*.py')
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful():
    sys.exit(1)
if result.testsRun == 0 or result.skipped or result.expectedFailures:
    sys.exit(2)
sys.exit(0)
"""


def main():
    if sys.version_info < (3, 11):
        print("Full offline adapter gate requires installed Python 3.11+ (tomllib).", file=sys.stderr)
        return 2
    incomplete = False
    failed = False
    for name in ADAPTERS:
        location = ROOT / "adapters" / name
        print(f"Offline adapter tests: {name}", flush=True)
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-c", DRIVER],
                cwd=location, check=False, timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired):
            print("Offline adapter test runner could not finish.", file=sys.stderr)
            failed = True
            continue
        if proc.returncode == 2:
            incomplete = True
        elif proc.returncode != 0:
            failed = True
    if failed:
        return 1
    if incomplete:
        print("No unexpected failures; full adapter gate is incomplete due to skipped, empty or expected-failure checks.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
