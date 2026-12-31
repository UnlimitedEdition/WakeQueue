"""Check an explicit declared route-coverage universe offline, not real routes."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import product
import json
import re
import sys
from typing import Any

MAX_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_DEPTH = 16
MAX_VALUES = 500_000
MAX_ROUTES = 512
MAX_AXIS_VALUES = 64
MAX_CELLS = 20_000
AXES = ("route", "role", "device", "locale", "state")
KEY_FIELDS = tuple(axis + "_id" for axis in AXES)
COMPLETENESS = ("declared_complete", "declared_partial", "unknown")
POLICIES = ("required", "advisory", "excluded")
CAPTURES = ("recorded", "blocked", "not_run")
EXCLUSION_REASONS = (
    "not_applicable", "outside_declared_scope", "unsupported_configuration",
    "deferred", "covered_by_other_plan",
)
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
CELL_STATES = (
    "declared_recorded", "excluded", "policy_missing", "policy_unknown",
    "capture_missing", "capture_unknown", "capture_blocked", "capture_not_run",
    "excluded_observation",
)
GLOBAL_UNKNOWNS = (
    "universe_not_declared_complete", "matrix_not_declared_complete",
    "capture_not_declared_complete", "no_required_cells",
)
CellKey = tuple[int, int, int, int, int]


class InputIssue(ValueError):
    """Fixed program-owned error code, never an input value."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def fields(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, reason)
    return value


def enum(value: Any, allowed: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in allowed, reason)
    return value


def bounded_list(value: Any, maximum: int, reason: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, reason)
    return value


