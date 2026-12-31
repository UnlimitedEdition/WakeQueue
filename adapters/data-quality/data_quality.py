#!/usr/bin/env python3
"""Validate declared synthetic/redacted records offline, without import or mutation."""
from __future__ import annotations

import collections
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from typing import Any

MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_DEPTH = 32
MAX_VALUES = 150_000
MAX_RECORDS = 1000
MAX_FIELDS = 64
MAX_REFERENCE_SETS = 16
MAX_REFERENCES = 5000
MAX_STRING = 4096
MIN_INT64 = -(1 << 63)
MAX_INT64 = (1 << 63) - 1
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}\Z")
ROOT_KEYS = {"schema_version", "source", "policy", "fields", "reference_sets", "records"}
POLICY_KEYS = {"batch_mode", "duplicate_ids", "unknown_fields", "id_field", "id_existing_set"}
FIELD_KEYS = {"name", "required", "nullable", "type", "integer_min", "integer_max", "enum", "reference_set"}
SET_KEYS = {"name", "type", "values"}


class InvalidInput(ValueError):
    """An invalid declaration or transport cannot establish row dispositions."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InvalidInput(reason)


def exact(value: Any, fields: set[str], reason: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == fields, reason)
    return value


def name(value: Any, reason: str) -> str:
    require(isinstance(value, str) and NAME.fullmatch(value) is not None, reason)
    return value


def choice(value: Any, choices: set[str], reason: str) -> str:
    require(isinstance(value, str) and value in choices, reason)
    return value


def scalar_type(value: Any, kind: str) -> bool:
    if kind == "string":
        return type(value) is str and len(value) <= MAX_STRING
    if kind == "integer":
        return type(value) is int
    if kind == "boolean":
        return type(value) is bool
    return False


def int64(value: Any) -> bool:
    return type(value) is int and MIN_INT64 <= value <= MAX_INT64


def identity_type(value: Any, kind: str) -> bool:
    # Empty strings are not IDs. No trimming, coercion or case folding.
    return (kind == "string" and scalar_type(value, kind) and value != "") or (kind == "integer" and int64(value))


def load_json(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 20, "integer_token_limit")
        return int(raw)

    def decimal(raw: str) -> Decimal:
        require(len(raw) <= 80, "decimal_token_limit")
        try:
            value = Decimal(raw)
        except InvalidOperation:
            raise InvalidInput("invalid_numeric_value") from None
        require(value.is_finite(), "invalid_numeric_value")
        parts = value.as_tuple()
        require(len(parts.digits) <= 32 and -18 <= parts.exponent <= 18, "decimal_token_limit")
        return value

    def constant(_raw: str) -> None:
        raise InvalidInput("invalid_numeric_value")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                          parse_int=integer, parse_float=decimal, parse_constant=constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, InvalidInput):
            raise
        raise InvalidInput("invalid_json") from None
    pending = [(root, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if isinstance(item, dict):
            for key, value in item.items():
                require(len(key) <= MAX_STRING, "input_string_limit")
                require(not any(0xD800 <= ord(c) <= 0xDFFF for c in key), "invalid_unicode_scalar")
                pending.append((value, depth + 1))
        elif isinstance(item, list):
            pending.extend((value, depth + 1) for value in item)
        elif type(item) is str:
            require(len(item) <= MAX_STRING, "input_string_limit")
            require(not any(0xD800 <= ord(c) <= 0xDFFF for c in item), "invalid_unicode_scalar")
    return root


def inconclusive(reason: str, total: int | None = None) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_data_quality",
        "evidence": "offline_declaration_unverified", "status": "inconclusive",
        "reason_code": reason, "batch_disposition": None,
        "counts": {"input": total, "accepted": 0, "rejected": 0, "not_evaluated": total},
        "rows": [], "database_connected": False, "import_performed": False,
    }


def validate_declaration(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, tuple[str, set[Any]]]]:
    require(isinstance(raw, dict), "invalid_root_shape")
    require("policy" in raw, "missing_policy")
    root = exact(raw, ROOT_KEYS, "invalid_root_shape")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1, "unsupported_schema_version")
    choice(root["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
    policy = exact(root["policy"], POLICY_KEYS, "incomplete_or_unsupported_policy")
    choice(policy["batch_mode"], {"partial", "reject_batch"}, "unsupported_batch_policy")
    choice(policy["duplicate_ids"], {"reject_all"}, "unsupported_duplicate_policy")
    choice(policy["unknown_fields"], {"reject"}, "unsupported_unknown_field_policy")
    id_field = name(policy["id_field"], "invalid_id_field")
    id_existing = policy["id_existing_set"]
    if id_existing is not None:
        name(id_existing, "invalid_existing_id_reference")

    references = root["reference_sets"]
    require(isinstance(references, list) and len(references) <= MAX_REFERENCE_SETS, "invalid_reference_sets")
    ref_map: dict[str, tuple[str, set[Any]]] = {}
    for value in references:
        ref = exact(value, SET_KEYS, "invalid_reference_set_shape")
        ref_name = name(ref["name"], "invalid_reference_set_name")
        require(ref_name not in ref_map, "duplicate_reference_set")
        kind = choice(ref["type"], {"string", "integer"}, "unsupported_reference_type")
        values = ref["values"]
        require(isinstance(values, list) and len(values) <= MAX_REFERENCES, "invalid_reference_values")
        require(all(identity_type(item, kind) for item in values), "invalid_reference_id")
        values_set = set(values)
        require(len(values_set) == len(values), "duplicate_reference_ids")
        ref_map[ref_name] = (kind, values_set)

    fields = root["fields"]
    require(isinstance(fields, list) and 1 <= len(fields) <= MAX_FIELDS, "invalid_declared_fields")
    by_name: dict[str, dict[str, Any]] = {}
    for item in fields:
        field = exact(item, FIELD_KEYS, "invalid_field_shape")
        field_name = name(field["name"], "invalid_field_name")
        require(field_name not in by_name, "duplicate_declared_field")
        require(type(field["required"]) is bool and type(field["nullable"]) is bool, "invalid_presence_policy")
        kind = choice(field["type"], {"string", "integer", "boolean"}, "unsupported_field_type")
        low = field["integer_min"]
        high = field["integer_max"]
        if kind == "integer":
            require(int64(low) and int64(high) and low <= high, "invalid_integer_bounds")
        else:
            require(low is None and high is None, "unexpected_integer_bounds")
        enum = field["enum"]
        if enum is not None:
            require(isinstance(enum, list) and 1 <= len(enum) <= 128, "invalid_enum")
            require(all(scalar_type(v, kind) and (kind != "integer" or low <= v <= high) for v in enum),
                    "invalid_enum_value")
            require(len(set(enum)) == len(enum), "duplicate_enum_values")
        reference = field["reference_set"]
        if reference is not None:
            ref_name = name(reference, "invalid_field_reference")
            require(ref_name in ref_map, "missing_reference_set")
            require(kind == ref_map[ref_name][0], "reference_type_mismatch")
        by_name[field_name] = field
    require(id_field in by_name, "missing_id_field")
    identity = by_name[id_field]
    require(identity["required"] and not identity["nullable"] and identity["type"] in {"integer", "string"}, "invalid_id_field_policy")
    if id_existing is not None:
        require(id_existing in ref_map, "missing_existing_id_set")
        require(ref_map[id_existing][0] == identity["type"], "existing_id_type_mismatch")
        # The same required non-null identifier cannot be required both in
        # and outside a single declared set. Refuse that contradictory policy,
        # rather than presenting all rejected rows as a useful validation.
        require(identity["reference_set"] != id_existing, "contradictory_id_membership_policy")
    require(isinstance(root["records"], list) and len(root["records"]) <= MAX_RECORDS, "invalid_records")
    return root, fields, ref_map


def evaluate(raw: Any) -> dict[str, Any]:
    records = raw.get("records") if isinstance(raw, dict) else None
    count = len(records) if isinstance(records, list) and len(records) <= MAX_RECORDS else None
    try:
        root, fields, refs = validate_declaration(raw)
    except InvalidInput as exc:
        return inconclusive(str(exc), count)

    policy = root["policy"]
    known = {field["name"] for field in fields}
    id_field = policy["id_field"]
    id_kind = next(field["type"] for field in fields if field["name"] == id_field)
    existing = set() if policy["id_existing_set"] is None else refs[policy["id_existing_set"]][1]
    # Reject all duplicate occurrences, including an otherwise invalid row.
    identities = collections.Counter(
        row[id_field] for row in root["records"]
        if isinstance(row, dict) and id_field in row and identity_type(row[id_field], id_kind)
    )
    results: list[dict[str, Any]] = []
    issue_counts: collections.Counter[str] = collections.Counter()

    def append(issues: list[dict[str, str]], code: str, field_ref: str | None = None) -> None:
        issue = {"code": code}
        if field_ref is not None:
            issue["field_ref"] = field_ref
        issues.append(issue)

    for position, record in enumerate(root["records"], 1):
        issues: list[dict[str, str]] = []
        if not isinstance(record, dict):
            append(issues, "invalid_record_shape")
        else:
            if set(record) - known:
                append(issues, "unknown_field")
            for field_position, field in enumerate(fields, 1):
                ref = f"field_{field_position:04d}"
                key = field["name"]
                if key not in record:
                    if field["required"]:
                        append(issues, "required_field_missing", ref)
                    continue
                value = record[key]
                if value is None:
                    if not field["nullable"]:
                        append(issues, "null_not_allowed", ref)
                    continue
                kind = field["type"]
                if not scalar_type(value, kind):
                    append(issues, "type_mismatch", ref)
                    continue
                if kind == "integer" and not field["integer_min"] <= value <= field["integer_max"]:
                    append(issues, "integer_out_of_bounds", ref)
                if field["enum"] is not None and value not in field["enum"]:
                    append(issues, "enum_mismatch", ref)
                reference = field["reference_set"]
                if reference is not None and value not in refs[reference][1]:
                    append(issues, "reference_missing", ref)
                if key == id_field:
                    if not identity_type(value, kind):
                        append(issues, "id_invalid", ref)
                    else:
                        if identities[value] > 1:
                            append(issues, "duplicate_id", ref)
                        if value in existing:
                            append(issues, "existing_id_conflict", ref)
        results.append({"row_ref": f"row_{position:04d}", "issues": issues})
    invalid_count = sum(bool(item["issues"]) for item in results)
    reject_everything = policy["batch_mode"] == "reject_batch" and invalid_count > 0
    for result in results:
        if reject_everything and not result["issues"]:
            append(result["issues"], "batch_rejected")
        result["disposition"] = "rejected" if result["issues"] else "accepted"
        issue_counts.update(issue["code"] for issue in result["issues"])
    rejected = sum(x["disposition"] == "rejected" for x in results)
    accepted = len(results) - rejected
    batch = ("empty" if not results else "rejected" if rejected == len(results)
             else "partial" if rejected else "accepted")
    return {
        "schema_version": 1, "format": "wakequeue.offline_data_quality",
        "evidence": "offline_declaration_unverified", "status": "evaluated",
        "batch_disposition": batch, "batch_mode": policy["batch_mode"],
        "counts": {"input": len(results), "accepted": accepted, "rejected": rejected,
                   "not_evaluated": 0, "invalid_before_batch_policy": invalid_count},
        "issue_counts": dict(sorted(issue_counts.items())), "rows": results,
        "database_connected": False, "import_performed": False,
    }


def guard_windows_path(value: str) -> None:
    path = PureWindowsPath(value)
    require(not path.drive or re.fullmatch(r"[A-Za-z]:", path.drive) is not None, "unsupported_input_path")
    require(not value.startswith(chr(92) * 2) and not value.startswith("//"), "unsupported_input_path")
    devices = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    devices |= {prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"}
    for part in path.parts:
        if part != path.anchor:
            base = part.split(".", 1)[0].rstrip(" .").upper()
            require(":" not in part and base not in devices, "unsupported_input_path")


def read_input(path: Path) -> Any:
    if os.name == "nt":
        guard_windows_path(str(path))
    before = path.lstat()
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    regular = lambda info: (stat.S_ISREG(info.st_mode) and info.st_size <= MAX_INPUT
                            and not (getattr(info, "st_file_attributes", 0) & reparse))
    require(regular(before), "invalid_input_file")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(regular(opened), "invalid_input_file")
        require((before.st_dev, before.st_ino) == (opened.st_dev, opened.st_ino), "input_file_changed")
        return load_json(stream.read(MAX_INPUT + 1))


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["--help"], ["-h"]):
        print("Usage: data_quality.py <local synthetic JSON projection>")
        return 0
    if len(args) != 1 or args[0].startswith("-"):
        result = inconclusive("invalid_cli_arguments")
    else:
        try:
            result = evaluate(read_input(Path(args[0])))
        except InvalidInput as exc:
            result = inconclusive(str(exc))
        except OSError:
            result = inconclusive("input_unavailable")
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    if len(encoded) > MAX_OUTPUT:
        result = inconclusive("output_byte_limit", result["counts"]["input"])
        encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    print(encoded)
    # Exit zero only means a declaration was evaluated, even if every row was rejected.
    return 0 if result["status"] == "evaluated" else 2


if __name__ == "__main__":
    raise SystemExit(main())
