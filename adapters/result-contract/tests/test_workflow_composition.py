"""Fictional declared workflow composition only; no live login or actions."""
from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DIRECTORY))
import workflow_composition as workflow
import result_contract as common


def sha(key, value):
    # Freeze source and workflow plans independently of results.
    wire = json.dumps({"schema_version": 1, key: value}, sort_keys=True,
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(wire).hexdigest()


def source_plan(flags=(True,), adapter="api-workflows", context=None):
    return {"adapter": {"id": adapter, "version": "ordinal-v1"}, "context": context,
            "expected": [{"ordinal": i, "required": v} for i, v in enumerate(flags, 1)]}


def declared_result(i, execution="completed", criterion="pass", origin="demo",
                    validity="unverified", reason=None):
    return {"ordinal": i, "execution": execution, "criterion": criterion,
            "evidence": {"origin": origin, "declared_validity": validity},
            "reason_code": reason}


def envelope(p, results=None):
    return {"schema_version":1,"plan":p,"plan_sha256":sha("plan",p),
            "results":[declared_result(i) for i in range(1,len(p["expected"])+1)] if results is None else results}


def step(i,p,required=True,prerequisites=()):
    return {"ordinal":i,"required":required,"prerequisites":list(prerequisites),
            "source_plan_sha256":sha("plan",p),"expected_criteria_count":len(p["expected"]),
            "required_criteria_count":sum(x["required"] for x in p["expected"])}


def manifest(steps=None, observations=None):
    if steps is None:
        p=source_plan()
        steps=[step(1,p)]
        if observations is None:observations=[ob(1,envelope(p),1,2)]
    plan={"source_kind":"synthetic","run_id":"Private-Run","steps":steps}
    digest=sha("workflow_plan",plan)
    rows=[] if observations is None else copy.deepcopy(observations)
    for row in rows:
        row["workflow_plan_sha256"]=digest
        row["run_id"]=plan["run_id"]
    return {"schema_version":1,"workflow_plan":plan,"workflow_plan_sha256":digest,"observations":rows}


def rebind(raw):
    value=sha("workflow_plan",raw["workflow_plan"])
    raw["workflow_plan_sha256"]=value
    for row in raw["observations"]:
        row["workflow_plan_sha256"]=value


def ob(i,source,start,end,capture="recorded"):
    return {"step":i,"source_envelope":source,"start_sequence":start,"end_sequence":end,
            "capture":capture,"workflow_plan_sha256":None,"run_id":None}


def fixture(name):
    return json.loads((DIRECTORY/"fixtures"/(name+".json")).read_text())


class EvaluationTests(unittest.TestCase):
    def evaluate(self,raw):
        code,r=workflow.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code,0)
        self.assertEqual(r["input_status"],"evaluated")
        self.assertEqual(r["verification"],"offline_unverified_input")
        self.assertEqual(r["gate"],"indeterminate")
        self.assertEqual(r["actual_workflow_execution"],"not_performed")
        self.assertEqual(r["actual_e2e_coverage"],"not_established")
        for name,rows in (("all_steps",r["steps"]),("required_scope",[x for x in r["steps"] if x["required_workflow_scope"]])):
            p=r[name]
            self.assertEqual(p["step_count"],len(rows))
            self.assertEqual(sum(p["step_status_counts"].values()),len(rows))
            self.assertEqual(sum(p["edge_order_counts"].values()),sum(len(x["prerequisite_orders"]) for x in rows))
            self.assertEqual(p["correlated_step_count"],sum(x["attribution"]=="correlated" for x in rows))
            self.assertEqual(p["coverage"],"partial_or_unknown_declaration" if any(x["has_uncertainty"] for x in rows) else "complete_synthetic_declaration")
        return r

    def test_positive_fixture_closure_and_common_unverified(self):
        r=self.evaluate(fixture("workflow-positive"))
        self.assertEqual((r["declared_required_steps"],r["required_closure_steps"]),(3,4))
        self.assertEqual(r["all_steps"]["status"],"no_fictional_discrepancy_listed")
        self.assertEqual(r["all_steps"]["edge_order_counts"]["ordered"],4)
        self.assertEqual(r["all_steps"]["coverage"],"complete_synthetic_declaration")
        self.assertTrue(r["steps"][2]["required_workflow_scope"])
        self.assertFalse(r["steps"][2]["declared_required"])
        for row in r["steps"]:
            summary=row["source_common_summary"]
            self.assertEqual(summary["gate"],"indeterminate")
            self.assertEqual(summary["verification"],"offline_unverified_input")
            self.assertEqual(summary["declared_verdict"],"indeterminate")
            self.assertEqual(summary["non_demo_criterion_counts"]["pass"],0)
        self.assertEqual(r["steps"][3]["fictional_source_comparison_counts"]["missing_optional"],1)

    def test_negative_fixture_known_discrepancy_and_unknown_both_visible(self):
        r=self.evaluate(fixture("workflow-negative"))
        self.assertEqual(r["all_steps"]["status"],"fictional_discrepancy_declared")
        self.assertEqual(r["all_steps"]["coverage"],"partial_or_unknown_declaration")
        self.assertEqual(r["all_steps"]["step_status_counts"]["fictional_discrepancy_declared"],3)
        self.assertEqual(r["all_steps"]["edge_order_counts"]["out_of_order"],1)
        self.assertEqual(r["steps"][0]["source_common_summary"]["non_demo_criterion_counts"]["fail"],0)
        self.assertEqual(r["steps"][0]["fictional_source_comparison_counts"]["fictional_failure_declared"],1)
        self.assertEqual(r["steps"][1]["issue_codes"],["prerequisite_sequence_reversed"])
        self.assertEqual(r["steps"][2]["issue_codes"],["step_sequence_reversed"])
        self.assertFalse(r["steps"][2]["required_workflow_scope"])
        self.assertEqual(r["steps"][3]["uncertainty_codes"],["source_optional_declarations_unresolved"])

    def test_incomplete_fixture_wrong_context_never_attributed(self):
        r=self.evaluate(fixture("workflow-incomplete"))
        self.assertEqual(r["all_steps"]["status"],"incomplete_declaration")
        self.assertEqual(r["all_steps"]["correlated_step_count"],2)
        self.assertEqual(r["all_steps"]["edge_order_counts"]["unknown"],2)
        self.assertEqual(r["all_steps"]["step_status_counts"]["fictional_discrepancy_declared"],0)
        for idx in (3,4):
            row=r["steps"][idx]
            self.assertEqual(row["attribution"],"mismatch")
            self.assertIsNone(row["source_common_summary"])
            self.assertIsNone(row["fictional_source_comparison_counts"])
            self.assertEqual(row["sequence_order"],"unknown")
            self.assertEqual(row["issue_codes"],[])

    def test_canonical_plan_hash_preserves_order_and_object_sort(self):
        raw=fixture("workflow-positive")
        expected=raw["workflow_plan_sha256"]
        self.assertEqual(workflow.workflow_hash(raw["workflow_plan"]),expected)
        raw["workflow_plan"]={k:raw["workflow_plan"][k] for k in reversed(list(raw["workflow_plan"]))}
        self.assertEqual(workflow.workflow_hash(raw["workflow_plan"]),expected)
        r=self.evaluate(raw)
        raw["observations"].reverse()
        self.assertEqual(r,self.evaluate(raw))
        raw["workflow_plan"]["run_id"]="Private-New-Run"
        self.assertNotEqual(workflow.workflow_hash(raw["workflow_plan"]),expected)

    def test_wrong_workflow_or_run_identity_partial_with_known_mismatch(self):
        p=source_plan();e=envelope(p,[declared_result(1,criterion="fail",reason="criterion_failed")])
        for key,value in (("run_id","Private-OtherRun"),("workflow_plan_sha256","0"*64),
                          ("run_id",None),("workflow_plan_sha256",None)):
            raw=manifest([step(1,p)],[ob(1,e,5,1)])
            raw["observations"][0][key]=value
            r=self.evaluate(raw)["steps"][0]
            self.assertIn(r["attribution"],("mismatch","unknown"))
            self.assertEqual(r["issue_codes"],[])
            self.assertIsNone(r["source_common_summary"])
            self.assertEqual(r["sequence_order"],"unknown")
        raw=manifest([step(1,p)],[ob(1,e,5,1)])
        raw["observations"][0].update(run_id="Private-Other",workflow_plan_sha256=None)
        self.assertEqual(self.evaluate(raw)["steps"][0]["attribution"],"mismatch")

    def test_source_plan_mismatch_and_expected_count_mismatch(self):
        p=source_plan();q=source_plan(adapter="browser-observations")
        raw=manifest([step(1,p)],[ob(1,envelope(q),5,1)])
        row=self.evaluate(raw)["steps"][0]
        self.assertEqual(row["uncertainty_codes"],["source_plan_mismatch","sequence_unavailable"])
        raw=manifest([step(1,p)],[ob(1,envelope(p),5,1)])
        raw["workflow_plan"]["steps"][0]["expected_criteria_count"]=2
        rebind(raw)
        row=self.evaluate(raw)["steps"][0]
        self.assertEqual(row["uncertainty_codes"],["source_criterion_count_mismatch","sequence_unavailable"])
        self.assertIsNone(row["source_common_summary"])

    def test_recorded_without_source_sequence_not_attributed(self):
        p=source_plan()
        raw=manifest([step(1,p)],[ob(1,None,7,2)])
        row=self.evaluate(raw)["steps"][0]
        self.assertEqual(row["uncertainty_codes"],["source_envelope_missing","sequence_unavailable"])
        self.assertEqual(row["issue_codes"],[])

    def test_optional_failure_outside_required_scope_visible(self):
        p=source_plan();good=envelope(p);bad=envelope(p,[declared_result(1,criterion="fail",reason="criterion_failed")])
        raw=manifest([step(1,p,True),step(2,p,False)],[ob(1,good,1,2),ob(2,bad,3,4)])
        r=self.evaluate(raw)
        self.assertEqual(r["all_steps"]["status"],"fictional_discrepancy_declared")
        self.assertEqual(r["required_scope"]["status"],"no_fictional_discrepancy_listed")

    def test_required_scope_transitive_ancestor_and_missing_optional(self):
        p=source_plan();e=envelope(p)
        steps=[step(1,p,False),step(2,p,False,[1]),step(3,p,True,[2]),
               step(4,p,False)]
        raw=manifest(steps,[ob(2,e,3,4),ob(3,e,5,6)])
        r=self.evaluate(raw)
        self.assertEqual((r["declared_required_steps"],r["required_closure_steps"]),(1,3))
        self.assertEqual([x["required_workflow_scope"] for x in r["steps"]],[True,True,True,False])
        self.assertEqual(r["required_scope"]["status"],"incomplete_declaration")
        self.assertEqual(r["required_scope"]["edge_order_counts"],{"ordered":1,"out_of_order":0,"unknown":1})

    def test_order_is_not_inferred_prerequisite_success(self):
        p=source_plan();good=envelope(p);bad=envelope(p,[declared_result(1,criterion="fail",reason="criterion_failed")])
        raw=manifest([step(1,p),step(2,p,True,[1])],[ob(1,bad,10,20),ob(2,good,30,40)])
        r=self.evaluate(raw)
        self.assertEqual(r["steps"][1]["prerequisite_orders"],[{"predecessor":1,"status":"ordered"}])
        self.assertEqual(r["steps"][1]["status"],"no_fictional_discrepancy_listed")
        self.assertEqual(r["required_scope"]["status"],"fictional_discrepancy_declared")

    def test_non_edge_ordinal_order_not_required(self):
        p=source_plan();e=envelope(p)
        r=self.evaluate(manifest([step(1,p),step(2,p)],[ob(1,e,30,40),ob(2,e,10,20)]))
        self.assertEqual(r["all_steps"]["status"],"no_fictional_discrepancy_listed")

    def test_reversed_internal_and_unknown_prerequisite_edge(self):
        p=source_plan();e=envelope(p)
        r=self.evaluate(manifest([step(1,p),step(2,p,True,[1])],[ob(1,e,20,10),ob(2,e,30,40)]))
        self.assertEqual(r["steps"][0]["issue_codes"],["step_sequence_reversed"])
        self.assertEqual(r["steps"][1]["prerequisite_orders"][0]["status"],"unknown")
        self.assertEqual(r["steps"][1]["issue_codes"],[])

    def test_uncorrelated_duplicate_sequences_do_not_contaminate(self):
        p=source_plan();e=envelope(p)
        raw=manifest([step(1,p),step(2,p)],[ob(1,e,1,2),ob(2,e,1,2)])
        raw["observations"][1]["run_id"]="Private-Other"
        r=self.evaluate(raw)
        self.assertEqual(r["steps"][0]["sequence_order"],"ordered")
        self.assertEqual(r["steps"][1]["sequence_order"],"unknown")

    def test_optional_source_absence_skip_exempt_na_unknown(self):
        p=source_plan([True,False])
        for result,expected in [(None,"no_fictional_discrepancy_listed"),
            (declared_result(2,execution="not_run",criterion="indeterminate",validity="missing",reason="skipped"),"no_fictional_discrepancy_listed"),
            (declared_result(2,criterion="not_applicable",reason="not_applicable"),"incomplete_declaration")]:
            entries=[declared_result(1)]+([] if result is None else [result])
            r=self.evaluate(manifest([step(1,p)],[ob(1,envelope(p,entries),1,2)]))
            self.assertEqual(r["steps"][0]["status"],expected)

    def test_required_source_unresolved_and_zero_required(self):
        p=source_plan([True])
        for result in (None,declared_result(1,criterion="not_applicable",reason="not_applicable"),
                       declared_result(1,execution="not_run",criterion="indeterminate",validity="missing",reason="skipped"),
                       declared_result(1,execution="blocked",criterion="indeterminate",validity="missing",reason="input_unavailable"),
                       declared_result(1,criterion="indeterminate",validity="stale",reason="stale_evidence")):
            raw=manifest([step(1,p)],[ob(1,envelope(p,[] if result is None else [result]),1,2)])
            row=self.evaluate(raw)["steps"][0]
            self.assertIn("source_required_declarations_unresolved",row["uncertainty_codes"])
            self.assertEqual(row["status"],"incomplete_declaration")
        q=source_plan([False])
        row=self.evaluate(manifest([step(1,q)],[ob(1,envelope(q),1,2)]))["steps"][0]
        self.assertIn("source_required_criteria_absent",row["uncertainty_codes"])

    def test_known_source_failure_with_unknown_sequence_retained(self):
        p=source_plan();bad=envelope(p,[declared_result(1,criterion="fail",reason="criterion_failed")])
        r=self.evaluate(manifest([step(1,p)],[ob(1,bad,None,2)]))
        self.assertEqual(r["all_steps"]["status"],"fictional_discrepancy_declared")
        self.assertEqual(r["all_steps"]["coverage"],"partial_or_unknown_declaration")
        self.assertEqual(r["steps"][0]["issue_codes"],["source_fictional_failure_declared"])

    def test_common_summary_exact_and_no_raw_hash_context_sequence(self):
        context={"base_commit":"a"*40,"criteria_sha256":"b"*64,"input_sha256":"c"*64,"environment_sha256":"d"*64}
        p=source_plan(context=context);e=envelope(p)
        raw=manifest([step(1,p)],[ob(1,e,876543,876544)])
        r=self.evaluate(raw)
        self.assertEqual(r["steps"][0]["source_common_summary"],common.summarize(workflow.canonical(e)))
        encoded=workflow.encode(r)
        for marker in ("Private-Run",raw["workflow_plan_sha256"],e["plan_sha256"],*context.values(),"876543","876544","api-workflows"):
            self.assertNotIn(marker.encode(),encoded)


