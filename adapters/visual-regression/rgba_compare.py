"""Compare bounded RGBA byte grids; no actual browser or image collection."""
from __future__ import annotations

import base64
import binascii
from collections import Counter
from dataclasses import dataclass
import json
import re
import sys
from typing import Any

MAX_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 16
MAX_VALUES = 150_000
MAX_CASES = 128
MAX_GRID_WIDTH = 256
MAX_GRID_HEIGHT = 256
MAX_EXPECTED_PIXELS = 250_000
MAX_CAPTURED_PIXELS = 500_000
MAX_MASKS = 64
PPM = 1_000_000
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
IDENTITY_FIELDS = (
    "route_id", "state_id", "config_id", "viewport_width_css_px",
    "viewport_height_css_px", "grid_width_px", "grid_height_px",
)
ISSUE_CODES = (
    "mask_fraction_exceeds_threshold", "changed_fraction_exceeds_threshold",
    "maximum_absolute_delta_exceeds_threshold",
)
UNKNOWN_CODES = (
    "baseline_missing", "baseline_blocked", "baseline_not_run", "baseline_identity_mismatch",
    "candidate_missing", "candidate_blocked", "candidate_not_run", "candidate_identity_mismatch",
    "no_comparable_pixels",
)


class InputIssue(ValueError):
    """Fixed program-owned error code, never an input value."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def fields(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, reason)
    return value


def enum(value: Any, allowed: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in allowed, reason)
    return value


def integer(value: Any, minimum: int, maximum: int, reason: str) -> int:
    require(type(value) is int and minimum <= value <= maximum, reason)
    return value


def bounded_list(value: Any, maximum: int, reason: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, reason)
    return value


def identifier(value: Any) -> str:
    require(type(value) is str and IDENTIFIER.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_identifier")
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


@dataclass(frozen=True)
class CaptureIdentity:
    route_id: str
    state_id: str
    config_id: str
    viewport_width_css_px: int
    viewport_height_css_px: int
    grid_width_px: int
    grid_height_px: int

    @property
    def pixels(self) -> int:
        return self.grid_width_px * self.grid_height_px


@dataclass(frozen=True)
class Threshold:
    channel_tolerance: int
    max_changed_ppm: int
    max_masked_ppm: int
    max_absolute_channel_delta: int | None


@dataclass(frozen=True)
class Mask:
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class Expected:
    ordinal: int
    key: str
    required: bool
    identity: CaptureIdentity
    threshold: Threshold
    masks: tuple[Mask, ...]


@dataclass(frozen=True)
class Capture:
    status: str
    identity: CaptureIdentity | None
    pixels: bytes | None


@dataclass(frozen=True)
class Manifest:
    source: str
    expected: tuple[Expected, ...]
    observations: dict[str, tuple[Capture, Capture]]


def identity(value: Any) -> CaptureIdentity:
    row = fields(value, set(IDENTITY_FIELDS), "invalid_identity_fields")
    return CaptureIdentity(
        identifier(row["route_id"]), identifier(row["state_id"]), identifier(row["config_id"]),
        integer(row["viewport_width_css_px"], 1, 3840, "invalid_viewport_width"),
        integer(row["viewport_height_css_px"], 1, 4320, "invalid_viewport_height"),
        integer(row["grid_width_px"], 1, MAX_GRID_WIDTH, "invalid_grid_width"),
        integer(row["grid_height_px"], 1, MAX_GRID_HEIGHT, "invalid_grid_height"),
    )


def thresholds(value: Any) -> Threshold:
    row = fields(value, {"channel_tolerance", "max_changed_ppm", "max_masked_ppm",
                         "max_absolute_channel_delta"}, "invalid_threshold_fields")
    maximum = row["max_absolute_channel_delta"]
    if maximum is not None:
        maximum = integer(maximum, 0, 255, "invalid_absolute_delta_threshold")
    return Threshold(
        integer(row["channel_tolerance"], 0, 255, "invalid_channel_tolerance"),
        integer(row["max_changed_ppm"], 0, PPM, "invalid_changed_fraction_threshold"),
        integer(row["max_masked_ppm"], 0, PPM, "invalid_masked_fraction_threshold"),
        maximum,
    )


def masks(value: Any, expected: CaptureIdentity) -> tuple[Mask, ...]:
    result: list[Mask] = []
    seen: set[Mask] = set()
    for item in bounded_list(value, MAX_MASKS, "mask_count_limit"):
        row = fields(item, {"x", "y", "width", "height"}, "invalid_mask_fields")
        rectangle = Mask(
            integer(row["x"], 0, expected.grid_width_px - 1, "mask_outside_grid"),
            integer(row["y"], 0, expected.grid_height_px - 1, "mask_outside_grid"),
            integer(row["width"], 1, expected.grid_width_px, "invalid_mask_width"),
            integer(row["height"], 1, expected.grid_height_px, "invalid_mask_height"),
        )
        require(rectangle.x + rectangle.width <= expected.grid_width_px
                and rectangle.y + rectangle.height <= expected.grid_height_px, "mask_outside_grid")
        require(rectangle not in seen, "duplicate_mask_rectangle")
        seen.add(rectangle)
        result.append(rectangle)
    return tuple(result)


def rgba_bytes(value: Any, pixel_count: int) -> bytes:
    size = pixel_count * 4
    encoded_length = 4 * ((size + 2) // 3)
    require(type(value) is str and len(value) == encoded_length, "invalid_rgba_encoded_length")
    try:
        encoded = value.encode("ascii")
        decoded = base64.b64decode(encoded, validate=True)
    except (UnicodeError, binascii.Error, ValueError) as exc:
        raise InputIssue("invalid_rgba_base64") from exc
    require(len(decoded) == size, "invalid_rgba_decoded_length")
    require(base64.b64encode(decoded) == encoded, "noncanonical_rgba_base64")
    return decoded


def capture(value: Any) -> Capture:
    if value is None:
        return Capture("missing", None, None)
    row = fields(value, {"capture", "identity", "rgba_base64"}, "invalid_capture_fields")
    status = enum(row["capture"], ("recorded", "blocked", "not_run"), "invalid_capture_status")
    if status != "recorded":
        require(row["identity"] is None and row["rgba_base64"] is None,
                "uncaptured_record_has_pixels_or_identity")
        return Capture(status, None, None)
    declared_identity = identity(row["identity"])
    return Capture(status, declared_identity, rgba_bytes(row["rgba_base64"], declared_identity.pixels))


def validate(raw: Any) -> Manifest:
    root = fields(raw, {"schema_version", "source", "expected", "observations"}, "invalid_manifest_fields")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1, "unsupported_schema_version")
    source = enum(root["source"], ("synthetic", "recorded_declaration"), "unsupported_source")
    expected: list[Expected] = []
    seen: set[str] = set()
    expected_pixels = 0
    for ordinal, value in enumerate(bounded_list(root["expected"], MAX_CASES, "expected_count_limit"), 1):
        row = fields(value, {"case_id", "required", "identity", "threshold", "masks"}, "invalid_expected_fields")
        key = identifier(row["case_id"])
        require(key not in seen, "duplicate_expected_case")
        seen.add(key)
        require(type(row["required"]) is bool, "invalid_required")
        declared_identity = identity(row["identity"])
        expected_pixels += declared_identity.pixels
        require(expected_pixels <= MAX_EXPECTED_PIXELS, "total_expected_pixel_limit")
        expected.append(Expected(ordinal, key, row["required"], declared_identity,
                                 thresholds(row["threshold"]), masks(row["masks"], declared_identity)))
    require(any(case.required for case in expected), "required_case_missing")
    observations: dict[str, tuple[Capture, Capture]] = {}
    captured_pixels = 0
    for value in bounded_list(root["observations"], MAX_CASES, "observation_count_limit"):
        row = fields(value, {"case_id", "baseline", "candidate"}, "invalid_observation_fields")
        key = identifier(row["case_id"])
        require(key in seen, "unexpected_observation_case")
        require(key not in observations, "duplicate_observation_case")
        baseline, candidate = capture(row["baseline"]), capture(row["candidate"])
        captured_pixels += sum(item.identity.pixels for item in (baseline, candidate) if item.identity is not None)
        require(captured_pixels <= MAX_CAPTURED_PIXELS, "total_captured_pixel_limit")
        observations[key] = (baseline, candidate)
    return Manifest(source, tuple(expected), observations)


def mask_grid(expected: Expected) -> bytearray:
    width = expected.identity.grid_width_px
    excluded = bytearray(expected.identity.pixels)
    for rectangle in expected.masks:
        segment = b"\x01" * rectangle.width
        for y in range(rectangle.y, rectangle.y + rectangle.height):
            start = y * width + rectangle.x
            excluded[start:start + rectangle.width] = segment
    return excluded


def mismatch_fields(expected: CaptureIdentity, observed: CaptureIdentity) -> list[str]:
    return [field for field in IDENTITY_FIELDS if getattr(expected, field) != getattr(observed, field)]


def compare(baseline: bytes, candidate: bytes, excluded: bytearray, tolerance: int) -> dict[str, Any]:
    changed = 0
    max_channels = [0, 0, 0, 0]
    comparable = 0
    for position, mask in enumerate(excluded):
        if mask:
            continue
        comparable += 1
        offset = position * 4
        pixel_delta = 0
        for channel in range(4):
            difference = abs(baseline[offset + channel] - candidate[offset + channel])
            max_channels[channel] = max(max_channels[channel], difference)
            pixel_delta = max(pixel_delta, difference)
        if pixel_delta > tolerance:
            changed += 1
    return {
        "comparable_pixels": comparable,
        "changed_pixels": changed,
        "changed_fraction_ppm_floor": changed * PPM // comparable,
        "max_absolute_channel_delta": max(max_channels),
        "max_channel_deltas_rgba": max_channels,
    }


def verdict(issues: int, unknowns: int) -> str:
    return "fail" if issues else "indeterminate" if unknowns else "pass"


def report_base() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "declared_rgba_comparison",
        "verification": "unverified_input",
        "gate": "indeterminate",
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    required_issues = required_unknowns = 0
    missing = Capture("missing", None, None)

    for case in manifest.expected:
        findings: list[str] = []
        excluded = mask_grid(case)
        masked = sum(excluded)
        pixels = case.identity.pixels
        unmasked = pixels - masked
        policy = case.threshold
        if masked * PPM > policy.max_masked_ppm * pixels:
            findings.append("mask_fraction_exceeds_threshold")
        if unmasked == 0:
            findings.append("no_comparable_pixels")
        baseline, candidate = manifest.observations.get(case.key, (missing, missing))
        capture_report: dict[str, Any] = {}
        ready = True
        for role, item in (("baseline", baseline), ("candidate", candidate)):
            mismatches: list[str] = []
            if item.status != "recorded":
                findings.append(role + "_" + item.status)
                ready = False
            else:
                mismatches = mismatch_fields(case.identity, item.identity)
                if mismatches:
                    findings.append(role + "_identity_mismatch")
                    ready = False
            capture_report[role] = {"capture": item.status, "identity_match":
                                    None if item.status != "recorded" else not mismatches,
                                    "mismatch_fields": mismatches}
        comparison = None
        if ready and unmasked != 0:
            comparison = compare(baseline.pixels, candidate.pixels, excluded, policy.channel_tolerance)
            if comparison["changed_pixels"] * PPM > policy.max_changed_ppm * comparison["comparable_pixels"]:
                findings.append("changed_fraction_exceeds_threshold")
            if (policy.max_absolute_channel_delta is not None
                    and comparison["max_absolute_channel_delta"] > policy.max_absolute_channel_delta):
                findings.append("maximum_absolute_delta_exceeds_threshold")
        issues = sum(code in ISSUE_CODES for code in findings)
        unknowns = sum(code in UNKNOWN_CODES for code in findings)
        totals.update(findings)
        if case.required:
            required_issues += issues
            required_unknowns += unknowns
        cases.append({
            "case": case.ordinal,
            "required": case.required,
            "capture": capture_report,
            "grid_pixel_count": pixels,
            "masked_pixels": masked,
            "unmasked_grid_pixels": unmasked,
            "masked_fraction_ppm_floor": masked * PPM // pixels,
            "thresholds": {
                "channel_tolerance": policy.channel_tolerance,
                "max_changed_ppm": policy.max_changed_ppm,
                "max_masked_ppm": policy.max_masked_ppm,
                "max_absolute_channel_delta": policy.max_absolute_channel_delta,
            },
            "comparison": comparison,
            "findings": findings,
            "issue_count": issues,
            "unknown_count": unknowns,
            "verdict": verdict(issues, unknowns),
        })
    issue_count = sum(totals[code] for code in ISSUE_CODES)
    unknown_count = sum(totals[code] for code in UNKNOWN_CODES)
    return {
        **report_base(),
        "input_status": "evaluated",
        "source": manifest.source,
        "evaluation": "complete" if unknown_count == 0 else "partial",
        "verdict": verdict(issue_count, unknown_count),
        "required_verdict": verdict(required_issues, required_unknowns),
        "expected_count": len(manifest.expected),
        "required_count": sum(case.required for case in manifest.expected),
        "compared_count": sum(case["comparison"] is not None for case in cases),
        "case_counts": {state: sum(case["verdict"] == state for case in cases)
                        for state in ("pass", "fail", "indeterminate")},
        "issue_count": issue_count,
        "unknown_count": unknown_count,
        "required_issue_count": required_issues,
        "required_unknown_count": required_unknowns,
        "finding_counts": {code: totals[code] for code in ISSUE_CODES + UNKNOWN_CODES},
        "cases": cases,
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
        sys.stderr.write("Usage: python3 -B rgba_compare.py < manifest.json\n")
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
    try:
        sys.stdout.buffer.write(output)
    except OSError:
        return 1
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
