"""Directional inclusion of fictional, declared public API contracts.

This is not an OpenAPI parser, endpoint caller, or client behavior verifier.
Only bounded UTF-8 JSON from standard input is consumed by the CLI.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import re
import sys
from typing import Any

MAX_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_ROWS = 4096
MAX_ENDPOINTS = 128
MAX_STATUSES = 64
MAX_FIELDS = 128
MAX_CHOICES = 64
MAX_EXACT_INTEGER = (1 << 53) - 1
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
COVERAGE = ("complete", "partial", "unknown")
SUBSET = "declared_subset"
DIFFERENCE = "declared_incompatibility"
UNKNOWN = "indeterminate"
ADDED = "declared_new_endpoint"


class InputIssue(ValueError):
    """All messages are fixed caller-independent reason codes."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, keys: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, code)
    return value


def sequence(value: Any, limit: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= limit, code)
    return value


def choose(value: Any, options: tuple[str, ...], code: str) -> str:
    require(type(value) is str and value in options, code)
    return value


def token(value: Any, code: str) -> str:
    require(type(value) is str and TOKEN.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), code)
    return value


def optional_bool(value: Any, code: str) -> bool | None:
    require(value is None or type(value) is bool, code)
    return value


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_BYTES, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out = {}
        for key, value in items:
            require(key not in out, "duplicate_json_member")
            out[key] = value
        return out

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 16, "integer_literal_limit")
        value = int(raw)
        require(-MAX_EXACT_INTEGER <= value <= MAX_EXACT_INTEGER, "integer_value_limit")
        return value

    def noninteger(_raw: str) -> Any:
        raise InputIssue("noninteger_numeric_literal")

    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                            parse_int=integer, parse_float=noninteger,
                            parse_constant=noninteger)
    except InputIssue:
        raise
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise InputIssue("malformed_json") from None
    pending = [(result, 1)]
    size = 0
    while pending:
        value, depth = pending.pop()
        size += 1
        require(depth <= MAX_DEPTH and size <= MAX_VALUES, "input_structure_limit")
        if type(value) is dict:
            pending.extend((v, depth + 1) for v in value.values())
        elif type(value) is list:
            pending.extend((v, depth + 1) for v in value)
    return result


@dataclass(frozen=True)
class Domain:
    kind: str
    nullable: bool
    values: frozenset[Any] | None  # None means the complete declared primitive domain.


@dataclass(frozen=True)
class Field:
    required: bool | None
    domain: Domain | None  # None means unknown metadata.


@dataclass(frozen=True)
class Shape:
    coverage: str
    fields: dict[str, Field]


@dataclass(frozen=True)
class Endpoint:
    request: Shape | None
    response_coverage: str
    responses: dict[int, Shape | None]


@dataclass(frozen=True)
class Catalog:
    scope: str | None
    coverage: str
    endpoints: dict[str, Endpoint]


@dataclass
class ParseBudget:
    rows: int = 0

    def consume(self, count: int) -> None:
        self.rows += count
        require(self.rows <= MAX_ROWS, "catalog_item_limit")


def typed_literal(value: Any, kind: str) -> Any:
    if kind == "boolean":
        require(type(value) is bool, "invalid_boolean_literal")
    elif kind == "integer":
        require(type(value) is int and -MAX_EXACT_INTEGER <= value <= MAX_EXACT_INTEGER,
                "invalid_integer_literal")
    else:
        token(value, "invalid_string_literal")
    return value


def parse_domain(value: Any) -> Domain | None:
    if value is None:
        return None
    raw = exact(value, {"kind", "nullable", "values"}, "invalid_domain_shape")
    kind = choose(raw["kind"], ("boolean", "integer", "string"), "unsupported_domain_kind")
    nullable = raw["nullable"]
    require(type(nullable) is bool, "invalid_nullability")
    if raw["values"] is None:
        values = None
    else:
        items = sequence(raw["values"], MAX_CHOICES, "domain_choice_limit")
        require(bool(items), "empty_domain_choice")
        parsed = [typed_literal(entry, kind) for entry in items]
        values = frozenset(parsed)
        require(len(values) == len(parsed), "duplicate_domain_literal")
    return Domain(kind, nullable, values)


def parse_shape(value: Any, budget: ParseBudget) -> Shape | None:
    if value is None:
        return None
    raw = exact(value, {"field_coverage", "fields"}, "invalid_shape")
    coverage = choose(raw["field_coverage"], COVERAGE, "invalid_field_coverage")
    items = sequence(raw["fields"], MAX_FIELDS, "field_count_limit")
    require(coverage != "unknown" or not items, "unknown_field_coverage_has_items")
    budget.consume(len(items))
    result = {}
    for entry in items:
        field = exact(entry, {"id", "required", "domain"}, "invalid_field_shape")
        key = token(field["id"], "invalid_field_id")
        require(key not in result, "duplicate_field_id")
        result[key] = Field(optional_bool(field["required"], "invalid_required_flag"),
                            parse_domain(field["domain"]))
    return Shape(coverage, result)


