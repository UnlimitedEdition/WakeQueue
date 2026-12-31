#!/usr/bin/env python3
"""Bounded graph arithmetic over explicitly supplied fictional CFGs."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import re
import sys
from typing import Any

SCHEMA_VERSION = 1
MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 2 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 100_000
MAX_FUNCTIONS = 256
MAX_NODES = 500
MAX_EDGES = 2_000
MAX_GRAPH_COMPONENTS = 12_000
ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,79}\Z")
CAPTURES = ("provided", "blocked", "not_run")
FUNCTION_STATES = ("provided_computable", "provided_noncomputable", "missing", "blocked", "not_run")
THRESHOLD_STATES = ("within_declared_threshold", "exceeds_declared_threshold",
                    "threshold_unknown", "not_evaluated")
GRAPH_REASONS = ("entry_has_incoming_transition", "exit_has_outgoing_transition",
                 "nodes_unreachable_from_entry", "nodes_without_path_to_exit")


class InputIssue(ValueError):
    """Fixed diagnostic, never a raw source-language error."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def fields(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, reason)
    return value


def array(value: Any, minimum: int, maximum: int, reason: str) -> list[Any]:
    require(type(value) is list and minimum <= len(value) <= maximum, reason)
    return value


def integer(value: Any, minimum: int, maximum: int, reason: str) -> int:
    require(type(value) is int and minimum <= value <= maximum, reason)
    return value


def enum(value: Any, allowed: tuple[str, ...], reason: str) -> str:
    require(type(value) is str and value in allowed, reason)
    return value


def identifier(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), "invalid_opaque_identifier")
    return value


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(token: str) -> int:
    require(len(token.lstrip("-")) <= 10, "integer_literal_limit")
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


@dataclass(frozen=True)
class ExpectedFunction:
    identity: str
    required: bool


@dataclass(frozen=True)
class Graph:
    # Adjacency lists intentionally retain multiplicity. Distinct edge IDs
    # may declare two transitions with the same ordered endpoints.
    entry: str
    exit: str
    nodes: tuple[str, ...]
    transitions: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Observation:
    capture: str
    graph: Graph | None


@dataclass(frozen=True)
class Manifest:
    expected: tuple[ExpectedFunction, ...]
    max_cyclomatic: int | None
    observations: dict[str, Observation]


def parse_graph(value: Any) -> Graph:
    row = fields(value, {"entry", "exit", "nodes", "edges"}, "invalid_graph_fields")
    entry, exit_node = identifier(row["entry"]), identifier(row["exit"])
    require(entry != exit_node, "entry_and_exit_must_differ")
    nodes = tuple(identifier(node) for node in
                  array(row["nodes"], 2, MAX_NODES, "graph_node_count_limit"))
    node_set = set(nodes)
    require(len(node_set) == len(nodes), "duplicate_graph_node")
    require(entry in node_set and exit_node in node_set, "entry_or_exit_absent")
    transitions = []
    seen_edges: set[str] = set()
    for raw in array(row["edges"], 0, MAX_EDGES, "graph_edge_count_limit"):
        edge = fields(raw, {"id", "from", "to"}, "invalid_graph_edge_fields")
        edge_id = identifier(edge["id"])
        start, end = identifier(edge["from"]), identifier(edge["to"])
        require(edge_id not in seen_edges, "duplicate_transition_id")
        require(start in node_set and end in node_set, "transition_endpoint_absent")
        seen_edges.add(edge_id)
        transitions.append((start, end))
    return Graph(entry, exit_node, nodes, tuple(transitions))


def validate(value: Any) -> Manifest:
    root = fields(value, {"schema_version", "source_kind", "expected_functions", "policy",
                          "observations"}, "invalid_manifest_fields")
    require(type(root["schema_version"]) is int and root["schema_version"] == SCHEMA_VERSION,
            "unsupported_version")
    require(type(root["source_kind"]) is str and root["source_kind"] == "synthetic",
            "unsupported_source_kind")
    policy = fields(root["policy"], {"max_cyclomatic"}, "invalid_policy_fields")
    limit = policy["max_cyclomatic"]
    if limit is not None:
        limit = integer(limit, 1, MAX_EDGES, "invalid_cyclomatic_threshold")
    expected: list[ExpectedFunction] = []
    expected_ids: set[str] = set()
    for raw in array(root["expected_functions"], 1, MAX_FUNCTIONS, "expected_function_count_limit"):
        row = fields(raw, {"id", "required"}, "invalid_expected_function_fields")
        identity = identifier(row["id"])
        require(identity not in expected_ids, "duplicate_expected_function")
        require(type(row["required"]) is bool, "invalid_required_flag")
        expected_ids.add(identity)
        expected.append(ExpectedFunction(identity, row["required"]))
    require(any(item.required for item in expected), "required_function_missing")

    observations: dict[str, Observation] = {}
    components = 0
    for raw in array(root["observations"], 0, MAX_FUNCTIONS, "observation_count_limit"):
        row = fields(raw, {"function_id", "capture", "graph"}, "invalid_observation_fields")
        identity = identifier(row["function_id"])
        require(identity in expected_ids, "observation_function_not_expected")
        require(identity not in observations, "duplicate_function_observation")
        capture = enum(row["capture"], CAPTURES, "invalid_capture_state")
        if capture == "provided":
            require(row["graph"] is not None, "provided_capture_missing_graph")
            graph = parse_graph(row["graph"])
            components += len(graph.nodes) + len(graph.transitions)
            require(components <= MAX_GRAPH_COMPONENTS, "total_graph_component_limit")
        else:
            require(row["graph"] is None, "uncaptured_function_has_graph")
            graph = None
        observations[identity] = Observation(capture, graph)
    return Manifest(tuple(expected), limit, observations)


