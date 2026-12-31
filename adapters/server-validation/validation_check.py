"""Synthetic request-validation reference and declared response comparison."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import re
import sys
from typing import Any

SCHEMA_VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024
MAX_DEPTH = 16
MAX_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
MAX_ABS_INTEGER = 10**15
MAX_FIELDS = 64
MAX_RECORD_FIELDS = 128
MAX_ERRORS = 128
MAX_CASES = 256
MAX_STRING = 256
MAX_ENUM = 64
ACCEPTED_STATUSES = (200, 201, 204)
REJECTED_STATUSES = (400, 422)
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
ERROR_CODES = (
    "missing_required", "null_not_allowed", "wrong_type", "below_min",
    "above_max", "too_short", "too_long", "not_allowed", "unknown_field",
)
CAPTURES = ("recorded", "blocked", "not_run")
COVERAGES = ("complete", "partial", "unknown")
CAPTURE_RESULTS = (*CAPTURES, "missing", "mismatched_plan")
VERDICTS = ("matched", "mismatch", "unknown", "not_evaluated")


class InputIssue(ValueError):
    """Fixed declaration error, never raw input or a server failure."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def exact(value: Any, fields: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, reason)
    return value


def choose(value: Any, choices: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in choices, reason)
    return value


def integer(value: Any, low: int, high: int, reason: str) -> int:
    require(type(value) is int and low <= value <= high, reason)
    return value


