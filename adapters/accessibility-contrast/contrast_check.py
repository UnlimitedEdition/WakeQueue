"""Compare supplied opaque sRGB color pairs against declared contrast thresholds."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import json
import re
import sys
from typing import Any

MAX_INPUT = 1024 * 1024
MAX_OUTPUT = 2 * 1024 * 1024
MAX_DEPTH = 16
MAX_VALUES = 100_000
MAX_CASES = 512
CHANNEL_SCALE = 10 ** 15
WEIGHTS = (2126, 7152, 722)
LUMINANCE_DENOMINATOR = CHANNEL_SCALE * 10_000
CONTRAST_OFFSET = LUMINANCE_DENOMINATOR // 20
DISPLAY_SCALE = 1_000_000
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
CATEGORIES = ("normal_text", "large_text", "non_text", "unknown")
THRESHOLDS = {
    "normal_text": Fraction(9, 2),
    "large_text": Fraction(3),
    "non_text": Fraction(3),
}
CASE_STATES = ("meets_declared_threshold", "below_declared_threshold", "indeterminate")
UNKNOWN_CODES = (
    "category_unknown", "foreground_missing", "background_missing",
    "foreground_alpha_unsupported", "background_alpha_unsupported",
    "threshold_interval_indeterminate",
)
RGBA = tuple[int, int, int, int]


class InputIssue(ValueError):
    """Fixed diagnostic, never copied input values."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def fields(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, reason)
    return value


def enum(value: Any, allowed: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in allowed, reason)
    return value


