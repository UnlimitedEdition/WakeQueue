"""Offline exact-set advisory matching over explicitly supplied synthetic data.

No advisory feed, vulnerability range solver, package commands or network.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
import re
import sys
from typing import Any

MAX_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_JSON_DEPTH = 24
MAX_JSON_VALUES = 150_000
MAX_INTEGER_DIGITS = 20
MAX_PACKAGES = 5_000
MAX_ADVISORIES = 2_500
MAX_COVERAGE = 100
MAX_NAMES_PER_ADVISORY = 100
MAX_VERSIONS_PER_NAME = 100
MAX_AFFECTED_VERSIONS = 50_000
MAX_AGE_SECONDS = 366 * 24 * 60 * 60
ECOSYSTEM = re.compile(r"[a-z0-9][a-z0-9_.-]{0,39}\Z")
ADVISORY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
PACKAGE_NAME = re.compile(
    r"(?:@[A-Za-z0-9][A-Za-z0-9_.-]{0,63}/)?[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z"
)
PACKAGE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+!-]{0,127}\Z")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
COVERAGE_CLAIMS = ("declared_complete", "declared_partial")
STATUSES = (
    "exact_match_in_supplied_snapshot",
    "no_exact_match_in_supplied_snapshot",
    "unknown_partial_coverage",
    "unknown_missing_ecosystem_coverage",
    "unknown_stale_snapshot",
    "unknown_future_snapshot",
)


class InputIssue(ValueError):
    """A fixed reason code, never arbitrary supplied content."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(isinstance(value, dict) and set(value) == fields, code)
    return value


def integer(value: Any, low: int, high: int, code: str) -> int:
    require(type(value) is int and low <= value <= high, code)
    return value


def token(value: Any, pattern: re.Pattern[str], limit: int, code: str) -> str:
    require(isinstance(value, str) and len(value) <= limit
            and pattern.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), code)
    return value


def ecosystem(value: Any) -> str:
    return token(value, ECOSYSTEM, 40, "invalid_ecosystem")


def package_name(value: Any) -> str:
    return token(value, PACKAGE_NAME, 128, "invalid_package_name")


def package_version(value: Any) -> str:
    # A literal token only. This does not establish ecosystem-specific
    # version validity, normalization, or range membership.
    return token(value, PACKAGE_VERSION, 128, "invalid_exact_version")


def timestamp(value: Any) -> datetime:
    require(isinstance(value, str) and STAMP.fullmatch(value) is not None,
            "invalid_utc_timestamp")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise InputIssue("invalid_utc_timestamp") from exc


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(text: str) -> int:
    digits = text[1:] if text.startswith("-") else text
    require(len(digits) <= MAX_INTEGER_DIGITS, "integer_literal_limit")
    return int(text)


