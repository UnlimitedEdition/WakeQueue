"""Strict offline ordinal result declaration and private CheckRun projection."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import re
import sys
from typing import Any

SCHEMA_VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_CASES = 1000
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
MAX_OUTPUT_BYTES = 1024 * 1024
ADAPTER_VERSION = "ordinal-v1"
ADAPTER_IDS = (
    "postgres", "api-workflows", "i18n", "cargo-lock", "coverage",
    "pricing", "advisories", "calendar", "data-quality", "seo",
    "db-growth", "job-observation", "doc-links", "license-inventory",
    "responsive", "schema-drift", "browser-observations",
)
EXECUTIONS = ("completed", "blocked", "cancelled", "timeout", "not_run")
CRITERIA = ("pass", "fail", "indeterminate", "not_applicable")
ORIGINS = ("measured", "reported", "demo")
VALIDITIES = ("verified", "unverified", "missing", "stale")
EFFECTIVE_VALIDITIES = ("unverified", "missing", "stale")
BLOCKED_REASONS = ("tool_unavailable", "environment_unavailable", "input_unavailable")
INDETERMINATE_REASONS = ("insufficient_evidence", "invalid_evidence")
CONTEXT_FIELDS = {
    "base_commit", "criteria_sha256", "input_sha256", "environment_sha256",
}
HEX = re.compile(r"[0-9a-f]+\Z")


class InputIssue(ValueError):
    """A fixed reason code; no raw input or parser diagnostic."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def exact(value: Any, fields: set[str], reason: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == fields, reason)
    return value


def integer(value: Any, minimum: int, maximum: int, reason: str) -> int:
    require(type(value) is int and minimum <= value <= maximum, reason)
    return value


def member(value: Any, allowed: tuple[str, ...], reason: str) -> str:
    require(isinstance(value, str) and value in allowed, reason)
    return value


def digest(value: Any, lengths: tuple[int, ...], reason: str) -> str:
    require(isinstance(value, str) and len(value) in lengths
            and HEX.fullmatch(value) is not None, reason)
    return value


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


def reject_noninteger(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def decode(data: bytes) -> Any:
    require(isinstance(data, bytes), "invalid_input_type")
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        value = json.loads(data.decode("utf-8"),
                           object_pairs_hook=unique_members,
                           parse_int=bounded_integer,
                           parse_float=reject_noninteger,
                           parse_constant=reject_noninteger)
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
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
    return value


def validate_plan(raw: Any) -> dict[str, Any]:
    plan = exact(raw, {"adapter", "context", "expected"}, "invalid_plan_fields")
    adapter = exact(plan["adapter"], {"id", "version"}, "invalid_adapter_fields")
    member(adapter["id"], ADAPTER_IDS, "unsupported_adapter")
    require(adapter["version"] == ADAPTER_VERSION and isinstance(adapter["version"], str),
            "unsupported_adapter_version")
    context = plan["context"]
    if context is not None:
        exact(context, CONTEXT_FIELDS, "invalid_context_fields")
        digest(context["base_commit"], (40, 64), "invalid_context_digest")
        for key in CONTEXT_FIELDS - {"base_commit"}:
            digest(context[key], (64,), "invalid_context_digest")
    expected = plan["expected"]
    require(isinstance(expected, list) and 1 <= len(expected) <= MAX_CASES,
            "expected_count_limit")
    for ordinal, raw_case in enumerate(expected, 1):
        case = exact(raw_case, {"ordinal", "required"}, "invalid_expected_fields")
        integer(case["ordinal"], ordinal, ordinal, "invalid_expected_ordinal")
        require(type(case["required"]) is bool, "invalid_required_flag")
    return plan


def plan_sha256(plan: Any) -> str:
    """Canonical declaration binding, not authentication or evidence verification."""
    validate_plan(plan)
    # Only validated fixed fields, ASCII enum values, hash strings, booleans
    # and bounded integers reach this serializer. Array order is retained.
    payload = {"schema_version": SCHEMA_VERSION, "plan": plan}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True).encode("ascii")
    return hashlib.sha256(canonical).hexdigest()


