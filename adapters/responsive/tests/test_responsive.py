"""Synthetic matrix and independent arithmetic/status checks."""
from __future__ import annotations

from decimal import localcontext
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import responsive_check as app


def fixture(name):
    return (ROOT / "fixtures" / name).read_bytes()


def positive():
    value = json.loads(fixture("positive.json"))
    value["expected"] = value["expected"][:1]
    value["observations"] = value["observations"][:1]
    return value


def evaluate(value):
    return app.evaluate(json.dumps(value).encode())


def active(result):
    return {key: count for key, count in result["counts"].items() if count}


class MatrixFixtures(unittest.TestCase):
    def test_eleven_declared_widths_and_intentional_containers_not_doc_overflow(self):
        result = app.evaluate(fixture("positive.json"))
        self.assertEqual(result["source_reported"], "synthetic")
        self.assertEqual((result["evaluation"], result["verdict"], result["required_verdict"]), ("complete", "pass", "pass"))
        self.assertEqual(result["verification"], "unverified_input")
        self.assertEqual(result["gate"], "indeterminate")
        self.assertEqual(result["expected_cases"], 11)
        self.assertEqual(result["observed_case_records"], 11)
        self.assertEqual(result["required_counts"], {"pass": 9, "fail": 0, "indeterminate": 0})
        self.assertEqual(result["advisory_counts"], {"pass": 2, "fail": 0, "indeterminate": 0})
        self.assertEqual([row["width_px"] for row in result["widths"]], [320,360,390,768,1024,1280,1440,1920,2560,3440,3840])
        self.assertEqual(active(result), {"intentional_internal_scroll": 11})
        self.assertTrue(all(row["recorded_declarations"] == 1 and row["correlated_viewport_records"] == 1 and row["pass"] == 1 for row in result["widths"]))

    def test_negative_and_unknown_evidence_preserve_definite_findings(self):
        result = app.evaluate(fixture("negative.json"))
        self.assertEqual((result["evaluation"], result["verdict"], result["required_verdict"]), ("partial", "fail", "fail"))
        self.assertEqual(result["required_counts"], {"pass": 0, "fail": 1, "indeterminate": 0})
        self.assertEqual(result["advisory_counts"], {"pass": 0, "fail": 0, "indeterminate": 1})
        expected = {
            "document_overflow": 1, "primary_hidden": 1, "primary_outside_viewport": 1,
            "primary_clipped": 1, "primary_obstructed": 1, "touch_target_too_narrow": 1,
            "touch_target_too_short": 1, "unexpected_internal_overflow": 1, "sticky_overlap": 1,
            "sticky_overlap_unknown": 1, "touch_target_missing": 1, "intentional_internal_scroll": 1,
        }
        self.assertEqual(active(result), expected)
        self.assertIn({"category": "document_overflow", "case": 1, "difference_hundredths_px": 3000}, result["findings"])
        self.assertIn({"category": "touch_target_missing", "case": 1, "element": 2}, result["findings"])
        self.assertIn({"category": "sticky_overlap_unknown", "case": 2}, result["findings"])
        self.assertEqual(result["case_summaries"][0]["unknown_count"], 1)
        self.assertEqual(result["case_summaries"][0]["issue_count"], 9)

    def test_missing_blocked_not_run_and_wrong_viewport_not_a_pass(self):
        result = app.evaluate(fixture("missing.json"))
        self.assertEqual((result["evaluation"], result["verdict"], result["required_verdict"]), ("partial", "indeterminate", "indeterminate"))
        self.assertEqual(active(result), {"case_missing": 1, "case_blocked": 1, "case_not_run": 1, "viewport_mismatch": 1})
        self.assertEqual([row["capture"] for row in result["case_summaries"]], ["missing", "blocked", "not_run", "recorded"])
        self.assertEqual([row["viewport_matches_expected"] for row in result["case_summaries"]], [None, None, None, False])
        self.assertEqual(result["widths"][-1]["recorded_declarations"], 1)
        self.assertEqual(result["widths"][-1]["correlated_viewport_records"], 0)

    def test_width_cap_fixture_is_invalid_not_product_failure(self):
        result = app.evaluate(fixture("width-cap.json"))
        self.assertEqual((result["evaluation"], result["verdict"], result["reason_code"]),
                         ("invalid_input", "indeterminate", "width_outside_contract"))
        self.assertNotIn("counts", result)


