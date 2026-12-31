#!/usr/bin/env python3
"""Run only the built-in offline synthetic adapter tests, never external tools."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = ("postgres", "api-workflows")


def main():
    for name in ADAPTERS:
        location = ROOT / "adapters" / name
        print(f"Offline adapter tests: {name}", flush=True)
        subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
            cwd=location, check=True, timeout=120,
        )


if __name__ == "__main__":
    main()