def validate_result(raw: Any, expected_count: int) -> dict[str, Any]:
    result = exact(raw, {"ordinal", "execution", "criterion", "evidence", "reason_code"},
                   "invalid_result_fields")
    integer(result["ordinal"], 1, expected_count, "result_ordinal_out_of_domain")
    execution = member(result["execution"], EXECUTIONS, "unsupported_execution")
    criterion = member(result["criterion"], CRITERIA, "unsupported_criterion")
    evidence = exact(result["evidence"], {"origin", "declared_validity"},
                     "invalid_evidence_fields")
    member(evidence["origin"], ORIGINS, "unsupported_evidence_origin")
    validity = member(evidence["declared_validity"], VALIDITIES,
                      "unsupported_declared_validity")
    reason = result["reason_code"]
    require(reason is None or isinstance(reason, str), "invalid_reason_code")
    if execution == "completed":
        if criterion == "indeterminate":
            if validity == "stale":
                require(reason == "stale_evidence", "inconsistent_reason_code")
            else:
                require(reason in INDETERMINATE_REASONS, "inconsistent_reason_code")
                require(reason != "invalid_evidence" or validity != "verified",
                        "inconsistent_evidence_claim")
        else:
            require(validity in ("verified", "unverified"), "criterion_evidence_unavailable")
            allowed_reason = {
                "pass": None, "fail": "criterion_failed", "not_applicable": "not_applicable",
            }[criterion]
            require(reason == allowed_reason, "inconsistent_reason_code")
    else:
        require(criterion == "indeterminate", "inconsistent_execution_criterion")
        if execution == "blocked":
            require(reason in BLOCKED_REASONS, "inconsistent_reason_code")
        else:
            required_reason = {
                "cancelled": "cancelled", "timeout": "timeout", "not_run": "skipped",
            }[execution]
            require(reason == required_reason, "inconsistent_reason_code")
        if execution == "not_run":
            require(validity == "missing", "not_run_evidence_present")
    return result


def parse(data: bytes) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    raw = exact(decode(data), {"schema_version", "plan", "plan_sha256", "results"},
                "invalid_envelope_fields")
    require(type(raw["schema_version"]) is int and raw["schema_version"] == SCHEMA_VERSION,
            "unsupported_schema_version")
    plan = validate_plan(raw["plan"])
    declared_digest = digest(raw["plan_sha256"], (64,), "invalid_plan_digest")
    require(declared_digest == plan_sha256(plan), "plan_digest_mismatch")
    results = raw["results"]
    require(isinstance(results, list) and len(results) <= MAX_CASES, "result_count_limit")
    by_ordinal = {}
    for raw_result in results:
        result = validate_result(raw_result, len(plan["expected"]))
        ordinal = result["ordinal"]
        require(ordinal not in by_ordinal, "duplicate_result_ordinal")
        by_ordinal[ordinal] = result
    return plan, by_ordinal


def effective_validity(declared: str) -> str:
    # A claim of verified evidence never becomes independently verified.
    return "unverified" if declared == "verified" else declared


def invalid_report(reason: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "offline_result_contract",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "evaluation": "invalid_input",
        "declared_verdict": "indeterminate",
        "reason_code": reason,
    }


def counts_for(values: Counter[str], categories: tuple[str, ...]) -> dict[str, int]:
    return {category: values[category] for category in categories}


