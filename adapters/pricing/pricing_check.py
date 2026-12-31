"""Offline deterministic reference arithmetic over explicitly declared synthetic pricing rules."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import json
import re
import sys
from typing import Any

MAX_BYTES = 1024 * 1024
MAX_CASES = 500
MAX_COUPONS = 32
MAX_MINOR = 10**12
MAX_QUANTITY = 10**6
MAX_INTEGER_DIGITS = 20
MAX_JSON_DEPTH = 24
MAX_JSON_VALUES = 100_000
BASIS = 10_000
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
CURRENCY = re.compile(r"[A-Z]{3}\Z")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
CASE_FIELDS = {"case_id", "policy", "now", "unit_minor", "quantity", "currency", "coupons", "expected"}
POLICY_FIELDS = {"currency", "minor_unit_exponent", "tax_mode", "tax_basis_points", "rounding",
                 "discount_order", "discount_scope", "coupon_combination", "validity_window",
                 "inactive_coupon_policy", "duplicate_coupon_policy", "amount_over_balance"}
COUPON_FIELDS = {"id", "kind", "value", "currency", "valid_from", "expires_at"}
PRICED_FIELDS = {"status", "subtotal_minor", "discount_minor", "net_minor", "tax_minor", "total_minor",
                 "applied_coupons", "ignored_coupons"}
REJECTIONS = {"duplicate_coupon", "inactive_coupon", "multiple_active_coupons", "amount_exceeds_balance"}


class InputIssue(ValueError):
    """Malformed, unclear or unsupported input, not an arithmetic failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == fields, code)
    return value


def integer(value: Any, low: int, high: int, code: str) -> int:
    require(type(value) is int and low <= value <= high, code)
    return value


def one_of(value: Any, options: tuple[str, ...], code: str) -> str:
    require(isinstance(value, str) and value in options, code)
    return value


def identifier(value: Any, code: str) -> str:
    require(isinstance(value, str) and ID.fullmatch(value) is not None, code)
    return value


def currency(value: Any) -> str:
    require(isinstance(value, str) and CURRENCY.fullmatch(value) is not None, "invalid_currency_format")
    return value


def stamp(value: Any) -> datetime:
    require(isinstance(value, str) and STAMP.fullmatch(value) is not None, "invalid_utc_timestamp")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise InputIssue("invalid_utc_timestamp") from exc


def round_ratio(numerator: int, denominator: int, mode: str) -> int:
    """Round nonnegative rational units exactly, with the declared tie rule."""
    require(type(numerator) is int and numerator >= 0 and type(denominator) is int and denominator > 0,
            "invalid_rounding_input")
    one_of(mode, ("half_up", "half_even"), "unsupported_rounding")
    quotient, remainder = divmod(numerator, denominator)
    doubled = 2 * remainder
    if doubled > denominator or (doubled == denominator and (mode == "half_up" or quotient % 2)):
        return quotient + 1
    return quotient


def validate_policy(raw: Any) -> dict[str, Any]:
    policy = exact(raw, POLICY_FIELDS, "invalid_policy_fields")
    currency(policy["currency"])
    integer(policy["minor_unit_exponent"], 0, 4, "unsupported_minor_unit_exponent")
    one_of(policy["tax_mode"], ("exclusive", "inclusive"), "unsupported_tax_mode")
    integer(policy["tax_basis_points"], 0, BASIS, "tax_rate_out_of_domain")
    one_of(policy["rounding"], ("half_up", "half_even"), "unsupported_rounding")
    one_of(policy["discount_order"], ("declared_order",), "unsupported_discount_order")
    one_of(policy["discount_scope"], ("line_price_basis",), "unsupported_discount_scope")
    one_of(policy["coupon_combination"], ("stack", "single_active"), "unsupported_combination")
    one_of(policy["validity_window"], ("start_inclusive_end_exclusive",), "unsupported_validity_window")
    one_of(policy["inactive_coupon_policy"], ("ignore", "reject"), "unsupported_inactive_policy")
    one_of(policy["duplicate_coupon_policy"], ("reject",), "unsupported_duplicate_policy")
    one_of(policy["amount_over_balance"], ("cap", "reject"), "unsupported_amount_policy")
    return policy


