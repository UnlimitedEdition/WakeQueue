#!/usr/bin/env python3
"""Bridge validated lab evidence to the WakeQueue v1 task and attempt formats."""

from datetime import date, datetime
from pathlib import Path
import argparse
import re
import subprocess
import sys

import wqlab as lab


def git_base():
    repo = lab.ROOT.parent
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"],
        check=True,
        capture_output=True,
        timeout=10,
    )
    rev = head.stdout.decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", rev):
        raise lab.LabError("HEAD is not a full revision")
    # Verify both a clean tracked suite and that this is its tracked manifest.
    tracked = subprocess.run(
        ["git", "-C", str(repo), "show", f"{rev}:lab/manifest.json"],
        check=True,
        capture_output=True,
        timeout=10,
    )
    if lab.strict_json(tracked.stdout) != lab.freeze():
        raise lab.LabError("working lab suite differs from the committed suite")
    return rev


def nonnegative(n):
    out = int(n)
    if out < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest="cmd", required=True)
    t = cmd.add_parser(
        "task", help="emit a task pinned to this checkout's actual commit"
    )
    t.add_argument("name")
    t.add_argument("--review-on", type=date.fromisoformat, required=True)
    t.add_argument(
        "--seconds", type=nonnegative, required=True, help="elapsed time ceiling"
    )
    t.add_argument(
        "--tokens", type=nonnegative, required=True, help="explicit token ceiling"
    )
    t.add_argument(
        "--cost-micros",
        type=nonnegative,
        required=True,
        help="USD millionths; 0 means zero",
    )
    baseline = cmd.add_parser(
        "starter", help="emit a reported control from the audited starter receipt"
    )
    baseline.add_argument("name")
    a = cmd.add_parser(
        "attempt", help="grade captured answers and emit an externally reported attempt"
    )
    a.add_argument("name")
    a.add_argument("answers", type=Path)
    a.add_argument(
        "--runner", required=True, help="actual model+configuration or control label"
    )
    a.add_argument(
        "--recorded-at",
        required=True,
        help="actual attempt timestamp, ISO 8601 with timezone",
    )
    a.add_argument(
        "--duration-ms",
        type=nonnegative,
        required=True,
        help="actual duration, not a budget",
    )
    a.add_argument(
        "--cost-micros", type=nonnegative, help="actual USD millionths, omit if unknown"
    )
    a.add_argument("--tokens", type=nonnegative, help="actual usage, omit if unknown")
    a.add_argument(
        "--candidate-revision", help="actual revision of the candidate (optional)"
    )
    args = p.parse_args(argv)
    try:
        suite_sha = lab.verified_manifest()
        d = lab.task_path(args.name)
        if args.cmd == "task":
            if not (
                1 <= args.seconds <= 86400
                and args.tokens <= 10**9
                and args.cost_micros <= 10**12
                and args.review_on.year >= 1970
            ):
                raise lab.LabError("budget or review date outside WakeQueue v1 limits")
            content = (d / "TASK.md").read_text(encoding="utf-8")
            lines = content.splitlines()
            row = {
                "id": f"lab-{args.name}",
                "title": lines[0].removeprefix("# "),
                "description": lines[4],
                "base_revision": git_base(),
                "requirements": [
                    "Use only the standard library and edit only the handoff's solution.py.",
                    "Freeze the prompt, budget and runtime for comparable attempts.",
                ],
                "acceptance_criteria": [
                    line[2:] for line in lines if line.startswith("- ")
                ],
                "risk": "low",
                "review_on": args.review_on.isoformat(),
                "deadline": None,
                "budget": {
                    "max_runtime_seconds": args.seconds,
                    "max_tokens": args.tokens,
                    "max_cost_micros": args.cost_micros,
                },
                "demo": True,
            }
        elif args.cmd == "starter":
            raw = lab.read_limited(lab.ROOT / "evidence" / "starter-v1.json")
            receipt = lab.strict_json(raw)
            lab.audit(receipt, suite_sha)
            run = next(r for r in receipt["tasks"] if r["task"] == args.name)
            score = run["score"]
            row = {
                "model": "control/unmodified-starter",
                "recorded_at": receipt["measured_at"],
                "outcome": score["outcome"],
                "evidence_kind": "reported",
                "duration_ms": run["duration_ms"],
                "cost_micros": None,
                "tokens": None,
                "summary": f"Shipped starter, no model: {score['cases_passed']}/{score['cases_total']} cases passed. Duration covers the verifier process only.",
                "evidence": [
                    {
                        "name": "Raw captured JSONL answers",
                        "sha256": score["answers_sha256"],
                    },
                    {
                        "name": "Committed starter receipt",
                        "sha256": lab.digest(raw),
                        "location": "lab/evidence/starter-v1.json",
                    },
                ],
            }
        else:
            if not (
                args.runner.strip()
                and args.runner == args.runner.strip()
                and len(args.runner.encode()) <= 160
                and not any(ord(c) < 32 for c in args.runner)
            ):
                raise lab.LabError("invalid runner label")
            if (
                (args.cost_micros or 0) > 10**12
                or (args.tokens or 0) > 10**9
                or args.duration_ms > 604800000
            ):
                raise lab.LabError("measured resources outside WakeQueue v1 limits")
            ts = datetime.fromisoformat(args.recorded_at.replace("Z", "+00:00"))
            if ts.tzinfo is None or ts.year < 1970:
                raise lab.LabError(
                    "recorded-at needs a timezone and year 1970 or later"
                )
            if args.candidate_revision and not re.fullmatch(
                r"[0-9a-f]{40}|[0-9a-f]{64}", args.candidate_revision
            ):
                raise lab.LabError(
                    "candidate revision must be a full lowercase Git object ID"
                )
            score = lab.grade(args.name, lab.read_limited(args.answers), suite_sha)
            row = {
                "model": args.runner,
                "recorded_at": ts.isoformat(),
                "duration_ms": args.duration_ms,
                "outcome": score["outcome"],
                "evidence_kind": "reported",
                "tokens": args.tokens,
                "cost_micros": args.cost_micros,
                "summary": f"{score['cases_passed']}/{score['cases_total']} published lab cases passed; external execution.",
                "evidence": [
                    {"name": "Raw JSONL answers", "sha256": score["answers_sha256"]},
                    {"name": "Lab suite fingerprint", "sha256": suite_sha},
                    {
                        "name": "Grade (canonical compact sorted JSON)",
                        "sha256": lab.digest(lab.canonical(score)),
                    },
                ],
            }
            if args.candidate_revision:
                row["candidate_revision"] = args.candidate_revision
        lab.emit(row)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
