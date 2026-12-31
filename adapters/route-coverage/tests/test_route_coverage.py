"""Only synthetic explicit route coverage declarations."""
from __future__ import annotations

import copy
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import unittest

DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DIRECTORY))
import route_coverage as audit


def universe(**axes):
    return {"completeness": "declared_complete",
            **{axis: axes.get(axis, ["Private-" + axis + "-A"]) for axis in audit.AXES}}


def all_keys(u):
    return [dict(zip(audit.KEY_FIELDS, values)) for values in product(*(u[a] for a in audit.AXES))]


def policy(key, value="required", reason=None):
    return {**key, "policy": value, "exclusion_reason": reason}


def capture(key, value="recorded"):
    return {**key, "capture": value}


def manifest(u=None, m=None, o=None):
    if u is None:
        u = universe()
    keys = all_keys(u)
    return {"schema_version": 1, "source": "synthetic", "universe": u,
            "matrix": {"completeness": "declared_complete",
                       "cells": [policy(k) for k in keys] if m is None else m},
            "observations": {"completeness": "declared_complete",
                             "cells": [capture(k) for k in keys] if o is None else o}}


def fixture(name):
    return json.loads((DIRECTORY / "fixtures" / (name + ".json")).read_text())


class EvaluationTests(unittest.TestCase):
    def evaluate(self, raw):
        code, r = audit.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code, 0)
        self.assertEqual(r["verification"], "unverified_input")
        self.assertEqual(r["gate"], "indeterminate")
        self.assertEqual(r["input_status"], "evaluated")
        count = r["counts"]["cells"]
        self.assertEqual(len(r["cells"]),count)
        self.assertEqual(sum(r["coverage_state_counts"].values()),count)
        self.assertEqual(sum(r["policy_counts"].values()),count)
        self.assertEqual(sum(r["capture_counts"].values()),count)
        self.assertEqual(sum(r["required_counts"].values()),r["policy_counts"]["required"])
        self.assertEqual(sum(r["advisory_counts"].values()),r["policy_counts"]["advisory"])
        self.assertEqual(sum(r["exclusion_reason_counts"].values()),r["policy_counts"]["excluded"])
        self.assertEqual(r["unknown_count"],r["counts"]["unknown"]+len(r["global_unknowns"]))
        for axis in audit.AXES:
            summary=r["axis_summaries"][axis]
            self.assertEqual(len(summary),r["axis_counts"][axis])
            for field,total in r["counts"].items():
                self.assertEqual(sum(x[field] for x in summary),total,(axis,field))
        return r

    def test_minimal_exact_declared_matrix(self):
        r=self.evaluate(manifest())
        self.assertEqual((r["verdict"],r["required_verdict"],r["evaluation"]),("pass","pass","complete"))
        self.assertEqual(r["required_counts"],{"covered":1,"gap":0,"unknown":0})
        self.assertEqual(r["cells"],[{"cell":1,"route":1,"role":1,"device":1,"locale":1,"state":1,
            "policy":"required","exclusion_reason":None,"capture":"recorded",
            "coverage_state":"declared_recorded","comparison_result":"covered"}])

    def test_positive_fixture_all_dimensions_exclusions(self):
        r=self.evaluate(fixture("positive"))
        self.assertEqual(r["axis_counts"],{axis:2 for axis in audit.AXES})
        self.assertEqual(r["counts"]["cells"],32)
        self.assertEqual(r["policy_counts"],{"required":16,"advisory":8,"excluded":8,"undeclared":0})
        self.assertEqual(r["counts"]["declared_recorded"],24)
        self.assertEqual(r["exclusion_reason_counts"]["not_applicable"],8)
        self.assertEqual((r["verdict"],r["required_verdict"]),("pass","pass"))
        combinations=[tuple(row[axis] for axis in audit.AXES) for row in r["cells"]]
        self.assertEqual(combinations,list(product((1,2),repeat=5)))
        self.assertEqual([x["cell"] for x in r["cells"]],list(range(1,33)))

    def test_negative_fixture_discrepancies_not_behavior_failures(self):
        r=self.evaluate(fixture("negative"))
        self.assertEqual((r["verdict"],r["required_verdict"],r["evaluation"]),("fail","fail","complete"))
        self.assertEqual(r["counts"]["gap"],5)
        self.assertEqual(r["counts"]["declared_recorded"],2)
        self.assertEqual(r["counts"]["capture_without_policy"],1)
        self.assertEqual(r["counts"]["excluded_observation"],1)
        for state in ("policy_missing","capture_missing","capture_blocked","capture_not_run","excluded_observation"):
            self.assertEqual(r["coverage_state_counts"][state],1)

    def test_partial_fixture_known_gaps_survive_unknowns(self):
        r=self.evaluate(fixture("partial"))
        self.assertEqual((r["verdict"],r["required_verdict"],r["evaluation"]),("fail","indeterminate","partial"))
        self.assertEqual(r["counts"]["gap"],3)
        self.assertEqual(r["counts"]["unknown"],2)
        self.assertEqual(r["unknown_count"],5)
        self.assertEqual(r["required_counts"],{"covered":2,"gap":0,"unknown":1})
        self.assertEqual(r["coverage_state_counts"]["policy_unknown"],1)
        self.assertEqual(r["coverage_state_counts"]["capture_unknown"],1)

    def test_matrix_absent_complete_or_unknown(self):
        for completeness in audit.COMPLETENESS:
            rraw=manifest(m=[],o=[])
            rraw["matrix"]["completeness"]=completeness
            r=self.evaluate(rraw)
            self.assertEqual(r["cells"][0]["coverage_state"],
                "policy_missing" if completeness=="declared_complete" else "policy_unknown")
            self.assertEqual(r["required_verdict"],"indeterminate")
            self.assertEqual(r["verdict"],"fail" if completeness=="declared_complete" else "indeterminate")

    def test_capture_absent_complete_or_unknown(self):
        for completeness in audit.COMPLETENESS:
            raw=manifest(o=[]);raw["observations"]["completeness"]=completeness
            r=self.evaluate(raw)
            self.assertEqual(r["cells"][0]["coverage_state"],
                "capture_missing" if completeness=="declared_complete" else "capture_unknown")
            self.assertEqual(r["verdict"],"fail" if completeness=="declared_complete" else "indeterminate")
            self.assertEqual(r["required_verdict"],r["verdict"])

    def test_no_required_cells_all_excluded_or_advisory(self):
        u=universe();k=all_keys(u)[0]
        for value,reason,obs in (("excluded","covered_by_other_plan",[]),("advisory",None,[capture(k)])):
            r=self.evaluate(manifest(u,[policy(k,value,reason)],obs))
            self.assertEqual((r["verdict"],r["required_verdict"]),("indeterminate","indeterminate"))
            self.assertIn("no_required_cells",r["global_unknowns"])

    def test_exclusions_explicit_each_reason_not_coverage(self):
        u=universe(route=[f"Private-R-{i}" for i in range(6)])
        keys=all_keys(u)
        r=self.evaluate(manifest(u,[policy(keys[0])]+[
            policy(k,"excluded",reason) for k,reason in zip(keys[1:],audit.EXCLUSION_REASONS)],
            [capture(keys[0])]))
        self.assertEqual((r["verdict"],r["required_verdict"]),("pass","pass"))
        self.assertEqual(r["counts"]["excluded"],5)
        self.assertEqual(r["counts"]["declared_recorded"],1)
        self.assertTrue(all(n==1 for n in r["exclusion_reason_counts"].values()))

    def test_excluded_observation_any_capture_is_discrepancy(self):
        u=universe(state=["Private-A","Private-B"]);a,b=all_keys(u)
        for state in audit.CAPTURES:
            r=self.evaluate(manifest(u,[policy(a),policy(b,"excluded","not_applicable")],
                [capture(a),capture(b,state)]))
            self.assertEqual((r["verdict"],r["required_verdict"]),("fail","indeterminate"))
            self.assertEqual(r["cells"][1]["coverage_state"],"excluded_observation")
            self.assertEqual(r["cells"][1]["capture"],state)
            self.assertEqual(r["counts"]["declared_recorded"],1)

    def test_advisory_gap_does_not_invent_required_gap(self):
        u=universe(state=["Private-A","Private-B"]);a,b=all_keys(u)
        r=self.evaluate(manifest(u,[policy(a),policy(b,"advisory")],[capture(a),capture(b,"not_run")]))
        self.assertEqual((r["verdict"],r["required_verdict"]),("fail","pass"))
        self.assertEqual(r["advisory_counts"],{"covered":0,"gap":1,"unknown":0})

    def test_missing_matrix_policy_can_hide_required_scope(self):
        u=universe(route=["Private-A","Private-B"]);a,b=all_keys(u)
        r=self.evaluate(manifest(u,[policy(a)],[capture(a),capture(b)]))
        self.assertEqual((r["verdict"],r["required_verdict"]),("fail","indeterminate"))
        self.assertEqual(r["counts"]["capture_without_policy"],1)
        self.assertEqual(r["counts"]["declared_recorded"],1)

    def test_global_scope_unknown_even_if_all_listed_recorded(self):
        for path in ("universe","matrix","observations"):
            for completeness in ("declared_partial","unknown"):
                raw=manifest();raw[path]["completeness"]=completeness
                r=self.evaluate(raw)
                self.assertEqual((r["verdict"],r["required_verdict"]),("indeterminate","indeterminate"))
                self.assertEqual(r["counts"]["declared_recorded"],1)
                self.assertEqual(r["unknown_count"],1)

    def test_known_required_gap_remains_with_partial_scope(self):
        raw=manifest();raw["universe"]["completeness"]="unknown"
        raw["matrix"]["completeness"]="unknown";raw["observations"]["completeness"]="unknown"
        raw["observations"]["cells"][0]["capture"]="blocked"
        r=self.evaluate(raw)
        self.assertEqual((r["verdict"],r["required_verdict"]),("fail","fail"))
        self.assertEqual(r["unknown_count"],3)
        self.assertEqual(r["counts"]["gap"],1)

    def test_registry_order_and_matrix_capture_order_deterministic(self):
        raw=fixture("positive");r=self.evaluate(raw)
        raw["matrix"]["cells"].reverse();raw["observations"]["cells"].reverse()
        self.assertEqual(audit.encode(r),audit.encode(self.evaluate(raw)))
        raw["universe"]["route"].reverse()
        r2=self.evaluate(raw)
        self.assertEqual(r2["counts"],r["counts"])
        self.assertNotEqual(r2["cells"],r["cells"])

    def test_exact_case_sensitive_and_independent_axis_ids(self):
        u=universe(route=["Same","same"],role=["Same"],device=["Same"])
        r=self.evaluate(manifest(u))
        self.assertEqual(r["counts"]["declared_recorded"],2)
        self.assertEqual(r["axis_counts"]["route"],2)
        self.assertEqual(r["axis_counts"]["role"],1)

    def test_all_private_labels_removed_even_recorded_declaration(self):
        raw=manifest();raw["source"]="recorded_declaration"
        r=self.evaluate(raw)
        self.assertEqual(r["source"],"recorded_declaration")
        self.assertNotIn(b"Private-",audit.encode(r))

    def test_full_twenty_thousand_cell_universe_output_bounded(self):
        u=universe(route=[f"Private-r-{i}" for i in range(500)],
                   role=[f"Private-role-{i}" for i in range(5)],
                   device=["Private-dev-A","Private-dev-B"],
                   locale=["Private-loc-A","Private-loc-B"],
                   state=["Private-st-A","Private-st-B"])
        # Empty matrix/capture are explicit partial declarations; all 20k
        # cells must still appear rather than silently reducing scope.
        raw=manifest(u,[],[])
        raw["matrix"]["completeness"]="declared_partial"
        raw["observations"]["completeness"]="declared_partial"
        r=self.evaluate(raw)
        self.assertEqual(r["counts"]["cells"],20_000)
        self.assertEqual(r["counts"]["unknown"],20_000)
        self.assertEqual(r["cells"][-1]["cell"],20_000)
        self.assertLessEqual(len(audit.encode(r)),audit.MAX_OUTPUT_BYTES)


