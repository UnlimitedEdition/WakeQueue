"""Explicit #21 declared browser-report mapping; no browser/adapter execution."""
from __future__ import annotations

from collections import Counter
import hashlib
from itertools import combinations
import json
import sys
from typing import Any

import result_contract as contract

SCHEMA_VERSION = 1
MAX_INPUT = 4 * 1024 * 1024  # report <=3 MiB plus independent plan
MAX_REPORT_BYTES = 3 * 1024 * 1024
MAX_OUTPUT = contract.MAX_OUTPUT_BYTES
MAX_DEPTH = 24
MAX_VALUES = 200_000
MAX_CASES = 256
MAX_CATEGORY_EVENTS = 1024
MAX_TOTAL_EVENTS = 20_000
MAX_DETAILS = 1000
MAX_FINDINGS = MAX_TOTAL_EVENTS + 8 * MAX_CASES
SOURCES = ("synthetic", "recorded_declaration")
CATEGORIES = ("console_errors", "page_errors", "http_requests", "links")
CLASSIFICATIONS = ("normal", "expected", "unexpected", "unknown")
CAPTURES = ("recorded", "missing", "blocked", "not_run")
COMPLETENESS = ("complete", "partial", "unknown")
VERDICTS = ("pass", "fail", "indeterminate")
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
FINDING_CODES = ISSUE_CODES + UNKNOWN_CODES + INFORMATION_CODES
CASE_CODES = {"missing": "case_missing", "blocked": "case_blocked", "not_run": "case_not_run"}
CATEGORY_CODES = {
    "category_capture_partial", "category_capture_unknown", "category_policy_unknown",
}
NETWORK_ONLY_UNKNOWN_CODES = {
    "event_outcome_unknown", "event_status_unknown", "event_interim_status",
}
UNKNOWN_EVENT_CODES = {
    "event_identity_unknown", "event_policy_unknown", *NETWORK_ONLY_UNKNOWN_CODES,
}
PREFIX = {
    "console_errors": "console", "page_errors": "page", "http_requests": "http", "links": "link",
}
REPORT_FIELDS = {
    "schema_version", "report_type", "verification", "gate", "input_status",
    "source", "evaluation", "verdict", "required_verdict", "expected_count",
    "required_count", "declared_recorded_count", "declared_complete_capture_count",
    "case_counts", "issue_count", "unknown_count", "information_count",
    "required_issue_count", "required_unknown_count", "event_counts",
    "finding_counts", "cases", "details", "omitted_detail_count",
}
CASE_FIELDS = {
    "case", "required", "capture", "verdict", "issue_count", "unknown_count",
    "information_count", "categories",
}
GROUP_FIELDS = {
    "capture_completeness", "classifications", "event_count", "event_list_present",
}

require = contract.require
exact = contract.exact
integer = contract.integer
member = contract.member


