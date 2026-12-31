"""Synthetic, fixed browser report controls; mapper never executes the adapter."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import browser_mapping as app
import result_contract as contract


def enc(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def fixture(name):
    return json.loads((ROOT / "fixtures" / f"browser-{name}.json").read_bytes())


def seal(x):
    x["mapping_plan_sha256"] = hashlib.sha256(enc({
        "schema_version": 1, "mapping_plan": x["mapping_plan"],
    })).hexdigest()
    return x


class MappingTests(unittest.TestCase):
    def evaluate(self, x):
        report = app.summarize(enc(x))
        self.assertEqual(report["gate"], "indeterminate")
        self.assertEqual(report["verification"], "offline_unverified_input")
        return report

    def rejected(self, x, reason=None):
        report = self.evaluate(x)
        self.assertEqual(report["mapping_status"], "rejected")
        self.assertNotIn("common_summary", report)
        if reason:
            self.assertEqual(report["reason_code"], reason)

    def test_fixed_plan_hash_independent_encoding(self):
        value = fixture("positive")
        self.assertEqual(app.mapping_plan_sha256(value["mapping_plan"]),
                         value["mapping_plan_sha256"])
        self.assertEqual(seal(deepcopy(value)), value)

    def test_synthetic_positive_is_demo_not_non_demo_pass(self):
        report = self.evaluate(fixture("positive"))
        self.assertEqual(report["source_declared_verdict"], "pass")
        self.assertEqual(report["source_case_count"], 3)
        common = report["common_summary"]
        self.assertEqual(common["expected_count"], 6)
        self.assertEqual(common["declared_criterion_counts"]["pass"], 6)
        self.assertEqual(common["declared_origin_counts"]["demo"], 6)
        self.assertEqual(common["non_demo_criterion_counts"]["pass"], 0)
        self.assertEqual(common["declared_verdict"], "indeterminate")
        self.assertEqual(common["unresolved_required"], 4)

    def test_synthetic_failure_and_unknown_separate(self):
        report = self.evaluate(fixture("negative"))
        common = report["common_summary"]
        self.assertEqual(report["source_issue_count"], 6)
        self.assertEqual(report["source_unknown_count"], 4)
        self.assertEqual(common["expected_count"], 4)
        rows = common["rows"]
        self.assertEqual([r["declared_criterion"] for r in rows],
                         ["fail", "pass", "fail", "indeterminate"])
        self.assertEqual([r["required"] for r in rows], [True, True, False, False])
        self.assertEqual(common["declared_criterion_counts"]["fail"], 2)
        self.assertEqual(common["non_demo_criterion_counts"]["fail"], 0)
        self.assertEqual(common["declared_verdict"], "indeterminate")

    def test_fictional_recorded_claim_preserves_failure_with_unknown(self):
        report = self.evaluate(fixture("fictional-recorded-negative"))
        common = report["common_summary"]
        self.assertEqual(report["source_declaration"], "recorded_declaration")
        self.assertEqual(common["declared_verdict"], "issues_declared")
        self.assertEqual(common["evaluation"], "partial_declaration")
        self.assertEqual(common["unresolved_submitted_optional"], 1)
        self.assertEqual(common["declared_origin_counts"]["reported"], 4)
        self.assertEqual(common["effective_validity_counts"]["unverified"], 4)
        self.assertEqual(common["declared_validity_counts"]["verified"], 0)

    def test_missing_blocked_explicit_not_run_distinct(self):
        report = self.evaluate(fixture("incomplete"))
        rows = report["common_summary"]["rows"]
        self.assertEqual([r["presence"] for r in rows],
                         ["submitted", "submitted", "absent", "absent",
                          "submitted", "submitted", "submitted", "submitted"])
        self.assertEqual([(rows[n]["execution"], rows[n]["reason_code"]) for n in (4, 5, 6, 7)],
                         [("blocked", "input_unavailable"), ("blocked", "input_unavailable"),
                          ("not_run", "skipped"), ("not_run", "skipped")])
        self.assertEqual(report["common_summary"]["missing_required"], 2)

    def test_capped_details_not_truncating_source_issue_count(self):
        value = fixture("capped")
        self.assertEqual(len(value["report"]["details"]), 1000)
        self.assertEqual(value["report"]["omitted_detail_count"], 24)
        report = self.evaluate(value)
        self.assertEqual(report["source_issue_count"], 1024)
        self.assertEqual(report["common_summary"]["declared_criterion_counts"]["fail"], 1)
        self.assertEqual(report["source_unknown_count"], 0)

    def test_capped_policy_unknown_cannot_move_between_cases(self):
        x = fixture("capped-policy")
        source = x["report"]
        self.assertEqual([(row["issue_count"],row["unknown_count"]) for row in source["cases"]],
                         [(1024,1),(0,1)])
        self.assertEqual(source["finding_counts"]["category_policy_unknown"],1)
        self.assertEqual(source["finding_counts"]["event_identity_unknown"],1)
        self.assertEqual(len(source["details"]),1000)
        self.assertEqual(source["omitted_detail_count"],26)
        self.assertEqual(self.evaluate(x)["mapping_status"],"evaluated")
        # Replace case 1's visible event unknown with case 2's omitted
        # policy unknown. Global findings/visible totals remain in bounds,
        # but case 1 has zero policy-unknown allowance.
        source["details"][0]={"case":1,"category":"console_errors",
                              "code":"category_policy_unknown"}
        self.rejected(x,"source_detail_case_policy_mismatch")

    def test_capped_omitted_unknown_reason_must_fit_declared_group_capacity(self):
        x=fixture("capped-unknown-capacity")
        source=x["report"]
        self.assertEqual(len(source["details"]),1000)
        self.assertEqual(source["omitted_detail_count"],25)
        self.assertEqual(source["finding_counts"]["event_identity_unknown"],1)
        self.assertEqual(self.evaluate(x)["mapping_status"],"evaluated")
        # Case 2's only omitted unknown event belongs to console, not a
        # network group. The global count cannot become an interim HTTP code.
        source["finding_counts"]["event_identity_unknown"]=0
        source["finding_counts"]["event_interim_status"]=1
        self.rejected(x,"source_detail_network_unknown_capacity")
        # Nor can it require a nonexistent unknown policy category.
        source["finding_counts"]["event_interim_status"]=0
        source["finding_counts"]["event_policy_unknown"]=1
        self.rejected(x,"source_detail_policy_unknown_capacity")

    def test_capped_visible_unknown_policy_categories_must_share_case_allowance(self):
        x=fixture("capped-policy-union")
        source=x["report"]
        self.assertEqual(source["finding_counts"]["category_policy_unknown"],1)
        self.assertEqual(source["finding_counts"]["event_identity_unknown"],1)
        self.assertEqual(source["finding_counts"]["event_policy_unknown"],1)
        self.assertEqual(len(source["details"]),1000)
        self.assertEqual(source["omitted_detail_count"],27)
        self.assertEqual(self.evaluate(x)["mapping_status"],"evaluated")
        # Swap the event reason codes between console/page while preserving
        # all per-group unknown classifications and aggregate counts.
        source["details"][1]["code"]="event_identity_unknown"
        source["details"][2]["code"]="event_policy_unknown"
        self.rejected(x,"source_detail_case_policy_mismatch")

    def test_null_error_policy_cannot_have_known_classification(self):
        x=fixture("known-error-policy")
        self.assertEqual(self.evaluate(x)["mapping_status"],"evaluated")
        source=x["report"]
        self.assertEqual(source["details"][0]["code"],"unexpected_console_error")
        self.assertEqual(source["details"][1]["code"],"category_policy_unknown")
        # Move the unknown links policy into a console group whose declared
        # error was classified unexpected. Null policy cannot do that.
        source["details"][1]["category"]="console_errors"
        self.rejected(x,"source_detail_error_policy_mismatch")

    def test_null_error_policy_cannot_have_visible_identity_unknown(self):
        x=fixture("known-identity-policy")
        self.assertEqual(self.evaluate(x)["mapping_status"],"evaluated")
        source=x["report"]
        self.assertEqual(source["details"][0]["code"],"event_identity_unknown")
        source["details"][1]["category"]="console_errors"
        self.rejected(x,"source_detail_error_policy_mismatch")

    def test_zero_events_unknown_error_policy_and_network_overrides_valid(self):
        x=fixture("zero-events-network-overrides")
        report=self.evaluate(x)
        self.assertEqual(report["mapping_status"],"evaluated")
        self.assertEqual(report["source_issue_count"],1)
        self.assertEqual(report["source_unknown_count"],2)
        self.assertEqual(report["common_summary"]["declared_criterion_counts"]["fail"],1)

    def test_capped_minimum_policy_unknown_reason_forced_by_error_groups(self):
        x=fixture("capped-policy-minimum")
        source=x["report"]
        self.assertEqual(self.evaluate(x)["mapping_status"],"evaluated")
        self.assertEqual(source["finding_counts"]["category_policy_unknown"],4)
        self.assertEqual(source["finding_counts"]["event_policy_unknown"],2)
        self.assertEqual(source["omitted_detail_count"],30)
        source["finding_counts"]["event_policy_unknown"]=1
        source["finding_counts"]["event_identity_unknown"]=1
        self.rejected(x,"source_detail_policy_unknown_capacity")

    def test_expected_matrix_must_be_supplied_and_ordered(self):
        value = fixture("positive")
        del value["mapping_plan"]
        self.rejected(value, "mapping_envelope_fields")
        value = fixture("positive")
        value["mapping_plan"]["expected_cases"].reverse()
        self.rejected(seal(value), "mapping_expected_ordinal")
        value = fixture("positive")
        value["mapping_plan"]["expected_cases"] = []
        self.rejected(seal(value), "mapping_expected_count_limit")
        value = fixture("positive")
        for case in value["mapping_plan"]["expected_cases"]:
            case["required"] = False
        self.rejected(seal(value), "mapping_required_case_missing")

    def test_digest_change_and_source_mismatch(self):
        value = fixture("negative")
        value["mapping_plan"]["source"] = "recorded_declaration"
        self.rejected(value, "mapping_plan_digest_mismatch")
        self.rejected(seal(value), "source_plan_mismatch")
        value = fixture("negative")
        value["mapping_plan"]["expected_cases"][0]["required"] = False
        value["mapping_plan"]["expected_cases"][1]["required"] = True
        self.rejected(value, "mapping_plan_digest_mismatch")
        self.rejected(seal(value), "source_case_required_mismatch")

    def test_report_case_count_ordinal_and_required_mismatch(self):
        for mutate, reason in (
            (lambda r: r["cases"].pop(), "source_case_count_mismatch"),
            (lambda r: r["cases"].reverse(), "source_case_ordinal_mismatch"),
            (lambda r: r["cases"][0].update(case=True), "source_case_ordinal_mismatch"),
            (lambda r: r["cases"][0].update(required=1), "source_case_required_mismatch"),
            (lambda r: r.update(expected_count=7), "source_expected_count"),
        ):
            x = fixture("negative")
            mutate(x["report"])
            self.rejected(x, reason)

    def test_reject_invalid_source_report_or_attempted_trust(self):
        for field, value in (("verification", "verified"), ("gate", "pass"),
                             ("schema_version", True), ("report_type", "other")):
            x = fixture("positive")
            x["report"][field] = value
            self.rejected(x, "source_report_contract")
        x = fixture("positive")
        x["report"] = {"input_status": "invalid", "reason_code": "PRIVATE-DIAGNOSTIC"}
        self.rejected(x, "source_report_not_evaluated")
        self.assertNotIn("PRIVATE-DIAGNOSTIC", json.dumps(self.evaluate(x)))

    def test_group_count_completeness_and_shape(self):
        for mutate, reason in (
            (lambda g: g.update(event_count=3), "source_group_count_mismatch"),
            (lambda g: g.update(event_list_present=False), "source_group_capture_mismatch"),
            (lambda g: g.update(capture_completeness="unavailable"), "source_group_completeness"),
            (lambda g: g["classifications"].update(unexpected=True), "source_group_classifications"),
            (lambda g: g.update(url="PRIVATE-URL"), "source_group_fields"),
        ):
            x = fixture("negative")
            mutate(x["report"]["cases"][0]["categories"]["console_errors"])
            self.rejected(x, reason)

    def test_case_and_global_aggregate_inconsistency(self):
        for mutate, reason in (
            (lambda r: r["cases"][0].update(issue_count=0), "source_case_verdict_mismatch"),
            (lambda r: r["cases"][0].update(issue_count=4), "source_case_classification_mismatch"),
            (lambda r: r.update(issue_count=5), "source_aggregate_count_mismatch"),
            (lambda r: r.update(verdict="pass"), "source_aggregate_verdict_mismatch"),
            (lambda r: r["event_counts"].update(unexpected=0), "source_event_count_mismatch"),
            (lambda r: r["case_counts"].update(fail=0), "source_case_count_mismatch"),
            (lambda r: r["finding_counts"].update(unexpected_http_status=0), "source_finding_count_mismatch"),
        ):
            x = fixture("negative")
            mutate(x["report"])
            self.rejected(x, reason)

    def test_unknown_counts_cannot_hide_partial_coverage(self):
        x = fixture("negative")
        x["report"]["cases"][1]["unknown_count"] = 0
        self.rejected(x, "source_case_classification_mismatch")
        x = fixture("negative")
        x["report"]["cases"][1]["unknown_count"] = 20
        self.rejected(x, "source_case_classification_mismatch")
        x = fixture("incomplete")
        x["report"]["cases"][1]["categories"] = {"fabricated": {}}
        self.rejected(x, "source_uncaptured_case_mismatch")

    def test_details_omission_not_silent_truncation(self):
        x = fixture("negative")
        x["report"]["details"].pop()
        self.rejected(x, "source_omitted_count_mismatch")
        x["report"]["omitted_detail_count"] = 1
        self.rejected(x, "source_omitted_count_mismatch")
        x = fixture("capped")
        x["report"]["omitted_detail_count"] = 23
        self.rejected(x, "source_omitted_count_mismatch")

    def test_detail_ordinal_category_status_and_duplicates(self):
        for alter, reason in (
            (lambda d: d[0].update(case=3), "source_detail_case"),
            (lambda d: d[0].update(category="links"), "source_detail_category_mismatch"),
            (lambda d: d[0].update(event=0), "source_detail_event"),
            (lambda d: d[0].update(status_code=500), "source_detail_status_mismatch"),
            (lambda d: d[2].update(status_code=99), "source_detail_status"),
            (lambda d: d.__setitem__(1, deepcopy(d[0])), "source_duplicate_detail"),
            (lambda d: d[0].update(message="PRIVATE-DIAGNOSTIC"), "source_detail_fields"),
        ):
            x = fixture("negative")
            alter(x["report"]["details"])
            self.rejected(x, reason)

    def test_private_common_projection_and_context_unavailable(self):
        wrapper = fixture("positive")
        private = app.private_envelope(enc(wrapper))
        self.assertEqual(private["plan"]["context"], None)
        with self.assertRaisesRegex(contract.InputIssue, "^native_context_unavailable$"):
            contract.private_check_run(enc(private))
        wrapper = fixture("fictional-recorded-negative")
        private = app.private_envelope(enc(wrapper))
        wire = contract.private_check_run(enc(private))
        self.assertEqual(wire["adapter"]["id"], "browser-observations")
        self.assertEqual(wire["context"], wrapper["mapping_plan"]["context"])
        self.assertEqual([row["id"] for row in wire["expected"]], [f"case-{i:04d}" for i in range(1, 5)])
        self.assertTrue(all(row["evidence"] == {"origin":"reported","validity":"unverified"}
                            for row in wire["results"]))
        self.assertEqual(wire["results"][2]["criterion"], "fail")
        self.assertEqual(wire["results"][3]["criterion"], "indeterminate")

    def test_public_no_private_context_or_raw_report(self):
        value = fixture("fictional-recorded-negative")
        report = self.evaluate(value)
        public = json.dumps(report)
        for marker in (*value["mapping_plan"]["context"].values(),
                       value["mapping_plan_sha256"], "browser-observations", "ordinal-v1",
                       "status_code", "finding_counts", "private-route"):
            self.assertNotIn(marker, public)
        value["report"]["details"][0]["url"] = "PRIVATE-URL"
        self.assertNotIn("PRIVATE-URL", json.dumps(self.evaluate(value)))

    def test_input_bounds_strict_json_and_no_parser_echo(self):
        for raw, reason in (
            (b' ' * (app.MAX_INPUT + 1), "mapping_input_byte_limit"),
            (b'{"schema_version":1,"schema_version":1}', "duplicate_json_member"),
            (b'{"schema_version":1.0}', "noninteger_numeric_literal"),
            (b'{"schema_version":' + b'9' * 100000 + b'}', "integer_literal_limit"),
            (b'[' * 25 + b']' * 25, "mapping_structure_limit"),
            (b'{"PRIVATE-UNFINISHED', "mapping_malformed_json"),
        ):
            result = app.summarize(raw)
            self.assertEqual(result["mapping_status"], "rejected")
            self.assertEqual(result["reason_code"], reason)
            self.assertNotIn("PRIVATE-UNFINISHED", json.dumps(result))
        x = fixture("positive")
        x["mapping_plan"]["expected_cases"] = [
            {"case": i, "required": True} for i in range(1, 258)
        ]
        self.rejected(seal(x), "mapping_expected_count_limit")

    def test_cli_only_summary_fixed_exit(self):
        args = [sys.executable, "-B", str(ROOT / "browser_mapping.py")]
        run = subprocess.run(args, input=(ROOT / "fixtures/browser-negative.json").read_bytes(),
                             capture_output=True, timeout=5)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(json.loads(run.stdout)["mapping_status"], "evaluated")
        run = subprocess.run(args, input=b'{"PRIVATE-UNFINISHED',
                             capture_output=True, timeout=5)
        self.assertEqual(run.returncode, 1)
        self.assertNotIn(b"PRIVATE-UNFINISHED", run.stdout + run.stderr)
        run = subprocess.run(args + ["PRIVATE-ARG"], capture_output=True, timeout=5)
        self.assertEqual(run.returncode, 2)
        self.assertNotIn(b"PRIVATE-ARG", run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
