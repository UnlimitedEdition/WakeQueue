#!/usr/bin/env python3
"""Offline comparisons of declared table/index size snapshots; never query a database."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from fractions import Fraction
import json
import re
import sys
from typing import Any

MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_SNAPSHOTS = 64
MAX_RELATIONS = 512
MAX_TOTAL_RELATIONS = 4000
MAX_BYTES_VALUE = (1 << 60) - 1
MAX_SECONDS = 10_000_000_000  # Covers all differences within the declared year domain.
ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
TOP = {"schema_version", "source", "as_of_utc", "policy", "snapshots"}
POLICY = {"max_gap_seconds", "max_staleness_seconds"}
SNAPSHOT = {"at_utc", "scope_id", "schema_id", "units", "coverage", "maintenance", "relations"}
RELATION = {"id", "identity_id", "coverage", "table_bytes", "index_bytes"}


class InputIssue(ValueError):
    """Unsupported or malformed input, not product failure."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def exact(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == keys, reason)
    return value


def choose(value: Any, choices: set[str], reason: str) -> str:
    require(isinstance(value, str) and value in choices, reason)
    return value


def integer(value: Any, low: int, high: int, reason: str) -> int:
    require(type(value) is int and low <= value <= high, reason)
    return value


def identifier(value: Any, allow_unknown: bool = False) -> str | None:
    if value is None and allow_unknown:
        return None
    require(isinstance(value, str) and ID.fullmatch(value) is not None, "invalid_identifier")
    return value


def timestamp(value: Any) -> datetime:
    require(isinstance(value, str) and STAMP.fullmatch(value) is not None, "invalid_utc_timestamp")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise InputIssue("invalid_utc_timestamp") from None
    require(1900 <= parsed.year <= 2199, "timestamp_out_of_domain")
    return parsed


def seconds(a: datetime, b: datetime) -> int:
    delta = b - a
    value = delta.days * 86400 + delta.seconds
    require(0 <= value <= MAX_SECONDS, "interval_seconds_out_of_domain")
    return value