def identifier(value: Any) -> str:
    require(type(value) is str and IDENTIFIER.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_identifier")
    return value


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    require(len(token.lstrip("-")) <= 20, "integer_literal_limit")
    return int(token)


def reject_number(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def parse_json(data: bytes) -> Any:
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                          parse_int=bounded_integer, parse_float=reject_number,
                          parse_constant=reject_number)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from exc
    pending = [(root, 1)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(value) is list:
            pending.extend((child, depth + 1) for child in value)
        elif type(value) is dict:
            pending.extend((child, depth + 1) for child in value.values())
    return root


@dataclass(frozen=True)
class CellPolicy:
    policy: str
    exclusion_reason: str | None


@dataclass(frozen=True)
class Manifest:
    source: str
    universe_completeness: str
    matrix_completeness: str
    capture_completeness: str
    axis_counts: tuple[int, int, int, int, int]
    matrix: dict[CellKey, CellPolicy]
    observations: dict[CellKey, str]


def cell_key(row: dict[str, Any], registries: tuple[dict[str, int], ...]) -> CellKey:
    ordinals: list[int] = []
    for field, registry in zip(KEY_FIELDS, registries):
        ident = identifier(row[field])
        require(ident in registry, "unregistered_axis_value")
        ordinals.append(registry[ident])
    return tuple(ordinals)


def validate(raw: Any) -> Manifest:
    root = fields(raw, {"schema_version", "source", "universe", "matrix", "observations"},
                  "invalid_manifest_fields")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1,
            "unsupported_schema_version")
    source = enum(root["source"], ("synthetic", "recorded_declaration"), "unsupported_source")
    universe = fields(root["universe"], {"completeness", *AXES}, "invalid_universe_fields")
    matrix = fields(root["matrix"], {"completeness", "cells"}, "invalid_matrix_fields")
    observations = fields(root["observations"], {"completeness", "cells"},
                          "invalid_observations_fields")
    uc = enum(universe["completeness"], COMPLETENESS, "invalid_universe_completeness")
    mc = enum(matrix["completeness"], COMPLETENESS, "invalid_matrix_completeness")
    oc = enum(observations["completeness"], COMPLETENESS, "invalid_capture_completeness")
    registries = []
    cell_count = 1
    for axis in AXES:
        values = bounded_list(universe[axis], MAX_ROUTES if axis == "route" else MAX_AXIS_VALUES,
                              "axis_value_count_limit")
        require(bool(values), "empty_axis")
        registry: dict[str, int] = {}
        for ordinal, item in enumerate(values, 1):
            ident = identifier(item)
            require(ident not in registry, "duplicate_axis_value")
            registry[ident] = ordinal
        registries.append(registry)
        cell_count *= len(registry)
        require(cell_count <= MAX_CELLS, "universe_cell_limit")
    registry_tuple = tuple(registries)
    matrix_rows: dict[CellKey, CellPolicy] = {}
    for value in bounded_list(matrix["cells"], MAX_CELLS, "matrix_cell_count_limit"):
        row = fields(value, {*KEY_FIELDS, "policy", "exclusion_reason"}, "invalid_matrix_cell_fields")
        key = cell_key(row, registry_tuple)
        require(key not in matrix_rows, "duplicate_matrix_cell")
        policy = enum(row["policy"], POLICIES, "invalid_cell_policy")
        reason = row["exclusion_reason"]
        if policy == "excluded":
            reason = enum(reason, EXCLUSION_REASONS, "invalid_exclusion_reason")
        else:
            require(reason is None, "exclusion_reason_on_included_cell")
        matrix_rows[key] = CellPolicy(policy, reason)
    captured: dict[CellKey, str] = {}
    for value in bounded_list(observations["cells"], MAX_CELLS, "capture_cell_count_limit"):
        row = fields(value, {*KEY_FIELDS, "capture"}, "invalid_capture_cell_fields")
        key = cell_key(row, registry_tuple)
        require(key not in captured, "duplicate_capture_cell")
        captured[key] = enum(row["capture"], CAPTURES, "invalid_cell_capture")
    return Manifest(source, uc, mc, oc, tuple(len(registry) for registry in registries),
                    matrix_rows, captured)


def classify(policy: CellPolicy | None, capture: str | None,
             matrix_completeness: str, capture_completeness: str) -> tuple[str, str]:
    if policy is None:
        return ("policy_missing", "gap") if matrix_completeness == "declared_complete" else (
            "policy_unknown", "unknown")
    if policy.policy == "excluded":
        if capture is not None:
            return "excluded_observation", "gap"
        return "excluded", "excluded"
    if capture == "recorded":
        return "declared_recorded", "covered"
    if capture == "blocked":
        return "capture_blocked", "gap"
    if capture == "not_run":
        return "capture_not_run", "gap"
    return ("capture_missing", "gap") if capture_completeness == "declared_complete" else (
        "capture_unknown", "unknown")


def verdict(gaps: int, unknowns: int) -> str:
    return "fail" if gaps else "indeterminate" if unknowns else "pass"


def report_base() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "declared_route_coverage",
        "verification": "unverified_input",
        "gate": "indeterminate",
    }


