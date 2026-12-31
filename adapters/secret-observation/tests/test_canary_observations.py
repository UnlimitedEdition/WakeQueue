"""Fictional reserved markers only: no provider secrets or real source scanning."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import canary_observations as app

RESTRICTED_A = "WQ-FICT-CANARY-000000000001"
PUBLIC_B = "WQ-FICT-CANARY-000000000002"
RESTRICTED_C = "WQ-FICT-CANARY-000000000003"
UNKNOWN_TYPE_D = "WQ-FICT-CANARY-000000000004"
UNLISTED = "WQ-FICT-CANARY-000000000005"
MARKER = "private-fictional-control"


def canary(id="demo-a", token=RESTRICTED_A, kind="restricted_canary"):
    return {"id": id, "token": token, "kind": kind}


def surface(id="demo-surface", kind="client_bundle", required=True):
    return {"id": id, "kind": kind, "required": required}


def observation(id="demo-surface", capture="complete", tokens=None):
    return {"surface_id": id, "capture": capture, "tokens": tokens}


def catalog():
    return [canary(), canary("demo-b", PUBLIC_B, "public_canary"), canary("demo-c", RESTRICTED_C),
            canary("demo-d", UNKNOWN_TYPE_D, "unknown")]


def manifest(canaries=None, surfaces=None, observations=None):
    return {"schema_version": 1, "source_kind": "synthetic",
            "canaries": catalog() if canaries is None else canaries,
            "expected_surfaces": [surface()] if surfaces is None else surfaces,
            "observations": [observation(tokens=[RESTRICTED_A])] if observations is None else observations}


def encoded(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


class ObservationTests(unittest.TestCase):
    def evaluate(self, raw):
        before = copy.deepcopy(raw)
        code, result = app.evaluate_bytes(encoded(raw))
        self.assertEqual(code, 0)
        self.assertEqual(raw, before)
        self.assertEqual(result["input_status"], "evaluated")
        self.assertEqual(result["source_kind"], "synthetic")
        self.assertEqual(result["gate"], "indeterminate")
        self.assertEqual(result["verification"], "offline_unverified_input")
        self.assertEqual(result["real_secret_scan"], "not_performed")
        self.assertEqual(result["actual_exposure_assessment"], "not_established")
        return result

    def row(self, kind="client_bundle", capture="complete", tokens=None):
        raw = manifest(surfaces=[surface(kind=kind)], observations=[observation(capture=capture,tokens=tokens)])
        return self.evaluate(raw)["surfaces"][0]

    def test_restricted_known_fictional_prohibited_surfaces(self):
        for kind in ("client_bundle", "repo_snapshot", "runtime_log"):
            row = self.row(kind, tokens=[RESTRICTED_A])
            self.assertEqual(row["status"], "fictional_violation_declared")
            self.assertFalse(row["coverage_uncertain"])
            self.assertEqual(row["occurrences"], [{"occurrence_ordinal":1,"canary_ordinal":1,"classification":"fictional_policy_violation"}])

    def test_public_markers_never_fictional_violation(self):
        for kind in app.SURFACE_KINDS:
            row = self.row(kind,tokens=[PUBLIC_B])
            self.assertEqual(row["occurrence_counts"]["declared_public_canary"], 1)
            self.assertEqual(row["occurrence_counts"]["fictional_policy_violation"], 0)
            expected = "indeterminate" if kind == "unknown" else "no_fictional_violation_listed"
            self.assertEqual(row["status"], expected)

    def test_private_fixture_canary_policy_not_actual_permission(self):
        row = self.row("private_fixture",tokens=[RESTRICTED_A, RESTRICTED_C, PUBLIC_B])
        self.assertEqual(row["status"], "no_fictional_violation_listed")
        self.assertEqual(row["occurrence_counts"]["declared_private_fixture_canary"], 2)
        self.assertEqual(row["occurrence_counts"]["declared_public_canary"], 1)

    def test_unlisted_and_unknown_declared_type_indeterminate(self):
        row = self.row(tokens=[UNLISTED, UNKNOWN_TYPE_D])
        self.assertEqual(row["status"], "indeterminate")
        self.assertTrue(row["coverage_uncertain"])
        self.assertEqual(row["occurrences"][0],{"occurrence_ordinal":1,"canary_ordinal":None,"classification":"unlisted_fictional_canary"})
        self.assertEqual(row["occurrences"][1]["classification"], "unknown_canary_type")

    def test_unknown_surface_kind_is_not_assessed_as_private(self):
        row = self.row("unknown", tokens=[RESTRICTED_A])
        self.assertEqual(row["status"], "indeterminate")
        self.assertEqual(row["occurrence_counts"]["unknown_surface_policy"], 1)
        self.assertTrue(row["coverage_uncertain"])

    def test_known_fictional_violation_retained_with_uncertainty(self):
        for capture in ("partial", "unknown", "complete"):
            row = self.row(capture=capture,tokens=[RESTRICTED_A,UNLISTED,UNKNOWN_TYPE_D])
            self.assertEqual(row["status"], "fictional_violation_declared")
            self.assertTrue(row["coverage_uncertain"])
            self.assertEqual(row["occurrence_counts"]["fictional_policy_violation"],1)

    def test_incomplete_capture_never_known_clear_even_if_empty(self):
        for capture, values in ((("partial", [])), (("partial", None)), (("unknown", [])), (("unknown", None)),
                                (("blocked", None)), (("not_run", None))):
            row = self.row(capture=capture,tokens=values)
            self.assertEqual(row["status"], "indeterminate")
            self.assertTrue(row["coverage_uncertain"])
            self.assertEqual(row["token_list_supplied"], values is not None)
            self.assertEqual(row["occurrence_count"], 0)

    def test_complete_empty_list_only_declared_no_listed_violation(self):
        result = self.evaluate(manifest([], [surface()], [observation(tokens=[])]))
        row = result["surfaces"][0]
        self.assertEqual(row["status"], "no_fictional_violation_listed")
        self.assertEqual(result["all_surfaces"]["coverage"],"complete_declaration")
        self.assertEqual(result["canary_catalog_count"],0)
        self.assertEqual(result["actual_exposure_assessment"], "not_established")
        self.assertEqual(result["real_secret_scan"], "not_performed")

    def test_missing_distinct_from_blocked_explicit_not_run(self):
        raw = manifest(surfaces=[surface("missing"),surface("blocked"),surface("skip")],
                       observations=[observation("blocked","blocked",None),observation("skip","not_run",None)])
        result = self.evaluate(raw)
        self.assertEqual([r["capture"] for r in result["surfaces"]],["missing","blocked","not_run"])
        self.assertEqual(result["all_surfaces"]["status"], "indeterminate")
        self.assertEqual(result["all_surfaces"]["capture_counts"]["missing"],1)
        self.assertEqual(result["all_surfaces"]["capture_counts"]["blocked"],1)
        self.assertEqual(result["all_surfaces"]["capture_counts"]["not_run"],1)

    def test_repeated_occurrences_and_distinct_controls_separate(self):
        raw = manifest(surfaces=[surface("client"),surface("log","runtime_log")],
                       observations=[observation("client",tokens=[RESTRICTED_A,RESTRICTED_A]),
                                     observation("log",tokens=[RESTRICTED_A,RESTRICTED_C])])
        result = self.evaluate(raw)
        self.assertEqual(result["all_surfaces"]["occurrence_counts"]["fictional_policy_violation"],4)
        self.assertEqual(result["all_surfaces"]["distinct_violation_control_count"],2)
        self.assertEqual([row["canary_ordinal"] for row in result["surfaces"][0]["occurrences"]],[1,1])
        self.assertEqual([row["occurrence_ordinal"] for row in result["surfaces"][0]["occurrences"]],[1,2])

    def test_optional_violation_visible_separate_from_required_result(self):
        raw = manifest(surfaces=[surface("required"),surface("advisory",required=False)],
                       observations=[observation("required",tokens=[]),observation("advisory",tokens=[RESTRICTED_A])])
        r = self.evaluate(raw)
        self.assertEqual(r["required_surfaces"]["status"],"no_fictional_violation_listed")
        self.assertEqual(r["all_surfaces"]["status"],"fictional_violation_declared")
        self.assertEqual(r["required_surfaces"]["distinct_violation_control_count"],0)
        self.assertEqual(r["all_surfaces"]["distinct_violation_control_count"],1)

    def test_no_required_surface_is_explicit(self):
        r = self.evaluate(manifest(surfaces=[surface(required=False)]))
        self.assertEqual(r["required_surfaces"]["status"], "no_required_surfaces_declared")
        self.assertEqual(r["required_surfaces"]["coverage"], "not_established")
        self.assertEqual(r["required_surfaces"]["surface_count"],0)
        self.assertEqual(r["all_surfaces"]["status"], "fictional_violation_declared")

    def test_observation_order_does_not_reassign_expected_or_canary_ordinals(self):
        raw = manifest(surfaces=[surface("one"),surface("two")],
                       observations=[observation("two",tokens=[RESTRICTED_C]),observation("one",tokens=[PUBLIC_B])])
        a = self.evaluate(raw);raw["observations"].reverse();b = self.evaluate(raw)
        self.assertEqual(a,b)
        self.assertEqual([r["surface_ordinal"] for r in b["surfaces"]],[1,2])
        self.assertEqual([r["occurrences"][0]["canary_ordinal"] for r in b["surfaces"]],[2,3])

    def test_fixture_and_count_reconciliation(self):
        raw = json.loads((ROOT/"fixtures/synthetic.json").read_bytes())
        r = self.evaluate(raw)
        self.assertEqual(r["canary_catalog_count"],4)
        a, required = r["all_surfaces"], r["required_surfaces"]
        self.assertEqual((a["surface_count"],required["surface_count"]),(10,7))
        self.assertEqual((a["occurrence_count"],required["occurrence_count"]),(10,8))
        self.assertEqual((a["distinct_violation_control_count"],required["distinct_violation_control_count"]),(2,2))
        expected = {"fictional_policy_violation":4,"declared_public_canary":2,
                    "declared_private_fixture_canary":1,"unknown_surface_policy":1,
                    "unknown_canary_type":1,"unlisted_fictional_canary":1}
        self.assertEqual(a["occurrence_counts"],expected)
        self.assertEqual(required["occurrence_counts"]["fictional_policy_violation"],3)
        self.assertEqual(a["coverage"], "partial_or_unknown_declaration")
        self.assertEqual(required["coverage"], "partial_or_unknown_declaration")
        for group in (a,required):
            self.assertEqual(sum(group["capture_counts"].values()),group["surface_count"])
            self.assertEqual(sum(group["surface_status_counts"].values()),group["surface_count"])
            self.assertEqual(sum(group["occurrence_counts"].values()),group["occurrence_count"])
        self.assertEqual(sum(r["canary_catalog_counts"].values()),r["canary_catalog_count"])

    def test_tokens_and_private_valid_identifiers_never_exported(self):
        raw = manifest([canary(MARKER)], [surface(MARKER)], [observation(MARKER,tokens=[RESTRICTED_A,UNLISTED])])
        output = app.encode(self.evaluate(raw)).decode()
        for value in (MARKER, RESTRICTED_A, UNLISTED, "WQ-FICT-CANARY-"):
            self.assertNotIn(value, output)


class InvalidTests(unittest.TestCase):
    def invalid(self, raw, reason):
        code, result = app.evaluate_bytes(raw if isinstance(raw,bytes) else encoded(raw))
        self.assertEqual(code,1)
        self.assertEqual(result["input_status"],"invalid")
        self.assertEqual(result["reason_code"],reason)
        self.assertEqual(result["gate"],"indeterminate")
        self.assertEqual(result["real_secret_scan"],"not_performed")
        self.assertNotIn("surfaces",result)
        for value in (MARKER, RESTRICTED_A, UNLISTED): self.assertNotIn(value,app.encode(result).decode())

    def test_only_reserved_fictional_tokens_accepted(self):
        for value in ("ordinary-not-a-fictional-control", "wq-fict-canary-000000000001", "WQ-FICT-CANARY-00000000001",
                      "WQ-FICT-CANARY-000000000001x", RESTRICTED_A+"\n", "WQ-FICT-CANARY-00000000000é", None, 1):
            self.invalid(manifest([canary(token=value)]), "invalid_fictional_canary")
            self.invalid(manifest(observations=[observation(tokens=[value])]), "invalid_fictional_canary")

    def test_duplicate_catalog_id_or_literal_rejects_even_type_conflict(self):
        self.invalid(manifest([canary(),canary(token=PUBLIC_B)]),"duplicate_canary_id")
        self.invalid(manifest([canary(),canary("other",RESTRICTED_A,"public_canary")]),"duplicate_fictional_canary")

    def test_duplicate_or_unexpected_surface_rejected(self):
        self.invalid(manifest(surfaces=[surface(),surface(kind="runtime_log")]),"duplicate_expected_surface")
        self.invalid(manifest(observations=[observation(tokens=[]),observation(tokens=[])]),"duplicate_observation_surface")
        self.invalid(manifest(observations=[observation("unknown-id",tokens=[])]),"unexpected_observation_surface")

    def test_complete_blocked_notrun_consistency(self):
        self.invalid(manifest(observations=[observation(tokens=None)]),"complete_capture_without_token_list")
        for capture in ("blocked","not_run"):
            for values in ([],[RESTRICTED_A]):
                self.invalid(manifest(observations=[observation(capture=capture,tokens=values)]),"uncaptured_surface_has_tokens")

    def test_unknown_raw_text_path_fields_not_accepted(self):
        raw=manifest();raw["observations"][0]["raw_log"]=MARKER
        self.invalid(raw,"invalid_observation_fields")
        raw=manifest();raw["canaries"][0]["path"]=MARKER
        self.invalid(raw,"invalid_canary_fields")
        raw=manifest();raw["expected_surfaces"][0]["file"]=MARKER
        self.invalid(raw,"invalid_expected_surface_fields")
        self.invalid(manifest(observations=[observation(tokens=MARKER)]),"surface_occurrence_count_limit")

    def test_strict_enum_version_and_identity_type_checks(self):
        raw=manifest();raw["source_kind"]=MARKER;self.invalid(raw,"unsupported_source_kind")
        raw=manifest();raw["schema_version"]=True;self.invalid(raw,"unsupported_version")
        self.invalid(manifest([canary(kind=MARKER)]),"invalid_canary_type")
        self.invalid(manifest(surfaces=[surface(kind=MARKER)]),"invalid_surface_kind")
        self.invalid(manifest(surfaces=[surface(required=1)]),"invalid_required_flag")
        self.invalid(manifest(observations=[observation(capture=MARKER)]),"invalid_capture_state")
        self.invalid(manifest(surfaces=[surface(id="../private")]),"invalid_surface_id")
        self.invalid(manifest([canary(id="a..b")]),"invalid_canary_id")

    def test_duplicate_json_encoded_equivalence_and_malformed(self):
        self.invalid(b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member")
        self.invalid(b'{"canaries":[{"id":"a","id":"b"}]}',"duplicate_json_member")
        self.invalid(b'{"'+MARKER.encode()+b'":',"malformed_json")
        self.invalid(b'"\xff"',"malformed_json")
        for value in ([], None, 1, MARKER): self.invalid(value,"invalid_manifest_fields")

    def test_numeric_and_structure_limits(self):
        for raw in (b'{"schema_version":1.0}',b'{"schema_version":NaN}',b'{"schema_version":1e0}'):
            self.invalid(raw,"noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*21+b'}',"integer_literal_limit")
        self.invalid(b'['*26+b'0'+b']'*26,"input_structure_limit")
        self.invalid(b'['+b'0,'*app.MAX_VALUES+b'0]',"input_structure_limit")
        self.invalid(b'x'*(app.MAX_INPUT_BYTES+1),"input_byte_limit")

    def test_count_caps(self):
        self.invalid(manifest([{}]*(app.MAX_CANARIES+1)),"canary_count_limit")
        self.invalid(manifest(surfaces=[]),"expected_surface_count_limit")
        self.invalid(manifest(surfaces=[{}]*(app.MAX_SURFACES+1)),"expected_surface_count_limit")
        self.invalid(manifest(observations=[{}]*(app.MAX_SURFACES+1)),"observation_count_limit")
        self.invalid(manifest(observations=[observation(tokens=[RESTRICTED_A]*(app.MAX_OCCURRENCES_PER_SURFACE+1))]),
                     "surface_occurrence_count_limit")

    def test_max_total_occurrences_and_output_bound(self):
        per=app.MAX_OCCURRENCES_PER_SURFACE;n,r=divmod(app.MAX_TOTAL_OCCURRENCES,per)
        surfaces=[surface(f"s-{i}") for i in range(n+1)]
        observations=[observation(f"s-{i}",tokens=[RESTRICTED_A]*per) for i in range(n)]+[observation(f"s-{n}",tokens=[RESTRICTED_A]*r)]
        raw=manifest(surfaces=surfaces,observations=observations)
        self.assertLess(len(encoded(raw)),app.MAX_INPUT_BYTES)
        code,result=app.evaluate_bytes(encoded(raw));self.assertEqual(code,0)
        self.assertEqual(result["all_surfaces"]["occurrence_count"],app.MAX_TOTAL_OCCURRENCES)
        self.assertEqual(result["all_surfaces"]["distinct_violation_control_count"],1)
        self.assertLess(len(app.encode(result)),app.MAX_OUTPUT_BYTES)
        observations[-1]["tokens"].append(RESTRICTED_A)
        self.invalid(raw,"total_occurrence_count_limit")

    def test_cli_deterministic_no_raw_marker_or_args(self):
        cmd=[sys.executable,"-I","-B","-S",str(ROOT/"canary_observations.py")]
        data=(ROOT/"fixtures/synthetic.json").read_bytes()
        a=subprocess.run(cmd,input=data,capture_output=True,timeout=5);b=subprocess.run(cmd,input=data,capture_output=True,timeout=5)
        self.assertEqual((a.returncode,b.returncode),(0,0));self.assertEqual(a.stdout,b.stdout);self.assertEqual(a.stderr+b.stderr,b"")
        for value in (RESTRICTED_A, PUBLIC_B, RESTRICTED_C, UNKNOWN_TYPE_D, UNLISTED): self.assertNotIn(value.encode(),a.stdout)
        bad=subprocess.run(cmd,input=b'{"'+MARKER.encode()+b'":',capture_output=True,timeout=5)
        self.assertEqual(bad.returncode,1);self.assertNotIn(MARKER.encode(),bad.stdout+bad.stderr)
        usage=subprocess.run(cmd+[MARKER],capture_output=True,timeout=5)
        self.assertEqual(usage.returncode,2);self.assertNotIn(MARKER.encode(),usage.stdout+usage.stderr)


if __name__ == "__main__":
    unittest.main()
