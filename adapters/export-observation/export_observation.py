#!/usr/bin/env python3
"""Compare an explicitly supplied synthetic export declaration without exporting data."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from typing import Any


MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_FIELDS = 128
MAX_RECORDS = 512
MAX_FIELD_ENTRIES = 8192
MIN_INT = -(2**63)
MAX_INT = 2**63 - 1
ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
COVERAGE = {"complete", "partial", "unknown"}
CAPTURES = {"recorded", "blocked", "not_run"}
ROW_STATES = ("declared_match", "difference", "unknown")
MEMBERSHIP_STATES = ("shared", "missing", "unexpected", "unknown")
FIELD_STATES = ("matched", "changed", "missing_required", "missing_expected",
                "unexpected_presence", "forbidden", "unknown", "not_compared")
DIFFERENCES = {"changed", "missing_required", "missing_expected", "unexpected_presence", "forbidden"}
ROOT_FIELDS = {"schema_version", "source", "plan", "observation"}
IDENTITY_FIELDS = {"run_id", "scope_id", "dataset_id", "profile_id"}
PLAN_FIELDS = IDENTITY_FIELDS | {"field_policy", "expected"}
POLICY_FIELDS = {"id", "required"}
OBS_FIELDS = {"capture", "identity", "plan_sha256", "inventory"}
INVENTORY_FIELDS = {"coverage", "total_count", "records"}
RECORD_FIELDS = {"id", "field_coverage", "fields"}
VALUE_FIELDS = {"id", "value"}


class InputIssue(ValueError):
    """Invalid or unsupported declaration, not a verified export failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, code)
    return value