class Semantics(unittest.TestCase):
    def test_overflow_uses_document_client_not_requested_width_and_tolerance_is_strict(self):
        value = positive()
        row = value["observations"][0]
        row["document_scroll_width_px"] = row["document_client_width_px"] + 1
        self.assertEqual(evaluate(value)["counts"]["document_overflow"], 0)
        row["document_scroll_width_px"] += 0.01
        result = evaluate(value)
        self.assertEqual(result["counts"]["document_overflow"], 1)
        self.assertIn({"category": "document_overflow", "case": 1, "difference_hundredths_px": 101}, result["findings"])

    def test_primary_clip_tolerance_and_zero_area(self):
        value = positive()
        rect = value["observations"][0]["primary_action"]["rectangle"]
        rect["x_px"] = -0.01
        self.assertEqual(evaluate(value)["counts"]["primary_outside_viewport"], 1)
        value["policy"]["primary_clip_tolerance_px"] = 0.01
        self.assertEqual(evaluate(value)["counts"]["primary_outside_viewport"], 0)
        rect["width_px"] = 0
        self.assertEqual(evaluate(value)["counts"]["primary_zero_area"], 1)

    def test_primary_flags_independent_and_unknown_does_not_hide_failure(self):
        value = positive()
        primary = value["observations"][0]["primary_action"]
        primary.update(visible=None, rectangle=None, clipped=True, obstructed=None)
        result = evaluate(value)
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["evaluation"], "partial")
        self.assertEqual(result["counts"]["primary_clipped"], 1)
        for code in ("primary_visibility_unknown", "primary_rectangle_unknown", "primary_obstruction_unknown"):
            self.assertEqual(result["counts"][code], 1)

    def test_document_invalid_measurement_unknown_still_checks_known_sticky(self):
        value = positive()
        row = value["observations"][0]
        row.update(document_client_width_px=320, document_scroll_width_px=319, sticky_overlap=True)
        result = evaluate(value)
        self.assertEqual(result["counts"]["document_measurement_inconsistent"], 1)
        self.assertEqual(result["counts"]["document_overflow"], 0)
        self.assertEqual(result["counts"]["sticky_overlap"], 1)
        self.assertEqual(result["verdict"], "fail")

    def test_touch_one_measured_small_and_other_unknown(self):
        value = positive()
        value["observations"][0]["touch_targets"][0].update(width_px=43.99, height_px=None)
        result = evaluate(value)
        self.assertEqual(result["counts"]["touch_target_too_narrow"], 1)
        self.assertIn({"category": "touch_target_too_narrow", "case": 1, "element": 1,
                       "difference_hundredths_px": 1}, result["findings"])
        self.assertEqual(result["counts"]["touch_height_unknown"], 1)
        self.assertEqual(result["verdict"], "fail")

    def test_unknown_container_intent_not_assumed_document_overflow(self):
        value = positive()
        container = value["observations"][0]["scroll_containers"][0]
        container["kind"] = "unknown"
        result = evaluate(value)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertEqual(result["counts"]["scroll_classification_unknown"], 1)
        self.assertEqual(result["counts"]["document_overflow"], 0)
        self.assertEqual(result["counts"]["unexpected_internal_overflow"], 0)
        container["kind"] = "unintentional"
        result = evaluate(value)
        self.assertEqual(result["counts"]["unexpected_internal_overflow"], 1)

    def test_missing_measurement_null_not_counted_as_negative_or_zero(self):
        value = positive()
        row = value["observations"][0]
        for key in ("document_scroll_width_px", "primary_action", "touch_targets", "scroll_containers", "sticky_overlap"):
            row[key] = None
        result = evaluate(value)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertEqual(active(result), {
            "document_measurement_missing": 1, "primary_measurement_missing": 1, "touch_measurement_missing": 1,
            "scroll_measurement_missing": 1, "sticky_overlap_unknown": 1,
        })

    def test_wrong_viewport_prevents_uncorrelated_issue_attribution(self):
        value = positive()
        value["observations"][0].update(viewport_width_px=321, sticky_overlap=True, document_scroll_width_px=500)
        result = evaluate(value)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertEqual(active(result), {"viewport_mismatch": 1})
        value["observations"][0]["viewport_width_px"] = None
        self.assertEqual(active(evaluate(value)), {"viewport_unconfirmed": 1})

    def test_advisory_failure_visible_despite_required_only_pass(self):
        value = json.loads(fixture("positive.json"))
        value["observations"][-1]["sticky_overlap"] = True
        result = evaluate(value)
        self.assertEqual(result["required_verdict"], "pass")
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["advisory_counts"]["fail"], 1)
        self.assertEqual(result["counts"]["sticky_overlap"], 1)

    def test_recorded_declaration_stays_unverified_with_no_gate(self):
        value = positive()
        value["source"] = "recorded_declaration"
        result = evaluate(value)
        self.assertEqual((result["source_reported"], result["verification"], result["gate"]),
                         ("recorded_declaration", "unverified_input", "indeterminate"))

    def test_decimal_math_independent_of_ambient_precision(self):
        value = positive()
        value["policy"]["minimum_touch_width_px"] = 44.01
        with localcontext() as context:
            context.prec = 2
            result = evaluate(value)
        self.assertIn({"category": "touch_target_too_narrow", "case": 1, "element": 1,
                       "difference_hundredths_px": 1}, result["findings"])