def identifier(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_identifier")
    return value


def digest(value: Any) -> str:
    require(type(value) is str and HEX.fullmatch(value) is not None, "invalid_plan_digest")
    return value


def text(value: Any) -> str:
    # JSON can encode lone surrogates through escapes even in a valid UTF-8
    # outer byte stream. They are not Unicode scalar values.
    require(type(value) is str and len(value) <= MAX_STRING
            and all(not 0xD800 <= ord(ch) <= 0xDFFF for ch in value),
            "unsupported_string_domain")
    return value


def scalar(value: Any) -> Any:
    if value is None or type(value) is bool:
        return value
    if type(value) is int:
        return integer(value, -MAX_ABS_INTEGER, MAX_ABS_INTEGER, "integer_out_of_domain")
    if type(value) is str:
        return text(value)
    raise InputIssue("unsupported_record_value")


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    digits = token[1:] if token.startswith("-") else token
    require(len(digits) <= MAX_INTEGER_DIGITS, "integer_literal_limit")
    return int(token)


def reject_number(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def decode(data: bytes) -> Any:
    require(isinstance(data, bytes) and len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        value = json.loads(data.decode("utf-8"),
                           object_pairs_hook=unique_members,
                           parse_int=bounded_integer,
                           parse_float=reject_number,
                           parse_constant=reject_number)
    except (UnicodeError, ValueError, OverflowError, RecursionError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
    pending = [(value, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(item) is dict:
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)
    return value


def sequence(value: Any, minimum: int, maximum: int, reason: str) -> list[Any]:
    require(type(value) is list and minimum <= len(value) <= maximum, reason)
    return value


def validate_rule(raw: Any) -> dict[str, Any]:
    require(type(raw) is dict and "type" in raw, "invalid_rule_fields")
    kind = choose(raw["type"], ("string", "integer", "boolean"), "unsupported_field_type")
    if kind == "boolean":
        return exact(raw, {"type"}, "invalid_rule_fields")
    if kind == "integer":
        rule = exact(raw, {"type", "minimum", "maximum"}, "invalid_rule_fields")
        lo = integer(rule["minimum"], -MAX_ABS_INTEGER, MAX_ABS_INTEGER, "invalid_integer_bound")
        hi = integer(rule["maximum"], -MAX_ABS_INTEGER, MAX_ABS_INTEGER, "invalid_integer_bound")
        require(lo <= hi, "contradictory_integer_bounds")
        return rule
    rule = exact(raw, {"type", "min_length", "max_length", "allowed_values"}, "invalid_rule_fields")
    lo = integer(rule["min_length"], 0, MAX_STRING, "invalid_length_bound")
    hi = integer(rule["max_length"], 0, MAX_STRING, "invalid_length_bound")
    require(lo <= hi, "contradictory_length_bounds")
    allowed = rule["allowed_values"]
    if allowed is not None:
        values = sequence(allowed, 1, MAX_ENUM, "enum_count_limit")
        for value in values:
            text(value)
            require(lo <= len(value) <= hi, "enum_outside_length_bounds")
        require(len(set(values)) == len(values), "duplicate_enum_value")
    return rule


def parse_errors(raw: Any, *, primary: bool) -> set[tuple[str, str]]:
    rows = sequence(raw, 0, MAX_ERRORS, "error_count_limit")
    pairs = set()
    fields = set()
    for value in rows:
        row = exact(value, {"field_id", "code"}, "invalid_error_fields")
        field = identifier(row["field_id"])
        code = choose(row["code"], ERROR_CODES, "unsupported_error_code")
        pair = (field, code)
        require(pair not in pairs, "duplicate_error_pair")
        require(not primary or field not in fields, "multiple_expected_primary_errors")
        pairs.add(pair)
        fields.add(field)
    return pairs


def validate_plan(raw: Any) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    plan = exact(raw, {"source", "unknown_fields", "accepted_status", "rejected_status",
                       "fields", "cases"}, "invalid_plan_fields")
    require(plan["source"] == "synthetic", "unsupported_source")
    choose(plan["unknown_fields"], ("reject", "ignore"), "unsupported_unknown_field_policy")
    accepted = plan["accepted_status"]
    rejected = plan["rejected_status"]
    require(type(accepted) is int and accepted in ACCEPTED_STATUSES, "unsupported_accepted_status")
    require(type(rejected) is int and rejected in REJECTED_STATUSES, "unsupported_rejected_status")
    fields = {}
    for raw_field in sequence(plan["fields"], 1, MAX_FIELDS, "field_count_limit"):
        field = exact(raw_field, {"id", "required", "nullable", "rule"}, "invalid_field_fields")
        fid = identifier(field["id"])
        require(fid not in fields, "duplicate_field_id")
        require(type(field["required"]) is bool and type(field["nullable"]) is bool,
                "invalid_field_flags")
        validate_rule(field["rule"])
        fields[fid] = field
    for ordinal, raw_case in enumerate(sequence(plan["cases"], 1, MAX_CASES, "case_count_limit"), 1):
        case = exact(raw_case, {"ordinal", "input", "expected"}, "invalid_case_fields")
        integer(case["ordinal"], ordinal, ordinal, "invalid_case_ordinal")
        record = case["input"]
        require(type(record) is dict and len(record) <= MAX_RECORD_FIELDS, "record_field_limit")
        for name, value in record.items():
            identifier(name)
            scalar(value)
        # A valid case must be expressible in the same bounded expected
        # error format even if every declared rule and extra key fails.
        possible_errors = len(fields)
        if plan["unknown_fields"] == "reject":
            possible_errors += sum(name not in fields for name in record)
        require(possible_errors <= MAX_ERRORS, "potential_error_count_limit")
        expected = exact(case["expected"], {"status", "errors"}, "invalid_expected_fields")
        status = expected["status"]
        require(type(status) is int and status in (accepted, rejected), "unsupported_expected_status")
        errors = parse_errors(expected["errors"], primary=True)
        require((status == accepted) == (not errors), "incoherent_expected_status_errors")
    return plan, fields


def plan_digest(plan: Any) -> str:
    """Canonical full plan declaration binding; not origin verification."""
    validate_plan(plan)
    return hashlib.sha256(encode({"schema_version": SCHEMA_VERSION, "plan": plan})).hexdigest()


def validate_observation(raw: Any, case_count: int) -> dict[str, Any]:
    ob = exact(raw, {"ordinal", "plan_sha256", "capture", "status", "errors"},
               "invalid_observation_fields")
    integer(ob["ordinal"], 1, case_count, "observation_ordinal_out_of_domain")
    digest(ob["plan_sha256"])
    capture = choose(ob["capture"], CAPTURES, "unsupported_capture")
    if capture != "recorded":
        require(ob["status"] is None and ob["errors"] is None,
                "uncaptured_observation_has_response")
        return ob
    if ob["status"] is not None:
        integer(ob["status"], 100, 599, "unsupported_observed_status")
    group = exact(ob["errors"], {"coverage", "items"}, "invalid_observed_error_fields")
    coverage = choose(group["coverage"], COVERAGES, "unsupported_error_coverage")
    items = parse_errors(group["items"], primary=False)
    require(coverage != "unknown" or not items, "unknown_error_coverage_has_items")
    return ob


def parse(data: bytes) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[int, dict[str, Any]], str]:
    raw = exact(decode(data), {"schema_version", "plan", "plan_sha256", "observations"},
                "invalid_manifest_fields")
    require(type(raw["schema_version"]) is int and raw["schema_version"] == SCHEMA_VERSION,
            "unsupported_schema_version")
    plan, fields = validate_plan(raw["plan"])
    declared_digest = digest(raw["plan_sha256"])
    require(declared_digest == plan_digest(plan), "plan_digest_mismatch")
    observations = {}
    for item in sequence(raw["observations"], 0, MAX_CASES, "observation_count_limit"):
        ob = validate_observation(item, len(plan["cases"]))
        ordinal = ob["ordinal"]
        require(ordinal not in observations, "duplicate_observation_ordinal")
        observations[ordinal] = ob
    return plan, fields, observations, declared_digest


def primary_error(field: dict[str, Any], present: bool, value: Any) -> str | None:
    """Deterministic narrow field rules; no normalization or coercion."""
    if not present:
        return "missing_required" if field["required"] else None
    if value is None:
        return None if field["nullable"] else "null_not_allowed"
    rule = field["rule"]
    kind = rule["type"]
    if kind == "boolean":
        return None if type(value) is bool else "wrong_type"
    if kind == "integer":
        if type(value) is not int:
            return "wrong_type"
        if value < rule["minimum"]:
            return "below_min"
        if value > rule["maximum"]:
            return "above_max"
        return None
    if type(value) is not str:
        return "wrong_type"
    length = len(value)
    if length < rule["min_length"]:
        return "too_short"
    if length > rule["max_length"]:
        return "too_long"
    allowed = rule["allowed_values"]
    if allowed is not None and value not in allowed:
        return "not_allowed"
    return None


def reference(plan: dict[str, Any], fields: dict[str, dict[str, Any]],
              record: dict[str, Any]) -> tuple[int, set[tuple[str, str]]]:
    errors = set()
    for fid, field in fields.items():
        code = primary_error(field, fid in record, record.get(fid))
        if code:
            errors.add((fid, code))
    if plan["unknown_fields"] == "reject":
        errors.update((fid, "unknown_field") for fid in record if fid not in fields)
    return (plan["rejected_status"] if errors else plan["accepted_status"]), errors


def invalid_report(reason: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "synthetic_server_validation_reference",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "evaluation": "invalid_input",
        "declared_verdict": "indeterminate",
        "reason_code": reason,
    }


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        plan, fields, observations, declared_digest = parse(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    rows = []
    reference_counts: Counter[str] = Counter()
    capture_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    error_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    incomplete = False
    for case in plan["cases"]:
        ordinal = case["ordinal"]
        expected = case["expected"]
        expected_errors = parse_errors(expected["errors"], primary=True)
        computed_status, computed_errors = reference(plan, fields, case["input"])
        reference_status_matches = computed_status == expected["status"]
        reference_errors_match = computed_errors == expected_errors
        baseline = "matched" if reference_status_matches and reference_errors_match else "mismatch"
        reference_counts[baseline] += 1
        ob = observations.get(ordinal)
        capture = ("missing" if ob is None else
                   "mismatched_plan" if ob["plan_sha256"] != declared_digest else ob["capture"])
        capture_counts[capture] += 1
        row = {
            "ordinal": ordinal, "reference": baseline,
            "reference_status_matches": reference_status_matches,
            "reference_error_set_matches": reference_errors_match,
            "capture": capture, "status_comparison": "unknown", "error_comparison": "unknown",
            "error_coverage": None, "unexpected_error_count": None,
            "missing_error_count": None, "unobserved_expected_error_count": None,
            "reason_codes": [],
        }
        reasons = row["reason_codes"]
        if not reference_status_matches:
            reasons.append("reference_status_mismatch")
        if not reference_errors_match:
            reasons.append("reference_error_set_mismatch")
        if capture != "recorded":
            reasons.append({
                "missing": "response_missing", "blocked": "response_blocked",
                "not_run": "response_not_run", "mismatched_plan": "response_plan_mismatch",
            }[capture])
        if baseline == "mismatch":
            row.update(status_comparison="not_evaluated", error_comparison="not_evaluated")
            incomplete = True
        elif capture != "recorded":
            incomplete = True
        else:
            # Response is merely a supplied declaration for this case.
            observed_status = ob["status"]
            if observed_status is None:
                reasons.append("response_status_unknown")
                incomplete = True
            elif observed_status != expected["status"]:
                row["status_comparison"] = "mismatch"
                reasons.append("response_status_mismatch")
            else:
                row["status_comparison"] = "matched"
            group = ob["errors"]
            coverage = group["coverage"]
            received = parse_errors(group["items"], primary=False)
            extra = received - expected_errors
            unobserved = expected_errors - received
            row["error_coverage"] = coverage
            row["unexpected_error_count"] = len(extra)
            if extra:
                reasons.append("response_unexpected_errors")
            if coverage == "complete":
                row["missing_error_count"] = len(unobserved)
                if unobserved:
                    reasons.append("response_missing_errors")
                row["error_comparison"] = "mismatch" if extra or unobserved else "matched"
            else:
                incomplete = True
                reasons.append("response_error_coverage_incomplete")
                row["unobserved_expected_error_count"] = len(unobserved)
                row["error_comparison"] = "mismatch" if extra else "unknown"
        reason_counts.update(reasons)
        status_counts[row["status_comparison"]] += 1
        error_counts[row["error_comparison"]] += 1
        rows.append(row)
    issues = reference_counts["mismatch"] or status_counts["mismatch"] or error_counts["mismatch"]
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "synthetic_server_validation_reference",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "evaluation": "partial" if incomplete else "complete",
        "declared_verdict": "issues_declared" if issues else "indeterminate" if incomplete else "no_issues_declared",
        "case_count": len(rows),
        "observation_count": len(observations),
        "reference_counts": {key: reference_counts[key] for key in ("matched", "mismatch")},
        "capture_counts": {key: capture_counts[key] for key in CAPTURE_RESULTS},
        "status_comparison_counts": {key: status_counts[key] for key in VERDICTS},
        "error_comparison_counts": {key: error_counts[key] for key in VERDICTS},
        "reason_counts": dict(sorted(reason_counts.items())),
        "rows": rows,
    }


def encode(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B validation_check.py < synthetic-validation-manifest.json")
        print("Compares fictional declarations only; no endpoint, authority or release gate.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        result = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        result = invalid_report("input_read_error")
    output = encode(result) + b"\n"
    if len(output) > MAX_OUTPUT_BYTES:
        result = invalid_report("output_byte_limit")
        output = encode(result) + b"\n"
    try:
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
    except OSError:
        print("Unable to write result.", file=sys.stderr)
        return 1
    return 1 if result["evaluation"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
