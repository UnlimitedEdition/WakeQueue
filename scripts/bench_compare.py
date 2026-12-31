#!/usr/bin/env python3
"""Alternate two trusted local release binaries on identical synthetic queues.

Manual local benchmark only. This is not a sandbox, a model benchmark, or
statistical certification. Do not give it an untrusted executable.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile
from time import perf_counter_ns

from bench_report import fixture

SIZES = (1, 100, 1000)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize_ns(samples):
    if not samples or any(type(x) is not int or x < 0 for x in samples):
        raise ValueError("invalid timing samples")
    ordered = sorted(samples)
    n = len(ordered)
    center = ordered[n // 2] * 2 if n % 2 else ordered[n // 2 - 1] + ordered[n // 2]
    return {"n": n, "median_twice_ns": center,
            "p95_ns": ordered[(95 * n + 99) // 100 - 1],
            "min_ns": ordered[0], "max_ns": ordered[-1]}


def invocation(binary, queue):
    return [str(binary), "--queue", str(queue), "report", "--model",
            "next-candidate", "--date", "2026-12-31"]


def measure(argv, directory):
    start = perf_counter_ns()
    subprocess.run(argv, cwd=directory, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=True, timeout=30)
    return perf_counter_ns() - start


def validate_report(data, n):
    report = json.loads(data)
    if (report["summary"]["total"] != n or len(report["tasks"]) != n
            or sum(len(row["attempts"]) for row in report["tasks"]) != 3*n):
        raise ValueError("unexpected synthetic report counts")


def run_pair(left, right, repeats, warmups):
    if (type(repeats) is not int or not 3 <= repeats <= 1000
            or type(warmups) is not int or not 0 <= warmups <= 20):
        raise ValueError("unsupported benchmark run counts")
    bins = {"left": left.resolve(strict=True), "right": right.resolve(strict=True)}
    source = Path(__file__).resolve().with_name("bench_report.py")
    binary_digests = {k: digest(v) for k, v in bins.items()}
    report = {"binary_sha256": binary_digests,
              "generator_sha256": digest(source),
              "host": f"{platform.system()} {platform.release()} ({platform.machine()})",
              "python": platform.python_version(), "warmups": warmups,
              "repeats": repeats, "order": "alternating AB/BA, fresh processes",
              "verification": "local_observation_not_certification",
              "workloads": []}
    with tempfile.TemporaryDirectory(prefix="wakequeue-paired-report-") as tmp:
        for size in SIZES:
            queue = Path(tmp) / f"queue-{size}.json"
            queue_bytes = json.dumps(fixture(size), separators=(",", ":")).encode()
            queue.write_bytes(queue_bytes)
            cmds = {k: invocation(v, queue) for k, v in bins.items()}
            outputs = {}
            def require_unchanged():
                if queue.read_bytes() != queue_bytes:
                    raise ValueError("synthetic benchmark input changed")
            for k, cmd in cmds.items():
                outputs[k] = subprocess.check_output(cmd, cwd=tmp, timeout=30)
                require_unchanged()
                validate_report(outputs[k], size)
            row = {"tasks": size, "attempts": 3*size,
                   "input_bytes": queue.stat().st_size, "input_sha256": digest(queue),
                   "output_bytes": {k: len(v) for k, v in outputs.items()},
                   "output_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in outputs.items()},
                   "output_bytes_equal": outputs["left"] == outputs["right"]}
            if not row["output_bytes_equal"]:
                # No comparison of latency for different serialized output.
                row["timing"] = None
                row["samples_ns"] = None
                report["workloads"].append(row)
                continue
            for i in range(warmups):
                for key in ("left", "right") if i % 2 == 0 else ("right", "left"):
                    measure(cmds[key], tmp)
                require_unchanged()
            samples = {"left": [], "right": []}
            for i in range(repeats):
                for key in ("left", "right") if i % 2 == 0 else ("right", "left"):
                    samples[key].append(measure(cmds[key], tmp))
                require_unchanged()
            row["timing"] = {k: summarize_ns(v) for k, v in samples.items()}
            row["samples_ns"] = samples
            report["workloads"].append(row)
    if {k: digest(v) for k, v in bins.items()} != binary_digests:
        raise ValueError("benchmark executable changed")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path, help="trusted local release executable")
    parser.add_argument("right", type=Path, help="trusted local release executable")
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--warmups", type=int, default=5)
    opts = parser.parse_args()
    if not 3 <= opts.runs <= 1000 or not 0 <= opts.warmups <= 20:
        parser.error("runs must be 3–1000 and warmups 0–20")
    print(json.dumps(run_pair(opts.left, opts.right, opts.runs, opts.warmups), indent=2))


if __name__ == "__main__":
    main()