def choose(value: Any, choices: set[str], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def identity(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None, "invalid_opaque_identifier")
    return value


def array(value: Any, maximum: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, code)
    return value


def scalar(value: Any) -> Any:
    if value is None or type(value) is bool:
        return value
    if type(value) is int:
        require(MIN_INT <= value <= MAX_INT, "scalar_integer_range")
        return value
    if type(value) is str:
        return identity(value)
    raise InputIssue("unsupported_synthetic_scalar")


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        record: dict[str, Any] = {}
        for key, value in items:
            require(key not in record, "duplicate_json_key")
            record[key] = value
        return record

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 19, "integer_token_limit")
        return int(raw)

    def noninteger(_raw: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_int=integer,
                          parse_float=noninteger, parse_constant=noninteger)
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("invalid_json") from None
    stack = [(root, 1)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        require(count <= MAX_VALUES and depth <= MAX_DEPTH, "input_structure_limit")
        if type(value) is dict:
            stack.extend((child, depth + 1) for child in value.values())
        elif type(value) is list:
            stack.extend((child, depth + 1) for child in value)
    return root


def parse_policy(raw: Any) -> dict[str, bool]:
    entries = array(raw, MAX_FIELDS, "field_policy_count_limit")
    require(bool(entries), "empty_field_policy")
    policy = {}
    for entry in entries:
        field = exact(entry, POLICY_FIELDS, "invalid_field_policy_shape")
        key = identity(field["id"])
        require(key not in policy, "duplicate_field_policy_id")
        require(type(field["required"]) is bool, "invalid_required_flag")
        policy[key] = field["required"]
    return policy


def parse_inventory(raw: Any, policy: dict[str, bool], expected: bool) -> tuple[dict[str, Any], int]:
    item = exact(raw, INVENTORY_FIELDS, "invalid_inventory_shape")
    coverage = choose(item["coverage"], COVERAGE, "invalid_inventory_coverage")
    records = array(item["records"], MAX_RECORDS, "record_count_limit")
    require(coverage != "unknown" or not records, "unknown_inventory_has_records")
    total = item["total_count"]
    require(total is None or (type(total) is int and 0 <= total <= MAX_INT), "invalid_declared_total_count")
    if total is not None:
        require(len(records) <= total, "listed_records_exceed_declared_total")
        require(coverage != "complete" or len(records) == total, "complete_listing_count_mismatch")
    count_basis = "declared" if total is not None else "complete_listing" if coverage == "complete" else "unknown"
    resolved_total = len(records) if count_basis == "complete_listing" else total
    parsed = {}
    entries = 0
    for record in records:
        row = exact(record, RECORD_FIELDS, "invalid_record_shape")
        row_id = identity(row["id"])
        require(row_id not in parsed, "duplicate_record_id")
        field_coverage = choose(row["field_coverage"], COVERAGE, "invalid_record_field_coverage")
        fields = array(row["fields"], MAX_FIELDS, "record_field_count_limit")
        require(field_coverage != "unknown" or not fields, "unknown_record_field_listing_has_items")
        entries += len(fields)
        require(entries <= MAX_FIELD_ENTRIES, "total_field_entry_limit")
        values = {}
        for field in fields:
            entry = exact(field, VALUE_FIELDS, "invalid_value_shape")
            field_id = identity(entry["id"])
            require(field_id not in values, "duplicate_record_field_id")
            require(not expected or field_id in policy, "expected_field_outside_policy")
            values[field_id] = scalar(entry["value"])
        if expected and field_coverage == "complete":
            require(all(not required or key in values for key, required in policy.items()),
                    "expected_complete_record_missing_required_field")
        parsed[row_id] = {"coverage": field_coverage, "values": values}
    return {"coverage": coverage, "count": resolved_total, "basis": count_basis, "records": parsed}, entries


def canonical_plan_digest(raw: dict[str, Any]) -> str:
    """Deterministic serialization of the complete validated declaration."""
    wire = json.dumps(raw, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(wire.encode("ascii")).hexdigest()


def parse_plan(raw: Any) -> tuple[dict[str, str], dict[str, bool], dict[str, Any], int, str]:
    plan = exact(raw, PLAN_FIELDS, "invalid_plan_shape")
    ids = {key: identity(plan[key]) for key in IDENTITY_FIELDS}
    policy = parse_policy(plan["field_policy"])
    expected, entries = parse_inventory(plan["expected"], policy, expected=True)
    return ids, policy, expected, entries, canonical_plan_digest(plan)


def parse_observation(raw: Any, policy: dict[str, bool]) -> tuple[dict[str, Any] | None, int]:
    if raw is None:
        return None, 0
    observation = exact(raw, OBS_FIELDS, "invalid_observation_shape")
    capture = choose(observation["capture"], CAPTURES, "invalid_capture_state")
    declared_ids = exact(observation["identity"], IDENTITY_FIELDS, "invalid_observation_identity")
    ids = {key: identity(value) for key, value in declared_ids.items()}
    digest = observation["plan_sha256"]
    require(type(digest) is str and DIGEST.fullmatch(digest) is not None, "invalid_plan_digest")
    if capture != "recorded":
        require(observation["inventory"] is None, "uncaptured_observation_has_inventory")
        return {"capture": capture, "ids": ids, "digest": digest, "inventory": None}, 0
    inventory, entries = parse_inventory(observation["inventory"], policy, expected=False)
    return {"capture": capture, "ids": ids, "digest": digest, "inventory": inventory}, entries


def exact_value(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def compare_count(expected: dict[str, Any], observed: dict[str, Any]) -> dict[str, Any]:
    left, right = expected["count"], observed["count"]
    state = "unknown" if left is None or right is None else "matched" if left == right else "different"
    return {"state": state, "expected_basis": expected["basis"], "observed_basis": observed["basis"]}


def compare_fields(policy: dict[str, bool], expected: dict[str, Any] | None,
                   observed: dict[str, Any], membership: str,
                   field_refs: dict[str, str]) -> list[dict[str, Any]]:
    # There is an observed row here; an absent entire row never gets child results.
    left = expected["values"] if expected is not None else {}
    right = observed["values"]
    keys = sorted(left.keys() | right.keys() | {key for key, required in policy.items() if required})
    rows = []
    for key in keys:
        if key not in policy:
            # Only an observed row can contain a forbidden field: the plan
            # rejects all expected fields outside the explicit policy.
            state = "forbidden"
        elif key not in right and policy[key] and observed["coverage"] == "complete":
            state = "missing_required"
        elif expected is None:
            if key not in right or membership == "unknown":
                state = "unknown"
            else:
                state = "not_compared"
        elif key in left and key in right:
            state = "matched" if exact_value(left[key], right[key]) else "changed"
        elif key in left:
            state = "missing_expected" if observed["coverage"] == "complete" else "unknown"
        elif key in right:
            state = "unexpected_presence" if expected["coverage"] == "complete" else "unknown"
        else:
            state = "unknown"
        rows.append({
            "field_ref": field_refs[key],
            "policy": "forbidden" if key not in policy else "required" if policy[key] else "optional",
            "state": state,
        })
    return rows


def compare_records(policy: dict[str, bool], expected: dict[str, Any], observed: dict[str, Any]
                    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    left, right = expected["records"], observed["records"]
    field_ids = set(policy)
    for collection in (left, right):
        for row in collection.values():
            field_ids.update(row["values"])
    field_refs = {key: f"field_{i:04d}" for i, key in enumerate(sorted(field_ids), 1)}
    counts = {
        "records": dict.fromkeys(ROW_STATES, 0),
        "membership": dict.fromkeys(MEMBERSHIP_STATES, 0),
        "fields": dict.fromkeys(FIELD_STATES, 0), "records_with_uncertainty": 0,
    }
    records = []
    for ordinal, row_id in enumerate(sorted(left.keys() | right.keys()), 1):
        old, new = left.get(row_id), right.get(row_id)
        if old is None:
            membership = "unexpected" if expected["coverage"] == "complete" else "unknown"
        elif new is None:
            membership = "missing" if observed["coverage"] == "complete" else "unknown"
        else:
            membership = "shared"
        fields = compare_fields(policy, old, new, membership, field_refs) if new is not None else []
        known_difference = membership in ("missing", "unexpected") or any(
            row["state"] in DIFFERENCES for row in fields
        )
        uncertain = (
            membership == "unknown"
            or any(row is not None and row["coverage"] != "complete" for row in (old, new))
            or any(row["state"] == "unknown" for row in fields)
        )
        state = "difference" if known_difference else "unknown" if uncertain else "declared_match"
        counts["records"][state] += 1
        counts["membership"][membership] += 1
        counts["records_with_uncertainty"] += bool(uncertain)
        for field in fields:
            counts["fields"][field["state"]] += 1
        records.append({
            "record_ref": f"record_{ordinal:04d}", "membership": membership, "state": state,
            "has_uncertainty": uncertain,
            "expected_field_coverage": None if old is None else old["coverage"],
            "observed_field_coverage": None if new is None else new["coverage"],
            "fields": fields,
        })
    return records, counts


def envelope(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_export_observation",
        "evidence": "offline_synthetic_unverified", "status": status, "reason_code": reason,
        "export_executed": False, "database_connected": False, "actual_data_discovered": False,
        "authorization_verified": False, "legal_rights_verified": False,
        "whole_scope_verdict": "not_established",
    }


def unavailable(status: str, reason: str, capture: str | None) -> dict[str, Any]:
    return {
        **envelope(status, reason), "capture": capture, "outcome": "indeterminate",
        "evaluation_coverage": "not_compared", "count_comparison": None,
        "counts": None, "records": [],
    }


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        manifest = exact(raw, ROOT_FIELDS, "invalid_manifest_shape")
        require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1,
                "unsupported_version")
        choose(manifest["source"], {"synthetic"}, "unsupported_source")
        plan_ids, policy, expected, expected_entries, digest = parse_plan(manifest["plan"])
        observation, observed_entries = parse_observation(manifest["observation"], policy)
        require(expected_entries + observed_entries <= MAX_FIELD_ENTRIES, "total_field_entry_limit")
    except InputIssue as exc:
        return unavailable("inconclusive", str(exc), None)
    if observation is None:
        return unavailable("evaluated", "observation_missing", "missing")
    if observation["ids"] != plan_ids or observation["digest"] != digest:
        return unavailable("evaluated", "observation_correlation_mismatch", observation["capture"])
    if observation["capture"] != "recorded":
        return unavailable("evaluated", "capture_unavailable", observation["capture"])
    observed = observation["inventory"]
    count_comparison = compare_count(expected, observed)
    records, counts = compare_records(policy, expected, observed)
    incomplete = (
        expected["coverage"] != "complete" or observed["coverage"] != "complete"
        or count_comparison["state"] == "unknown" or counts["records_with_uncertainty"] > 0
        or not records
    )
    different = count_comparison["state"] == "different" or counts["records"]["difference"] > 0
    return {
        **envelope("evaluated", "no_records_declared" if not records else None),
        "capture": "recorded",
        "outcome": "declared_difference" if different else "indeterminate" if incomplete else "declared_match",
        "evaluation_coverage": "partial" if incomplete else "complete_declared_comparison",
        "listing_coverage": {"expected": expected["coverage"], "observed": observed["coverage"]},
        "count_comparison": count_comparison,
        "counts": counts, "records": records,
    }


def run(data: bytes) -> tuple[dict[str, Any], int]:
    try:
        result = evaluate(decode(data))
    except InputIssue as exc:
        result = unavailable("inconclusive", str(exc), None)
    return result, 0 if result["status"] == "evaluated" else 2


def main() -> int:
    if len(sys.argv) != 1:
        report, status = unavailable("inconclusive", "unexpected_argument", None), 2
    else:
        try:
            data = sys.stdin.buffer.read(MAX_INPUT + 1)
        except OSError:
            report, status = unavailable("inconclusive", "input_read_failed", None), 2
        else:
            report, status = run(data)
    encoded = json.dumps(report, ensure_ascii=True, sort_keys=True).encode("ascii") + b"\n"
    if len(encoded) > MAX_OUTPUT:
        encoded = json.dumps(unavailable("inconclusive", "output_byte_limit", None),
                             sort_keys=True).encode("ascii") + b"\n"
        status = 2
    try:
        sys.stdout.buffer.write(encoded)
    except OSError:
        return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
