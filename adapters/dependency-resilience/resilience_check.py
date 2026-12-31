"""Fictional dependency-condition and declared fallback comparison only."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import re
import sys
from typing import Any

SCHEMA_VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_OUTPUT = 1024 * 1024
MAX_DEPTH = 16
MAX_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
MAX_CASES = 256
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
SCENARIOS = ("unavailable", "timeout", "rate_limited", "upstream_client_error",
             "upstream_server_error", "invalid_success_payload", "successful_response")
EVENTS = ("unavailable", "timeout", "response")
PAYLOADS = ("valid", "invalid", "unknown")
FALLBACKS = ("none", "cached_result", "alternate_result", "defer_work", "controlled_error")
OUTCOMES = ("normal_success", "degraded_success", "deferred", "controlled_error")
CAPTURES = ("recorded", "blocked", "not_run", "collection_timeout", "cancelled")
CORRELATIONS = ("correlated", "missing", "mismatched_correlation")
COMPARISONS = ("matched", "mismatch", "unknown", "not_evaluated", "not_applicable")


class InputIssue(ValueError):
    """Fixed declaration problem, not a product or real service failure."""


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


def sequence(value: Any, low: int, high: int, reason: str) -> list[Any]:
    require(type(value) is list and low <= len(value) <= high, reason)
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


def reject_number(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def decode(data: bytes) -> Any:
    require(type(data) is bytes and len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                         parse_int=bounded_integer, parse_float=reject_number,
                         parse_constant=reject_number)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
    pending = [(raw, 1)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(value) is dict:
            pending.extend((child, depth + 1) for child in value.values())
        elif type(value) is list:
            pending.extend((child, depth + 1) for child in value)
    return raw


def validate_plan(raw: Any) -> dict[str, Any]:
    plan = exact(raw, {"source", "cases"}, "invalid_plan_fields")
    require(plan["source"] == "synthetic", "unsupported_source")
    for ordinal, item in enumerate(sequence(plan["cases"], 1, MAX_CASES, "case_count_limit"), 1):
        case = exact(item, {"ordinal", "dependency_id", "scenario", "expected_fallback",
                           "expected_outcome", "expected_status"}, "invalid_case_fields")
        integer(case["ordinal"], ordinal, ordinal, "invalid_case_ordinal")
        identifier(case["dependency_id"])
        choose(case["scenario"], SCENARIOS, "unsupported_expected_scenario")
        choose(case["expected_fallback"], FALLBACKS, "unsupported_expected_fallback")
        choose(case["expected_outcome"], OUTCOMES, "unsupported_expected_outcome")
        if case["expected_status"] is not None:
            integer(case["expected_status"], 200, 599, "unsupported_expected_status")
    return plan


def plan_sha256(plan: Any) -> str:
    """Canonical full declaration digest only; not a captured fault's identity."""
    validate_plan(plan)
    return hashlib.sha256(encode({"schema_version": SCHEMA_VERSION, "plan": plan})).hexdigest()


def validate_upstream(raw: Any) -> None:
    value = exact(raw, {"capture", "event", "status", "payload_validity"},
                  "invalid_upstream_fields")
    capture = choose(value["capture"], CAPTURES, "unsupported_upstream_capture")
    event = value["event"]
    status = value["status"]
    payload = value["payload_validity"]
    if capture != "recorded":
        require(event is None and status is None and payload is None,
                "uncaptured_upstream_has_values")
    elif event is None:
        require(status is None and payload is None, "unknown_upstream_event_has_values")
    else:
        choose(event, EVENTS, "unsupported_upstream_event")
        if event != "response":
            require(status is None and payload is None, "nonresponse_upstream_has_values")
        else:
            if status is not None:
                integer(status, 100, 599, "unsupported_upstream_status")
            if payload is not None:
                choose(payload, PAYLOADS, "unsupported_payload_validity")


def validate_fallback(raw: Any) -> None:
    value = exact(raw, {"capture", "marker"}, "invalid_fallback_fields")
    capture = choose(value["capture"], CAPTURES, "unsupported_fallback_capture")
    marker = value["marker"]
    if capture != "recorded":
        require(marker is None, "uncaptured_fallback_has_values")
    elif marker is not None:
        choose(marker, FALLBACKS, "unsupported_fallback_marker")


