"""Hand-declared synthetic cases; no endpoint or real data."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import validation_check as app
import fixture_builder as fixtures


def enc(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def seal(x, bind_observations=True):
    x["plan_sha256"]=hashlib.sha256(enc({"schema_version":1,"plan":x["plan"]})).hexdigest()
    if bind_observations:
        for ob in x["observations"]:ob["plan_sha256"]=x["plan_sha256"]
    return x


def error(field,code):
    return {"field_id":field,"code":code}


def single(record,status,expected, *, observed_status=None, coverage="complete",
           observed_errors=None, capture="recorded"):
    x=fixtures.manifest()
    x["plan"]["cases"]=[{"ordinal":1,"input":record,
                        "expected":{"status":status,"errors":deepcopy(expected)}}]
    x["observations"]=[{"ordinal":1,"plan_sha256":"a"*64,"capture":capture,
                        "status":status if observed_status is None else observed_status,
                        "errors":{"coverage":coverage,
                                  "items":deepcopy(expected if observed_errors is None else observed_errors)}}]
    if capture!="recorded":
        x["observations"][0].update(status=None,errors=None)
    return seal(x)


class ValidationTests(unittest.TestCase):
    def evaluate(self,x):
        r=app.evaluate(enc(x));self.assertEqual(r["gate"],"indeterminate")
        self.assertEqual(r["verification"],"offline_unverified_input")
        return r

    def reject(self,x,reason):
        r=self.evaluate(x);self.assertEqual(r["evaluation"],"invalid_input")
        self.assertEqual(r["declared_verdict"],"indeterminate")
        self.assertEqual(r["reason_code"],reason)
        self.assertNotIn("rows",r)

    def test_independent_hand_fixture_all_rows(self):
        x=json.loads((ROOT/"fixtures/hand-declared.json").read_bytes())
        self.assertEqual(x,fixtures.manifest())
        r=self.evaluate(x)
        self.assertEqual(r["case_count"],19)
        self.assertEqual(r["observation_count"],18)
        self.assertEqual(r["reference_counts"],{"matched":17,"mismatch":2})
        self.assertEqual(r["status_comparison_counts"],
                         {"matched":11,"mismatch":1,"unknown":5,"not_evaluated":2})
        self.assertEqual(r["error_comparison_counts"],
                         {"matched":10,"mismatch":2,"unknown":5,"not_evaluated":2})
        self.assertEqual(r["capture_counts"],
                         {"recorded":15,"blocked":1,"not_run":1,"missing":1,"mismatched_plan":1})
        self.assertEqual(r["declared_verdict"],"issues_declared")
        self.assertEqual(r["evaluation"],"partial")

    def test_primary_absent_null_empty_and_exact_boolean_types(self):
        controls=[
            ({"enabled":None},422,[error("quantity","missing_required")]),
            ({"enabled":None,"quantity":None},422,[error("quantity","null_not_allowed")]),
            ({"quantity":1},422,[error("enabled","missing_required")]),
            ({"quantity":1,"enabled":None},201,[]),
            ({"quantity":True,"enabled":0},422,[error("quantity","wrong_type"),error("enabled","wrong_type")]),
            ({"quantity":1,"enabled":False,"label":""},422,[error("label","too_short")]),
            ({"quantity":1,"enabled":False,"label":None},422,[error("label","null_not_allowed")]),
            ({"quantity":1,"enabled":False,"note":""},201,[]),
        ]
        for record,status,errors in controls:
            with self.subTest(record=record):
                r=self.evaluate(single(record,status,errors));self.assertEqual(r["reference_counts"]["matched"],1)
                self.assertEqual(r["declared_verdict"],"no_issues_declared")

    def test_inclusive_integer_and_string_bounds_precedence(self):
        for quantity,code in ((0,"below_min"),(1,None),(5,None),(6,"above_max")):
            expected=[] if code is None else [error("quantity",code)]
            r=self.evaluate(single({"quantity":quantity,"enabled":False},201 if not expected else 422,expected))
            self.assertEqual(r["reference_counts"]["matched"],1)
        for label,code in (("", "too_short"),("ABCD","too_long"),("B","not_allowed"),
                           ("A",None),(" A", "not_allowed")):
            expected=[] if code is None else [error("label",code)]
            x=single({"quantity":2,"enabled":True,"label":label},201 if not expected else 422,expected)
            self.assertEqual(self.evaluate(x)["reference_counts"]["matched"],1)

    def test_unicode_scalars_no_normalization(self):
        for label,code in (("é",None),("😀",None),("e\u0301","not_allowed"),("😀😀😀😀","too_long")):
            expected=[] if code is None else [error("label",code)]
            x=single({"quantity":2,"enabled":None,"label":label},201 if not expected else 422,expected)
            self.assertEqual(self.evaluate(x)["reference_counts"]["matched"],1)
        x=single({"quantity":2,"enabled":None,"note":"a\u0301😀"},201,[])
        self.assertEqual(self.evaluate(x)["reference_counts"]["matched"],1)
        x["plan"]["cases"][0]["input"]["note"]="a\u0301😀b"
        x["plan"]["cases"][0]["expected"]={"status":422,"errors":[error("note","too_long")]}
        x["observations"][0].update(status=422,errors={"coverage":"complete","items":[error("note","too_long")]})
        self.assertEqual(self.evaluate(seal(x))["reference_counts"]["matched"],1)

    def test_unknown_field_policy_explicit(self):
        x=single({"quantity":2,"enabled":True,"extra":False},422,[error("extra","unknown_field")])
        self.assertEqual(self.evaluate(x)["reference_counts"]["matched"],1)
        x["plan"]["unknown_fields"]="ignore"
        x["plan"]["cases"][0]["expected"]={"status":201,"errors":[]}
        x["observations"][0].update(status=201,errors={"coverage":"complete","items":[]})
        self.assertEqual(self.evaluate(seal(x))["declared_verdict"],"no_issues_declared")

    def test_status_policy_exact_not_success_class(self):
        x=single({"quantity":2,"enabled":True},201,[],observed_status=200)
        r=self.evaluate(x);self.assertEqual(r["rows"][0]["status_comparison"],"mismatch")
        self.assertEqual(r["evaluation"],"complete")
        for status in (100,199,301,400,500,599):
            x["observations"][0]["status"]=status
            self.assertEqual(self.evaluate(x)["rows"][0]["status_comparison"],"mismatch")
        x["plan"]["accepted_status"]=204
        x["plan"]["cases"][0]["expected"]["status"]=204
        x["observations"][0].update(status=204,errors={"coverage":"unknown","items":[]})
        r=self.evaluate(seal(x));self.assertEqual(r["rows"][0]["status_comparison"],"matched")
        self.assertEqual(r["rows"][0]["error_comparison"],"unknown")
        self.assertEqual(r["evaluation"],"partial")

    def test_expected_plan_mismatch_both_classes_not_dependent_response(self):
        for record,status,errs in (
            ({"quantity":2,"enabled":True},422,[error("quantity","below_min")]),
            ({"quantity":0,"enabled":True},201,[]),
            ({"quantity":0,"enabled":True},422,[error("quantity","wrong_type")]),
        ):
            x=single(record,status,errs,observed_status=500)
            r=self.evaluate(x);row=r["rows"][0]
            self.assertEqual(row["reference"],"mismatch")
            self.assertEqual(row["status_comparison"],"not_evaluated")
            self.assertEqual(row["error_comparison"],"not_evaluated")
            self.assertEqual(r["declared_verdict"],"issues_declared")
            self.assertEqual(r["evaluation"],"partial")

    def test_status_mismatch_survives_unknown_errors(self):
        x=single({"quantity":2,"enabled":True},201,[],observed_status=500,coverage="unknown")
        r=self.evaluate(x);row=r["rows"][0]
        self.assertEqual((row["status_comparison"],row["error_comparison"]),("mismatch","unknown"))
        self.assertEqual(r["declared_verdict"],"issues_declared")
        self.assertEqual(r["evaluation"],"partial")

    def test_partial_errors_missing_is_unknown_even_equal_subset(self):
        expected=[error("quantity","below_min"),error("label","not_allowed")]
        record={"quantity":0,"enabled":True,"label":"B"}
        for returned in ([],expected[:1],expected):
            r=self.evaluate(single(record,422,expected,coverage="partial",observed_errors=returned))
            row=r["rows"][0]
            self.assertEqual(row["error_comparison"],"unknown")
            self.assertIsNone(row["missing_error_count"])
            self.assertEqual(row["unobserved_expected_error_count"],len(expected)-len(returned))
            self.assertEqual(r["evaluation"],"partial")

    def test_partial_known_unexpected_and_multiple_distinct_same_alias(self):
        expected=[error("quantity","below_min")]
        for returned in ([error("quantity","wrong_type")],
                         expected+[error("quantity","wrong_type")],
                         [error("other","unknown_field")]):
            x=single({"quantity":0,"enabled":False},422,expected,coverage="partial",
                     observed_errors=returned)
            r=self.evaluate(x);row=r["rows"][0]
            self.assertEqual(row["error_comparison"],"mismatch")
            self.assertEqual(row["unexpected_error_count"],1)
            self.assertIsNone(row["missing_error_count"])
            self.assertEqual(r["declared_verdict"],"issues_declared")
            self.assertEqual(r["evaluation"],"partial")

    def test_complete_error_set_exact_and_unordered(self):
        expected=[error("quantity","below_min"),error("enabled","wrong_type")]
        x=single({"quantity":0,"enabled":1},422,expected,observed_errors=list(reversed(expected)))
        self.assertEqual(self.evaluate(x)["rows"][0]["error_comparison"],"matched")
        x["observations"][0]["errors"]["items"]=[]
        row=self.evaluate(x)["rows"][0]
        self.assertEqual((row["error_comparison"],row["missing_error_count"]),("mismatch",2))
        self.assertEqual(row["unexpected_error_count"],0)

    def test_absent_null_blocked_notrun_and_mismatched_context_distinct(self):
        base=single({"quantity":2,"enabled":True},201,[])
        absent=deepcopy(base);absent["observations"]=[]
        blocked=single({"quantity":2,"enabled":True},201,[],capture="blocked")
        skipped=single({"quantity":2,"enabled":True},201,[],capture="not_run")
        mismatched=deepcopy(base);mismatched["observations"][0]["plan_sha256"]="f"*64
        mismatched["observations"][0]["status"]=500
        null=deepcopy(base);null["observations"][0]["status"]=None
        for x,capture,error_verdict in ((absent,"missing","unknown"),(blocked,"blocked","unknown"),
                                       (skipped,"not_run","unknown"),(mismatched,"mismatched_plan","unknown"),
                                       (null,"recorded","matched")):
            r=self.evaluate(x);row=r["rows"][0]
            self.assertEqual(row["capture"],capture)
            self.assertEqual(row["status_comparison"],"unknown")
            self.assertEqual(row["error_comparison"],error_verdict)
            self.assertEqual(r["declared_verdict"],"indeterminate")

    def test_mismatched_plan_digest_same_case_counts(self):
        base=single({"quantity":2,"enabled":True},201,[])
        for alter in (
            lambda p:p["cases"][0]["input"].update(quantity=3),
            lambda p:p["fields"][0]["rule"].update(maximum=6),
            lambda p:p.update(unknown_fields="ignore"),
        ):
            x=deepcopy(base);alter(x["plan"]);self.reject(x,"plan_digest_mismatch")
        x=deepcopy(base);x["plan"]["cases"][0]["input"]["quantity"]=3
        seal(x,bind_observations=False)
        self.assertEqual(self.evaluate(x)["rows"][0]["capture"],"mismatched_plan")

    def test_expected_status_and_error_coherence(self):
        base=single({"quantity":2,"enabled":True},201,[])
        for status,errors,reason in (
            (200,[],"unsupported_expected_status"),
            (True,[],"unsupported_expected_status"),
            (422,[],"incoherent_expected_status_errors"),
            (201,[error("quantity","below_min")],"incoherent_expected_status_errors"),
            (422,[error("quantity","below_min"),error("quantity","wrong_type")],"multiple_expected_primary_errors"),
            (422,[error("quantity","below_min"),error("quantity","below_min")],"duplicate_error_pair"),
        ):
            x=deepcopy(base);x["plan"]["cases"][0]["expected"]={"status":status,"errors":errors}
            self.reject(seal(x),reason)

    def test_observed_shape_unknown_fields_codes_and_duplicates(self):
        for mutate,reason in (
            (lambda o:o.update(status=True),"unsupported_observed_status"),
            (lambda o:o.update(status=600),"unsupported_observed_status"),
            (lambda o:o["errors"].update(items=[error("quantity","unknown_code")]),"unsupported_error_code"),
            (lambda o:o["errors"].update(items=[error("quantity","wrong_type")]*2),"duplicate_error_pair"),
            (lambda o:o["errors"].update(coverage="unknown",items=[error("quantity","wrong_type")]),
             "unknown_error_coverage_has_items"),
            (lambda o:o.update(capture="not_run"),"uncaptured_observation_has_response"),
            (lambda o:o.update(raw_message="PRIVATE-MESSAGE"),"invalid_observation_fields"),
        ):
            x=single({"quantity":2,"enabled":True},201,[]);mutate(x["observations"][0]);self.reject(x,reason)

    def test_rule_domain_contradictions_and_unknown_shape(self):
        for rule,reason in (
            ({"type":"integer","minimum":5,"maximum":1},"contradictory_integer_bounds"),
            ({"type":"integer","minimum":True,"maximum":1},"invalid_integer_bound"),
            ({"type":"string","min_length":3,"max_length":1,"allowed_values":None},"contradictory_length_bounds"),
            ({"type":"string","min_length":2,"max_length":3,"allowed_values":["x"]},"enum_outside_length_bounds"),
            ({"type":"string","min_length":0,"max_length":3,"allowed_values":[]},"enum_count_limit"),
            ({"type":"string","min_length":0,"max_length":3,"allowed_values":["x","x"]},"duplicate_enum_value"),
            ({"type":"regex","pattern":"fictional"},"unsupported_field_type"),
        ):
            x=single({"quantity":2,"enabled":True},201,[])
            x["plan"]["fields"][0]["rule"]=rule
            self.reject(seal(x),reason)

    def test_unsupported_non_scalar_and_surrogate_not_server_failure(self):
        for value,reason in (
            ([],"unsupported_record_value"),({},"unsupported_record_value"),
            (10**16,"integer_out_of_domain"),("a"*257,"unsupported_string_domain"),
            ("\ud800","unsupported_string_domain"),("\udfff","unsupported_string_domain"),
        ):
            x=single({"quantity":2,"enabled":True},201,[])
            x["plan"]["cases"][0]["input"]["note"]=value
            self.reject(seal(x),reason)

    def test_duplicate_field_case_observation_ordinal_and_flags(self):
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["fields"].append(deepcopy(x["plan"]["fields"][0]))
        self.reject(seal(x),"duplicate_field_id")
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["cases"][0]["ordinal"]=True
        self.reject(seal(x),"invalid_case_ordinal")
        x=single({"quantity":2,"enabled":True},201,[])
        x["observations"].append(deepcopy(x["observations"][0]))
        self.reject(x,"duplicate_observation_ordinal")
        x=single({"quantity":2,"enabled":True},201,[])
        x["observations"][0]["ordinal"]=2
        self.reject(x,"observation_ordinal_out_of_domain")

    def test_only_synthetic_and_exact_fields(self):
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["source"]="recorded"
        self.reject(seal(x),"unsupported_source")
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["fields"][0]["nullable"]=0
        self.reject(seal(x),"invalid_field_flags")
        x=single({"quantity":2,"enabled":True},201,[])
        x["gate"]="pass"
        self.reject(x,"invalid_manifest_fields")

    def test_strict_json_no_duplicate_float_or_raw_parser_output(self):
        for raw,reason in (
            (b'{"schema_version":1,"schema_version":1}',"duplicate_json_member"),
            (b'{"schema_version":1,"schema_\\u0076ersion":1}',"duplicate_json_member"),
            (b'{"schema_version":1.0}',"noninteger_numeric_literal"),
            (b'{"schema_version":NaN}',"noninteger_numeric_literal"),
            (b'{"schema_version":'+b'9'*100000+b'}',"integer_literal_limit"),
            (b'['*17+b']'*17,"input_structure_limit"),
            (b'['+b'0,'*100001+b'0]',"input_structure_limit"),
            (b' '*(app.MAX_BYTES+1),"input_byte_limit"),
            (b'{"PRIVATE-UNFINISHED',"malformed_json"),
            (b'\xff',"malformed_json"),
        ):
            result=app.evaluate(raw)
            self.assertEqual(result["reason_code"],reason)
            self.assertEqual(result["gate"],"indeterminate")
            self.assertNotIn("PRIVATE-UNFINISHED",json.dumps(result))

    def test_declared_limits_and_maximum_output(self):
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["cases"]=[]
        self.reject(seal(x),"case_count_limit")
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["fields"]=[dict(deepcopy(x["plan"]["fields"][0]),id=f"field-{i}") for i in range(65)]
        self.reject(seal(x),"field_count_limit")
        x=single({"quantity":2,"enabled":True},201,[])
        x["plan"]["cases"][0]["input"]={f"field-{i}":None for i in range(128)}
        self.reject(seal(x),"potential_error_count_limit")
        x=single({"quantity":2,"enabled":True},201,[])
        case=x["plan"]["cases"][0]; ob=x["observations"][0]
        x["plan"]["cases"]=[dict(deepcopy(case),ordinal=i) for i in range(1,257)]
        x["observations"]=[dict(deepcopy(ob),ordinal=i) for i in range(1,257)]
        r=self.evaluate(seal(x))
        self.assertEqual(r["case_count"],256)
        self.assertEqual(r["reference_counts"]["matched"],256)
        self.assertLess(len(enc(r)),app.MAX_OUTPUT_BYTES)

    def test_privacy_no_field_value_hash_or_raw_error_message(self):
        x=single({"quantity":2,"enabled":True,"private-field":"PRIVATE-VALUE"},422,
                 [error("private-field","unknown_field")])
        report=self.evaluate(x);serialized=json.dumps(report)
        for marker in ("quantity","enabled","private-field","PRIVATE-VALUE",x["plan_sha256"]):
            self.assertNotIn(marker,serialized)
        x["observations"][0]["errors"]["items"][0]["code"]="PRIVATE-MESSAGE"
        self.assertNotIn("PRIVATE-MESSAGE",json.dumps(self.evaluate(x)))

    def test_cli_only_fixed_output_and_exit_semantics(self):
        args=[sys.executable,"-B",str(ROOT/"validation_check.py")]
        run=subprocess.run(args,input=(ROOT/"fixtures/hand-declared.json").read_bytes(),
                           capture_output=True,timeout=5)
        self.assertEqual(run.returncode,0)
        self.assertEqual(json.loads(run.stdout)["declared_verdict"],"issues_declared")
        run=subprocess.run(args,input=b'{"PRIVATE-UNFINISHED',capture_output=True,timeout=5)
        self.assertEqual(run.returncode,1)
        self.assertNotIn(b"PRIVATE-UNFINISHED",run.stdout+run.stderr)
        run=subprocess.run(args+["PRIVATE-ARG"],capture_output=True,timeout=5)
        self.assertEqual(run.returncode,2)
        self.assertNotIn(b"PRIVATE-ARG",run.stdout+run.stderr)


if __name__=="__main__":
    unittest.main()