class InvalidTests(unittest.TestCase):
    def invalid(self,raw,reason):
        code,r=workflow.evaluate_bytes(raw if isinstance(raw,bytes) else json.dumps(raw).encode())
        self.assertEqual(code,1);self.assertEqual(r["reason_code"],reason)
        self.assertNotIn("steps",r);self.assertEqual(r["gate"],"indeterminate")
        self.assertNotIn(b"Private-",workflow.encode(r))

    def test_invalid_hash_schema_fields_and_source_kind(self):
        raw=manifest();raw["workflow_plan_sha256"]="0"*64;self.invalid(raw,"workflow_plan_digest_mismatch")
        raw=manifest();raw["workflow_plan"]["source_kind"]="recorded";rebind(raw);self.invalid(raw,"unsupported_source_kind")
        raw=manifest();raw["extra"]="Private-X";self.invalid(raw,"invalid_manifest_fields")
        for value in (True,2,"1"):
            raw=manifest();raw["schema_version"]=value;self.invalid(raw,"unsupported_version")

    def test_step_prerequisite_constraints(self):
        p=source_plan()
        raw=manifest([step(1,p),step(2,p,True,[2])],[]);self.invalid(raw,"invalid_prerequisite_ordinal")
        raw=manifest([step(1,p),step(2,p,True,[1,1])],[]);self.invalid(raw,"noncanonical_prerequisite_order")
        raw=manifest([step(1,p),step(2,p),step(3,p,True,[2,1])],[]);self.invalid(raw,"noncanonical_prerequisite_order")
        raw=manifest([step(2,p)],[]);self.invalid(raw,"noncanonical_step_ordinal")
        raw=manifest([step(1,p,False)],[]);self.invalid(raw,"required_step_missing")

    def test_duplicate_unknown_observation_and_bad_sequence(self):
        raw=manifest();raw["observations"]*=2;self.invalid(raw,"duplicate_step_observation")
        raw=manifest();raw["observations"][0]["step"]=2;self.invalid(raw,"invalid_observation_step")
        raw=manifest();raw["observations"][0]["start_sequence"]=True;self.invalid(raw,"invalid_sequence_label")
        raw=manifest();raw["observations"][0]["start_sequence"]=1000001;self.invalid(raw,"invalid_sequence_label")
        raw=manifest();raw["observations"][0]["start_sequence"]=2;self.invalid(raw,"duplicate_correlated_sequence")
        p=source_plan();e=envelope(p)
        raw=manifest([step(1,p),step(2,p)],[ob(1,e,1,2),ob(2,e,2,3)])
        self.invalid(raw,"duplicate_correlated_sequence")

    def test_blocked_notrun_forbid_populated_fields(self):
        for cap in ("blocked","not_run"):
            raw=manifest();raw["observations"][0]["capture"]=cap
            self.invalid(raw,"uncaptured_step_has_sequence_or_evidence")
            raw=manifest();raw["observations"][0].update(capture=cap,start_sequence=None,end_sequence=None)
            self.invalid(raw,"uncaptured_step_has_sequence_or_evidence")

    def test_nonfictional_or_verified_source_rejected_even_wrong_scope(self):
        p=source_plan()
        for result in (declared_result(1,origin="reported"),declared_result(1,origin="measured"),declared_result(1,validity="verified")):
            raw=manifest([step(1,p)],[ob(1,envelope(p,[result]),1,2)])
            raw["observations"][0]["run_id"]="Private-Different"
            self.invalid(raw,"nonfictional_source_evidence")

    def test_nested_common_plan_hash_and_semantics_authoritative(self):
        raw=manifest();raw["observations"][0]["source_envelope"]["plan_sha256"]="0"*64
        self.invalid(raw,"invalid_source_envelope")
        raw=manifest();raw["observations"][0]["source_envelope"]["results"][0]["criterion"]="fail"
        self.invalid(raw,"invalid_source_envelope")

    def test_plan_and_actual_common_criteria_caps(self):
        p=source_plan([True]*501)
        self.invalid(manifest([step(1,p),step(2,p)],[]),"total_expected_criteria_limit")
        small=source_plan();big=source_plan([True]*501)
        raw=manifest([step(1,small),step(2,small)],[ob(1,envelope(big,[]),1,2),ob(2,envelope(big,[]),3,4)])
        self.invalid(raw,"total_source_criteria_limit")
        raw=manifest([step(1,small)]*65,[]);self.invalid(raw,"step_count_limit")
        raw=manifest([step(i,small,True,range(1,i)) for i in range(1,34)],[])
        self.invalid(raw,"total_prerequisite_limit")

    def test_exact_total_1000_criteria_and_max_64_steps(self):
        flags=[True]*500
        p=source_plan(flags);e=envelope(p)
        raw=manifest([step(1,p),step(2,p)],[ob(1,e,1,2),ob(2,e,3,4)])
        code,r=workflow.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code,0);self.assertEqual(r["all_steps"]["status"],"no_fictional_discrepancy_listed")
        self.assertLessEqual(len(workflow.encode(r)),workflow.MAX_OUTPUT)
        p=source_plan();e=envelope(p)
        raw=manifest([step(i,p,True,[i-1] if i>1 else []) for i in range(1,65)],
                     [ob(i,e,2*i-1,2*i) for i in range(1,65)])
        code,r=workflow.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code,0);self.assertEqual(r["all_steps"]["edge_order_counts"]["ordered"],63)

    def test_strict_json_duplicates_numeric_and_bounds(self):
        self.invalid(b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member")
        self.invalid(b'{"Private-X":',"malformed_json")
        self.invalid(b'"\xff"',"malformed_json")
        for literal in (b'1.0',b'1e0',b'NaN',b'Infinity'):
            self.invalid(b'{"schema_version":'+literal+b'}',"noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*100000+b'}',"integer_literal_limit")
        self.invalid(b'['*40+b'0'+b']'*40,"input_structure_limit")
        self.invalid(b'x'*(workflow.MAX_INPUT+1),"input_byte_limit")

    def test_read_oserror_fixed_message(self):
        class Input:
            @property
            def buffer(self):return self
            def read(self,_size):raise OSError("Private-Error /private/file")
        class Output:buffer=io.BytesIO()
        out=Output()
        with patch.object(workflow.sys,"stdin",Input()),patch.object(workflow.sys,"stdout",out):
            code=workflow.main([])
        self.assertEqual(code,1);self.assertEqual(json.loads(out.buffer.getvalue())["reason_code"],"input_read_error")
        self.assertNotIn(b"Private-",out.buffer.getvalue())

    def test_actual_cli_determinism_and_private_args(self):
        args=[sys.executable,"-B","-S",str(DIRECTORY/"workflow_composition.py")]
        data=json.dumps(manifest()).encode()
        a=subprocess.run(args,input=data,capture_output=True,timeout=10)
        b=subprocess.run(args,input=data,capture_output=True,timeout=10)
        self.assertEqual((a.returncode,b.returncode),(0,0));self.assertEqual(a.stdout,b.stdout)
        self.assertEqual(a.stderr+b.stderr,b"");self.assertNotIn(b"Private-",a.stdout)
        rejected=subprocess.run(args,input=b'{"Private-X":',capture_output=True,timeout=10)
        self.assertEqual(rejected.returncode,1);self.assertNotIn(b"Private-",rejected.stdout+rejected.stderr)
        usage=subprocess.run([*args,"Private-Argument"],capture_output=True,timeout=10)
        self.assertEqual(usage.returncode,2);self.assertNotIn(b"Private-",usage.stdout+usage.stderr)


if __name__=="__main__":
    unittest.main()