def validate_expected(raw: Any, policy: dict[str, Any]) -> dict[str, Any]:
    require(isinstance(raw, dict), "invalid_expected_result")
    if raw.get("status") == "rejected":
        exact(raw, {"status", "reason"}, "invalid_expected_result")
        require(isinstance(raw["reason"], str) and raw["reason"] in REJECTIONS, "unsupported_expected_rejection")
        return raw
    exact(raw, PRICED_FIELDS, "invalid_expected_result")
    one_of(raw["status"], ("priced",), "unsupported_expected_status")
    for field in ("subtotal_minor", "discount_minor", "net_minor", "tax_minor", "total_minor"):
        integer(raw[field], 0, MAX_MINOR, "expected_minor_amount_out_of_domain")
    for field in ("applied_coupons", "ignored_coupons"):
        integer(raw[field], 0, MAX_COUPONS, "expected_coupon_count_out_of_domain")
    discounted_basis = raw["subtotal_minor"] - raw["discount_minor"]
    require(discounted_basis >= 0 and raw["net_minor"] + raw["tax_minor"] == raw["total_minor"],
            "inconsistent_expected_totals")
    expected_basis = raw["net_minor"] if policy["tax_mode"] == "exclusive" else raw["total_minor"]
    require(discounted_basis == expected_basis, "inconsistent_expected_totals")
    return raw


