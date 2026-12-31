from __future__ import annotations

import copy
import io
import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE))
from fixture_builder import build, index, key, required, snapshot
import index_contract as contract


def declaration(req=None, before=None, after=None):
    return {
        "schema_version": 1, "source": "synthetic", "policy": "literal_btree_prefix_v1",
        "requirements": [required("a")] if req is None else [req],
        "before": snapshot([index("a")] if before is None else before),
        "after": snapshot([index("a")] if after is None else after),
    }


class ContractTests(unittest.TestCase):
    def outcome(self, raw):
        report = contract.evaluate(raw)
        self.assertEqual(report["status"], "evaluated")
        return report["requirements"][0]

    def absent_after(self, replacement, req=None):
        result = self.outcome(declaration(req=req, after=[replacement]))
        self.assertEqual(result["after"]["state"], "shape_absent")

    def test_fixture_expected_counts_and_transitions(self):
        data = (MODULE / "fixtures/synthetic.json").read_bytes()
        self.assertEqual(contract.decode(data), build())
        report, rc = contract.run(data)
        self.assertEqual(rc, 0)
        self.assertEqual(report["counts"], {
            "before": {"shape_present": 6, "shape_absent": 5, "unknown": 0},
            "after": {"shape_present": 5, "shape_absent": 5, "unknown": 1},
            "transitions": {
                "retained_declared_shape": 1, "lost_declared_shape": 4, "gained_declared_shape": 4,
                "absent_both": 1, "unknown_comparison": 1,
            },
        })
        self.assertEqual([r["transition"] for r in report["requirements"]], [
            "retained_declared_shape", "lost_declared_shape", "gained_declared_shape",
            "absent_both", "unknown_comparison", "gained_declared_shape",
            "gained_declared_shape", "gained_declared_shape", "lost_declared_shape",
            "lost_declared_shape", "lost_declared_shape",
        ])
        self.assertEqual(report["comparison_coverage"], "partial")

    def test_replacement_id_does_not_imply_loss(self):
        result = self.outcome(declaration(after=[index("a", id="new_index")]))
        self.assertEqual(result["transition"], "retained_declared_shape")

    def test_exact_prefix_and_column_projections(self):
        req = required("a", columns=("payload", "first"))
        for replacement in (
            index("a", keys=[key("first"), key("payload")]),
            index("a", keys=[key("first"), key("spare")], includes=("payload",)),
        ):
            with self.subTest(replacement=replacement):
                result = self.outcome(declaration(req=req, after=[replacement]))
                self.assertEqual(result["after"]["state"], "shape_present")
        self.absent_after(index("a", includes=("payload",)), req=required(
            "a", keys=[key("first"), key("payload")]))

    def test_nonleading_key_not_a_prefix(self):
        self.absent_after(index("a", keys=[key("other"), key("first")]))

    def test_key_order_and_null_order_exact(self):
        for replacement in (key("first", order="desc"), key("first", nulls="first")):
            with self.subTest(replacement=replacement):
                self.absent_after(index("a", keys=[replacement]))

    def test_opclass_and_collation_exact(self):
        for replacement in (key("first", opclass="other_ops"), key("first", collation="some_collation")):
            with self.subTest(replacement=replacement):
                self.absent_after(index("a", keys=[replacement]))

    def test_expression_is_not_a_plain_column(self):
        self.absent_after(index("a", keys=[key("first", kind="expression")]))
        req = required("a", keys=[key("first", kind="expression")], columns=("first",))
        self.absent_after(index("a", keys=[key("first", kind="expression")]), req=req)
        result = self.outcome(declaration(req=req, after=[
            index("a", keys=[key("first", kind="expression")], includes=("first",))
        ]))
        self.assertEqual(result["after"]["state"], "shape_present")

    def test_predicate_literal_no_implication(self):
        self.absent_after(index("a", predicate_id="filtered"))
        self.absent_after(index("a"), req=required("a", predicate_id="filtered"))
        self.absent_after(index("a", predicate_id="different"), req=required("a", predicate_id="filtered"))

    def test_options_identity_exact(self):
        self.absent_after(index("a", options_id="different"))

    def test_known_wrong_relation_method_or_topology(self):
        for replacement in (index("a", relation_id="other_relation"),
                            index("a", method="hash"), index("a", topology="partitioned")):
            with self.subTest(replacement=replacement):
                self.absent_after(replacement)

    def test_known_invalid_flags_exclude(self):
        for flag in ("valid", "ready", "live"):
            with self.subTest(flag=flag):
                self.absent_after(index("a", **{flag: False}))

    def test_unknown_flags_or_definition_prevent_positive_or_negative(self):
        for replacement in (
            index("a", valid=None), index("a", ready=None), index("a", live=None),
            index("a", topology="unknown"), index("a", definition_complete=False),
            index("a", relation_id=None, definition_complete=False),
            index("a", method="unknown", definition_complete=False),
            index("a", keys=[], options_id=None, definition_complete=False),
        ):
            with self.subTest(replacement=replacement):
                result = self.outcome(declaration(after=[replacement]))
                self.assertEqual(result["after"]["state"], "unknown")
                self.assertEqual(result["after"]["reason_code"], "possible_unresolved_index")

    def test_unresolved_unrelated_index_does_not_block_absence(self):
        self.absent_after(index("a", relation_id="other", definition_complete=False))
        self.absent_after(index("a", valid=False, definition_complete=False))
        self.absent_after(index("a", keys=[key("different")], valid=None))
        self.absent_after(index("a", predicate_id="different", topology="unknown"))

    def test_known_witness_wins_under_partial_listing(self):
        raw = declaration(after=[index("a"), index("other", relation_id=None, definition_complete=False)])
        raw["after"]["coverage"] = "partial"
        report = contract.evaluate(raw)
        result = report["requirements"][0]["after"]
        self.assertEqual(result["state"], "shape_present")
        self.assertEqual(result["unresolved_index_count"], 1)
        self.assertEqual(result["matching_index_count"], 1)
        self.assertEqual(report["comparison_coverage"], "partial")

    def test_absence_requires_complete_listing(self):
        raw = declaration(after=[])
        for coverage in ("partial", "unknown"):
            with self.subTest(coverage=coverage):
                raw["after"]["coverage"] = coverage
                result = self.outcome(raw)
                self.assertEqual(result["after"]["state"], "unknown")
                self.assertEqual(result["after"]["reason_code"], "catalog_listing_incomplete")
        raw["after"]["coverage"] = "complete"
        self.assertEqual(self.outcome(raw)["transition"], "lost_declared_shape")

    def test_unknown_before_means_gained_not_established(self):
        raw = declaration(before=[])
        raw["before"]["coverage"] = "unknown"
        self.assertEqual(self.outcome(raw)["transition"], "unknown_comparison")

    def test_transition_truth_table(self):
        expected = (
            ("retained_declared_shape", "lost_declared_shape", "unknown_comparison"),
            ("gained_declared_shape", "absent_both", "unknown_comparison"),
            ("unknown_comparison", "unknown_comparison", "unknown_comparison"),
        )
        for i, j in itertools.product(range(3), repeat=2):
            self.assertEqual(contract.transition(contract.STATES[i], contract.STATES[j]), expected[i][j])

    def test_scope_version_comparability(self):
        for field, value, reason in (
            ("scope_id", None, "scope_identity_unknown"),
            ("scope_id", "other_scope", "scope_identity_mismatch"),
            ("server_major", None, "server_major_unknown"),
            ("server_major", 16, "server_major_mismatch"),
        ):
            raw = declaration()
            raw["after"][field] = value
            report = contract.evaluate(raw)
            self.assertEqual(report["status"], "inconclusive")
            self.assertEqual(report["reason_code"], reason)
            self.assertEqual(report["requirements"], [])

    def test_unsupported_policy_and_projection(self):
        raw = declaration()
        raw["policy"] = "guess"
        self.assertEqual(contract.evaluate(raw)["reason_code"], "unsupported_policy")
        raw = declaration()
        raw["after"]["normalization"] = "different"
        self.assertEqual(contract.evaluate(raw)["reason_code"], "unsupported_normalization")

    def test_ambiguous_or_inconsistent_complete_declarations(self):
        for modification, reason in (
            ({"keys": []}, "missing_index_keys"),
            ({"options_id": None}, "complete_definition_missing_identity"),
            ({"relation_id": None}, "complete_definition_missing_identity"),
            ({"method": "unknown"}, "complete_definition_missing_identity"),
            ({"includes": ["first", "first"]}, "duplicate_column_id"),
            ({"valid": 1}, "invalid_boolean"),
            ({"keys": [key("first", order="na")]}, "btree_order_not_explicit"),
        ):
            with self.subTest(modification=modification):
                report = contract.evaluate(declaration(after=[index("a", **modification)]))
                self.assertEqual(report["reason_code"], reason)
        raw = declaration()
        raw["after"]["coverage"] = "unknown"
        self.assertEqual(contract.evaluate(raw)["reason_code"], "unknown_catalog_has_items")

    def test_duplicates(self):
        raw = declaration(after=[index("a"), index("a")])
        self.assertEqual(contract.evaluate(raw)["reason_code"], "duplicate_index_id")
        raw = declaration()
        raw["requirements"] *= 2
        self.assertEqual(contract.evaluate(raw)["reason_code"], "duplicate_requirement_id")

    def test_duplicate_shapes_remain_witnesses_not_drop_advice(self):
        raw = declaration(after=[index("a", id="second"), index("a", id="first")])
        outcome = self.outcome(raw)
        self.assertEqual(outcome["after"]["matching_index_count"], 2)
        self.assertEqual(outcome["after"]["witness_ref"], "index_0001")
        self.assertEqual(outcome["transition"], "retained_declared_shape")
        self.assertNotIn("drop", json.dumps(outcome).lower())

    def test_determinism_under_array_reordering(self):
        raw = build()
        reversed_raw = copy.deepcopy(raw)
        reversed_raw["requirements"].reverse()
        reversed_raw["before"]["indexes"].reverse()
        reversed_raw["after"]["indexes"].reverse()
        self.assertEqual(contract.evaluate(raw), contract.evaluate(reversed_raw))

    def test_output_private_marker_and_fixed_reason_codes(self):
        marker = "PrivateMarker"
        req = required("a", id=marker+"Req", relation_id=marker+"Rel",
                       keys=[key(marker+"Col", opclass=marker+"Op", collation=marker+"Coll")],
                       columns=(marker+"Col", marker+"Include"), predicate_id=marker+"Pred",
                       options_id=marker+"Opt")
        replacement = index("a", id=marker+"Index", relation_id=marker+"Rel",
                            keys=req["keys"], includes=(marker+"Include",),
                            predicate_id=req["predicate_id"], options_id=req["options_id"])
        raw = declaration(req=req, before=[replacement], after=[replacement])
        raw["before"]["scope_id"] = raw["after"]["scope_id"] = marker+"Scope"
        report = contract.evaluate(raw)
        self.assertNotIn(marker, json.dumps(report))
        self.assertEqual(report["requirements"][0]["transition"], "retained_declared_shape")
        raw["after"]["indexes"][0][marker+"Unexpected"] = marker+"Raw"
        self.assertNotIn(marker, json.dumps(contract.evaluate(raw)))

    def test_strict_decoder_and_bounds(self):
        cases = (
            (b'{"x":1,"x":2}', "duplicate_json_key"),
            (b'{"x":1.2}', "unsupported_numeric_literal"),
            (b'{"x":NaN}', "unsupported_numeric_literal"),
            (b'{"x":1234}', "integer_token_limit"),
            (b'\xff', "invalid_json"),
            (b'['*25+b'0'+b']'*25, "input_structure_limit"),
            (b'['+b'0,'*contract.MAX_VALUES+b'0]', "input_structure_limit"),
            (b' '* (contract.MAX_INPUT+1), "input_byte_limit"),
        )
        for raw, reason in cases:
            with self.subTest(reason=reason):
                result, rc = contract.run(raw)
                self.assertEqual(rc, 2)
                self.assertEqual(result["reason_code"], reason)

    def test_array_bound_and_empty_requirements(self):
        raw = declaration()
        raw["requirements"] = [required(f"r{i}") for i in range(contract.MAX_REQUIREMENTS+1)]
        self.assertEqual(contract.evaluate(raw)["reason_code"], "requirement_count_limit")
        raw["requirements"] = []
        self.assertEqual(contract.evaluate(raw)["reason_code"], "no_requirements_declared")
        raw = declaration()
        raw["after"]["indexes"] = [index(f"x{i}") for i in range(contract.MAX_INDEXES+1)]
        self.assertEqual(contract.evaluate(raw)["reason_code"], "index_count_limit")

    def test_total_component_bound(self):
        raw = declaration()
        items = [index(f"x{i}", keys=[key(f"k{k}") for k in range(64)]) for i in range(130)]
        raw["after"]["indexes"] = items
        self.assertEqual(contract.evaluate(raw)["reason_code"], "total_component_limit")

    def test_cli_and_scope_flags(self):
        data = (MODULE / "fixtures/synthetic.json").read_bytes()
        call = [sys.executable, "-B", str(MODULE / "index_contract.py")]
        process = subprocess.run(call, input=data, capture_output=True, check=False, timeout=5)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stderr, b"")
        result = json.loads(process.stdout)
        for setting in ("database_connected", "sql_executed", "database_mutated", "migration_executed",
                        "planner_verified", "migration_compatibility_verified"):
            self.assertIs(result[setting], False)
        self.assertEqual(result["evidence"], "offline_projection_unverified")
        invalid = subprocess.run(call, input=(MODULE / "fixtures/malformed.json").read_bytes(),
                                 capture_output=True, check=False, timeout=5)
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(json.loads(invalid.stdout)["status"], "inconclusive")
        unexpected = subprocess.run(call + ["PrivateMarkerPath"], input=b"", capture_output=True,
                                    check=False, timeout=5)
        self.assertEqual(unexpected.returncode, 2)
        self.assertNotIn(b"PrivateMarkerPath", unexpected.stdout + unexpected.stderr)

    def test_cli_failed_stdin_read_is_redacted(self):
        broken = Mock()
        broken.buffer.read.side_effect = OSError("PrivateMarkerReadError")
        output = Mock()
        output.buffer = io.BytesIO()
        with patch.object(sys, "argv", ["index_contract.py"]), \
                patch.object(sys, "stdin", broken), patch.object(sys, "stdout", output):
            status = contract.main()
        self.assertEqual(status, 2)
        payload = output.buffer.getvalue()
        self.assertNotIn(b"PrivateMarkerReadError", payload)
        report = json.loads(payload)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["reason_code"], "input_read_failed")


if __name__ == "__main__":
    unittest.main()
