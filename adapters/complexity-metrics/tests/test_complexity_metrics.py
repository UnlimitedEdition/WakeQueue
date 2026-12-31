"""Synthetic graph arithmetic, coverage and strict local transport controls."""
from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import complexity_metrics as app
from fixture_builder import build, chain, graph, manifest, observed


def enc(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def one(cfg=None, threshold=2):
    return manifest((("fiction", True),), [observed("fiction", chain() if cfg is None else cfg)], threshold)


def dense(node_count, edge_count):
    nodes = ["entry"] + [f"q{i:04d}" for i in range(node_count - 2)] + ["exit"]
    transitions = list(zip(nodes, nodes[1:]))
    transitions.extend([(nodes[0], nodes[1])] * (edge_count - len(transitions)))
    return graph(nodes, transitions)


class EvaluationTests(unittest.TestCase):
    def evaluate(self, raw):
        code, report = app.evaluate_bytes(enc(raw))
        self.assertEqual(code, 0, report)
        self.assertEqual(report["input_status"], "evaluated")
        self.assertEqual(report["verification"], "offline_unverified_input")
        self.assertEqual(report["gate"], "indeterminate")
        for flag in ("actual_source_parsed", "actual_code_complexity_established",
                     "actual_path_feasibility_established"):
            self.assertIs(report[flag], False)
        for name, rows in (
            ("all_functions", report["functions"]),
            ("required_functions", [v for v in report["functions"] if v["required"]]),
            ("advisory_functions", [v for v in report["functions"] if not v["required"]]),
        ):
            project = report[name]
            self.assertEqual(project["function_count"], len(rows))
            self.assertEqual(sum(project["function_state_counts"].values()), len(rows))
            self.assertEqual(sum(project["threshold_state_counts"].values()), len(rows))
            for state, count in project["function_state_counts"].items():
                self.assertEqual(count, sum(row["state"] == state for row in rows))
            for state, count in project["threshold_state_counts"].items():
                self.assertEqual(count, sum(row["threshold_status"] == state for row in rows))
        return report

    def metrics(self, cfg, threshold=2):
        return self.evaluate(one(cfg, threshold))["functions"][0]["declared_graph_metrics"]

    def test_frozen_synthetic_reproducible(self):
        raw = (ROOT / "fixtures" / "synthetic.json").read_bytes()
        self.assertEqual(app.decode(raw), build())
        report = self.evaluate(build())
        self.assertEqual([r["state"] for r in report["functions"]], [
            "provided_computable", "provided_computable", "provided_computable",
            "provided_computable", "provided_computable", "provided_noncomputable",
            "provided_noncomputable", "blocked", "not_run", "missing",
        ])
        values = [None if row["declared_graph_metrics"] is None else
                  row["declared_graph_metrics"]["cyclomatic_graph_complexity"]
                  for row in report["functions"]]
        self.assertEqual(values, [1, 2, 2, 2, 3, None, None, None, None, None])
        self.assertEqual(report["required_functions"]["threshold_state_counts"],
                         {"within_declared_threshold": 4, "exceeds_declared_threshold": 0,
                          "threshold_unknown": 0, "not_evaluated": 3})
        self.assertEqual(report["advisory_functions"]["threshold_state_counts"]["exceeds_declared_threshold"], 1)

    def test_single_transition_and_chain(self):
        for cfg, n, e in (
            (graph(("entry", "exit"), (("entry", "exit"),)), 2, 1),
            (chain(), 3, 2),
        ):
            r = self.metrics(cfg)
            self.assertEqual((r["node_count"], r["transition_count"]), (n, e))
            self.assertEqual(r["cyclomatic_graph_complexity"], 1)
            self.assertEqual(r["branch_excess"], 0)
            self.assertEqual(r["maximum_out_degree"], 1)
            self.assertEqual(r["multi_transition_node_count"], 0)

    def test_parallel_transitions_count_as_declared_multigraph(self):
        cfg = graph(("entry", "exit"), (("entry", "exit"),)*4)
        r = self.metrics(cfg)
        self.assertEqual(r["transition_count"], 4)
        self.assertEqual(r["maximum_out_degree"], 4)
        self.assertEqual(r["multi_transition_node_count"], 1)
        self.assertEqual(r["branch_excess"], 3)
        self.assertEqual(r["cyclomatic_graph_complexity"], 4)

    def test_parallel_same_endpoint_distinct_edge_ids_and_reordering(self):
        cfg = graph(("entry", "branch", "exit"), (("entry", "branch"), ("branch", "exit"),
                                                ("branch", "exit")))
        original = self.metrics(cfg)
        cfg["nodes"].reverse()
        cfg["edges"].reverse()
        self.assertEqual(self.metrics(cfg), original)

    def test_diamond_and_distinct_merge(self):
        cfg = graph(("entry", "a", "b", "join", "exit"),
                    (("entry", "a"), ("entry", "b"), ("a", "join"), ("b", "join"),
                     ("join", "exit")))
        r = self.metrics(cfg)
        self.assertEqual(r["cyclomatic_graph_complexity"], 2)
        self.assertEqual(r["multi_transition_node_count"], 1)
        self.assertEqual(r["branch_excess"], 1)

    def test_loop_with_graph_exit_path_not_actual_termination(self):
        cfg = graph(("entry", "loop", "exit"),
                    (("entry", "loop"), ("loop", "loop"), ("loop", "exit")))
        r = self.metrics(cfg)
        self.assertEqual(r["cyclomatic_graph_complexity"], 2)
        self.assertEqual(r["can_reach_exit_count"], 3)

    def test_nested_cycle_with_exit_branch(self):
        cfg = graph(("entry", "a", "b", "exit"),
                    (("entry", "a"), ("a", "b"), ("b", "a"), ("b", "exit"),
                     ("a", "exit"), ("b", "b")))
        r = self.metrics(cfg)
        self.assertEqual(r["cyclomatic_graph_complexity"], 4)
        self.assertEqual(r["multi_transition_node_count"], 2)
        self.assertEqual(r["branch_excess"], 3)

    def test_blocked_scc_reachable_but_no_exit_path_is_noncomputable(self):
        cfg = graph(("entry", "fork", "trap", "exit"), (("entry", "fork"),
                    ("fork", "exit"), ("fork", "trap"), ("trap", "trap")))
        row = self.evaluate(one(cfg))["functions"][0]
        r = row["declared_graph_metrics"]
        self.assertEqual(row["state"], "provided_noncomputable")
        self.assertEqual(row["threshold_status"], "not_evaluated")
        self.assertEqual(r["normalization_issue_codes"], ["nodes_without_path_to_exit"])
        self.assertEqual(r["reachable_from_entry_count"], 4)
        self.assertEqual(r["without_exit_path_count"], 1)
        self.assertIsNone(r["cyclomatic_graph_complexity"])
        self.assertIsNone(r["branch_excess"])

    def test_disconnected_unreachable_graph_can_reach_exit(self):
        cfg = graph(("entry", "orphan", "exit"), (("entry", "exit"), ("orphan", "exit")))
        r = self.metrics(cfg)
        self.assertEqual(r["normalization_issue_codes"], ["nodes_unreachable_from_entry"])
        self.assertEqual(r["unreachable_from_entry_count"], 1)
        self.assertEqual(r["without_exit_path_count"], 0)
        self.assertIsNone(r["cyclomatic_graph_complexity"])

    def test_zero_edges_no_negative_complexity(self):
        r = self.metrics(graph(("entry", "exit"), ()))
        self.assertEqual(r["transition_count"], 0)
        self.assertEqual(r["maximum_out_degree"], 0)
        self.assertEqual(r["normalization_issue_codes"],
                         ["nodes_unreachable_from_entry", "nodes_without_path_to_exit"])
        self.assertIsNone(r["cyclomatic_graph_complexity"])

    def test_entry_and_exit_self_loops_noncomputable(self):
        for transition, reason in ((("entry", "entry"), "entry_has_incoming_transition"),
                                   (("exit", "exit"), "exit_has_outgoing_transition"),
                                   (("exit", "entry"), "entry_has_incoming_transition")):
            r = self.metrics(graph(("entry", "exit"), (("entry", "exit"), transition)))
            self.assertIn(reason, r["normalization_issue_codes"])
            self.assertIsNone(r["cyclomatic_graph_complexity"])

    def test_multiple_normalization_reasons_preserved(self):
        cfg = graph(("entry", "exit", "orphan"), (("entry", "entry"), ("exit", "exit")))
        r = self.metrics(cfg)
        self.assertEqual(r["normalization_issue_codes"], list(app.GRAPH_REASONS))
        self.assertEqual(r["entry_incoming_transition_count"], 1)
        self.assertEqual(r["exit_outgoing_transition_count"], 1)
        self.assertEqual(r["unreachable_from_entry_count"], 2)
        self.assertEqual(r["without_exit_path_count"], 2)

    def test_threshold_below_equal_above_and_unknown(self):
        cfg = graph(("entry", "exit"), (("entry", "exit"),)*3)
        for limit, expected in ((2, "exceeds_declared_threshold"), (3, "within_declared_threshold"),
                                (4, "within_declared_threshold"), (None, "threshold_unknown")):
            r = self.evaluate(one(cfg, limit))
            self.assertEqual(r["functions"][0]["threshold_status"], expected)
            self.assertEqual(r["functions"][0]["declared_graph_metrics"]["cyclomatic_graph_complexity"], 3)
            self.assertEqual(r["all_functions"]["graph_arithmetic_coverage"], "complete_declared_graphs")
            self.assertEqual(r["all_functions"]["threshold_comparison_coverage"],
                             "partial_or_unknown_declaration" if limit is None else "complete_declared_comparisons")
            self.assertEqual(r["advisory_functions"]["graph_arithmetic_coverage"], "none_declared")

    def test_missing_blocked_and_not_run_separate(self):
        expected = [("a", True), ("b", True), ("c", False)]
        r = self.evaluate(manifest(expected, [observed("b", capture="blocked"),
                                              observed("c", capture="not_run")]))
        self.assertEqual([row["state"] for row in r["functions"]], ["missing", "blocked", "not_run"])
        self.assertTrue(all(row["declared_graph_metrics"] is None for row in r["functions"]))
        self.assertEqual(r["required_functions"]["threshold_state_counts"]["not_evaluated"], 2)

    def test_required_and_optional_coverage_independent(self):
        r = self.evaluate(manifest([("a", True), ("b", False)], [observed("a", chain())]))
        self.assertEqual(r["required_functions"]["graph_arithmetic_coverage"], "complete_declared_graphs")
        self.assertEqual(r["advisory_functions"]["graph_arithmetic_coverage"], "partial_or_unknown_declaration")
        self.assertEqual(r["all_functions"]["function_state_counts"]["missing"], 1)

    def test_declared_function_order_not_observation_order(self):
        raw = build()
        report = self.evaluate(raw)
        raw["observations"].reverse()
        self.assertEqual(self.evaluate(raw), report)

    def test_max_individual_graph(self):
        r = self.metrics(dense(500, 2000), 1502)
        self.assertEqual(r["node_count"], 500)
        self.assertEqual(r["transition_count"], 2000)
        self.assertEqual(r["cyclomatic_graph_complexity"], 1502)
        self.assertEqual(r["branch_excess"], 1501)

    def test_exact_total_component_limit(self):
        counts = [(500, 2000)] * 4 + [(500, 1500)]
        expected = [(f"cfg-{i}", i == 0) for i in range(len(counts))]
        raw = manifest(expected, [observed(identity, dense(n, e))
                                  for (identity, _), (n, e) in zip(expected, counts)])
        self.assertEqual(self.evaluate(raw)["all_functions"]["function_state_counts"]["provided_computable"], 5)
        raw["observations"][-1]["graph"]["edges"].append(
            {"id": "extra-edge", "from": "entry", "to": "exit"})
        code, report = app.evaluate_bytes(enc(raw))
        self.assertEqual((code, report["reason_code"]), (1, "total_graph_component_limit"))

    def test_max_functions(self):
        expect = [(f"cfg-{i}", i % 2 == 0) for i in range(256)]
        raw = manifest(expect, [])
        self.assertEqual(self.evaluate(raw)["all_functions"]["function_state_counts"]["missing"], 256)

    def test_no_raw_identifiers_or_graph_topology_output(self):
        marker = "private-marker-qa"
        cfg = graph((marker+"-a", marker+"-b"), ((marker+"-a", marker+"-b"),),
                    entry=marker+"-a", exit_node=marker+"-b")
        cfg["edges"][0]["id"] = marker+"-edge"
        raw = manifest([(marker+"-function", True)], [observed(marker+"-function", cfg)])
        result = app.encode(self.evaluate(raw))
        self.assertNotIn(marker.encode(), result)
        self.assertNotIn(b'"edges"', result)
        self.assertNotIn(b'"nodes"', result)


class InvalidTests(unittest.TestCase):
    def reject(self, raw, reason=None):
        code, report = app.evaluate_bytes(raw if type(raw) is bytes else enc(raw))
        self.assertEqual(code, 1)
        self.assertEqual(report["input_status"], "invalid")
        self.assertEqual(report["gate"], "indeterminate")
        self.assertNotIn("functions", report)
        if reason:
            self.assertEqual(report["reason_code"], reason)

    def test_malformed_fixture(self):
        self.reject((ROOT / "fixtures" / "malformed.json").read_bytes(), "transition_endpoint_absent")

    def test_duplicate_edge_identity_even_distinct_endpoints(self):
        raw = one()
        raw["observations"][0]["graph"]["edges"][1]["id"] = raw["observations"][0]["graph"]["edges"][0]["id"]
        self.reject(raw, "duplicate_transition_id")

    def test_duplicate_nodes_and_invalid_boundaries(self):
        cfg = chain()
        cfg["nodes"].append("body")
        self.reject(one(cfg), "duplicate_graph_node")
        cfg = chain()
        cfg["entry"] = "absent"
        self.reject(one(cfg), "entry_or_exit_absent")
        cfg = chain()
        cfg["exit"] = "entry"
        self.reject(one(cfg), "entry_and_exit_must_differ")

    def test_unknown_transition_endpoints(self):
        for field in ("from", "to"):
            cfg = chain()
            cfg["edges"][0][field] = "unknown"
            self.reject(one(cfg), "transition_endpoint_absent")

    def test_exact_observation_capture_state(self):
        raw = one()
        raw["observations"][0]["graph"] = None
        self.reject(raw, "provided_capture_missing_graph")
        for capture in ("blocked", "not_run"):
            raw = one()
            raw["observations"][0]["capture"] = capture
            self.reject(raw, "uncaptured_function_has_graph")

    def test_duplicate_unknown_and_missing_expected_scope(self):
        raw = one()
        raw["expected_functions"].append(raw["expected_functions"][0])
        self.reject(raw, "duplicate_expected_function")
        raw = one()
        raw["observations"].append(raw["observations"][0])
        self.reject(raw, "duplicate_function_observation")
        raw = one()
        raw["observations"][0]["function_id"] = "unknown"
        self.reject(raw, "observation_function_not_expected")
        raw = one()
        raw["expected_functions"][0]["required"] = False
        self.reject(raw, "required_function_missing")
        raw = one()
        raw["expected_functions"] = []
        self.reject(raw, "expected_function_count_limit")

    def test_strict_source_and_policy_types(self):
        for threshold in (True, 0, -1, 2001, "2"):
            raw = one(threshold=threshold)
            self.reject(raw, "invalid_cyclomatic_threshold")
        for key, value, reason in (("source_kind", "recorded", "unsupported_source_kind"),
                                   ("schema_version", True, "unsupported_version"),
                                   ("schema_version", 2, "unsupported_version")):
            raw = one()
            raw[key] = value
            self.reject(raw, reason)
        raw = one()
        raw["expected_functions"][0]["required"] = 1
        self.reject(raw, "invalid_required_flag")

    def test_id_constraints_at_every_position(self):
        for bad in ("Upper", "", ".local", "a..b", "a.", "a/b", "a\x00b", "a"*81):
            raw = one()
            raw["observations"][0]["graph"]["edges"][0]["id"] = bad
            self.reject(raw, "invalid_opaque_identifier")
        raw = one()
        raw["expected_functions"][0]["id"] = "private-mark😀"
        self.reject(raw, "invalid_opaque_identifier")

    def test_unknown_fields_and_positional_objects(self):
        raw = one()
        raw["private-extra"] = "private-extra"
        self.reject(raw, "invalid_manifest_fields")
        raw = one()
        raw["observations"][0]["graph"] = []
        self.reject(raw, "invalid_graph_fields")
        raw = one()
        raw["observations"][0]["graph"]["edges"][0]["private-extra"] = None
        self.reject(raw, "invalid_graph_edge_fields")

    def test_individual_function_node_edge_caps(self):
        self.reject(one(dense(501, 500)), "graph_node_count_limit")
        self.reject(one(dense(500, 2001)), "graph_edge_count_limit")
        self.reject(manifest([(f"cfg-{i}", True) for i in range(257)], []), "expected_function_count_limit")
        raw = one()
        raw["observations"] = [raw["observations"][0]] * 257
        self.reject(raw, "observation_count_limit")

    def test_strict_original_bytes(self):
        for payload, reason in (
            (b'{"private":1,"private":2}', "duplicate_json_member"),
            (b'{"private":1,"priva\\u0074e":2}', "duplicate_json_member"),
            (b'{"x":{"y":1,"y":2}}', "duplicate_json_member"),
            (b'{"x":0.5}', "noninteger_numeric_literal"),
            (b'{"x":1e2}', "noninteger_numeric_literal"),
            (b'{"x":NaN}', "noninteger_numeric_literal"),
            (b'{"x":12345678901}', "integer_literal_limit"),
            (b'\xff', "malformed_json"),
            (b'{}{}', "malformed_json"),
            (b'['*25+b'0'+b']'*25, "input_structure_limit"),
            (b'['+b'0,'*app.MAX_VALUES+b'0]', "input_structure_limit"),
        ):
            self.reject(payload, reason)

    def test_exact_and_over_byte_limit(self):
        data = enc(one())
        padded = data + b" " * (app.MAX_INPUT - len(data))
        code, report = app.evaluate_bytes(padded)
        self.assertEqual(code, 0)
        self.assertEqual(report["functions"][0]["declared_graph_metrics"]["cyclomatic_graph_complexity"], 1)
        self.reject(padded+b" ", "input_byte_limit")

    def test_cli_fixed_error_and_no_raw_argument(self):
        invoke = [sys.executable, "-B", str(ROOT / "complexity_metrics.py")]
        p = subprocess.run(invoke, input=enc(build()), capture_output=True, check=True)
        self.assertFalse(p.stderr)
        self.assertEqual(p.stdout, app.encode(app.evaluate_bytes(enc(build()))[1]))
        p = subprocess.run(invoke, input=b'{"private-probe":true}', capture_output=True)
        self.assertEqual(p.returncode, 1)
        self.assertNotIn(b"private-probe", p.stdout+p.stderr)
        p = subprocess.run(invoke+["private-probe"], capture_output=True)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(b"private-probe", p.stdout+p.stderr)

    def test_stdin_failure_and_output_bound(self):
        fake_in = Mock()
        fake_in.buffer.read.side_effect = OSError("private-marker")
        fake_out = Mock()
        fake_out.buffer = io.BytesIO()
        with patch.object(app.sys, "stdin", fake_in), patch.object(app.sys, "stdout", fake_out):
            self.assertEqual(app.main([]), 1)
        self.assertEqual(json.loads(fake_out.buffer.getvalue())["reason_code"], "input_read_error")
        self.assertNotIn(b"private-marker", fake_out.buffer.getvalue())
        fake_in.buffer = io.BytesIO(enc(one()))
        fake_out.buffer = io.BytesIO()
        with patch.object(app.sys, "stdin", fake_in), patch.object(app.sys, "stdout", fake_out), patch.object(app, "MAX_OUTPUT", 1000):
            self.assertEqual(app.main([]), 1)
        self.assertEqual(json.loads(fake_out.buffer.getvalue())["reason_code"], "output_byte_limit")


if __name__ == "__main__":
    unittest.main()