def compute(raw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute exactly one line on a declared price basis and return expected, actual."""
    case = exact(raw, CASE_FIELDS, "invalid_case_fields")
    identifier(case["case_id"], "invalid_case_id")
    policy = validate_policy(case["policy"])
    now = stamp(case["now"])
    require(currency(case["currency"]) == policy["currency"], "currency_mismatch")
    unit = integer(case["unit_minor"], 0, MAX_MINOR, "unit_price_out_of_domain")
    quantity = integer(case["quantity"], 0, MAX_QUANTITY, "quantity_out_of_domain")
    subtotal = integer(unit * quantity, 0, MAX_MINOR, "subtotal_exceeds_bound")
    coupons = case["coupons"]
    require(isinstance(coupons, list) and len(coupons) <= MAX_COUPONS, "coupon_count_limit")
    validated = []
    for raw_coupon in coupons:
        coupon = exact(raw_coupon, COUPON_FIELDS, "invalid_coupon_fields")
        coupon_id = identifier(coupon["id"], "invalid_coupon_id")
        starts, expires = stamp(coupon["valid_from"]), stamp(coupon["expires_at"])
        require(starts < expires, "invalid_coupon_validity_window")
        kind = one_of(coupon["kind"], ("percentage", "amount"), "unsupported_coupon_kind")
        if kind == "percentage":
            require(coupon["currency"] is None, "percentage_coupon_currency_must_be_null")
            value = integer(coupon["value"], 0, BASIS, "discount_rate_out_of_domain")
        else:
            require(currency(coupon["currency"]) == policy["currency"], "coupon_currency_mismatch")
            value = integer(coupon["value"], 0, MAX_MINOR, "amount_coupon_out_of_domain")
        validated.append((coupon_id, starts <= now < expires, kind, value))
    expected = validate_expected(case["expected"], policy)
    if expected["status"] == "priced":
        require(expected["applied_coupons"] + expected["ignored_coupons"] == len(coupons),
                "inconsistent_expected_coupon_counts")

    def rejected(reason: str) -> tuple[dict[str, Any], dict[str, Any]]:
        return expected, {"status": "rejected", "reason": reason}

    # Rejection precedence is fixed and documented: invalid input above is
    # indeterminate; valid duplicates then inactivity then combination rules.
    ids = [item[0] for item in validated]
    if len(set(ids)) != len(ids):
        return rejected("duplicate_coupon")
    active = [item for item in validated if item[1]]
    ignored = len(validated) - len(active)
    if ignored and policy["inactive_coupon_policy"] == "reject":
        return rejected("inactive_coupon")
    if policy["coupon_combination"] == "single_active" and len(active) > 1:
        return rejected("multiple_active_coupons")
    remaining = subtotal
    for _, _, kind, value in active:
        if kind == "percentage":
            amount = round_ratio(remaining * value, BASIS, policy["rounding"])
        else:
            if value > remaining and policy["amount_over_balance"] == "reject":
                return rejected("amount_exceeds_balance")
            amount = min(value, remaining)
        remaining -= amount
    rate = policy["tax_basis_points"]
    if policy["tax_mode"] == "exclusive":
        net = remaining
        tax = round_ratio(net * rate, BASIS, policy["rounding"])
        total = integer(net + tax, 0, MAX_MINOR, "total_exceeds_bound")
    else:
        total = remaining
        tax = round_ratio(total * rate, BASIS + rate, policy["rounding"])
        net = total - tax
    return expected, {"status": "priced", "subtotal_minor": subtotal, "discount_minor": subtotal - remaining,
                      "net_minor": net, "tax_minor": tax, "total_minor": total,
                      "applied_coupons": len(active), "ignored_coupons": ignored}


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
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


def parse(data: bytes) -> list[Any]:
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
    top = exact(raw, {"schema_version", "cases"}, "invalid_manifest_fields")
    require(type(top["schema_version"]) is int and top["schema_version"] == 1, "unsupported_manifest_version")
    cases = top["cases"]
    require(isinstance(cases, list) and 1 <= len(cases) <= MAX_CASES, "case_count_limit")
    valid_ids = [case["case_id"] for case in cases if isinstance(case, dict) and
                 isinstance(case.get("case_id"), str) and ID.fullmatch(case["case_id"]) is not None]
    require(len(valid_ids) == len(set(valid_ids)), "duplicate_case_id")
    return cases


def invalid_report(code: str) -> dict[str, Any]:
    return {"schema_version": 1, "report_type": "synthetic_pricing_reference", "verification": "offline_unverified_input",
            "evaluation": "invalid_input", "verdict": "indeterminate", "reason_code": code}


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        cases = parse(data)
    except InputIssue as exc:
        return invalid_report(str(exc))
    findings = []
    counts: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    for ordinal, case in enumerate(cases, 1):
        try:
            expected, actual = compute(case)
        except InputIssue as exc:
            counts["indeterminate"] += 1
            reasons[str(exc)] += 1
            findings.append({"case": ordinal, "verdict": "indeterminate", "codes": [str(exc)]})
            continue
        if actual["status"] != expected["status"]:
            codes = ["result_status_mismatch"]
        elif actual["status"] == "rejected":
            codes = ["rejection_reason_mismatch"] if actual["reason"] != expected["reason"] else []
        else:
            codes = [field + "_mismatch" for field in sorted(PRICED_FIELDS - {"status"}) if actual[field] != expected[field]]
        if codes:
            counts["fail"] += 1
            reasons.update(codes)
            findings.append({"case": ordinal, "verdict": "fail", "codes": codes})
        else:
            counts["pass"] += 1
    return {"schema_version": 1, "report_type": "synthetic_pricing_reference", "verification": "offline_unverified_input",
            "evaluation": "partial" if counts["indeterminate"] else "complete",
            "verdict": "fail" if counts["fail"] else "indeterminate" if counts["indeterminate"] else "pass",
            "case_count": len(cases), "case_counts": {name: counts[name] for name in ("pass", "fail", "indeterminate")},
            "reason_counts": dict(sorted(reasons.items())), "findings": findings}


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B pricing_check.py < synthetic-pricing-manifest.json")
        print("Reference arithmetic only; exit 0 means input evaluated, not that a product passed.")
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
