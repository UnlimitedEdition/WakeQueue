"""Evaluate a declared, bounded responsive-measurement matrix offline."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
import re
import sys
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 16
MAX_CASES = 256
MAX_ELEMENTS_PER_CASE = 128
MAX_TOTAL_ELEMENTS = 20_000
MAX_DETAILS = 1_000
MIN_WIDTH = 320
MAX_WIDTH = 3_840
MIN_HEIGHT = 200
MAX_HEIGHT = 4_320
MAX_MEASUREMENT = 100_000  # CSS pixels; internal arithmetic is integer hundredths.
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
FIXED_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*)\.[0-9]{1,2}")

ISSUES = (
    "document_overflow",
    "primary_hidden",
    "primary_zero_area",
    "primary_outside_viewport",
    "primary_clipped",
    "primary_obstructed",
    "touch_target_too_narrow",
    "touch_target_too_short",
    "unexpected_internal_overflow",
    "sticky_overlap",
)
UNKNOWN = (
    "case_missing",
    "case_blocked",
    "case_not_run",
    "viewport_unconfirmed",
    "viewport_mismatch",
    "document_measurement_missing",
    "document_measurement_inconsistent",
    "primary_measurement_missing",
    "primary_visibility_unknown",
    "primary_rectangle_unknown",
    "primary_clipping_unknown",
    "primary_obstruction_unknown",
    "touch_measurement_missing",
    "touch_target_missing",
    "touch_width_unknown",
    "touch_height_unknown",
    "scroll_measurement_missing",
    "scroll_container_missing",
    "scroll_dimensions_unknown",
    "scroll_dimensions_inconsistent",
    "scroll_classification_unknown",
    "sticky_overlap_unknown",
)
INFO = ("intentional_internal_scroll",)
CATEGORIES = ISSUES + UNKNOWN + INFO

KEYS = {"route_id", "state_id", "width_px", "height_px"}
EXPECTED_FIELDS = KEYS | {"required", "primary_action_required", "touch_target_count", "scroll_container_count"}
MEASUREMENTS = {
    "viewport_width_px", "viewport_height_px", "document_client_width_px",
    "document_scroll_width_px", "primary_action", "touch_targets",
    "scroll_containers", "sticky_overlap",
}
OBSERVED_FIELDS = KEYS | MEASUREMENTS | {"capture"}


class InputIssue(ValueError):
    """Fixed, program-owned input code; no raw input or parser text."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def fields(value: Any, expected: set[str]) -> dict[str, Any]:
    require(type(value) is dict and set(value) == expected, "invalid_fields")
    return value


def strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_int(token: str) -> int:
    require(len(token.lstrip("-")) <= 20, "integer_literal_limit")
    return int(token)


def fixed_decimal(token: str) -> Decimal:
    require(len(token) <= 20 and FIXED_DECIMAL.fullmatch(token) is not None,
            "unsupported_decimal_literal")
    return Decimal(token)


def reject_constant(_: str) -> None:
    raise InputIssue("malformed_json")


def check_depth(source: str) -> None:
    depth = 0
    escaped = quoted = False
    for char in source:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            require(depth <= MAX_DEPTH, "json_depth_limit")
        elif char in "]}":
            depth -= 1


def identifier(value: Any) -> str:
    require(isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None and ".." not in value,
            "invalid_identifier")
    return value


def integer(value: Any, minimum: int, maximum: int, code: str) -> int:
    require(type(value) is int and minimum <= value <= maximum, code)
    return value


def boolean(value: Any, *, nullable: bool = False) -> bool | None:
    require(type(value) is bool or (nullable and value is None), "invalid_boolean")
    return value


