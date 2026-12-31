#!/usr/bin/env python3
"""Measure end-to-end local report generation on fixed illustrative queues.

This runs only the release executable supplied by the operator. No model is
called. The input is generated locally; no repository or user data is read.
"""
import argparse
import json
import math
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter_ns


def fixture(n):
    tasks = []
    for i in range(n):
        task = {
            "id": f"example-{i:04d}", "title": f"Parser fixture {i}",
            "description": "Synthetic task for a reproducible CLI timing.",
            "base_revision": "a" * 40,
            "requirements": ["Preserve valid rows.", "Reject invalid input."],
            "acceptance_criteria": ["Known fixtures produce the expected result."],
            "risk": "high" if i % 17 == 0 else "low",
            "review_on": "2026-12-15",
            "deadline": "2026-12-31" if i % 11 == 0 else None,
            "budget": {"max_runtime_seconds": 60, "max_cost_micros": 500000,
                       "max_tokens": 10000}, "demo": True,
        }
        attempts = [{
            "model": f"demo-candidate-{j}", "recorded_at": f"2026-12-{10+j:02d}T12:00:00Z",
            "outcome": "passed" if j == 3 and i % 5 == 0 else "failed",
            "evidence_kind": "demo", "duration_ms": 1200 + j,
            "cost_micros": None, "tokens": None,
            "summary": "Illustrative attempt; not a model run.",
            "evidence": [{"name": "illustrative reference", "location": "fixture.txt"}],
        } for j in (1, 2, 3)]
        tasks.append({"task": task, "attempts": attempts})
    return {"schema_version": 1, "tasks": tasks}


def timed(argv):
    begin = perf_counter_ns()
    subprocess.run(argv, stdout=subprocess.DEVNULL, check=True)
    return (perf_counter_ns() - begin) / 1000000


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="path to a locally built WakeQueue release binary")
    parser.add_argument("--runs", type=int, default=25, help="timed repeats after the first run")
    opts = parser.parse_args()
    if not 3 <= opts.runs <= 1000:
        parser.error("--runs must be between 3 and 1000")
    binary = opts.binary.resolve(strict=True)
    print(f"OS: {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"Python: {platform.python_version()} | timed repeats: {opts.runs}")
    print("tasks    input KiB  output KiB    first ms   median ms      p95 ms")
    with tempfile.TemporaryDirectory() as tmp:
        for n in (1, 100, 1000):
            queue = Path(tmp) / f"queue-{n}.json"
            queue.write_text(json.dumps(fixture(n), separators=(",", ":")), encoding="utf-8")
            cmd = [str(binary), "--queue", str(queue), "report", "--model",
                   "next-candidate", "--date", "2026-12-31"]
            first = timed(cmd)
            # Check the complete report separately so the timings do not include
            # Python parsing or transfer across a stdout pipe.
            output = subprocess.check_output(cmd, timeout=60)
            report = json.loads(output)
            assert report["summary"]["total"] == n
            assert len(report["tasks"]) == n
            assert sum(len(t["attempts"]) for t in report["tasks"]) == 3*n
            times = sorted(timed(cmd) for _ in range(opts.runs))
            p95 = times[math.ceil(len(times)*0.95)-1]
            print(f"{n:5} {queue.stat().st_size/1024:12.1f} {len(output)/1024:11.1f}"
                  f" {first:12.2f} {statistics.median(times):11.2f} {p95:11.2f}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError, AssertionError) as exc:
        sys.exit(f"benchmark failed: {exc}")
