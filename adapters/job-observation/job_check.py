"""Offline comparison of declared scheduled occurrences and captured synthetic run records."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import re
import sys
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
MAX_EXPECTED = 1_000
MAX_RECORDS = 5_000
MAX_INTERVALS = 1_000
MAX_JSON_DEPTH = 24
MAX_JSON_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
RUN_STATUSES = ("succeeded", "failed", "running", "cancelled")
UTC = timezone.utc


class InputIssue(ValueError):
    """A malformed or unsupported observation, not a declared missed occurrence."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == fields, code)
    return value


def one_of(value: Any, choices: tuple[str, ...], code: str) -> str:
    require(isinstance(value, str) and value in choices, code)
    return value


def identifier(value: Any) -> str:
    require(isinstance(value, str) and ID.fullmatch(value) is not None, "invalid_identifier")
    return value


def stamp(value: Any) -> datetime:
    require(isinstance(value, str) and STAMP.fullmatch(value) is not None, "invalid_utc_timestamp")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError as exc:
        raise InputIssue("invalid_utc_timestamp") from exc
    require(1900 <= parsed.year <= 2199, "timestamp_year_out_of_domain")
    return parsed


def strict_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    require(len(token.lstrip("-")) <= MAX_INTEGER_DIGITS, "integer_literal_limit")
    return int(token)


def reject_noninteger(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def parse(data: bytes) -> dict[str, Any]:
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=strict_members,
                         parse_int=bounded_integer, parse_float=reject_noninteger, parse_constant=reject_noninteger)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from exc
    stack = [(raw, 1)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        require(depth <= MAX_JSON_DEPTH and count <= MAX_JSON_VALUES, "input_structure_limit")
        if isinstance(value, dict):
            stack.extend((v, depth + 1) for v in value.values())
        elif isinstance(value, list):
            stack.extend((v, depth + 1) for v in value)
    top = exact(raw, {"schema_version", "plan", "capture"}, "invalid_manifest_fields")
    require(type(top["schema_version"]) is int and top["schema_version"] == 1, "unsupported_manifest_version")
    return top


def prepare(raw: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], str, list[dict[str, Any]]]:
    plan = exact(raw["plan"], {"window_start_utc", "window_end_utc", "occurrences"}, "invalid_plan_fields")
    start, end = stamp(plan["window_start_utc"]), stamp(plan["window_end_utc"])
    require(start < end, "invalid_plan_window")
    expected = plan["occurrences"]
    require(isinstance(expected, list) and 1 <= len(expected) <= MAX_EXPECTED, "expected_count_limit")
    planned = []
    ids = set()
    for ordinal, item in enumerate(expected, 1):
        item = exact(item, {"id", "scheduled_utc", "start_deadline_exclusive_utc"}, "invalid_occurrence_fields")
        eid = identifier(item["id"])
        require(eid not in ids, "duplicate_expected_id")
        ids.add(eid)
        scheduled, deadline = stamp(item["scheduled_utc"]), stamp(item["start_deadline_exclusive_utc"])
        require(start <= scheduled < deadline <= end, "expected_window_out_of_plan")
        planned.append({"ordinal": ordinal, "id": eid, "scheduled": scheduled, "deadline": deadline})

    capture = exact(raw["capture"], {"state", "intervals", "records"}, "invalid_capture_fields")
    state = one_of(capture["state"], ("provided", "unavailable", "not_run"), "unsupported_capture_state")
    spans, records = capture["intervals"], capture["records"]
    require(isinstance(spans, list) and len(spans) <= MAX_INTERVALS, "interval_count_limit")
    require(isinstance(records, list) and len(records) <= MAX_RECORDS, "record_count_limit")
    require(state == "provided" or (not spans and not records), "capture_state_conflicts_with_evidence")
    intervals = []
    for item in spans:
        item = exact(item, {"start_utc", "end_utc", "completeness"}, "invalid_interval_fields")
        a, b = stamp(item["start_utc"]), stamp(item["end_utc"])
        completeness = one_of(item["completeness"], ("complete", "incomplete"), "unsupported_interval_completeness")
        require(start <= a < b <= end, "capture_interval_out_of_plan")
        intervals.append({"start": a, "end": b, "completeness": completeness})
    intervals.sort(key=lambda item: item["start"])
    for first, second in zip(intervals, intervals[1:]):
        require(first["end"] <= second["start"], "overlapping_capture_intervals")
    observed = []
    for ordinal, item in enumerate(records, 1):
        item = exact(item, {"run_id", "occurrence_id", "scheduled_utc", "started_utc", "ended_utc", "status"}, "invalid_record_fields")
        rid, eid = identifier(item["run_id"]), identifier(item["occurrence_id"])
        scheduled, started = stamp(item["scheduled_utc"]), stamp(item["started_utc"])
        ended = None if item["ended_utc"] is None else stamp(item["ended_utc"])
        status = one_of(item["status"], RUN_STATUSES, "unsupported_run_status")
        require((status == "running") == (ended is None), "inconsistent_terminal_state")
        require(ended is None or ended >= started, "end_before_start")
        observed.append({"ordinal": ordinal, "run_id": rid, "occurrence_id": eid, "scheduled": scheduled,
                         "started": started, "ended": ended, "status": status})
    return {"start": start, "end": end}, planned, intervals, state, observed


def covers_complete(intervals: list[dict[str, Any]], start: datetime, end: datetime) -> bool:
    cursor = start
    for span in intervals:
        if span["end"] <= cursor:
            continue
        if span["start"] > cursor or span["completeness"] != "complete":
            return False
        cursor = min(end, span["end"])
        if cursor == end:
            return True
    return False


