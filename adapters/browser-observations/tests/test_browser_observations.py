"""Tests for supplied browser observation declarations, no actual browser."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DIRECTORY))
import browser_observations as audit


def network_policy(default="success_or_redirect", targets=None):
    return {"default_response": default, "targets": [] if targets is None else targets}


def target(identity, statuses, allow_error=False):
    return {"target_id": identity, "allowed_statuses": statuses,
            "allow_network_error": allow_error}


def expected(route="Private-Route-A", state="Private-State-B", occurrence=1,
             required=True):
    return {"route_id": route, "state_id": state, "occurrence": occurrence,
            "required": required,
            "policy": {"console_errors": [], "page_errors": [],
                       "http_requests": network_policy(), "links": network_policy("success_only")}}


def captured(case):
    return {"route_id": case["route_id"], "state_id": case["state_id"],
            "occurrence": case["occurrence"], "capture": "recorded",
            "categories": {category: {"completeness": "complete", "events": []}
                           for category in audit.CATEGORIES}}


def error(identity=None):
    return {"event_id": identity, "message": "Private-Console-X\nPrivate-Path-Y"}


def response(status, identity="Private-Target-R"):
    return {"target_id": identity, "url": "https://fixture.invalid/Private-Target-URL",
            "outcome": "response", "status_code": status}


def failure(identity="Private-Target-R"):
    return {"target_id": identity, "url": None, "outcome": "network_error", "status_code": None}


def unknown_outcome():
    return {"target_id": None, "url": None, "outcome": "unknown", "status_code": None}


def manifest(cases=None, observations=None):
    if cases is None:
        cases = [expected()]
    if observations is None:
        observations = [captured(case) for case in cases]
    return {"schema_version": 1, "source": "synthetic", "expected": cases,
            "observations": observations}


def group(raw, category):
    return raw["observations"][0]["categories"][category]


def policy(raw, category):
    return raw["expected"][0]["policy"][category]


def fixture(name):
    return json.loads((DIRECTORY / "fixtures" / (name + ".json")).read_text())


class EvaluationTests(unittest.TestCase):
    def evaluate(self, raw):
        code, result = audit.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code, 0)
        self.assertEqual(result["verification"], "unverified_input")
        self.assertEqual(result["gate"], "indeterminate")
        self.assertEqual(result["input_status"], "evaluated")
        self.assertEqual(sum(result["case_counts"].values()), result["expected_count"])
        self.assertEqual(sum(result["finding_counts"].values()),
                         result["issue_count"] + result["unknown_count"] + result["information_count"])
        self.assertEqual(result["omitted_detail_count"],
                         sum(result["finding_counts"].values()) - len(result["details"]))
        return result

    def test_positive_fixture_all_declared_occurrences(self):
        result = self.evaluate(fixture("positive"))
        self.assertEqual((result["expected_count"], result["required_count"]), (3, 2))
        self.assertEqual((result["declared_complete_capture_count"],result["declared_recorded_count"]), (3,3))
        self.assertEqual((result["verdict"], result["required_verdict"], result["evaluation"]),
                         ("pass", "pass", "complete"))
        self.assertEqual(result["event_counts"],
                         {"normal": 3, "expected": 5, "unexpected": 0, "unknown": 0})
        self.assertEqual(result["information_count"], 5)
        self.assertEqual(result["finding_counts"]["expected_http_status"], 1)
        self.assertEqual(result["finding_counts"]["expected_link_status"], 1)

    def test_negative_fixture_keeps_known_errors_even_when_unknown(self):
        result = self.evaluate(fixture("negative"))
        self.assertEqual((result["verdict"], result["required_verdict"]), ("fail", "fail"))
        self.assertEqual(result["evaluation"], "partial")
        self.assertEqual(result["case_counts"]["fail"], 2)
        self.assertEqual(result["required_issue_count"], 5)
        self.assertEqual(result["issue_count"], 6)
        self.assertEqual(result["finding_counts"]["unexpected_link_status"], 2)
        self.assertEqual(result["finding_counts"]["event_policy_unknown"], 1)

    def test_incomplete_fixture_does_not_infer_zero_errors(self):
        result = self.evaluate(fixture("incomplete"))
        self.assertEqual(result["evaluation"], "partial")
        self.assertEqual((result["verdict"], result["required_verdict"]), ("indeterminate", "indeterminate"))
        self.assertEqual((result["declared_complete_capture_count"], result["declared_recorded_count"]), (0, 1))
        for code in ("case_missing","case_blocked","case_not_run","event_interim_status",
                     "event_status_unknown","event_outcome_unknown","category_policy_unknown"):
            self.assertEqual(result["finding_counts"][code],1)

    def test_missing_observation_and_required_advisory_split(self):
        case1,case2=expected(),expected(occurrence=2,required=False)
        result=self.evaluate(manifest([case1,case2],[captured(case1)]))
        self.assertEqual(result["verdict"],"indeterminate")
        self.assertEqual(result["required_verdict"],"pass")
        self.assertEqual(result["case_counts"],{"pass":1,"fail":0,"indeterminate":1})

    def test_advisory_failure_visible(self):
        raw=manifest([expected(),expected(occurrence=2,required=False)])
        raw["observations"][1]["categories"]["links"]["events"]=[response(404)]
        result=self.evaluate(raw)
        self.assertEqual((result["verdict"],result["required_verdict"]),("fail","pass"))
        self.assertEqual(result["required_issue_count"],0)
        self.assertEqual(result["issue_count"],1)

    def test_expected_and_unexpected_error_exact_identity(self):
        raw=manifest()
        raw["expected"][0]["policy"]["console_errors"]=["Exact-A"]
        raw["expected"][0]["policy"]["page_errors"]=[]
        group(raw,"console_errors")["events"]=[error("Exact-A"),error("exact-A"),error()]
        group(raw,"page_errors")["events"]=[error()]
        r=self.evaluate(raw)
        self.assertEqual(r["event_counts"],{"normal":0,"expected":1,"unexpected":2,"unknown":1})
        self.assertEqual(r["finding_counts"]["event_identity_unknown"],1)
        self.assertEqual(r["finding_counts"]["unexpected_page_error"],1)

    def test_unknown_policy_even_with_no_events(self):
        raw=manifest()
        raw["expected"][0]["policy"]["console_errors"]=None
        raw["expected"][0]["policy"]["links"]=None
        r=self.evaluate(raw)
        self.assertEqual(r["finding_counts"]["category_policy_unknown"],2)
        self.assertEqual(r["verdict"],"indeterminate")
        self.assertEqual(r["declared_complete_capture_count"],1)

    def test_allowlist_does_not_require_allowed_error_to_occur(self):
        raw=manifest()
        raw["expected"][0]["policy"]["console_errors"]=["Allowed-Error"]
        policy(raw,"links")["targets"]=[target("Allowed-404",[404])]
        r=self.evaluate(raw)
        self.assertEqual(r["verdict"],"pass")
        self.assertEqual(r["event_counts"]["expected"],0)

    def test_exact_target_override_replaces_default_and_case_sensitive(self):
        raw=manifest()
        policy(raw,"http_requests")["targets"]=[target("Strict-Target",[401])]
        group(raw,"http_requests")["events"]=[response(401,"Strict-Target"),
             response(200,"Strict-Target"),response(401,"strict-Target"),
             response(200,"strict-Target"),response(302,"Strict-Target")]
        r=self.evaluate(raw)
        self.assertEqual(r["event_counts"],{"normal":1,"expected":1,"unexpected":3,"unknown":0})
        self.assertEqual(r["finding_counts"]["unexpected_http_status"],3)

    def test_default_redirect_policy_different_by_category(self):
        raw=manifest()
        group(raw,"http_requests")["events"]=[response(200),response(301),response(399),response(400)]
        group(raw,"links")["events"]=[response(200),response(299),response(300),response(404)]
        r=self.evaluate(raw)
        self.assertEqual(r["event_counts"],{"normal":5,"expected":0,"unexpected":3,"unknown":0})
        self.assertEqual(r["finding_counts"]["unexpected_link_status"],2)

    def test_deny_unlisted_and_unknown_default_are_distinct(self):
        raw=manifest()
        raw["expected"][0]["policy"]["http_requests"]=network_policy("deny_unlisted",[target("Listed",[204])])
        raw["expected"][0]["policy"]["links"]=network_policy(None,[target("Listed",[204])])
        group(raw,"http_requests")["events"]=[response(204,"Listed"),response(200,"Unlisted")]
        group(raw,"links")["events"]=[response(204,"Listed"),response(404,"Unlisted")]
        r=self.evaluate(raw)
        self.assertEqual(r["event_counts"],{"normal":2,"expected":0,"unexpected":1,"unknown":1})
        self.assertEqual(r["finding_counts"]["category_policy_unknown"],1)
        self.assertEqual(r["evaluation"],"partial")

    def test_unknown_target_does_not_apply_default_when_override_exists(self):
        raw=manifest()
        policy(raw,"http_requests")["targets"]=[target("Listed",[401])]
        group(raw,"http_requests")["events"]=[response(200,None),response(401,None),failure(None)]
        group(raw,"links")["events"]=[response(200,None),response(404,None)]
        r=self.evaluate(raw)
        self.assertEqual(r["finding_counts"]["event_identity_unknown"],3)
        self.assertEqual(r["event_counts"],{"normal":1,"expected":0,"unexpected":1,"unknown":3})

    def test_expected_network_error_only_allowed_exact_target(self):
        raw=manifest()
        policy(raw,"http_requests")["targets"]=[target("Offline",[],True)]
        policy(raw,"links")["targets"]=[target("Offline",[],False)]
        group(raw,"http_requests")["events"]=[failure("Offline"),failure("Other"),response(200,"Offline")]
        group(raw,"links")["events"]=[failure("Offline")]
        r=self.evaluate(raw)
        self.assertEqual(r["finding_counts"]["expected_http_network_error"],1)
        self.assertEqual(r["finding_counts"]["unexpected_http_network_error"],1)
        self.assertEqual(r["finding_counts"]["unexpected_link_network_error"],1)
        self.assertEqual(r["finding_counts"]["unexpected_http_status"],1)

    def test_incomplete_capture_retains_event_issues(self):
        raw=manifest()
        group(raw,"http_requests").update(completeness="partial",events=[response(500)])
        group(raw,"links").update(completeness="unknown",events=None)
        r=self.evaluate(raw)
        self.assertEqual((r["issue_count"], r["unknown_count"]), (1,2))
        self.assertEqual((r["verdict"],r["evaluation"]),("fail","partial"))

    def test_interim_response_and_unavailable_status_never_success(self):
        raw=manifest()
        group(raw,"http_requests")["events"]=[response(100),response(199),response(None),unknown_outcome()]
        r=self.evaluate(raw)
        self.assertEqual(r["event_counts"]["unknown"],4)
        self.assertEqual(r["finding_counts"]["event_interim_status"],2)
        self.assertEqual(r["finding_counts"]["event_status_unknown"],1)
        self.assertEqual(r["finding_counts"]["event_outcome_unknown"],1)
        self.assertEqual(r["verdict"],"indeterminate")

    def test_duplicate_events_repeat_ordinal_not_deduplicated(self):
        raw=manifest()
        group(raw,"page_errors")["events"]=[error("Repeated"),error("Repeated")]
        r=self.evaluate(raw)
        self.assertEqual(r["issue_count"],2)
        self.assertEqual([x["event"] for x in r["details"]],[1,2])

    def test_source_annotation_and_ordinal_privacy(self):
        raw=manifest()
        raw["source"]="recorded_declaration"
        group(raw,"console_errors")["events"]=[error("Private-Error-ID")]
        group(raw,"links")["events"]=[response(404)]
        r=self.evaluate(raw)
        self.assertEqual(r["source"],"recorded_declaration")
        output=audit.encode(r)
        self.assertNotIn(b"Private-",output)
        self.assertNotIn(b"fixture.invalid",output)
        self.assertEqual([x["case"] for x in r["details"]],[1,1])
        self.assertEqual(r["details"][1]["status_code"],404)

    def test_capped_details_preserve_exact_total_and_events(self):
        raw=manifest()
        group(raw,"page_errors")["events"]=[error()]*1024
        group(raw,"links")["events"]=[response(404)]*1024
        r=self.evaluate(raw)
        self.assertEqual(r["issue_count"],2048)
        self.assertEqual(r["event_counts"]["unexpected"],2048)
        self.assertEqual(len(r["details"]),1000)
        self.assertEqual(r["omitted_detail_count"],1048)


class InvalidTests(unittest.TestCase):
    def invalid(self, raw, expected_reason):
        data=raw if isinstance(raw,bytes) else json.dumps(raw).encode()
        code,r=audit.evaluate_bytes(data)
        self.assertEqual(code,1)
        self.assertEqual(r["reason_code"],expected_reason)
        self.assertEqual(r["verdict"],"indeterminate")
        self.assertEqual(r["gate"],"indeterminate")
        self.assertNotIn(b"Private-",audit.encode(r))

    def test_duplicate_expected_observation_unknown_and_required_case(self):
        raw=manifest();raw["expected"].append(copy.deepcopy(raw["expected"][0]))
        self.invalid(raw,"duplicate_expected_case")
        raw=manifest();raw["observations"].append(copy.deepcopy(raw["observations"][0]))
        self.invalid(raw,"duplicate_observation_case")
        raw=manifest();raw["observations"][0]["occurrence"]=2
        self.invalid(raw,"unexpected_observation_case")
        self.invalid(manifest([expected(required=False)]),"required_case_missing")
        self.invalid(manifest([],[]),"required_case_missing")

    def test_fields_schema_numeric_and_identifier_types(self):
        raw=manifest();raw["extra"]="Private-Marker";self.invalid(raw,"invalid_manifest_fields")
        for version in (True,2,"1"):
            raw=manifest();raw["schema_version"]=version;self.invalid(raw,"unsupported_schema_version")
        raw=manifest();raw["expected"][0]["occurrence"]=True;self.invalid(raw,"occurrence_outside_contract")
        raw=manifest();raw["expected"][0]["required"]=1;self.invalid(raw,"invalid_required")
        raw=manifest();raw["expected"][0]["route_id"]="../Private-Route";self.invalid(raw,"invalid_identifier")
        raw=manifest();raw["expected"][0]["occurrence"]=513;self.invalid(raw,"occurrence_outside_contract")
        raw=manifest();raw["source"]="Private-Source";self.invalid(raw,"unsupported_source")

    def test_duplicate_members_and_malformed_json(self):
        self.invalid(b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member")
        self.invalid(b'{"Private-Malformed":',"malformed_json")
        self.invalid(b'"\xff"',"malformed_json")
        for literal in (b'1.0',b'1e0',b'NaN',b'Infinity'):
            self.invalid(b'{"schema_version":'+literal+b'}',"noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*5000+b'}',"integer_literal_limit")
        self.invalid(b'['*30+b'0'+b']'*30,"input_structure_limit")
        self.invalid(b'x'*(audit.MAX_BYTES+1),"input_byte_limit")

    def test_policy_shape_and_duplicates(self):
        raw=manifest();policy(raw,"console_errors").extend(["Same","Same"]);self.invalid(raw,"duplicate_policy_rule")
        raw=manifest();policy(raw,"http_requests")["targets"]=[target("Same",[200]),target("Same",[401])];self.invalid(raw,"duplicate_policy_rule")
        raw=manifest();policy(raw,"http_requests")["targets"]=[target("Same",[200,200])];self.invalid(raw,"duplicate_allowed_status")
        raw=manifest();policy(raw,"http_requests")["targets"]=[target("Same",[103])];self.invalid(raw,"invalid_allowed_status")
        raw=manifest();policy(raw,"http_requests")["targets"]=[target("Same",[True])];self.invalid(raw,"invalid_allowed_status")
        raw=manifest();policy(raw,"http_requests")["targets"]=[target("Same",[200],1)];self.invalid(raw,"invalid_network_error_policy")
        raw=manifest();policy(raw,"http_requests")["default_response"]="Private-Unknown";self.invalid(raw,"invalid_default_response_policy")
        raw=manifest();raw["expected"][0]["policy"]["console_errors"]={"Private-Policy":"unknown"};self.invalid(raw,"policy_rule_count_limit")

    def test_invalid_capture_combinations(self):
        raw=manifest();raw["observations"][0]["capture"]="blocked";self.invalid(raw,"uncaptured_case_has_events")
        raw=manifest();raw["observations"][0]["capture"]="recorded";raw["observations"][0]["categories"]=None;self.invalid(raw,"invalid_capture_categories")
        raw=manifest();group(raw,"links")["events"]=None;self.invalid(raw,"complete_capture_without_events")

    def test_event_shape_and_raw_annotation_bounds(self):
        raw=manifest();group(raw,"console_errors")["events"]=[{"message":"Private-X"}];self.invalid(raw,"invalid_error_event_fields")
        raw=manifest();bad=error();bad["message"]="\ud800";group(raw,"page_errors")["events"]=[bad];self.invalid(raw,"invalid_raw_annotation")
        raw=manifest();bad=error();bad["message"]="\0";group(raw,"page_errors")["events"]=[bad];self.invalid(raw,"invalid_raw_annotation")
        raw=manifest();bad=response(200);bad["url"]="x"*2049;group(raw,"links")["events"]=[bad];self.invalid(raw,"invalid_raw_annotation")
        raw=manifest();group(raw,"http_requests")["events"]=[response(True)];self.invalid(raw,"invalid_observed_status")
        raw=manifest();group(raw,"http_requests")["events"]=[response(600)];self.invalid(raw,"invalid_observed_status")
        raw=manifest();bad=failure();bad["status_code"]=503;group(raw,"links")["events"]=[bad];self.invalid(raw,"status_without_response")

    def test_case_policy_and_per_category_caps(self):
        raw=manifest();raw["expected"]=[{}]*(audit.MAX_CASES+1);self.invalid(raw,"expected_count_limit")
        raw=manifest();raw["observations"]=[{}]*(audit.MAX_CASES+1);self.invalid(raw,"observation_count_limit")
        raw=manifest();group(raw,"page_errors")["events"]=[{}]*(audit.MAX_EVENTS_PER_CATEGORY+1);self.invalid(raw,"event_count_limit")
        raw=manifest();raw["expected"][0]["policy"]["console_errors"]=["x"]*(audit.MAX_RULES_PER_CATEGORY+1);self.invalid(raw,"policy_rule_count_limit")

    def test_total_event_and_policy_limits_are_enforced(self):
        cases=[expected(occurrence=i+1) for i in range(21)]
        raw=manifest(cases)
        for ob in raw["observations"]:
            ob["categories"]["console_errors"]["events"]=[{"event_id":None,"message":None}]*1024
        self.assertLess(len(json.dumps(raw).encode()),audit.MAX_BYTES)
        self.invalid(raw,"total_event_count_limit")
        raw=manifest()
        policy(raw,"http_requests")["targets"]=[target("Target-"+str(i),list(range(200,600))) for i in range(50)]
        self.invalid(raw,"total_policy_rule_limit")

    def test_actual_cli_status_and_privacy(self):
        args=[sys.executable,"-I","-B","-S",str(DIRECTORY/"browser_observations.py")]
        wire=(DIRECTORY/"fixtures"/"negative.json").read_bytes()
        a=subprocess.run(args,input=wire,capture_output=True,timeout=10)
        b=subprocess.run(args,input=wire,capture_output=True,timeout=10)
        self.assertEqual((a.returncode,b.returncode),(0,0))
        self.assertEqual(a.stdout,b.stdout)
        self.assertEqual(a.stderr+b.stderr,b"")
        self.assertNotIn(b"PRIVATE-",a.stdout)
        self.assertNotIn(b"private-marker",a.stdout)
        c=subprocess.run(args,input=b'{"Private-input":',capture_output=True,timeout=10)
        self.assertEqual(c.returncode,1);self.assertNotIn(b"Private-input",c.stdout+c.stderr)
        d=subprocess.run([*args,"Private-argument"],capture_output=True,timeout=10)
        self.assertEqual(d.returncode,2);self.assertNotIn(b"Private-argument",d.stdout+d.stderr)


if __name__ == "__main__":
    unittest.main()