def load_json(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result

    def parse_int(value: str) -> int:
        require(len(value.lstrip("-")) <= 20, "integer_token_limit")
        return int(value)

    def reject_number(_value: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_int=parse_int,
                           parse_float=reject_number, parse_constant=reject_number)
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
    todo = [(value, 1)]
    count = 0
    while todo:
        item, depth = todo.pop()
        count += 1
        require(count <= MAX_VALUES and depth <= MAX_DEPTH, "input_structure_limit")
        if isinstance(item, dict):
            todo.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            todo.extend((child, depth + 1) for child in item)
    return value


def validate(raw: Any) -> tuple[dict[str, Any], datetime, list[dict[str, Any]]]:
    root = exact(raw, TOP, "invalid_manifest_shape")
    integer(root["schema_version"], 1, 1, "unsupported_version")
    choose(root["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
    as_of = timestamp(root["as_of_utc"])
    policy = exact(root["policy"], POLICY, "missing_or_invalid_policy")
    for k in POLICY:
        integer(policy[k], 1, MAX_SECONDS, "invalid_age_or_gap_limit")
    snapshots = root["snapshots"]
    require(isinstance(snapshots, list) and len(snapshots) <= MAX_SNAPSHOTS, "snapshot_count_limit")
    validated = []
    total_relations = 0
    last = None
    for i, item in enumerate(snapshots):
        snap = exact(item, SNAPSHOT, "invalid_snapshot_shape")
        at = timestamp(snap["at_utc"])
        require(last is None or at > last, "duplicate_or_nonmonotonic_timestamp")
        require(at <= as_of, "snapshot_after_declared_as_of")
        if last is not None:
            seconds(last, at)
        last = at
        scope = identifier(snap["scope_id"], allow_unknown=True)
        schema = identifier(snap["schema_id"], allow_unknown=True)
        units = choose(snap["units"], {"bytes", "unknown"}, "unsupported_units")
        coverage = choose(snap["coverage"], {"measured", "unknown"}, "unsupported_coverage")
        maintenance = choose(snap["maintenance"], {"initial"} if i == 0 else
                             {"none", "maintenance", "reset", "unknown"}, "invalid_maintenance_flag")
        rows = snap["relations"]
        require(isinstance(rows, list) and len(rows) <= MAX_RELATIONS, "relation_count_limit")
        total_relations += len(rows)
        require(total_relations <= MAX_TOTAL_RELATIONS, "total_relation_count_limit")
        by_id = {}
        for row in rows:
            relation = exact(row, RELATION, "invalid_relation_shape")
            identity = identifier(relation["id"])
            require(identity not in by_id, "duplicate_relation_id")
            version = identifier(relation["identity_id"], allow_unknown=True)
            state = choose(relation["coverage"], {"measured", "unknown"}, "unsupported_relation_coverage")
            if state == "measured":
                require(coverage == "measured" and units == "bytes", "measurement_conflicts_with_snapshot")
                table = integer(relation["table_bytes"], 0, MAX_BYTES_VALUE, "invalid_table_bytes")
                index = integer(relation["index_bytes"], 0, MAX_BYTES_VALUE, "invalid_index_bytes")
            else:
                require(relation["table_bytes"] is None and relation["index_bytes"] is None, "unknown_coverage_has_measurement")
                table = index = None
            by_id[identity] = {"identity_id": version, "coverage": state, "table": table, "index": index}
        validated.append({"at": at, "scope_id": scope, "schema_id": schema, "units": units,
                          "coverage": coverage, "maintenance": maintenance, "relations": by_id})
    if last is not None:
        seconds(last, as_of)
    return root, as_of, validated


def unavailable(reason: str) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_database_growth",
        "evidence": "offline_projection_unverified", "status": "inconclusive",
        "reason_code": reason, "intervals": [], "database_connected": False, "sql_executed": False,
        "forecast_generated": False,
    }


def direction(delta: int) -> str:
    return "increase" if delta > 0 else "decrease" if delta < 0 else "unchanged"


def rational(value: int, elapsed: int) -> dict[str, int]:
    exact_value = Fraction(value, elapsed)
    return {"numerator": exact_value.numerator, "denominator": exact_value.denominator}


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        root, as_of, snapshots = validate(raw)
    except InputIssue as exc:
        return unavailable(str(exc))
    ids = sorted({identity for snap in snapshots for identity in snap["relations"]})
    aliases = {identity: f"relation_{n:04d}" for n, identity in enumerate(ids, 1)}
    policy = root["policy"]
    if not snapshots:
        freshness = {"status": "unknown", "reason_code": "no_observations", "age_seconds": None}
    else:
        age = seconds(snapshots[-1]["at"], as_of)
        if age > policy["max_staleness_seconds"]:
            freshness = {"status": "stale", "reason_code": "declared_age_limit_exceeded", "age_seconds": age}
        elif snapshots[-1]["coverage"] != "measured" or snapshots[-1]["units"] != "bytes":
            freshness = {"status": "unknown", "reason_code": "latest_coverage_unknown", "age_seconds": age}
        elif snapshots[-1]["scope_id"] is None or snapshots[-1]["schema_id"] is None:
            freshness = {"status": "unknown", "reason_code": "latest_scope_or_schema_unknown", "age_seconds": age}
        else:
            freshness = {"status": "within_declared_age_limit", "reason_code": "timestamp_age_within_limit", "age_seconds": age}
    intervals = []
    summary: Counter[str] = Counter()
    for n in range(1, len(snapshots)):
        before, after = snapshots[n - 1:n + 1]
        elapsed = seconds(before["at"], after["at"])
        reasons = []
        if elapsed > policy["max_gap_seconds"]:
            reasons.append("gap_exceeds_declared_limit")
        if before["coverage"] != "measured" or after["coverage"] != "measured":
            reasons.append("snapshot_coverage_unknown")
        if before["units"] != "bytes" or after["units"] != "bytes":
            reasons.append("units_unknown")
        if before["scope_id"] is None or after["scope_id"] is None:
            reasons.append("scope_unknown")
        elif before["scope_id"] != after["scope_id"]:
            reasons.append("scope_changed")
        if before["schema_id"] is None or after["schema_id"] is None:
            reasons.append("schema_unknown")
        elif before["schema_id"] != after["schema_id"]:
            reasons.append("schema_changed")
        if after["maintenance"] == "reset":
            reasons.append("measurement_reset")
        elif after["maintenance"] == "unknown":
            reasons.append("maintenance_status_unknown")
        relations = []
        for identity in sorted(set(before["relations"]) | set(after["relations"])):
            a = before["relations"].get(identity)
            b = after["relations"].get(identity)
            relation_reasons = list(reasons)
            if a is None or b is None:
                relation_reasons.append("relation_missing_at_endpoint")
            else:
                if a["identity_id"] is None or b["identity_id"] is None:
                    relation_reasons.append("relation_identity_unknown")
                elif a["identity_id"] != b["identity_id"]:
                    relation_reasons.append("relation_identity_changed")
                if a["coverage"] != "measured" or b["coverage"] != "measured":
                    relation_reasons.append("relation_coverage_unknown")
            result = {"relation_ref": aliases[identity]}
            if relation_reasons:
                result.update({"status": "unknown", "reason_codes": sorted(relation_reasons),
                               "delta_bytes": None, "observed_rate_bytes_per_second": None})
            else:
                table_delta = b["table"] - a["table"]
                index_delta = b["index"] - a["index"]
                total_delta = table_delta + index_delta
                maintained = after["maintenance"] == "maintenance"
                result.update({
                    "status": "observed_after_maintenance" if maintained else "observed",
                    "reason_codes": ["declared_maintenance"] if maintained else [],
                    "direction": direction(total_delta),
                    "delta_bytes": {"table": table_delta, "index": index_delta, "total": total_delta},
                    "observed_rate_bytes_per_second": None if maintained else rational(total_delta, elapsed),
                })
            summary[result["status"]] += 1
            relations.append(result)
        intervals.append({
            "interval_ref": f"interval_{n:04d}", "from_snapshot_ref": f"snapshot_{n:04d}",
            "to_snapshot_ref": f"snapshot_{n+1:04d}", "elapsed_seconds": elapsed,
            "status": "unknown" if reasons or not relations or all(x["status"] == "unknown" for x in relations)
                      else "partial" if any(x["status"] == "unknown" for x in relations) else "observed",
            "reason_codes": sorted(reasons) if reasons else (["no_relations_observed"] if not relations else []),
            "relations": relations,
        })
    return {
        "schema_version": 1, "format": "wakequeue.offline_database_growth",
        "evidence": "offline_projection_unverified",
        "status": "insufficient_observations" if len(snapshots) < 2 else "evaluated",
        "policy": policy.copy(), "snapshot_count": len(snapshots), "latest_freshness": freshness,
        "relation_pair_counts": {k: summary[k] for k in ("observed", "observed_after_maintenance", "unknown")},
        "intervals": intervals, "database_connected": False, "sql_executed": False,
        "forecast_generated": False,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--help"]:
        print("Usage: python3 -B db_growth.py < local-growth-manifest.json")
        return 0
    if args:
        result = unavailable("invalid_cli_arguments")
    else:
        try:
            result = evaluate(load_json(sys.stdin.buffer.read(MAX_INPUT + 1)))
        except InputIssue as exc:
            result = unavailable(str(exc))
        except OSError:
            result = unavailable("input_read_error")
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    if len(encoded) > MAX_OUTPUT:
        result = unavailable("output_byte_limit")
        encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    print(encoded)
    return 2 if result["status"] == "inconclusive" else 0


if __name__ == "__main__":
    raise SystemExit(main())