def parse_catalog(value: Any, budget: ParseBudget) -> Catalog:
    raw = exact(value, {"scope_id", "endpoint_coverage", "endpoints"}, "invalid_catalog")
    scope = None if raw["scope_id"] is None else token(raw["scope_id"], "invalid_scope_id")
    coverage = choose(raw["endpoint_coverage"], COVERAGE, "invalid_endpoint_coverage")
    items = sequence(raw["endpoints"], MAX_ENDPOINTS, "endpoint_count_limit")
    require(coverage != "unknown" or not items, "unknown_endpoint_coverage_has_items")
    budget.consume(len(items))
    result = {}
    for entry in items:
        endpoint = exact(entry, {"id", "request", "response_status_coverage", "responses"},
                         "invalid_endpoint")
        key = token(endpoint["id"], "invalid_endpoint_id")
        require(key not in result, "duplicate_endpoint_id")
        response_coverage = choose(endpoint["response_status_coverage"], COVERAGE,
                                   "invalid_status_coverage")
        declared = sequence(endpoint["responses"], MAX_STATUSES, "status_count_limit")
        require(response_coverage != "unknown" or not declared,
                "unknown_status_coverage_has_items")
        require(response_coverage != "complete" or bool(declared),
                "empty_complete_status_listing")
        budget.consume(len(declared))
        responses = {}
        for observation in declared:
            response = exact(observation, {"status", "shape"}, "invalid_response")
            status = response["status"]
            require(type(status) is int and 100 <= status <= 599, "invalid_response_status")
            require(status not in responses, "duplicate_response_status")
            responses[status] = parse_shape(response["shape"], budget)
        result[key] = Endpoint(parse_shape(endpoint["request"], budget), response_coverage,
                               responses)
    return Catalog(scope, coverage, result)


def parse_manifest(raw: Any) -> tuple[Catalog, Catalog]:
    root = exact(raw, {"schema_version", "source", "baseline", "candidate"}, "invalid_manifest")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1,
            "unsupported_schema_version")
    require(type(root["source"]) is str and root["source"] == "synthetic",
            "unsupported_source")
    budget = ParseBudget()
    return parse_catalog(root["baseline"], budget), parse_catalog(root["candidate"], budget)


def combined(states: list[str], incomplete: bool = False) -> str:
    if DIFFERENCE in states:
        return DIFFERENCE
    if incomplete or UNKNOWN in states:
        return UNKNOWN
    return SUBSET


def domain_comparison(source: Domain | None, target: Domain | None) -> tuple[str, list[str]]:
    if source is None or target is None:
        return UNKNOWN, ["value_domain_unknown"]
    reasons = []
    if source.nullable and not target.nullable:
        reasons.append("target_denies_source_null")
    if source.kind != target.kind:
        reasons.append("primitive_kind_not_included")
        return DIFFERENCE, reasons
    if target.values is not None:
        # Boolean is the only complete primitive domain small enough to be
        # represented by all its members under MAX_CHOICES.
        if source.values is None:
            if source.kind != "boolean" or len(target.values) != 2:
                reasons.append("literal_domain_not_included")
        elif not source.values.issubset(target.values):
            reasons.append("literal_domain_not_included")
    return (DIFFERENCE, reasons) if reasons else (SUBSET, ["value_domain_included"])


def field_comparison(source: Field | None, target: Field | None, source_coverage: str,
                     target_coverage: str) -> dict[str, Any]:
    if source is None:
        if source_coverage != "complete":
            state, reasons = UNKNOWN, ["source_field_listing_incomplete"]
        elif target.required is None:  # target exists by union construction
            state, reasons = UNKNOWN, ["target_requirement_unknown"]
        elif target.required:
            state, reasons = DIFFERENCE, ["required_target_field_not_guaranteed"]
        else:
            state, reasons = SUBSET, ["target_optional_field_not_required"]
    elif target is None:
        if target_coverage == "complete":
            state, reasons = DIFFERENCE, ["source_field_not_accepted"]
        else:
            state, reasons = UNKNOWN, ["target_field_listing_incomplete"]
    else:
        if target.required is True and source.required is False:
            required_state, required_reason = DIFFERENCE, "required_target_field_not_guaranteed"
        elif source.required is None or target.required is None:
            required_state, required_reason = UNKNOWN, "field_requirement_unknown"
        else:
            required_state, required_reason = SUBSET, "requiredness_included"
        value_state, value_reasons = domain_comparison(source.domain, target.domain)
        state = combined([required_state, value_state])
        reasons = [required_reason, *value_reasons]
    return {"outcome": state, "reason_codes": reasons}


def union_order(first: dict[Any, Any], second: dict[Any, Any]) -> list[Any]:
    """Preserve source declaration order, followed by unmatched target entries."""
    return [*first, *(key for key in second if key not in first)]