def inside_capture(intervals: list[dict[str, Any]], started: datetime) -> bool:
    return any(span["start"] <= started < span["end"] for span in intervals)


def invalid_report(code: str) -> dict[str, Any]:
    return {"schema_version": 1, "report_type": "scheduled_job_observation", "verification": "offline_unverified_input",
            "evaluation": "invalid_input", "verdict": "indeterminate", "reason_code": code}


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        plan, expected, intervals, capture_state, records = prepare(parse(data))
    except InputIssue as exc:
        return invalid_report(str(exc))
    by_id = {item["id"]: item for item in expected}
    by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_run[record["run_id"]].append(record)
    observed: dict[str, list[dict[str, Any]]] = defaultdict(list)
    contradicted: set[str] = set()
    anomaly_counts: Counter[str] = Counter()
    record_findings: list[dict[str, Any]] = []
    uncertain_records = False

    def anomaly(record: dict[str, Any], code: str) -> None:
        anomaly_counts[code] += 1
        record_findings.append({"record": record["ordinal"], "code": code})

    def same_record(a: dict[str, Any], b: dict[str, Any]) -> bool:
        # Identical repeated log records cannot establish distinct executions.
        return all(a[key] == b[key] for key in a if key != "ordinal")

    for group in by_run.values():
        first = group[0]
        if not all(same_record(first, other) for other in group[1:]):
            uncertain_records = True
            for record in group:
                anomaly(record, "conflicting_run_id")
                contradicted.add(record["occurrence_id"])
            continue
        for duplicate in group[1:]:
            anomaly(duplicate, "repeated_identical_run_record")
        if not (plan["start"] <= first["started"] < plan["end"]) or not inside_capture(intervals, first["started"]):
            anomaly(first, "record_outside_capture_window")
            uncertain_records = True
            contradicted.add(first["occurrence_id"])
            continue
        item = by_id.get(first["occurrence_id"])
        if item is None:
            anomaly(first, "unexpected_occurrence_record")
            continue
        if item["scheduled"] != first["scheduled"]:
            anomaly(first, "scheduled_identity_mismatch")
            contradicted.add(item["id"])
            uncertain_records = True
            continue
        observed[item["id"]].append(first)

    statuses: Counter[str] = Counter()
    rows = []
    run_status_counts: Counter[str] = Counter()
    incomplete = capture_state != "provided" or uncertain_records
    known_issues = bool(anomaly_counts["repeated_identical_run_record"] or anomaly_counts["unexpected_occurrence_record"])
    for item in expected:
        runs = observed[item["id"]]
        complete = capture_state == "provided" and covers_complete(intervals, item["scheduled"], item["deadline"])
        incomplete |= not complete
        reasons = []
        summaries = []
        if not complete:
            reasons.append("start_window_coverage_incomplete")
        if capture_state != "provided":
            status = "unknown"
            reasons.append("capture_unavailable" if capture_state == "unavailable" else "capture_not_run")
            incomplete = True
        elif item["id"] in contradicted:
            status = "unknown"
            reasons.append("contradictory_observation")
            incomplete = True
        elif not runs:
            status = "missed" if complete else "not_observed"
            if status == "missed":
                reasons.append("no_record_in_declared_complete_start_window")
                known_issues = True
            else:
                reasons.append("no_record_in_incomplete_capture")
                incomplete = True
        elif len(runs) > 1:
            status = "multiple_observed_runs"
            reasons.append("distinct_run_ids_for_occurrence")
            known_issues = True
        else:
            status = "observed_" + runs[0]["status"]
        # Preserve positively correlated records even if another record is
        # contradictory. The occurrence-level status above remains unknown.
        for run in sorted(runs, key=lambda value: value["ordinal"]):
            in_window = item["scheduled"] <= run["started"] < item["deadline"]
            if not in_window:
                known_issues = True
                reasons.append("observed_start_outside_expected_window")
            if run["status"] in ("failed", "cancelled"):
                known_issues = True
            elif run["status"] == "running":
                # The start is observed; terminal outcome is not available.
                reasons.append("terminal_status_pending")
                incomplete = True
            run_status_counts[run["status"]] += 1
            summaries.append({"record": run["ordinal"], "status": run["status"], "within_start_window": in_window})
        statuses[status] += 1
        rows.append({"occurrence": item["ordinal"], "status": status,
                     "declared_complete_start_window": complete,
                     "reasons": sorted(set(reasons)), "observed_runs": summaries})
    record_findings.sort(key=lambda item: (item["record"], item["code"]))
    return {"schema_version": 1, "report_type": "scheduled_job_observation", "verification": "offline_unverified_input",
            "evaluation": "partial" if incomplete else "complete",
            "verdict": "issues_detected" if known_issues else "indeterminate" if incomplete else "no_declared_issues",
            "capture_state": capture_state, "expected_count": len(expected), "observed_record_count": len(records),
            "status_counts": dict(sorted(statuses.items())), "run_status_counts": dict(sorted(run_status_counts.items())),
            "record_anomaly_counts": dict(sorted(anomaly_counts.items())), "record_findings": record_findings,
            "occurrences": rows}


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B job_check.py < synthetic-start-observation.json")
        print("Compares supplied records only. Exit 0 means evaluated, not operational success.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        report = invalid_report("input_read_error")
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True))
    return 1 if report["evaluation"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
