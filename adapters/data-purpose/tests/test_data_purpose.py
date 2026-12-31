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
from fixture_builder import build, declaration, field, slot
import data_purpose as audit


class DataPurposeTests(unittest.TestCase):
    def test_frozen_fixture_counts(self):
        raw = (MODULE / "fixtures/synthetic.json").read_bytes()
        self.assertEqual(audit.decode(raw), build())
        report, status = audit.run(raw)
        self.assertEqual(status, 0)
        self.assertEqual(report["counts"]["categories"], {
            "declared_personal": 3, "declared_non_personal": 3, "unknown": 1,
        })
        self.assertEqual(report["counts"]["fields"], {"declared_complete": 3, "gap": 2, "unknown": 2})
        self.assertEqual(report["counts"]["fields_with_uncertainty"], 3)
        self.assertEqual(report["counts"]["slots_with_uncertainty"], 4)
        self.assertEqual(report["counts"]["slots"], {
            "purpose": {"mapped": 3, "gap": 1, "unknown": 2, "not_applicable": 0, "optional_empty": 1},
            "retention": {"mapped": 1, "gap": 2, "unknown": 0, "not_applicable": 1, "optional_empty": 3},
            "export": {"mapped": 1, "gap": 1, "unknown": 0, "not_applicable": 1, "optional_empty": 4},
            "erasure": {"mapped": 1, "gap": 0, "unknown": 1, "not_applicable": 2, "optional_empty": 3},
        })
        self.assertEqual(report["evaluation_coverage"], "partial")

    def single(self, raw):
        report = audit.evaluate(raw)
        self.assertEqual(report["status"], "evaluated")
        self.assertEqual(len(report["fields"]), 1)
        return report["fields"][0]

    def test_all_declared_mappings_resolved(self):
        raw = declaration([field("one", "declared_personal", retention=slot("required", ("retention_a",)),
                                 export=slot("required", ("export_a",)),
                                 erasure=slot("required", ("erasure_a",)))])
        report = audit.evaluate(raw)
        self.assertEqual(report["fields"][0]["state"], "declared_complete")
        self.assertEqual(report["evaluation_coverage"], "complete_declared_references")
        self.assertEqual(report["whole_scope_verdict"], "not_established")
        self.assertIs(report["legal_compliance_verified"], False)

    def test_required_empty_is_gap_only_with_complete_slot(self):
        for coverage, state in (("complete", "gap"), ("partial", "unknown"), ("unknown", "unknown")):
            row = self.single(declaration([field("one", purpose=slot("required", coverage=coverage))]))
            result = row["slots"]["purpose"]
            self.assertEqual(result["state"], state)
            if state == "gap":
                self.assertEqual(result["gap_codes"], ["required_slot_has_no_references"])
            else:
                self.assertEqual(result["uncertainty_codes"], ["slot_listing_incomplete"])

    def test_absent_reference_definite_only_complete_registry(self):
        for coverage, state in (("complete", "gap"), ("partial", "unknown"), ("unknown", "unknown")):
            row = self.single(declaration([field("one", purpose=slot("required", ("unlisted",)))],
                                          purposes=[], purpose_coverage=coverage))
            result = row["slots"]["purpose"]
            self.assertEqual(result["state"], state)
            self.assertEqual(result["references"][0]["state"], "absent" if coverage == "complete" else "unknown")

    def test_resolved_reference_in_partial_registry(self):
        raw = declaration([field("one")], purpose_coverage="partial")
        report = audit.evaluate(raw)
        self.assertEqual(report["fields"][0]["slots"]["purpose"]["state"], "mapped")
        self.assertEqual(report["evaluation_coverage"], "partial")

    def test_partial_reference_list_never_mapped_even_with_known_item(self):
        row = self.single(declaration([field("one", purpose=slot("required", ("purpose_a",), "partial"))]))
        self.assertEqual(row["slots"]["purpose"]["reference_counts"]["resolved"], 1)
        self.assertEqual(row["slots"]["purpose"]["state"], "unknown")

    def test_wrong_control_kind_with_partial_registry(self):
        row = self.single(declaration([field("one", retention=slot("required", ("export_a",)))],
                                      control_coverage="partial"))
        result = row["slots"]["retention"]
        self.assertEqual(result["state"], "gap")
        self.assertEqual(result["gap_codes"], ["reference_kind_mismatch"])
        self.assertEqual(result["references"][0]["state"], "wrong_kind")

    def test_unknown_control_kind_is_not_wrong_or_resolved(self):
        row = self.single(declaration([field("one", export=slot("required", ("control_a",)))],
                                      controls=[{"id": "control_a", "kind": "unknown"}]))
        result = row["slots"]["export"]
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["uncertainty_codes"], ["reference_kind_unknown"])
        self.assertEqual(result["references"][0]["registry_ref"], "control_0001")

    def test_optional_empty_and_not_applicable_are_declared_only(self):
        row = self.single(declaration([field("one", "declared_personal", purpose=slot("optional"),
                                            retention=slot("not_applicable"))]))
        self.assertEqual(row["slots"]["purpose"]["state"], "optional_empty")
        self.assertEqual(row["slots"]["retention"]["state"], "not_applicable")
        self.assertEqual(row["state"], "declared_complete")

    def test_not_applicable_requires_explicit_empty_complete(self):
        for value in (slot("not_applicable", ("retention_a",)),
                      slot("not_applicable", coverage="unknown"), slot("not_applicable", coverage="partial")):
            raw = declaration([field("one", retention=value)])
            self.assertEqual(audit.evaluate(raw)["reason_code"], "inconsistent_not_applicable_slot")

    def test_unknown_expectation_never_auto_mapped(self):
        row = self.single(declaration([field("one", export=slot("unknown", ("export_a",)))]))
        self.assertEqual(row["slots"]["export"]["state"], "unknown")
        self.assertEqual(row["slots"]["export"]["reference_counts"]["resolved"], 1)
        self.assertEqual(row["slots"]["export"]["uncertainty_codes"], ["expectation_unknown"])

    def test_gap_preserves_unknown_siblings_and_unknown_same_slot(self):
        raw = declaration([field("one", "unknown", purpose=slot("required", coverage="unknown"),
                                 retention=slot("unknown", ("export_a", "unlisted"), "partial"))],
                          control_coverage="partial")
        report = audit.evaluate(raw)
        row = report["fields"][0]
        self.assertTrue(row["has_uncertainty"])
        self.assertEqual(row["state"], "gap")
        retention = row["slots"]["retention"]
        self.assertEqual(retention["state"], "gap")
        self.assertEqual(retention["gap_codes"], ["reference_kind_mismatch"])
        self.assertEqual(retention["uncertainty_codes"],
                         ["expectation_unknown", "slot_listing_incomplete", "reference_registry_incomplete"])
        self.assertEqual(report["counts"]["fields_with_uncertainty"], 1)

    def test_optional_or_unknown_dangling_reference_remains_gap(self):
        for expectation in ("optional", "unknown"):
            row = self.single(declaration([field("one", purpose=slot(expectation, ("absent",)))]))
            self.assertEqual(row["slots"]["purpose"]["state"], "gap")

    def test_unknown_category_separate_from_mapped_slots(self):
        row = self.single(declaration([field("one", "unknown")]))
        self.assertEqual(row["slots"]["purpose"]["state"], "mapped")
        self.assertEqual(row["state"], "unknown")
        self.assertTrue(row["has_uncertainty"])

    def test_categories_do_not_create_implied_expectations(self):
        for category in ("declared_personal", "declared_non_personal"):
            row = self.single(declaration([field("one", category, purpose=slot())]))
            self.assertEqual(row["slots"]["purpose"]["state"], "optional_empty")

    def test_empty_complete_field_inventory_stays_partial(self):
        report = audit.evaluate(declaration([]))
        self.assertEqual(report["evaluation_coverage"], "partial")
        self.assertEqual(report["reason_code"], "no_fields_declared")
        self.assertEqual(report["counts"]["fields"]["declared_complete"], 0)
        self.assertEqual(report["whole_scope_verdict"], "not_established")

    def test_partial_field_inventory_never_claims_whole_scope(self):
        report = audit.evaluate(declaration([field("one")], inventory_coverage="partial"))
        self.assertEqual(report["fields"][0]["state"], "declared_complete")
        self.assertEqual(report["evaluation_coverage"], "partial")

    def test_scope_mismatches_and_missing_aliases(self):
        for collection in ("inventory", "purposes", "controls"):
            raw = declaration([field("one")])
            raw[collection]["scope_id"] = "OtherScope"
            self.assertEqual(audit.evaluate(raw)["reason_code"], "scope_identity_mismatch")
        raw = declaration([field("one")])
        raw["scope_id"] = None
        self.assertEqual(audit.evaluate(raw)["reason_code"], "invalid_opaque_identifier")

    def test_unknown_collection_slot_with_entries_refused(self):
        for collection in ("inventory", "purposes", "controls"):
            raw = declaration([field("one")])
            raw[collection]["coverage"] = "unknown"
            self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_collection_has_items")
        raw = declaration([field("one", purpose=slot("required", ("purpose_a",), coverage="unknown"))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_slot_has_references")

    def test_duplicate_fields_purposes_controls_references(self):
        raw = declaration([field("one"), field("one")])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_field_id")
        raw = declaration([field("one")], purposes=["purpose_a"]*2)
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_purpose_id")
        raw = declaration([field("one")], controls=[{"id": "a", "kind": "export"}]*2)
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_control_id")
        raw = declaration([field("one", purpose=slot("required", ("purpose_a",)*2))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_slot_reference")

    def test_purpose_and_control_namespaces_independent(self):
        raw = declaration([field("one", export=slot("required", ("purpose_a",)))],
                          controls=[{"id": "purpose_a", "kind": "export"}])
        row = self.single(raw)
        self.assertEqual(row["slots"]["purpose"]["references"][0]["registry_ref"], "purpose_0001")
        self.assertEqual(row["slots"]["export"]["references"][0]["registry_ref"], "control_0001")

    def test_invalid_types_expectation_fields_and_enums(self):
        for key, value, reason in (
            ("category", "guess", "invalid_declared_category"),
            ("slots", {}, "invalid_field_slots"),
        ):
            raw = declaration([field("one")])
            raw["inventory"]["entries"][0][key] = value
            self.assertEqual(audit.evaluate(raw)["reason_code"], reason)
        raw = declaration([field("one", purpose=slot("guess"))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "invalid_expectation")
        raw = declaration([field("one")], controls=[{"id": "a", "kind": "execute"}])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unsupported_control_kind")

    def test_collection_and_reference_limits(self):
        raw = declaration([field(f"f{i}") for i in range(audit.MAX_FIELDS+1)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "field_count_limit")
        raw = declaration([], purposes=[f"p{i}" for i in range(audit.MAX_PURPOSES+1)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "purpose_count_limit")
        raw = declaration([], controls=[{"id": f"c{i}", "kind": "export"}
                                       for i in range(audit.MAX_CONTROLS+1)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "control_count_limit")
        refs = [f"r{i}" for i in range(audit.MAX_SLOT_REFS+1)]
        raw = declaration([field("one", purpose=slot("required", refs))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "slot_reference_count_limit")
        refs = [f"r{i}" for i in range(audit.MAX_SLOT_REFS)]
        raw = declaration([field(f"f{i}", **{kind: slot("required", refs) for kind in audit.SLOTS})
                           for i in range(audit.MAX_REFERENCES//(audit.MAX_SLOT_REFS*4)+1)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "total_reference_limit")

    def test_strict_bounded_json(self):
        cases = (
            (b'{"x":1,"x":2}', "duplicate_json_key"),
            (b'{"x":0.1}', "unsupported_numeric_literal"),
            (b'{"x":NaN}', "unsupported_numeric_literal"),
            (b'{"x":1234}', "integer_token_limit"),
            (b'\xff', "invalid_json"),
            (b'['*25+b'0'+b']'*25, "input_structure_limit"),
            (b'['+b'0,'*audit.MAX_VALUES+b'0]', "input_structure_limit"),
            (b' '*(audit.MAX_INPUT+1), "input_byte_limit"),
        )
        for value, reason in cases:
            report, status = audit.run(value)
            self.assertEqual(status, 2)
            self.assertEqual(report["reason_code"], reason)

    def test_deterministic_under_input_reordering(self):
        raw = build()
        reordered = copy.deepcopy(raw)
        for collection in ("inventory", "purposes", "controls"):
            reordered[collection]["entries"].reverse()
        for record in reordered["inventory"]["entries"]:
            for item in record["slots"].values():
                item["references"].reverse()
        self.assertEqual(audit.evaluate(raw), audit.evaluate(reordered))

    def test_private_aliases_not_emitted(self):
        marker = "PrivateMarker"
        refs = [marker+"Purpose", marker+"Missing"]
        raw = declaration([field(marker+"Field", purpose=slot("required", refs),
                                 export=slot("required", (marker+"Control",)))],
                          purposes=[marker+"Purpose"], controls=[{"id": marker+"Control", "kind": "export"}])
        raw["scope_id"] = marker+"Scope"
        for collection in ("inventory", "purposes", "controls"):
            raw[collection]["scope_id"] = raw["scope_id"]
        output = audit.evaluate(raw)
        self.assertNotIn(marker, json.dumps(output))
        self.assertEqual(output["fields"][0]["state"], "gap")
        raw[marker] = marker
        self.assertNotIn(marker, json.dumps(audit.evaluate(raw)))

    def test_cli_flags_and_error(self):
        call = [sys.executable, "-B", str(MODULE / "data_purpose.py")]
        p = subprocess.run(call, input=(MODULE / "fixtures/synthetic.json").read_bytes(),
                           capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stderr, b"")
        result = json.loads(p.stdout)
        for flag in ("database_connected", "actual_data_discovered", "actual_data_classification_verified",
                     "handlers_executed", "legal_compliance_verified"):
            self.assertIs(result[flag], False)
        p = subprocess.run(call, input=(MODULE / "fixtures/malformed.json").read_bytes(),
                           capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)["status"], "inconclusive")
        p = subprocess.run(call+["PrivateMarker"], input=b"", capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(b"PrivateMarker", p.stdout+p.stderr)

    def test_failed_read_fixed_diagnostic(self):
        broken = Mock()
        broken.buffer.read.side_effect = OSError("PrivateMarker")
        output = Mock()
        output.buffer = io.BytesIO()
        with patch.object(sys, "argv", ["data_purpose.py"]), \
                patch.object(sys, "stdin", broken), patch.object(sys, "stdout", output):
            status = audit.main()
        self.assertEqual(status, 2)
        self.assertNotIn(b"PrivateMarker", output.buffer.getvalue())
        self.assertEqual(json.loads(output.buffer.getvalue())["reason_code"], "input_read_failed")


if __name__ == "__main__":
    unittest.main()
