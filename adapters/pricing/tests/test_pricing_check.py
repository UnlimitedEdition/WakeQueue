"""Manually calculated synthetic cases and adversarial input boundaries."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fixture_builder as fixtures
import pricing_check as app


def encoded(obj):
    return json.dumps(obj, sort_keys=True).encode("utf-8")


def single(case):
    return {"schema_version": 1, "cases": [case]}


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.cases = fixtures.manifest()["cases"]
        self.base = deepcopy(self.cases[0])

    def test_frozen_manual_fixture_reproduced(self):
        raw = (ROOT / "fixtures" / "known-cases.json").read_bytes()
        self.assertEqual(json.loads(raw), fixtures.manifest())
        report = app.evaluate(raw)
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["case_counts"], {"pass": 25, "fail": 0, "indeterminate": 0})
        self.assertEqual(report["findings"], [])

    def test_each_independent_expected_value_and_reason(self):
        for case in self.cases:
            with self.subTest(case=case["case_id"]):
                expected, result = app.compute(case)
                self.assertEqual(result, expected)

    def test_declared_order_changes_total(self):
        _, first = app.compute(self.cases[0]); _, second = app.compute(self.cases[1])
        self.assertEqual(first["total_minor"], 2760)
        self.assertEqual(second["total_minor"], 2784)

    def test_rounding_exact_rational_tie_and_neighbors(self):
        expected = {"half_up": (0, 1, 1, 2), "half_even": (0, 0, 1, 2)}
        for mode, values in expected.items():
            self.assertEqual(tuple(app.round_ratio(n, 10, mode) for n in (4, 5, 6, 15)), values)
        self.assertEqual(app.round_ratio(25,10,"half_even"), 2)
        self.assertEqual(app.round_ratio(25,10,"half_up"), 3)
        with self.assertRaises(app.InputIssue):
            app.round_ratio(-1,10,"half_up")

    def test_wrong_coherent_expected_values_fail(self):
        report = app.evaluate((ROOT / "fixtures" / "wrong-expected.json").read_bytes())
        self.assertEqual(report["verdict"], "fail")
        self.assertEqual(report["case_counts"]["fail"], 1)
        self.assertIn("discount_minor_mismatch", report["findings"][0]["codes"])
        self.assertIn("total_minor_mismatch", report["findings"][0]["codes"])

    def test_rejection_reason_and_status_mismatch(self):
        case = deepcopy(next(c for c in self.cases if c["case_id"] == "duplicate-rejected"))
        case["expected"] = fixtures.reject("inactive_coupon")
        self.assertEqual(app.evaluate(encoded(single(case)))["findings"][0]["codes"], ["rejection_reason_mismatch"])
        case["expected"] = fixtures.priced(1000,0,1000,0,1000,2)
        self.assertEqual(app.evaluate(encoded(single(case)))["findings"][0]["codes"], ["result_status_mismatch"])

    def test_inconsistent_expected_totals_indeterminate(self):
        self.base["expected"]["total_minor"] += 1
        self.assert_code(self.base,"inconsistent_expected_totals")

    def test_expected_coupon_counts_must_describe_all_declared_coupons(self):
        self.base["expected"]["applied_coupons"] = 3
        self.assert_code(self.base,"inconsistent_expected_coupon_counts")

    def assert_code(self, case, code):
        report = app.evaluate(encoded(single(case)))
        self.assertEqual(report["verdict"], "indeterminate")
        self.assertEqual(report["findings"], [{"case": 1,"verdict":"indeterminate","codes":[code]}])

    def test_negative_out_of_domain_and_boolean_fields(self):
        for field,value,code in (("quantity",-1,"quantity_out_of_domain"),("quantity",True,"quantity_out_of_domain"),
                                 ("unit_minor",-1,"unit_price_out_of_domain"),("unit_minor",app.MAX_MINOR+1,"unit_price_out_of_domain")):
            case=deepcopy(self.base); case[field]=value
            with self.subTest(field=field,value=value): self.assert_code(case,code)

    def test_percent_and_tax_caps(self):
        for value in (-1,app.BASIS+1):
            case=deepcopy(self.base); case["coupons"][0]["value"]=value
            self.assert_code(case,"discount_rate_out_of_domain")
            case=deepcopy(self.base); case["policy"]["tax_basis_points"]=value
            self.assert_code(case,"tax_rate_out_of_domain")

    def test_amount_and_currency_fields(self):
        case=deepcopy(self.base); case["coupons"][1]["value"]=-1
        self.assert_code(case,"amount_coupon_out_of_domain")
        case=deepcopy(self.base); case["coupons"][1]["currency"]="USD"
        self.assert_code(case,"coupon_currency_mismatch")
        case=deepcopy(self.base); case["currency"]="USD"
        self.assert_code(case,"currency_mismatch")
        case=deepcopy(self.base); case["coupons"][0]["currency"]="EUR"
        self.assert_code(case,"percentage_coupon_currency_must_be_null")

    def test_subtotal_and_total_upper_bounds(self):
        case=deepcopy(self.base); case["unit_minor"]=app.MAX_MINOR; case["quantity"]=2
        self.assert_code(case,"subtotal_exceeds_bound")
        case=deepcopy(self.base); case["unit_minor"]=app.MAX_MINOR; case["quantity"]=1; case["coupons"]=[]
        case["expected"]=fixtures.priced(3000,700,2300,460,2760)
        self.assert_code(case,"total_exceeds_bound")

    def test_undeclared_rules_do_not_get_defaults(self):
        report=app.evaluate((ROOT/"fixtures"/"unsupported-policy.json").read_bytes())
        self.assertEqual(report["findings"][0]["codes"],["unsupported_rounding"])
        case=deepcopy(self.base); del case["policy"]["tax_basis_points"]
        self.assert_code(case,"invalid_policy_fields")
        case=deepcopy(self.base); case["policy"]["discount_order"]="cheapest-first"
        self.assert_code(case,"unsupported_discount_order")
        case=deepcopy(self.base); case["policy"]["discount_scope"]="per_unit"
        self.assert_code(case,"unsupported_discount_scope")

    def test_controlled_utc_time_and_invalid_interval(self):
        for timestamp in ("2030-01-01T00:00:00+01:00","2030-02-30T00:00:00Z","2030-01-01T00:00:60Z"):
            case=deepcopy(self.base); case["now"]=timestamp
            self.assert_code(case,"invalid_utc_timestamp")
        case=deepcopy(self.base); case["coupons"][0]["expires_at"]=case["coupons"][0]["valid_from"]
        self.assert_code(case,"invalid_coupon_validity_window")

    def test_combination_and_validity_are_declarative(self):
        for name,reason in (("noncombinable-active","multiple_active_coupons"),("expired-rejected","inactive_coupon"),
                            ("duplicate-before-inactive","duplicate_coupon"),("amount-rejected","amount_exceeds_balance")):
            case=next(c for c in self.cases if c["case_id"]==name)
            self.assertEqual(app.compute(case)[1],fixtures.reject(reason))

    def test_duplicate_manifest_case_ids_not_accepted(self):
        report=app.evaluate(encoded({"schema_version":1,"cases":[self.base,self.base]}))
        self.assertEqual(report["reason_code"],"duplicate_case_id")
        self.assertEqual(report["verdict"],"indeterminate")

    def test_float_nonfinite_and_huge_int_rejected_before_computation(self):
        for token,code in (("1.0","noninteger_numeric_literal"),("1e400","noninteger_numeric_literal"),
                           ("NaN","noninteger_numeric_literal"),("9"*100000,"integer_literal_limit")):
            raw=('{"schema_version":'+token+',"cases":[]}').encode()
            self.assertEqual(app.evaluate(raw)["reason_code"],code)

    def test_depth_limit_and_duplicate_fields(self):
        self.assertEqual(app.evaluate(b'['*25+b']'*25)["reason_code"],"input_structure_limit")
        self.assertEqual(app.evaluate(b'{"schema_version":1,"schema_version":1,"cases":[]}')["reason_code"],"duplicate_json_member")

    def test_byte_case_coupon_limits(self):
        self.assertEqual(app.evaluate(b' '*(app.MAX_BYTES+1))["reason_code"],"input_byte_limit")
        self.assertEqual(app.evaluate(encoded({"schema_version":1,"cases":[]}))["reason_code"],"case_count_limit")
        case=deepcopy(self.base); case["coupons"]=[case["coupons"][0]]*(app.MAX_COUPONS+1)
        self.assert_code(case,"coupon_count_limit")

    def test_known_discrepancy_with_unsupported_case_keeps_partial(self):
        invalid=deepcopy(self.base); invalid["case_id"]="unsupported"; invalid["policy"]["rounding"]="unknown"
        mismatch=deepcopy(self.base); mismatch["expected"]=fixtures.priced(3000,699,2301,460,2761,2)
        result=app.evaluate(encoded({"schema_version":1,"cases":[invalid,mismatch]}))
        self.assertEqual(result["verdict"],"fail")
        self.assertEqual(result["evaluation"],"partial")
        self.assertEqual(result["case_counts"],{"pass":0,"fail":1,"indeterminate":1})

    def test_no_raw_business_identifiers_or_values_echoed(self):
        case=deepcopy(self.base); case["case_id"]="synthetic-private-case"; case["coupons"][0]["id"]="synthetic-private-coupon"
        case["expected"]=fixtures.priced(3000,699,2301,460,2761,2)
        report=json.dumps(app.evaluate(encoded(single(case))))
        for marker in ("synthetic-private", "2761", "2760", "2301", "2300", "EUR"):
            self.assertNotIn(marker,report)

    def test_cli_usage_and_diagnostics_are_bounded(self):
        args=[sys.executable,"-B",str(ROOT/"pricing_check.py")]
        result=subprocess.run(args+["PRIVATE-ARG"],capture_output=True,timeout=5)
        self.assertEqual(result.returncode,2)
        self.assertNotIn(b"PRIVATE-ARG",result.stdout+result.stderr)
        result=subprocess.run(args,input=b'{"PRIVATE-UNFINISHED',capture_output=True,timeout=5)
        self.assertEqual(result.returncode,1)
        self.assertNotIn(b"PRIVATE-UNFINISHED",result.stdout+result.stderr)
        self.assertEqual(json.loads(result.stdout)["verdict"],"indeterminate")

    def test_success_exit_is_evaluation_only(self):
        args=[sys.executable,"-B",str(ROOT/"pricing_check.py")]
        result=subprocess.run(args,input=(ROOT/"fixtures"/"wrong-expected.json").read_bytes(),capture_output=True,timeout=5)
        self.assertEqual(result.returncode,0)
        self.assertEqual(json.loads(result.stdout)["verdict"],"fail")


if __name__ == "__main__":
    unittest.main()
