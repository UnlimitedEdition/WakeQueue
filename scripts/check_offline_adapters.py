#!/usr/bin/env python3
"""Run only the built-in offline synthetic adapter tests, never external tools."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = ("postgres", "api-workflows", "i18n", "cargo-lock", "coverage", "pricing", "advisories", "calendar", "data-quality", "seo", "demo-pack")


def main():
    if sys.version_info < (3, 11):
        print("Full offline adapter gate requires installed Python 3.11+ (tomllib).", file=sys.stderr)
        raise SystemExit(2)
    for name in ADAPTERS:
        location = ROOT / "adapters" / name
        print(f"Offline adapter tests: {name}", flush=True)
        subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
            cwd=location, check=True, timeout=120,
        )


if __name__ == "__main__":
    main()