def validate_result(raw: Any) -> None:
    value = exact(raw, {"capture", "outcome", "status"}, "invalid_result_fields")
    capture = choose(value["capture"], CAPTURES, "unsupported_result_capture")
    outcome = value["outcome"]
    status = value["status"]
    if capture != "recorded":
        require(outcome is None and status is None, "uncaptured_result_has_values")
    else:
        if outcome is not None:
            choose(outcome, OUTCOMES, "unsupported_result_outcome")
        if status is not None:
            integer(status, 100, 599, "unsupported_result_status")


def validate_observation(raw: Any, case_count: int) -> dict[str, Any]:
    observation = exact(raw, {"ordinal", "dependency_id", "plan_sha256", "upstream",
                              "fallback", "result"}, "invalid_observation_fields")
    integer(observation["ordinal"], 1, case_count, "observation_ordinal_out_of_domain")
    identifier(observation["dependency_id"])
    digest(observation["plan_sha256"])
    validate_upstream(observation["upstream"])
    validate_fallback(observation["fallback"])
    validate_result(observation["result"])
    return observation


def parse(data: bytes) -> tuple[dict[str, Any], str, dict[int, dict[str, Any]]]:
    raw = exact(decode(data), {"schema_version", "plan", "plan_sha256", "observations"},
                "invalid_manifest_fields")
    require(type(raw["schema_version"]) is int and raw["schema_version"] == SCHEMA_VERSION,
            "unsupported_schema_version")
    plan = validate_plan(raw["plan"])
    declared = digest(raw["plan_sha256"])
    require(declared == plan_sha256(plan), "plan_digest_mismatch")
    observations = {}
    for item in sequence(raw["observations"], 0, MAX_CASES, "observation_count_limit"):
        observation = validate_observation(item, len(plan["cases"]))
        ordinal = observation["ordinal"]
        require(ordinal not in observations, "duplicate_observation_ordinal")
        observations[ordinal] = observation
    return plan, declared, observations


def classify_upstream(value: dict[str, Any]) -> tuple[str | None, str | None]:
    """Classify only the supplied upstream event declaration, never a live response."""
    if value["capture"] != "recorded":
        return None, "upstream_capture_" + value["capture"]
    event = value["event"]
    if event is None:
        return None, "upstream_event_unknown"
    if event == "unavailable":
        return "unavailable", None
    if event == "timeout":
        return "timeout", None
    status = value["status"]
    if status is None:
        return None, "upstream_status_unknown"
    if status < 200:
        return None, "upstream_interim_status"
    if status < 300:
        payload = value["payload_validity"]
        if payload == "valid":
            return "successful_response", None
        if payload == "invalid":
            return "invalid_success_payload", None
        return None, "upstream_payload_validity_unknown"
    if status < 400:
        return None, "upstream_redirect_not_evaluated"
    if status == 429:
        return "rate_limited", None
    if status < 500:
        return "upstream_client_error", None
    return "upstream_server_error", None


def compare_value(observed: Any, expected: Any) -> str:
    return "unknown" if observed is None else "matched" if observed == expected else "mismatch"