class InvalidTests(unittest.TestCase):
    def invalid(self, raw, reason):
        wire=raw if isinstance(raw,bytes) else json.dumps(raw).encode()
        code,r=audit.evaluate_bytes(wire)
        self.assertEqual(code,1)
        self.assertEqual(r["reason_code"],reason)
        self.assertEqual(r["verdict"],"indeterminate")
        self.assertEqual(r["required_verdict"],"indeterminate")
        self.assertEqual(r["gate"],"indeterminate")
        self.assertNotIn(b"Private-",audit.encode(r))

    def test_duplicate_axis_matrix_and_capture(self):
        raw=manifest();raw["universe"]["role"]*=2;self.invalid(raw,"duplicate_axis_value")
        raw=manifest();raw["matrix"]["cells"]*=2;self.invalid(raw,"duplicate_matrix_cell")
        raw=manifest();raw["observations"]["cells"]*=2;self.invalid(raw,"duplicate_capture_cell")

    def test_unregistered_case_and_unknown_fields(self):
        raw=manifest();raw["matrix"]["cells"][0]["route_id"]="Private-Other";self.invalid(raw,"unregistered_axis_value")
        raw=manifest();raw["observations"]["cells"][0]["state_id"]="Private-Other";self.invalid(raw,"unregistered_axis_value")
        raw=manifest();raw["matrix"]["cells"][0]["extra"]="Private-Extra";self.invalid(raw,"invalid_matrix_cell_fields")
        raw=manifest();raw["observations"]["cells"][0]["extra"]="Private-Extra";self.invalid(raw,"invalid_capture_cell_fields")

    def test_exclusion_reason_constraints_no_raw_reason(self):
        raw=manifest();raw["matrix"]["cells"][0]["policy"]="excluded";self.invalid(raw,"invalid_exclusion_reason")
        raw=manifest();raw["matrix"]["cells"][0].update(policy="excluded",exclusion_reason="Private-Reason")
        self.invalid(raw,"invalid_exclusion_reason")
        raw=manifest();raw["matrix"]["cells"][0]["exclusion_reason"]="not_applicable"
        self.invalid(raw,"exclusion_reason_on_included_cell")

    def test_invalid_policy_capture_source_completeness(self):
        raw=manifest();raw["matrix"]["cells"][0]["policy"]=True;self.invalid(raw,"invalid_cell_policy")
        raw=manifest();raw["observations"]["cells"][0]["capture"]="pass";self.invalid(raw,"invalid_cell_capture")
        raw=manifest();raw["source"]="Private-Source";self.invalid(raw,"unsupported_source")
        for key,reason in (("universe","invalid_universe_completeness"),("matrix","invalid_matrix_completeness"),
                            ("observations","invalid_capture_completeness")):
            raw=manifest();raw[key]["completeness"]=True;self.invalid(raw,reason)

    def test_schema_strict_tokens_and_empty_axes(self):
        for version in (True,2,"1"):
            raw=manifest();raw["schema_version"]=version;self.invalid(raw,"unsupported_schema_version")
        raw=manifest();raw["universe"]["role"]=[];self.invalid(raw,"empty_axis")
        raw=manifest();raw["universe"]["role"]=["Private./bad"];self.invalid(raw,"invalid_identifier")
        raw=manifest();raw["universe"]["route"]=["Private.." ];self.invalid(raw,"invalid_identifier")
        raw=manifest();raw["universe"]["device"]=["x"*81];self.invalid(raw,"invalid_identifier")

    def test_malformed_json_duplicate_decoded_keys_and_numeric_bounds(self):
        self.invalid(b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member")
        self.invalid(b'{"Private-Malformed":',"malformed_json")
        self.invalid(b'"\xff"',"malformed_json")
        for literal in (b'1.0',b'1e0',b'NaN',b'Infinity'):
            self.invalid(b'{"schema_version":'+literal+b'}',"noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*100000+b'}',"integer_literal_limit")
        self.invalid(b'['*30+b'0'+b']'*30,"input_structure_limit")
        self.invalid(b'x'*(audit.MAX_BYTES+1),"input_byte_limit")

    def test_axis_and_product_caps_before_expansion(self):
        raw=manifest();raw["universe"]["route"]=["r"+str(i) for i in range(513)]
        self.invalid(raw,"axis_value_count_limit")
        raw=manifest();raw["universe"]["role"]=["r"+str(i) for i in range(65)]
        self.invalid(raw,"axis_value_count_limit")
        raw=manifest()
        for axis,n in (("route",501),("role",5),("device",2),("locale",2),("state",2)):
            raw["universe"][axis]=[axis+str(i) for i in range(n)]
        self.invalid(raw,"universe_cell_limit")

    def test_matrix_and_capture_record_count_limits(self):
        raw=manifest();raw["matrix"]["cells"]=[{}]*(audit.MAX_CELLS+1)
        self.invalid(raw,"matrix_cell_count_limit")
        raw=manifest();raw["observations"]["cells"]=[{}]*(audit.MAX_CELLS+1)
        self.invalid(raw,"capture_cell_count_limit")

    def test_actual_cli_deterministic_and_no_private_ids(self):
        args=[sys.executable,"-I","-B","-S",str(DIRECTORY/"route_coverage.py")]
        wire=json.dumps(manifest()).encode()
        a=subprocess.run(args,input=wire,capture_output=True,timeout=10)
        b=subprocess.run(args,input=wire,capture_output=True,timeout=10)
        self.assertEqual((a.returncode,b.returncode),(0,0));self.assertEqual(a.stdout,b.stdout)
        self.assertEqual(a.stderr+b.stderr,b"");self.assertNotIn(b"Private-",a.stdout)
        c=subprocess.run(args,input=b'{"Private-Marker":',capture_output=True,timeout=10)
        self.assertEqual(c.returncode,1);self.assertNotIn(b"Private-",c.stdout+c.stderr)
        d=subprocess.run([*args,"Private-Arg"],capture_output=True,timeout=10)
        self.assertEqual(d.returncode,2);self.assertNotIn(b"Private-",d.stdout+d.stderr)


if __name__ == "__main__":
    unittest.main()
