"""Synthetic scenario and declaration controls only; no fault injection."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import resilience_check as app
import fixture_builder as f


def enc(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def seal(x,bind=True):
    x["plan_sha256"]=hashlib.sha256(enc({"schema_version":1,"plan":x["plan"]})).hexdigest()
    if bind:
        for row in x["observations"]:row["plan_sha256"]=x["plan_sha256"]
    return x


def single(i=1):
    x=f.manifest()
    original=x["plan_sha256"]
    case=dict(deepcopy(x["plan"]["cases"][i-1]),ordinal=1)
    observations=[dict(deepcopy(row),ordinal=1) for row in x["observations"] if row["ordinal"]==i]
    out={"schema_version":1,"plan":{"source":"synthetic","cases":[case]},
         "plan_sha256":original,"observations":observations}
    seal(out,False)
    for row in observations:
        if row["plan_sha256"]==original:row["plan_sha256"]=out["plan_sha256"]
    return out


class ResilienceTests(unittest.TestCase):
    def evaluate(self,x):
        report=app.evaluate(enc(x))
        self.assertEqual(report["verification"],"offline_unverified_input")
        self.assertEqual(report["gate"],"indeterminate")
        return report

    def reject(self,x,reason):
        r=self.evaluate(x)
        self.assertEqual(r["evaluation"],"invalid_input")
        self.assertEqual(r["reason_code"],reason)
        self.assertNotIn("cases",r)

    def row(self,x):
        r=self.evaluate(x);self.assertEqual(r["case_count"],1)
        return r["cases"][0]

    def test_hand_declared_fixture_and_exact_outcomes(self):
        x=json.loads((ROOT/"fixtures/hand-declared.json").read_bytes())
        self.assertEqual(x,f.manifest())
        report=self.evaluate(x)
        self.assertEqual(report["case_count"],20)
        self.assertEqual(report["observation_count"],19)
        self.assertEqual(report["scenario_comparison_counts"],{"matched":12,"mismatch":1,"unknown":7})
        self.assertEqual(report["fallback_comparison_counts"],
                         {"matched":10,"mismatch":1,"unknown":1,"not_evaluated":8})
        self.assertEqual(report["outcome_comparison_counts"],
                         {"matched":9,"mismatch":2,"unknown":1,"not_evaluated":8})
        self.assertEqual(report["status_comparison_counts"],
                         {"matched":9,"mismatch":1,"unknown":1,"not_evaluated":8,"not_applicable":1})
        self.assertEqual((report["setup_discrepancy_case_count"],report["behavior_discrepancy_case_count"],
                          report["indeterminate_case_count"],report["no_declared_discrepancy_case_count"]),(1,4,7,8))
        self.assertEqual(report["evaluation"],"partial")

    def test_exact_upstream_boundary_classifications(self):
        expected={199:None,200:"successful_response",299:"successful_response",300:None,399:None,
                  400:"upstream_client_error",428:"upstream_client_error",429:"rate_limited",
                  430:"upstream_client_error",499:"upstream_client_error",
                  500:"upstream_server_error",599:"upstream_server_error"}
        for status,scenario in expected.items():
            with self.subTest(status=status):
                x=single(7);ob=x["observations"][0]
                ob["upstream"]=f.upstream("response",status,"valid")
                if scenario:
                    x["plan"]["cases"][0]["scenario"]=scenario
                r=self.row(seal(x))
                self.assertEqual(r["observed_scenario"],scenario)
                self.assertEqual(r["scenario_comparison"],"matched" if scenario else "unknown")
                self.assertEqual(r["fallback_comparison"],"matched" if scenario else "not_evaluated")

    def test_2xx_never_assumes_payload_valid_even_204(self):
        for status in (200,204,299):
            for payload,scenario in (("valid","successful_response"),
                                      ("invalid","invalid_success_payload"),
                                      ("unknown",None),(None,None)):
                x=single(7)
                x["observations"][0]["upstream"]=f.upstream("response",status,payload)
                if scenario:x["plan"]["cases"][0]["scenario"]=scenario
                self.assertEqual(self.row(seal(x))["observed_scenario"],scenario)

    def test_upstream_unavailable_vs_recorded_timeout_vs_collection_timeout(self):
        self.assertEqual(self.row(single(1))["observed_scenario"],"unavailable")
        self.assertEqual(self.row(single(2))["observed_scenario"],"timeout")
        row=self.row(single(10))
        self.assertEqual(row["upstream_capture"],"collection_timeout")
        self.assertIsNone(row["observed_scenario"])
        self.assertEqual(row["scenario_comparison"],"unknown")
        self.assertEqual(row["fallback_comparison"],"not_evaluated")

    def test_wrong_setup_prevents_dependent_discrepancy_attribution(self):
        row=self.row(single(8))
        self.assertEqual(row["scenario_comparison"],"mismatch")
        self.assertEqual(row["observed_scenario"],"timeout")
        self.assertEqual(row["declared_verdict"],"setup_discrepancy")
        self.assertEqual(row["fallback_comparison"],"not_evaluated")
        self.assertEqual(row["outcome_comparison"],"not_evaluated")
        self.assertEqual(row["status_comparison"],"not_evaluated")
        self.assertIsNone(row["observed_fallback"])
        self.assertIsNone(row["observed_outcome"])
        self.assertEqual(row["evaluation"],"partial")

    def test_unknown_setup_never_compares_supplied_behavior(self):
        for index in (9,10,17,18,19):
            row=self.row(single(index))
            self.assertEqual(row["scenario_comparison"],"unknown")
            self.assertEqual(row["fallback_comparison"],"not_evaluated")
            self.assertEqual(row["outcome_comparison"],"not_evaluated")
            self.assertEqual(row["status_comparison"],"not_evaluated")
        self.assertIsNone(self.row(single(19))["observed_scenario"])

    def test_known_fallback_mismatch_survives_unknown_final(self):
        row=self.row(single(11))
        self.assertEqual(row["scenario_comparison"],"matched")
        self.assertEqual(row["fallback_comparison"],"mismatch")
        self.assertEqual(row["outcome_comparison"],"unknown")
        self.assertEqual(row["status_comparison"],"unknown")
        self.assertEqual(row["declared_verdict"],"behavior_discrepancy")
        self.assertEqual(row["evaluation"],"partial")

    def test_literal_status_does_not_imply_outcome(self):
        row=self.row(single(12))
        self.assertEqual(row["status_comparison"],"matched")
        self.assertEqual(row["outcome_comparison"],"mismatch")
        self.assertEqual(row["fallback_comparison"],"matched")
        self.assertEqual(row["declared_verdict"],"behavior_discrepancy")
        row=self.row(single(13))
        self.assertEqual(row["status_comparison"],"mismatch")
        self.assertEqual(row["outcome_comparison"],"matched")
        self.assertEqual(row["evaluation"],"complete")
        row=self.row(single(20))
        self.assertEqual(row["fallback_comparison"],"unknown")
        self.assertEqual(row["outcome_comparison"],"mismatch")
        self.assertEqual(row["evaluation"],"partial")

    def test_optional_status_null_not_applicable_even_when_supplied(self):
        x=single(14)
        self.assertEqual(self.row(x)["status_comparison"],"not_applicable")
        x["observations"][0]["result"]["status"]=599
        row=self.row(x)
        self.assertFalse(row["status_configured"])
        self.assertEqual(row["status_comparison"],"not_applicable")
        self.assertEqual(row["declared_verdict"],"no_declared_discrepancy")
        x["observations"][0]["upstream"]=f.upstream("timeout")
        self.assertEqual(self.row(x)["status_comparison"],"not_applicable")

    def test_configured_status_null_unknown_and_literal_1xx_mismatch(self):
        x=single(1)
        x["observations"][0]["result"]["status"]=None
        row=self.row(x)
        self.assertEqual(row["status_comparison"],"unknown")
        self.assertEqual(row["outcome_comparison"],"matched")
        for status in (100,199,300,400,500,599):
            x["observations"][0]["result"]["status"]=status
            self.assertEqual(self.row(x)["status_comparison"],"mismatch")

    def test_fallback_policy_is_explicit_not_inferred_from_upstream(self):
        x=single(2)
        x["plan"]["cases"][0].update(expected_fallback="none",expected_outcome="normal_success")
        x["observations"][0]["fallback"]=f.fallback("none")
        x["observations"][0]["result"]=f.result("normal_success",200)
        row=self.row(seal(x))
        self.assertEqual(row["observed_scenario"],"timeout")
        self.assertEqual(row["declared_verdict"],"no_declared_discrepancy")

    def test_wrong_alias_hash_or_absent_observation_suppresses_attribution(self):
        for i,correlation in ((15,"mismatched_correlation"),(16,"missing")):
            row=self.row(single(i))
            self.assertEqual(row["correlation"],correlation)
            self.assertIsNone(row["observed_scenario"])
            self.assertIsNone(row["upstream_capture"])
            self.assertIsNone(row["observed_fallback"])
            self.assertEqual(row["fallback_comparison"],"not_evaluated")
        x=single(1)
        x["observations"][0]["plan_sha256"]="f"*64
        self.assertEqual(self.row(x)["correlation"],"mismatched_correlation")

    def test_plan_binding_covers_order_alias_and_all_policy_fields(self):
        for alter in (
            lambda p:p["cases"][0].update(dependency_id="different"),
            lambda p:p["cases"][0].update(scenario="timeout"),
            lambda p:p["cases"][0].update(expected_fallback="none"),
            lambda p:p["cases"][0].update(expected_outcome="degraded_success"),
            lambda p:p["cases"][0].update(expected_status=None),
        ):
            x=single(1);alter(x["plan"]);self.reject(x,"plan_digest_mismatch")
        x=single(1);x["plan"]["cases"][0]["expected_status"]=502;seal(x,False)
        self.assertEqual(self.row(x)["correlation"],"mismatched_correlation")
        x=f.manifest();x["plan"]["cases"].reverse()
        self.reject(seal(x),"invalid_case_ordinal")

    def test_capture_state_contradictions_rejected_before_correlation(self):
        for mutate,reason in (
            (lambda o:o["upstream"].update(capture="collection_timeout"),"uncaptured_upstream_has_values"),
            (lambda o:o["upstream"].update(status=503),"nonresponse_upstream_has_values"),
            (lambda o:o["upstream"].update(payload_validity="valid"),"nonresponse_upstream_has_values"),
            (lambda o:o["upstream"].update(event=None,status=503),"unknown_upstream_event_has_values"),
            (lambda o:o["fallback"].update(capture="cancelled"),"uncaptured_fallback_has_values"),
            (lambda o:o["result"].update(capture="not_run"),"uncaptured_result_has_values"),
        ):
            x=single(1);x["observations"][0]["plan_sha256"]="f"*64
            mutate(x["observations"][0]);self.reject(x,reason)

    def test_recorded_null_markers_and_separate_capture_unknowns(self):
        x=single(1);x["observations"][0]["upstream"]=f.upstream()
        self.assertIn("upstream_event_unknown",self.row(x)["reason_codes"])
        for state in ("blocked","not_run","collection_timeout","cancelled"):
            x=single(1);x["observations"][0]["fallback"]=f.fallback(capture=state)
            r=self.row(x)
            self.assertEqual(r["fallback_comparison"],"unknown")
            self.assertEqual(r["outcome_comparison"],"matched")
            self.assertEqual(r["status_comparison"],"matched")
            self.assertEqual(r["evaluation"],"partial")
        x=single(1);x["observations"][0]["result"]=f.result(None,503)
        r=self.row(x)
        self.assertEqual(r["outcome_comparison"],"unknown")
        self.assertEqual(r["status_comparison"],"matched")

    def test_status_types_ranges_and_enum_fields(self):
        for value in (True,99,600,1.5):
            x=single(7);x["observations"][0]["upstream"]["status"]=value
            self.reject(x,"noninteger_numeric_literal" if type(value) is float else "unsupported_upstream_status")
            x=single(7);x["observations"][0]["result"]["status"]=value
            self.reject(x,"noninteger_numeric_literal" if type(value) is float else "unsupported_result_status")
        for field,value,reason in (
            ("scenario","redirect","unsupported_expected_scenario"),
            ("expected_fallback","guess","unsupported_expected_fallback"),
            ("expected_outcome","maybe","unsupported_expected_outcome"),
            ("expected_status",True,"unsupported_expected_status"),
            ("expected_status",199,"unsupported_expected_status"),
        ):
            x=single(1);x["plan"]["cases"][0][field]=value
            self.reject(seal(x),reason)

    def test_duplicate_observation_ordinals_strict_shapes(self):
        x=single(1);x["observations"].append(deepcopy(x["observations"][0]))
        self.reject(x,"duplicate_observation_ordinal")
        x=single(1);x["observations"][0]["ordinal"]=True
        self.reject(x,"observation_ordinal_out_of_domain")
        x=single(1);x["observations"][0]["ordinal"]=2
        self.reject(x,"observation_ordinal_out_of_domain")
        x=single(1);x["observations"][0]["upstream"]["body"]="PRIVATE-CANARY"
        self.reject(x,"invalid_upstream_fields")
        x=single(1);x["plan"]["source"]="recorded"
        self.reject(seal(x),"unsupported_source")

    def test_malformed_json_bounds_and_no_diagnostics(self):
        for raw,reason in (
            (b'{"schema_version":1,"schema_version":1}',"duplicate_json_member"),
            (b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member"),
            (b'{"schema_version":1.0}',"noninteger_numeric_literal"),
            (b'{"schema_version":NaN}',"noninteger_numeric_literal"),
            (b'{"schema_version":'+b'9'*100000+b'}',"integer_literal_limit"),
            (b'['*17+b']'*17,"input_structure_limit"),
            (b'['+b'0,'*100001+b'0]',"input_structure_limit"),
            (b' '*(app.MAX_BYTES+1),"input_byte_limit"),
            (b'{"PRIVATE-UNFINISHED',"malformed_json"),
            (b'\xff',"malformed_json"),
        ):
            r=app.evaluate(raw);self.assertEqual(r["reason_code"],reason)
            self.assertEqual(r["gate"],"indeterminate")
            self.assertNotIn("PRIVATE-UNFINISHED",json.dumps(r))

    def test_maximum_cases_and_counts(self):
        x=single(1);c=x["plan"]["cases"][0];o=x["observations"][0]
        x["plan"]["cases"]=[dict(deepcopy(c),ordinal=i) for i in range(1,257)]
        x["observations"]=[dict(deepcopy(o),ordinal=i) for i in range(1,257)]
        r=self.evaluate(seal(x))
        self.assertEqual(r["case_count"],256)
        self.assertEqual(r["no_declared_discrepancy_case_count"],256)
        self.assertLess(len(enc(r)),app.MAX_OUTPUT)
        x["plan"]["cases"].append(dict(deepcopy(c),ordinal=257))
        self.reject(seal(x),"case_count_limit")

    def test_privacy_no_raw_codes_alias_or_hash(self):
        x=single(1)
        x["plan"]["cases"][0]["dependency_id"]="PRIVATE-DEPENDENCY"
        x["observations"][0]["dependency_id"]="PRIVATE-DEPENDENCY"
        x["plan"]["cases"][0]["expected_status"]=437
        x["observations"][0]["result"]["status"]=523
        report=self.evaluate(seal(x))
        blob=json.dumps(report)
        for marker in ("PRIVATE-DEPENDENCY",x["plan_sha256"],'"status": 437','"status": 523'):
            self.assertNotIn(marker,blob)
        row=report["cases"][0]
        self.assertNotIn("expected_status",row)
        self.assertNotIn("observed_status",row)
        self.assertEqual(row["status_comparison"],"mismatch")

    def test_read_error_fixed_and_actual_cli(self):
        class Input:
            @property
            def buffer(self):return self
            def read(self,_size):raise OSError("PRIVATE-LOCAL-ERROR")
        class Output:buffer=io.BytesIO()
        out=Output()
        with patch.object(app.sys,"stdin",Input()),patch.object(app.sys,"stdout",out):
            code=app.main([])
        self.assertEqual(code,1)
        self.assertEqual(json.loads(out.buffer.getvalue())["reason_code"],"input_read_error")
        self.assertNotIn(b"PRIVATE-LOCAL-ERROR",out.buffer.getvalue())
        args=[sys.executable,"-B",str(ROOT/"resilience_check.py")]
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
