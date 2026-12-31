#!/usr/bin/env python3
"""Local integration controls for the fixed ordinal reference and native importer.

The caller supplies a trusted locally built WakeQueue executable. The inputs
are fixed fictional declarations; no executable/options come from a report.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "adapters" / "result-contract"))
from result_contract import private_check_run  # noqa: E402


def declared_result(execution, criterion, validity, reason, origin="reported"):
    return {"ordinal": 1, "execution": execution, "criterion": criterion,
            "evidence": {"origin": origin, "declared_validity": validity},
            "reason_code": reason}


def encode(results):
    plan = {"adapter": {"id": "api-workflows", "version": "ordinal-v1"},
            "context": {"base_commit": "a" * 40, "criteria_sha256": "b" * 64,
                        "input_sha256": "c" * 64, "environment_sha256": "d" * 64},
            "expected": [{"ordinal": 1, "required": True}]}
    payload = {"schema_version": 1, "plan": plan}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True,
                            separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
    envelope = {**payload, "plan_sha256": digest, "results": results}
    return json.dumps(envelope).encode()


def run(binary):
    cases = (
        ("claimed_pass", [declared_result("completed", "pass", "verified", None)], "indeterminate"),
        ("claimed_failure", [declared_result("completed", "fail", "verified", "criterion_failed")], "indeterminate"),
        ("missing_case", [], "not_run"),
        ("blocked_input", [declared_result("blocked", "indeterminate", "missing", "input_unavailable")], "blocked"),
        ("demo_pass", [declared_result("completed", "pass", "verified", None, "demo")], "indeterminate"),
    )
    passed = 0
    for name, results, verdict in cases:
        try:
            raw = encode(results)
            projected = private_check_run(raw)
            data = json.dumps(projected).encode()
            with tempfile.TemporaryDirectory(prefix="wakequeue-projection-") as tmp:
                location = Path(tmp)
                source = location / "input.json"
                source.write_bytes(data)
                queue = location / "no-queue.json"
                process = subprocess.run([str(binary), "--queue", str(queue), "check",
                                          "--input", str(source)],
                                         cwd=location, capture_output=True, timeout=10)
                if process.returncode != 0 or process.stderr or len(process.stdout) > 65536:
                    raise ValueError("native importer response")
                result = json.loads(process.stdout)
                expected = {"expected_count": 1, "required_count": 1,
                            "result_count": len(results),
                            "missing_required": 1 - len(results), "skips": 0,
                            "declared_verdict": verdict,
                            "verification": "unverified_import",
                            "gate": "indeterminate"}
                if (result != expected
                        or any(type(result[key]) is not type(value)
                               for key, value in expected.items())
                        or any(marker in process.stdout for marker in
                               (b"api-workflows", b"ordinal-v1", b"case-0001",
                                b"a" * 40, b"b" * 64, b"c" * 64, b"d" * 64))
                        or source.read_bytes() != data
                        or set(p.name for p in location.iterdir()) != {"input.json"}):
                    raise ValueError("native projection invariant")
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
            print(f"Projection control failed: {name}", file=sys.stderr)
            return 1
        passed += 1
    print(f"Result projection: {passed}/{len(cases)} passed; 0 failed; 0 skipped.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    binary = parser.parse_args().binary.resolve()
    if not binary.is_file():
        print("Trusted local binary unavailable.", file=sys.stderr)
        return 1
    return run(binary)


if __name__ == "__main__":
    raise SystemExit(main())