def reject_noninteger(_text: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def parse_json(data: bytes) -> Any:
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                           parse_int=bounded_integer, parse_float=reject_noninteger,
                           parse_constant=reject_noninteger)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from exc
    pending = [(value, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_JSON_DEPTH and count <= MAX_JSON_VALUES,
                "input_structure_limit")
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
    return value


Package = tuple[str, str, str]


@dataclass(frozen=True)
class Manifest:
    snapshot_state: str
    coverage: dict[str, str]
    packages: tuple[Package, ...]
    advisory_count: int
    affected_version_count: int
    match_index: dict[Package, tuple[int, ...]]


def validate(raw: Any) -> Manifest:
    top = exact(raw, {"schema_version", "as_of", "max_snapshot_age_seconds",
                      "snapshot", "lock"}, "invalid_manifest_fields")
    integer(top["schema_version"], 1, 1, "unsupported_manifest_version")
    as_of = timestamp(top["as_of"])
    max_age = integer(top["max_snapshot_age_seconds"], 0, MAX_AGE_SECONDS,
                      "snapshot_age_limit_out_of_domain")
    snapshot = exact(top["snapshot"], {"schema_version", "source_kind",
                                       "captured_at", "coverage", "advisories"},
                     "invalid_snapshot_fields")
    integer(snapshot["schema_version"], 1, 1, "unsupported_snapshot_version")
    require(snapshot["source_kind"] == "synthetic"
            and isinstance(snapshot["source_kind"], str), "unsupported_source_kind")
    captured = timestamp(snapshot["captured_at"])
    if captured > as_of:
        snapshot_state = "future"
    else:
        age = as_of - captured
        age_seconds = age.days * 86_400 + age.seconds
        snapshot_state = "fresh" if age_seconds <= max_age else "stale"

    coverage_rows = snapshot["coverage"]
    require(isinstance(coverage_rows, list) and len(coverage_rows) <= MAX_COVERAGE,
            "coverage_count_limit")
    coverage: dict[str, str] = {}
    for row in coverage_rows:
        item = exact(row, {"ecosystem", "claim"}, "invalid_coverage_fields")
        eco = ecosystem(item["ecosystem"])
        claim = item["claim"]
        require(isinstance(claim, str) and claim in COVERAGE_CLAIMS,
                "unsupported_coverage_claim")
        require(eco not in coverage, "duplicate_coverage_ecosystem")
        coverage[eco] = claim

    advisories = snapshot["advisories"]
    require(isinstance(advisories, list) and len(advisories) <= MAX_ADVISORIES,
            "advisory_count_limit")
    seen_ids: set[str] = set()
    matches: dict[Package, list[int]] = {}
    total_versions = 0
    for ordinal, row in enumerate(advisories, 1):
        advisory = exact(row, {"id", "ecosystem", "affected"}, "invalid_advisory_fields")
        identifier = token(advisory["id"], ADVISORY_ID, 80, "invalid_advisory_id")
        require(identifier not in seen_ids, "duplicate_advisory_id")
        seen_ids.add(identifier)
        eco = ecosystem(advisory["ecosystem"])
        affected = advisory["affected"]
        require(isinstance(affected, list) and 1 <= len(affected) <= MAX_NAMES_PER_ADVISORY,
                "affected_name_count_limit")
        seen_names: set[str] = set()
        for row in affected:
            item = exact(row, {"name", "versions"}, "invalid_affected_fields")
            name = package_name(item["name"])
            require(name not in seen_names, "duplicate_affected_name")
            seen_names.add(name)
            versions = item["versions"]
            require(isinstance(versions, list) and 1 <= len(versions) <= MAX_VERSIONS_PER_NAME,
                    "affected_version_count_limit")
            total_versions += len(versions)
            require(total_versions <= MAX_AFFECTED_VERSIONS, "affected_version_total_limit")
            seen_versions: set[str] = set()
            for raw_version in versions:
                version = package_version(raw_version)
                require(version not in seen_versions, "duplicate_affected_version")
                seen_versions.add(version)
                matches.setdefault((eco, name, version), []).append(ordinal)

    lock = exact(top["lock"], {"schema_version", "packages"}, "invalid_lock_fields")
    integer(lock["schema_version"], 1, 1, "unsupported_lock_version")
    rows = lock["packages"]
    require(isinstance(rows, list) and 1 <= len(rows) <= MAX_PACKAGES,
            "package_count_limit")
    packages: list[Package] = []
    seen_packages: set[Package] = set()
    for row in rows:
        item = exact(row, {"ecosystem", "name", "version"}, "invalid_package_fields")
        key = (ecosystem(item["ecosystem"]), package_name(item["name"]),
               package_version(item["version"]))
        require(key not in seen_packages, "duplicate_locked_package")
        seen_packages.add(key)
        packages.append(key)
    return Manifest(snapshot_state, coverage, tuple(packages), len(advisories),
                    total_versions, {key: tuple(ids) for key, ids in matches.items()})


def base_report() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "synthetic_exact_advisory_match",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
    }


def invalid_report(code: str) -> dict[str, Any]:
    return {**base_report(), "evaluation": "invalid_input",
            "reason_code": code}


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        manifest = validate(parse_json(data))
    except InputIssue as exc:
        return invalid_report(str(exc))

    results = []
    counts: Counter[str] = Counter()
    declared_matched_packages = 0
    total_declared_matches = 0
    for ordinal, key in enumerate(manifest.packages, 1):
        claim = manifest.coverage.get(key[0], "undeclared")
        match_ordinals = manifest.match_index.get(key, ())
        declared_matched_packages += bool(match_ordinals)
        total_declared_matches += len(match_ordinals)
        # Freshness is an interpretation boundary, not grounds to erase a
        # literal match from the supplied snapshot. Preserve its ordinals.
        if manifest.snapshot_state == "future":
            status = "unknown_future_snapshot"
        elif manifest.snapshot_state == "stale":
            status = "unknown_stale_snapshot"
        elif match_ordinals:
            status = "exact_match_in_supplied_snapshot"
        elif claim == "undeclared":
            status = "unknown_missing_ecosystem_coverage"
        elif claim == "declared_partial":
            status = "unknown_partial_coverage"
        else:
            status = "no_exact_match_in_supplied_snapshot"
        counts[status] += 1
        results.append({"package_ordinal": ordinal, "status": status,
                        "coverage_claim": claim, "declared_match_count": len(match_ordinals),
                        "declared_advisory_ordinals": list(match_ordinals)})

    return {
        **base_report(),
        "evaluation": ("partial" if any(counts[name] for name in STATUSES
                                        if name.startswith("unknown_")) else "complete"),
        "snapshot_state": manifest.snapshot_state,
        "package_count": len(manifest.packages),
        "advisory_count": manifest.advisory_count,
        "affected_version_count": manifest.affected_version_count,
        "coverage_ecosystem_count": len(manifest.coverage),
        "declared_matched_package_count": declared_matched_packages,
        "declared_match_count": total_declared_matches,
        "unknown_package_count": sum(counts[name] for name in STATUSES
                                     if name.startswith("unknown_")),
        "status_counts": {name: counts[name] for name in STATUSES},
        "results": results,
    }


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B advisory_match.py < synthetic-advisory-manifest.json")
        print("Exact declared matches only; exit 0 means evaluated, not safe or verified.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        result = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        result = invalid_report("input_read_error")
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    if len(encoded) + 1 > MAX_OUTPUT_BYTES:
        result = invalid_report("output_limit_exceeded")
        encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    print(encoded)
    return 1 if result["evaluation"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
