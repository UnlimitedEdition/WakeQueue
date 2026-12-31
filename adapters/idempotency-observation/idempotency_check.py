"""Synthetic scoped replay declaration comparison; no actual operation or retry."""
from __future__ import annotations

from collections import Counter, defaultdict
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
MAX_CASES = 128
MAX_ATTEMPTS_PER_CASE = 64
MAX_ATTEMPTS = 1000
MAX_EFFECTS_PER_CASE = 256
MAX_EFFECTS = 2000
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
DISPOSITIONS = ("success", "failure", "conflict")
CAPTURES = ("recorded", "blocked", "not_run", "timeout", "cancelled")
RESPONSE_CAPTURE_STATES = (*CAPTURES, "missing", "mismatched_correlation")
COVERAGES = ("complete", "partial", "unknown")
EFFECT_CAPTURE_STATES = (*COVERAGES, "missing", "mismatched_correlation")
COMPARISONS = ("matched", "mismatch", "unknown", "not_applicable")


class InputIssue(ValueError):
    """Fixed refusal reason, not raw input or a product failure."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def exact(value: Any, fields: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, reason)
    return value


def sequence(value: Any, low: int, high: int, reason: str) -> list[Any]:
    require(type(value) is list and low <= len(value) <= high, reason)
    return value


def integer(value: Any, low: int, high: int, reason: str) -> int:
    require(type(value) is int and low <= value <= high, reason)
    return value


def choose(value: Any, choices: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in choices, reason)
    return value


def identifier(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_identifier")
    return value


def fingerprint(value: Any) -> str:
    require(type(value) is str and HEX.fullmatch(value) is not None, "invalid_fingerprint")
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
    case_keys = set()
    total_attempts = 0
    for ordinal, raw_case in enumerate(sequence(plan["cases"], 1, MAX_CASES, "case_count_limit"), 1):
        case = exact(raw_case, {"ordinal", "scope_id", "replay_key", "primary_payload_sha256",
                               "expected_primary_effect_count", "expected_success_result_sha256",
                               "attempts"}, "invalid_case_fields")
        integer(case["ordinal"], ordinal, ordinal, "invalid_case_ordinal")
        scope = identifier(case["scope_id"])
        key = identifier(case["replay_key"])
        require((scope, key) not in case_keys, "duplicate_scoped_replay_key")
        case_keys.add((scope, key))
        primary = fingerprint(case["primary_payload_sha256"])
        integer(case["expected_primary_effect_count"], 0, 1, "expected_effect_count_domain")
        expected_hash = case["expected_success_result_sha256"]
        if expected_hash is not None:
            fingerprint(expected_hash)
        attempts = sequence(case["attempts"], 2, MAX_ATTEMPTS_PER_CASE, "attempt_count_limit")
        total_attempts += len(attempts)
        require(total_attempts <= MAX_ATTEMPTS, "total_attempt_count_limit")
        planned_successes = 0
        for at, raw_attempt in enumerate(attempts, 1):
            attempt = exact(raw_attempt, {"ordinal", "payload_sha256", "expected_disposition"},
                            "invalid_attempt_fields")
            integer(attempt["ordinal"], at, at, "invalid_attempt_ordinal")
            payload = fingerprint(attempt["payload_sha256"])
            disposition = choose(attempt["expected_disposition"], DISPOSITIONS,
                                 "unsupported_expected_disposition")
            require(at != 1 or payload == primary, "first_attempt_not_primary")
            require((payload != primary) == (disposition == "conflict"),
                    "incoherent_expected_payload_disposition")
            if disposition == "success":
                planned_successes += 1
        require(expected_hash is None or planned_successes > 0, "expected_result_without_success")
    return plan


def plan_sha256(plan: Any) -> str:
    """Canonical full declaration digest rather than provenance or semantic hash."""
    validate_plan(plan)
    return hashlib.sha256(encode({"schema_version": SCHEMA_VERSION, "plan": plan})).hexdigest()


def validate_response(raw: Any, cases: list[dict[str, Any]]) -> dict[str, Any]:
    response = exact(raw, {"case", "attempt", "scope_id", "replay_key", "payload_sha256",
                           "plan_sha256", "capture", "disposition", "success_result_sha256"},
                     "invalid_response_fields")
    case = integer(response["case"], 1, len(cases), "response_case_out_of_domain")
    integer(response["attempt"], 1, len(cases[case - 1]["attempts"]), "response_attempt_out_of_domain")
    identifier(response["scope_id"])
    identifier(response["replay_key"])
    fingerprint(response["payload_sha256"])
    fingerprint(response["plan_sha256"])
    capture = choose(response["capture"], CAPTURES, "unsupported_response_capture")
    disposition = response["disposition"]
    result = response["success_result_sha256"]
    if capture != "recorded":
        require(disposition is None and result is None, "uncaptured_response_has_result")
    else:
        if disposition is not None:
            choose(disposition, DISPOSITIONS, "unsupported_response_disposition")
        if result is not None:
            require(disposition == "success", "non_success_has_success_result")
            fingerprint(result)
    return response


def validate_effect_capture(raw: Any, case_count: int) -> dict[str, Any]:
    capture = exact(raw, {"case", "scope_id", "replay_key", "plan_sha256", "coverage", "effects"},
                    "invalid_effect_capture_fields")
    integer(capture["case"], 1, case_count, "effect_case_out_of_domain")
    identifier(capture["scope_id"])
    identifier(capture["replay_key"])
    fingerprint(capture["plan_sha256"])
    coverage = choose(capture["coverage"], COVERAGES, "unsupported_effect_coverage")
    records = sequence(capture["effects"], 0, MAX_EFFECTS_PER_CASE, "effect_record_count_limit")
    require(coverage != "unknown" or not records, "unknown_effect_coverage_has_records")
    for item in records:
        effect = exact(item, {"effect_id", "origin_attempt", "payload_sha256"}, "invalid_effect_fields")
        identifier(effect["effect_id"])
        integer(effect["origin_attempt"], 1, MAX_ATTEMPTS_PER_CASE, "effect_origin_out_of_domain")
        fingerprint(effect["payload_sha256"])
    return capture


def parse(data: bytes) -> tuple[dict[str, Any], str, dict[tuple[int, int], dict[str, Any]], dict[int, dict[str, Any]]]:
    raw = exact(decode(data), {"schema_version", "plan", "plan_sha256", "responses", "effect_captures"},
                "invalid_manifest_fields")
    require(type(raw["schema_version"]) is int and raw["schema_version"] == SCHEMA_VERSION,
            "unsupported_schema_version")
    plan = validate_plan(raw["plan"])
    declared = fingerprint(raw["plan_sha256"])
    require(declared == plan_sha256(plan), "plan_digest_mismatch")
    responses = {}
    for item in sequence(raw["responses"], 0, MAX_ATTEMPTS, "response_count_limit"):
        response = validate_response(item, plan["cases"])
        key = (response["case"], response["attempt"])
        require(key not in responses, "duplicate_response_ordinal")
        responses[key] = response
    captures = {}
    count = 0
    for item in sequence(raw["effect_captures"], 0, MAX_CASES, "effect_capture_count_limit"):
        capture = validate_effect_capture(item, len(plan["cases"]))
        ordinal = capture["case"]
        require(ordinal not in captures, "duplicate_effect_capture_ordinal")
        count += len(capture["effects"])
        require(count <= MAX_EFFECTS, "total_effect_record_count_limit")
        captures[ordinal] = capture
    return plan, declared, responses, captures


def correlated(value: dict[str, Any], case: dict[str, Any], plan_digest: str) -> bool:
    return (value["plan_sha256"] == plan_digest and value["scope_id"] == case["scope_id"]
            and value["replay_key"] == case["replay_key"])


def compare_responses(case: dict[str, Any], plan_digest: str,
                      responses: dict[tuple[int, int], dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = []
    success_hashes = []
    primary_dispositions_known = True
    successful_hashes_known = True
    planned_successes = 0
    captured_planned_successes = 0
    primary_successes = 0
    for attempt in case["attempts"]:
        at = attempt["ordinal"]
        primary = attempt["payload_sha256"] == case["primary_payload_sha256"]
        expected = attempt["expected_disposition"]
        if primary and expected == "success":
            planned_successes += 1
        ob = responses.get((case["ordinal"], at))
        if ob is None:
            capture = "missing"
        elif not correlated(ob, case, plan_digest) or ob["payload_sha256"] != attempt["payload_sha256"]:
            capture = "mismatched_correlation"
        else:
            capture = ob["capture"]
        disposition = ob["disposition"] if capture == "recorded" else None
        result = ob["success_result_sha256"] if capture == "recorded" else None
        comparison = ("unknown" if disposition is None else
                      "matched" if disposition == expected else "mismatch")
        if primary:
            if disposition is None:
                primary_dispositions_known = False
            elif disposition == "success":
                primary_successes += 1
                if result is None:
                    successful_hashes_known = False
                else:
                    success_hashes.append(result)
                    captured_planned_successes += expected == "success"
        rows.append({
            "attempt": at, "payload_relation": "primary" if primary else "different",
            "capture": capture, "expected_disposition": expected,
            "declared_disposition": disposition, "response_comparison": comparison,
            "success_result_present": (result is not None) if disposition == "success" else None,
        })
    expected_hash = case["expected_success_result_sha256"]
    adequate = (primary_dispositions_known and successful_hashes_known
                and captured_planned_successes == planned_successes)
    expected_mismatch = expected_hash is not None and any(value != expected_hash for value in success_hashes)
    if expected_hash is None:
        expected_result = "not_applicable"
    elif expected_mismatch:
        expected_result = "mismatch"
    elif adequate and captured_planned_successes >= 1:
        expected_result = "matched"
    else:
        expected_result = "unknown"
    distinct_results = len(set(success_hashes))
    if distinct_results > 1:
        stability = "mismatch"
    elif adequate and captured_planned_successes >= 2:
        stability = "matched"
    elif (primary_dispositions_known and not planned_successes and not primary_successes
          and expected_hash is None):
        stability = "not_applicable"
    else:
        stability = "unknown"
    return rows, {
        "expected_result_comparison": expected_result,
        "replay_stability_comparison": stability,
        "planned_primary_success_count": planned_successes,
        "correlated_primary_success_count": primary_successes,
        "known_primary_result_count": len(success_hashes),
        "distinct_primary_result_count": distinct_results,
        "all_primary_dispositions_known": primary_dispositions_known,
        "all_correlated_primary_success_hashes_known": successful_hashes_known,
        "all_planned_primary_successes_with_hash": captured_planned_successes == planned_successes,
    }


def compare_effects(case: dict[str, Any], plan_digest: str,
                    capture: dict[str, Any] | None) -> dict[str, Any]:
    state = ("missing" if capture is None else
             "mismatched_correlation" if not correlated(capture, case, plan_digest) else
             capture["coverage"])
    output = {
        "capture": state, "comparison": "unknown", "capture_complete": False,
        "expected_primary_effect_count": case["expected_primary_effect_count"],
        "declared_effect_record_count": None, "repeated_identical_record_count": None,
        "ambiguous_effect_id_count": None, "uncorrelated_effect_id_count": None,
        "known_primary_effect_count": None, "known_conflict_effect_count": None,
        "reason_codes": [],
    }
    reasons = output["reason_codes"]
    if state in ("missing", "mismatched_correlation", "unknown"):
        reasons.append({"missing": "effect_capture_missing",
                        "mismatched_correlation": "effect_capture_correlation_mismatch",
                        "unknown": "effect_capture_unknown"}[state])
        return output
    # These are claimed creation-origin records, scoped to the case; they
    # are not independent proof of any effect or its attribution.
    records = capture["effects"]
    by_id: dict[str, set[tuple[int, str]]] = defaultdict(set)
    for effect in records:
        by_id[effect["effect_id"]].add((effect["origin_attempt"], effect["payload_sha256"]))
    repeated = len(records) - sum(len(values) for values in by_id.values())
    ambiguous = uncorrelated = primary = conflicting = 0
    for values in by_id.values():
        if len(values) != 1:
            ambiguous += 1
            continue
        origin, payload = next(iter(values))
        if origin > len(case["attempts"]) or payload != case["attempts"][origin - 1]["payload_sha256"]:
            uncorrelated += 1
            continue
        if payload == case["primary_payload_sha256"]:
            primary += 1
        else:
            conflicting += 1
    complete = state == "complete" and not ambiguous and not uncorrelated
    expected = case["expected_primary_effect_count"]
    if state != "complete":
        reasons.append("effect_capture_partial")
    if ambiguous:
        reasons.append("conflicting_effect_id_declarations")
    if uncorrelated:
        reasons.append("effect_origin_correlation_mismatch")
    if repeated:
        reasons.append("repeated_identical_effect_records")
    if primary > expected:
        reasons.append("primary_effect_count_exceeds_expected")
    if primary > 1:
        reasons.append("multiple_declared_primary_effect_ids")
    if conflicting:
        reasons.append("declared_conflicting_payload_effect")
    if complete and primary < expected:
        reasons.append("primary_effect_count_below_expected")
    mismatch = primary > expected or conflicting > 0 or (complete and primary < expected)
    output.update({
        "comparison": "mismatch" if mismatch else "matched" if complete else "unknown",
        "capture_complete": complete, "declared_effect_record_count": len(records),
        "repeated_identical_record_count": repeated,
        "ambiguous_effect_id_count": ambiguous, "uncorrelated_effect_id_count": uncorrelated,
        "known_primary_effect_count": primary, "known_conflict_effect_count": conflicting,
    })
    return output


def invalid_report(reason: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION, "report_type": "synthetic_idempotency_observation",
        "verification": "offline_unverified_input", "gate": "indeterminate",
        "evaluation": "invalid_input", "declared_verdict": "indeterminate",
        "reason_code": reason,
    }


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        plan, declared, responses, captures = parse(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    rows = []
    counts: dict[str, Counter[str]] = {
        key: Counter() for key in ("response", "response_capture", "effect", "effect_capture",
                                   "expected_result", "replay_stability", "case_verdict")
    }
    any_incomplete = any_mismatch = False
    total_attempts = 0
    for case in plan["cases"]:
        attempts, result = compare_responses(case, declared, responses)
        effects = compare_effects(case, declared, captures.get(case["ordinal"]))
        total_attempts += len(attempts)
        counts["response"].update(row["response_comparison"] for row in attempts)
        counts["response_capture"].update(row["capture"] for row in attempts)
        counts["effect"][effects["comparison"]] += 1
        counts["effect_capture"][effects["capture"]] += 1
        expected_result = result["expected_result_comparison"]
        stability = result["replay_stability_comparison"]
        counts["expected_result"][expected_result] += 1
        counts["replay_stability"][stability] += 1
        incomplete = (any(row["response_comparison"] == "unknown" for row in attempts)
                      or not effects["capture_complete"]
                      or not result["all_primary_dispositions_known"]
                      or not result["all_correlated_primary_success_hashes_known"]
                      or not result["all_planned_primary_successes_with_hash"]
                      or expected_result == "unknown" or stability == "unknown")
        # A known mismatch stays visible even if other attribution evidence
        # is missing, ambiguous or incomplete.
        mismatch = (any(row["response_comparison"] == "mismatch" for row in attempts)
                    or "mismatch" in (effects["comparison"], expected_result, stability))
        verdict = "issues_declared" if mismatch else "indeterminate" if incomplete else "no_issues_declared"
        counts["case_verdict"][verdict] += 1
        any_incomplete = any_incomplete or incomplete
        any_mismatch = any_mismatch or mismatch
        rows.append({"case": case["ordinal"], "attempts": attempts, "effects": effects, "results": result,
                     "evaluation": "partial" if incomplete else "complete", "declared_verdict": verdict})
    categories = {
        "response": COMPARISONS[:3], "response_capture": RESPONSE_CAPTURE_STATES,
        "effect": COMPARISONS[:3], "effect_capture": EFFECT_CAPTURE_STATES,
        "expected_result": COMPARISONS, "replay_stability": COMPARISONS,
        "case_verdict": ("issues_declared", "indeterminate", "no_issues_declared"),
    }
    return {
        "schema_version": SCHEMA_VERSION, "report_type": "synthetic_idempotency_observation",
        "verification": "offline_unverified_input", "gate": "indeterminate",
        "evaluation": "partial" if any_incomplete else "complete",
        "declared_verdict": "issues_declared" if any_mismatch else
                            "indeterminate" if any_incomplete else "no_issues_declared",
        "case_count": len(rows), "expected_attempt_count": total_attempts,
        "response_declaration_count": len(responses), "effect_capture_declaration_count": len(captures),
        **{key + "_counts": {name: counts[key][name] for name in values}
           for key, values in categories.items()},
        "cases": rows,
    }


def encode(report: Any) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B idempotency_check.py < synthetic-replay-declarations.json")
        print("Compares fictional declarations only; performs no operation or retry.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        result = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        result = invalid_report("input_read_error")
    output = encode(result) + b"\n"
    if len(output) > MAX_OUTPUT:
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