class Validation(unittest.TestCase):
    def invalid(self, value, reason):
        result = app.evaluate(value if isinstance(value, bytes) else json.dumps(value).encode())
        self.assertEqual(result["reason_code"], reason)
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertNotIn("counts", result)

    def test_unique_expected_and_observed_case_tuple_and_unexpected_capture(self):
        value = positive()
        value["expected"].append(value["expected"][0])
        self.invalid(value, "duplicate_expected_case")
        value = positive()
        value["observations"].append(value["observations"][0])
        self.invalid(value, "duplicate_observed_case")
        value = positive()
        value["observations"][0]["state_id"] = "unexpected"
        self.invalid(value, "unexpected_observed_case")
        value = positive()
        value["observations"][0]["height_px"] += 1
        self.invalid(value, "unexpected_observed_case")

    def test_width_lower_and_upper_bounds_and_at_least_one_required(self):
        for width in (319, 3841):
            value = positive()
            value["expected"][0]["width_px"] = width
            self.invalid(value, "width_outside_contract")
        value = positive()
        value["expected"][0]["required"] = False
        self.invalid(value, "no_required_cases")

    def test_unexecuted_capture_cannot_contain_fabricated_measurements(self):
        value = positive()
        value["observations"][0]["capture"] = "blocked"
        self.invalid(value, "unexecuted_capture_has_measurements")

    def test_duplicate_element_ordinals_and_extra_undeclared_measurements(self):
        value = positive()
        row = value["observations"][0]
        row["touch_targets"][1]["ordinal"] = 1
        self.invalid(value, "duplicate_element_ordinal")
        value = positive()
        value["observations"][0]["touch_targets"][1]["ordinal"] = 3
        self.invalid(value, "unexpected_element_ordinal")
        value = positive()
        value["expected"][0]["primary_action_required"] = False
        self.invalid(value, "unexpected_primary_measurement")
        value = positive()
        value["expected"][0]["touch_target_count"] = 0
        self.invalid(value, "invalid_element_count")

    def test_strict_types_decimal_range_and_precision(self):
        value = positive()
        value["observations"][0]["sticky_overlap"] = 1
        self.invalid(value, "invalid_boolean")
        value = positive()
        value["observations"][0]["document_scroll_width_px"] = -1
        self.invalid(value, "invalid_measurement")
        value = positive()
        value["observations"][0]["document_scroll_width_px"] = 320.001
        self.invalid(value, "unsupported_decimal_literal")
        value = positive()
        value["observations"][0]["document_scroll_width_px"] = 100001
        self.invalid(value, "invalid_measurement")

    def test_no_urls_and_no_unknown_fields(self):
        value = positive()
        value["expected"][0]["route_id"] = "https://private.invalid/"
        self.invalid(value, "invalid_identifier")
        value = positive()
        value["observations"][0]["url"] = "https://private.invalid/"
        self.invalid(value, "invalid_fields")

    def test_limits_duplicate_json_and_unsupported_version(self):
        self.invalid(b" " * (app.MAX_BYTES + 1), "input_size_limit")
        self.invalid(b"{" + b"[" * 21, "json_depth_limit")
        self.invalid(b'{"schema_version":' + b"9" * 100000 + b"}", "integer_literal_limit")
        self.invalid(b'{"schema_version":1,"schema_version":1}', "duplicate_json_member")
        value = positive()
        value["schema_version"] = 2
        self.invalid(value, "unsupported_schema_version")
        value = positive()
        value["expected"][0]["touch_target_count"] = app.MAX_ELEMENTS_PER_CASE + 1
        self.invalid(value, "element_count_limit")

    def test_bounded_details_total_counts_unchanged(self):
        value = positive()
        example = value["expected"][0]
        record = value["observations"][0]
        value["expected"], value["observations"] = [], []
        for i in range(16):
            case = {**example, "state_id": "state-"+str(i), "touch_target_count": 128, "scroll_container_count": 0}
            value["expected"].append(case)
            value["observations"].append({**record, "state_id": case["state_id"], "touch_targets": [], "scroll_containers": []})
        result = evaluate(value)
        self.assertEqual(result["counts"]["touch_target_missing"], 2048)
        self.assertEqual(len(result["findings"]), app.MAX_DETAILS)
        self.assertEqual(result["findings_omitted"], 2048 - app.MAX_DETAILS)

    def test_order_of_observations_not_reference_identity(self):
        value = json.loads(fixture("positive.json"))
        original = evaluate(value)
        value["observations"].reverse()
        self.assertEqual(evaluate(value), original)