def px(value: Any, *, minimum: int = 0, maximum: int = MAX_MEASUREMENT, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    require(type(value) in (int, Decimal) and minimum <= value <= maximum, "invalid_measurement")
    # Convert to exact integer hundredths without the ambient Decimal
    # context's precision or rounding mode.
    if type(value) is int:
        return value * 100
    numerator, denominator = value.as_integer_ratio()
    scaled = numerator * 100
    require(scaled % denominator == 0, "invalid_measurement_precision")
    return scaled // denominator


@dataclass(frozen=True)
class Policy:
    document_tolerance: int
    primary_tolerance: int
    touch_width: int
    touch_height: int


@dataclass(frozen=True)
class Expected:
    ordinal: int
    key: tuple[str, str, int, int]
    required: bool
    primary: bool
    touch_count: int
    scroll_count: int


@dataclass(frozen=True)
class Manifest:
    source: str
    policy: Policy
    expected: tuple[Expected, ...]
    observed: dict[tuple[str, str, int, int], dict[str, Any]]


def case_key(value: dict[str, Any]) -> tuple[str, str, int, int]:
    return (
        identifier(value["route_id"]), identifier(value["state_id"]),
        integer(value["width_px"], MIN_WIDTH, MAX_WIDTH, "width_outside_contract"),
        integer(value["height_px"], MIN_HEIGHT, MAX_HEIGHT, "height_outside_contract"),
    )


def element_list(value: Any, count: int, *, scroll: bool) -> list[dict[str, Any]] | None:
    if value is None:
        return None
    require(type(value) is list and len(value) <= count, "invalid_element_count")
    result = []
    seen = set()
    for item in value:
        expected = {"ordinal", "kind", "client_width_px", "scroll_width_px"} if scroll else {
            "ordinal", "width_px", "height_px"
        }
        entry = fields(item, expected)
        ordinal = integer(entry["ordinal"], 1, count, "unexpected_element_ordinal")
        require(ordinal not in seen, "duplicate_element_ordinal")
        seen.add(ordinal)
        if scroll:
            require(entry["kind"] in ("intentional", "unintentional", "unknown"), "invalid_container_kind")
            result.append({
                "ordinal": ordinal, "kind": entry["kind"],
                "client_width": px(entry["client_width_px"], nullable=True),
                "scroll_width": px(entry["scroll_width_px"], nullable=True),
            })
        else:
            result.append({
                "ordinal": ordinal,
                "width": px(entry["width_px"], nullable=True),
                "height": px(entry["height_px"], nullable=True),
            })
    return result


def primary_value(value: Any, expected: bool) -> dict[str, Any] | None:
    if value is None:
        return None
    require(expected, "unexpected_primary_measurement")
    item = fields(value, {"visible", "clipped", "obstructed", "rectangle"})
    rect = item["rectangle"]
    if rect is not None:
        box = fields(rect, {"x_px", "y_px", "width_px", "height_px"})
        rect = (
            px(box["x_px"], minimum=-MAX_MEASUREMENT),
            px(box["y_px"], minimum=-MAX_MEASUREMENT),
            px(box["width_px"]), px(box["height_px"]),
        )
    return {
        "visible": boolean(item["visible"], nullable=True),
        "clipped": boolean(item["clipped"], nullable=True),
        "obstructed": boolean(item["obstructed"], nullable=True),
        "rectangle": rect,
    }


def observed_viewport(value: Any) -> int | None:
    return None if value is None else integer(value, 0, 10_000, "invalid_observed_viewport")


def parse_manifest(data: bytes) -> Manifest:
    require(isinstance(data, bytes) and len(data) <= MAX_BYTES, "input_size_limit")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise InputIssue("invalid_utf8") from exc
    check_depth(text)
    try:
        parsed = json.loads(text, object_pairs_hook=strict_object, parse_int=bounded_int,
                            parse_float=fixed_decimal, parse_constant=reject_constant)
    except InputIssue:
        raise
    except (ValueError, OverflowError, RecursionError) as exc:
        raise InputIssue("malformed_json") from exc
    top = fields(parsed, {"schema_version", "source", "policy", "expected", "observations"})
    require(type(top["schema_version"]) is int, "invalid_schema_version")
    require(top["schema_version"] == 1, "unsupported_schema_version")
    require(top["source"] in ("synthetic", "recorded_declaration"), "invalid_source")
    p = fields(top["policy"], {
        "document_overflow_tolerance_px", "primary_clip_tolerance_px",
        "minimum_touch_width_px", "minimum_touch_height_px",
    })
    policy = Policy(px(p["document_overflow_tolerance_px"], maximum=8),
                    px(p["primary_clip_tolerance_px"], maximum=8),
                    px(p["minimum_touch_width_px"], minimum=1, maximum=128),
                    px(p["minimum_touch_height_px"], minimum=1, maximum=128))
    expected_list = top["expected"]
    require(type(expected_list) is list and 1 <= len(expected_list) <= MAX_CASES, "expected_case_count_limit")
    expected: list[Expected] = []
    by_key: dict[tuple[str, str, int, int], Expected] = {}
    total_elements = 0
    for ordinal, value in enumerate(expected_list, 1):
        item = fields(value, EXPECTED_FIELDS)
        key = case_key(item)
        require(key not in by_key, "duplicate_expected_case")
        touch_count = integer(item["touch_target_count"], 0, MAX_ELEMENTS_PER_CASE, "element_count_limit")
        scroll_count = integer(item["scroll_container_count"], 0, MAX_ELEMENTS_PER_CASE, "element_count_limit")
        total_elements += touch_count + scroll_count
        require(total_elements <= MAX_TOTAL_ELEMENTS, "total_element_limit")
        case = Expected(ordinal, key, boolean(item["required"]), boolean(item["primary_action_required"]),
                        touch_count, scroll_count)
        expected.append(case)
        by_key[key] = case
    require(any(case.required for case in expected), "no_required_cases")

    observed: dict[tuple[str, str, int, int], dict[str, Any]] = {}
    observations = top["observations"]
    require(type(observations) is list and len(observations) <= MAX_CASES, "observation_count_limit")
    for value in observations:
        item = fields(value, OBSERVED_FIELDS)
        key = case_key(item)
        require(key in by_key, "unexpected_observed_case")
        require(key not in observed, "duplicate_observed_case")
        capture = item["capture"]
        require(capture in ("recorded", "blocked", "not_run"), "invalid_capture_state")
        if capture != "recorded":
            require(all(item[name] is None for name in MEASUREMENTS), "unexecuted_capture_has_measurements")
            observed[key] = {"capture": capture}
            continue
        case = by_key[key]
        observed[key] = {
            "capture": capture,
            "viewport_width": observed_viewport(item["viewport_width_px"]),
            "viewport_height": observed_viewport(item["viewport_height_px"]),
            "document_client": px(item["document_client_width_px"], nullable=True),
            "document_scroll": px(item["document_scroll_width_px"], nullable=True),
            "primary": primary_value(item["primary_action"], case.primary),
            "touch": element_list(item["touch_targets"], case.touch_count, scroll=False),
            "scroll": element_list(item["scroll_containers"], case.scroll_count, scroll=True),
            "sticky": boolean(item["sticky_overlap"], nullable=True),
        }
    return Manifest(top["source"], policy, tuple(expected), observed)


class Findings:
    def __init__(self):
        self.counts = dict.fromkeys(CATEGORIES, 0)
        self.details: list[dict[str, Any]] = []
        self.case_counts = [0, 0, 0]  # issue, unknown, info for current case

    def start_case(self) -> None:
        self.case_counts = [0, 0, 0]

    def add(self, category: str, ordinal: int, *, element: int | None = None,
            magnitude: int | None = None) -> None:
        self.counts[category] += 1
        self.case_counts[0 if category in ISSUES else 1 if category in UNKNOWN else 2] += 1
        if len(self.details) >= MAX_DETAILS:
            return
        row = {"category": category, "case": ordinal}
        if element is not None:
            row["element"] = element
        if magnitude is not None:
            row["difference_hundredths_px"] = magnitude
        self.details.append(row)


def evaluate_case(case: Expected, observation: dict[str, Any] | None, policy: Policy,
                  findings: Findings) -> tuple[str, bool | None]:
    findings.start_case()
    ordinal = case.ordinal

    def add(code: str, *, element: int | None = None, magnitude: int | None = None) -> None:
        findings.add(code, ordinal, element=element, magnitude=magnitude)

    if observation is None:
        add("case_missing")
        return "missing", None
    capture = observation["capture"]
    if capture in ("blocked", "not_run"):
        add("case_blocked" if capture == "blocked" else "case_not_run")
        return capture, None
    vw, vh = observation["viewport_width"], observation["viewport_height"]
    requested_width, requested_height = case.key[2:]
    if vw is None or vh is None:
        add("viewport_unconfirmed")
        return capture, None
    if (vw, vh) != (requested_width, requested_height):
        # Measurements for a different viewport do not establish a finding
        # about the requested case, regardless of their reported values.
        add("viewport_mismatch")
        return capture, False

    doc_client, doc_scroll = observation["document_client"], observation["document_scroll"]
    if doc_client is None or doc_scroll is None:
        add("document_measurement_missing")
    elif doc_client <= 0 or doc_client > vw * 100 or doc_scroll < doc_client:
        add("document_measurement_inconsistent")
    elif doc_scroll - doc_client > policy.document_tolerance:
        add("document_overflow", magnitude=doc_scroll - doc_client)

    if case.primary:
        primary = observation["primary"]
        if primary is None:
            add("primary_measurement_missing")
        else:
            for field, unknown_code, issue_code, undesirable in (
                ("visible", "primary_visibility_unknown", "primary_hidden", False),
                ("clipped", "primary_clipping_unknown", "primary_clipped", True),
                ("obstructed", "primary_obstruction_unknown", "primary_obstructed", True),
            ):
                if primary[field] is None:
                    add(unknown_code)
                elif primary[field] is undesirable:
                    add(issue_code)
            rect = primary["rectangle"]
            if rect is None:
                add("primary_rectangle_unknown")
            else:
                x, y, width, height = rect
                if width == 0 or height == 0:
                    add("primary_zero_area")
                tolerance = policy.primary_tolerance
                if (x < -tolerance or y < -tolerance or x + width > vw * 100 + tolerance
                        or y + height > vh * 100 + tolerance):
                    add("primary_outside_viewport")

    if case.touch_count:
        touch = observation["touch"]
        if touch is None:
            add("touch_measurement_missing")
        else:
            targets = {item["ordinal"]: item for item in touch}
            for target in range(1, case.touch_count + 1):
                item = targets.get(target)
                if item is None:
                    add("touch_target_missing", element=target)
                    continue
                for dim, minimum, unknown_code, issue_code in (
                    ("width", policy.touch_width, "touch_width_unknown", "touch_target_too_narrow"),
                    ("height", policy.touch_height, "touch_height_unknown", "touch_target_too_short"),
                ):
                    observed = item[dim]
                    if observed is None:
                        add(unknown_code, element=target)
                    elif observed < minimum:
                        add(issue_code, element=target, magnitude=minimum - observed)

    if case.scroll_count:
        scroll = observation["scroll"]
        if scroll is None:
            add("scroll_measurement_missing")
        else:
            containers = {item["ordinal"]: item for item in scroll}
            for container in range(1, case.scroll_count + 1):
                item = containers.get(container)
                if item is None:
                    add("scroll_container_missing", element=container)
                    continue
                current, full = item["client_width"], item["scroll_width"]
                if item["kind"] == "unknown":
                    add("scroll_classification_unknown", element=container)
                if current is None or full is None:
                    add("scroll_dimensions_unknown", element=container)
                elif current <= 0 or full < current:
                    add("scroll_dimensions_inconsistent", element=container)
                elif full - current > policy.document_tolerance:
                    if item["kind"] == "intentional":
                        add("intentional_internal_scroll", element=container, magnitude=full - current)
                    elif item["kind"] == "unintentional":
                        add("unexpected_internal_overflow", element=container, magnitude=full - current)

    if observation["sticky"] is None:
        add("sticky_overlap_unknown")
    elif observation["sticky"]:
        add("sticky_overlap")
    return capture, True


def invalid_report(code: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "responsive_snapshot_matrix",
        "verification": "unverified_input",
        "gate": "indeterminate",
        "evaluation": "unsupported_input" if code == "unsupported_schema_version" else "invalid_input",
        "verdict": "indeterminate",
        "reason_code": code,
    }


def verdict(counts: dict[str, int]) -> str:
    return "fail" if counts["fail"] else "indeterminate" if counts["indeterminate"] else "pass"


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        manifest = parse_manifest(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    findings = Findings()
    summaries = []
    required_counts = {"pass": 0, "fail": 0, "indeterminate": 0}
    advisory_counts = required_counts.copy()
    width_counts = {}
    any_unknown = False
    for case in manifest.expected:
        capture, viewport_matches = evaluate_case(case, manifest.observed.get(case.key), manifest.policy, findings)
        issue_count, unknown_count, info_count = findings.case_counts
        any_unknown |= unknown_count > 0
        outcome = "fail" if issue_count else "indeterminate" if unknown_count else "pass"
        counters = required_counts if case.required else advisory_counts
        counters[outcome] += 1
        width = case.key[2]
        widths = width_counts.setdefault(width, {
            "expected": 0, "recorded_declarations": 0, "correlated_viewport_records": 0,
            "pass": 0, "fail": 0, "indeterminate": 0,
        })
        widths["expected"] += 1
        widths["recorded_declarations"] += int(capture == "recorded")
        widths["correlated_viewport_records"] += int(viewport_matches is True)
        widths[outcome] += 1
        summaries.append({
            "case": case.ordinal, "required": case.required, "width_px": width, "height_px": case.key[3],
            "capture": capture, "viewport_matches_expected": viewport_matches, "verdict": outcome, "issue_count": issue_count,
            "unknown_count": unknown_count, "informational_count": info_count,
            "primary_action_declared": case.primary, "declared_touch_targets": case.touch_count,
            "declared_scroll_containers": case.scroll_count,
        })
    outcomes = {key: required_counts[key] + advisory_counts[key] for key in required_counts}
    return {
        "schema_version": 1, "report_type": "responsive_snapshot_matrix",
        "source_reported": manifest.source, "verification": "unverified_input", "gate": "indeterminate",
        "evaluation": "partial" if any_unknown else "complete", "verdict": verdict(outcomes),
        "required_verdict": verdict(required_counts),
        "expected_cases": len(manifest.expected), "observed_case_records": len(manifest.observed),
        "required_counts": required_counts, "advisory_counts": advisory_counts,
        "widths": [{"width_px": width, **width_counts[width]} for width in sorted(width_counts)],
        "case_summaries": summaries, "counts": findings.counts, "findings": findings.details,
        "findings_omitted": sum(findings.counts.values()) - len(findings.details),
    }


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B responsive_check.py < local-manifest.json")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        report = invalid_report("input_read_error")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
    return 1 if report["evaluation"] in {"invalid_input", "unsupported_input"} else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
