"""Compose frozen synthetic workflow declarations, not actual user journeys."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import re
import sys
from typing import Any

# Fixed reviewed reference dependency, no adapter or plugin discovery.
import result_contract as common

MAX_INPUT = 4 * 1024 * 1024
MAX_OUTPUT = 2 * 1024 * 1024
MAX_DEPTH = 32  # bounded wrapper, including separately bounded common envelopes
MAX_VALUES = 200_000
MAX_STEPS = 64
MAX_EDGES = 512
MAX_TOTAL_CRITERIA = 1_000
MAX_SEQUENCE = 1_000_000
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")
CAPTURES = ("recorded", "blocked", "not_run")
STEP_STATES = (
    "fictional_discrepancy_declared", "incomplete_declaration", "no_fictional_discrepancy_listed",
)
ISSUE_CODES = (
    "source_fictional_failure_declared", "step_sequence_reversed", "prerequisite_sequence_reversed",
)
UNKNOWN_CODES = (
    "step_observation_missing", "capture_blocked", "capture_not_run",
    "workflow_identity_unknown", "workflow_identity_mismatch",
    "source_envelope_missing", "source_plan_mismatch", "source_criterion_count_mismatch",
    "sequence_unavailable", "prerequisite_sequence_unknown",
    "source_required_criteria_absent", "source_required_declarations_unresolved",
    "source_optional_declarations_unresolved",
)


class InputIssue(ValueError):
    """Fixed local diagnostic only."""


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


def identifier(value: Any, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    require(type(value) is str and TOKEN.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_run_identity")
    return value


def digest(value: Any, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    require(type(value) is str and HEX.fullmatch(value) is not None, "invalid_digest")
    return value


def bounded_list(value: Any, maximum: int, reason: str) -> list[Any]:
    require(type(value) is list and len(value) <= maximum, reason)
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
        root = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                          parse_int=bounded_integer, parse_float=reject_numeric,
                          parse_constant=reject_numeric)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from None
    pending = [(root, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(item) is list:
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is dict:
            pending.extend((child, depth + 1) for child in item.values())
    return root


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def workflow_hash(plan: dict[str, Any]) -> str:
    return hashlib.sha256(canonical({"schema_version": 1, "workflow_plan": plan})).hexdigest()


@dataclass(frozen=True)
class Step:
    ordinal: int
    required: bool
    prerequisites: tuple[int, ...]
    source_plan_sha256: str
    expected_criteria_count: int
    required_criteria_count: int


@dataclass(frozen=True)
class CommonSource:
    plan: dict[str, Any]
    results: dict[int, dict[str, Any]]
    plan_sha256: str
    public_summary: dict[str, Any]


@dataclass(frozen=True)
class Observation:
    capture: str
    run_id: str | None
    workflow_plan_sha256: str | None
    start_sequence: int | None
    end_sequence: int | None
    source: CommonSource | None


@dataclass(frozen=True)
class Manifest:
    run_id: str
    plan_digest: str
    steps: tuple[Step, ...]
    observations: dict[int, Observation]


def read_source(value: Any) -> CommonSource:
    # Outer decoding already rejected duplicate members and unsupported
    # numeric syntax. The existing reference validates the complete nested
    # common envelope again, including its own plan hash and semantic rules.
    data = canonical(value)
    require(len(data) <= common.MAX_BYTES, "source_envelope_byte_limit")
    try:
        plan, results = common.parse(data)
    except common.InputIssue:
        raise InputIssue("invalid_source_envelope") from None
    require(all(result["evidence"]["origin"] == "demo"
                and result["evidence"]["declared_validity"] != "verified"
                for result in results.values()), "nonfictional_source_evidence")
    public_summary = common.summarize(data)
    require(public_summary["evaluation"] != "invalid_input", "invalid_source_envelope")
    return CommonSource(plan, results, common.plan_sha256(plan), public_summary)


def sequence(value: Any) -> int | None:
    return None if value is None else integer(value, 1, MAX_SEQUENCE, "invalid_sequence_label")


def validate(raw: Any) -> Manifest:
    root = fields(raw, {"schema_version", "workflow_plan", "workflow_plan_sha256", "observations"},
                  "invalid_manifest_fields")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1,
            "unsupported_version")
    plan = fields(root["workflow_plan"], {"source_kind", "run_id", "steps"}, "invalid_workflow_plan_fields")
    require(type(plan["source_kind"]) is str and plan["source_kind"] == "synthetic",
            "unsupported_source_kind")
    run_id = identifier(plan["run_id"])
    plan_digest = digest(root["workflow_plan_sha256"])
    steps: list[Step] = []
    total_edges = total_criteria = 0
    for ordinal, value in enumerate(bounded_list(plan["steps"], MAX_STEPS, "step_count_limit"), 1):
        row = fields(value, {"ordinal", "required", "prerequisites", "source_plan_sha256",
                             "expected_criteria_count", "required_criteria_count"},
                     "invalid_step_fields")
        require(type(row["ordinal"]) is int and row["ordinal"] == ordinal, "noncanonical_step_ordinal")
        require(type(row["required"]) is bool, "invalid_required_flag")
        # The exact ordered prerequisite list is canonical: only earlier
        # ordinals, strictly increasing, so alternatives cannot hash alike.
        prereqs = tuple(integer(item, 1, ordinal - 1, "invalid_prerequisite_ordinal")
                        for item in bounded_list(row["prerequisites"], MAX_STEPS - 1, "prerequisite_count_limit"))
        require(tuple(sorted(set(prereqs))) == prereqs, "noncanonical_prerequisite_order")
        total_edges += len(prereqs)
        require(total_edges <= MAX_EDGES, "total_prerequisite_limit")
        count = integer(row["expected_criteria_count"], 1, MAX_TOTAL_CRITERIA,
                        "invalid_expected_criteria_count")
        selected = integer(row["required_criteria_count"], 0, count, "invalid_required_criteria_count")
        total_criteria += count
        require(total_criteria <= MAX_TOTAL_CRITERIA, "total_expected_criteria_limit")
        steps.append(Step(ordinal, row["required"], prereqs, digest(row["source_plan_sha256"]), count, selected))
    require(any(step.required for step in steps), "required_step_missing")
    require(workflow_hash(plan) == plan_digest, "workflow_plan_digest_mismatch")
    observations: dict[int, Observation] = {}
    total_observed_criteria = 0
    for value in bounded_list(root["observations"], MAX_STEPS, "observation_count_limit"):
        row = fields(value, {"step", "run_id", "workflow_plan_sha256", "capture",
                             "start_sequence", "end_sequence", "source_envelope"},
                     "invalid_observation_fields")
        step = integer(row["step"], 1, len(steps), "invalid_observation_step")
        require(step not in observations, "duplicate_step_observation")
        capture = enum(row["capture"], CAPTURES, "invalid_capture_state")
        declared_run = identifier(row["run_id"], nullable=True)
        declared_hash = digest(row["workflow_plan_sha256"], nullable=True)
        start, end = sequence(row["start_sequence"]), sequence(row["end_sequence"])
        raw_source = row["source_envelope"]
        source = None
        if capture != "recorded":
            require(start is None and end is None and raw_source is None,
                    "uncaptured_step_has_sequence_or_evidence")
        elif raw_source is not None:
            source = read_source(raw_source)
            total_observed_criteria += len(source.plan["expected"])
            require(total_observed_criteria <= MAX_TOTAL_CRITERIA, "total_source_criteria_limit")
        observations[step] = Observation(capture, declared_run, declared_hash, start, end, source)
    manifest = Manifest(run_id, plan_digest, tuple(steps), observations)
    # Chronology labels are one declared total order, not timestamps.
    # Only correlated recorded observations participate: an unrelated run
    # cannot corrupt the valid scope's sequence with its own labels.
    seen_sequences: set[int] = set()
    for step in manifest.steps:
        item = manifest.observations.get(step.ordinal)
        if attribution(manifest, step, item)[0] == "correlated":
            for value in (item.start_sequence, item.end_sequence):
                if value is not None:
                    require(value not in seen_sequences, "duplicate_correlated_sequence")
                    seen_sequences.add(value)
    return manifest


def attribution(manifest: Manifest, step: Step, observation: Observation | None) -> tuple[str, str | None]:
    if observation is None:
        return "unavailable", "step_observation_missing"
    if ((observation.run_id is not None and observation.run_id != manifest.run_id)
            or (observation.workflow_plan_sha256 is not None
                and observation.workflow_plan_sha256 != manifest.plan_digest)):
        return "mismatch", "workflow_identity_mismatch"
    if observation.run_id is None or observation.workflow_plan_sha256 is None:
        return "unknown", "workflow_identity_unknown"
    if observation.capture != "recorded":
        return "unavailable", "capture_" + observation.capture
    if observation.source is None:
        return "unknown", "source_envelope_missing"
    if observation.source.plan_sha256 != step.source_plan_sha256:
        return "mismatch", "source_plan_mismatch"
    expected = observation.source.plan["expected"]
    if len(expected) != step.expected_criteria_count or sum(case["required"] for case in expected) != step.required_criteria_count:
        return "mismatch", "source_criterion_count_mismatch"
    return "correlated", None


def fictional_comparison(source: CommonSource) -> dict[str, int]:
    """Only demo declarations; common summary remains unchanged and unverified."""
    counts: Counter[str] = Counter()
    for case in source.plan["expected"]:
        required = case["required"]
        result = source.results.get(case["ordinal"])
        if result is None:
            counts["missing_required" if required else "missing_optional"] += 1
            continue
        # Common validation requires present evidence for completed pass/fail.
        completed_comparison = (result["execution"] == "completed"
                                and result["criterion"] in ("pass", "fail"))
        if completed_comparison:
            counts["fictional_pass_declared" if result["criterion"] == "pass"
                   else "fictional_failure_declared"] += 1
            if required:
                counts["required_fictional_comparison_declarations"] += 1
        elif not required and result["execution"] == "not_run":
            counts["skipped_optional"] += 1
        else:
            counts["unresolved_required" if required else "unresolved_submitted_optional"] += 1
    return {key: counts[key] for key in (
        "fictional_pass_declared", "fictional_failure_declared",
        "required_fictional_comparison_declarations", "missing_required", "missing_optional",
        "skipped_optional", "unresolved_required", "unresolved_submitted_optional",
    )}


def step_sequence(item: Observation | None, state: str) -> str:
    if state != "correlated" or item.start_sequence is None or item.end_sequence is None:
        return "unknown"
    return "ordered" if item.start_sequence < item.end_sequence else "out_of_order"


def required_scope(steps: tuple[Step, ...]) -> set[int]:
    result = {step.ordinal for step in steps if step.required}
    for step in reversed(steps):
        if step.ordinal in result:
            result.update(step.prerequisites)
    return result


def projection(rows: list[dict[str, Any]]) -> dict[str, Any]:
    state_counts = Counter(row["status"] for row in rows)
    edge_counts = Counter(edge["status"] for row in rows for edge in row["prerequisite_orders"])
    issues = Counter(code for row in rows for code in row["issue_codes"])
    unknown = Counter(code for row in rows for code in row["uncertainty_codes"])
    return {
        "step_count": len(rows),
        "correlated_step_count": sum(row["attribution"] == "correlated" for row in rows),
        "status": "fictional_discrepancy_declared" if state_counts["fictional_discrepancy_declared"]
                  else "incomplete_declaration" if any(row["has_uncertainty"] for row in rows)
                  else "no_fictional_discrepancy_listed",
        "coverage": "partial_or_unknown_declaration" if any(row["has_uncertainty"] for row in rows)
                    else "complete_synthetic_declaration",
        "step_status_counts": {state: state_counts[state] for state in STEP_STATES},
        "edge_order_counts": {state: edge_counts[state] for state in ("ordered", "out_of_order", "unknown")},
        "issue_step_counts": {code: issues[code] for code in ISSUE_CODES},
        "uncertain_step_counts": {code: unknown[code] for code in UNKNOWN_CODES},
    }


def base_report() -> dict[str, Any]:
    return {
        "schema_version": 1, "report_type": "synthetic_workflow_composition",
        "verification": "offline_unverified_input", "gate": "indeterminate",
        "actual_workflow_execution": "not_performed", "actual_e2e_coverage": "not_established",
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    closure = required_scope(manifest.steps)
    attributions = {step.ordinal: attribution(manifest, step, manifest.observations.get(step.ordinal))
                    for step in manifest.steps}
    sequences = {step.ordinal: step_sequence(manifest.observations.get(step.ordinal),
                                              attributions[step.ordinal][0])
                 for step in manifest.steps}
    rows: list[dict[str, Any]] = []
    for step in manifest.steps:
        item = manifest.observations.get(step.ordinal)
        attributed, reason = attributions[step.ordinal]
        issues: set[str] = set()
        unknowns: set[str] = set()
        if reason is not None:
            unknowns.add(reason)
        if item is not None and item.capture != "recorded":
            unknowns.add("capture_" + item.capture)
        summary = fictional = None
        if attributed == "correlated":
            summary = item.source.public_summary
            fictional = fictional_comparison(item.source)
            if fictional["fictional_failure_declared"]:
                issues.add("source_fictional_failure_declared")
            if step.required_criteria_count == 0:
                unknowns.add("source_required_criteria_absent")
            if fictional["missing_required"] or fictional["unresolved_required"]:
                unknowns.add("source_required_declarations_unresolved")
            if fictional["unresolved_submitted_optional"]:
                unknowns.add("source_optional_declarations_unresolved")
        sequence_state = sequences[step.ordinal]
        if sequence_state == "unknown":
            unknowns.add("sequence_unavailable")
        elif sequence_state == "out_of_order":
            issues.add("step_sequence_reversed")
        edge_rows = []
        for predecessor in step.prerequisites:
            prev = manifest.observations.get(predecessor)
            if sequences[predecessor] != "ordered" or sequence_state != "ordered":
                order = "unknown"
                unknowns.add("prerequisite_sequence_unknown")
            elif prev.end_sequence < item.start_sequence:
                order = "ordered"
            else:
                order = "out_of_order"
                issues.add("prerequisite_sequence_reversed")
            edge_rows.append({"predecessor": predecessor, "status": order})
        rows.append({
            "step": step.ordinal,
            "declared_required": step.required,
            "required_workflow_scope": step.ordinal in closure,
            "capture": "missing" if item is None else item.capture,
            "attribution": attributed,
            "declared_expected_source_criteria": step.expected_criteria_count,
            "declared_required_source_criteria": step.required_criteria_count,
            "source_common_summary": summary,
            "fictional_source_comparison_counts": fictional,
            "sequence_order": sequence_state,
            "prerequisite_orders": edge_rows,
            "issue_codes": [code for code in ISSUE_CODES if code in issues],
            "uncertainty_codes": [code for code in UNKNOWN_CODES if code in unknowns],
            "has_uncertainty": bool(unknowns),
            "status": "fictional_discrepancy_declared" if issues
                      else "incomplete_declaration" if unknowns
                      else "no_fictional_discrepancy_listed",
        })
    return {
        **base_report(), "input_status": "evaluated", "source_kind": "synthetic",
        "declared_required_steps": sum(step.required for step in manifest.steps),
        "required_closure_steps": len(closure),
        "all_steps": projection(rows),
        "required_scope": projection([row for row in rows if row["required_workflow_scope"]]),
        "steps": rows,
    }


def invalid(reason: str) -> dict[str, Any]:
    return {**base_report(), "input_status": "invalid", "reason_code": reason}


def evaluate_bytes(data: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(decode(data)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(report: dict[str, Any]) -> bytes:
    return canonical(report) + b"\n"


def main(args: list[str]) -> int:
    if args:
        sys.stderr.write("Usage: python3 -B workflow_composition.py < synthetic-workflow.json\n")
        return 2
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    except OSError:
        code, report = 1, invalid("input_read_error")
    else:
        code, report = evaluate_bytes(raw)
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
