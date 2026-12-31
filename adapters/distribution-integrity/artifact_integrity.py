"""Compare fictional byte buffers with declared expected artifact references.

No paths, archives, external files, executable loading, network or publisher
verification. Separate declared build-context comparisons are not provenance
attestations. Every report remains independently indeterminate.
"""
from __future__ import annotations

import base64
import binascii
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import re
import sys
from typing import Any

MAX_INPUT_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
MAX_ENTRIES = 1_000
MAX_ENTRY_BYTES = 32 * 1024
MAX_TOTAL_BYTES = 512 * 1024
MAX_ENCODED_ENTRY = 4 * ((MAX_ENTRY_BYTES + 2) // 3)
MAX_EXPECTED_SIZE = 2 ** 40
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
HEX = re.compile(r"[a-f0-9]+\Z")
COVERAGES = ("declared_complete", "declared_partial", "unknown")
CONTEXT_FIELDS = ("source_commit", "target_id", "lockfile_sha256", "build_inputs_sha256")
CONTEXT_STATES = ("matched_declarations", "mismatched_declarations", "unknown_declaration")
ATTRIBUTE_STATES = ("matches_declared_reference", "differs_from_declared_reference", "unknown_expected_reference",
                    "unknown_supplied_bytes", "unknown_both", "not_compared")
ROW_STATES = (
    "bytes_match_declared_expectations", "byte_expectation_mismatch", "unknown_expected_reference",
    "unknown_supplied_bytes", "not_listed_in_complete_observation", "not_listed_in_complete_expected",
    "unknown_observation_scope", "unknown_expected_scope",
)


class InputIssue(ValueError):
    """Fixed error category; never carries supplied data."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, keys: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, code)
    return value


def choose(value: Any, choices: tuple[str, ...], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def token(value: Any, code: str, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    require(type(value) is str and TOKEN.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), code)
    return value


def hex_digest(value: Any, lengths: tuple[int, ...], code: str) -> str | None:
    if value is None:
        return None
    require(type(value) is str and len(value) in lengths and HEX.fullmatch(value) is not None, code)
    return value


def version(value: Any, code: str) -> None:
    require(type(value) is int and value == 1, code)


def expected_size(value: Any) -> int | None:
    require(value is None or type(value) is int and 0 <= value <= MAX_EXPECTED_SIZE, "invalid_expected_size")
    return value


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(raw: str) -> int:
    require(len(raw[1:] if raw.startswith("-") else raw) <= MAX_INTEGER_DIGITS, "integer_literal_limit")
    return int(raw)


def reject_noninteger(_raw: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def decode(raw: bytes) -> Any:
    require(type(raw) is bytes, "invalid_input_type")
    require(len(raw) <= MAX_INPUT_BYTES, "input_byte_limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_members,
                          parse_int=bounded_integer, parse_float=reject_noninteger,
                          parse_constant=reject_noninteger)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
    pending = [(data, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is dict:
            pending.extend((child, depth + 1) for child in item.values())
    return data


def decode_content(value: Any) -> bytes | None:
    if value is None:
        return None
    require(type(value) is str, "invalid_base64_content")
    require(len(value) <= MAX_ENCODED_ENTRY, "inline_entry_byte_limit")
    try:
        raw = value.encode("ascii")
        decoded = base64.b64decode(raw, validate=True)
    except (UnicodeError, ValueError, binascii.Error):
        raise InputIssue("invalid_base64_content") from None
    require(len(decoded) <= MAX_ENTRY_BYTES, "inline_entry_byte_limit")
    # Strict alphabet/padding is necessary but not sufficient for canonical
    # Base64; reject ignored/nonzero pad bits and any alternative encoding.
    require(base64.b64encode(decoded) == raw, "noncanonical_base64_content")
    return decoded


@dataclass(frozen=True)
class Context:
    scope_id: str | None
    completeness: str
    declarations: dict[str, str | None]


@dataclass(frozen=True)
class Reference:
    digest: str | None
    size: int | None


@dataclass(frozen=True)
class Manifest:
    expected_context: Context
    observed_context: Context
    expected: dict[str, Reference]
    observed: dict[str, bytes | None]


def snapshot(value: Any) -> tuple[Context, list[Any]]:
    root = exact(value, {"schema_version", "scope_id", "completeness", "build_context", "entries"},
                 "invalid_snapshot_fields")
    version(root["schema_version"], "unsupported_snapshot_version")
    scope = token(root["scope_id"], "invalid_scope_id", optional=True)
    completeness = choose(root["completeness"], COVERAGES, "invalid_completeness")
    context = exact(root["build_context"], set(CONTEXT_FIELDS), "invalid_build_context_fields")
    normalized = {
        "source_commit": hex_digest(context["source_commit"], (40, 64), "invalid_source_commit"),
        "target_id": token(context["target_id"], "invalid_target_id", optional=True),
        "lockfile_sha256": hex_digest(context["lockfile_sha256"], (64,), "invalid_lockfile_digest"),
        "build_inputs_sha256": hex_digest(context["build_inputs_sha256"], (64,), "invalid_build_inputs_digest"),
    }
    rows = root["entries"]
    require(type(rows) is list and len(rows) <= MAX_ENTRIES, "entry_count_limit")
    require(completeness != "unknown" or not rows, "unknown_completeness_has_entries")
    return Context(scope, completeness, normalized), rows


def validate(raw: Any) -> Manifest:
    envelope = exact(raw, {"schema_version", "source_kind", "expected", "observed"}, "invalid_manifest_fields")
    version(envelope["schema_version"], "unsupported_manifest_version")
    require(type(envelope["source_kind"]) is str and envelope["source_kind"] == "synthetic", "unsupported_source_kind")
    expected_context, expected_rows = snapshot(envelope["expected"])
    observed_context, observed_rows = snapshot(envelope["observed"])
    expected: dict[str, Reference] = {}
    observed: dict[str, bytes | None] = {}
    for value in expected_rows:
        row = exact(value, {"id", "sha256", "byte_count"}, "invalid_expected_fields")
        key = token(row["id"], "invalid_artifact_id")
        assert key is not None
        require(key not in expected, "duplicate_expected_id")
        expected[key] = Reference(hex_digest(row["sha256"], (64,), "invalid_expected_digest"),
                                  expected_size(row["byte_count"]))
    total = 0
    for value in observed_rows:
        row = exact(value, {"id", "content_base64"}, "invalid_observed_fields")
        key = token(row["id"], "invalid_artifact_id")
        assert key is not None
        require(key not in observed, "duplicate_observed_id")
        data = decode_content(row["content_base64"])
        if data is not None:
            total += len(data)
            require(total <= MAX_TOTAL_BYTES, "inline_total_byte_limit")
        observed[key] = data
    return Manifest(expected_context, observed_context, expected, observed)


def report_base() -> dict[str, Any]:
    return {
        "schema_version": 1, "report_type": "synthetic_artifact_integrity",
        "verification": "offline_unverified_input", "gate": "indeterminate",
        "publisher_authenticity": "not_evaluated", "release_integrity": "not_established",
        "comparison_basis": "supplied_synthetic_bytes_and_declarations",
    }


def inconclusive(code: str, invalid: bool = False) -> dict[str, Any]:
    return {**report_base(), "input_status": "invalid" if invalid else "accepted",
            "evaluation": "not_compared", "reason_code": code}


def context_state(left: Context, right: Context) -> dict[str, Any]:
    statuses = {}
    for field in CONTEXT_FIELDS:
        a, b = left.declarations[field], right.declarations[field]
        statuses[field] = ("unknown_declaration" if a is None or b is None else
                           "matched_declarations" if a == b else "mismatched_declarations")
    counts = Counter(statuses.values())
    return {
        "fields": statuses,
        "counts": {state: counts[state] for state in CONTEXT_STATES},
        "has_known_mismatch": counts["mismatched_declarations"] > 0,
        "has_unknown": counts["unknown_declaration"] > 0,
        "status": "mismatched_declarations" if counts["mismatched_declarations"] else
                  "unknown_declaration" if counts["unknown_declaration"] else "matched_declarations",
    }


def attribute_state(expected: str | int | None, observed: str | int | None) -> str:
    if expected is None:
        return "unknown_both" if observed is None else "unknown_expected_reference"
    if observed is None:
        return "unknown_supplied_bytes"
    return "matches_declared_reference" if expected == observed else "differs_from_declared_reference"


def evaluate(manifest: Manifest) -> dict[str, Any]:
    left, right = manifest.expected_context, manifest.observed_context
    if left.scope_id is None or right.scope_id is None:
        return inconclusive("scope_identity_unknown")
    if left.scope_id != right.scope_id:
        return inconclusive("scope_identity_mismatch")
    context = context_state(left, right)
    rows = []
    computed = 0
    expected, observed = manifest.expected, manifest.observed
    for ordinal, key in enumerate(sorted(expected.keys() | observed.keys()), 1):
        hash_state = size_state = "not_compared"
        if key not in expected:
            status = ("not_listed_in_complete_expected" if left.completeness == "declared_complete"
                      else "unknown_expected_scope")
        elif key not in observed:
            status = ("not_listed_in_complete_observation" if right.completeness == "declared_complete"
                      else "unknown_observation_scope")
        else:
            reference, content = expected[key], observed[key]
            if content is None:
                hash_state = attribute_state(reference.digest, None)
                size_state = attribute_state(reference.size, None)
                status = "unknown_supplied_bytes"
            else:
                # This is an actual digest/length computation only on the
                # buffers the producer supplied; never a read of an artifact.
                digest = hashlib.sha256(content).hexdigest()
                size = len(content)
                computed += 1
                hash_state = attribute_state(reference.digest, digest)
                size_state = attribute_state(reference.size, size)
                states = (hash_state, size_state)
                if "differs_from_declared_reference" in states:
                    status = "byte_expectation_mismatch"
                elif "unknown_expected_reference" in states:
                    status = "unknown_expected_reference"
                else:
                    status = "bytes_match_declared_expectations"
        rows.append({"ordinal": ordinal, "status": status,
                     "sha256_status": hash_state, "size_status": size_state})
    row_counts = Counter(row["status"] for row in rows)
    hash_counts = Counter(row["sha256_status"] for row in rows)
    size_counts = Counter(row["size_status"] for row in rows)
    # Count unknown fields even when a known mismatch takes row precedence.
    unknown_attributes = sum(hash_counts[state] + size_counts[state] for state in
                             ("unknown_expected_reference", "unknown_supplied_bytes", "unknown_both"))
    unknown_rows = sum(row_counts[state] for state in ("unknown_expected_reference", "unknown_supplied_bytes",
                                                       "unknown_observation_scope", "unknown_expected_scope"))
    complete = bool(expected) and left.completeness == right.completeness == "declared_complete" and not (
        context["has_unknown"] or unknown_attributes or unknown_rows)
    return {
        **report_base(), "input_status": "accepted", "evaluation": "complete_comparison" if complete else "partial_comparison",
        "expected_completeness": left.completeness, "observed_completeness": right.completeness,
        "expected_count": len(expected), "observed_count": len(observed), "union_count": len(rows),
        "computed_content_count": computed,
        "context_comparison": context,
        "row_counts": {state: row_counts[state] for state in ROW_STATES},
        "sha256_counts": {state: hash_counts[state] for state in ATTRIBUTE_STATES},
        "size_counts": {state: size_counts[state] for state in ATTRIBUTE_STATES},
        "unknown_attributes_present": unknown_attributes > 0,
        "rows": rows,
    }


def evaluate_bytes(raw: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(decode(raw)))
    except InputIssue as exc:
        return 1, inconclusive(str(exc), invalid=True)


def encode(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B artifact_integrity.py < synthetic-artifact-manifest.json")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    except OSError:
        code, report = 1, inconclusive("input_read_error", invalid=True)
    else:
        code, report = evaluate_bytes(raw)
    data = encode(report)
    if len(data) > MAX_OUTPUT_BYTES:
        code, data = 1, encode(inconclusive("output_byte_limit", invalid=True))
    sys.stdout.buffer.write(data)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