def summary_counts(counts: Counter[str]) -> dict[str, int]:
    return {
        key: counts[key] for key in ("cells", "required", "advisory", "excluded",
                                    "undeclared", "declared_recorded", "gap", "unknown",
                                    "excluded_observation", "capture_without_policy")
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    states: Counter[str] = Counter()
    policy_counts: Counter[str] = Counter()
    capture_counts: Counter[str] = Counter()
    excluded_reasons: Counter[str] = Counter()
    required: Counter[str] = Counter()
    advisory: Counter[str] = Counter()
    by_axis = [[Counter() for _ in range(size)] for size in manifest.axis_counts]
    global_unknowns = []
    for code, completeness in zip(GLOBAL_UNKNOWNS, (manifest.universe_completeness,
                                                   manifest.matrix_completeness,
                                                   manifest.capture_completeness)):
        if completeness != "declared_complete":
            global_unknowns.append(code)

    for ordinal, key in enumerate(product(*(range(1, size + 1) for size in manifest.axis_counts)), 1):
        policy = manifest.matrix.get(key)
        capture = manifest.observations.get(key)
        state, result = classify(policy, capture, manifest.matrix_completeness, manifest.capture_completeness)
        policy_name = "undeclared" if policy is None else policy.policy
        capture_name = "missing" if capture is None else capture
        reason = None if policy is None else policy.exclusion_reason
        counts = Counter(cells=1)
        counts[policy_name] += 1
        if result in {"gap", "unknown"}:
            counts[result] += 1
        if state == "declared_recorded":
            counts["declared_recorded"] += 1
        if state == "excluded_observation":
            counts["excluded_observation"] += 1
        if policy is None and capture is not None:
            counts["capture_without_policy"] += 1
        totals.update(counts)
        states[state] += 1
        policy_counts[policy_name] += 1
        capture_counts[capture_name] += 1
        if reason is not None:
            excluded_reasons[reason] += 1
        if policy_name == "required":
            required[result] += 1
        elif policy_name == "advisory":
            advisory[result] += 1
        for axis_index, position in enumerate(key):
            by_axis[axis_index][position - 1].update(counts)
        rows.append({
            "cell": ordinal,
            **dict(zip(AXES, key)),
            "policy": policy_name,
            "exclusion_reason": reason,
            "capture": capture_name,
            "coverage_state": state,
            "comparison_result": result,
        })

    if policy_counts["required"] == 0:
        global_unknowns.append(GLOBAL_UNKNOWNS[-1])
    # An undeclared policy may conceal a required cell; an observation
    # against excluded policy indicates a plan/capture mismatch. Neither
    # can establish the required scope; retain known required gaps.
    required_scope_unknown = (
        len(global_unknowns) + policy_counts["undeclared"] + states["excluded_observation"])
    all_unknowns = totals["unknown"] + len(global_unknowns)
    return {
        **report_base(),
        "input_status": "evaluated", "source": manifest.source,
        "evaluation": "complete" if all_unknowns == 0 else "partial",
        "verdict": verdict(totals["gap"], all_unknowns),
        "required_verdict": verdict(required["gap"], required["unknown"] + required_scope_unknown),
        "universe_completeness": manifest.universe_completeness,
        "matrix_completeness": manifest.matrix_completeness,
        "capture_completeness": manifest.capture_completeness,
        "axis_counts": dict(zip(AXES, manifest.axis_counts)),
        "global_unknowns": global_unknowns,
        "counts": summary_counts(totals),
        "unknown_count": all_unknowns,
        "required_scope_unknown_count": required_scope_unknown,
        "policy_counts": {value: policy_counts[value] for value in POLICIES + ("undeclared",)},
        "capture_counts": {value: capture_counts[value] for value in CAPTURES + ("missing",)},
        "coverage_state_counts": {value: states[value] for value in CELL_STATES},
        "required_counts": {value: required[value] for value in ("covered", "gap", "unknown")},
        "advisory_counts": {value: advisory[value] for value in ("covered", "gap", "unknown")},
        "exclusion_reason_counts": {value: excluded_reasons[value] for value in EXCLUSION_REASONS},
        "axis_summaries": {axis: [{"ordinal": ordinal, **summary_counts(counts)}
                                  for ordinal, counts in enumerate(axis_rows, 1)]
                           for axis, axis_rows in zip(AXES, by_axis)},
        "cells": rows,
    }


def invalid(code: str) -> dict[str, Any]:
    return {**report_base(), "input_status": "invalid", "evaluation": "not_evaluated",
            "verdict": "indeterminate", "required_verdict": "indeterminate",
            "reason_code": code}


def evaluate_bytes(data: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(parse_json(data)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(report: dict[str, Any]) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args:
        sys.stderr.write("Usage: python3 -B route_coverage.py < manifest.json\n")
        return 2
    try:
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
    except OSError:
        code, report = 1, invalid("input_unavailable")
    else:
        code, report = evaluate_bytes(data)
    output = encode(report)
    if len(output) > MAX_OUTPUT_BYTES:
        code, output = 1, encode(invalid("output_byte_limit"))
    sys.stdout.buffer.write(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
