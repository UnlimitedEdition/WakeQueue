#!/usr/bin/env python3
"""Compare declared index-shape requirements across two offline snapshots."""

from __future__ import annotations

import json
import re
import sys
from typing import Any


MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_REQUIREMENTS = 128
MAX_INDEXES = 512
MAX_KEYS = 64
MAX_TOTAL_COMPONENTS = 8_000
OPAQUE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
METHODS = {"btree", "hash", "gist", "spgist", "gin", "brin", "other", "unknown"}
TOPOLOGIES = {"ordinary", "partitioned", "unknown"}
COVERAGE = {"complete", "partial", "unknown"}
STATES = ("shape_present", "shape_absent", "unknown")
TRANSITIONS = (
    "retained_declared_shape", "lost_declared_shape", "gained_declared_shape",
    "absent_both", "unknown_comparison",
)
ROOT_FIELDS = {"schema_version", "source", "policy", "requirements", "before", "after"}
REQUIREMENT_FIELDS = {"id", "relation_id", "keys", "required_columns", "predicate_id", "options_id"}
SNAPSHOT_FIELDS = {"scope_id", "server_major", "normalization", "coverage", "indexes"}
INDEX_FIELDS = {
    "id", "relation_id", "method", "topology", "keys", "includes", "predicate_id",
    "options_id", "definition_complete", "valid", "ready", "live",
}
KEY_FIELDS = {"kind", "identity", "opclass_id", "collation_id", "order", "nulls"}
Key = tuple[str, str, str, str | None, str, str]


