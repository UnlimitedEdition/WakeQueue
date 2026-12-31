#!/usr/bin/env python3
"""Offline evaluation kit. The grader accepts data, never a command to run."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
SUITE = "wakequeue-lab-v1"
ARTIFACTS = ("TASK.md", "starter.py", "cases.json")
LIMIT = 2 * 1024 * 1024


class LabError(ValueError):
    """Invalid lab input; exit status 2."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj) -> bytes:
    return json.dumps(
        obj, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def strict_json(text):
    def pairs(rows):
        out = {}
        for k, v in rows:
            if k in out:
                raise LabError("duplicate JSON key")
            out[k] = v
        return out

    def invalid(token):
        raise LabError(f"invalid JSON number: {token}")

    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)


def read_limited(path: Path) -> bytes:
    with path.open("rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise LabError("input exceeds 2 MiB")
    return data


def lf(data: bytes) -> bytes:
    # Package digest is stable when Git checks files out with CRLF.
    return data.replace(b"\r\n", b"\n")


def ids():
    return sorted(
        d.name
        for d in (ROOT / "v1").iterdir()
        if d.is_dir() and re.fullmatch(r"[a-z][a-z0-9-]+", d.name)
    )


def task_path(name):
    if name not in ids():
        raise LabError("unknown task (use 'list')")
    return ROOT / "v1" / name


def freeze():
    files = ["protocol.py", "wqlab.py"] + [
        f"v1/{n}/{f}" for n in ids() for f in ARTIFACTS
    ]
    return {
        "suite": SUITE,
        "algorithm": "sha256; UTF-8 text with LF",
        "files": {f: digest(lf(read_limited(ROOT / f))) for f in files},
    }


def verified_manifest():
    pinned = strict_json(read_limited(ROOT / "manifest.json"))
    actual = freeze()
    if actual != pinned:
        raise LabError(
            "suite differs from manifest.json; use a clean release or a newly versioned suite"
        )
    return digest(canonical(actual))


def load_cases(name):
    rows = strict_json(read_limited(task_path(name) / "cases.json"))
    if not isinstance(rows, list) or not rows:
        raise LabError("invalid fixtures")
    if any(
        not isinstance(row, dict) or set(row) != {"id", "input", "expected"}
        for row in rows
    ):
        raise LabError("invalid fixture record")
    if len({r["id"] for r in rows}) != len(rows):
        raise LabError("duplicate fixture id")
    return {f"c{i:02d}": row for i, row in enumerate(rows, 1)}


def inputs(name):
    return b"".join(
        canonical({"case": key, "input": row["input"]}) + b"\n"
        for key, row in load_cases(name).items()
    )


def prepare(name: str, dest: Path):
    path = task_path(name)
    if dest.exists():
        raise LabError(f"destination exists: {dest}; choose a new folder")
    dest.mkdir(parents=True)
    shutil.copyfile(path / "starter.py", dest / "solution.py")
    shutil.copyfile(path / "TASK.md", dest / "TASK.md")
    shutil.copyfile(ROOT / "protocol.py", dest / "main.py")


def grade(name: str, raw: bytes, suite_sha: str):
    if len(raw) > LIMIT:
        raise LabError("answers exceed 2 MiB")
    cases = load_cases(name)
    got = {}
    for n, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        row = strict_json(line)
        if not isinstance(row, dict) or set(row) not in (
            {"case", "value"},
            {"case", "exception"},
        ):
            raise LabError(f"answers line {n}: invalid schema")
        key = row["case"]
        if not isinstance(key, str) or key not in cases or key in got:
            raise LabError(f"answers line {n}: duplicate or unknown case")
        if "exception" in row and row["exception"] is not True:
            raise LabError(f"answers line {n}: invalid exception marker")
        got[key] = row
    results = []
    for key, row in cases.items():
        if key not in got:
            state = "missing"
        elif "exception" in got[key]:
            state = "exception"
        elif canonical(row["expected"]) == canonical(got[key]["value"]):
            state = "pass"
        else:
            state = "mismatch"
        results.append({"case": key, "criterion": row["id"], "status": state})
    passed = sum(r["status"] == "pass" for r in results)
    return {
        "schema_version": 1,
        "suite": SUITE,
        "suite_sha256": suite_sha,
        "task": name,
        "input_sha256": digest(inputs(name)),
        "answers_sha256": digest(raw),
        "cases_passed": passed,
        "cases_total": len(cases),
        "outcome": "passed" if passed == len(cases) else "failed",
        "cases": results,
    }


def run_starters(suite_sha):
    """Execute only the bundled fingerprint-checked source, never candidate files."""
    all_scores = []
    for name in ids():
        with tempfile.TemporaryDirectory(prefix="wakequeue-starter-") as tmp:
            root = Path(tmp) / "task"
            prepare(name, root)
            start = time.monotonic_ns()
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(root / "main.py")],
                input=inputs(name),
                cwd=root,
                capture_output=True,
                timeout=10,
                check=False,
            )
            elapsed = (time.monotonic_ns() - start) // 1_000_000
            if proc.returncode != 0:
                raise LabError(
                    f"starter failed to execute: {name} (exit {proc.returncode})"
                )
            score = grade(name, proc.stdout, suite_sha)
            all_scores.append(
                {
                    "task": name,
                    "duration_ms": elapsed,
                    "answers_utf8": proc.stdout.decode("utf-8"),
                    "score": score,
                }
            )
    return {
        "schema_version": 1,
        "suite": SUITE,
        "suite_sha256": suite_sha,
        "kind": "unmodified-starter-baseline",
        "model": None,
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runtime": f"{platform.python_implementation()} {platform.python_version()}",
        "platform": f"{platform.system()} {platform.machine()}",
        "tasks": all_scores,
        "summary": {
            "tasks_passed": sum(r["score"]["outcome"] == "passed" for r in all_scores),
            "tasks": len(all_scores),
            "cases_passed": sum(r["score"]["cases_passed"] for r in all_scores),
            "cases": sum(r["score"]["cases_total"] for r in all_scores),
        },
    }