class PrivacyAndCli(unittest.TestCase):
    def test_no_raw_route_or_state_identity_in_any_report(self):
        value = positive()
        for row in (value["expected"][0], value["observations"][0]):
            row["route_id"], row["state_id"] = "PRIVATE-ROUTE-ABC", "PRIVATE-STATE-XYZ"
        value["observations"][0]["sticky_overlap"] = True
        output = json.dumps(evaluate(value))
        self.assertNotIn("PRIVATE", output)
        self.assertNotIn("route_id", output)
        self.assertNotIn("state_id", output)
        self.assertIn('"case": 1', output)

    def test_actual_cli_valid_fail_and_malformed_use_distinct_status(self):
        script = ROOT / "responsive_check.py"
        for name, verdict in (("positive.json", "pass"), ("negative.json", "fail"), ("missing.json", "indeterminate")):
            result = subprocess.run([sys.executable, "-B", str(script)], input=fixture(name), capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(json.loads(result.stdout)["verdict"], verdict)
        invalid = subprocess.run([sys.executable, "-B", str(script)], input=b'{"PRIVATE', capture_output=True, timeout=10)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(invalid.stderr, b"")
        self.assertNotIn(b"PRIVATE", invalid.stdout)


if __name__ == "__main__":
    unittest.main()
