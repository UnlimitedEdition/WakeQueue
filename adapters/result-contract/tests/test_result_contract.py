"""Independent synthetic declarations and strict result envelope boundaries."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import result_contract as app


def encoded(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")


def declaration(ordinal=1, execution="completed", criterion="pass", origin="reported",
                validity="unverified", reason=None):
    return {"ordinal": ordinal, "execution": execution, "criterion": criterion,
            "evidence": {"origin": origin, "declared_validity": validity},
            "reason_code": reason}


def envelope(required=(True,), results=None, context=None):
    plan = {"adapter": {"id": "api-workflows", "version": "ordinal-v1"},
            "context": deepcopy(context),
            "expected": [{"ordinal": i, "required": flag}
                         for i, flag in enumerate(required, 1)]}
    # Independent canonical encoding, not the function under test.
    payload = {"schema_version": 1, "plan": plan}
    return {"schema_version": 1, "plan": plan,
            "plan_sha256": hashlib.sha256(encoded(payload)).hexdigest(),
            "results": [declaration()] if results is None else deepcopy(results)}


CONTEXT = {"base_commit": "a" * 40, "criteria_sha256": "b" * 64,
           "input_sha256": "c" * 64, "environment_sha256": "d" * 64}


def seal(value):
    payload = {"schema_version": 1, "plan": value["plan"]}
    value["plan_sha256"] = hashlib.sha256(encoded(payload)).hexdigest()
    return value


class ResultContractTests(unittest.TestCase):
    def evaluate(self, value):
        report = app.summarize(encoded(value))
        self.assertEqual(report["verification"], "offline_unverified_input")
        self.assertEqual(report["gate"], "indeterminate")
        return report

    def invalid(self, value, reason):
        report = self.evaluate(value)
        self.assertEqual(report["evaluation"], "invalid_input")
        self.assertEqual(report["declared_verdict"], "indeterminate")
        self.assertEqual(report["reason_code"], reason)
        self.assertNotIn("rows", report)

    def test_independent_known_plan_digest(self):
        plan = envelope()["plan"]
        self.assertEqual(app.plan_sha256(plan),
                         "e8f36753012d655350d6e84f5e24ebaacdd1d0376ac5b9c2957551ba4d2c10e3")
        reversed_plan = dict(reversed(list(plan.items())))
        self.assertEqual(app.plan_sha256(reversed_plan), app.plan_sha256(plan))

    def test_mixed_fixture_declared_failure_and_missing_required(self):
        value = json.loads((ROOT / "fixtures/mixed.json").read_bytes())
        report = self.evaluate(value)
        self.assertEqual(report["declared_verdict"], "issues_declared")
        self.assertEqual(report["evaluation"], "partial_declaration")
        self.assertEqual((report["expected_count"], report["submitted_count"]), (9, 7))
        self.assertEqual((report["missing_required"], report["missing_optional"]), (1, 1))
        self.assertEqual(report["unresolved_required"], 3)
        self.assertEqual(report["unresolved_submitted_optional"], 2)
        self.assertEqual(report["declared_criterion_counts"],
                         {"pass": 1, "fail": 2, "indeterminate": 3, "not_applicable": 1})
        self.assertEqual(report["non_demo_criterion_counts"]["fail"], 1)
        self.assertEqual(report["declared_origin_counts"]["demo"], 1)

    def test_ordinal_order_canonical_not_submission_order(self):
        value = envelope((True, True), [declaration(2), declaration(1)])
        a = self.evaluate(value)
        value["results"].reverse()
        self.assertEqual(a, self.evaluate(value))
        self.assertEqual([r["ordinal"] for r in a["rows"]], [1, 2])

    def test_current_unverified_claim_is_not_a_release_pass(self):
        report = self.evaluate(envelope())
        self.assertEqual(report["declared_verdict"], "no_issues_declared")
        self.assertEqual(report["evaluation"], "complete_declaration")
        self.assertEqual(report["effective_validity_counts"],
                         {"unverified": 1, "missing": 0, "stale": 0})

    def test_verified_claim_is_always_effectively_unverified(self):
        value = envelope(results=[declaration(origin="measured", validity="verified")],
                         context=CONTEXT)
        report = self.evaluate(value)
        self.assertEqual(report["declared_validity_counts"]["verified"], 1)
        self.assertEqual(report["rows"][0]["declared_evidence_validity"], "verified")
        self.assertEqual(report["rows"][0]["effective_evidence_validity"], "unverified")
        self.assertNotIn("verified", report["effective_validity_counts"])
        wire = app.private_check_run(encoded(value))
        self.assertEqual(wire["results"][0]["evidence"],
                         {"origin": "measured", "validity": "unverified"})

    def test_demo_fail_never_becomes_declared_non_demo_issue(self):
        demo_fail = declaration(1, criterion="fail", origin="demo", validity="verified",
                                reason="criterion_failed")
        demo_pass = declaration(2, origin="demo")
        report = self.evaluate(envelope((True, True), [demo_fail, demo_pass]))
        self.assertEqual(report["declared_criterion_counts"]["fail"], 1)
        self.assertEqual(report["non_demo_criterion_counts"]["fail"], 0)
        self.assertEqual(report["declared_verdict"], "indeterminate")
        self.assertEqual(report["unresolved_required"], 2)
        blocked = declaration(2, "blocked", "indeterminate", validity="missing",
                              reason="environment_unavailable")
        report = self.evaluate(envelope((True, True), [demo_fail, blocked]))
        self.assertEqual(report["declared_verdict"], "blocked")
        blocked["evidence"]["origin"] = "demo"
        self.assertEqual(self.evaluate(envelope((True, True), [demo_fail, blocked]))
                         ["declared_verdict"], "indeterminate")

    def test_non_demo_declared_failure_preserved_despite_blocked_or_absent(self):
        fail = declaration(1, criterion="fail", reason="criterion_failed")
        blocked = declaration(2, "blocked", "indeterminate", validity="missing",
                              reason="tool_unavailable")
        report = self.evaluate(envelope((False, True, True), [fail, blocked]))
        self.assertEqual(report["declared_verdict"], "issues_declared")
        self.assertEqual(report["evaluation"], "partial_declaration")
        self.assertEqual(report["missing_required"], 1)

    def test_no_results_and_explicit_not_run_distinct(self):
        missing = self.evaluate(envelope(results=[]))
        skipped = self.evaluate(envelope(results=[declaration(
            execution="not_run", criterion="indeterminate", validity="missing",
            reason="skipped")]))
        self.assertEqual(missing["declared_verdict"], "not_run")
        self.assertEqual(skipped["declared_verdict"], "not_run")
        self.assertEqual(missing["rows"], [{"ordinal": 1, "required": True, "presence": "absent"}])
        self.assertEqual(skipped["rows"][0]["presence"], "submitted")
        self.assertEqual(skipped["execution_counts"]["not_run"], 1)
        self.assertEqual((missing["missing_required"], skipped["missing_required"]), (1, 0))

    def test_optional_exemptions_and_required_na_do_not_hide_coverage(self):
        na = declaration(2, criterion="not_applicable", reason="not_applicable")
        skip = declaration(3, "not_run", "indeterminate", validity="missing", reason="skipped")
        optional = self.evaluate(envelope((True, False, False, False),
                                         [declaration(1), na, skip]))
        self.assertEqual(optional["declared_verdict"], "no_issues_declared")
        self.assertEqual(optional["missing_optional"], 1)
        self.assertEqual(optional["unresolved_submitted_optional"], 0)
        required = self.evaluate(envelope((True, True, True, False),
                                         [declaration(1), na, skip]))
        self.assertEqual(required["declared_verdict"], "indeterminate")
        self.assertEqual(required["unresolved_required"], 2)

    def test_only_optional_results_cannot_complete_required_scope(self):
        report = self.evaluate(envelope((False,), [declaration()]))
        self.assertEqual(report["evaluation"], "partial_declaration")
        self.assertEqual(report["declared_verdict"], "indeterminate")

    def test_optional_uncertainty_is_visible(self):
        unknown = declaration(2, criterion="indeterminate", validity="missing",
                              reason="insufficient_evidence")
        report = self.evaluate(envelope((True, False), [declaration(1), unknown]))
        self.assertEqual(report["declared_verdict"], "indeterminate")
        self.assertEqual(report["unresolved_submitted_optional"], 1)

    def test_interrupted_measured_attempt_is_not_completed(self):
        result = declaration(execution="timeout", criterion="indeterminate",
                             origin="measured", validity="verified", reason="timeout")
        report = self.evaluate(envelope(results=[result]))
        self.assertEqual(report["declared_verdict"], "indeterminate")
        self.assertEqual(report["execution_counts"]["timeout"], 1)
        self.assertEqual(report["declared_criterion_counts"]["pass"], 0)
        self.assertEqual(report["effective_validity_counts"]["unverified"], 1)

    def test_stale_missing_and_invalid_evidence_not_pass_or_fail(self):
        stale = declaration(criterion="indeterminate", validity="stale", reason="stale_evidence")
        report = self.evaluate(envelope(results=[stale]))
        self.assertEqual(report["declared_verdict"], "indeterminate")
        self.assertEqual(report["effective_validity_counts"]["stale"], 1)
        for criterion in ("pass", "fail", "not_applicable"):
            for validity in ("stale", "missing"):
                reason = {"pass": None, "fail": "criterion_failed",
                          "not_applicable": "not_applicable"}[criterion]
                self.invalid(envelope(results=[declaration(criterion=criterion, validity=validity,
                                                           reason=reason)]),
                             "criterion_evidence_unavailable")
        invalid = declaration(criterion="indeterminate", validity="verified", reason="invalid_evidence")
        self.invalid(envelope(results=[invalid]), "inconsistent_evidence_claim")

    def test_every_noncompleted_execution_rejects_completed_criterion(self):
        for execution in ("blocked", "cancelled", "timeout", "not_run"):
            result = declaration(execution=execution, criterion="pass")
            self.invalid(envelope(results=[result]), "inconsistent_execution_criterion")

    def test_reason_execution_and_applicability_consistency(self):
        bad = [
            declaration(criterion="pass", reason="criterion_failed"),
            declaration(criterion="fail"),
            declaration(criterion="not_applicable"),
            declaration("1", criterion="not_applicable", reason="not_applicable"),
            declaration(execution="cancelled", criterion="indeterminate", reason="timeout"),
            declaration(execution="blocked", criterion="indeterminate", reason="skipped"),
            declaration(execution="not_run", criterion="indeterminate", reason="skipped"),
            declaration(criterion="indeterminate", validity="stale", reason="insufficient_evidence"),
            declaration(criterion="indeterminate", validity="unverified", reason="stale_evidence"),
        ]
        for row in bad:
            self.assertEqual(self.evaluate(envelope(results=[row]))["evaluation"], "invalid_input")
        for reason in app.BLOCKED_REASONS:
            result = declaration(execution="blocked", criterion="indeterminate",
                                 validity="missing", reason=reason)
            self.assertEqual(self.evaluate(envelope(results=[result]))["declared_verdict"], "blocked")
        cancel = declaration(execution="cancelled", criterion="indeterminate", reason="cancelled")
        self.assertEqual(self.evaluate(envelope(results=[cancel]))["declared_verdict"], "indeterminate")

    def test_wrong_plan_digest_despite_equal_counts(self):
        value = envelope((True, False), [declaration(1)], CONTEXT)
        for alter in (
            lambda plan: plan["expected"][0].update(required=False),
            lambda plan: plan["adapter"].update(id="calendar"),
            lambda plan: plan["context"].update(input_sha256="e" * 64),
        ):
            copy = deepcopy(value)
            alter(copy["plan"])
            self.invalid(copy, "plan_digest_mismatch")

    def test_duplicate_extra_noninteger_or_out_of_order_ordinal(self):
        self.invalid(envelope((True, True), [declaration(1), declaration(1)]),
                     "duplicate_result_ordinal")
        for n in (0, -1, 2, True, "1"):
            self.invalid(envelope(results=[declaration(n)]), "result_ordinal_out_of_domain")
        value = envelope((True, True))
        value["plan"]["expected"].reverse()
        self.invalid(seal(value), "invalid_expected_ordinal")
        value = envelope()
        value["plan"]["expected"][0]["required"] = 1
        self.invalid(seal(value), "invalid_required_flag")

    def test_fixed_registry_schema_parity_and_new_declaration_labels(self):
        schema=json.loads((ROOT / "result-envelope.schema.json").read_bytes())
        allowed=schema["properties"]["plan"]["properties"]["adapter"]["properties"]["id"]["enum"]
        self.assertEqual(allowed,list(app.ADAPTER_IDS))
        self.assertEqual(len(allowed),17)
        self.assertNotIn("demo-pack",allowed)
        for identity in ("schema-drift","browser-observations"):
            value=envelope()
            value["plan"]["adapter"]["id"]=identity
            self.assertEqual(self.evaluate(seal(value))["declared_verdict"],"no_issues_declared")

    def test_registry_no_unknown_adapter_or_legacy_report_dispatch(self):
        for adapter, reason in (({"id": "private-marker", "version": "ordinal-v1"},
                                 "unsupported_adapter"),
                                ({"id": "api-workflows", "version": "private-marker"},
                                 "unsupported_adapter_version"),
                                ({"id": "demo-pack", "version": "ordinal-v1"},
                                 "unsupported_adapter")):
            value = envelope()
            value["plan"]["adapter"] = adapter
            result = self.evaluate(seal(value))
            self.assertEqual(result["reason_code"], reason)
            self.assertNotIn("private-marker", json.dumps(result))
        self.invalid({"schema_version": 1, "verdict": "pass"}, "invalid_envelope_fields")

    def test_schema_boolean_float_and_unknown_fields_rejected(self):
        value = envelope()
        for version in (True, 0, 2):
            v = deepcopy(value); v["schema_version"] = version
            self.invalid(v, "unsupported_schema_version")
        for alter, expected in (
            (lambda v: v.update(gate="pass"), "invalid_envelope_fields"),
            (lambda v: v["plan"].update(private_marker="x"), "invalid_plan_fields"),
            (lambda v: v["results"][0].update(raw_log="private-marker"), "invalid_result_fields"),
            (lambda v: v["results"][0]["evidence"].update(verified=True), "invalid_evidence_fields"),
            (lambda v: v["results"][0].update(execution="executed"), "unsupported_execution"),
            (lambda v: v["results"][0].update(criterion="success"), "unsupported_criterion"),
            (lambda v: v["results"][0]["evidence"].update(origin="verified"), "unsupported_evidence_origin"),
            (lambda v: v["results"][0]["evidence"].update(declared_validity="valid"), "unsupported_declared_validity"),
        ):
            v = deepcopy(value); alter(v)
            self.invalid(v, expected)
        del value["results"][0]["reason_code"]
        self.invalid(value, "invalid_result_fields")

    def test_context_is_optional_for_summary_but_required_for_native(self):
        raw = encoded(envelope())
        self.assertEqual(app.summarize(raw)["declared_verdict"], "no_issues_declared")
        with self.assertRaisesRegex(app.InputIssue, "^native_context_unavailable$"):
            app.private_check_run(raw)
        for key, val in (("base_commit", "a" * 39), ("base_commit", "A" * 40),
                         ("input_sha256", "f" * 63), ("criteria_sha256", "z" * 64)):
            context = dict(CONTEXT, **{key: val})
            self.invalid(envelope(context=context), "invalid_context_digest")

    def test_native_projection_exact_fields_and_deterministic_ids(self):
        result = declaration(2, "completed", "indeterminate", validity="stale", reason="stale_evidence")
        value = envelope((True, False), [result], dict(CONTEXT, base_commit="e" * 64))
        wire = app.private_check_run(encoded(value))
        self.assertEqual(set(wire), {"schema_version", "adapter", "context", "expected", "results"})
        self.assertEqual(wire["context"], value["plan"]["context"])
        self.assertEqual(wire["expected"], [{"id": "case-0001", "required": True},
                                            {"id": "case-0002", "required": False}])
        self.assertEqual(wire["results"], [{"id": "case-0002", "execution": "completed",
                                          "criterion": "indeterminate",
                                          "evidence": {"origin": "reported", "validity": "stale"},
                                          "reason_code": "stale_evidence"}])
        v = deepcopy(value); v["plan"]["expected"][0]["required"] = False
        with self.assertRaisesRegex(app.InputIssue, "^plan_digest_mismatch$"):
            app.private_check_run(encoded(v))

    def test_public_output_does_not_echo_context_hashes_or_raw_identifiers(self):
        value = envelope(context=CONTEXT)
        public = json.dumps(self.evaluate(value), sort_keys=True)
        for marker in (*CONTEXT.values(), value["plan_sha256"], "api-workflows", "ordinal-v1"):
            self.assertNotIn(marker, public)
        value["results"][0]["reason_code"] = "private-secret-marker"
        self.assertNotIn("private-secret-marker", json.dumps(self.evaluate(value)))
        value = envelope()
        value["results"][0]["private-secret-key"] = "canary"
        self.assertNotIn("private-secret-key", json.dumps(self.evaluate(value)))

    def test_json_strict_limits_and_no_raw_parser_diagnostic(self):
        for raw, reason in (
            (b'{"schema_version":1,"schema_version":1}', "duplicate_json_member"),
            (b'{"schema_version":1,"schema_\\u0076ersion":1}', "duplicate_json_member"),
            (b'{"schema_version":1.0}', "noninteger_numeric_literal"),
            (b'{"schema_version":NaN}', "noninteger_numeric_literal"),
            (b'{"schema_version":' + b'9' * 100000 + b'}', "integer_literal_limit"),
            (b'[' * 25 + b']' * 25, "input_structure_limit"),
            (b'[' + b'0,' * 100001 + b'0]', "input_structure_limit"),
            (b' ' * (app.MAX_BYTES + 1), "input_byte_limit"),
            (b'{"PRIVATE-UNFINISHED', "malformed_json"),
            (b'\xff', "malformed_json"),
        ):
            with self.subTest(reason=reason):
                report = app.summarize(raw)
                self.assertEqual(report["reason_code"], reason)
                self.assertNotIn("PRIVATE-UNFINISHED", json.dumps(report))

    def test_case_and_output_limits(self):
        self.invalid(envelope((), []), "expected_count_limit")
        self.invalid(envelope((True,) * (app.MAX_CASES + 1), []), "expected_count_limit")
        self.invalid(envelope(results=[declaration()] * (app.MAX_CASES + 1)), "result_count_limit")
        result = declaration(1, criterion="indeterminate", origin="measured",
                             validity="unverified", reason="insufficient_evidence")
        rows = [dict(result, ordinal=i) for i in range(1, app.MAX_CASES + 1)]
        report = self.evaluate(envelope((True,) * app.MAX_CASES, rows))
        self.assertEqual(report["submitted_count"], app.MAX_CASES)
        self.assertEqual(report["unresolved_required"], app.MAX_CASES)
        self.assertLess(len(encoded(report)), app.MAX_OUTPUT_BYTES)
        self.assertEqual(sum(report["execution_counts"].values()), app.MAX_CASES)

    def test_counts_invariants_and_demo_exemption(self):
        demo_na = declaration(2, criterion="not_applicable", origin="demo", reason="not_applicable")
        report = self.evaluate(envelope((True, False, False), [declaration(1), demo_na]))
        self.assertEqual(report["declared_verdict"], "indeterminate")
        self.assertEqual(report["unresolved_submitted_optional"], 1)
        expected = report["expected_count"]; submitted = report["submitted_count"]
        self.assertEqual(expected, report["required_count"] + report["optional_count"])
        self.assertEqual(expected - submitted, report["missing_required"] + report["missing_optional"])
        for key in ("execution_counts", "declared_criterion_counts", "declared_origin_counts",
                    "declared_validity_counts", "effective_validity_counts"):
            self.assertEqual(sum(report[key].values()), submitted)
        self.assertEqual(sum(report["non_demo_criterion_counts"].values()),
                         submitted - report["declared_origin_counts"]["demo"])

    def test_cli_only_safe_summary_and_no_raw_args(self):
        args = [sys.executable, "-B", str(ROOT / "result_contract.py")]
        known = subprocess.run(args, input=(ROOT / "fixtures/mixed.json").read_bytes(),
                               capture_output=True, timeout=5)
        self.assertEqual(known.returncode, 0)
        self.assertEqual(json.loads(known.stdout)["declared_verdict"], "issues_declared")
        malformed = subprocess.run(args, input=b'{"PRIVATE-UNFINISHED',
                                   capture_output=True, timeout=5)
        self.assertEqual(malformed.returncode, 1)
        self.assertNotIn(b"PRIVATE-UNFINISHED", malformed.stdout + malformed.stderr)
        unsupported = subprocess.run(args + ["--private-export", "PRIVATE-ARG"],
                                     capture_output=True, timeout=5)
        self.assertEqual(unsupported.returncode, 2)
        self.assertNotIn(b"PRIVATE-ARG", unsupported.stdout + unsupported.stderr)
        self.assertFalse(unsupported.stdout)


if __name__ == "__main__":
    unittest.main()