def identifier(value: Any) -> str:
    require(type(value) is str and TOKEN.fullmatch(value) is not None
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


def reject_numeric(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def decode(data: bytes) -> Any:
    require(type(data) is bytes, "invalid_input_type")
    require(len(data) <= MAX_INPUT, "input_byte_limit")
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                         parse_int=bounded_integer, parse_float=reject_numeric,
                         parse_constant=reject_numeric)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
    pending = [(raw, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is dict:
            pending.extend((child, depth + 1) for child in item.values())
    return raw


def color(value: Any) -> RGBA | None:
    if value is None:
        return None
    require(type(value) is list and len(value) == 4, "invalid_rgba_shape")
    require(all(type(x) is int and 0 <= x <= 255 for x in value), "invalid_rgba_channel")
    return tuple(value)


@dataclass(frozen=True)
class Case:
    ordinal: int
    required: bool
    category: str
    foreground: RGBA | None
    background: RGBA | None


@dataclass(frozen=True)
class Manifest:
    source: str
    cases: tuple[Case, ...]


def validate(raw: Any) -> Manifest:
    root = fields(raw, {"schema_version", "source", "cases"}, "invalid_manifest_fields")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1,
            "unsupported_version")
    source = enum(root["source"], ("synthetic", "recorded_declaration"), "unsupported_source")
    rows = root["cases"]
    require(type(rows) is list and 1 <= len(rows) <= MAX_CASES, "case_count_limit")
    cases = []
    seen = set()
    for ordinal, item in enumerate(rows, 1):
        row = fields(item, {"case_id", "required", "category", "foreground_rgba", "background_rgba"},
                     "invalid_case_fields")
        key = identifier(row["case_id"])
        require(key not in seen, "duplicate_case_id")
        seen.add(key)
        require(type(row["required"]) is bool, "invalid_required_flag")
        cases.append(Case(ordinal, row["required"],
                          enum(row["category"], CATEGORIES, "invalid_category"),
                          color(row["foreground_rgba"]), color(row["background_rgba"])))
    require(any(case.required for case in cases), "required_case_missing")
    return Manifest(source, tuple(cases))


@lru_cache(maxsize=256, typed=True)
def channel_interval(channel: int) -> tuple[int, int]:
    """Closed outward bounds on linear-light channel in units 1/CHANNEL_SCALE.

    The sRGB nonlinear exponent is 12/5. Rather than round a rational
    exponent, use integer inequalities for the lower root and an exact
    equality check for the upper bound.
    """
    require(type(channel) is int and 0 <= channel <= 255, "invalid_rgba_channel")
    # For 8-bit channels n/255 <= 0.04045 iff n <= 10. Linear
    # normalization n/(255*12.92) = n*25/(255*323).
    if channel <= 10:
        lower, remainder = divmod(CHANNEL_SCALE * channel * 25, 255 * 323)
        return lower, lower + bool(remainder)
    # ((n/255 + 0.055)/1.055) = (200n + 2805)/(255*211).
    numerator = 200 * channel + 2805
    denominator = 255 * 211
    target = CHANNEL_SCALE ** 5 * numerator ** 12
    divisor = denominator ** 12
    lo, hi = 0, CHANNEL_SCALE
    while lo < hi:
        middle = (lo + hi + 1) // 2
        if middle ** 5 * divisor <= target:
            lo = middle
        else:
            hi = middle - 1
    exact = lo ** 5 * divisor == target
    return lo, min(CHANNEL_SCALE, lo + (not exact))


def luminance_interval(rgba: RGBA) -> tuple[int, int]:
    # Integer numerators over the same denominator CHANNEL_SCALE*10000.
    intervals = [channel_interval(channel) for channel in rgba[:3]]
    lo = sum(weight * interval[0] for weight, interval in zip(WEIGHTS, intervals))
    hi = sum(weight * interval[1] for weight, interval in zip(WEIGHTS, intervals))
    return lo, hi


def contrast_interval(foreground: RGBA, background: RGBA) -> tuple[Fraction, Fraction]:
    """Closed ratio bounds regardless of which luminance is larger."""
    require(foreground[3] == background[3] == 255, "unsupported_alpha")
    if foreground == background:
        return Fraction(1), Fraction(1)
    fl, fh = luminance_interval(foreground)
    bl, bh = luminance_interval(background)
    offset = CONTRAST_OFFSET
    lower = max(Fraction(1), Fraction(fl + offset, bh + offset),
                Fraction(bl + offset, fh + offset))
    upper = min(Fraction(21), max(Fraction(1), Fraction(fh + offset, bl + offset),
                                 Fraction(bh + offset, fl + offset)))
    return lower, upper


def floor_display(value: Fraction) -> int:
    return value.numerator * DISPLAY_SCALE // value.denominator


def ceil_display(value: Fraction) -> int:
    return -(-value.numerator * DISPLAY_SCALE // value.denominator)


def compare_case(case: Case) -> dict[str, Any]:
    reasons = []
    threshold = THRESHOLDS.get(case.category)
    if threshold is None:
        reasons.append("category_unknown")
    foreground, background = case.foreground, case.background
    for name, value in (("foreground", foreground), ("background", background)):
        if value is None:
            reasons.append(name + "_missing")
        elif value[3] != 255:
            reasons.append(name + "_alpha_unsupported")
    ratio = None
    status = "indeterminate"
    if foreground is not None and background is not None and foreground[3] == background[3] == 255:
        lower, upper = contrast_interval(foreground, background)
        ratio = {
            "lower_ratio_millionths_floor": floor_display(lower),
            "upper_ratio_millionths_ceil": ceil_display(upper),
        }
        if threshold is not None:
            # Compare the rational bounds, not the rounded display values.
            if lower >= threshold:
                status = "meets_declared_threshold"
            elif upper < threshold:
                status = "below_declared_threshold"
            else:
                reasons.append("threshold_interval_indeterminate")
    return {
        "case": case.ordinal, "required": case.required, "declared_category": case.category,
        "minimum_ratio_x100": None if threshold is None else int(threshold * 100),
        "ratio_bounds": ratio,
        "status": status, "uncertainty_codes": reasons,
    }


def projection(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = Counter(row["status"] for row in rows)
    if counts["below_declared_threshold"]:
        status = "declared_threshold_gap"
    elif counts["indeterminate"]:
        status = "indeterminate"
    else:
        status = "no_declared_threshold_gap"
    return {
        "case_count": len(rows),
        "computed_ratio_count": sum(row["ratio_bounds"] is not None for row in rows),
        "status": status,
        "evaluation": "partial" if counts["indeterminate"] else "complete_declared_pairs",
        "case_counts": {state: counts[state] for state in CASE_STATES},
        "uncertainty_counts": {code: sum(code in row["uncertainty_codes"] for row in rows)
                               for code in UNKNOWN_CODES},
    }


def base_report() -> dict[str, Any]:
    return {
        "schema_version": 1, "report_type": "declared_srgb_contrast",
        "verification": "unverified_input", "gate": "indeterminate",
        "actual_page_assessment": "not_performed",
        "wcag_conformance": "not_established",
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    cases = [compare_case(case) for case in manifest.cases]
    return {
        **base_report(), "input_status": "evaluated", "source": manifest.source,
        "all_pairs": projection(cases), "required_pairs": projection([row for row in cases if row["required"]]),
        "cases": cases,
    }


def invalid(reason: str) -> dict[str, Any]:
    return {**base_report(), "input_status": "invalid", "reason_code": reason}


def evaluate_bytes(data: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(decode(data)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(report: dict[str, Any]) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args:
        sys.stderr.write("Usage: python3 -B contrast_check.py < manifest.json\n")
        return 2
    try:
        data = sys.stdin.buffer.read(MAX_INPUT + 1)
    except OSError:
        code, report = 1, invalid("input_read_error")
    else:
        code, report = evaluate_bytes(data)
    output = encode(report)
    if len(output) > MAX_OUTPUT:
        code, output = 1, encode(invalid("output_byte_limit"))
    try:
        sys.stdout.buffer.write(output)
    except OSError:
        return 1
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