def reachable(adjacency: dict[str, list[str]], start: str) -> set[str]:
    # Each vertex pushed once; multigraph edges contribute to counts but
    # duplicate targets cannot make reachability work unbounded.
    seen = {start}
    pending = [start]
    while pending:
        for node in adjacency[pending.pop()]:
            if node not in seen:
                seen.add(node)
                pending.append(node)
    return seen


def graph_metrics(graph: Graph) -> dict[str, Any]:
    forward: dict[str, list[str]] = {node: [] for node in graph.nodes}
    reverse: dict[str, list[str]] = {node: [] for node in graph.nodes}
    for start, end in graph.transitions:
        forward[start].append(end)
        reverse[end].append(start)

    nodes, edges = len(graph.nodes), len(graph.transitions)
    from_entry = reachable(forward, graph.entry)
    to_exit = reachable(reverse, graph.exit)
    incoming_entry = len(reverse[graph.entry])
    outgoing_exit = len(forward[graph.exit])
    reasons = [reason for reason, exists in zip(GRAPH_REASONS, (
        incoming_entry > 0, outgoing_exit > 0, len(from_entry) != nodes, len(to_exit) != nodes,
    )) if exists]

    # McCabe's E - N + 2 is valid for the single-entry/single-exit
    # connected declared CFG. The independent branch-excess formulation
    # agrees because every non-exit vertex has >=1 outgoing transition.
    # A graph can have an exit path and still not terminate in execution.
    complexity = branch_excess = None
    if not reasons:
        branch_excess = sum(len(forward[node]) - 1 for node in graph.nodes if node != graph.exit)
        complexity = edges - nodes + 2
        require(complexity >= 1 and complexity == branch_excess + 1, "graph_arithmetic_inconsistent")
    return {
        "node_count": nodes,
        "transition_count": edges,
        "entry_incoming_transition_count": incoming_entry,
        "exit_outgoing_transition_count": outgoing_exit,
        "reachable_from_entry_count": len(from_entry),
        "can_reach_exit_count": len(to_exit),
        "unreachable_from_entry_count": nodes - len(from_entry),
        "without_exit_path_count": nodes - len(to_exit),
        "multi_transition_node_count": sum(len(neighbors) > 1 for neighbors in forward.values()),
        "maximum_out_degree": max(len(neighbors) for neighbors in forward.values()),
        "normalization_issue_codes": reasons,
        "cyclomatic_graph_complexity": complexity,
        "branch_excess": branch_excess,
    }


def function_report(position: int, expected: ExpectedFunction,
                    observation: Observation | None, threshold: int | None) -> dict[str, Any]:
    capture = "missing" if observation is None else observation.capture
    metrics = None
    state = capture
    threshold_status = "not_evaluated"
    if capture == "provided":
        metrics = graph_metrics(observation.graph)
        complexity = metrics["cyclomatic_graph_complexity"]
        if complexity is None:
            state = "provided_noncomputable"
        else:
            state = "provided_computable"
            threshold_status = (
                "threshold_unknown" if threshold is None else
                "within_declared_threshold" if complexity <= threshold else "exceeds_declared_threshold"
            )
    return {
        "function_ordinal": position, "required": expected.required,
        "capture": capture, "state": state, "threshold_status": threshold_status,
        "declared_graph_metrics": metrics,
    }


def projection(rows: list[dict[str, Any]]) -> dict[str, Any]:
    states = Counter(row["state"] for row in rows)
    threshold = Counter(row["threshold_status"] for row in rows)
    graph_reasons = Counter(reason for row in rows if row["declared_graph_metrics"] is not None
                            for reason in row["declared_graph_metrics"]["normalization_issue_codes"])
    arithmetic_complete = states["provided_computable"] == len(rows)
    comparison_complete = (threshold["within_declared_threshold"] + threshold["exceeds_declared_threshold"]
                           == len(rows))
    return {
        "function_count": len(rows),
        "graph_arithmetic_coverage": ("none_declared" if not rows else
                                      "complete_declared_graphs" if arithmetic_complete else
                                      "partial_or_unknown_declaration"),
        "threshold_comparison_coverage": ("none_declared" if not rows else
                                          "complete_declared_comparisons" if comparison_complete else
                                          "partial_or_unknown_declaration"),
        "function_state_counts": {state: states[state] for state in FUNCTION_STATES},
        "threshold_state_counts": {state: threshold[state] for state in THRESHOLD_STATES},
        "normalization_issue_function_counts": {reason: graph_reasons[reason] for reason in GRAPH_REASONS},
    }


def report_base() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION, "report_type": "synthetic_cfg_complexity",
        "verification": "offline_unverified_input", "gate": "indeterminate",
        "actual_source_parsed": False, "actual_code_complexity_established": False,
        "actual_path_feasibility_established": False,
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    rows = [
        function_report(position, expected, manifest.observations.get(expected.identity),
                        manifest.max_cyclomatic)
        for position, expected in enumerate(manifest.expected, 1)
    ]
    return {
        **report_base(), "input_status": "evaluated", "source_kind": "synthetic",
        "declared_max_cyclomatic": manifest.max_cyclomatic,
        "all_functions": projection(rows),
        "required_functions": projection([row for row in rows if row["required"]]),
        "advisory_functions": projection([row for row in rows if not row["required"]]),
        "functions": rows,
    }


def invalid(reason: str) -> dict[str, Any]:
    return {**report_base(), "input_status": "invalid", "reason_code": reason}


def evaluate_bytes(data: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(decode(data)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args:
        sys.stderr.write("Usage: python3 -B complexity_metrics.py < fictional-cfg.json\n")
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