def shape_comparison(source: Shape | None, target: Shape | None) -> dict[str, Any]:
    if source is None or target is None:
        return {"outcome": UNKNOWN, "reason_codes": ["shape_unknown"], "fields": []}
    rows = []
    incomplete = source.coverage != "complete" or target.coverage != "complete"
    for ordinal, key in enumerate(union_order(source.fields, target.fields), 1):
        row = field_comparison(source.fields.get(key), target.fields.get(key),
                               source.coverage, target.coverage)
        rows.append({"field_ordinal": ordinal, **row})
    return {"outcome": combined([row["outcome"] for row in rows], incomplete),
            "reason_codes": ["field_listing_incomplete"] if incomplete else [],
            "fields": rows}


def response_comparison(candidate: Endpoint, baseline: Endpoint) -> dict[str, Any]:
    # Source = candidate; every response that candidate may emit must be
    # accepted by the closed historical consumer contract.
    rows = []
    incomplete = candidate.response_coverage != "complete" or baseline.response_coverage != "complete"
    for ordinal, code in enumerate(union_order(candidate.responses, baseline.responses), 1):
        if code not in candidate.responses:
            if candidate.response_coverage == "complete":
                state, reason = SUBSET, "baseline_status_not_emitted"
            else:
                state, reason = UNKNOWN, "candidate_status_listing_incomplete"
            row = {"outcome": state, "reason_codes": [reason], "fields": []}
        elif code not in baseline.responses:
            if baseline.response_coverage == "complete":
                state, reason = DIFFERENCE, "candidate_status_not_accepted"
            else:
                state, reason = UNKNOWN, "baseline_status_listing_incomplete"
            row = {"outcome": state, "reason_codes": [reason], "fields": []}
        else:
            row = shape_comparison(candidate.responses[code], baseline.responses[code])
        rows.append({"status_ordinal": ordinal, **row})
    return {"outcome": combined([row["outcome"] for row in rows], incomplete),
            "reason_codes": ["status_listing_incomplete"] if incomplete else [],
            "statuses": rows}


def empty_report(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "wakequeue.api_compatibility_reference",
        "source": "synthetic",
        "input_status": status,
        "reason_code": reason,
        "evaluation": UNKNOWN,
        "baseline_endpoint_count": None,
        "candidate_endpoint_count": None,
        "endpoint_counts": dict.fromkeys((SUBSET, DIFFERENCE, UNKNOWN, ADDED), 0),
        "catalog_scope_complete": False,
        "endpoints": [],
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "actual_endpoint_called": False,
        "actual_client_compatibility": "not_established",
        "full_api_behavior": "not_established",
    }


def compare(baseline: Catalog, candidate: Catalog) -> dict[str, Any]:
    if baseline.scope is None or candidate.scope is None:
        return empty_report("evaluated", "scope_identity_unknown")
    if baseline.scope != candidate.scope:
        return empty_report("evaluated", "scope_identity_mismatch")
    incomplete = (baseline.coverage != "complete" or candidate.coverage != "complete"
                  or not baseline.endpoints)
    reason = ("baseline_endpoint_listing_empty" if not baseline.endpoints else
              "endpoint_listing_incomplete" if incomplete else None)
    report = empty_report("evaluated", reason)
    report.update(baseline_endpoint_count=len(baseline.endpoints),
                  candidate_endpoint_count=len(candidate.endpoints),
                  catalog_scope_complete=(baseline.coverage == candidate.coverage == "complete"))
    counts: Counter[str] = Counter()
    for ordinal, key in enumerate(union_order(baseline.endpoints, candidate.endpoints), 1):
        request = response = None
        old = baseline.endpoints.get(key)
        new = candidate.endpoints.get(key)
        if old is None:
            if baseline.coverage == "complete":
                state, code = ADDED, "candidate_endpoint_not_in_complete_baseline"
            else:
                state, code = UNKNOWN, "baseline_endpoint_listing_incomplete"
        elif new is None:
            if candidate.coverage == "complete":
                state, code = DIFFERENCE, "baseline_endpoint_missing_from_complete_candidate"
            else:
                state, code = UNKNOWN, "candidate_endpoint_listing_incomplete"
        else:
            request = shape_comparison(old.request, new.request)
            response = response_comparison(new, old)
            state, code = combined([request["outcome"], response["outcome"]]), None
        counts[state] += 1
        report["endpoints"].append({"endpoint_ordinal": ordinal, "outcome": state,
                                    "reason_code": code, "request": request,
                                    "response": response})
    report["endpoint_counts"].update(counts)
    report["evaluation"] = combined(list(counts), incomplete)
    return report


def evaluate_bytes(data: bytes) -> dict[str, Any]:
    try:
        return compare(*parse_manifest(decode(data)))
    except InputIssue as exc:
        return empty_report("invalid", str(exc))


def main(argv: list[str]) -> int:
    if argv:
        report = empty_report("invalid", "unsupported_arguments")
    else:
        try:
            report = evaluate_bytes(sys.stdin.buffer.read(MAX_BYTES + 1))
        except OSError:
            report = empty_report("invalid", "input_read_error")
    encoded = json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    if len(encoded) > MAX_OUTPUT_BYTES:
        report = empty_report("invalid", "output_byte_limit")
        encoded = json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    try:
        sys.stdout.buffer.write(encoded)
    except OSError:
        return 1
    return 1 if report["input_status"] == "invalid" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