class InputIssue(ValueError):
    """Invalid or unsupported declaration; not a product failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, code)
    return value


def choose(value: Any, choices: set[str], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def identity(value: Any, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    require(type(value) is str and OPAQUE_ID.fullmatch(value) is not None, "invalid_opaque_identifier")
    return value


def array(value: Any, maximum: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, code)
    return value


def optional_bool(value: Any) -> bool | None:
    require(value is None or type(value) is bool, "invalid_boolean")
    return value


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in items:
            require(key not in out, "duplicate_json_key")
            out[key] = value
        return out

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 3, "integer_token_limit")
        return int(raw)

    def unsupported_number(_raw: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        root = json.loads(
            data.decode("utf-8"), object_pairs_hook=pairs, parse_int=integer,
            parse_float=unsupported_number, parse_constant=unsupported_number,
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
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
            stack.extend((x, depth + 1) for x in value.values())
        elif type(value) is list:
            stack.extend((x, depth + 1) for x in value)
    return root


def parse_keys(raw: Any, method: str, mandatory: bool) -> tuple[Key, ...]:
    keys = array(raw, MAX_KEYS, "key_count_limit")
    require(not mandatory or keys, "missing_index_keys")
    parsed = []
    for item in keys:
        key = exact(item, KEY_FIELDS, "invalid_key_shape")
        order = choose(key["order"], {"asc", "desc", "na"}, "invalid_key_order")
        nulls = choose(key["nulls"], {"first", "last", "na"}, "invalid_key_null_order")
        require(method != "btree" or (order != "na" and nulls != "na"),
                "btree_order_not_explicit")
        parsed.append((
            choose(key["kind"], {"column", "expression"}, "invalid_key_kind"),
            identity(key["identity"]), identity(key["opclass_id"]),
            identity(key["collation_id"], nullable=True), order, nulls,
        ))
    return tuple(parsed)


def parse_columns(raw: Any) -> frozenset[str]:
    ids = array(raw, MAX_KEYS, "column_count_limit")
    parsed = frozenset(identity(item) for item in ids)
    require(len(parsed) == len(ids), "duplicate_column_id")
    return parsed


def parse_requirements(raw: Any) -> tuple[dict[str, dict[str, Any]], int]:
    rows = array(raw, MAX_REQUIREMENTS, "requirement_count_limit")
    require(len(rows) > 0, "no_requirements_declared")
    result: dict[str, dict[str, Any]] = {}
    total = 0
    for item in rows:
        entry = exact(item, REQUIREMENT_FIELDS, "invalid_requirement_shape")
        req_id = identity(entry["id"])
        require(req_id not in result, "duplicate_requirement_id")
        keys = parse_keys(entry["keys"], "btree", mandatory=True)
        columns = parse_columns(entry["required_columns"])
        total += len(keys) + len(columns)
        result[req_id] = {
            "relation": identity(entry["relation_id"]), "keys": keys, "columns": columns,
            "predicate": identity(entry["predicate_id"], nullable=True),
            "options": identity(entry["options_id"]),
        }
    return result, total


def parse_snapshot(raw: Any) -> tuple[dict[str, Any], int]:
    snapshot = exact(raw, SNAPSHOT_FIELDS, "invalid_snapshot_shape")
    scope = identity(snapshot["scope_id"], nullable=True)
    version = snapshot["server_major"]
    require(version is None or (type(version) is int and 10 <= version <= 99),
            "unsupported_server_major_label")
    choose(snapshot["normalization"], {"opaque-catalog-v1"}, "unsupported_normalization")
    coverage = choose(snapshot["coverage"], COVERAGE, "invalid_catalog_coverage")
    indexes = array(snapshot["indexes"], MAX_INDEXES, "index_count_limit")
    require(coverage != "unknown" or not indexes, "unknown_catalog_has_items")
    result: dict[str, dict[str, Any]] = {}
    total = 0
    for raw_index in indexes:
        index = exact(raw_index, INDEX_FIELDS, "invalid_index_shape")
        idx = identity(index["id"])
        require(idx not in result, "duplicate_index_id")
        method = choose(index["method"], METHODS, "unsupported_index_method")
        complete = index["definition_complete"]
        require(type(complete) is bool, "invalid_definition_completeness")
        relation = identity(index["relation_id"], nullable=True)
        options = identity(index["options_id"], nullable=True)
        require(not complete or (relation is not None and options is not None and method != "unknown"),
                "complete_definition_missing_identity")
        keys = parse_keys(index["keys"], method, mandatory=complete)
        includes = parse_columns(index["includes"])
        total += len(keys) + len(includes)
        require(total <= MAX_TOTAL_COMPONENTS, "total_component_limit")
        result[idx] = {
            "relation": relation, "method": method,
            "topology": choose(index["topology"], TOPOLOGIES, "invalid_index_topology"),
            "keys": keys, "includes": includes,
            "predicate": identity(index["predicate_id"], nullable=True),
            "options": options, "complete": complete,
            "flags": tuple(optional_bool(index[name]) for name in ("valid", "ready", "live")),
        }
    return {"scope": scope, "server_major": version, "coverage": coverage, "indexes": result}, total


def eligible_shape(required: dict[str, Any], index: dict[str, Any]) -> str:
    """Compare only the declared shape; no planner or database semantics."""
    if (index["relation"] is not None and index["relation"] != required["relation"]):
        return "no_match"
    if index["method"] not in ("btree", "unknown") or index["topology"] == "partitioned":
        return "no_match"
    if False in index["flags"]:
        return "no_match"
    # An incomplete definition must never become positive evidence. Known
    # exclusions above are still definitive for this narrowly declared shape.
    if not index["complete"] or index["relation"] is None or index["method"] == "unknown":
        return "unknown"
    if (index["keys"][:len(required["keys"])] != required["keys"] or
            index["predicate"] != required["predicate"] or
            index["options"] != required["options"]):
        return "no_match"
    available_columns = index["includes"] | frozenset(
        key[1] for key in index["keys"] if key[0] == "column"
    )
    if not required["columns"].issubset(available_columns):
        return "no_match"
    # Unknown usability/topology cannot rescue a known shape mismatch.
    if index["topology"] == "unknown" or None in index["flags"]:
        return "unknown"
    return "match"


def evaluate_snapshot(required: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    matches: list[int] = []
    uncertain = 0
    # Ordinals are private-input-local and phase-scoped. No original IDs leak.
    for ordinal, idx in enumerate(sorted(snapshot["indexes"]), 1):
        verdict = eligible_shape(required, snapshot["indexes"][idx])
        if verdict == "match":
            matches.append(ordinal)
        elif verdict == "unknown":
            uncertain += 1
    if matches:
        state, reason = "shape_present", "declared_shape_witness"
    elif uncertain:
        state, reason = "unknown", "possible_unresolved_index"
    elif snapshot["coverage"] != "complete":
        state, reason = "unknown", "catalog_listing_incomplete"
    else:
        state, reason = "shape_absent", "no_match_in_complete_declared_listing"
    return {
        "state": state, "reason_code": reason, "listing_coverage": snapshot["coverage"],
        "witness_ref": f"index_{matches[0]:04d}" if matches else None,
        "matching_index_count": len(matches), "unresolved_index_count": uncertain,
    }


def transition(before: str, after: str) -> str:
    if "unknown" in (before, after):
        return "unknown_comparison"
    if before == after:
        return "retained_declared_shape" if before == "shape_present" else "absent_both"
    return "lost_declared_shape" if before == "shape_present" else "gained_declared_shape"


def envelope(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_index_contract",
        "evidence": "offline_projection_unverified", "status": status, "reason_code": reason,
        "database_connected": False, "sql_executed": False, "database_mutated": False,
        "migration_executed": False, "planner_verified": False,
        "migration_compatibility_verified": False,
    }


def inconclusive(reason: str) -> dict[str, Any]:
    return {**envelope("inconclusive", reason), "counts": None, "requirements": []}


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        manifest = exact(raw, ROOT_FIELDS, "invalid_manifest_shape")
        require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1,
                "unsupported_version")
        choose(manifest["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
        choose(manifest["policy"], {"literal_btree_prefix_v1"}, "unsupported_policy")
        requirements, req_components = parse_requirements(manifest["requirements"])
        before, before_components = parse_snapshot(manifest["before"])
        after, after_components = parse_snapshot(manifest["after"])
        require(req_components + before_components + after_components <= MAX_TOTAL_COMPONENTS,
                "total_component_limit")
        require(before["scope"] is not None and after["scope"] is not None, "scope_identity_unknown")
        require(before["scope"] == after["scope"], "scope_identity_mismatch")
        require(before["server_major"] is not None and after["server_major"] is not None,
                "server_major_unknown")
        require(before["server_major"] == after["server_major"], "server_major_mismatch")
    except InputIssue as exc:
        return inconclusive(str(exc))
    counts = {
        "before": dict.fromkeys(STATES, 0), "after": dict.fromkeys(STATES, 0),
        "transitions": dict.fromkeys(TRANSITIONS, 0),
    }
    outcomes = []
    for ordinal, req_id in enumerate(sorted(requirements), 1):
        needed = requirements[req_id]
        old = evaluate_snapshot(needed, before)
        new = evaluate_snapshot(needed, after)
        change = transition(old["state"], new["state"])
        counts["before"][old["state"]] += 1
        counts["after"][new["state"]] += 1
        counts["transitions"][change] += 1
        outcomes.append({
            "requirement_ref": f"requirement_{ordinal:04d}",
            "before": old, "after": new, "transition": change,
        })
    return {
        **envelope("evaluated", None),
        "requirement_count": len(outcomes), "counts": counts, "requirements": outcomes,
        "comparison_coverage": (
            "partial" if any(snapshot["coverage"] != "complete" for snapshot in (before, after))
            or counts["transitions"]["unknown_comparison"] else "complete_declared_requirements"
        ),
    }


def run(data: bytes) -> tuple[dict[str, Any], int]:
    try:
        report = evaluate(decode(data))
    except InputIssue as exc:
        report = inconclusive(str(exc))
    return report, 0 if report["status"] == "evaluated" else 2


def main() -> int:
    # Exactly one supplied stdin document; never resolve paths or open files.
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
