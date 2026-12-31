"""Offline comparison of declared calendar recurrence with independent synthetic expected occurrences."""
from __future__ import annotations

from calendar import monthrange
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
import json
import re
import sys
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_BYTES = 1024 * 1024
MAX_SCHEDULES = 500
MAX_CASES = 500
MAX_JSON_DEPTH = 24
MAX_JSON_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
MIN_YEAR = 1900
MAX_YEAR = 2199
SEARCH_LIMITS = {"daily": 730, "monthly_day": 120, "yearly_month_day": 12}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
ZONE_SEGMENT = re.compile(r"[A-Za-z0-9_+-]{1,64}\Z")
UTC_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
LOCAL_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\Z")
CLOCK = re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2}\Z")
REJECTION_REASONS = {"ambiguous_local_time", "nonexistent_local_time", "invalid_calendar_date"}
OCCURRENCE_FIELDS = {"status", "utc", "local", "offset_seconds", "fold"}
UTC = timezone.utc


class InputIssue(ValueError):
    """Invalid or unsupported declaration, not a product failure."""


class BlockedIssue(ValueError):
    """Required local data unavailable; no recurrence verdict."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def exact(value: Any, fields: set[str], reason: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == fields, reason)
    return value


def integer(value: Any, low: int, high: int, reason: str) -> int:
    require(type(value) is int and low <= value <= high, reason)
    return value


def one_of(value: Any, choices: tuple[str, ...], reason: str) -> str:
    require(isinstance(value, str) and value in choices, reason)
    return value


def identifier(value: Any) -> str:
    require(isinstance(value, str) and ID.fullmatch(value) is not None, "invalid_identifier")
    return value


def zone_name(value: Any) -> str:
    require(isinstance(value, str) and 1 <= len(value) <= 128, "invalid_timezone_name")
    parts = value.split("/")
    require(value == "UTC" or (len(parts) >= 2 and len(parts) <= 5
            and parts[0] not in {"posix", "right"}
            and all(ZONE_SEGMENT.fullmatch(part) is not None for part in parts)), "invalid_timezone_name")
    return value


def date_stamp(value: Any, is_utc: bool) -> datetime:
    pattern = UTC_STAMP if is_utc else LOCAL_STAMP
    require(isinstance(value, str) and pattern.fullmatch(value) is not None, "invalid_timestamp")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ" if is_utc else "%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise InputIssue("invalid_timestamp") from exc
    require(MIN_YEAR <= parsed.year <= MAX_YEAR, "timestamp_year_out_of_domain")
    return parsed.replace(tzinfo=UTC) if is_utc else parsed


def local_clock(value: Any) -> time:
    require(isinstance(value, str) and CLOCK.fullmatch(value) is not None, "invalid_local_clock")
    try:
        return datetime.strptime(value, "%H:%M:%S").time()
    except ValueError as exc:
        raise InputIssue("invalid_local_clock") from exc


def validate_schedule(raw: Any) -> dict[str, Any]:
    schedule = exact(raw, {"schedule_id", "timezone", "rule", "policy", "search_periods"}, "invalid_schedule_fields")
    identifier(schedule["schedule_id"])
    zone_name(schedule["timezone"])
    rule = schedule["rule"]
    require(isinstance(rule, dict), "invalid_rule_fields")
    kind = one_of(rule.get("kind"), tuple(SEARCH_LIMITS), "unsupported_calendar_rule")
    fields = {"kind", "local_time"}
    if kind != "daily":
        fields.add("day")
    if kind == "yearly_month_day":
        fields.add("month")
    exact(rule, fields, "invalid_rule_fields")
    local_clock(rule["local_time"])
    if kind != "daily":
        integer(rule["day"], 1, 31, "calendar_day_out_of_domain")
    if kind == "yearly_month_day":
        month = integer(rule["month"], 1, 12, "calendar_month_out_of_domain")
        # A yearly date impossible even in a leap year is unsupported, not
        # an arbitrarily clamped or perpetually skipped obligation.
        require(rule["day"] <= monthrange(2000, month)[1], "impossible_yearly_date")
    policy = exact(schedule["policy"], {"anchor", "ambiguous", "nonexistent", "invalid_date"}, "invalid_policy_fields")
    one_of(policy["anchor"], ("strictly_after",), "unsupported_anchor_policy")
    one_of(policy["ambiguous"], ("earlier", "later", "reject"), "unsupported_ambiguity_policy")
    one_of(policy["nonexistent"], ("skip", "reject"), "unsupported_nonexistent_policy")
    one_of(policy["invalid_date"], ("skip", "last_day", "reject"), "unsupported_invalid_date_policy")
    integer(schedule["search_periods"], 1, SEARCH_LIMITS[kind], "search_period_limit")
    return schedule


def validate_expected(raw: Any) -> dict[str, Any]:
    require(isinstance(raw, dict), "invalid_expected_result")
    status = one_of(raw.get("status"), ("occurrence", "rejected", "no_occurrence_within_limit"), "unsupported_expected_status")
    if status == "rejected":
        exact(raw, {"status", "reason"}, "invalid_expected_result")
        require(isinstance(raw["reason"], str) and raw["reason"] in REJECTION_REASONS, "unsupported_expected_rejection")
    elif status == "no_occurrence_within_limit":
        exact(raw, {"status"}, "invalid_expected_result")
    else:
        exact(raw, OCCURRENCE_FIELDS, "invalid_expected_result")
        utc_value = date_stamp(raw["utc"], True)
        local_value = date_stamp(raw["local"], False)
        offset = integer(raw["offset_seconds"], -86_399, 86_399, "offset_out_of_domain")
        integer(raw["fold"], 0, 1, "invalid_fold")
        require(utc_value.replace(tzinfo=None) + timedelta(seconds=offset) == local_value,
                "inconsistent_expected_local_utc")
    return raw


def load_zone(name: str) -> ZoneInfo:
    # Only local ZoneInfo data is consulted. Never obtain timezone data from
    # a network or choose a substitute zone implicitly.
    zone_name(name)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, OSError, ValueError) as exc:
        raise BlockedIssue("timezone_data_unavailable") from exc


def candidate_dates(anchor: date, rule: dict[str, Any], policy: dict[str, Any], limit: int):
    kind = rule["kind"]
    for step in range(limit):
        if kind == "daily":
            day = anchor + timedelta(days=step)
            require(MIN_YEAR <= day.year <= MAX_YEAR, "calendar_search_out_of_domain")
            yield day
            continue
        if kind == "monthly_day":
            month_index = anchor.year * 12 + anchor.month - 1 + step
            year, month_zero = divmod(month_index, 12)
            month = month_zero + 1
        else:
            year, month = anchor.year + step, rule["month"]
            if step == 0 and month < anchor.month:
                # This year's nominal target month is already in the past;
                # do not reject an invalid date in that elapsed month.
                continue
        require(MIN_YEAR <= year <= MAX_YEAR, "calendar_search_out_of_domain")
        last = monthrange(year, month)[1]
        if rule["day"] <= last:
            yield date(year, month, rule["day"])
        elif policy["invalid_date"] == "last_day":
            yield date(year, month, last)
        elif policy["invalid_date"] == "reject":
            # Explicit policy from the anchor's current calendar period,
            # not a heuristic about an impossible date's location in time.
            yield "invalid_calendar_date"
        # 'skip' consumes this nominal calendar period without occurrence.


def valid_instants(naive: datetime, zone: ZoneInfo) -> list[datetime]:
    candidates: set[datetime] = set()
    for fold in (0, 1):
        candidate = naive.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        returned = candidate.astimezone(zone)
        if returned.replace(tzinfo=None) == naive:
            candidates.add(candidate)
    return sorted(candidates)


def utc_text(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def next_occurrence(schedule: dict[str, Any], anchor_utc: datetime) -> dict[str, Any]:
    """Compute a proposal only; no clock reading, timers, cron, or task execution."""
    validate_schedule(schedule)
    require(anchor_utc.tzinfo is UTC and MIN_YEAR <= anchor_utc.year <= MAX_YEAR,
            "anchor_out_of_domain")
    zone = load_zone(schedule["timezone"])
    anchor_local = anchor_utc.astimezone(zone)
    require(MIN_YEAR <= anchor_local.year <= MAX_YEAR, "anchor_local_year_out_of_domain")
    policy, rule = schedule["policy"], schedule["rule"]
    clock = local_clock(rule["local_time"])
    local_anchor_naive = anchor_local.replace(tzinfo=None)
    for day in candidate_dates(anchor_local.date(), rule, policy, schedule["search_periods"]):
        if day == "invalid_calendar_date":
            return {"status": "rejected", "reason": day}
        # A year/month anchor may be later than that period's nominal date;
        # skip genuine past times even when they would be nonexistent.
        naive = datetime.combine(day, clock)
        instants = valid_instants(naive, zone)
        if not instants:
            if naive > local_anchor_naive and policy["nonexistent"] == "reject":
                return {"status": "rejected", "reason": "nonexistent_local_time"}
            continue
        if len(instants) == 2:
            if policy["ambiguous"] == "reject":
                if any(value > anchor_utc for value in instants):
                    return {"status": "rejected", "reason": "ambiguous_local_time"}
                continue
            candidate = instants[0] if policy["ambiguous"] == "earlier" else instants[-1]
        else:
            candidate = instants[0]
        if candidate <= anchor_utc:
            continue
        require(MIN_YEAR <= candidate.year <= MAX_YEAR, "calendar_search_out_of_domain")
        local = candidate.astimezone(zone)
        offset = local.utcoffset()
        require(offset is not None, "unknown_timezone_offset")
        return {"status": "occurrence", "utc": utc_text(candidate),
                "local": local.strftime("%Y-%m-%dT%H:%M:%S"),
                "offset_seconds": offset.days * 86_400 + offset.seconds,
                "fold": local.fold}
    return {"status": "no_occurrence_within_limit"}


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


def parse(data: bytes) -> tuple[dict[str, dict[str, Any]], list[Any]]:
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                         parse_int=bounded_integer, parse_float=reject_noninteger, parse_constant=reject_noninteger)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from exc
    pending = [(raw, 1)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        require(depth <= MAX_JSON_DEPTH and count <= MAX_JSON_VALUES, "input_structure_limit")
        if isinstance(value, dict):
            pending.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            pending.extend((child, depth + 1) for child in value)
    top = exact(raw, {"schema_version", "schedules", "cases"}, "invalid_manifest_fields")
    require(type(top["schema_version"]) is int and top["schema_version"] == 1, "unsupported_manifest_version")
    schedules, cases = top["schedules"], top["cases"]
    require(isinstance(schedules, list) and 1 <= len(schedules) <= MAX_SCHEDULES, "schedule_count_limit")
    require(isinstance(cases, list) and 1 <= len(cases) <= MAX_CASES, "case_count_limit")
    index = {}
    for raw_schedule in schedules:
        schedule = validate_schedule(raw_schedule)
        sid = schedule["schedule_id"]
        require(sid not in index, "duplicate_schedule_id")
        index[sid] = schedule
    valid_ids = [case["case_id"] for case in cases if isinstance(case, dict) and
                 isinstance(case.get("case_id"), str) and ID.fullmatch(case["case_id"]) is not None]
    require(len(valid_ids) == len(set(valid_ids)), "duplicate_case_id")
    return index, cases


def invalid_report(reason: str) -> dict[str, Any]:
    return {"schema_version": 1, "report_type": "synthetic_calendar_reference", "verification": "offline_unverified_input",
            "evaluation": "invalid_input", "verdict": "indeterminate", "reason_code": reason}


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        schedules, cases = parse(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    findings = []
    counts: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    for ordinal, raw in enumerate(cases, 1):
        try:
            case = exact(raw, {"case_id", "schedule_id", "anchor_utc", "expected"}, "invalid_case_fields")
            identifier(case["case_id"])
            sid = identifier(case["schedule_id"])
            require(sid in schedules, "unknown_schedule_id")
            anchor = date_stamp(case["anchor_utc"], True)
            expected = validate_expected(case["expected"])
            if expected["status"] == "occurrence":
                require(date_stamp(expected["utc"], True) > anchor, "expected_occurrence_not_after_anchor")
            actual = next_occurrence(schedules[sid], anchor)
        except (InputIssue, BlockedIssue) as exc:
            verdict = "blocked" if isinstance(exc, BlockedIssue) else "indeterminate"
            counts[verdict] += 1
            reasons[str(exc)] += 1
            findings.append({"case": ordinal, "verdict": verdict, "codes": [str(exc)]})
            continue
        if expected["status"] != actual["status"]:
            codes = ["occurrence_status_mismatch"]
        elif actual["status"] == "rejected":
            codes = ["rejection_reason_mismatch"] if expected["reason"] != actual["reason"] else []
        elif actual["status"] == "occurrence":
            codes = [field + "_mismatch" for field in sorted(OCCURRENCE_FIELDS - {"status"})
                     if actual[field] != expected[field]]
        else:
            codes = []
        if codes:
            counts["fail"] += 1
            reasons.update(codes)
            findings.append({"case": ordinal, "verdict": "fail", "codes": codes})
        else:
            counts["pass"] += 1
    incomplete = bool(counts["indeterminate"] or counts["blocked"])
    return {"schema_version": 1, "report_type": "synthetic_calendar_reference", "verification": "offline_unverified_input",
            "evaluation": "partial" if incomplete else "complete", "verdict": "fail" if counts["fail"] else
            "indeterminate" if incomplete else "pass", "case_count": len(cases),
            "case_counts": {name: counts[name] for name in ("pass", "fail", "indeterminate", "blocked")},
            "reason_counts": dict(sorted(reasons.items())), "findings": findings}


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B calendar_check.py < synthetic-calendar-manifest.json")
        print("Reads local ZoneInfo data only; exit 0 means evaluated, not a release gate.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        result = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        result = invalid_report("input_read_error")
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True))
    return 1 if result["evaluation"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
