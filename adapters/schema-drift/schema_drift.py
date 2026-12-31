#!/usr/bin/env python3
"""Compare declared documentation and metadata snapshots; no SQL or database access."""
from __future__ import annotations

from collections import Counter
import json
import re
import sys
from typing import Any

MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_TABLES = 256
MAX_COLUMNS = 256
MAX_CONSTRAINTS = 256
MAX_TOTAL_ITEMS = 8000
ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
FINGERPRINT = re.compile(r"[a-f0-9]{64}\Z")
COVERAGE = {"complete", "partial", "unknown"}
CONSTRAINTS = {"primary_key", "unique", "foreign_key", "check", "not_null", "exclusion", "other", "unknown"}
STATUSES = ("matched", "changed", "added", "removed", "unknown")
TOP_FIELDS = {"schema_version", "source", "documented", "observed"}
SNAPSHOT_FIELDS = {"scope_id", "table_coverage", "tables"}
TABLE_FIELDS = {"id", "column_coverage", "constraint_coverage", "columns", "constraints"}
COLUMN_FIELDS = {"id", "type_id", "nullable", "default_kind", "default_sha256"}
CONSTRAINT_FIELDS = {"id", "kind", "column_ids", "definition_sha256"}


class InputIssue(ValueError):
    """Unsupported or contradictory declarations, not a product failure."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def exact(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, reason)
    return value


def choose(value: Any, choices: set[str], reason: str) -> str:
    require(type(value) is str and value in choices, reason)
    return value


def identity(value: Any, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    require(type(value) is str and ID.fullmatch(value) is not None, "invalid_opaque_identifier")
    return value


def fingerprint(value: Any, nullable: bool = False) -> str | None:
    if nullable and value is None:
        return None
    require(type(value) is str and FINGERPRINT.fullmatch(value) is not None, "invalid_fingerprint")
    return value


def sequence(value: Any, limit: int, reason: str) -> list[Any]:
    require(type(value) is list and len(value) <= limit, reason)
    return value


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 3, "integer_token_limit")
        return int(raw)

    def noninteger(_raw: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                          parse_int=integer, parse_float=noninteger, parse_constant=noninteger)
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("invalid_json") from None
    items = [(root, 1)]
    count = 0
    while items:
        value, depth = items.pop()
        count += 1
        require(count <= MAX_VALUES and depth <= MAX_DEPTH, "input_structure_limit")
        if type(value) is dict:
            items.extend((v, depth + 1) for v in value.values())
        elif type(value) is list:
            items.extend((v, depth + 1) for v in value)
    return root


def parse_snapshot(value: Any) -> tuple[dict[str, Any], int]:
    raw = exact(value, SNAPSHOT_FIELDS, "invalid_snapshot_shape")
    scope = identity(raw["scope_id"], optional=True)
    coverage = choose(raw["table_coverage"], COVERAGE, "invalid_table_coverage")
    tables = sequence(raw["tables"], MAX_TABLES, "table_count_limit")
    require(coverage != "unknown" or not tables, "unknown_table_coverage_has_items")
    total = len(tables)
    result = {}
    for entry in tables:
        table = exact(entry, TABLE_FIELDS, "invalid_table_shape")
        table_id = identity(table["id"])
        require(table_id not in result, "duplicate_table_id")
        cc = choose(table["column_coverage"], COVERAGE, "invalid_column_coverage")
        kc = choose(table["constraint_coverage"], COVERAGE, "invalid_constraint_coverage")
        raw_columns = sequence(table["columns"], MAX_COLUMNS, "column_count_limit")
        raw_constraints = sequence(table["constraints"], MAX_CONSTRAINTS, "constraint_count_limit")
        total += len(raw_columns) + len(raw_constraints)
        require(total <= MAX_TOTAL_ITEMS, "total_metadata_item_limit")
        require(cc != "unknown" or not raw_columns, "unknown_column_coverage_has_items")
        require(kc != "unknown" or not raw_constraints, "unknown_constraint_coverage_has_items")
        columns = {}
        for entry_column in raw_columns:
            column = exact(entry_column, COLUMN_FIELDS, "invalid_column_shape")
            column_id = identity(column["id"])
            require(column_id not in columns, "duplicate_column_id")
            type_id = identity(column["type_id"], optional=True)
            nullable = column["nullable"]
            require(nullable is None or type(nullable) is bool, "invalid_nullability")
            kind = choose(column["default_kind"], {"none", "fingerprint", "unknown"}, "invalid_default_kind")
            if kind == "fingerprint":
                default = fingerprint(column["default_sha256"])
            else:
                require(column["default_sha256"] is None, "unexpected_default_fingerprint")
                default = None
            columns[column_id] = {"type": type_id, "nullable": nullable,
                                  "default": None if kind == "unknown" else (kind, default)}
        constraints = {}
        for entry_constraint in raw_constraints:
            constraint = exact(entry_constraint, CONSTRAINT_FIELDS, "invalid_constraint_shape")
            constraint_id = identity(constraint["id"])
            require(constraint_id not in constraints, "duplicate_constraint_id")
            kind = choose(constraint["kind"], CONSTRAINTS, "unsupported_constraint_kind")
            referenced = constraint["column_ids"]
            if referenced is not None:
                ids = sequence(referenced, MAX_COLUMNS, "constraint_column_count_limit")
                col_ids = tuple(identity(col) for col in ids)
                require(len(set(col_ids)) == len(col_ids), "duplicate_constraint_column_id")
                require(cc != "complete" or all(col in columns for col in col_ids),
                        "constraint_references_absent_declared_column")
            else:
                col_ids = None
            constraints[constraint_id] = {"kind": None if kind == "unknown" else kind,
                                          "columns": col_ids,
                                          "definition": fingerprint(constraint["definition_sha256"], nullable=True)}
        result[table_id] = {"columns": columns, "column_coverage": cc,
                            "constraints": constraints, "constraint_coverage": kc}
    return {"scope_id": scope, "coverage": coverage, "tables": result}, total


def inconclusive(reason: str) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_schema_drift",
        "evidence": "offline_manifest_unverified", "status": "inconclusive",
        "reason_code": reason, "counts": None, "tables": [],
        "whole_scope_verdict": "not_established", "database_connected": False, "sql_executed": False,
    }


def empty_counts() -> dict[str, int]:
    return dict.fromkeys(STATUSES, 0)


def missing_status(before: Any, after: Any, before_coverage: str, after_coverage: str) -> tuple[str, str]:
    if before is None:
        return ("added", "not_listed_in_complete_documentation") if before_coverage == "complete" else ("unknown", "documented_listing_incomplete")
    if after is None:
        return ("removed", "missing_from_complete_observation") if after_coverage == "complete" else ("unknown", "observed_listing_incomplete")
    raise AssertionError("not a missing endpoint")


def compare_attributes(a: dict[str, Any], b: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    result = []
    for field in a:
        before, after = a[field], b[field]
        status = "unknown" if before is None or after is None else "matched" if before == after else "changed"
        result.append({"attribute": field, "status": status})
    states = {item["status"] for item in result}
    return ("changed" if "changed" in states else "unknown" if "unknown" in states else "matched"), result


def compare_children(a: dict[str, Any], b: dict[str, Any], left_cov: str, right_cov: str, prefix: str,
                     summary: dict[str, int], attrs_summary: Counter[str]) -> list[dict[str, Any]]:
    rows = []
    for ordinal, key in enumerate(sorted(a.keys() | b.keys()), 1):
        x, y = a.get(key), b.get(key)
        row = {"ref": f"{prefix}_{ordinal:04d}"}
        if x is None or y is None:
            status, reason = missing_status(x, y, left_cov, right_cov)
            row.update({"status": status, "reason_code": reason, "attributes": []})
        else:
            status, attributes = compare_attributes(x, y)
            attrs_summary.update(item["status"] for item in attributes)
            row.update({"status": status, "reason_code": None, "attributes": attributes})
        summary[status] += 1
        rows.append(row)
    return rows


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        root = exact(raw, TOP_FIELDS, "invalid_manifest_shape")
        require(type(root["schema_version"]) is int and root["schema_version"] == 1, "unsupported_version")
        choose(root["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
        documented, dlen = parse_snapshot(root["documented"])
        observed, olen = parse_snapshot(root["observed"])
        require(dlen + olen <= MAX_TOTAL_ITEMS, "total_metadata_item_limit")
        if documented["scope_id"] is None or observed["scope_id"] is None:
            return inconclusive("scope_identity_unknown")
        if documented["scope_id"] != observed["scope_id"]:
            return inconclusive("scope_identity_mismatch")
    except InputIssue as exc:
        return inconclusive(str(exc))
    left, right = documented["tables"], observed["tables"]
    counts = {"tables": empty_counts(), "columns": empty_counts(), "constraints": empty_counts()}
    attr_counts: Counter[str] = Counter()
    rows = []
    for ordinal, key in enumerate(sorted(left.keys() | right.keys()), 1):
        a, b = left.get(key), right.get(key)
        row = {"table_ref": f"table_{ordinal:04d}"}
        if a is None or b is None:
            status, reason = missing_status(a, b, documented["coverage"], observed["coverage"])
            # No independent child verdicts for a table whose other endpoint is absent.
            row.update({"status": status, "reason_code": reason, "columns": [], "constraints": []})
        else:
            columns = compare_children(a["columns"], b["columns"], a["column_coverage"],
                                       b["column_coverage"], "column", counts["columns"], attr_counts)
            constraints = compare_children(a["constraints"], b["constraints"], a["constraint_coverage"],
                                           b["constraint_coverage"], "constraint", counts["constraints"], attr_counts)
            children = columns + constraints
            incomplete = any(table[cov] != "complete" for table in (a, b)
                             for cov in ("column_coverage", "constraint_coverage"))
            if any(x["status"] in ("added", "removed", "changed") for x in children):
                status = "changed"
            elif incomplete or any(x["status"] == "unknown" for x in children):
                status = "unknown"
            else:
                status = "matched"
            row.update({"status": status, "reason_code": "child_listing_incomplete" if incomplete else None,
                        "columns": columns, "constraints": constraints})
        counts["tables"][status] += 1
        rows.append(row)
    coverage = "complete_declared_listing" if (
        documented["coverage"] == observed["coverage"] == "complete" and
        all(table[s] == "complete" for snapshot in (documented, observed)
            for table in snapshot["tables"].values() for s in ("column_coverage", "constraint_coverage"))
    ) else "partial_or_unknown_listing"
    total_unknown = sum(category["unknown"] for category in counts.values()) + attr_counts["unknown"]
    return {
        "schema_version": 1, "format": "wakequeue.offline_schema_drift",
        "evidence": "offline_manifest_unverified", "status": "evaluated",
        "whole_scope_verdict": "not_established", "declared_listing_coverage": coverage,
        "unknown_attributes_present": attr_counts["unknown"] > 0,
        "unknown_comparisons_present": total_unknown > 0 or coverage != "complete_declared_listing",
        "counts": counts,
        "attribute_counts": {k: attr_counts[k] for k in ("matched", "changed", "unknown")},
        "tables": rows, "database_connected": False, "sql_executed": False,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--help"]:
        print("Usage: python3 -B schema_drift.py < local-declared-schema.json")
        return 0
    if args:
        result = inconclusive("invalid_cli_arguments")
    else:
        try:
            result = evaluate(decode(sys.stdin.buffer.read(MAX_INPUT + 1)))
        except InputIssue as exc:
            result = inconclusive(str(exc))
        except OSError:
            result = inconclusive("input_read_error")
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    if len(encoded) > MAX_OUTPUT:
        result = inconclusive("output_byte_limit")
        encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    print(encoded)
    return 2 if result["status"] == "inconclusive" else 0


if __name__ == "__main__":
    raise SystemExit(main())