def decode(data: bytes) -> Any:
    require(isinstance(data, bytes) and len(data) <= MAX_INPUT, "mapping_input_byte_limit")
    try:
        value = json.loads(data.decode("utf-8"),
                           object_pairs_hook=contract.unique_members,
                           parse_int=contract.bounded_integer,
                           parse_float=contract.reject_noninteger,
                           parse_constant=contract.reject_noninteger)
    except (UnicodeError, ValueError, OverflowError, RecursionError) as exc:
        if isinstance(exc, contract.InputIssue):
            raise
        raise contract.InputIssue("mapping_malformed_json") from None
    pending = [(value, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "mapping_structure_limit")
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
    return value


def common_plan(plan: dict[str, Any]) -> dict[str, Any]:
    # Expected ordinals derive only from independently supplied plan, never
    # from report fields. Each case has two distinct semantic criteria.
    expected = []
    for case in plan["expected_cases"]:
        ordinal = case["case"]
        expected.extend({"ordinal": n, "required": case["required"]}
                        for n in (2 * ordinal - 1, 2 * ordinal))
    return {"adapter": {"id": "browser-observations", "version": contract.ADAPTER_VERSION},
            "context": plan["context"], "expected": expected}


def validate_mapping_plan(raw: Any) -> dict[str, Any]:
    plan = exact(raw, {"source", "context", "expected_cases"}, "mapping_plan_fields")
    member(plan["source"], SOURCES, "mapping_source_unsupported")
    expected = plan["expected_cases"]
    require(isinstance(expected, list) and 1 <= len(expected) <= MAX_CASES,
            "mapping_expected_count_limit")
    for ordinal, raw_case in enumerate(expected, 1):
        case = exact(raw_case, {"case", "required"}, "mapping_expected_fields")
        integer(case["case"], ordinal, ordinal, "mapping_expected_ordinal")
        require(type(case["required"]) is bool, "mapping_expected_required")
    require(any(case["required"] for case in expected), "mapping_required_case_missing")
    contract.validate_plan(common_plan(plan))
    return plan


def mapping_plan_sha256(plan: Any) -> str:
    """Hash only the independently supplied mapper plan, not authenticity."""
    validate_mapping_plan(plan)
    canonical = json.dumps({"schema_version": SCHEMA_VERSION, "mapping_plan": plan},
                           sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True).encode("ascii")
    return hashlib.sha256(canonical).hexdigest()


def count_map(raw: Any, keys: tuple[str, ...], maximum: int, reason: str) -> dict[str, int]:
    result = exact(raw, set(keys), reason)
    for count in result.values():
        integer(count, 0, maximum, reason)
    return result


def tally(counts: dict[str, int], keys: tuple[str, ...]) -> int:
    return sum(counts[key] for key in keys)


def verdict(issues: int, unknowns: int) -> str:
    return "fail" if issues else "indeterminate" if unknowns else "pass"


def group_codes(category: str, classification: str) -> tuple[str, ...]:
    prefix = PREFIX[category]
    codes = ISSUE_CODES if classification == "unexpected" else INFORMATION_CODES
    return tuple(code for code in codes if code.startswith(f"{classification}_{prefix}_"))


def validate_report(raw: Any, plan: dict[str, Any]) -> dict[str, Any]:
    require(isinstance(raw, dict) and raw.get("input_status") == "evaluated",
            "source_report_not_evaluated")
    report = exact(raw, REPORT_FIELDS, "source_report_fields")
    require(type(report["schema_version"]) is int and report["schema_version"] == 1
            and report["report_type"] == "browser_observation_matrix"
            and report["verification"] == "unverified_input"
            and report["gate"] == "indeterminate", "source_report_contract")
    require(report["source"] == plan["source"], "source_plan_mismatch")
    expected = plan["expected_cases"]
    cases = report["cases"]
    require(isinstance(cases, list) and len(cases) == len(expected), "source_case_count_mismatch")
    integer(report["expected_count"], len(expected), len(expected), "source_expected_count")
    required_count = sum(case["required"] for case in expected)
    integer(report["required_count"], required_count, required_count, "source_required_count")
    totals: Counter[str] = Counter()
    required_totals: Counter[str] = Counter()
    events: Counter[str] = Counter()
    capture_counts: Counter[str] = Counter()
    incomplete_counts: Counter[str] = Counter()
    case_verdicts: Counter[str] = Counter()
    classification_by_category: dict[str, Counter[str]] = {name: Counter() for name in CATEGORIES}
    policy_unknowns = 0
    policy_unknowns_by_case: dict[int, int] = {}
    complete_capture_count = 0
    for expected_case, raw_case in zip(expected, cases):
        case = exact(raw_case, CASE_FIELDS, "source_case_fields")
        ordinal = expected_case["case"]
        integer(case["case"], ordinal, ordinal, "source_case_ordinal_mismatch")
        require(type(case["required"]) is bool and case["required"] == expected_case["required"],
                "source_case_required_mismatch")
        capture = member(case["capture"], CAPTURES, "source_case_capture")
        capture_counts[capture] += 1
        issues, unknowns, information = (
            integer(case[key], 0, MAX_FINDINGS, "source_case_counts")
            for key in ("issue_count", "unknown_count", "information_count")
        )
        require(case["verdict"] == verdict(issues, unknowns), "source_case_verdict_mismatch")
        case_verdicts[case["verdict"]] += 1
        totals.update(issue=issues, unknown=unknowns, information=information)
        if case["required"]:
            required_totals.update(issue=issues, unknown=unknowns)
        categories = case["categories"]
        if capture != "recorded":
            require(categories == {} and (issues, unknowns, information) == (0, 1, 0),
                    "source_uncaptured_case_mismatch")
            continue
        exact(categories, set(CATEGORIES), "source_category_fields")
        local_counts: Counter[str] = Counter()
        local_incomplete = 0
        for category in CATEGORIES:
            group = exact(categories[category], GROUP_FIELDS, "source_group_fields")
            completeness = member(group["capture_completeness"], COMPLETENESS,
                                  "source_group_completeness")
            present = group["event_list_present"]
            require(type(present) is bool, "source_group_present_flag")
            event_count = integer(group["event_count"], 0, MAX_CATEGORY_EVENTS,
                                  "source_group_event_count")
            require((completeness != "complete" or present) and (present or not event_count),
                    "source_group_capture_mismatch")
            classes = count_map(group["classifications"], CLASSIFICATIONS,
                                MAX_CATEGORY_EVENTS, "source_group_classifications")
            require(sum(classes.values()) == event_count, "source_group_count_mismatch")
            require(category not in CATEGORIES[:2] or classes["normal"] == 0,
                    "source_error_group_normal_count")
            events.update(classes)
            local_counts.update(classes)
            classification_by_category[category].update(classes)
            if completeness != "complete":
                incomplete_counts[completeness] += 1
                local_incomplete += 1
        if local_incomplete == 0:
            complete_capture_count += 1
        extra_unknown = unknowns - local_counts["unknown"] - local_incomplete
        require(issues == local_counts["unexpected"]
                and information == local_counts["expected"]
                and 0 <= extra_unknown <= len(CATEGORIES),
                "source_case_classification_mismatch")
        policy_unknowns += extra_unknown
        policy_unknowns_by_case[ordinal] = extra_unknown
    require(sum(events.values()) <= MAX_TOTAL_EVENTS, "source_total_event_limit")
    for key, count in (
        ("issue_count", totals["issue"]), ("unknown_count", totals["unknown"]),
        ("information_count", totals["information"]),
        ("required_issue_count", required_totals["issue"]),
        ("required_unknown_count", required_totals["unknown"]),
        ("declared_recorded_count", capture_counts["recorded"]),
        ("declared_complete_capture_count", complete_capture_count),
    ):
        integer(report[key], count, count, "source_aggregate_count_mismatch")
    require(report["verdict"] == verdict(totals["issue"], totals["unknown"])
            and report["required_verdict"] == verdict(required_totals["issue"], required_totals["unknown"])
            and report["evaluation"] == ("partial" if totals["unknown"] else "complete"),
            "source_aggregate_verdict_mismatch")
    declared_cases = count_map(report["case_counts"], VERDICTS, MAX_CASES, "source_case_counts")
    require(all(declared_cases[key] == case_verdicts[key] for key in VERDICTS),
            "source_case_count_mismatch")
    declared_events = count_map(report["event_counts"], CLASSIFICATIONS,
                                MAX_TOTAL_EVENTS, "source_event_counts")
    require(all(declared_events[key] == events[key] for key in CLASSIFICATIONS),
            "source_event_count_mismatch")
    declared_findings = count_map(report["finding_counts"], FINDING_CODES,
                                  MAX_FINDINGS, "source_finding_counts")
    require(tally(declared_findings, ISSUE_CODES) == totals["issue"]
            and tally(declared_findings, UNKNOWN_CODES) == totals["unknown"]
            and tally(declared_findings, INFORMATION_CODES) == totals["information"],
            "source_finding_count_mismatch")
    require(all(declared_findings[code] == capture_counts[capture]
                for capture, code in CASE_CODES.items())
            and declared_findings["category_capture_partial"] == incomplete_counts["partial"]
            and declared_findings["category_capture_unknown"] == incomplete_counts["unknown"]
            and declared_findings["category_policy_unknown"] == policy_unknowns
            and sum(declared_findings[code] for code in UNKNOWN_EVENT_CODES) == events["unknown"],
            "source_unknown_count_mismatch")
    for category in CATEGORIES:
        for classification in ("unexpected", "expected"):
            require(tally(declared_findings, group_codes(category, classification))
                    == classification_by_category[category][classification],
                    "source_category_finding_mismatch")
    validate_details(report, cases, declared_findings, totals, policy_unknowns_by_case)
    require(len(encode(report)) <= MAX_REPORT_BYTES, "source_report_byte_limit")
    return report


def validate_details(report: dict[str, Any], cases: list[dict[str, Any]],
                     declared: dict[str, int], totals: Counter[str],
                     policy_unknowns_by_case: dict[int, int]) -> None:
    details = report["details"]
    require(isinstance(details, list) and len(details) <= MAX_DETAILS, "source_details_limit")
    omitted = integer(report["omitted_detail_count"], 0, MAX_FINDINGS, "source_omitted_count")
    require(len(details) + omitted == sum(totals.values())
            and (omitted == 0 or len(details) == MAX_DETAILS), "source_omitted_count_mismatch")
    seen = set()
    visible: Counter[str] = Counter()
    per_case: Counter[tuple[int, str]] = Counter()
    per_group: Counter[tuple[int, str, str]] = Counter()
    visible_policy_unknowns: Counter[int] = Counter()
    visible_policy_categories: dict[int, set[str]] = {}
    visible_known_error_policy: set[tuple[int, str]] = set()
    for raw in details:
        require(isinstance(raw, dict) and {"case", "code"} <= set(raw), "source_detail_fields")
        ordinal = integer(raw["case"], 1, len(cases), "source_detail_case")
        case = cases[ordinal - 1]
        code = member(raw["code"], FINDING_CODES, "source_detail_code")
        classification = (
            "unexpected" if code in ISSUE_CODES else
            "expected" if code in INFORMATION_CODES else "unknown"
        )
        event_detail = False
        if code in CASE_CODES.values():
            exact(raw, {"case", "code"}, "source_detail_fields")
            require(CASE_CODES.get(case["capture"]) == code, "source_detail_capture_mismatch")
            unique = (ordinal, "case")
        else:
            require(case["capture"] == "recorded" and "category" in raw, "source_detail_capture_mismatch")
            category = member(raw["category"], CATEGORIES, "source_detail_category")
            group = case["categories"][category]
            if code in CATEGORY_CODES:
                exact(raw, {"case", "code", "category"}, "source_detail_fields")
                capture_state = group["capture_completeness"]
                require(code == "category_policy_unknown"
                        or code == f"category_capture_{capture_state}", "source_detail_completeness_mismatch")
                unique = (ordinal, category, code)
            else:
                event_fields = {"case", "code", "category", "event"}
                if "status_code" in raw:
                    event_fields.add("status_code")
                exact(raw, event_fields, "source_detail_fields")
                event = integer(raw["event"], 1, group["event_count"], "source_detail_event")
                unique = (ordinal, category, event)
                if code in UNKNOWN_EVENT_CODES:
                    require(category in CATEGORIES[2:]
                            or code in {"event_identity_unknown", "event_policy_unknown"},
                            "source_detail_category_mismatch")
                else:
                    require(code in group_codes(category, classification),
                            "source_detail_category_mismatch")
                check_detail_status(raw, category, code)
                if (category in CATEGORIES[:2] and
                        code in UNKNOWN_EVENT_CODES and code != "event_policy_unknown"):
                    visible_known_error_policy.add((ordinal, category))
                event_detail = True
        require(unique not in seen, "source_duplicate_detail")
        seen.add(unique)
        # Capped source details may omit another case's findings, so the
        # global policy-unknown allowance cannot be spent in this case.
        if code == "category_policy_unknown":
            visible_policy_unknowns[ordinal] += 1
            require(visible_policy_unknowns[ordinal] <= policy_unknowns_by_case[ordinal],
                    "source_detail_case_policy_mismatch")
        # Either visible code requires that category's source policy be
        # unknown. A capped list cannot assign a case's one unknown policy
        # to multiple categories.
        if code in {"category_policy_unknown", "event_policy_unknown"}:
            forced = visible_policy_categories.setdefault(ordinal, set())
            forced.add(category)
            require(len(forced) <= policy_unknowns_by_case[ordinal],
                    "source_detail_case_policy_mismatch")
        if event_detail:
            per_group[(ordinal, category, classification)] += 1
            require(per_group[(ordinal, category, classification)]
                    <= group["classifications"][classification], "source_detail_group_mismatch")
        visible[code] += 1
        require(visible[code] <= declared[code], "source_detail_count_mismatch")
        case_count = {"unexpected": "issue_count", "expected": "information_count",
                      "unknown": "unknown_count"}[classification]
        per_case[(ordinal, case_count)] += 1
        require(per_case[(ordinal, case_count)] <= case[case_count], "source_detail_case_mismatch")
    # Omitted findings are not reconstructable. Enforce necessary capacity
    # bounds using only declared group counts, visible classifications, and
    # the per-case policy-unknown allowance. Unknown network-only reasons
    # cannot be attributed to console/page groups. Event-policy reasons need
    # an unknown-policy category; unobserved category identities remain
    # unknown, so choose their maximum possible capacity, without assigning
    # any omitted finding to a fabricated event.
    network_capacity = 0
    policy_minimum = 0
    policy_maximum = 0
    for case in cases:
        if case["capture"] != "recorded":
            continue
        ordinal = case["case"]
        remaining = {
            category: group["classifications"]["unknown"] - per_group[(ordinal, category, "unknown")]
            for category, group in case["categories"].items()
        }
        network_capacity += sum(remaining[category] for category in CATEGORIES[2:])
        forced = visible_policy_categories.get(ordinal, set())
        # Source error policy null makes *every* supplied event unknown,
        # specifically event_policy_unknown. A visible identity-unknown
        # reason instead requires a known nonempty error-policy allowlist.
        # Network null default can coexist with explicit target overrides
        # and known classifications: it does not impose this constraint.
        eligible = {
            category for category, group in case["categories"].items()
            if category in CATEGORIES[2:]
            or (group["event_count"] == group["classifications"]["unknown"]
                and (ordinal, category) not in visible_known_error_policy)
        }
        require(forced <= eligible, "source_detail_error_policy_mismatch")
        extra = policy_unknowns_by_case[ordinal]
        require(len(eligible) >= extra, "source_case_policy_capacity")
        available = extra - len(forced)
        possible = []
        # At most 2^4 subsets. Bound what could have been omitted, never
        # infer which subset actually held an unknown policy. Every unknown
        # event in a selected error category must have the policy reason;
        # selected network categories may have other unknown reasons.
        for addition in combinations(sorted(eligible - forced), available):
            selected = forced | set(addition)
            minimum = sum(remaining[category] for category in selected
                          if category in CATEGORIES[:2])
            maximum = sum(remaining[category] for category in selected)
            possible.append((minimum, maximum))
        require(bool(possible), "source_case_policy_capacity")
        policy_minimum += min(minimum for minimum, _maximum in possible)
        policy_maximum += max(maximum for _minimum, maximum in possible)
    network_demand = sum(declared[code] - visible[code] for code in NETWORK_ONLY_UNKNOWN_CODES)
    policy_demand = declared["event_policy_unknown"] - visible["event_policy_unknown"]
    require(network_demand <= network_capacity, "source_detail_network_unknown_capacity")
    require(policy_minimum <= policy_demand <= policy_maximum,
            "source_detail_policy_unknown_capacity")
    if omitted == 0:
        require(all(visible[code] == declared[code] for code in FINDING_CODES),
                "source_detail_count_mismatch")
        for case in cases:
            ordinal = case["case"]
            for count in ("issue_count", "unknown_count", "information_count"):
                require(per_case[(ordinal, count)] == case[count], "source_detail_case_mismatch")
            if case["capture"] == "recorded":
                require(visible_policy_unknowns[ordinal] == policy_unknowns_by_case[ordinal],
                        "source_detail_case_policy_mismatch")
                for category, group in case["categories"].items():
                    for classification in ("expected", "unexpected", "unknown"):
                        require(per_group[(ordinal, category, classification)]
                                == group["classifications"][classification],
                                "source_detail_group_mismatch")


def check_detail_status(raw: dict[str, Any], category: str, code: str) -> None:
    status = raw.get("status_code")
    if "status_code" in raw:
        require(category in CATEGORIES[2:], "source_detail_status_mismatch")
        integer(status, 100, 599, "source_detail_status")
    if code == "event_interim_status":
        integer(status, 100, 199, "source_detail_status")
    elif code in {"expected_http_status", "expected_link_status"}:
        integer(status, 400, 599, "source_detail_status")
    elif code in {"unexpected_http_status", "unexpected_link_status"}:
        integer(status, 200, 599, "source_detail_status")
    elif code in {"event_identity_unknown", "event_policy_unknown"}:
        if status is not None:
            integer(status, 200, 599, "source_detail_status")
    else:
        require(status is None, "source_detail_status_mismatch")


def declaration(ordinal: int, execution: str, criterion: str, origin: str,
                validity: str, reason: str | None) -> dict[str, Any]:
    return {"ordinal": ordinal, "execution": execution, "criterion": criterion,
            "evidence": {"origin": origin, "declared_validity": validity}, "reason_code": reason}


def private_envelope(data: bytes) -> dict[str, Any]:
    """Return private common envelope after validating supplied plan/report."""
    envelope, _report = _project(data)
    return envelope


def _project(data: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    raw = exact(decode(data), {"schema_version", "mapping_plan", "mapping_plan_sha256", "report"},
                "mapping_envelope_fields")
    require(type(raw["schema_version"]) is int and raw["schema_version"] == SCHEMA_VERSION,
            "mapping_schema_version")
    plan = validate_mapping_plan(raw["mapping_plan"])
    supplied_digest = contract.digest(raw["mapping_plan_sha256"], (64,), "mapping_plan_digest")
    require(supplied_digest == mapping_plan_sha256(plan), "mapping_plan_digest_mismatch")
    report = validate_report(raw["report"], plan)
    target_plan = common_plan(plan)
    origin = "demo" if plan["source"] == "synthetic" else "reported"
    results = []
    for case in report["cases"]:
        ordinal, capture = case["case"], case["capture"]
        pair = (2 * ordinal - 1, 2 * ordinal)
        if capture == "missing":
            continue
        if capture == "blocked":
            results.extend(declaration(n, "blocked", "indeterminate", origin, "missing",
                                       "input_unavailable") for n in pair)
        elif capture == "not_run":
            results.extend(declaration(n, "not_run", "indeterminate", origin, "missing",
                                       "skipped") for n in pair)
        else:
            policy = "fail" if case["issue_count"] else "indeterminate" if case["unknown_count"] else "pass"
            complete = "indeterminate" if case["unknown_count"] else "pass"
            for n, criterion in zip(pair, (policy, complete)):
                reason = {"pass": None, "fail": "criterion_failed",
                          "indeterminate": "insufficient_evidence"}[criterion]
                results.append(declaration(n, "completed", criterion, origin, "unverified", reason))
    envelope = {"schema_version": 1, "plan": target_plan,
                "plan_sha256": contract.plan_sha256(target_plan), "results": results}
    contract.parse(encode(envelope))
    return envelope, report


def encode(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def invalid_report(reason: str) -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "report_type": "browser_ordinal_mapping",
            "verification": "offline_unverified_input", "gate": "indeterminate",
            "mapping_status": "rejected", "reason_code": reason}


def summarize(data: bytes) -> dict[str, Any]:
    try:
        envelope, report = _project(data)
        summary = contract.summarize(encode(envelope))
    except contract.InputIssue as exc:
        return invalid_report(str(exc))
    return {"schema_version": SCHEMA_VERSION, "report_type": "browser_ordinal_mapping",
            "verification": "offline_unverified_input", "gate": "indeterminate",
            "mapping_status": "evaluated", "source_declaration": report["source"],
            "source_case_count": report["expected_count"],
            "source_required_case_count": report["required_count"],
            "source_declared_verdict": report["verdict"],
            "source_declared_required_verdict": report["required_verdict"],
            "source_declared_evaluation": report["evaluation"],
            "source_issue_count": report["issue_count"], "source_unknown_count": report["unknown_count"],
            "source_information_count": report["information_count"],
            "common_summary": summary}


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B browser_mapping.py < independently-planned-browser-report.json")
        print("Summarizes one supplied declaration; never executes a browser or opens a gate.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = summarize(sys.stdin.buffer.read(MAX_INPUT + 1))
    except OSError:
        report = invalid_report("mapping_input_read_error")
    output = encode(report) + b"\n"
    if len(output) > MAX_OUTPUT:
        report = invalid_report("mapping_output_byte_limit")
        output = encode(report) + b"\n"
    sys.stdout.buffer.write(output)
    return 1 if report["mapping_status"] == "rejected" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
