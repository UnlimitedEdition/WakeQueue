"""Evaluate supplied browser-observation declarations; never run a browser."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
import sys
from collections import Counter
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 3 * 1024 * 1024
MAX_DEPTH = 16
MAX_VALUES = 200_000
MAX_CASES = 256
MAX_OCCURRENCE = 512
MAX_EVENTS_PER_CATEGORY = 1_024
MAX_EVENTS_TOTAL = 20_000
MAX_RULES_PER_CATEGORY = 256
MAX_RULES_TOTAL = 20_000
MAX_DETAILS = 1_000
MAX_RAW_TEXT = 2_048
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
CATEGORIES = ("console_errors", "page_errors", "http_requests", "links")
ERROR_CATEGORIES = CATEGORIES[:2]
NETWORK_CATEGORIES = CATEGORIES[2:]
DEFAULTS = ("success_only", "success_or_redirect", "deny_unlisted")
CAPTURE_STATES = ("complete", "partial", "unknown")
CASE_KEY_FIELDS = {"route_id", "state_id", "occurrence"}
CASE_FIELDS = CASE_KEY_FIELDS | {"required", "policy"}
OBSERVATION_FIELDS = CASE_KEY_FIELDS | {"capture", "categories"}
EVENT_CLASSIFICATIONS = ("normal", "expected", "unexpected", "unknown")
ISSUE_CODES = (
    "unexpected_console_error", "unexpected_page_error",
    "unexpected_http_status", "unexpected_http_network_error",
    "unexpected_link_status", "unexpected_link_network_error",
)
UNKNOWN_CODES = (
    "case_missing", "case_blocked", "case_not_run",
    "category_capture_partial", "category_capture_unknown", "category_policy_unknown",
    "event_identity_unknown", "event_policy_unknown",
    "event_outcome_unknown", "event_status_unknown", "event_interim_status",
)
INFORMATION_CODES = (
    "expected_console_error", "expected_page_error", "expected_http_status",
    "expected_http_network_error", "expected_link_status", "expected_link_network_error",
)


class InputIssue(ValueError):
    """Fixed program-owned error code, never an input value."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def fields(value: Any, expected: set[str], reason: str = "invalid_fields") -> dict[str, Any]:
    require(type(value) is dict and set(value) == expected, reason)
    return value


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    require(len(token.lstrip("-")) <= 20, "integer_literal_limit")
    return int(token)