def audit(receipt, suite_sha):
    if (
        not isinstance(receipt, dict)
        or receipt.get("kind") != "unmodified-starter-baseline"
    ):
        raise LabError("unsupported receipt kind")
    if receipt.get("suite_sha256") != suite_sha or receipt.get("suite") != SUITE:
        raise LabError("receipt from a different suite")
    rows = receipt.get("tasks")
    if (
        not isinstance(rows, list)
        or any(not isinstance(r, dict) for r in rows)
        or [r.get("task") for r in rows] != ids()
    ):
        raise LabError("incomplete or reordered starter set")
    if receipt.get("model", "missing") is not None:
        raise LabError("a starter baseline must not be attributed to a model")
    for r in rows:
        if type(r.get("duration_ms")) is not int or r["duration_ms"] < 0:
            raise LabError("invalid duration metadata")
        if not isinstance(r.get("answers_utf8"), str):
            raise LabError("missing captured answers")
        actual = grade(r["task"], r["answers_utf8"].encode(), suite_sha)
        if canonical(actual) != canonical(r.get("score")):
            raise LabError(f"receipt verification failed: {r['task']}")
    summary = dict(
        tasks=len(rows),
        cases=sum(len(load_cases(n)) for n in ids()),
        tasks_passed=sum(r["score"]["outcome"] == "passed" for r in rows),
        cases_passed=sum(r["score"]["cases_passed"] for r in rows),
    )
    if canonical(summary) != canonical(receipt.get("summary")):
        raise LabError("receipt summary differs")
    return summary


def emit(obj):
    print(json.dumps(obj, ensure_ascii=True, indent=2, allow_nan=False))


def cli(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    cmds = p.add_subparsers(dest="cmd", required=True)
    cmds.add_parser("list", help="print the frozen task IDs")
    cmds.add_parser("check", help="verify all suite artifact fingerprints")
    arg = cmds.add_parser(
        "prepare", help="export a task handoff without grading fixtures"
    )
    arg.add_argument("task")
    arg.add_argument("directory", type=Path)
    arg = cmds.add_parser("inputs", help="emit JSONL inputs; no expected answers")
    arg.add_argument("task")
    arg = cmds.add_parser(
        "grade", help="score a UTF-8 JSONL data file; does not execute it"
    )
    arg.add_argument("task")
    arg.add_argument("answers", type=Path)
    arg = cmds.add_parser(
        "baseline", help="measure the fingerprint-checked bundled starters only"
    )
    arg.add_argument(
        "--out", type=Path, help="write NEW receipt file (never overwrite)"
    )
    arg = cmds.add_parser(
        "audit", help="regrade the raw outputs in a starter receipt, offline"
    )
    arg.add_argument("receipt", type=Path)
    opts = p.parse_args(argv)
    try:
        suite_sha = verified_manifest()
        if opts.cmd == "check":
            print(f"OK {SUITE} {suite_sha} ({len(ids())} tasks)")
        elif opts.cmd == "list":
            for n in ids():
                print(f"{n:18} {len(load_cases(n))} cases")
        elif opts.cmd == "prepare":
            prepare(opts.task, opts.directory)
            print(f"Prepared {opts.task}: TASK.md, solution.py, main.py")
        elif opts.cmd == "inputs":
            sys.stdout.buffer.write(inputs(opts.task))
        elif opts.cmd == "grade":
            report = grade(opts.task, read_limited(opts.answers), suite_sha)
            emit(report)
            return 0 if report["outcome"] == "passed" else 1
        elif opts.cmd == "baseline":
            output = run_starters(suite_sha)
            if opts.out:
                with opts.out.open("x", encoding="utf-8", newline="\n") as f:
                    json.dump(output, f, indent=2, ensure_ascii=True)
                    f.write("\n")
                emit(output["summary"])
            else:
                emit(output)
        elif opts.cmd == "audit":
            emit(audit(strict_json(read_limited(opts.receipt)), suite_sha))
        return 0
    except (
        LabError,
        OSError,
        ValueError,
        subprocess.TimeoutExpired,
        RecursionError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
