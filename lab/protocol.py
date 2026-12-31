"""Reviewed handoff: a trusted operator runs this alongside their solution.py."""

import importlib.util
import json
from pathlib import Path
import sys


def main():
    # Explicit local path works even with python -I. This is not a sandbox.
    spec = importlib.util.spec_from_file_location(
        "candidate", Path(__file__).with_name("solution.py")
    )
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    for line in sys.stdin:
        row = json.loads(line)
        try:
            result = {"case": row["case"], "value": candidate.solve(row["input"])}
            output = json.dumps(result, ensure_ascii=True, allow_nan=False)
        except Exception:
            output = json.dumps({"case": row["case"], "exception": True})
        # Identical bytes on Windows and Unix make raw answer digests comparable.
        sys.stdout.buffer.write(output.encode("ascii") + b"\n")


if __name__ == "__main__":
    main()
