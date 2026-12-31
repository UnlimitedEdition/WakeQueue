#!/usr/bin/env python3
"""Evaluate declared data-purpose and lifecycle documentation references offline."""
from __future__ import annotations

import json
import re
import sys
from typing import Any


MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_VALUES = 100_000
MAX_DEPTH = 24
MAX_FIELDS = 512
MAX_PURPOSES = 1024
MAX_CONTROLS = 1536
MAX_SLOT_REFS = 32
MAX_REFERENCES = 8192
ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
COVERAGE = {"complete", "partial", "unknown"}
CATEGORIES = ("declared_personal", "declared_non_personal", "unknown")
SLOTS = ("purpose", "retention", "export", "erasure")
CONTROL_KINDS = {"retention", "export", "erasure", "unknown"}
EXPECTATIONS = {"required", "optional", "not_applicable", "unknown"}
FIELD_STATES = ("declared_complete", "gap", "unknown")
SLOT_STATES = ("mapped", "gap", "unknown", "not_applicable", "optional_empty")
REF_STATES = ("resolved", "absent", "wrong_kind", "unknown")
ROOT_FIELDS = {"schema_version", "source", "scope_id", "inventory", "purposes", "controls"}
COLLECTION_FIELDS = {"scope_id", "coverage", "entries"}
FIELD_FIELDS = {"id", "category", "slots"}
SLOT_FIELDS = {"expectation", "coverage", "references"}
CONTROL_FIELDS = {"id", "kind"}


