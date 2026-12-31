"""Declared-inventory controls using only fictional identities and digests."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DIRECTORY))
import notice_inventory as inv

DIGEST = "a" * 64
PRIVATE = "PRIVATE-WQ-CONTROL-IDENTITY"


def identity(name="demo-one", version="1.0.0", supplier=None, source=None, asset_kind=None):
    return {"name": name, "version": version, "supplier": supplier, "source": source, "asset_kind": asset_kind}


def component(*, license_expression="Demo-License-A", license_choice=None, notice_required=True, **identity_fields):
    return {**identity(**identity_fields), "license_expression": license_expression,
            "license_choice": license_choice, "notice_required": notice_required}


def notice(*, digest=DIGEST, **identity_fields):
    return {**identity(**identity_fields), "digest": digest}


def manifest(components=None, notices=None, inventory_scope="declared_complete", notice_scope="declared_complete"):
    return {"schema_version": 1, "source_kind": "synthetic",
            "inventory": {"schema_version": 1, "completeness": inventory_scope,
                          "components": [component()] if components is None else components},
            "notices": {"schema_version": 1, "completeness": notice_scope,
                        "records": [notice()] if notices is None else notices}}


class EvaluationTests(unittest.TestCase):
    def evaluate(self, raw):
        code, result = inv.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code, 0)
        self.assertEqual(result["gate"], "indeterminate")
        self.assertEqual(result["verification"], "offline_unverified_input")
        self.assertEqual(result["redistribution_assessment"], "not_evaluated")
        self.assertEqual(result["input_status"], "evaluated")
        return result

    def case(self, row, notices=None, **scopes):
        return self.evaluate(manifest([row], notices, **scopes))["components"][0]

    def test_single_identity_and_present_digest(self):
        result = self.evaluate(manifest())
        row = result["components"][0]
        self.assertEqual(row["license_status"], "single_declared")
        self.assertEqual(row["notice_status"], "required_digest_declared")
        self.assertEqual(row["notice_identity_status"], "matched")
        self.assertEqual(row["matched_notice"], 1)
        self.assertEqual(row["notice_digest_status"], "declared_present")
        self.assertEqual(result["evaluation"], "complete")

    def test_missing_required_record_only_when_notice_inventory_declared_complete(self):
        for scope, expected in (("declared_complete", "required_notice_missing_from_complete_declaration"),
                                ("declared_partial", "unknown_notice_completeness"),
                                ("unknown", "unknown_notice_completeness")):
            result = self.evaluate(manifest(notices=[], notice_scope=scope))
            row = result["components"][0]
            self.assertEqual(row["notice_status"], expected)
            self.assertEqual(row["notice_digest_status"], "not_established")
            self.assertEqual(result["evaluation"], "complete" if scope == "declared_complete" else "partial")

    def test_null_digest_is_unknown_not_missing(self):
        result = self.evaluate(manifest(notices=[notice(digest=None)]))
        row = result["components"][0]
        self.assertEqual(row["notice_digest_status"], "unknown")
        self.assertEqual(row["notice_status"], "unknown_notice_digest")
        self.assertEqual(result["evaluation"], "partial")

    def test_declared_not_required_never_infers_license_rights(self):
        result = self.evaluate(manifest([component(notice_required=False)], notices=[]))
        self.assertEqual(result["components"][0]["notice_status"], "not_required_by_policy")
        self.assertEqual(result["evaluation"], "complete")
        self.assertEqual(result["redistribution_assessment"], "not_evaluated")

    def test_policy_unknown_does_not_hide_digest_status(self):
        row = self.case(component(notice_required=None))
        self.assertEqual(row["notice_status"], "unknown_required_policy")
        self.assertEqual(row["notice_digest_status"], "declared_present")

    def test_unknown_license_and_notice_requirement_independent(self):
        result = self.evaluate(manifest([component(license_expression=None)]))
        self.assertEqual(result["components"][0]["license_status"], "unknown_expression")
        self.assertEqual(result["components"][0]["notice_status"], "required_digest_declared")
        self.assertEqual(result["evaluation"], "partial")

    def test_unknown_expression_placeholders_and_choice(self):
        for expression in [None, "UNKNOWN", "NOASSERTION", "none"]:
            self.assertEqual(self.case(component(license_expression=expression))["license_status"], "unknown_expression")
            self.assertEqual(self.case(component(license_expression=expression, license_choice="Demo-L"))["license_status"],
                             "unknown_expression_with_choice")

    def test_simple_dual_and_multi_choice_literal(self):
        expression = "Demo-License-A OR Demo-License-B OR Demo-License-C"
        for choice in ("Demo-License-A", "Demo-License-B", "Demo-License-C"):
            self.assertEqual(self.case(component(license_expression=expression, license_choice=choice))["license_status"],
                             "explicit_choice_declared")
        self.assertEqual(self.case(component(license_expression=expression))["license_status"], "ambiguous_choice")

    def test_choice_must_be_exact_declared_option(self):
        for expression, choice in [("Demo-License-A", "Demo-License-B"),
                                   ("Demo-License-A OR Demo-License-B", "demo-License-B")]:
            self.assertEqual(self.case(component(license_expression=expression, license_choice=choice))["license_status"],
                             "choice_not_declared")
        self.assertEqual(self.case(component(license_choice="Demo-License-A"))["license_status"], "single_declared")

    def test_unsupported_compounds_never_resolved_by_choice(self):
        unsupported = ["Demo-A AND Demo-B", "Demo-A WITH Demo-Exception", "(Demo-A OR Demo-B)",
                       "Demo-A OR Demo-B AND Demo-C", "Demo-A or Demo-B", "Demo-A OR Demo-A",
                       "NOASSERTION OR Demo-A", "Demo-A  OR Demo-B", "LicenseRef..bad",
                       " OR ".join("Demo-" + str(i) for i in range(inv.MAX_ALTERNATIVES + 1))]
        for expression in unsupported:
            with self.subTest(expression=expression):
                self.assertEqual(self.case(component(license_expression=expression, license_choice="Demo-A"))["license_status"],
                                 "unsupported_expression")

    def test_identity_is_exact_and_no_version_normalization(self):
        result = self.evaluate(manifest([component(name="demo-one", version="1.0")], [notice(version="1.0.0")]))
        self.assertEqual(result["components"][0]["notice_identity_status"], "not_listed")
        self.assertEqual(result["notices"][0]["record_status"], "not_in_declared_inventory")
        row = self.case(component(name="Demo-One"), [notice(name="demo-one")])
        self.assertEqual(row["notice_identity_status"], "not_listed")

    def test_source_supplier_and_kind_mismatch_distinct_from_missing(self):
        for field, left, right in (("source", "origin-a", "origin-b"), ("supplier", "A", "B"),
                                   ("asset_kind", "font", "image")):
            result = self.evaluate(manifest([component(**{field: left})], [notice(**{field: right})]))
            row = result["components"][0]
            self.assertEqual(row["notice_identity_status"], "conflicting")
            self.assertEqual(row["notice_status"], "conflicting_notice_identity")
            self.assertEqual(row["notice_digest_status"], "not_established")
            self.assertEqual(row["conflicting_candidate_count"], 1)
            self.assertEqual(result["notices"][0]["record_status"], "metadata_conflict")

    def test_missing_metadata_one_side_is_unknown(self):
        for left, right in (("origin", None), (None, "origin")):
            result = self.evaluate(manifest([component(source=left)], [notice(source=right)]))
            row = result["components"][0]
            self.assertEqual(row["notice_identity_status"], "unknown_metadata")
            self.assertEqual(row["notice_status"], "unknown_notice_metadata")
            self.assertEqual(row["notice_digest_status"], "not_established")
            self.assertEqual(result["evaluation"], "partial")

    def test_conflict_precedes_another_unknown_metadata_field(self):
        row = self.case(component(supplier="A", source=None), [notice(supplier="B", source="known")])
        self.assertEqual(row["notice_identity_status"], "conflicting")

    def test_multiple_compatible_records_ambiguous_even_one_full_match(self):
        row = self.case(component(), [notice(), notice(source="unknown-identity")])
        self.assertEqual(row["notice_identity_status"], "ambiguous")
        self.assertEqual(row["notice_status"], "ambiguous_notice_identity")
        self.assertEqual(row["compatible_candidate_count"], 2)
        self.assertIsNone(row["matched_notice"])
        self.assertEqual(row["notice_digest_status"], "not_established")

    def test_unique_compatible_exact_match_and_conflict_preserved(self):
        result = self.evaluate(manifest([component(source="correct")],
                                        [notice(source="different"), notice(source="correct")]))
        row = result["components"][0]
        self.assertEqual(row["matched_notice"], 2)
        self.assertEqual(row["notice_status"], "required_digest_declared")
        self.assertEqual(row["conflicting_candidate_count"], 1)
        self.assertEqual(result["notice_record_counts"]["metadata_conflict"], 1)

    def test_notices_outside_intended_inventory_scope(self):
        for scope, expected in (("declared_complete", "not_in_declared_inventory"),
                                ("declared_partial", "unknown_inventory_scope"), ("unknown", "unknown_inventory_scope")):
            result = self.evaluate(manifest(notices=[notice(name="other")], inventory_scope=scope))
            self.assertEqual(result["notices"][0]["record_status"], expected)
            self.assertEqual(result["notice_record_counts"][expected], 1)

    def test_incomplete_and_empty_inventory_never_complete(self):
        for scope in ("declared_partial", "unknown"):
            self.assertEqual(self.evaluate(manifest(inventory_scope=scope))["evaluation"], "partial")
            self.assertEqual(self.evaluate(manifest(notice_scope=scope))["evaluation"], "partial")
        self.assertEqual(self.evaluate(manifest([], []))["evaluation"], "partial")

    def test_valid_values_and_opaque_sources_not_disclosed(self):
        row = component(name=PRIVATE, version="PRIVATE-VERSION", supplier="Private Supplier", source="C:\\Private\\secret.txt",
                        license_expression="Private-License")
        record = notice(name=row["name"], version=row["version"], supplier=row["supplier"], source=row["source"])
        result = self.evaluate(manifest([row], [record]))
        output = inv.encode(result).decode()
        for value in (PRIVATE, "PRIVATE-VERSION", "Private Supplier", "Private-License", "secret.txt", DIGEST):
            self.assertNotIn(value, output)
        self.assertEqual(result["components"][0]["notice_status"], "required_digest_declared")

    def test_fixture_counts_ordinals_and_classifications(self):
        result = self.evaluate(json.loads((DIRECTORY / "fixtures/synthetic.json").read_text()))
        self.assertEqual((result["component_count"], result["notice_record_count"]), (11, 11))
        self.assertEqual([r["component"] for r in result["components"]], list(range(1, 12)))
        self.assertEqual([r["notice"] for r in result["notices"]], list(range(1, 12)))
        self.assertEqual([r["notice_status"] for r in result["components"]], [
            "required_digest_declared", "required_notice_missing_from_complete_declaration", "unknown_notice_digest",
            "unknown_required_policy", "required_digest_declared", "not_required_by_policy",
            "conflicting_notice_identity", "unknown_notice_metadata", "ambiguous_notice_identity",
            "not_required_by_policy", "required_digest_declared",
        ])
        self.assertEqual(result["evaluation"], "partial")
        for key in ("license_counts", "notice_policy_counts", "notice_identity_counts", "notice_digest_counts", "notice_status_counts"):
            self.assertEqual(sum(result[key].values()), 11)
        self.assertEqual(sum(result["notice_record_counts"].values()), 11)
        self.assertEqual(sum(result["notice_record_digest_counts"].values()), 11)
        self.assertEqual(result["notice_record_counts"]["not_in_declared_inventory"], 1)


class InvalidInputTests(unittest.TestCase):
    def invalid(self, raw, code):
        data = raw if isinstance(raw, bytes) else json.dumps(raw).encode()
        exit_code, result = inv.evaluate_bytes(data)
        self.assertEqual(exit_code, 1)
        self.assertEqual(result["reason_code"], code)
        self.assertEqual(result["evaluation"], "not_evaluated")
        self.assertEqual(result["gate"], "indeterminate")
        self.assertNotIn(PRIVATE, inv.encode(result).decode())

    def test_duplicate_json_and_unknown_fields(self):
        self.invalid(b'{"schema_version":1,"inventory":{"schema_version":1,"schema_version":1,"private":"'+PRIVATE.encode()+b'"}}',
                     "duplicate_json_member")
        raw = manifest()
        raw["inventory"]["components"][0]["extra"] = PRIVATE
        self.invalid(raw, "invalid_component_fields")
        raw = manifest()
        raw["notices"]["records"][0]["extra"] = PRIVATE
        self.invalid(raw, "invalid_notice_fields")

    def test_duplicate_inventory_and_notice_identities(self):
        self.invalid(manifest([component(), component(supplier="another")]), "duplicate_component_identity")
        self.invalid(manifest(notices=[notice(), notice(digest=None)]), "duplicate_notice_identity")

    def test_schema_versions_and_types_strict(self):
        for value in (True, "1", 2):
            raw = manifest(); raw["schema_version"] = value
            self.invalid(raw, "unsupported_manifest_version")
        self.invalid(manifest([component(notice_required=1)]), "invalid_notice_policy")
        self.invalid(manifest(notices=[notice(digest=True)]), "invalid_notice_digest")
        raw = manifest(); raw["source_kind"] = PRIVATE
        self.invalid(raw, "unsupported_source_kind")
        self.invalid(manifest(inventory_scope=PRIVATE), "invalid_inventory_completeness")
        self.invalid(manifest(notice_scope=PRIVATE), "invalid_notice_completeness")

    def test_malformed_null_and_array_forms(self):
        self.invalid(b'{"PRIVATE-WQ-CONTROL-IDENTITY":', "malformed_json")
        self.invalid(b'"\xff"', "malformed_json")
        for value in ([], None, 1, PRIVATE):
            self.invalid(value, "invalid_manifest_fields")
        self.invalid(manifest(components=[[]]), "invalid_component_fields")
        raw = manifest(); raw["notices"]["records"] = None
        self.invalid(raw, "notice_count_limit")

    def test_number_and_structure_bounds(self):
        for raw in (b'{"schema_version":1.0}', b'{"schema_version":1e0}', b'{"schema_version":NaN}'):
            self.invalid(raw, "noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*21+b'}', "integer_literal_limit")
        self.invalid(b'['*30+b'0'+b']'*30, "input_structure_limit")
        self.invalid(b'['+b'0,'*inv.MAX_VALUES+b'0]', "input_structure_limit")
        self.invalid(b'x'*(inv.MAX_BYTES+1), "input_byte_limit")

    def test_component_notice_count_bounds_before_evaluation(self):
        self.invalid(manifest([{}]*(inv.MAX_COMPONENTS+1), []), "component_count_limit")
        self.invalid(manifest([], [{}]*(inv.MAX_NOTICES+1)), "notice_count_limit")

    def test_tokens_digests_metadata_bounds(self):
        self.invalid(manifest([component(name="../"+PRIVATE)]), "invalid_component_name")
        self.invalid(manifest([component(version="^1.0")]), "invalid_exact_version")
        self.invalid(manifest([component(supplier="x"*161)]), "invalid_supplier")
        self.invalid(manifest([component(source="x"*257)]), "invalid_source")
        self.invalid(manifest([component(asset_kind=PRIVATE)]), "invalid_asset_kind")
        self.invalid(manifest([component(license_expression="x"*257)]), "invalid_license_expression")
        self.invalid(manifest([component(license_choice="A AND B")]), "invalid_license_choice")
        self.invalid(manifest([component(license_choice="NONE")]), "invalid_license_choice")
        self.invalid(manifest(notices=[notice(digest="A"*64)]), "invalid_notice_digest")
        self.invalid(manifest(notices=[notice(digest="a"*63)]), "invalid_notice_digest")
        self.invalid(manifest([component(source="\x00"+PRIVATE)]), "invalid_source")

    def test_largest_row_counts_are_bounded(self):
        count = min(inv.MAX_COMPONENTS, inv.MAX_NOTICES)
        raw = manifest([component(name=f"demo-{i}") for i in range(count)],
                       [notice(name=f"demo-{i}") for i in range(count)])
        wire = json.dumps(raw).encode()
        self.assertLess(len(wire), inv.MAX_BYTES)
        code, result = inv.evaluate_bytes(wire)
        self.assertEqual(code, 0)
        self.assertEqual((result["component_count"], result["notice_record_count"]), (count, count))
        self.assertEqual(result["notice_status_counts"]["required_digest_declared"], count)
        self.assertLessEqual(len(inv.encode(result)), inv.MAX_OUTPUT_BYTES)

    def test_actual_cli_is_deterministic_and_generic_usage(self):
        command = [sys.executable, "-I", "-B", "-S", str(DIRECTORY / "notice_inventory.py")]
        data = (DIRECTORY / "fixtures/synthetic.json").read_bytes()
        first = subprocess.run(command, input=data, capture_output=True, timeout=10)
        second = subprocess.run(command, input=data, capture_output=True, timeout=10)
        self.assertEqual((first.returncode, second.returncode), (0, 0))
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stderr + second.stderr, b"")
        bad = subprocess.run(command, input=b'{"'+PRIVATE.encode()+b'":', capture_output=True, timeout=10)
        self.assertEqual(bad.returncode, 1)
        self.assertNotIn(PRIVATE.encode(), bad.stdout + bad.stderr)
        usage = subprocess.run([*command, PRIVATE], capture_output=True, timeout=10)
        self.assertEqual(usage.returncode, 2)
        self.assertNotIn(PRIVATE.encode(), usage.stdout + usage.stderr)


if __name__ == "__main__":
    unittest.main()