def summarize(data: bytes) -> dict[str, Any]:
    """Return a bounded ordinal public summary; never a verified gate."""
    try:
        plan, submitted = parse(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    rows = []
    counts: Counter[str] = Counter()
    executions: Counter[str] = Counter()
    criteria: Counter[str] = Counter()
    origins: Counter[str] = Counter()
    non_demo_executions: Counter[str] = Counter()
    non_demo_criteria: Counter[str] = Counter()
    declared_validities: Counter[str] = Counter()
    effective_validities: Counter[str] = Counter()
    for expected in plan["expected"]:
        ordinal, required = expected["ordinal"], expected["required"]
        role = "required" if required else "optional"
        counts[role] += 1
        row = {"ordinal": ordinal, "required": required}
        result = submitted.get(ordinal)
        if result is None:
            counts[f"missing_{role}"] += 1
            if required:
                counts["unresolved_required"] += 1
            row["presence"] = "absent"
        else:
            execution, criterion = result["execution"], result["criterion"]
            evidence = result["evidence"]
            origin = evidence["origin"]
            declared = evidence["declared_validity"]
            effective = effective_validity(declared)
            executions[execution] += 1
            criteria[criterion] += 1
            origins[origin] += 1
            if origin != "demo":
                non_demo_executions[execution] += 1
                non_demo_criteria[criterion] += 1
            declared_validities[declared] += 1
            effective_validities[effective] += 1
            resolved = (origin != "demo" and execution == "completed"
                        and criterion in ("pass", "fail"))
            # Demonstration outcomes do not resolve a criterion. Optional
            # explicit skip or non-demo applicability declaration is exempt.
            # Other submitted optional uncertainty/failure remains visible.
            optional_exempt = not required and (
                execution == "not_run" or
                (origin != "demo" and criterion == "not_applicable")
            )
            if not resolved and not optional_exempt:
                counts[f"unresolved_{role}"] += 1
            row.update(presence="submitted", execution=execution,
                       declared_criterion=criterion, declared_evidence_origin=origin,
                       declared_evidence_validity=declared,
                       effective_evidence_validity=effective,
                       reason_code=result["reason_code"])
        rows.append(row)
    complete = (counts["required"] > 0
                and not counts["unresolved_required"]
                and not counts["unresolved_optional"])
    if non_demo_criteria["fail"]:
        verdict = "issues_declared"
    elif non_demo_executions["blocked"]:
        verdict = "blocked"
    elif not submitted or executions["not_run"] == len(submitted):
        verdict = "not_run"
    elif complete:
        verdict = "no_issues_declared"
    else:
        verdict = "indeterminate"
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "offline_result_contract",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "evaluation": "complete_declaration" if complete else "partial_declaration",
        "declared_verdict": verdict,
        "expected_count": len(rows),
        "submitted_count": len(submitted),
        "required_count": counts["required"],
        "optional_count": counts["optional"],
        "missing_required": counts["missing_required"],
        "missing_optional": counts["missing_optional"],
        "unresolved_required": counts["unresolved_required"],
        "unresolved_submitted_optional": counts["unresolved_optional"],
        "execution_counts": counts_for(executions, EXECUTIONS),
        "declared_criterion_counts": counts_for(criteria, CRITERIA),
        "declared_origin_counts": counts_for(origins, ORIGINS),
        "non_demo_criterion_counts": counts_for(non_demo_criteria, CRITERIA),
        "non_demo_execution_counts": counts_for(non_demo_executions, EXECUTIONS),
        "declared_validity_counts": counts_for(declared_validities, VALIDITIES),
        "effective_validity_counts": counts_for(effective_validities, EFFECTIVE_VALIDITIES),
        "rows": rows,
    }


def private_check_run(data: bytes) -> dict[str, Any]:
    """Explicit private-only projection to native CheckRun v1; never run it.

    The private caller must protect the declared context digests. Nothing is
    read, authenticated, written, invoked, or sent by this function.
    """
    plan, results = parse(data)
    context = plan["context"]
    require(context is not None, "native_context_unavailable")
    def case_id(ordinal: int) -> str:
        return f"case-{ordinal:04d}"
    return {
        "schema_version": 1,
        "adapter": dict(plan["adapter"]),
        "context": dict(context),
        "expected": [
            {"id": case_id(case["ordinal"]), "required": case["required"]}
            for case in plan["expected"]
        ],
        "results": [
            {"id": case_id(ordinal), "execution": result["execution"],
             "criterion": result["criterion"],
             "evidence": {"origin": result["evidence"]["origin"],
                          "validity": effective_validity(result["evidence"]["declared_validity"])},
             "reason_code": result["reason_code"]}
            for ordinal, result in sorted(results.items())
        ],
    }


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B result_contract.py < ordinal-envelope.json")
        print("Only a declaration is summarized; exit 0 never opens a release gate.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = summarize(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        report = invalid_report("input_read_error")
    output = json.dumps(report, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=True).encode("ascii") + b"\n"
    if len(output) > MAX_OUTPUT_BYTES:
        report = invalid_report("output_byte_limit")
        output = json.dumps(report, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=True).encode("ascii") + b"\n"
    sys.stdout.buffer.write(output)
    return 1 if report["evaluation"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