def compare_case(case: dict[str, Any], observation: dict[str, Any] | None,
                 plan_digest: str) -> dict[str, Any]:
    configured_status = case["expected_status"] is not None
    correlation = (
        "missing" if observation is None else
        "mismatched_correlation" if observation["plan_sha256"] != plan_digest
        or observation["dependency_id"] != case["dependency_id"] else "correlated"
    )
    row = {
        "ordinal": case["ordinal"], "correlation": correlation,
        "expected_scenario": case["scenario"], "observed_scenario": None,
        "scenario_comparison": "unknown",
        "upstream_capture": None, "fallback_capture": None, "result_capture": None,
        "expected_fallback": case["expected_fallback"], "observed_fallback": None,
        "expected_outcome": case["expected_outcome"], "observed_outcome": None,
        "fallback_comparison": "not_evaluated", "outcome_comparison": "not_evaluated",
        "status_configured": configured_status,
        "status_comparison": "not_evaluated" if configured_status else "not_applicable",
        "reason_codes": [],
    }
    reasons = row["reason_codes"]
    if correlation != "correlated":
        reasons.append("observation_missing" if correlation == "missing" else "observation_correlation_mismatch")
    else:
        upstream = observation["upstream"]
        fallback = observation["fallback"]
        result = observation["result"]
        row.update(upstream_capture=upstream["capture"], fallback_capture=fallback["capture"],
                   result_capture=result["capture"])
        scenario, uncertainty = classify_upstream(upstream)
        row["observed_scenario"] = scenario
        scenario_comparison = compare_value(scenario, case["scenario"])
        row["scenario_comparison"] = scenario_comparison
        if uncertainty is not None:
            reasons.append(uncertainty)
        if scenario_comparison == "mismatch":
            reasons.append("scenario_setup_mismatch")
        if scenario_comparison == "matched":
            # Only the confirmed declared setup permits attribution of the
            # independently supplied behavior components.
            fallback_marker = fallback["marker"] if fallback["capture"] == "recorded" else None
            outcome_marker = result["outcome"] if result["capture"] == "recorded" else None
            final_status = result["status"] if result["capture"] == "recorded" else None
            row.update(observed_fallback=fallback_marker, observed_outcome=outcome_marker,
                       fallback_comparison=compare_value(fallback_marker,case["expected_fallback"]),
                       outcome_comparison=compare_value(outcome_marker,case["expected_outcome"]))
            if configured_status:
                row["status_comparison"] = compare_value(final_status,case["expected_status"])
            for key, name in (("fallback_comparison","fallback"),
                              ("outcome_comparison","outcome"),
                              ("status_comparison","status")):
                comparison = row[key]
                if comparison in ("unknown", "mismatch"):
                    reasons.append("declared_" + name + "_" + comparison)
    behavior = (row["fallback_comparison"], row["outcome_comparison"], row["status_comparison"])
    behavior_mismatch = "mismatch" in behavior
    setup_mismatch = row["scenario_comparison"] == "mismatch"
    incomplete = row["scenario_comparison"] != "matched" or any(
        status in ("unknown", "not_evaluated") for status in behavior)
    row["evaluation"] = "partial" if incomplete else "complete"
    row["declared_verdict"] = (
        "setup_discrepancy" if setup_mismatch else
        "behavior_discrepancy" if behavior_mismatch else
        "indeterminate" if incomplete else "no_declared_discrepancy"
    )
    return row


def invalid_report(reason: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "synthetic_dependency_resilience",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "evaluation": "invalid_input",
        "declared_verdict": "indeterminate",
        "reason_code": reason,
    }


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        plan, declared, observations = parse(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    rows = [compare_case(case, observations.get(case["ordinal"]), declared)
            for case in plan["cases"]]
    count = Counter(row["declared_verdict"] for row in rows)
    fields = {
        "correlation": CORRELATIONS,
        "scenario_comparison": COMPARISONS[:3],
        "fallback_comparison": COMPARISONS[:4],
        "outcome_comparison": COMPARISONS[:4],
        "status_comparison": COMPARISONS,
    }
    summary = {}
    for field, categories in fields.items():
        counts = Counter(row[field] for row in rows)
        summary[field + "_counts"] = {category: counts[category] for category in categories}
    incomplete = any(row["evaluation"] == "partial" for row in rows)
    any_discrepancy = count["setup_discrepancy"] or count["behavior_discrepancy"]
    reasons = Counter(code for row in rows for code in row["reason_codes"])
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "synthetic_dependency_resilience",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "evaluation": "partial" if incomplete else "complete",
        "declared_verdict": "issues_declared" if any_discrepancy else
                            "indeterminate" if incomplete else "no_declared_issues",
        "case_count": len(rows), "observation_count": len(observations),
        "setup_discrepancy_case_count": count["setup_discrepancy"],
        "behavior_discrepancy_case_count": count["behavior_discrepancy"],
        "indeterminate_case_count": count["indeterminate"],
        "no_declared_discrepancy_case_count": count["no_declared_discrepancy"],
        **summary,
        "reason_counts": dict(sorted(reasons.items())),
        "cases": rows,
    }


def encode(report: Any) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B resilience_check.py < synthetic-dependency-manifest.json")
        print("Compares fictional declarations; never injects faults or retries.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        report = invalid_report("input_read_error")
    output = encode(report) + b"\n"
    if len(output) > MAX_OUTPUT:
        report = invalid_report("output_byte_limit")
        output = encode(report) + b"\n"
    try:
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
    except OSError:
        print("Unable to write result.", file=sys.stderr)
        return 1
    return 1 if report["evaluation"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
