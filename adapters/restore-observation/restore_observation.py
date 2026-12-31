#!/usr/bin/env python3
"""Compare correlated, producer-declared restore observations without I/O to databases."""

from __future__ import annotations

import json
import re
import sys
from typing import Any


MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_TABLES = 512
MAX_ROWS = 2**63 - 1
ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
EMPTY_DIGEST = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
STAGES = ("source_capture", "backup", "restore", "target_capture")
STEP_STATES = {"completed", "failed", "not_run", "unknown"}
COVERAGE = {"complete", "partial", "unknown"}
TABLE_STATES = ("matched", "changed", "added", "removed", "unknown")
ATTR_STATES = ("matched", "changed", "unknown", "not_compared")
ROOT_FIELDS = {"schema_version", "source", "digest_scheme", "plan", "steps", "before", "after"}
PLAN_FIELDS = {
    "run_id", "artifact_id", "scope_id", "profile_id", "source_instance_id",
    "target_instance_id", "source_snapshot_id", "target_snapshot_id",
}
STEP_FIELDS = {"stage", "state", "correlation"}
SNAPSHOT_FIELDS = {"correlation", "instance_id", "snapshot_id", "coverage", "tables"}
TABLE_FIELDS = {"id", "row_count", "row_digest_sha256"}


class InputIssue(ValueError):
    """Invalid or incompatible declaration; not a verified restore failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, code)
    return value


def choose(value: Any, values: set[str], code: str) -> str:
    require(type(value) is str and value in values, code)
    return value


def identity(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None, "invalid_opaque_identifier")
    return value


def array(value: Any, maximum: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, code)
    return value


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 19, "integer_token_limit")
        return int(raw)

    def noninteger(_raw: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_int=integer,
                          parse_float=noninteger, parse_constant=noninteger)
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("invalid_json") from None
    stack = [(root, 1)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(value) is dict:
            stack.extend((child, depth + 1) for child in value.values())
        elif type(value) is list:
            stack.extend((child, depth + 1) for child in value)
    return root


def parse_correlation(raw: Any) -> dict[str, str]:
    item = exact(raw, PLAN_FIELDS, "invalid_correlation_shape")
    return {name: identity(value) for name, value in item.items()}


def verify_correlation(raw: Any, plan: dict[str, str], code: str) -> None:
    actual = parse_correlation(raw)
    # These fixed reasons aid interpretation without emitting identity values.
    require(actual["scope_id"] == plan["scope_id"], "scope_identity_mismatch")
    require(actual["profile_id"] == plan["profile_id"], "profile_identity_mismatch")
    require(actual == plan, code)


def parse_steps(raw: Any, plan: dict[str, str]) -> dict[str, str]:
    stages: dict[str, str] = {}
    previous = -1
    for entry in array(raw, len(STAGES), "step_count_limit"):
        step = exact(entry, STEP_FIELDS, "invalid_step_shape")
        stage = choose(step["stage"], set(STAGES), "unsupported_step_stage")
        state = choose(step["state"], STEP_STATES, "unsupported_step_state")
        require(stage not in stages, "duplicate_step_stage")
        ordinal = STAGES.index(stage)
        require(ordinal > previous, "step_sequence_not_ordered")
        previous = ordinal
        verify_correlation(step["correlation"], plan, "step_correlation_mismatch")
        stages[stage] = state
    return stages


def parse_snapshot(raw: Any, plan: dict[str, str], phase: str) -> dict[str, Any] | None:
    if raw is None:
        return None
    snapshot = exact(raw, SNAPSHOT_FIELDS, "invalid_snapshot_shape")
    verify_correlation(snapshot["correlation"], plan, "snapshot_correlation_mismatch")
    require(identity(snapshot["instance_id"]) == plan[f"{phase}_instance_id"],
            "snapshot_instance_mismatch")
    require(identity(snapshot["snapshot_id"]) == plan[f"{phase}_snapshot_id"],
            "snapshot_identity_mismatch")
    coverage = choose(snapshot["coverage"], COVERAGE, "invalid_inventory_coverage")
    table_rows = array(snapshot["tables"], MAX_TABLES, "table_count_limit")
    require(coverage != "unknown" or not table_rows, "unknown_inventory_has_items")
    tables: dict[str, dict[str, Any]] = {}
    for raw_table in table_rows:
        table = exact(raw_table, TABLE_FIELDS, "invalid_table_shape")
        table_id = identity(table["id"])
        require(table_id not in tables, "duplicate_table_id")
        count = table["row_count"]
        digest = table["row_digest_sha256"]
        require(count is None or (type(count) is int and 0 <= count <= MAX_ROWS), "invalid_row_count")
        require(digest is None or (type(digest) is str and DIGEST.fullmatch(digest) is not None),
                "invalid_row_digest")
        # The declared scheme frames every row into at least one byte.
        # Known empty stream and the empty-stream SHA-256 must agree.
        if count is not None and digest is not None:
            require((count == 0) == (digest == EMPTY_DIGEST), "contradictory_empty_fingerprint")
        tables[table_id] = {"count": count, "digest": digest}
    return {"coverage": coverage, "tables": tables}


def envelope(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_restore_observation",
        "evidence": "offline_manifest_unverified", "status": status, "reason_code": reason,
        "database_connected": False, "sql_executed": False, "backup_executed": False,
        "restore_executed": False, "artifact_bytes_verified": False,
        "isolation_verified": False, "restore_assurance_verified": False,
    }


def inconclusive(reason: str) -> dict[str, Any]:
    return {
        **envelope("inconclusive", reason), "outcome": "indeterminate",
        "steps": [], "comparison_coverage": "not_compared", "counts": None, "tables": [],
    }


def unavailable(reason: str, outcome: str, steps: list[dict[str, str]]) -> dict[str, Any]:
    return {
        **envelope("evaluated", reason), "outcome": outcome,
        "steps": steps, "comparison_coverage": "not_compared", "counts": None, "tables": [],
    }


def compare_attribute(left: Any, right: Any) -> str:
    return "unknown" if left is None or right is None else "matched" if left == right else "changed"


def compare_tables(before: dict[str, Any], after: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    old, new = before["tables"], after["tables"]
    rows = []
    counts = {
        "tables": dict.fromkeys(TABLE_STATES, 0),
        "row_count": dict.fromkeys(ATTR_STATES, 0),
        "row_digest": dict.fromkeys(ATTR_STATES, 0),
    }
    for ordinal, table_id in enumerate(sorted(old.keys() | new.keys()), 1):
        left, right = old.get(table_id), new.get(table_id)
        reason = None
        if left is None:
            state = "added" if before["coverage"] == "complete" else "unknown"
            reason = ("absent_from_complete_source_inventory" if state == "added"
                      else "source_inventory_incomplete")
            count_state = digest_state = "not_compared"
        elif right is None:
            state = "removed" if after["coverage"] == "complete" else "unknown"
            reason = ("absent_from_complete_target_inventory" if state == "removed"
                      else "target_inventory_incomplete")
            count_state = digest_state = "not_compared"
        else:
            count_state = compare_attribute(left["count"], right["count"])
            digest_state = compare_attribute(left["digest"], right["digest"])
            # Equal fingerprints and a changed declared count are not
            # independent corroboration under the multiset framing contract.
            # Preserve the known count difference; digest consistency unknown.
            if count_state == "changed" and digest_state == "matched":
                digest_state = "unknown"
                reason = "equal_digest_with_changed_count"
            if "changed" in (count_state, digest_state):
                state = "changed"
            elif "unknown" in (count_state, digest_state):
                state = "unknown"
            else:
                state = "matched"
        counts["tables"][state] += 1
        counts["row_count"][count_state] += 1
        counts["row_digest"][digest_state] += 1
        rows.append({
            "table_ref": f"table_{ordinal:04d}", "state": state, "reason_code": reason,
            "count_state": count_state, "digest_state": digest_state,
        })
    return rows, counts


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        manifest = exact(raw, ROOT_FIELDS, "invalid_manifest_shape")
        require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1,
                "unsupported_version")
        choose(manifest["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
        choose(manifest["digest_scheme"], {"length_framed_rows_sha256_v1"}, "unsupported_digest_scheme")
        plan = parse_correlation(manifest["plan"])
        require(plan["source_instance_id"] != plan["target_instance_id"], "source_and_target_alias_equal")
        require(plan["source_snapshot_id"] != plan["target_snapshot_id"], "snapshot_alias_equal")
        stages = parse_steps(manifest["steps"], plan)
        before = parse_snapshot(manifest["before"], plan, "source")
        after = parse_snapshot(manifest["after"], plan, "target")
    except InputIssue as exc:
        return inconclusive(str(exc))
    steps = [{"stage": stage, "state": stages.get(stage, "missing")} for stage in STAGES]
    if any(step["state"] == "failed" for step in steps):
        return unavailable("declared_step_failed", "declared_step_failed", steps)
    if any(step["state"] != "completed" for step in steps):
        return unavailable("step_evidence_incomplete", "indeterminate", steps)
    if before is None or after is None:
        return unavailable("required_snapshot_missing", "indeterminate", steps)
    rows, counts = compare_tables(before, after)
    incomplete = (
        before["coverage"] != "complete" or after["coverage"] != "complete" or not rows
        or counts["tables"]["unknown"] > 0 or counts["row_count"]["unknown"] > 0
        or counts["row_digest"]["unknown"] > 0
    )
    different = any(counts["tables"][state] > 0 for state in ("changed", "added", "removed"))
    if different:
        outcome = "declared_difference"
    elif incomplete:
        outcome = "indeterminate"
    else:
        outcome = "declared_match"
    return {
        **envelope("evaluated", "no_tables_declared" if not rows else None),
        "outcome": outcome, "steps": steps, "counts": counts, "tables": rows,
        "source_inventory_coverage": before["coverage"], "target_inventory_coverage": after["coverage"],
        "comparison_coverage": "partial" if incomplete else "complete_declared_inventory",
    }


def run(data: bytes) -> tuple[dict[str, Any], int]:
    try:
        report = evaluate(decode(data))
    except InputIssue as exc:
        report = inconclusive(str(exc))
    return report, 0 if report["status"] == "evaluated" else 2


def main() -> int:
    if len(sys.argv) != 1:
        report, status = inconclusive("unexpected_argument"), 2
    else:
        try:
            data = sys.stdin.buffer.read(MAX_INPUT + 1)
        except OSError:
            report, status = inconclusive("input_read_failed"), 2
        else:
            report, status = run(data)
    encoded = json.dumps(report, ensure_ascii=True, sort_keys=True).encode("ascii")
    if len(encoded) > MAX_OUTPUT:
        encoded = json.dumps(inconclusive("output_byte_limit"), sort_keys=True).encode("ascii")
        status = 2
    sys.stdout.buffer.write(encoded + b"\n")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