class InputIssue(ValueError):
    """Invalid or unsupported declaration, not a compliance judgment."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, keys: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, code)
    return value


def choose(value: Any, choices: set[str] | tuple[str, ...], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def identity(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None, "invalid_opaque_identifier")
    return value


def array(value: Any, limit: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= limit, code)
    return value


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        record: dict[str, Any] = {}
        for key, value in items:
            require(key not in record, "duplicate_json_key")
            record[key] = value
        return record

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 3, "integer_token_limit")
        return int(raw)

    def unsupported_number(_raw: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                          parse_int=integer, parse_float=unsupported_number,
                          parse_constant=unsupported_number)
    except (UnicodeError, ValueError, RecursionError) as exc:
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


def collection(raw: Any, scope: str, limit: int, limit_code: str) -> tuple[str, list[Any]]:
    item = exact(raw, COLLECTION_FIELDS, "invalid_collection_shape")
    require(identity(item["scope_id"]) == scope, "scope_identity_mismatch")
    coverage = choose(item["coverage"], COVERAGE, "invalid_collection_coverage")
    entries = array(item["entries"], limit, limit_code)
    require(coverage != "unknown" or not entries, "unknown_collection_has_items")
    return coverage, entries


def parse_purposes(raw: Any, scope: str) -> tuple[str, set[str]]:
    coverage, entries = collection(raw, scope, MAX_PURPOSES, "purpose_count_limit")
    ids = {identity(entry) for entry in entries}
    require(len(ids) == len(entries), "duplicate_purpose_id")
    return coverage, ids


def parse_controls(raw: Any, scope: str) -> tuple[str, dict[str, str]]:
    coverage, entries = collection(raw, scope, MAX_CONTROLS, "control_count_limit")
    controls = {}
    for entry in entries:
        item = exact(entry, CONTROL_FIELDS, "invalid_control_shape")
        control_id = identity(item["id"])
        require(control_id not in controls, "duplicate_control_id")
        controls[control_id] = choose(item["kind"], CONTROL_KINDS, "unsupported_control_kind")
    return coverage, controls


def parse_slot(raw: Any) -> dict[str, Any]:
    item = exact(raw, SLOT_FIELDS, "invalid_slot_shape")
    expectation = choose(item["expectation"], EXPECTATIONS, "invalid_expectation")
    coverage = choose(item["coverage"], COVERAGE, "invalid_slot_coverage")
    raw_refs = array(item["references"], MAX_SLOT_REFS, "slot_reference_count_limit")
    refs = {identity(reference) for reference in raw_refs}
    require(len(refs) == len(raw_refs), "duplicate_slot_reference")
    require(coverage != "unknown" or not refs, "unknown_slot_has_references")
    require(expectation != "not_applicable" or (coverage == "complete" and not refs),
            "inconsistent_not_applicable_slot")
    return {"expectation": expectation, "coverage": coverage, "references": refs}


def parse_inventory(raw: Any, scope: str) -> tuple[str, dict[str, Any]]:
    coverage, entries = collection(raw, scope, MAX_FIELDS, "field_count_limit")
    inventory = {}
    references = 0
    for entry in entries:
        field = exact(entry, FIELD_FIELDS, "invalid_field_shape")
        field_id = identity(field["id"])
        require(field_id not in inventory, "duplicate_field_id")
        category = choose(field["category"], CATEGORIES, "invalid_declared_category")
        slots = exact(field["slots"], set(SLOTS), "invalid_field_slots")
        parsed = {name: parse_slot(slots[name]) for name in SLOTS}
        references += sum(len(item["references"]) for item in parsed.values())
        require(references <= MAX_REFERENCES, "total_reference_limit")
        inventory[field_id] = {"category": category, "slots": parsed}
    return coverage, inventory


def ordinal_refs(ids: Any, prefix: str) -> dict[str, str]:
    return {key: f"{prefix}_{i:04d}" for i, key in enumerate(sorted(ids), 1)}


def reference_state(kind: str, reference: str, registry: dict[str, str], coverage: str) -> str:
    if reference in registry:
        if registry[reference] == "unknown":
            return "unknown"
        return "resolved" if registry[reference] == kind else "wrong_kind"
    return "absent" if coverage == "complete" else "unknown"


def evaluate_slot(kind: str, slot: dict[str, Any], registry: dict[str, str],
                  registry_coverage: str, registry_ordinals: dict[str, str]) -> dict[str, Any]:
    outcomes = []
    counts = dict.fromkeys(REF_STATES, 0)
    for ordinal, ref in enumerate(sorted(slot["references"]), 1):
        state = reference_state(kind, ref, registry, registry_coverage)
        counts[state] += 1
        outcomes.append({
            "reference_ref": f"reference_{ordinal:04d}", "state": state,
            "registry_ref": registry_ordinals.get(ref),
        })
    gaps = []
    unknowns = []
    expectation, coverage = slot["expectation"], slot["coverage"]
    if expectation == "required" and coverage == "complete" and not outcomes:
        gaps.append("required_slot_has_no_references")
    if counts["absent"]:
        gaps.append("reference_absent_complete_registry")
    if counts["wrong_kind"]:
        gaps.append("reference_kind_mismatch")
    if expectation == "unknown":
        unknowns.append("expectation_unknown")
    if coverage != "complete":
        unknowns.append("slot_listing_incomplete")
    if any(row["state"] == "unknown" and row["registry_ref"] is None for row in outcomes):
        unknowns.append("reference_registry_incomplete")
    if any(row["state"] == "unknown" and row["registry_ref"] is not None for row in outcomes):
        unknowns.append("reference_kind_unknown")
    if gaps:
        state = "gap"
    elif unknowns:
        state = "unknown"
    elif expectation == "not_applicable":
        state = "not_applicable"
    elif expectation == "optional" and not outcomes:
        state = "optional_empty"
    else:
        state = "mapped"
    return {
        "expectation": expectation, "coverage": coverage, "state": state,
        "gap_codes": gaps, "uncertainty_codes": unknowns, "reference_counts": counts,
        "references": outcomes,
    }


def envelope(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_data_purpose",
        "evidence": "offline_manifest_unverified", "status": status, "reason_code": reason,
        "database_connected": False, "actual_data_discovered": False,
        "actual_data_classification_verified": False, "handlers_executed": False,
        "legal_compliance_verified": False, "whole_scope_verdict": "not_established",
    }


def inconclusive(reason: str) -> dict[str, Any]:
    return {**envelope("inconclusive", reason), "counts": None, "fields": []}


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        manifest = exact(raw, ROOT_FIELDS, "invalid_manifest_shape")
        require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1,
                "unsupported_version")
        choose(manifest["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
        scope = identity(manifest["scope_id"])
        inventory_coverage, inventory = parse_inventory(manifest["inventory"], scope)
        purpose_coverage, purposes = parse_purposes(manifest["purposes"], scope)
        control_coverage, controls = parse_controls(manifest["controls"], scope)
    except InputIssue as exc:
        return inconclusive(str(exc))
    purpose_registry = {key: "purpose" for key in purposes}
    purpose_refs = ordinal_refs(purposes, "purpose")
    control_refs = ordinal_refs(controls, "control")
    counts = {
        "categories": dict.fromkeys(CATEGORIES, 0), "fields": dict.fromkeys(FIELD_STATES, 0),
        "slots": {name: dict.fromkeys(SLOT_STATES, 0) for name in SLOTS},
        "references": {name: dict.fromkeys(REF_STATES, 0) for name in SLOTS},
        "fields_with_uncertainty": 0, "slots_with_uncertainty": 0,
    }
    rows = []
    for ordinal, field_id in enumerate(sorted(inventory), 1):
        field = inventory[field_id]
        category = field["category"]
        counts["categories"][category] += 1
        evaluated_slots = {}
        for name in SLOTS:
            registry, coverage, refs = ((purpose_registry, purpose_coverage, purpose_refs) if name == "purpose"
                                        else (controls, control_coverage, control_refs))
            result = evaluate_slot(name, field["slots"][name], registry, coverage, refs)
            evaluated_slots[name] = result
            counts["slots"][name][result["state"]] += 1
            counts["slots_with_uncertainty"] += bool(result["uncertainty_codes"])
            for ref_state, total in result["reference_counts"].items():
                counts["references"][name][ref_state] += total
        uncertain = category == "unknown" or any(slot["uncertainty_codes"] for slot in evaluated_slots.values())
        counts["fields_with_uncertainty"] += bool(uncertain)
        gap = any(slot["state"] == "gap" for slot in evaluated_slots.values())
        state = "gap" if gap else "unknown" if uncertain else "declared_complete"
        counts["fields"][state] += 1
        rows.append({
            "field_ref": f"field_{ordinal:04d}", "declared_category": category,
            "state": state, "has_uncertainty": uncertain, "slots": evaluated_slots,
        })
    incomplete = (
        not rows or inventory_coverage != "complete" or purpose_coverage != "complete"
        or control_coverage != "complete" or counts["fields_with_uncertainty"] > 0
    )
    return {
        **envelope("evaluated", "no_fields_declared" if not rows else None),
        "listing_coverage": {
            "inventory": inventory_coverage, "purposes": purpose_coverage, "controls": control_coverage,
        },
        "evaluation_coverage": "partial" if incomplete else "complete_declared_references",
        "counts": counts, "fields": rows,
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
    encoded = json.dumps(report, ensure_ascii=True, sort_keys=True).encode("ascii") + b"\n"
    if len(encoded) > MAX_OUTPUT:
        encoded = json.dumps(inconclusive("output_byte_limit"), sort_keys=True).encode("ascii") + b"\n"
        status = 2
    try:
        sys.stdout.buffer.write(encoded)
    except OSError:
        return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
