"""Account for declared fictional canary observations only.

No discovery, file scan, real secret formats, source text, credential check,
network, or actual exposure finding. The reserved tokens are invented test
controls, not credentials or secret-detector patterns.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import re
import sys
from typing import Any

MAX_INPUT_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_INTEGER_DIGITS = 20
MAX_CANARIES = 1_000
MAX_SURFACES = 256
MAX_OCCURRENCES_PER_SURFACE = 1_024
MAX_TOTAL_OCCURRENCES = 10_000
IDENTITY = re.compile(r"[a-z0-9][a-z0-9_.-]{0,79}\Z")
# This vocabulary is for invented WakeQueue controls, not real secret syntax.
FICTIONAL_CANARY = re.compile(r"WQ-FICT-CANARY-[A-Z0-9]{12}\Z")
CANARY_TYPES = ("restricted_canary", "public_canary", "unknown")
SURFACE_KINDS = ("client_bundle", "repo_snapshot", "runtime_log", "private_fixture", "unknown")
PROHIBITED_FIXTURE_SURFACES = frozenset(("client_bundle", "repo_snapshot", "runtime_log"))
CAPTURE_STATES = ("complete", "partial", "unknown", "blocked", "not_run")
OCCURRENCE_STATES = (
    "fictional_policy_violation", "declared_public_canary", "declared_private_fixture_canary",
    "unknown_surface_policy", "unknown_canary_type", "unlisted_fictional_canary",
)
SURFACE_STATES = ("fictional_violation_declared", "no_fictional_violation_listed", "indeterminate")
UNKNOWN_OCCURRENCES = frozenset(("unknown_surface_policy", "unknown_canary_type", "unlisted_fictional_canary"))


class InputIssue(ValueError):
    """Fixed input error code, never supplied content."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, code)
    return value


def choose(value: Any, choices: tuple[str, ...], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def bounded_array(value: Any, lower: int, upper: int, code: str) -> list[Any]:
    require(type(value) is list and lower <= len(value) <= upper, code)
    return value


def identity(value: Any, code: str) -> str:
    require(type(value) is str and IDENTITY.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), code)
    return value


def fictional_token(value: Any) -> str:
    require(type(value) is str and FICTIONAL_CANARY.fullmatch(value) is not None, "invalid_fictional_canary")
    return value


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    require(len(token[1:] if token.startswith("-") else token) <= MAX_INTEGER_DIGITS, "integer_literal_limit")
    return int(token)


def reject_noninteger(_token: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def decode(raw: bytes) -> Any:
    require(type(raw) is bytes, "invalid_input_type")
    require(len(raw) <= MAX_INPUT_BYTES, "input_byte_limit")
    try:
        root = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_members,
                          parse_int=bounded_integer, parse_float=reject_noninteger,
                          parse_constant=reject_noninteger)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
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
class Canary:
    ordinal: int
    kind: str


@dataclass(frozen=True)
class Surface:
    id: str
    kind: str
    required: bool


@dataclass(frozen=True)
class Observation:
    capture: str
    tokens: tuple[str, ...] | None


@dataclass(frozen=True)
class Manifest:
    canaries: dict[str, Canary]
    expected: tuple[Surface, ...]
    observations: dict[str, Observation]


def validate(raw: Any) -> Manifest:
    envelope = exact(raw, {"schema_version", "source_kind", "canaries", "expected_surfaces", "observations"},
                     "invalid_manifest_fields")
    require(type(envelope["schema_version"]) is int and envelope["schema_version"] == 1, "unsupported_version")
    require(type(envelope["source_kind"]) is str and envelope["source_kind"] == "synthetic", "unsupported_source_kind")
    canaries: dict[str, Canary] = {}
    ids: set[str] = set()
    for ordinal, value in enumerate(bounded_array(envelope["canaries"], 0, MAX_CANARIES, "canary_count_limit"), 1):
        row = exact(value, {"id", "token", "kind"}, "invalid_canary_fields")
        key = identity(row["id"], "invalid_canary_id")
        require(key not in ids, "duplicate_canary_id")
        ids.add(key)
        literal = fictional_token(row["token"])
        require(literal not in canaries, "duplicate_fictional_canary")
        canaries[literal] = Canary(ordinal, choose(row["kind"], CANARY_TYPES, "invalid_canary_type"))
    expected: list[Surface] = []
    surface_ids: set[str] = set()
    for value in bounded_array(envelope["expected_surfaces"], 1, MAX_SURFACES, "expected_surface_count_limit"):
        row = exact(value, {"id", "kind", "required"}, "invalid_expected_surface_fields")
        key = identity(row["id"], "invalid_surface_id")
        require(key not in surface_ids, "duplicate_expected_surface")
        surface_ids.add(key)
        kind = choose(row["kind"], SURFACE_KINDS, "invalid_surface_kind")
        require(type(row["required"]) is bool, "invalid_required_flag")
        expected.append(Surface(key, kind, row["required"]))
    observations: dict[str, Observation] = {}
    total_occurrences = 0
    for value in bounded_array(envelope["observations"], 0, MAX_SURFACES, "observation_count_limit"):
        row = exact(value, {"surface_id", "capture", "tokens"}, "invalid_observation_fields")
        key = identity(row["surface_id"], "invalid_surface_id")
        require(key in surface_ids, "unexpected_observation_surface")
        require(key not in observations, "duplicate_observation_surface")
        capture = choose(row["capture"], CAPTURE_STATES, "invalid_capture_state")
        value_tokens = row["tokens"]
        if capture in ("blocked", "not_run"):
            require(value_tokens is None, "uncaptured_surface_has_tokens")
        if capture == "complete":
            require(value_tokens is not None, "complete_capture_without_token_list")
        tokens = None
        if value_tokens is not None:
            values = bounded_array(value_tokens, 0, MAX_OCCURRENCES_PER_SURFACE, "surface_occurrence_count_limit")
            total_occurrences += len(values)
            require(total_occurrences <= MAX_TOTAL_OCCURRENCES, "total_occurrence_count_limit")
            # Repeated entries are distinct supplied occurrences, not new
            # canaries; the report separately counts distinct known controls.
            tokens = tuple(fictional_token(value) for value in values)
        observations[key] = Observation(capture, tokens)
    return Manifest(canaries, tuple(expected), observations)


