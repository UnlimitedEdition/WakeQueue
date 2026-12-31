"""Offline evaluator for a synthetic API response and database snapshots.

The module does not run an API, connect to a database, invoke a subprocess,
write a file, or assert that a capture occurred. Only compares supplied data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 1024 * 1024
MAX_ROWS = 1_000
MAX_JSON_DEPTH = 32
MAX_JSON_VALUES = 25_000
MAX_INT = (1 << 63) - 1
ID_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z")
TARGET_KEYS = {"tenant_id", "asset_id", "counter_id"}
ROW_KEYS = TARGET_KEYS | {"reading_id", "hours_hundredths"}
FINAL_STATUSES = {"PASS", "FAIL", "BLOCKED", "NOT_RUN", "INCONCLUSIVE"}


class InvalidInput(ValueError):
    """Malformed or unsupported fixture input, not a product failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InvalidInput(code)


def exact_object(value: Any, keys: set[str], code: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == keys, code)
    return value


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def bounded_integer(value: Any, lower: int, upper: int) -> bool:
    return type(value) is int and lower <= value <= upper


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def fixture_digest(fixture_id: str, rows: list[dict[str, Any]]) -> str:
    """Bind the semantic starting fixture, independent of row order."""
    return hashlib.sha256(canonical_bytes({
        "fixture_id": fixture_id,
        "scope": "synthetic_fixture_full",
        "rows": sorted(rows, key=lambda row: row["reading_id"]),
    })).hexdigest()


def plan_digest(plan: dict[str, Any]) -> str:
    """Bind all frozen criteria, identities, and normalized initial rows.

    For correlation only, never a proof that an observation was captured or
    a value for a public result to echo.
    """
    normalized = {**plan, "before_rows": sorted(plan["before_rows"], key=lambda item: item["reading_id"])}
    return hashlib.sha256(canonical_bytes(normalized)).hexdigest()


def target(value: Any) -> dict[str, Any]:
    value = exact_object(value, TARGET_KEYS, "invalid_target_shape")
    require(all(valid_id(item) for item in value.values()), "invalid_target_id")
    return value


def row(value: Any) -> dict[str, Any]:
    value = exact_object(value, ROW_KEYS, "invalid_row_shape")
    require(all(valid_id(value[key]) for key in ROW_KEYS - {"hours_hundredths"}),
            "invalid_row_id")
    require(bounded_integer(value["hours_hundredths"], 0, MAX_INT),
            "invalid_row_hours")
    return value


def rows(value: Any) -> list[dict[str, Any]]:
    require(isinstance(value, list) and len(value) <= MAX_ROWS, "invalid_rows")
    return [row(item) for item in value]


