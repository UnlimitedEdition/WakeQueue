from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE))
from fixture_builder import build, declaration, digest, inventory, record
import export_observation as audit


def known():
    return declaration(inventory([record("one", {"item": "value", "note": None})]),
                       inventory([record("one", {"item": "value", "note": None})]))


class ExportTests(unittest.TestCase):
    def test_frozen_fixture_counts(self):
        wire = (MODULE / "fixtures/synthetic.json").read_bytes()
        self.assertEqual(audit.decode(wire), build())
        report, status = audit.run(wire)
        self.assertEqual(status, 0)
        self.assertEqual(report["outcome"], "declared_difference")
        self.assertEqual(report["count_comparison"]["state"], "different")
        self.assertEqual(report["evaluation_coverage"], "partial")
        self.assertEqual(report["counts"], {
            "records": {"declared_match": 1, "difference": 6, "unknown": 0},
            "membership": {"shared": 4, "missing": 1, "unexpected": 2, "unknown": 0},
            "fields": {"matched": 2, "changed": 1, "missing_required": 2, "missing_expected": 1,
                       "unexpected_presence": 1, "forbidden": 2, "unknown": 1, "not_compared": 2},
            "records_with_uncertainty": 1,
        })

    def test_positive_complete_correlated_record(self):
        result = audit.evaluate(known())
        self.assertEqual(result["outcome"], "declared_match")
        self.assertEqual(result["evaluation_coverage"], "complete_declared_comparison")
        self.assertEqual(result["count_comparison"], {"state": "matched", "expected_basis": "complete_listing",
                                                      "observed_basis": "complete_listing"})
        self.assertEqual(result["counts"]["fields"]["matched"], 2)

    def test_exact_typed_values(self):
        cases = ((1, True), (0, False), (False, None), (None, 0), ("ValueA", "valuea"),
                 ("One", 1), (1, 1), (True, True), (None, None))
        for left, right in cases:
            with self.subTest(left=left,right=right):
                raw = declaration(inventory([record("one", {"item": left})]),
                                  inventory([record("one", {"item": right})]))
                result = audit.evaluate(raw)
                equal = type(left) is type(right) and left == right
                self.assertEqual(result["outcome"], "declared_match" if equal else "declared_difference")
                self.assertEqual(result["records"][0]["fields"][0]["state"], "matched" if equal else "changed")

    def test_null_is_present_not_absent(self):
        expected = inventory([record("one", {"item": None, "note": None})])
        observed = inventory([record("one", {"item": None})])
        result = audit.evaluate(declaration(expected, observed))
        self.assertEqual(result["counts"]["fields"]["matched"], 1)
        self.assertEqual(result["counts"]["fields"]["missing_expected"], 1)
        result = audit.evaluate(declaration(observed, expected))
        self.assertEqual(result["counts"]["fields"]["unexpected_presence"], 1)

    def test_missing_required_from_complete_observed_even_partial_expected(self):
        raw = declaration(inventory([record("one", {}, "partial")]),
                          inventory([record("one", {})]))
        result = audit.evaluate(raw)
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["records"][0]["fields"][0]["state"], "missing_required")
        self.assertTrue(result["records"][0]["has_uncertainty"])

    def test_missing_required_from_partial_observed_unknown(self):
        raw = declaration(inventory([record("one", {"item": 10})]),
                          inventory([record("one", {}, "partial")]))
        result = audit.evaluate(raw)
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["counts"]["fields"]["unknown"], 1)
        self.assertEqual(result["counts"]["fields"]["missing_required"], 0)

    def test_missing_optional_unknown_with_partial_opposite_fields(self):
        raw = declaration(inventory([record("one", {"item": 10}, "partial")]),
                          inventory([record("one", {"item": 10, "note": None})]))
        result = audit.evaluate(raw)
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["counts"]["fields"]["unknown"], 1)
        raw = declaration(inventory([record("one", {"item": 10, "note": None})]),
                          inventory([record("one", {"item": 10}, "partial")]))
        result = audit.evaluate(raw)
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["counts"]["fields"]["unknown"], 1)

    def test_known_value_difference_preserved_with_partial_fields(self):
        raw = declaration(inventory([record("one", {"item": 10}, "partial")]),
                          inventory([record("one", {"item": 11}, "partial")]))
        result = audit.evaluate(raw)
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["evaluation_coverage"], "partial")
        self.assertEqual(result["counts"]["fields"]["changed"], 1)

    def test_definite_missing_record_has_no_fabricated_fields(self):
        raw = declaration(inventory([record("one", {"item": 1})]), inventory([]))
        result = audit.evaluate(raw)
        row = result["records"][0]
        self.assertEqual(row["membership"], "missing")
        self.assertEqual(row["fields"], [])
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertTrue(all(total == 0 for total in result["counts"]["fields"].values()))

    def test_missing_record_partial_observation_is_unknown(self):
        raw = declaration(inventory([record("one", {"item": 1})]), inventory([], "partial"))
        result = audit.evaluate(raw)
        self.assertEqual(result["records"][0]["membership"], "unknown")
        self.assertEqual(result["records"][0]["fields"], [])
        self.assertEqual(result["outcome"], "indeterminate")

    def test_unexpected_record_no_fabricated_value_comparison(self):
        raw = declaration(inventory([]), inventory([record("one", {"item": 1})]))
        result = audit.evaluate(raw)
        self.assertEqual(result["records"][0]["membership"], "unexpected")
        self.assertEqual(result["counts"]["fields"]["not_compared"], 1)
        self.assertEqual(result["outcome"], "declared_difference")

    def test_forbidden_field_on_unknown_record_remains_known_difference(self):
        raw = declaration(inventory([], "partial"),
                          inventory([record("one", {"forbidden": True}, "partial")]))
        result = audit.evaluate(raw)
        self.assertEqual(result["records"][0]["membership"], "unknown")
        self.assertEqual(result["counts"]["fields"]["forbidden"], 1)
        self.assertEqual(result["counts"]["fields"]["unknown"], 1)
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertTrue(result["records"][0]["has_uncertainty"])

    def test_required_missing_on_unverified_record_identity(self):
        raw = declaration(inventory([], "partial"), inventory([record("one", {})]))
        result = audit.evaluate(raw)
        self.assertEqual(result["records"][0]["membership"], "unknown")
        self.assertEqual(result["counts"]["fields"]["missing_required"], 1)
        self.assertEqual(result["outcome"], "declared_difference")

    def test_count_comparison_independent_of_unknown_records(self):
        raw = declaration(inventory([], "unknown", 5), inventory([], "unknown", 6))
        result = audit.evaluate(raw)
        self.assertEqual(result["count_comparison"]["state"], "different")
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["records"], [])
        self.assertEqual(result["evaluation_coverage"], "partial")
        raw = declaration(inventory([], "partial", 5), inventory([], "partial", 5))
        result = audit.evaluate(raw)
        self.assertEqual(result["count_comparison"]["state"], "matched")
        self.assertEqual(result["outcome"], "indeterminate")

    def test_count_contradictions_refused(self):
        cases = (
            (inventory([record("one", {"item": 1})], "complete", 2), "complete_listing_count_mismatch"),
            (inventory([record("one", {"item": 1})], "partial", 0), "listed_records_exceed_declared_total"),
            (inventory([], "complete", True), "invalid_declared_total_count"),
            (inventory([], "partial", -1), "invalid_declared_total_count"),
            (inventory([], "partial", audit.MAX_INT+1), "invalid_declared_total_count"),
        )
        for invalid, reason in cases:
            self.assertEqual(audit.evaluate(declaration(invalid, inventory([])))["reason_code"], reason)
            self.assertEqual(audit.evaluate(declaration(inventory([]), invalid))["reason_code"], reason)

    def test_zero_complete_rows_no_positive(self):
        result = audit.evaluate(declaration(inventory([]), inventory([])))
        self.assertEqual(result["count_comparison"]["state"], "matched")
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["reason_code"], "no_records_declared")

    def test_invalid_expected_plan_field_policy(self):
        for row, reason in (
            (record("a", {}), "expected_complete_record_missing_required_field"),
            (record("a", {"item": 1, "forbidden": 2}, "partial"), "expected_field_outside_policy"),
        ):
            raw = declaration(inventory([row]), inventory([]))
            self.assertEqual(audit.evaluate(raw)["reason_code"], reason)

    def test_observation_unavailable_or_stale_never_scored(self):
        for state in ("blocked", "not_run", "missing"):
            raw = known()
            if state == "missing":
                raw["observation"] = None
            else:
                raw["observation"]["capture"] = state
                raw["observation"]["inventory"] = None
            report = audit.evaluate(raw)
            self.assertEqual(report["outcome"], "indeterminate")
            self.assertEqual(report["evaluation_coverage"], "not_compared")
            self.assertIsNone(report["counts"])
            self.assertEqual(report["records"], [])
        raw = known()
        raw["plan"]["expected"]["records"][0]["fields"][0]["value"] = "changed_plan"
        report = audit.evaluate(raw)
        self.assertEqual(report["reason_code"], "observation_correlation_mismatch")
        self.assertEqual(report["records"], [])

    def test_all_correlation_fields_gate_even_forbidden_field(self):
        for field in audit.IDENTITY_FIELDS | {"plan_sha256"}:
            raw = declaration(inventory([]), inventory([record("one", {"forbidden": 1})]))
            if field == "plan_sha256":
                raw["observation"][field] = "0"*64
            else:
                raw["observation"]["identity"][field] = "OtherAlias"
            report = audit.evaluate(raw)
            self.assertEqual(report["outcome"], "indeterminate")
            self.assertEqual(report["reason_code"], "observation_correlation_mismatch")
            self.assertIsNone(report["counts"])

    def test_canonical_digest_object_order_stable_array_order_bound(self):
        raw = known()
        plan = raw["plan"]
        self.assertEqual(audit.canonical_plan_digest(plan), digest(plan))
        self.assertEqual(audit.canonical_plan_digest(dict(reversed(list(plan.items())))), digest(plan))
        changed = copy.deepcopy(plan)
        changed["field_policy"].reverse()
        self.assertNotEqual(audit.canonical_plan_digest(changed), digest(plan))

    def test_duplicate_field_policy_record_and_value_ids(self):
        raw = known()
        raw["plan"]["field_policy"].append(raw["plan"]["field_policy"][0])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_field_policy_id")
        raw = known()
        raw["observation"]["inventory"]["records"] *= 2
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_record_id")
        raw = known()
        raw["observation"]["inventory"]["records"][0]["fields"] *= 2
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_record_field_id")

    def test_unknown_coverages_with_listed_items_invalid(self):
        raw = known()
        raw["observation"]["inventory"]["coverage"] = "unknown"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_inventory_has_records")
        raw = known()
        raw["observation"]["inventory"]["records"][0]["field_coverage"] = "unknown"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_record_field_listing_has_items")

    def test_invalid_scalar_and_explicit_synthetic_only(self):
        for value, reason in (
            ([], "unsupported_synthetic_scalar"), ({}, "unsupported_synthetic_scalar"),
            (1.0, "unsupported_synthetic_scalar"), ("raw spaces", "invalid_opaque_identifier"),
            ("\ud800", "invalid_opaque_identifier"), (audit.MAX_INT+1, "scalar_integer_range"),
            (audit.MIN_INT-1, "scalar_integer_range"),
        ):
            raw = declaration(inventory([record("a", {"item": value})]), inventory([]))
            self.assertEqual(audit.evaluate(raw)["reason_code"], reason)
        raw = known()
        raw["source"] = "recorded_redacted"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unsupported_source")

    def test_capture_bad_digest_and_unavailable_has_data(self):
        raw = known()
        raw["observation"]["plan_sha256"] = "no"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "invalid_plan_digest")
        raw = known()
        raw["observation"]["capture"] = "blocked"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "uncaptured_observation_has_inventory")

    def test_limits(self):
        raw = declaration(inventory([]), inventory([]), policy=[])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "empty_field_policy")
        policy = [{"id": f"k{i}", "required": False} for i in range(audit.MAX_FIELDS+1)]
        raw = declaration(inventory([]), inventory([]), policy=policy)
        self.assertEqual(audit.evaluate(raw)["reason_code"], "field_policy_count_limit")
        raw = declaration(inventory([]), inventory([record(f"r{i}", {}) for i in range(audit.MAX_RECORDS+1)]))
        self.assertEqual(audit.evaluate(raw)["reason_code"], "record_count_limit")
        values = {f"k{i}": None for i in range(audit.MAX_FIELDS)}
        policy = [{"id": key, "required": False} for key in values]
        # Total cap applies across source and observed records, not per snapshot alone.
        left = inventory([record(f"r{i}", values) for i in range(32)])
        right = inventory([record(f"r{i}", values) for i in range(33)])
        raw = declaration(left, right, policy=policy)
        self.assertEqual(audit.evaluate(raw)["reason_code"], "total_field_entry_limit")

    def test_strict_bounded_json(self):
        cases = (
            (b'{"x":1,"x":2}', "duplicate_json_key"),
            (b'{"x":0.1}', "unsupported_numeric_literal"),
            (b'{"x":NaN}', "unsupported_numeric_literal"),
            (b'{"x":12345678901234567890}', "integer_token_limit"),
            (b'\xff', "invalid_json"),
            (b'['*25+b'0'+b']'*25, "input_structure_limit"),
            (b'['+b'0,'*audit.MAX_VALUES+b'0]', "input_structure_limit"),
            (b' '*(audit.MAX_INPUT+1), "input_byte_limit"),
        )
        for value, reason in cases:
            report, status = audit.run(value)
            self.assertEqual(status, 2)
            self.assertEqual(report["reason_code"], reason)

    def test_order_independent_record_and_field_comparison_when_rebound(self):
        raw = build()
        reordered = copy.deepcopy(raw)
        reordered["plan"]["field_policy"].reverse()
        reordered["plan"]["expected"]["records"].reverse()
        reordered["observation"]["inventory"]["records"].reverse()
        for collection in (reordered["plan"]["expected"], reordered["observation"]["inventory"]):
            for row in collection["records"]:
                row["fields"].reverse()
        reordered["observation"]["plan_sha256"] = digest(reordered["plan"])
        self.assertEqual(audit.evaluate(raw), audit.evaluate(reordered))

    def test_private_aliases_values_and_digest_not_emitted(self):
        marker = "PrivateMarker"
        policy = [{"id": marker+"Field", "required": True}]
        raw = declaration(inventory([record(marker+"Row", {marker+"Field": marker+"Value"})]),
                          inventory([record(marker+"Row", {marker+"Field": marker+"Value",
                                                           marker+"Forbidden": marker+"Other"})]),
                          policy=policy)
        for key in audit.IDENTITY_FIELDS:
            raw["plan"][key] = raw["observation"]["identity"][key] = marker+key
        raw["observation"]["plan_sha256"] = digest(raw["plan"])
        output = json.dumps(audit.evaluate(raw))
        self.assertNotIn(marker, output)
        self.assertNotIn(raw["observation"]["plan_sha256"], output)
        raw[marker] = marker
        self.assertNotIn(marker, json.dumps(audit.evaluate(raw)))

    def test_cli_scope_flags_and_error(self):
        cmd = [sys.executable, "-B", str(MODULE / "export_observation.py")]
        p = subprocess.run(cmd, input=(MODULE / "fixtures/synthetic.json").read_bytes(),
                           capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stderr, b"")
        result = json.loads(p.stdout)
        for flag in ("export_executed", "database_connected", "actual_data_discovered",
                     "authorization_verified", "legal_rights_verified"):
            self.assertIs(result[flag], False)
        p = subprocess.run(cmd, input=(MODULE / "fixtures/malformed.json").read_bytes(),
                           capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)["status"], "inconclusive")
        p = subprocess.run(cmd+["PrivateMarker"], input=b"", capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(b"PrivateMarker", p.stdout+p.stderr)

    def test_failed_read_redacted(self):
        broken = Mock()
        broken.buffer.read.side_effect = OSError("PrivateMarker")
        output = Mock()
        output.buffer = io.BytesIO()
        with patch.object(sys, "argv", ["export_observation.py"]), \
                patch.object(sys, "stdin", broken), patch.object(sys, "stdout", output):
            rc = audit.main()
        self.assertEqual(rc, 2)
        self.assertNotIn(b"PrivateMarker", output.buffer.getvalue())
        self.assertEqual(json.loads(output.buffer.getvalue())["reason_code"], "input_read_failed")


if __name__ == "__main__":
    unittest.main()