def classification(canary: Canary | None, surface_kind: str) -> str:
    if canary is None:
        return "unlisted_fictional_canary"
    if canary.kind == "unknown":
        return "unknown_canary_type"
    if canary.kind == "public_canary":
        return "declared_public_canary"
    if surface_kind in PROHIBITED_FIXTURE_SURFACES:
        return "fictional_policy_violation"
    if surface_kind == "private_fixture":
        return "declared_private_fixture_canary"
    return "unknown_surface_policy"


def base_report() -> dict[str, Any]:
    return {
        "schema_version": 1, "report_type": "synthetic_canary_observation_accounting",
        "source_kind": "synthetic", "verification": "offline_unverified_input", "gate": "indeterminate",
        "real_secret_scan": "not_performed", "actual_exposure_assessment": "not_established",
    }


def surface_verdict(occurrences: Counter[str], uncertain: bool) -> str:
    if occurrences["fictional_policy_violation"]:
        return "fictional_violation_declared"
    return "indeterminate" if uncertain else "no_fictional_violation_listed"


def projection(rows: list[dict[str, Any]]) -> dict[str, Any]:
    verdict_counts = Counter(r["status"] for r in rows)
    capture_counts = Counter(r["capture"] for r in rows)
    occurrence_counts: Counter[str] = Counter()
    distinct_violation_controls = set()
    for row in rows:
        occurrence_counts.update(row["occurrence_counts"])
        distinct_violation_controls.update(
            occurrence["canary_ordinal"] for occurrence in row["occurrences"]
            if occurrence["classification"] == "fictional_policy_violation"
        )
    uncertain = any(row["coverage_uncertain"] for row in rows)
    if not rows:
        status, coverage = "no_required_surfaces_declared", "not_established"
    else:
        status = surface_verdict(occurrence_counts, uncertain)
        coverage = "partial_or_unknown_declaration" if uncertain else "complete_declaration"
    return {
        "surface_count": len(rows), "status": status, "coverage": coverage,
        "surface_status_counts": {status: verdict_counts[status] for status in SURFACE_STATES},
        "capture_counts": {capture: capture_counts[capture] for capture in (*CAPTURE_STATES, "missing")},
        "occurrence_count": sum(occurrence_counts.values()),
        "occurrence_counts": {state: occurrence_counts[state] for state in OCCURRENCE_STATES},
        "distinct_violation_control_count": len(distinct_violation_controls),
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for ordinal, surface in enumerate(manifest.expected, 1):
        observation = manifest.observations.get(surface.id)
        capture = observation.capture if observation is not None else "missing"
        tokens = observation.tokens if observation is not None else None
        occurrences: list[dict[str, Any]] = []
        counts: Counter[str] = Counter()
        for occurrence, literal in enumerate(tokens or (), 1):
            canary = manifest.canaries.get(literal)
            state = classification(canary, surface.kind)
            counts[state] += 1
            occurrences.append({"occurrence_ordinal": occurrence,
                                "canary_ordinal": canary.ordinal if canary is not None else None,
                                "classification": state})
        uncertain = (capture != "complete" or surface.kind == "unknown"
                     or any(counts[state] > 0 for state in UNKNOWN_OCCURRENCES))
        rows.append({
            "surface_ordinal": ordinal, "required": surface.required, "declared_surface_kind": surface.kind,
            "capture": capture, "token_list_supplied": tokens is not None,
            "coverage_uncertain": uncertain, "status": surface_verdict(counts, uncertain),
            "occurrence_count": len(occurrences),
            "occurrence_counts": {state: counts[state] for state in OCCURRENCE_STATES},
            "occurrences": occurrences,
        })
    catalog_counts = Counter(canary.kind for canary in manifest.canaries.values())
    return {
        **base_report(), "input_status": "evaluated",
        "canary_catalog_count": len(manifest.canaries),
        "canary_catalog_counts": {kind: catalog_counts[kind] for kind in CANARY_TYPES},
        "all_surfaces": projection(rows),
        "required_surfaces": projection([row for row in rows if row["required"]]),
        "surfaces": rows,
    }


def invalid(code: str) -> dict[str, Any]:
    return {**base_report(), "input_status": "invalid", "reason_code": code}


def evaluate_bytes(raw: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(decode(raw)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(data: dict[str, Any]) -> bytes:
    return json.dumps(data, ensure_ascii=True, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B canary_observations.py < synthetic-canary-manifest.json")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    except OSError:
        code, report = 1, invalid("input_read_error")
    else:
        code, report = evaluate_bytes(data)
    output = encode(report)
    if len(output) > MAX_OUTPUT_BYTES:
        code, output = 1, encode(invalid("output_byte_limit"))
    sys.stdout.buffer.write(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
