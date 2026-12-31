#!/usr/bin/env python3
"""Independent, offline CheckRun conformance suite for an explicitly supplied binary."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ERROR = b"Error: invalid or unreadable check report\n"
TIMEOUT_SECONDS = 20
FILE_TIMEOUT_SECONDS = 5
MAX_RESPONSE_BYTES = 64 * 1024
SUMMARY_TYPES = {
    "expected_count": int,
    "required_count": int,
    "result_count": int,
    "missing_required": int,
    "skips": int,
    "declared_verdict": str,
    "verification": str,
    "gate": str,
}


class ConformanceFailure(Exception):
    """A short explanation that never contains untrusted report contents."""


class NotSupported(Exception):
    """A platform-dependent fixture could not be created; never a pass."""


def require(condition, message):
    if not condition:
        raise ConformanceFailure(message)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "duplicate JSON key")
        obj[key] = value
    return obj


def invalid_constant(_):
    raise ConformanceFailure("non-JSON numeric constant")


def load_json(payload):
    try:
        return json.loads(
            payload, object_pairs_hook=unique_object, parse_constant=invalid_constant
        )
    except (ValueError, UnicodeError, RecursionError):
        raise ConformanceFailure("invalid JSON") from None


def canonical_json(document):
    return (
        json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        + "\n"
    ).encode("utf-8")


def verify_summary(summary):
    require(type(summary) is dict, "report is not a JSON object")
    require(set(summary) == set(SUMMARY_TYPES), "unexpected summary fields")
    for name, expected_type in SUMMARY_TYPES.items():
        require(type(summary[name]) is expected_type, f"wrong type for {name}")
        if expected_type is int:
            require(summary[name] >= 0, f"negative {name}")
    require(
        summary["declared_verdict"] in {"pass", "fail", "indeterminate", "not_run", "blocked"},
        "unknown declared verdict",
    )
    require(summary["verification"] == "unverified_import", "import marked verified")
    require(summary["gate"] == "indeterminate", "import assigned an affirmative gate")


def read_static(relative):
    path = Path(relative)
    require(
        len(path.parts) == 2
        and path.parts[0] == "cases"
        and re.fullmatch(r"[a-z][a-z0-9-]*\.json", path.name) is not None,
        "unsafe fixture path",
    )
    file = HERE / path
    require(not file.is_symlink() and file.is_file(), "fixture absent or symlinked")
    require(file.resolve().parent == HERE / "cases", "fixture outside corpus directory")
    return file.read_bytes()


def case_payload(case):
    if "file" in case:
        require("recipe" not in case, "ambiguous fixture input")
        return read_static(case["file"])

    recipe = case["recipe"]
    data = read_static(recipe["base"])
    if recipe["kind"] == "pad_to_bytes":
        size = recipe["size"]
        require(type(size) is int and len(data) <= size <= 2**20 + 1, "invalid size recipe")
        return data + b" " * (size - len(data))

    if recipe["kind"] == "many_cases":
        document = load_json(data)
        n, m = recipe["expected"], recipe["results"]
        require(
            type(n) is int and type(m) is int and 0 <= n <= 1001 and 0 <= m <= 1001,
            "invalid case-count recipe",
        )
        document["expected"] = [{"id": f"case-{i:04d}", "required": True} for i in range(n)]
        document["results"] = [
            {
                "id": f"case-{i:04d}",
                "execution": "completed",
                "criterion": "pass",
                "evidence": {"origin": "measured", "validity": "verified"},
            }
            for i in range(m)
        ]
        return canonical_json(document)

    raise ConformanceFailure("unknown fixture recipe")


def read_corpus():
    manifest = load_json((HERE / "manifest.json").read_bytes())
    require(manifest["manifest_version"] == 1, "unsupported fixture manifest version")
    fixtures = manifest["fixtures"]
    require(type(fixtures) is list and bool(fixtures), "empty or malformed fixture list")
    require(manifest["fixtures_count"] == len(fixtures), "fixture count mismatch")
    names = set()
    paths = set()
    for case in fixtures:
        name = case["name"]
        require(re.fullmatch(r"[a-z][a-z0-9-]*", name) is not None, "invalid case name")
        require(name not in names, "duplicate fixture name")
        names.add(name)
        if "file" in case:
            require(case["file"] == f"cases/{name}.json", "fixture name/path mismatch")
            paths.add(case["file"])
        require(case["exit"] in (0, 1) and type(case["exit"]) is int, "invalid expected exit")
        require(bool(case["note"]), "missing design note")
        if case["exit"] == 0:
            verify_summary(case["summary"])
        else:
            require("summary" not in case, "invalid input has an expected report")
        payload = case_payload(case)
        require(len(payload) == case["bytes"], "fixture byte count mismatch")
        require(hashlib.sha256(payload).hexdigest() == case["sha256"], "fixture digest mismatch")
    present = {
        file.relative_to(HERE).as_posix()
        for file in (HERE / "cases").iterdir()
        if file.is_file() or file.is_symlink()
    }
    require(present == paths, "unexpected or missing physical fixture file")
    boundaries = manifest["file_boundaries"]
    require(type(boundaries) is list and len(boundaries) == manifest["file_boundaries_count"],
            "file boundary count mismatch")
    kinds = set()
    for boundary in boundaries:
        name, kind = boundary["name"], boundary["kind"]
        require(re.fullmatch(r"[a-z][a-z0-9-]*", name) is not None and name not in names,
                "invalid or duplicate file boundary name")
        names.add(name)
        require(kind in {"missing", "directory", "symlink", "fifo"} and kind not in kinds,
                "invalid or duplicate file boundary kind")
        kinds.add(kind)
        require(boundary["exit"] == 1 and type(boundary["exit"]) is int,
                "file boundaries must reject")
        require(bool(boundary["note"]), "missing file boundary design note")
        if kind == "symlink":
            require(boundary["target_fixture"] in paths, "unfrozen symlink target fixture")
    require(kinds == {"missing", "directory", "symlink", "fifo"}, "file boundary set incomplete")
    return fixtures, boundaries


def invoke(binary, directory, input_path, timeout_seconds):
    # Explicit trusted executable only; this is not an OS sandbox.
    environment = {"TMP": str(directory), "TEMP": str(directory), "TMPDIR": str(directory)}
    for name in ("SYSTEMROOT", "WINDIR"):
        if name in os.environ:
            environment[name] = os.environ[name]
    try:
        result = subprocess.run(
            [str(binary), "check", "--input", str(input_path)],
            cwd=directory,
            env=environment,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ConformanceFailure("check command timeout") from None
    except OSError:
        raise ConformanceFailure("check command could not execute") from None
    require(
        len(result.stdout) <= MAX_RESPONSE_BYTES and len(result.stderr) <= MAX_RESPONSE_BYTES,
        "response exceeded conformance output bound",
    )
    return result


def verify_rejected(result):
    require(result.returncode == 1, "unexpected rejection process exit")
    require(result.stdout == b"", "rejected report wrote stdout")
    require(
        result.stderr.replace(b"\r\n", b"\n") == ERROR,
        "rejected report did not use the fixed sanitized error",
    )


def execute_case(binary, case):
    payload = case_payload(case)
    with tempfile.TemporaryDirectory(prefix="wakequeue-conformance-") as temp:
        directory = Path(temp)
        input_path = directory / "fixture with spaces.json"
        input_path.write_bytes(payload)
        result = invoke(binary, directory, input_path, TIMEOUT_SECONDS)
        require(result.returncode == case["exit"], "unexpected process exit")
        require(input_path.is_file() and not input_path.is_symlink(), "input removed or replaced")
        require(input_path.read_bytes() == payload, "input modified")
        require(
            set(directory.iterdir()) == {input_path},
            "check command created unexpected working-directory artifacts",
        )

        if case["exit"] == 1:
            verify_rejected(result)
            return

        require(result.stderr == b"", "accepted report wrote stderr")
        actual = load_json(result.stdout)
        verify_summary(actual)
        for field in SUMMARY_TYPES:
            require(actual[field] == case["summary"][field], f"{field} mismatch")


def execute_file_boundary(binary, boundary):
    kind = boundary["kind"]
    with tempfile.TemporaryDirectory(prefix="wakequeue-file-boundary-") as temp:
        directory = Path(temp)
        input_path = directory / "boundary with spaces.json"
        intended = set()
        target = None
        payload = None
        if kind == "directory":
            input_path.mkdir()
        elif kind == "symlink":
            target = directory / "valid-local-target.json"
            payload = read_static(boundary["target_fixture"])
            target.write_bytes(payload)
            intended.add(target)
            try:
                input_path.symlink_to(target)
            except NotImplementedError:
                raise NotSupported("symlink creation is unavailable") from None
            except OSError as error:
                if os.name == "nt" and getattr(error, "winerror", None) in {1, 50, 1314}:
                    raise NotSupported("Windows symlink privilege or support unavailable") from None
                raise ConformanceFailure("could not create local symlink fixture") from None
        elif kind == "fifo":
            if not hasattr(os, "mkfifo"):
                raise NotSupported("FIFO fixture is unsupported on this platform")
            os.mkfifo(input_path, mode=0o600)
        if kind != "missing":
            intended.add(input_path)
            before = input_path.lstat()
        original_link = os.readlink(input_path) if kind == "symlink" else None

        result = invoke(binary, directory, input_path, FILE_TIMEOUT_SECONDS)
        verify_rejected(result)
        require(set(directory.iterdir()) == intended, "unexpected artifact or modified path set")

        if kind == "missing":
            require(not input_path.exists() and not input_path.is_symlink(), "missing path created")
        else:
            after = input_path.lstat()
            require((before.st_dev, before.st_ino, before.st_mode) ==
                    (after.st_dev, after.st_ino, after.st_mode), "input path replaced")
            if kind == "directory":
                require(stat.S_ISDIR(after.st_mode) and not list(input_path.iterdir()),
                        "directory fixture changed")
            elif kind == "symlink":
                require(stat.S_ISLNK(after.st_mode) and os.readlink(input_path) == original_link,
                        "symlink fixture changed")
                require(target.read_bytes() == payload, "symlink target changed")
            elif kind == "fifo":
                # Never open/read the FIFO, even during verification.
                require(stat.S_ISFIFO(after.st_mode), "FIFO fixture changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--binary", type=Path, help="Path to the compiled WakeQueue executable")
    group.add_argument("--validate-only", action="store_true", help="Check fixture integrity only")
    args = parser.parse_args()
    try:
        fixtures, boundaries = read_corpus()
    except (ConformanceFailure, OSError, KeyError, TypeError, AttributeError) as error:
        message = str(error) if isinstance(error, ConformanceFailure) else "malformed corpus"
        print(f"CORPUS INVALID: {message}", file=sys.stderr)
        return 1

    accepts = sum(case["exit"] == 0 for case in fixtures)
    rejects = len(fixtures) - accepts
    if args.validate_only:
        print(f"CORPUS VALID: {len(fixtures)} JSON cases ({accepts} accepted, {rejects} rejected)")
        print(f"File boundary definitions: {len(boundaries)}; product conformance was not executed.")
        return 0

    binary = args.binary.resolve()
    if not binary.is_file():
        print("Product conformance not executed: executable missing.", file=sys.stderr)
        return 1

    failures = 0
    for case in fixtures:
        try:
            execute_case(binary, case)
        except (ConformanceFailure, OSError) as error:
            message = str(error) if isinstance(error, ConformanceFailure) else "fixture IO failed"
            failures += 1
            print(f"FAIL {case['name']}: {message}")
        else:
            print(f"PASS {case['name']}")
    skipped = 0
    for boundary in boundaries:
        try:
            execute_file_boundary(binary, boundary)
        except NotSupported as error:
            skipped += 1
            print(f"SKIP {boundary['name']}: {error}")
        except (ConformanceFailure, OSError) as error:
            message = str(error) if isinstance(error, ConformanceFailure) else "fixture IO failed"
            failures += 1
            print(f"FAIL {boundary['name']}: {message}")
        else:
            print(f"PASS {boundary['name']}")
    total = len(fixtures) + len(boundaries)
    print(f"Product conformance: {total-failures-skipped}/{total} passed; "
          f"{failures} failed; {skipped} skipped.")
    # Exit 0 is reserved for a fully executed passing conformance suite.
    # Missing platform capability is not a failed product behavior, but it is
    # incomplete conformance and must not silently open a release gate.
    return 1 if failures else 2 if skipped else 0


if __name__ == "__main__":
    sys.exit(main())