def group_rows(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(item["reading_id"], []).append(item)
    return grouped


def single_rows(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped = group_rows(items)
    require(all(len(group) == 1 for group in grouped.values()), "duplicate_fixture_ids")
    return {key: group[0] for key, group in grouped.items()}


def response_body_contract(value: Any) -> dict[str, Any]:
    value = exact_object(value, ROW_KEYS | {"accepted"}, "invalid_expected_response_shape")
    row({key: value[key] for key in ROW_KEYS})
    require(type(value["accepted"]) is bool, "invalid_expected_accepted")
    return value


def validate_plan(raw: Any) -> dict[str, Any]:
    plan = exact_object(raw, {"schema_version", "check_id", "fixture_id", "request_id",
                              "target", "expected_status", "expected_body", "before_rows",
                              "expected_insert"}, "invalid_plan_shape")
    require(type(plan["schema_version"]) is int and plan["schema_version"] == 1,
            "unsupported_plan_version")
    for key in ("check_id", "fixture_id", "request_id"):
        require(valid_id(plan[key]), "invalid_plan_id")
    planned_target = target(plan["target"])
    require(bounded_integer(plan["expected_status"], 200, 299), "invalid_expected_status")
    expected_body = response_body_contract(plan["expected_body"])
    before = single_rows(rows(plan["before_rows"]))
    inserted = row(plan["expected_insert"])
    require(len(before) < MAX_ROWS, "fixture_cannot_fit_expected_insert")
    require(inserted["reading_id"] not in before, "insert_already_exists")
    require(all(inserted[key] == planned_target[key] for key in TARGET_KEYS),
            "inconsistent_plan_target")
    require(expected_body["accepted"] and all(expected_body[key] == inserted[key] for key in ROW_KEYS),
            "inconsistent_plan_response")
    return plan


def compare(plan_raw: Any, evidence: Any) -> dict[str, Any]:
    """Return one standalone v1 result; raise InvalidInput for malformed plans."""
    plan = validate_plan(plan_raw)
    digest = fixture_digest(plan["fixture_id"], plan["before_rows"])
    criteria_digest = plan_digest(plan)
    findings: list[dict[str, Any]] = []
    metrics: dict[str, int] = {}

    def add(component: str, status: str, code: str) -> None:
        findings.append({"component": component, "status": status, "code": code})

    def result() -> dict[str, Any]:
        statuses = {finding["status"] for finding in findings}
        # A confirmed discrepancy is meaningful even if other checks were
        # unavailable. Never upgrade a missing or inconclusive check to PASS.
        overall = next((status for status in ("FAIL", "INCONCLUSIVE", "BLOCKED", "NOT_RUN", "PASS")
                        if status in statuses), "INCONCLUSIVE")
        assert overall in FINAL_STATUSES
        return {"schema_version": 1, "format": "wakequeue.api_snapshot_result",
                "evidence_kind": "synthetic_snapshot", "status": overall,
                "complete": not bool(statuses & {"BLOCKED", "NOT_RUN", "INCONCLUSIVE"}),
                "findings": findings, "metrics": metrics}

    def envelope(raw: Any) -> dict[str, Any]:
        obj = exact_object(raw, {"schema_version", "evidence_kind", "run_status", "response",
                                 "before", "after"}, "invalid_evidence_shape")
        require(type(obj["schema_version"]) is int and obj["schema_version"] == 1,
                "unsupported_evidence_version")
        require(obj["evidence_kind"] == "synthetic_snapshot", "unsupported_evidence_kind")
        require(obj["run_status"] in ("provided", "not_run", "unavailable"), "invalid_run_status")
        return obj

    def capture(component: str, raw: Any, data_keys: set[str]) -> dict[str, Any] | None:
        # An unavailable declaration may not simultaneously supply data.
        try:
            require(isinstance(raw, dict), "missing_or_invalid_capture")
            status = raw.get("capture_status")
            common_keys = {"capture_status", "request_id", "fixture_sha256", "plan_sha256", "target"}
            require(status in ("captured", "unavailable", "not_run"), "invalid_capture_status")
            exact_object(raw, common_keys | (data_keys if status == "captured" else set()),
                         "invalid_capture_shape")
            require(raw["request_id"] == plan["request_id"] and raw["fixture_sha256"] == digest,
                    "capture_correlation_mismatch")
            require(raw["plan_sha256"] == criteria_digest, "capture_plan_correlation_mismatch")
            require(target(raw["target"]) == plan["target"], "capture_target_mismatch")
        except InvalidInput as exc:
            add(component, "INCONCLUSIVE", str(exc))
            return None
        if status != "captured":
            add(component, "BLOCKED" if status == "unavailable" else "NOT_RUN", status)
            return None
        return raw

    try:
        evidence = envelope(evidence)
    except InvalidInput as exc:
        add("evidence", "INCONCLUSIVE", str(exc))
        return result()
    if evidence["run_status"] != "provided":
        if any(evidence[key] is not None for key in ("response", "before", "after")):
            add("evidence", "INCONCLUSIVE", "run_status_conflicts_with_capture")
        else:
            add("evidence", "BLOCKED" if evidence["run_status"] == "unavailable" else "NOT_RUN",
                evidence["run_status"])
        return result()

    def snapshot(phase: str) -> list[dict[str, Any]] | None:
        observed = capture(phase, evidence[phase], {"source", "phase", "scope", "rows"})
        if observed is None:
            return None
        try:
            require(observed["source"] == "synthetic_database_capture" and observed["phase"] == phase
                    and observed["scope"] == "synthetic_fixture_full", "snapshot_source_phase_or_scope_mismatch")
            items = rows(observed["rows"])
            metrics[phase + "_rows"] = len(items)
        except InvalidInput as exc:
            add(phase, "INCONCLUSIVE", str(exc))
            return None
        return items

    before = snapshot("before")
    if before is None:
        unavailable = {finding["status"] for finding in findings if finding["component"] == "before"}
        dependent_status = next((status for status in ("INCONCLUSIVE", "BLOCKED", "NOT_RUN")
                                 if status in unavailable), "INCONCLUSIVE")
        add("response", dependent_status, "missing_correlated_initial_snapshot")
        add("effect", dependent_status, "missing_correlated_initial_snapshot")
        return result()
    # Baseline is a prerequisite for BOTH response and effect conclusions.
    # With a wrong starting state an HTTP mismatch can be entirely expected,
    # so it does not establish product failure for the frozen scenario.
    try:
        actual_before = single_rows(before)
    except InvalidInput:
        add("before", "INCONCLUSIVE", "duplicate_initial_row_ids")
        return result()
    expected_before = single_rows(plan["before_rows"])
    if actual_before != expected_before:
        add("before", "INCONCLUSIVE", "initial_fixture_mismatch")
        return result()
    add("before", "PASS", "initial_fixture_matched")

    response = capture("response", evidence["response"], {"source", "status", "body"})
    if response is not None:
        if response["source"] != "synthetic_api_capture" or not bounded_integer(response["status"], 100, 599):
            add("response", "INCONCLUSIVE", "invalid_response_metadata")
        else:
            if response["status"] != plan["expected_status"]:
                add("response.status", "FAIL", "unexpected_http_status")
            else:
                add("response.status", "PASS", "expected_http_status")
            try:
                body = response_body_contract(response["body"])
            except InvalidInput:
                add("response.schema", "FAIL", "response_schema_mismatch")
            else:
                add("response.schema", "PASS", "response_schema_matched")
                add("response.value", "PASS" if body == plan["expected_body"] else "FAIL",
                    "expected_response_value" if body == plan["expected_body"] else "unexpected_response_value")

    after = snapshot("after")
    if after is None:
        unavailable = {finding["status"] for finding in findings if finding["component"] == "after"}
        dependent_status = next((status for status in ("INCONCLUSIVE", "BLOCKED", "NOT_RUN")
                                 if status in unavailable), "INCONCLUSIVE")
        add("effect", dependent_status, "missing_correlated_snapshot")
        return result()
    final_groups = group_rows(after)
    inserted = plan["expected_insert"]
    key = inserted["reading_id"]
    expected_final = dict(expected_before)
    expected_final[key] = inserted
    duplicate_ids = sum(len(group) - 1 for group in final_groups.values())
    unexpected_ids = set(final_groups) - set(expected_final)
    missing_ids = set(expected_final) - set(final_groups)
    modified_ids = {row_id for row_id in set(final_groups) & set(expected_final)
                    if any(item != expected_final[row_id] for item in final_groups[row_id])}
    duplicate_effects = sum(1 for other in unexpected_ids for item in final_groups[other]
                            if all(item[field] == inserted[field] for field in ROW_KEYS - {"reading_id"}))
    metrics.update({"duplicate_row_ids": duplicate_ids, "unexpected_insert_ids": len(unexpected_ids),
                    "missing_expected_ids": len(missing_ids), "changed_expected_ids": len(modified_ids),
                    "duplicate_effects_with_new_ids": duplicate_effects})

    actual_insert = final_groups.get(key, [])
    if not actual_insert:
        add("effect.expected", "FAIL", "expected_effect_missing")
    elif actual_insert != [inserted]:
        add("effect.expected", "FAIL", "expected_effect_wrong_or_repeated")
    else:
        add("effect.expected", "PASS", "expected_effect_matched")

    unrelated_delta = bool(unexpected_ids or (missing_ids - {key}) or (modified_ids - {key}) or duplicate_ids)
    if duplicate_ids or duplicate_effects:
        add("effect.duplicates", "FAIL", "duplicate_row_or_effect")
    else:
        add("effect.duplicates", "PASS", "no_duplicate_rows_or_effects_in_scope")
    add("effect.other_rows", "FAIL" if unrelated_delta else "PASS",
        "unintended_row_changes" if unrelated_delta else "no_unintended_row_changes_in_scope")
    return result()


def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        require(key not in value, "duplicate_json_key")
        value[key] = item
    return value


def bounded_json(data: bytes) -> Any:
    require(len(data) <= MAX_FILE_BYTES, "input_too_large")
    try:
        # Reject literal NaN/Infinity; exponent overflow is checked below.
        def reject_constant(_value: str) -> Any:
            raise InvalidInput("invalid_numeric_constant")
        value = json.loads(data.decode("utf-8"), object_pairs_hook=reject_duplicate_keys,
                           parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        if isinstance(exc, InvalidInput):
            raise
        raise InvalidInput("malformed_json") from exc
    pending = [(value, 1)]
    count = 0
    while pending:
        node, depth = pending.pop()
        count += 1
        require(depth <= MAX_JSON_DEPTH and count <= MAX_JSON_VALUES, "input_structure_limit")
        require(type(node) is not float or math.isfinite(node), "invalid_numeric_constant")
        if isinstance(node, dict):
            pending.extend((child, depth + 1) for child in node.values())
        elif isinstance(node, list):
            pending.extend((child, depth + 1) for child in node)
    return value


def read_json(path: Path) -> Any:
    """Read an operator-selected bounded regular file, without following final links.

    This is not filesystem confinement or a claim of an OS sandbox.
    """
    if os.name == "nt":
        require(not path.drive or (len(path.drive) == 2 and path.drive[0].isalpha()
                                  and path.drive[1] == ":"), "unsupported_input_path")
    initial = path.lstat()
    require(stat.S_ISREG(initial.st_mode) and initial.st_size <= MAX_FILE_BYTES, "invalid_input_file")
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    require(not (getattr(initial, "st_file_attributes", 0) & reparse), "invalid_input_file")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        opened = os.fstat(source.fileno())
        require(stat.S_ISREG(opened.st_mode) and opened.st_size <= MAX_FILE_BYTES,
                "invalid_input_file")
        require(not (getattr(opened, "st_file_attributes", 0) & reparse), "invalid_input_file")
        require((initial.st_dev, initial.st_ino) == (opened.st_dev, opened.st_ino), "input_file_changed")
        return bounded_json(source.read(MAX_FILE_BYTES + 1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args(argv)
    try:
        plan = validate_plan(read_json(args.plan))
    except (InvalidInput, OSError):
        # Avoid printing source paths, invalid JSON contents or captured values.
        print("Invalid or unavailable plan; no comparison performed.", file=sys.stderr)
        return 1
    try:
        evidence = read_json(args.evidence)
    except OSError:
        evidence = {"schema_version": 1, "evidence_kind": "synthetic_snapshot",
                    "run_status": "unavailable", "response": None, "before": None, "after": None}
    except InvalidInput:
        # A malformed supplied observation is not a demonstrated product failure.
        evidence = None
    result = compare(plan, evidence)
    print(json.dumps(result, sort_keys=True, ensure_ascii=True, indent=2))
    return {"PASS": 0, "FAIL": 2, "BLOCKED": 3, "NOT_RUN": 3, "INCONCLUSIVE": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
