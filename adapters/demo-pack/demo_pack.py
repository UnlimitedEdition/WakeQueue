"""Fixed, reviewed synthetic adapter demo; not a general command or plugin runner."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, BinaryIO

STDOUT_LIMIT = 256 * 1024
STDERR_LIMIT = 16 * 1024
FILE_LIMIT = 2 * 1024 * 1024
TOTAL_INPUT_LIMIT = 8 * 1024 * 1024
TIMEOUT_SECONDS = 10
CLEANUP_SECONDS = 1

# Only these reviewed source and fixture bytes may be staged for the demo.
# A deliberate adapter/fixture change needs a reviewed pin update.
FILE_SHA256 = {
    "adapters/api-workflows/api_snapshot_check.py": "0c02ae096f092ca434904795d60773165a2f970d5d49b2739535a901436a8c14",
    "adapters/api-workflows/fixtures/database-unavailable.json": "d6abf8ec489780a6eea0d589dbaa3d29f7557d0550bc4c5f3c30ea43a8948591",
    "adapters/api-workflows/fixtures/http200-wrong-counter.json": "8c628e5b0ef07a5764ee5f53f0670f7907b25ee6915784a0c880152e2ad428d8",
    "adapters/api-workflows/fixtures/not-run.json": "a25a92cdc1602b5e24966b615adeab8a900396bd45493881840f1c30896b7779",
    "adapters/api-workflows/fixtures/pass.json": "b97f5f5d60583b715cafe738b3309ab67657e864c3fc4f24a29441bd2e625bad",
    "adapters/api-workflows/fixtures/plan.json": "a5e0ec3c47f2fb337598bc7956a7c82a7fba155e927cfeae8c2af12faf2764a1",
    "adapters/cargo-lock/cargo_lock_diff.py": "0385452b4d9054af3f6033ed9e0daf420cb98a2e578ab40f2ecbbed82bdd2bb0",
    "adapters/cargo-lock/fixtures/ambiguous/Cargo.lock": "d08348906e5e924b9f977324071977f2b08747895caee0c597280eab2347c72a",
    "adapters/cargo-lock/fixtures/before/Cargo.lock": "49386d86d3b0d4dc3e0e1787ff0a097f6be6d8051fe7a3f72486232ee9008962",
    "adapters/cargo-lock/fixtures/transitive/Cargo.lock": "1929aa3dd069353c5185c4661f658826f6415146b19d7320ec9bd38e0cf927d2",
    "adapters/coverage/fixtures/empty.info": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "adapters/coverage/fixtures/partial.info": "964dfb4d41be867111723bd44c86f6fc68ec4c68958752c15bad6b9f0eaca916",
    "adapters/coverage/fixtures/synthetic-7-of-10.info": "7c3317516084ad854c03273ce2d9f93f11eb0fd1744f28bbcdc12d5e5e77c0fb",
    "adapters/coverage/lcov_offline.py": "a91b4419d3835776dee42e4fd8c1d4f4157301963a9206381eef5a958db7c995",
    "adapters/i18n/fixtures/equal.json": "1a3ca55d2670b58025a36441593bfc1522759aa0d28b82818ce500d5d904f643",
    "adapters/i18n/fixtures/gaps.json": "6558c0871b2f6e1e0d9ac35aa983288a0ef91dad108fd3857953ee341a080e5b",
    "adapters/i18n/fixtures/unsupported.json": "4b796e8c29255745e2eb0e7c228b8679b5b0016ac46d8954e778af91342f8cfe",
    "adapters/i18n/parity.py": "bc6ed745620a66efb728a76387c367e6bb57ee62f9dacf0f965a2f1711623857",
    "adapters/postgres/fixtures/invalid-raw-field.json": "df9468807cd9364281fde80b53679cae395bead9ab740852a12c4ff8b25c2220",
    "adapters/postgres/fixtures/synthetic-v1.json": "f9f098bb8f77b1b9d08f620178b22fb8c1f2fb9d6d4e51e199f7ca83c9969f35",
    "adapters/postgres/postgres_offline.py": "f5a62a9a59bd4f2d6a1dc59ab3df7bac912f0ccd46a7b21692cc3281e69632d0",
    "adapters/pricing/fixtures/known-cases.json": "8f16fc2e63c1a3daa010a0346994441f527327d30eb6ccd69525c4e4b58c9faf",
    "adapters/pricing/fixtures/unsupported-policy.json": "f461a33904c13a23c950642037b20bfad6df335706fbc2b7fadc6bf4150833d3",
    "adapters/pricing/fixtures/wrong-expected.json": "752278b2fe61661e5d36798d2874887a838b941a3cd24466f44bf34f8502c5bd",
    "adapters/pricing/pricing_check.py": "eb533eeb7f0159fbb038e7c6380c1f64f8d0b246532d39a11d956aba5f55b7a6",
}

RESULTS = (
    "matched_expected", "mismatch", "timeout", "output_limit",
    "subprocess_error", "bundle_unavailable", "bundle_mismatch",
)


@dataclass(frozen=True)
class Control:
    module: str
    outcome: str
    script: str
    args: tuple[str, ...]
    stdin: str | None
    exit_code: int


def path(relative: str) -> str:
    """Internal allowlist helper; never accepts command-line data."""
    return "adapters/" + relative


def api_control(outcome: str, filename: str, exit_code: int) -> Control:
    return Control("api_workflows", outcome, path("api-workflows/api_snapshot_check.py"),
                   (path("api-workflows/fixtures/plan.json"), path("api-workflows/fixtures/" + filename)),
                   None, exit_code)


def stdin_control(module: str, outcome: str, script: str, fixture: str) -> Control:
    return Control(module, outcome, path(script), (), path(fixture), 0)


def cargo_control(outcome: str, target: str, exit_code: int) -> Control:
    return Control("cargo_lock", outcome, path("cargo-lock/cargo_lock_diff.py"), (
        "--before", path("cargo-lock/fixtures/before/Cargo.lock"),
        "--after", path("cargo-lock/fixtures/" + target + "/Cargo.lock"),
        "--root-name", "project", "--before-root-version", "1.0.0", "--after-root-version", "1.0.0",
    ), None, exit_code)


def coverage_control(outcome: str, filename: str, exit_code: int) -> Control:
    return Control("coverage", outcome, path("coverage/lcov_offline.py"),
                   (path("coverage/fixtures/" + filename),), None, exit_code)


CONTROLS = (
    Control("postgres", "projected_review_candidates", path("postgres/postgres_offline.py"),
            (path("postgres/fixtures/synthetic-v1.json"),), None, 0),
    Control("postgres", "unexpected_projection_field_rejected", path("postgres/postgres_offline.py"),
            (path("postgres/fixtures/invalid-raw-field.json"),), None, 2),
    api_control("expected_synthetic_effect_matched", "pass.json", 0),
    api_control("http_200_wrong_effect_detected", "http200-wrong-counter.json", 2),
    api_control("missing_snapshot_blocked", "database-unavailable.json", 3),
    api_control("not_run_preserved", "not-run.json", 3),
    stdin_control("i18n", "dictionary_parity_matched", "i18n/parity.py", "i18n/fixtures/equal.json"),
    stdin_control("i18n", "dictionary_gaps_detected", "i18n/parity.py", "i18n/fixtures/gaps.json"),
    stdin_control("i18n", "unsupported_placeholder_indeterminate", "i18n/parity.py", "i18n/fixtures/unsupported.json"),
    cargo_control("no_declared_graph_change", "before", 0),
    cargo_control("transitive_identity_change_observed", "transitive", 0),
    cargo_control("ambiguous_reference_inconclusive", "ambiguous", 3),
    coverage_control("declared_seven_of_ten_lines", "synthetic-7-of-10.info", 0),
    coverage_control("partial_coverage_percentage_unknown", "partial.info", 0),
    coverage_control("empty_coverage_blocked", "empty.info", 3),
    stdin_control("pricing", "synthetic_arithmetic_controls_matched", "pricing/pricing_check.py", "pricing/fixtures/known-cases.json"),
    stdin_control("pricing", "wrong_reference_arithmetic_detected", "pricing/pricing_check.py", "pricing/fixtures/wrong-expected.json"),
    stdin_control("pricing", "unsupported_arithmetic_policy_indeterminate", "pricing/pricing_check.py", "pricing/fixtures/unsupported-policy.json"),
)


class BundleIssue(ValueError):
    pass


class Mismatch(ValueError):
    pass


def assert_equal(actual: Any, expected: Any) -> None:
    """Compare typed JSON values; bool/int equivalence must not hide a mismatch."""
    if type(actual) is not type(expected):
        raise Mismatch()
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            raise Mismatch()
        for key in expected:
            assert_equal(actual[key], expected[key])
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            raise Mismatch()
        for value, reference in zip(actual, expected):
            assert_equal(value, reference)
    elif actual != expected:
        raise Mismatch()


def assert_shape(document: Any, keys: set[str]) -> None:
    if type(document) is not dict or set(document) != keys:
        raise Mismatch()


def pins_for_controls() -> set[str]:
    used = set()
    for control in CONTROLS:
        used.add(control.script)
        used.update(arg for arg in control.args if arg.startswith("adapters/"))
        if control.stdin is not None:
            used.add(control.stdin)
    return used


def read_pinned(root: Path, relative: str, digest: str) -> bytes:
    # Fixed identifiers only. Reject final and parent symlinks/reparse points
    # inside the checked-out bundle, and verify the bytes actually staged.
    parts = relative.split("/")
    current = root
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    for index, part in enumerate(parts):
        current = current / part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & reparse:
            raise BundleIssue("bundle_mismatch")
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise BundleIssue("bundle_mismatch")
    if not stat.S_ISREG(info.st_mode) or info.st_size > FILE_LIMIT:
        raise BundleIssue("bundle_mismatch")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(current, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(opened.st_mode) or opened.st_size > FILE_LIMIT
            or getattr(opened, "st_file_attributes", 0) & reparse
            or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)
        ):
            raise BundleIssue("bundle_mismatch")
        data = stream.read(FILE_LIMIT + 1)
    if len(data) > FILE_LIMIT or hashlib.sha256(data).hexdigest() != digest:
        raise BundleIssue("bundle_mismatch")
    return data


def stage_reviewed_files(root: Path, stage: Path) -> None:
    if pins_for_controls() != set(FILE_SHA256):
        raise BundleIssue("bundle_mismatch")
    total = 0
    # Complete preflight and staging precede every subprocess launch.
    for relative, digest in FILE_SHA256.items():
        try:
            data = read_pinned(root, relative, digest)
        except OSError as exc:
            raise BundleIssue("bundle_unavailable") from exc
        total += len(data)
        if total > TOTAL_INPUT_LIMIT:
            raise BundleIssue("bundle_mismatch")
        destination = stage.joinpath(*relative.split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(data)


@dataclass(frozen=True)
class Capture:
    state: str
    exit_code: int | None
    stdout: bytes = b""
    stderr: bytes = b""


def _capture_process(command: list[str], *, cwd: Path, stdin: BinaryIO | int,
                     timeout: float = TIMEOUT_SECONDS,
                     stdout_limit: int = STDOUT_LIMIT,
                     stderr_limit: int = STDERR_LIMIT) -> Capture:
    """Private bounded child capture; production callers use only CONTROLS."""
    # -I/-S prevent environment/user-site module injection. Keep only the OS
    # variables needed to start an already installed Windows Python.
    env = {name: os.environ[name] for name in ("SystemRoot", "SYSTEMROOT", "WINDIR") if name in os.environ}
    try:
        process = subprocess.Popen(
            command, cwd=cwd, env=env, stdin=stdin,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, shell=False,
        )
    except (OSError, ValueError):
        return Capture("subprocess_error", None)
    exceeded = threading.Event()
    read_error = threading.Event()
    buffers = [bytearray(), bytearray()]

    def drain(stream: BinaryIO, limit: int, buffer: bytearray) -> None:
        try:
            while True:
                chunk = stream.read(min(16_384, limit - len(buffer) + 1))
                if not chunk:
                    return
                if len(buffer) + len(chunk) > limit:
                    exceeded.set()
                    return
                buffer.extend(chunk)
        except (OSError, ValueError):
            read_error.set()
        finally:
            stream.close()

    threads = [
        threading.Thread(target=drain, args=(process.stdout, stdout_limit, buffers[0]), daemon=True),
        threading.Thread(target=drain, args=(process.stderr, stderr_limit, buffers[1]), daemon=True),
    ]
    for thread in threads:
        thread.start()

    deadline = time.monotonic() + timeout
    state = "completed"
    while process.poll() is None:
        if exceeded.is_set():
            state = "output_limit"
            break
        if read_error.is_set():
            state = "subprocess_error"
            break
        if time.monotonic() >= deadline:
            state = "timeout"
            break
        time.sleep(0.01)
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            state = "subprocess_error"
    try:
        process.wait(timeout=CLEANUP_SECONDS)
    except subprocess.TimeoutExpired:
        state = "subprocess_error"
    for thread in threads:
        thread.join(timeout=CLEANUP_SECONDS)
    if exceeded.is_set():
        state = "output_limit"
    elif read_error.is_set() or any(thread.is_alive() for thread in threads):
        state = "subprocess_error"
    if state != "completed":
        return Capture(state, process.returncode)
    return Capture("completed", process.returncode, bytes(buffers[0]), bytes(buffers[1]))


def _run_control(stage: Path, control: Control) -> Capture:
    if control not in CONTROLS:
        return Capture("subprocess_error", None)
    command = [sys.executable, "-I", "-B", "-S", str(stage / control.script), *control.args]
    if control.stdin is None:
        return _capture_process(command, cwd=stage, stdin=subprocess.DEVNULL)
    try:
        with (stage / control.stdin).open("rb") as source:
            return _capture_process(command, cwd=stage, stdin=source)
    except OSError:
        return Capture("subprocess_error", None)


def strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise Mismatch()
        result[key] = value
    return result


def numeric_int(token: str) -> int:
    if len(token.lstrip("-")) > 20:
        raise Mismatch()
    return int(token)


def numeric_float(token: str) -> float:
    if len(token) > 64:
        raise Mismatch()
    value = float(token)
    if not math.isfinite(value):
        raise Mismatch()
    return value


def reject_constant(_: str) -> None:
    raise Mismatch()


def parse_output(data: bytes) -> dict[str, Any]:
    # Output bytes are bounded before decoding. Never echo parser diagnostics.
    value = json.loads(data.decode("utf-8", errors="strict"), object_pairs_hook=strict_object,
                       parse_int=numeric_int, parse_float=numeric_float, parse_constant=reject_constant)
    if type(value) is not dict:
        raise Mismatch()
    assert_equal(value["schema_version"], 1)
    return value


def postgres_facts(data: dict[str, Any]) -> dict[str, int]:
    assert_shape(data, {"catalog", "database_connected", "database_mutated", "evidence", "plans",
                        "schema_version", "source_reported", "sql_executed", "traces"})
    for key in ("database_connected", "database_mutated", "sql_executed"):
        assert_equal(data[key], False)
    assert_equal(data["evidence"], "offline_projection_unverified")
    assert_equal(data["source_reported"], "synthetic")
    catalog = data["catalog"]
    assert_equal(catalog["indexes_examined"], 19)
    groups = catalog["duplicate_definition_review"]
    assert_equal([row["status"] for row in groups], ["unknown", "candidate", "unknown"])
    assert_equal([row["reason_codes"] for row in groups], [
        ["constraint_owned_or_unknown"], ["identical_declared_definition"], ["index_not_ready_valid_live"]
    ])
    scans = catalog["zero_scan_review"]
    assert_equal(dict(Counter(row["status"] for row in scans)), {"candidate": 14, "unknown": 5})
    plans = data["plans"]
    assert_equal([plan["mode"] for plan in plans], ["estimated", "observed"])
    assert_equal([node["status"] for node in plans[0]["nodes"]], ["unknown"])
    assert_equal([node["status"] for node in plans[1]["nodes"]], ["candidate", "observed", "unknown", "observed"])
    assert_equal(plans[1]["nodes"][0]["reason_code"], "declared_row_estimate_threshold_exceeded")
    assert_equal(plans[1]["nodes"][0]["ratio"], 1_000.0)
    traces = data["traces"]
    assert_equal([trace["status"] for trace in traces], ["candidate", "observed", "unknown"])
    assert_equal(traces[0]["query_reviews"][0]["reason_code"], "repeated_query_growth_threshold_exceeded")
    assert_equal(traces[0]["query_reviews"][0]["small_median_calls"], 10.0)
    assert_equal(traces[0]["query_reviews"][0]["large_median_calls"], 60.0)
    assert_equal(traces[2]["reason_codes"], ["request_correlation_mismatch"])
    return {
        "declared_indexes_examined": 19,
        "duplicate_definition_review_candidates": 1,
        "zero_scan_review_candidates": 14,
        "row_estimate_review_candidates": 1,
        "repeated_query_growth_candidates": 1,
        "trace_unknown": 1,
    }


def api_facts(data: dict[str, Any], outcome: str) -> dict[str, Any]:
    assert_shape(data, {"complete", "evidence_kind", "findings", "format", "metrics", "schema_version", "status"})
    assert_equal(data["format"], "wakequeue.api_snapshot_result")
    assert_equal(data["evidence_kind"], "synthetic_snapshot")
    statuses = {
        "expected_synthetic_effect_matched": "PASS", "http_200_wrong_effect_detected": "FAIL",
        "missing_snapshot_blocked": "BLOCKED", "not_run_preserved": "NOT_RUN",
    }
    status = statuses[outcome]
    complete = status in {"PASS", "FAIL"}
    assert_equal(data["status"], status)
    assert_equal(data["complete"], complete)
    findings = data["findings"]
    metrics = data["metrics"]
    if status == "NOT_RUN":
        assert_equal(findings, [{"code": "not_run", "component": "evidence", "status": "NOT_RUN"}])
        assert_equal(metrics, {})
        return {"synthetic_status": status}
    common = [
        {"code": "initial_fixture_matched", "component": "before", "status": "PASS"},
        {"code": "expected_http_status", "component": "response.status", "status": "PASS"},
        {"code": "response_schema_matched", "component": "response.schema", "status": "PASS"},
        {"code": "expected_response_value", "component": "response.value", "status": "PASS"},
    ]
    if status == "BLOCKED":
        assert_equal(findings, common + [
            {"code": "unavailable", "component": "after", "status": "BLOCKED"},
            {"code": "missing_correlated_snapshot", "component": "effect", "status": "BLOCKED"},
        ])
        assert_equal(metrics, {"before_rows": 3})
        return {"synthetic_status": status, "observed_before_rows": 3}
    changed = 0 if status == "PASS" else 1
    assert_equal(findings, common + [
        {"code": "expected_effect_matched" if status == "PASS" else "expected_effect_wrong_or_repeated",
         "component": "effect.expected", "status": status},
        {"code": "no_duplicate_rows_or_effects_in_scope", "component": "effect.duplicates", "status": "PASS"},
        {"code": "no_unintended_row_changes_in_scope", "component": "effect.other_rows", "status": "PASS"},
    ])
    assert_equal(metrics, {
        "after_rows": 4, "before_rows": 3, "changed_expected_ids": changed,
        "duplicate_effects_with_new_ids": 0, "duplicate_row_ids": 0,
        "missing_expected_ids": 0, "unexpected_insert_ids": 0,
    })
    return {"synthetic_status": status, "declared_http_status_check": "PASS", "changed_expected_ids": changed}


I18N_CODES = (
    "duplicate_key", "extra_key", "fallback_comparison_unavailable", "fallback_cycle",
    "fallback_placeholder_mismatch", "fallback_resolvable", "fallback_unknown",
    "fallback_unresolved", "missing_key", "placeholder_comparison_unavailable",
    "placeholder_mismatch", "placeholder_syntax_unsupported",
)


def i18n_facts(data: dict[str, Any], outcome: str) -> dict[str, Any]:
    assert_shape(data, {"baseline_key_count", "baseline_locale", "counts", "evaluation", "findings",
                        "findings_omitted", "locale_count", "locale_summaries", "report_type",
                        "schema_version", "verdict"})
    assert_equal(data["report_type"], "dictionary_parity")
    expected = dict.fromkeys(I18N_CODES, 0)
    if outcome == "dictionary_parity_matched":
        verdict, evaluation, locales, baseline, key_count = "pass", "complete", 3, 2, 4
    elif outcome == "dictionary_gaps_detected":
        verdict, evaluation, locales, baseline, key_count = "fail", "partial", 3, 1, 4
        expected.update({
            "duplicate_key": 1, "extra_key": 1, "fallback_comparison_unavailable": 1,
            "fallback_placeholder_mismatch": 1, "fallback_resolvable": 1, "missing_key": 3,
            "placeholder_comparison_unavailable": 1, "placeholder_mismatch": 2,
        })
    else:
        verdict, evaluation, locales, baseline, key_count = "indeterminate", "partial", 2, 1, 1
        expected.update({"placeholder_comparison_unavailable": 1, "placeholder_syntax_unsupported": 2})
    assert_equal(data["verdict"], verdict)
    assert_equal(data["evaluation"], evaluation)
    assert_equal(data["locale_count"], locales)
    assert_equal(data["baseline_locale"], baseline)
    assert_equal(data["baseline_key_count"], key_count)
    assert_equal(data["counts"], expected)
    assert_equal(data["findings_omitted"], 0)
    assert_equal(len(data["findings"]), sum(expected.values()))
    assert_equal(dict(Counter(row["category"] for row in data["findings"])),
                 {key: count for key, count in expected.items() if count})
    return {
        "dictionary_verdict": verdict, "missing_keys": expected["missing_key"],
        "duplicate_keys": expected["duplicate_key"], "extra_keys": expected["extra_key"],
        "placeholder_mismatches": expected["placeholder_mismatch"],
        "unsupported_placeholders": expected["placeholder_syntax_unsupported"],
    }


def cargo_facts(data: dict[str, Any], outcome: str) -> dict[str, Any]:
    assert_shape(data, {"comparison", "complete", "format", "reasons", "schema_version", "status", "verification"})
    assert_equal(data["format"], "wakequeue.cargo_lock_diff")
    assert_equal(data["verification"], "offline_unverified_input")
    if outcome == "ambiguous_reference_inconclusive":
        assert_equal(data["status"], "inconclusive")
        assert_equal(data["complete"], False)
        assert_equal(data["comparison"], None)
        assert_equal(data["reasons"], [{"code": "ambiguous_dependency_reference", "side": "after"}])
        return {"comparison_status": "inconclusive"}
    assert_equal(data["status"], "observed")
    assert_equal(data["complete"], True)
    assert_equal(data["reasons"], [])
    comparison = data["comparison"]
    changed = int(outcome == "transitive_identity_change_observed")
    for key in ("before_identity_changes", "after_identity_changes"):
        assert_equal(comparison[key], {"direct": 0, "transitive": changed, "root": 0, "outside_root": 0})
    for key in ("before_package_counts", "after_package_counts"):
        assert_equal(comparison[key], {"direct": 1, "transitive": 1, "root": 1, "outside_root": 1})
    for key in ("root_direct_identity_edges_added", "root_direct_identity_edges_removed",
                "ambiguous_replacement_name_groups"):
        assert_equal(comparison[key], 0)
    assert_equal(comparison["category_counts"], {
        "checksum_value_changed": 1, "dependency_edges_changed": 1, "version_changed": 1
    } if changed else {})
    assert_equal([row["matching"] for row in comparison["changes"]],
                 ["exact_identity", "inferred_unique_name_transition"] if changed else [])
    return {"comparison_status": "observed", "direct_identity_changes": 0, "transitive_identity_changes": changed}


def coverage_metric(found: int | None, hit: int | None, unknown: int | None,
                    declared_found: int | None, declared_hit: int | None, percent: str | None,
                    status: str, total: int, reporting: int, complete: int) -> dict[str, Any]:
    return {
        "recorded_found": found, "recorded_known_hit": hit, "recorded_unknown_hit": unknown,
        "declared_found": declared_found, "declared_hit": declared_hit, "coverage_percent": percent,
        "status": status, "source_records_total": total, "source_records_reporting": reporting,
        "source_records_complete": complete,
    }


def coverage_facts(data: dict[str, Any], outcome: str) -> dict[str, Any]:
    assert_shape(data, {"gate", "metrics", "reason_code", "schema_version", "source_records", "status", "verification"})
    assert_equal(data["gate"], "indeterminate")
    assert_equal(data["verification"], "unverified_import")
    if outcome == "declared_seven_of_ten_lines":
        assert_equal(data["status"], "evaluated")
        assert_equal(data["reason_code"], "offline_record_accounting")
        assert_equal(data["source_records"], 1)
        assert_equal(data["metrics"], {
            "lines": coverage_metric(10, 7, 0, 10, 7, "70.00", "declared_consistent", 1, 1, 1),
            "branches": coverage_metric(4, 2, 0, 4, 2, "50.00", "declared_consistent", 1, 1, 1),
            "functions": coverage_metric(2, 1, 0, 2, 1, "50.00", "declared_consistent", 1, 1, 1),
        })
        return {"declared_lines": 10, "recorded_hit_lines": 7, "declared_line_percent": "70.00"}
    if outcome == "partial_coverage_percentage_unknown":
        assert_equal(data["status"], "evaluated")
        assert_equal(data["source_records"], 1)
        assert_equal(data["reason_code"], "offline_record_accounting")
        assert_equal(data["metrics"], {
            "lines": coverage_metric(1, 1, 0, None, None, None, "partial", 1, 1, 0),
            "branches": coverage_metric(None, None, None, None, None, None, "unknown", 1, 0, 0),
            "functions": coverage_metric(1, 0, 1, 1, 1, None, "partial", 1, 1, 0),
        })
        return {"line_declaration_status": "partial", "declared_line_percent": None}
    assert_equal(data["status"], "blocked")
    assert_equal(data["source_records"], 0)
    assert_equal(data["reason_code"], "no_coverage_records")
    assert_equal(data["metrics"], {
        metric: coverage_metric(None, None, None, None, None, None, "unknown", 0, 0, 0)
        for metric in ("lines", "branches", "functions")
    })
    return {"coverage_status": "blocked", "declared_line_percent": None}


def pricing_facts(data: dict[str, Any], outcome: str) -> dict[str, Any]:
    assert_shape(data, {"case_count", "case_counts", "evaluation", "findings", "reason_counts",
                        "report_type", "schema_version", "verdict", "verification"})
    assert_equal(data["report_type"], "synthetic_pricing_reference")
    assert_equal(data["verification"], "offline_unverified_input")
    if outcome == "synthetic_arithmetic_controls_matched":
        status, evaluation = "pass", "complete"
        counts = {"pass": 25, "fail": 0, "indeterminate": 0}
        codes = []
    elif outcome == "wrong_reference_arithmetic_detected":
        status, evaluation = "fail", "complete"
        counts = {"pass": 0, "fail": 1, "indeterminate": 0}
        codes = ["discount_minor_mismatch", "net_minor_mismatch", "total_minor_mismatch"]
    else:
        status, evaluation = "indeterminate", "partial"
        counts = {"pass": 0, "fail": 0, "indeterminate": 1}
        codes = ["unsupported_rounding"]
    assert_equal(data["case_count"], sum(counts.values()))
    assert_equal(data["case_counts"], counts)
    assert_equal(data["evaluation"], evaluation)
    assert_equal(data["verdict"], status)
    assert_equal(data["reason_counts"], dict.fromkeys(codes, 1))
    assert_equal(data["findings"], [{"case": 1, "codes": codes, "verdict": status}] if codes else [])
    return {"reference_case_verdict": status, "matched_reference_cases": counts["pass"],
            "mismatched_reference_cases": counts["fail"], "indeterminate_reference_cases": counts["indeterminate"]}


def evaluate_capture(control: Control, capture: Capture) -> tuple[str, dict[str, Any] | None]:
    if capture.state != "completed":
        return capture.state if capture.state in {"timeout", "output_limit", "subprocess_error"} else "subprocess_error", None
    if len(capture.stdout) > STDOUT_LIMIT or len(capture.stderr) > STDERR_LIMIT:
        return "output_limit", None
    if capture.exit_code != control.exit_code:
        return "mismatch", None
    try:
        if control.outcome == "unexpected_projection_field_rejected":
            assert_equal(capture.stdout, b"")
            expected_error = b"invalid projection: catalog.indexes[0]: expected object with exactly the documented fields"
            if capture.stderr not in (expected_error + b"\n", expected_error + b"\r\n"):
                raise Mismatch()
            return "matched_expected", {"invalid_projection_rejected": True}
        assert_equal(capture.stderr, b"")
        data = parse_output(capture.stdout)
        if control.module == "postgres":
            facts = postgres_facts(data)
        elif control.module == "api_workflows":
            facts = api_facts(data, control.outcome)
        elif control.module == "i18n":
            facts = i18n_facts(data, control.outcome)
        elif control.module == "cargo_lock":
            facts = cargo_facts(data, control.outcome)
        elif control.module == "coverage":
            facts = coverage_facts(data, control.outcome)
        elif control.module == "pricing":
            facts = pricing_facts(data, control.outcome)
        else:
            raise Mismatch()
    except (Mismatch, ValueError, UnicodeError, TypeError, AttributeError, KeyError, IndexError,
            RecursionError, OverflowError):
        return "mismatch", None
    return "matched_expected", facts


def summarize(outcomes: list[tuple[str, dict[str, Any] | None]]) -> dict[str, Any]:
    rows = []
    counts = dict.fromkeys(RESULTS, 0)
    for ordinal, (control, (result, facts)) in enumerate(zip(CONTROLS, outcomes, strict=True), 1):
        if result not in RESULTS:
            result = "subprocess_error"
        if result != "matched_expected":
            facts = None
        counts[result] += 1
        rows.append({"ordinal": ordinal, "module": control.module, "expected_outcome": control.outcome,
                     "result": result, "observations": facts})
    return {
        "schema_version": 1, "report_type": "wakequeue.synthetic_adapter_demo",
        "source": "synthetic_demo", "verification": "unverified_input", "gate": "indeterminate",
        "status": "matched_controls" if counts["matched_expected"] == len(CONTROLS) else "incomplete_demo",
        "modules": len(set(control.module for control in CONTROLS)),
        "control_count": len(CONTROLS), "counts": counts, "controls": rows,
    }


def _run_demo(root: Path) -> dict[str, Any]:
    try:
        with tempfile.TemporaryDirectory(prefix="wakequeue-synthetic-demo-") as temporary:
            stage = Path(temporary)
            stage_reviewed_files(root, stage)
            outcomes = [evaluate_capture(control, _run_control(stage, control)) for control in CONTROLS]
    except BundleIssue as exc:
        return summarize([(str(exc), None) for _ in CONTROLS])
    except OSError:
        return summarize([("bundle_unavailable", None) for _ in CONTROLS])
    return summarize(outcomes)


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -I -B -S adapters/demo-pack/demo_pack.py")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[2]
    report = _run_demo(root)
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False))
    return 0 if report["status"] == "matched_controls" else 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