def reject_number(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def parse_json(data: bytes) -> Any:
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                          parse_int=bounded_integer, parse_float=reject_number,
                          parse_constant=reject_number)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from exc
    pending = [(root, 1)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(value) is list:
            pending.extend((child, depth + 1) for child in value)
        elif type(value) is dict:
            pending.extend((child, depth + 1) for child in value.values())
    return root


def enum(value: Any, allowed: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in allowed, reason)
    return value


def integer(value: Any, minimum: int, maximum: int, reason: str) -> int:
    require(type(value) is int and minimum <= value <= maximum, reason)
    return value


def identifier(value: Any, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    require(type(value) is str and IDENTIFIER.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_identifier")
    return value


def raw_text(value: Any) -> None:
    # Opaque evidence annotation, never parsed, rendered, fetched or returned.
    if value is None:
        return
    require(type(value) is str and len(value) <= MAX_RAW_TEXT
            and all(not (0xD800 <= ord(char) <= 0xDFFF) and char != "\0"
                    for char in value), "invalid_raw_annotation")


def bounded_list(value: Any, maximum: int, reason: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, reason)
    return value


@dataclass(frozen=True)
class NetworkRule:
    statuses: frozenset[int]
    allow_network_error: bool


@dataclass(frozen=True)
class NetworkPolicy:
    default: str | None
    targets: dict[str, NetworkRule]


Policy = frozenset[str] | NetworkPolicy | None
CaseKey = tuple[str, str, int]


@dataclass(frozen=True)
class Expected:
    ordinal: int
    key: CaseKey
    required: bool
    policies: dict[str, Policy]


@dataclass(frozen=True)
class Manifest:
    source: str
    expected: tuple[Expected, ...]
    observations: dict[CaseKey, dict[str, Any]]


def case_key(value: dict[str, Any]) -> CaseKey:
    return (identifier(value["route_id"]), identifier(value["state_id"]),
            integer(value["occurrence"], 1, MAX_OCCURRENCE, "occurrence_outside_contract"))


def error_policy(value: Any) -> tuple[Policy, int]:
    if value is None:
        return None, 0
    entries = bounded_list(value, MAX_RULES_PER_CATEGORY, "policy_rule_count_limit")
    result = {identifier(item) for item in entries}
    require(len(result) == len(entries), "duplicate_policy_rule")
    return frozenset(result), len(entries)


def network_policy(value: Any) -> tuple[Policy, int]:
    if value is None:
        return None, 0
    row = fields(value, {"default_response", "targets"}, "invalid_network_policy_fields")
    default = None if row["default_response"] is None else enum(
        row["default_response"], DEFAULTS, "invalid_default_response_policy")
    targets: dict[str, NetworkRule] = {}
    total = 0
    for target in bounded_list(row["targets"], MAX_RULES_PER_CATEGORY, "policy_rule_count_limit"):
        item = fields(target, {"target_id", "allowed_statuses", "allow_network_error"},
                      "invalid_network_target_rule_fields")
        key = identifier(item["target_id"])
        require(key not in targets, "duplicate_policy_rule")
        statuses = bounded_list(item["allowed_statuses"], 400, "policy_status_count_limit")
        allowed = frozenset(integer(status, 200, 599, "invalid_allowed_status") for status in statuses)
        require(len(allowed) == len(statuses), "duplicate_allowed_status")
        require(type(item["allow_network_error"]) is bool, "invalid_network_error_policy")
        targets[key] = NetworkRule(allowed, item["allow_network_error"])
        total += 1 + len(allowed)
    return NetworkPolicy(default, targets), total


def validate_event(category: str, value: Any) -> dict[str, Any]:
    if category in ERROR_CATEGORIES:
        row = fields(value, {"event_id", "message"}, "invalid_error_event_fields")
        identifier(row["event_id"], nullable=True)
        raw_text(row["message"])
    else:
        row = fields(value, {"target_id", "url", "outcome", "status_code"}, "invalid_network_event_fields")
        identifier(row["target_id"], nullable=True)
        raw_text(row["url"])
        outcome = enum(row["outcome"], ("response", "network_error", "unknown"), "invalid_network_outcome")
        status = row["status_code"]
        if status is not None:
            integer(status, 100, 599, "invalid_observed_status")
            require(outcome == "response", "status_without_response")
    return row


def validate(raw: Any) -> Manifest:
    root = fields(raw, {"schema_version", "source", "expected", "observations"}, "invalid_manifest_fields")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1, "unsupported_schema_version")
    source = enum(root["source"], ("synthetic", "recorded_declaration"), "unsupported_source")
    expected: list[Expected] = []
    keys: set[CaseKey] = set()
    total_rules = 0
    for ordinal, value in enumerate(bounded_list(root["expected"], MAX_CASES, "expected_count_limit"), 1):
        row = fields(value, CASE_FIELDS, "invalid_expected_fields")
        key = case_key(row)
        require(key not in keys, "duplicate_expected_case")
        keys.add(key)
        require(type(row["required"]) is bool, "invalid_required")
        raw_policies = fields(row["policy"], set(CATEGORIES), "invalid_policy_fields")
        policies: dict[str, Policy] = {}
        for category in CATEGORIES:
            policy, count = (error_policy if category in ERROR_CATEGORIES else network_policy)(
                raw_policies[category])
            policies[category] = policy
            total_rules += count
            require(total_rules <= MAX_RULES_TOTAL, "total_policy_rule_limit")
        expected.append(Expected(ordinal, key, row["required"], policies))
    require(any(case.required for case in expected), "required_case_missing")
    observations: dict[CaseKey, dict[str, Any]] = {}
    total_events = 0
    for value in bounded_list(root["observations"], MAX_CASES, "observation_count_limit"):
        row = fields(value, OBSERVATION_FIELDS, "invalid_observation_fields")
        key = case_key(row)
        require(key in keys, "unexpected_observation_case")
        require(key not in observations, "duplicate_observation_case")
        capture = enum(row["capture"], ("recorded", "blocked", "not_run"), "invalid_capture")
        if capture != "recorded":
            require(row["categories"] is None, "uncaptured_case_has_events")
        else:
            groups = fields(row["categories"], set(CATEGORIES), "invalid_capture_categories")
            for category in CATEGORIES:
                group = fields(groups[category], {"completeness", "events"}, "invalid_capture_category_fields")
                completeness = enum(group["completeness"], CAPTURE_STATES, "invalid_capture_completeness")
                if group["events"] is None:
                    require(completeness != "complete", "complete_capture_without_events")
                    continue
                events = bounded_list(group["events"], MAX_EVENTS_PER_CATEGORY, "event_count_limit")
                total_events += len(events)
                require(total_events <= MAX_EVENTS_TOTAL, "total_event_count_limit")
                for event in events:
                    validate_event(category, event)
        observations[key] = row
    return Manifest(source, tuple(expected), observations)


def classify_error(category: str, policy: Policy, event: dict[str, Any]) -> tuple[str, str]:
    prefix = "console" if category == "console_errors" else "page"
    if policy is None:
        return "unknown", "event_policy_unknown"
    if event["event_id"] is None and policy:
        return "unknown", "event_identity_unknown"
    if event["event_id"] in policy:
        return "expected", f"expected_{prefix}_error"
    return "unexpected", f"unexpected_{prefix}_error"


def classify_network(category: str, policy: Policy, event: dict[str, Any]) -> tuple[str, str | None]:
    prefix = "http" if category == "http_requests" else "link"
    outcome = event["outcome"]
    status = event["status_code"]
    if outcome == "unknown":
        return "unknown", "event_outcome_unknown"
    if outcome == "response" and status is None:
        return "unknown", "event_status_unknown"
    if outcome == "response" and status < 200:
        return "unknown", "event_interim_status"
    if policy is None:
        return "unknown", "event_policy_unknown"
    if event["target_id"] is None and policy.targets:
        return "unknown", "event_identity_unknown"
    rule = policy.targets.get(event["target_id"])
    if rule is None and policy.default is None:
        return "unknown", "event_policy_unknown"
    if outcome == "network_error":
        allowed = rule is not None and rule.allow_network_error
        return ("expected", f"expected_{prefix}_network_error") if allowed else (
            "unexpected", f"unexpected_{prefix}_network_error")
    if rule is not None:
        allowed = status in rule.statuses
    else:
        allowed = (policy.default == "success_only" and 200 <= status <= 299
                   or policy.default == "success_or_redirect" and 200 <= status <= 399)
    if not allowed:
        return "unexpected", f"unexpected_{prefix}_status"
    if status >= 400:
        return "expected", f"expected_{prefix}_status"
    return "normal", None


def verdict(issues: int, unknowns: int) -> str:
    return "fail" if issues else "indeterminate" if unknowns else "pass"


def report_base() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "browser_observation_matrix",
        "verification": "unverified_input",
        "gate": "indeterminate",
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    details: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    event_totals: Counter[str] = Counter()
    cases: list[dict[str, Any]] = []
    required_issues = required_unknowns = 0

    for case in manifest.expected:
        local: Counter[str] = Counter()
        category_rows: dict[str, Any] = {}
        ob = manifest.observations.get(case.key)
        capture = "missing" if ob is None else ob["capture"]

        def finding(code: str, category: str | None = None, event: int | None = None,
                    status: int | None = None) -> None:
            totals[code] += 1
            local[code] += 1
            if len(details) < MAX_DETAILS:
                detail: dict[str, Any] = {"case": case.ordinal, "code": code}
                if category is not None:
                    detail["category"] = category
                if event is not None:
                    detail["event"] = event
                if status is not None:
                    detail["status_code"] = status
                details.append(detail)

        if capture != "recorded":
            finding({"missing": "case_missing", "blocked": "case_blocked", "not_run": "case_not_run"}[capture])
        else:
            for category in CATEGORIES:
                policy = case.policies[category]
                group = ob["categories"][category]
                completeness = group["completeness"]
                events = group["events"]
                if completeness != "complete":
                    finding("category_capture_" + completeness, category)
                if policy is None:
                    finding("category_policy_unknown", category)
                elif isinstance(policy, NetworkPolicy) and policy.default is None:
                    # No general classification for unlisted targets; even a
                    # complete empty event list cannot certify an unknown policy.
                    finding("category_policy_unknown", category)
                counts: Counter[str] = Counter()
                for event_ordinal, event in enumerate(events or (), 1):
                    classification, code = (
                        classify_error if category in ERROR_CATEGORIES else classify_network)(
                            category, policy, event)
                    counts[classification] += 1
                    event_totals[classification] += 1
                    if code is not None:
                        finding(code, category, event_ordinal, event.get("status_code"))
                category_rows[category] = {
                    "capture_completeness": completeness,
                    "event_list_present": events is not None,
                    "event_count": len(events or ()),
                    "classifications": {kind: counts[kind] for kind in EVENT_CLASSIFICATIONS},
                }
        issues = sum(local[code] for code in ISSUE_CODES)
        unknowns = sum(local[code] for code in UNKNOWN_CODES)
        if case.required:
            required_issues += issues
            required_unknowns += unknowns
        cases.append({
            "case": case.ordinal, "required": case.required, "capture": capture,
            "verdict": verdict(issues, unknowns),
            "issue_count": issues, "unknown_count": unknowns,
            "information_count": sum(local[code] for code in INFORMATION_CODES),
            "categories": category_rows,
        })

    issues = sum(totals[code] for code in ISSUE_CODES)
    unknowns = sum(totals[code] for code in UNKNOWN_CODES)
    information = sum(totals[code] for code in INFORMATION_CODES)
    total_details = issues + unknowns + information
    return {
        **report_base(),
        "input_status": "evaluated",
        "source": manifest.source,
        "evaluation": "complete" if unknowns == 0 else "partial",
        "verdict": verdict(issues, unknowns),
        "required_verdict": verdict(required_issues, required_unknowns),
        "expected_count": len(manifest.expected),
        "required_count": sum(case.required for case in manifest.expected),
        "declared_recorded_count": sum(case["capture"] == "recorded" for case in cases),
        "declared_complete_capture_count": sum(
            case["capture"] == "recorded" and all(
                group["capture_completeness"] == "complete" for group in case["categories"].values())
            for case in cases),
        "case_counts": {value: sum(case["verdict"] == value for case in cases)
                        for value in ("pass", "fail", "indeterminate")},
        "issue_count": issues,
        "unknown_count": unknowns,
        "information_count": information,
        "required_issue_count": required_issues,
        "required_unknown_count": required_unknowns,
        "event_counts": {kind: event_totals[kind] for kind in EVENT_CLASSIFICATIONS},
        "finding_counts": {code: totals[code] for code in ISSUE_CODES + UNKNOWN_CODES + INFORMATION_CODES},
        "cases": cases,
        "details": details,
        "omitted_detail_count": total_details - len(details),
    }


def invalid(code: str) -> dict[str, Any]:
    return {**report_base(), "input_status": "invalid", "evaluation": "not_evaluated",
            "verdict": "indeterminate", "required_verdict": "indeterminate", "reason_code": code}


def evaluate_bytes(data: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(parse_json(data)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(report: dict[str, Any]) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args:
        sys.stderr.write("Usage: python3 -B browser_observations.py < manifest.json\n")
        return 2
    try:
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
    except OSError:
        code, report = 1, invalid("input_unavailable")
    else:
        code, report = evaluate_bytes(data)
    output = encode(report)
    if len(output) > MAX_OUTPUT_BYTES:
        code, output = 1, encode(invalid("output_byte_limit"))
    sys.stdout.buffer.write(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
