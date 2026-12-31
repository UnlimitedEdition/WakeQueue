"""Independent fictional replay/attribution controls only."""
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
import idempotency_check as app
import fixture_builder as fixtures

P=fixtures.PRIMARY;D=fixtures.DIFFERENT;R=fixtures.RESULT;S=fixtures.OTHER_RESULT


def enc(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def seal(x,bind=True):
    x["plan_sha256"]=hashlib.sha256(enc({"schema_version":1,"plan":x["plan"]})).hexdigest()
    if bind:
        for row in x["responses"]+x["effect_captures"]:row["plan_sha256"]=x["plan_sha256"]
    return x


def fixture_case(i=1):
    x=fixtures.manifest()
    case=deepcopy(x["plan"]["cases"][i-1]);case["ordinal"]=1
    responses=[dict(deepcopy(row),case=1) for row in x["responses"] if row["case"]==i]
    captures=[dict(deepcopy(row),case=1) for row in x["effect_captures"] if row["case"]==i]
    old=x["plan_sha256"]
    out={"schema_version":1,"plan":{"source":"synthetic","cases":[case]},"plan_sha256":old,
         "responses":responses,"effect_captures":captures}
    seal(out,False)
    for row in out["responses"]+out["effect_captures"]:
        if row["plan_sha256"]==old:row["plan_sha256"]=out["plan_sha256"]
    return out


def effect(eid,at,payload=P):
    return {"effect_id":eid,"origin_attempt":at,"payload_sha256":payload}


class ReplayTests(unittest.TestCase):
    def evaluate(self,value):
        report=app.evaluate(enc(value));self.assertEqual(report["gate"],"indeterminate")
        self.assertEqual(report["verification"],"offline_unverified_input")
        return report

    def reject(self,value,reason):
        report=self.evaluate(value)
        self.assertEqual(report["evaluation"],"invalid_input")
        self.assertEqual(report["reason_code"],reason)
        self.assertNotIn("cases",report)

    def row(self,x):
        report=self.evaluate(x)
        self.assertEqual(report["case_count"],1)
        return report["cases"][0]

    def test_manual_fixture_expected_counts(self):
        x=json.loads((ROOT/"fixtures/hand-declared.json").read_bytes())
        self.assertEqual(x,fixtures.manifest())
        r=self.evaluate(x)
        self.assertEqual(r["case_count"],13)
        self.assertEqual(r["expected_attempt_count"],27)
        self.assertEqual(r["response_declaration_count"],26)
        self.assertEqual(r["response_counts"],{"matched":22,"mismatch":0,"unknown":5})
        self.assertEqual(r["effect_counts"],{"matched":6,"mismatch":4,"unknown":3})
        self.assertEqual(r["expected_result_counts"],{"matched":8,"mismatch":1,"unknown":2,"not_applicable":2})
        self.assertEqual(r["replay_stability_counts"],{"matched":6,"mismatch":1,"unknown":5,"not_applicable":1})
        self.assertEqual(r["case_verdict_counts"],{"issues_declared":5,"indeterminate":6,"no_issues_declared":2})
        self.assertEqual(r["declared_verdict"],"issues_declared")

    def test_repeated_identical_records_not_distinct_effects(self):
        row=self.row(fixture_case())
        effects=row["effects"]
        self.assertEqual(effects["declared_effect_record_count"],2)
        self.assertEqual(effects["repeated_identical_record_count"],1)
        self.assertEqual(effects["known_primary_effect_count"],1)
        self.assertEqual(effects["comparison"],"matched")
        self.assertEqual(row["results"]["replay_stability_comparison"],"matched")
        self.assertEqual(row["declared_verdict"],"no_issues_declared")

    def test_known_distinct_effects_even_partial(self):
        row=self.row(fixture_case(2))
        self.assertEqual(row["effects"]["known_primary_effect_count"],2)
        self.assertEqual(row["effects"]["comparison"],"mismatch")
        self.assertIn("multiple_declared_primary_effect_ids",row["effects"]["reason_codes"])
        self.assertEqual(row["evaluation"],"partial")

    def test_conflict_effect_known_despite_missing_response(self):
        x=fixture_case(3)
        x["responses"].pop()
        row=self.row(x)
        self.assertEqual(row["attempts"][1]["response_comparison"],"unknown")
        self.assertEqual(row["effects"]["known_conflict_effect_count"],1)
        self.assertEqual(row["effects"]["comparison"],"mismatch")
        self.assertEqual(row["declared_verdict"],"issues_declared")

    def test_conflicting_effect_id_excludes_all_ambiguous_claims(self):
        row=self.row(fixture_case(4))
        effects=row["effects"]
        self.assertEqual(effects["ambiguous_effect_id_count"],1)
        self.assertEqual(effects["known_primary_effect_count"],0)
        self.assertFalse(effects["capture_complete"])
        self.assertEqual(effects["comparison"],"unknown")
        row=self.row(fixture_case(11))
        effects=row["effects"]
        self.assertEqual(effects["ambiguous_effect_id_count"],1)
        self.assertEqual(effects["uncorrelated_effect_id_count"],2)
        self.assertEqual(effects["known_primary_effect_count"],2)
        self.assertEqual(effects["known_conflict_effect_count"],0)
        self.assertEqual(effects["comparison"],"mismatch")

    def test_timeout_cancel_block_notrun_do_not_imply_failure_or_no_effect(self):
        for capture in ("timeout","cancelled","blocked","not_run"):
            x=fixture_case(5);x["responses"][0]["capture"]=capture
            row=self.row(x)
            self.assertEqual(row["attempts"][0]["response_comparison"],"unknown")
            self.assertIsNone(row["attempts"][0]["declared_disposition"])
            self.assertEqual(row["effects"]["known_primary_effect_count"],1)
            self.assertEqual(row["effects"]["comparison"],"matched")
            self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")

    def test_deficit_only_with_complete_noncontradictory_capture(self):
        complete=self.row(fixture_case(6))
        partial=self.row(fixture_case(7))
        self.assertEqual(complete["effects"]["comparison"],"mismatch")
        self.assertEqual(partial["effects"]["comparison"],"unknown")
        x=fixture_case(6)
        x["effect_captures"][0]["effects"]=[effect("mismatched",3)]
        r=self.row(x)
        self.assertEqual(r["effects"]["comparison"],"unknown")
        self.assertEqual(r["effects"]["uncorrelated_effect_id_count"],1)
        self.assertNotIn("primary_effect_count_below_expected",r["effects"]["reason_codes"])

    def test_stable_result_disagreement_with_missing_hash_is_retained_partial(self):
        row=self.row(fixture_case(8))
        result=row["results"]
        self.assertEqual(result["distinct_primary_result_count"],2)
        self.assertEqual(result["known_primary_result_count"],2)
        self.assertFalse(result["all_correlated_primary_success_hashes_known"])
        self.assertEqual(result["expected_result_comparison"],"mismatch")
        self.assertEqual(result["replay_stability_comparison"],"mismatch")
        self.assertEqual(row["evaluation"],"partial")

    def test_expected_fingerprint_compared_separately_from_stability(self):
        row=self.row(fixture_case(12))
        self.assertEqual(row["results"]["expected_result_comparison"],"matched")
        self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")
        x=fixture_case(5)
        x["responses"][1]["success_result_sha256"]=S
        row=self.row(x)
        self.assertEqual(row["results"]["expected_result_comparison"],"mismatch")
        self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")
        x=fixture_case()
        x["plan"]["cases"][0]["expected_success_result_sha256"]=None
        row=self.row(seal(x))
        self.assertEqual(row["results"]["expected_result_comparison"],"not_applicable")
        self.assertEqual(row["results"]["replay_stability_comparison"],"matched")

    def test_stability_needs_all_primary_dispositions_including_unexpected(self):
        x=fixture_case()
        case=x["plan"]["cases"][0]
        case["attempts"].append({"ordinal":3,"payload_sha256":P,"expected_disposition":"failure"})
        seal(x)
        self.assertEqual(self.row(x)["results"]["replay_stability_comparison"],"unknown")
        response=dict(deepcopy(x["responses"][1]),attempt=3,success_result_sha256=None)
        x["responses"].append(response)
        self.assertEqual(self.row(x)["results"]["replay_stability_comparison"],"unknown")
        response["success_result_sha256"]=S
        row=self.row(x)
        self.assertEqual(row["attempts"][2]["response_comparison"],"mismatch")
        self.assertEqual(row["results"]["replay_stability_comparison"],"mismatch")

    def test_no_success_applies_only_known_non_success(self):
        row=self.row(fixture_case(9))
        self.assertEqual(row["results"]["replay_stability_comparison"],"not_applicable")
        row=self.row(fixture_case(13))
        self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")
        x=fixture_case(9)
        x["responses"][0].update(disposition="success",success_result_sha256=R)
        row=self.row(x)
        self.assertEqual(row["attempts"][0]["response_comparison"],"mismatch")
        self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")

    def test_effect_count_independent_of_response_success_or_failure(self):
        x=fixture_case(9)
        x["plan"]["cases"][0]["expected_primary_effect_count"]=1
        x["effect_captures"][0]["effects"]=[effect("logical-one",1)]
        row=self.row(seal(x))
        self.assertEqual(row["effects"]["comparison"],"matched")
        self.assertEqual(row["results"]["replay_stability_comparison"],"not_applicable")
        x=fixture_case()
        x["plan"]["cases"][0]["expected_primary_effect_count"]=0
        x["effect_captures"][0]["effects"]=[]
        row=self.row(seal(x));self.assertEqual(row["effects"]["comparison"],"matched")

    def test_scope_isolation_same_key_and_same_effect_alias(self):
        x=fixtures.manifest()
        # First and ninth cases share a replay key but distinct scopes.
        a=x["plan"]["cases"][0];b=x["plan"]["cases"][8]
        self.assertEqual(a["replay_key"],b["replay_key"])
        self.assertNotEqual(a["scope_id"],b["scope_id"])
        # A separate synthetic scoped case can use the same local effect ID.
        b["expected_primary_effect_count"]=1
        x["effect_captures"][8]["effects"]=[effect("logical-one",1)]
        report=self.evaluate(seal(x))
        self.assertEqual(report["cases"][0]["effects"]["known_primary_effect_count"],1)
        self.assertEqual(report["cases"][8]["effects"]["known_primary_effect_count"],1)
        self.assertEqual(report["cases"][8]["effects"]["comparison"],"matched")
        b["scope_id"]=a["scope_id"]
        self.reject(seal(x),"duplicate_scoped_replay_key")

    def test_wrong_response_and_effect_capture_correlation_unknown(self):
        row=self.row(fixture_case(10))
        self.assertEqual([a["capture"] for a in row["attempts"]],["mismatched_correlation"]*2)
        self.assertEqual(row["effects"]["capture"],"mismatched_correlation")
        self.assertIsNone(row["effects"]["known_primary_effect_count"])
        for key,bad in (("scope_id","other"),("replay_key","other"),("payload_sha256",D),
                        ("plan_sha256","f"*64)):
            x=fixture_case()
            x["responses"][0][key]=bad
            row=self.row(x)
            self.assertEqual(row["attempts"][0]["response_comparison"],"unknown")
            self.assertEqual(row["attempts"][1]["response_comparison"],"matched")
            self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")

    def test_plan_binding_changes_payload_expected_and_order(self):
        base=fixture_case()
        for alter in (
            lambda p:p["cases"][0].update(expected_primary_effect_count=0),
            lambda p:p["cases"][0].update(expected_success_result_sha256=S),
            lambda p:p["cases"][0].update(replay_key="other"),
            lambda p:p["cases"][0]["attempts"][1].update(expected_disposition="failure"),
        ):
            x=deepcopy(base);alter(x["plan"]);self.reject(x,"plan_digest_mismatch")
        x=deepcopy(base);x["plan"]["cases"][0]["expected_primary_effect_count"]=0
        seal(x,False)
        row=self.row(x)
        self.assertEqual(row["effects"]["capture"],"mismatched_correlation")
        self.assertEqual(row["attempts"][0]["capture"],"mismatched_correlation")

    def test_conflicting_payload_response_mismatch_separate_from_result_stability(self):
        x=fixture_case(3)
        x["responses"][1].update(capture="recorded",disposition="success",success_result_sha256=S)
        row=self.row(x)
        self.assertEqual(row["attempts"][1]["response_comparison"],"mismatch")
        self.assertEqual(row["results"]["correlated_primary_success_count"],1)
        self.assertEqual(row["results"]["expected_result_comparison"],"matched")
        self.assertEqual(row["results"]["replay_stability_comparison"],"unknown")

    def test_capture_missing_unknown_empty_partial_separate(self):
        x=fixture_case(9)
        x["effect_captures"]=[]
        row=self.row(x)
        self.assertEqual(row["effects"]["capture"],"missing")
        self.assertIsNone(row["effects"]["known_primary_effect_count"])
        x=fixture_case(9)
        x["effect_captures"][0]["coverage"]="unknown"
        row=self.row(x);self.assertEqual(row["effects"]["capture"],"unknown")
        self.assertIsNone(row["effects"]["known_primary_effect_count"])
        x["effect_captures"][0]["coverage"]="partial"
        row=self.row(x);self.assertEqual(row["effects"]["known_primary_effect_count"],0)
        self.assertEqual(row["effects"]["comparison"],"unknown")
        x["effect_captures"][0]["coverage"]="complete"
        self.assertEqual(self.row(x)["effects"]["comparison"],"matched")

    def test_plan_semantics_and_required_ordinals(self):
        for alter,reason in (
            (lambda x:x["plan"].update(source="recorded"),"unsupported_source"),
            (lambda x:x["plan"]["cases"][0].update(expected_primary_effect_count=True),"expected_effect_count_domain"),
            (lambda x:x["plan"]["cases"][0].update(expected_primary_effect_count=2),"expected_effect_count_domain"),
            (lambda x:x["plan"]["cases"][0]["attempts"][0].update(payload_sha256=D),"first_attempt_not_primary"),
            (lambda x:x["plan"]["cases"][0]["attempts"][1].update(payload_sha256=D),"incoherent_expected_payload_disposition"),
            (lambda x:x["plan"]["cases"][0]["attempts"][1].update(expected_disposition="conflict"),"incoherent_expected_payload_disposition"),
            (lambda x:x["plan"]["cases"][0]["attempts"][1].update(ordinal=True),"invalid_attempt_ordinal"),
        ):
            x=fixture_case();alter(x);self.reject(seal(x),reason)
        x=fixture_case(9);x["plan"]["cases"][0]["expected_success_result_sha256"]=R
        self.reject(seal(x),"expected_result_without_success")

    def test_uncaptured_and_non_success_cannot_carry_results(self):
        for capture in ("blocked","not_run","timeout","cancelled"):
            x=fixture_case();x["responses"][0]["capture"]=capture
            self.reject(x,"uncaptured_response_has_result")
        for disposition in ("failure","conflict",None):
            x=fixture_case();x["responses"][0]["disposition"]=disposition
            self.reject(x,"non_success_has_success_result")

    def test_strict_duplicate_observations_effect_capture_shape_limits(self):
        x=fixture_case();x["responses"].append(deepcopy(x["responses"][0]))
        self.reject(x,"duplicate_response_ordinal")
        x=fixture_case();x["effect_captures"].append(deepcopy(x["effect_captures"][0]))
        self.reject(x,"duplicate_effect_capture_ordinal")
        x=fixture_case();x["effect_captures"][0]["coverage"]="unknown"
        self.reject(x,"unknown_effect_coverage_has_records")
        x=fixture_case();x["effect_captures"][0]["effects"][0]["origin_attempt"]=True
        self.reject(x,"effect_origin_out_of_domain")
        x=fixture_case();x["responses"][0]["attempt"]=3
        self.reject(x,"response_attempt_out_of_domain")
        x=fixture_case();x["effect_captures"][0]["effects"]=[effect("fixture",1)]*257
        self.reject(x,"effect_record_count_limit")

    def test_hash_alias_and_raw_shape_rejection(self):
        for bad,reason in (("x"*64,"invalid_fingerprint"),("A"*64,"invalid_fingerprint"),
                           ("a"*63,"invalid_fingerprint"),(True,"invalid_fingerprint")):
            x=fixture_case();x["responses"][0]["payload_sha256"]=bad
            self.reject(x,reason)
        x=fixture_case();x["plan"]["cases"][0]["replay_key"]="../fictional"
        self.reject(seal(x),"invalid_identifier")
        x=fixture_case();x["responses"][0]["raw_result"]="PRIVATE-MESSAGE"
        self.reject(x,"invalid_response_fields")

    def test_strict_json_and_no_parser_leak(self):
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
            report=app.evaluate(raw)
            self.assertEqual(report["reason_code"],reason)
            self.assertEqual(report["gate"],"indeterminate")
            self.assertNotIn("PRIVATE-UNFINISHED",json.dumps(report))

    def test_total_attempt_limit_and_bounded_output(self):
        x=fixture_case()
        case=x["plan"]["cases"][0]
        response=x["responses"][0]
        capture=x["effect_captures"][0]
        def expanded(lengths):
            cases=[];responses=[];caps=[]
            for i,n in enumerate(lengths,1):
                key=f"fictional-{i}"
                cases.append(dict(deepcopy(case),ordinal=i,replay_key=key,
                                  attempts=[{"ordinal":j,"payload_sha256":P,"expected_disposition":"success"}
                                            for j in range(1,n+1)]))
                responses.extend(dict(deepcopy(response),case=i,attempt=j,replay_key=key)
                                 for j in range(1,n+1))
                caps.append(dict(deepcopy(capture),case=i,replay_key=key))
            return seal({"schema_version":1,"plan":{"source":"synthetic","cases":cases},
                         "plan_sha256":"f"*64,"responses":responses,"effect_captures":caps})
        x=expanded([64]*15+[40])
        report=self.evaluate(x)
        self.assertEqual(report["expected_attempt_count"],1000)
        self.assertEqual(report["declared_verdict"],"no_issues_declared")
        self.assertLess(len(enc(report)),app.MAX_OUTPUT)
        x=expanded([64]*15+[41])
        self.reject(x,"total_attempt_count_limit")

    def test_privacy_and_no_result_or_effect_identifiers(self):
        x=fixture_case()
        report=self.evaluate(x)
        blob=json.dumps(report)
        for marker in (P,D,R,S,x["plan_sha256"],"fictional-scope-a","replay-shared","logical-one"):
            self.assertNotIn(marker,blob)
        x["effect_captures"][0]["effects"][0]["private_message"]="PRIVATE-MESSAGE"
        self.assertNotIn("PRIVATE-MESSAGE",json.dumps(self.evaluate(x)))

    def test_read_error_fixed_and_cli_exits(self):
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
        args=[sys.executable,"-B",str(ROOT/"idempotency_check.py")]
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
