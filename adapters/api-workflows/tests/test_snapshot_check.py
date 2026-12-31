"""Deterministic checks over synthetic data; no external process or service."""
from copy import deepcopy
from pathlib import Path
from unittest import TestCase
import json

from api_snapshot_check import (
    InvalidInput, MAX_FILE_BYTES, bounded_json, canonical_bytes, compare, fixture_digest,
    plan_digest, read_json, reject_duplicate_keys, validate_plan,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class SnapshotTests(TestCase):
    def setUp(self):
        self.plan = read_json(FIXTURES / "plan.json")
        self.evidence = read_json(FIXTURES / "pass.json")

    def check(self, status, code, fixture=None):
        observed = read_json(FIXTURES / fixture) if fixture else self.evidence
        result = compare(self.plan, observed)
        self.assertEqual(result["status"], status)
        self.assertIn(code, [finding["code"] for finding in result["findings"]])
        return result

    def test_pass(self):
        report = self.check("PASS", "expected_effect_matched")
        self.assertTrue(report["complete"])
        self.assertEqual(report["metrics"]["before_rows"], 3)
        self.assertEqual(report["metrics"]["after_rows"], 4)

    def test_wrong_counter_with_success_status(self):
        self.check("FAIL", "expected_effect_wrong_or_repeated", "http200-wrong-counter.json")

    def test_missing_effect_with_success_status(self):
        self.check("FAIL", "expected_effect_missing", "http200-missing-effect.json")

    def test_duplicate_effect_new_identity(self):
        report = self.check("FAIL", "duplicate_row_or_effect", "http200-duplicate-effect.json")
        self.assertEqual(report["metrics"]["duplicate_effects_with_new_ids"], 1)

    def test_same_row_id_duplicated(self):
        self.evidence["after"]["rows"].append(deepcopy(self.plan["expected_insert"]))
        result = self.check("FAIL", "duplicate_row_or_effect")
        self.assertEqual(result["metrics"]["duplicate_row_ids"], 1)

    def test_unrelated_tenant_changed(self):
        self.check("FAIL", "unintended_row_changes", "http200-unintended-effect.json")

    def test_unrelated_row_deleted(self):
        self.evidence["after"]["rows"].pop(1)
        self.check("FAIL", "unintended_row_changes")

    def test_unrelated_row_inserted(self):
        self.evidence["after"]["rows"].append({**self.plan["expected_insert"], "reading_id": "other-new",
                                              "hours_hundredths": 12})
        self.check("FAIL", "unintended_row_changes")

    def test_unavailable_snapshot_not_pass(self):
        # Explicit unavailability blocks dependent checks, not a product failure.
        result = self.check("BLOCKED", "unavailable", "database-unavailable.json")
        self.assertFalse(result["complete"])
        self.assertIn("BLOCKED", [finding["status"] for finding in result["findings"]])

    def test_not_run(self):
        result = self.check("NOT_RUN", "not_run", "not-run.json")
        self.assertFalse(result["complete"])

    def test_blocked_complete_run(self):
        self.evidence = {"schema_version": 1, "evidence_kind": "synthetic_snapshot",
                         "run_status": "unavailable", "response": None, "before": None, "after": None}
        self.check("BLOCKED", "unavailable")

    def test_no_observation_is_not_pass(self):
        self.evidence["after"] = None
        self.check("INCONCLUSIVE", "missing_or_invalid_capture")

    def test_request_correlation(self):
        self.evidence["after"]["request_id"] = "request-002"
        self.check("INCONCLUSIVE", "capture_correlation_mismatch")

    def test_fixture_correlation(self):
        self.evidence["response"]["fixture_sha256"] = "0" * 64
        self.check("INCONCLUSIVE", "capture_correlation_mismatch")

    def test_target_correlation(self):
        self.evidence["after"]["target"]["counter_id"] = "counter-b"
        self.check("INCONCLUSIVE", "capture_target_mismatch")

    def test_snapshot_phase_correlation(self):
        self.evidence["after"]["phase"] = "before"
        self.check("INCONCLUSIVE", "snapshot_source_phase_or_scope_mismatch")

    def test_snapshot_scope_correlation(self):
        self.evidence["after"]["scope"] = "partial"
        self.check("INCONCLUSIVE", "snapshot_source_phase_or_scope_mismatch")

    def test_independent_source_type(self):
        self.evidence["before"]["source"] = "synthetic_api_capture"
        self.check("INCONCLUSIVE", "snapshot_source_phase_or_scope_mismatch")

    def test_wrong_starting_state(self):
        self.evidence["before"]["rows"][0]["hours_hundredths"] = 39999
        self.check("INCONCLUSIVE", "initial_fixture_mismatch")

    def test_malformed_snapshot_not_product_failure(self):
        self.evidence["after"]["rows"][0]["hours_hundredths"] = True
        self.check("INCONCLUSIVE", "invalid_row_hours")

    def test_http_status_mismatch(self):
        self.evidence["response"]["status"] = 500
        self.check("FAIL", "unexpected_http_status")

    def test_response_missing_required_field(self):
        del self.evidence["response"]["body"]["counter_id"]
        self.check("FAIL", "response_schema_mismatch")

    def test_boolean_does_not_match_integer_schema(self):
        self.evidence["response"]["body"]["hours_hundredths"] = True
        self.check("FAIL", "response_schema_mismatch")

    def test_response_value_mismatch(self):
        self.evidence["response"]["body"]["hours_hundredths"] = 43315
        self.check("FAIL", "unexpected_response_value")

    def test_incomplete_other_checks_do_not_hide_confident_fail(self):
        self.evidence["response"]["status"] = 500
        self.evidence["after"] = None
        result = self.check("FAIL", "unexpected_http_status")
        self.assertFalse(result["complete"])

    def test_missing_capture_with_not_run_claim_conflicts(self):
        self.evidence["run_status"] = "not_run"
        self.check("INCONCLUSIVE", "run_status_conflicts_with_capture")

    def test_non_synthetic_evidence_rejected(self):
        self.evidence["evidence_kind"] = "measured"
        self.check("INCONCLUSIVE", "unsupported_evidence_kind")

    def test_digest_invariant_to_row_order(self):
        digest = fixture_digest(self.plan["fixture_id"], self.plan["before_rows"])
        criteria = plan_digest(self.plan)
        self.evidence["before"]["rows"].reverse()
        self.evidence["after"]["rows"].reverse()
        self.plan["before_rows"].reverse()
        self.check("PASS", "initial_fixture_matched")
        self.assertEqual(fixture_digest(self.plan["fixture_id"], self.plan["before_rows"]), digest)
        self.assertEqual(plan_digest(self.plan), criteria)

    def test_deterministic_result_and_nonmutation(self):
        before = canonical_bytes(self.evidence)
        first = compare(self.plan, self.evidence)
        self.assertEqual(canonical_bytes(first), canonical_bytes(compare(deepcopy(self.plan), deepcopy(self.evidence))))
        self.assertEqual(canonical_bytes(self.evidence), before)

    def test_result_does_not_dump_response_body(self):
        self.evidence["response"]["body"]["counter_id"] = "synthetic-private-marker"
        report = self.check("FAIL", "unexpected_response_value")
        self.assertNotIn("synthetic-private-marker", json.dumps(report))

    def test_bad_expected_plan_target_fails_as_input_error(self):
        self.plan["target"]["tenant_id"] = "tenant-c"
        with self.assertRaisesRegex(InvalidInput, "inconsistent_plan_target"):
            validate_plan(self.plan)

    def test_duplicate_fixture_ids_fail_as_input_error(self):
        self.plan["before_rows"].append(deepcopy(self.plan["before_rows"][0]))
        with self.assertRaisesRegex(InvalidInput, "duplicate_fixture_ids"):
            compare(self.plan, self.evidence)


    def test_full_plan_identity_correlation(self):
        self.plan["check_id"] = "different-check"
        self.check("INCONCLUSIVE", "capture_plan_correlation_mismatch")

    def test_changed_expected_effect_not_same_experiment(self):
        self.plan["expected_insert"]["hours_hundredths"] += 1
        self.plan["expected_body"]["hours_hundredths"] += 1
        self.check("INCONCLUSIVE", "capture_plan_correlation_mismatch")

    def test_changed_http_contract_not_same_experiment(self):
        self.plan["expected_status"] = 201
        self.check("INCONCLUSIVE", "capture_plan_correlation_mismatch")

    def test_response_failure_not_attributed_to_wrong_baseline(self):
        self.evidence["before"]["rows"][0]["hours_hundredths"] -= 1
        self.evidence["response"]["status"] = 409
        outcome = self.check("INCONCLUSIVE", "initial_fixture_mismatch")
        self.assertFalse(outcome["complete"])
        self.assertNotIn("FAIL", [item["status"] for item in outcome["findings"]])

    def test_missing_before_blocks_response_conclusion(self):
        self.evidence["before"] = None
        self.evidence["response"]["status"] = 500
        outcome = self.check("INCONCLUSIVE", "missing_correlated_initial_snapshot")
        self.assertFalse(outcome["complete"])
        self.assertNotIn("FAIL", [item["status"] for item in outcome["findings"]])

    def test_public_result_never_echoes_supplied_identifiers_or_digests(self):
        self.plan["check_id"] = "synthetic-private-marker-check"
        self.plan["fixture_id"] = "synthetic-private-marker-fixture"
        self.plan["request_id"] = "synthetic-private-marker-request"
        fixture_hash = fixture_digest(self.plan["fixture_id"], self.plan["before_rows"])
        criteria_hash = plan_digest(self.plan)
        for capture in (self.evidence["before"], self.evidence["after"], self.evidence["response"]):
            capture["request_id"] = self.plan["request_id"]
            capture["fixture_sha256"] = fixture_hash
            capture["plan_sha256"] = criteria_hash
        report = self.check("PASS", "initial_fixture_matched")
        encoded = json.dumps(report)
        for marker in ("synthetic-private-marker", fixture_hash, criteria_hash,
                       self.plan["target"]["tenant_id"], self.plan["expected_insert"]["reading_id"]):
            self.assertNotIn(marker, encoded)

    def test_invalid_json_is_bounded_without_echo(self):
        for data in (b'{"a":1,"a":1}', b'NaN', b'1e400', b'[' * 33 + b']' * 33,
                     b' ' * (MAX_FILE_BYTES + 1)):
            with self.subTest(data_length=len(data)), self.assertRaises(InvalidInput):
                bounded_json(data)

    def test_regular_file_only(self):
        with self.assertRaisesRegex(InvalidInput, "invalid_input_file"):
            read_json(FIXTURES)
        special = Path("/dev/null")
        if special.exists():
            with self.assertRaisesRegex(InvalidInput, "invalid_input_file"):
                read_json(special)

    def test_duplicate_json_keys(self):
        with self.assertRaisesRegex(InvalidInput, "duplicate_json_key"):
            reject_duplicate_keys([("status", 200), ("status", 500)])
