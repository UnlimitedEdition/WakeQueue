"""Bounded synthetic RGBA comparisons only; no screenshot or browser."""
from __future__ import annotations

import base64
import copy
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest
from unittest.mock import patch

DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DIRECTORY))
import rgba_compare as audit


def expected(name="Private-Case", w=2, h=2, required=True):
    return {"case_id": name, "required": required,
            "identity": {"route_id":"Private-Route", "state_id":"Private-State",
                         "config_id":"Private-Config", "viewport_width_css_px":390,
                         "viewport_height_css_px":844, "grid_width_px":w, "grid_height_px":h},
            "threshold": {"channel_tolerance":0, "max_changed_ppm":0,
                          "max_masked_ppm":0, "max_absolute_channel_delta":None},
            "masks":[]}


def capture(case, raw=None, **identity):
    meta = {**case["identity"], **identity}
    if raw is None:
        raw = b"\x00" * (meta["grid_width_px"] * meta["grid_height_px"] * 4)
    return {"capture":"recorded","identity":meta,
            "rgba_base64":base64.b64encode(raw).decode("ascii")}


def uncaptured(status):
    return {"capture":status,"identity":None,"rgba_base64":None}


def observation(case, baseline, candidate):
    return {"case_id":case["case_id"],"baseline":baseline,"candidate":candidate}


def rect(x,y,w,h):
    return {"x":x,"y":y,"width":w,"height":h}


def manifest(cases=None, observations=None):
    if cases is None:
        cases=[expected()]
    if observations is None:
        observations=[observation(c,capture(c),capture(c)) for c in cases]
    return {"schema_version":1,"source":"synthetic","expected":cases,"observations":observations}


def fixture(name):
    return json.loads((DIRECTORY/"fixtures"/(name+".json")).read_text())


class EvaluationTests(unittest.TestCase):
    def evaluate(self, raw):
        code,r=audit.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code,0)
        self.assertEqual(r["input_status"],"evaluated")
        self.assertEqual(r["gate"],"indeterminate")
        self.assertEqual(r["verification"],"unverified_input")
        self.assertEqual(sum(r["case_counts"].values()),r["expected_count"])
        self.assertEqual(sum(r["finding_counts"].values()),r["issue_count"]+r["unknown_count"])
        self.assertEqual(r["compared_count"],sum(c["comparison"] is not None for c in r["cases"]))
        return r

    def single(self, case, baseline, candidate):
        return self.evaluate(manifest([case],[observation(case,baseline,candidate)]))["cases"][0]

    def test_equal_and_positive_fraction_threshold_fixture(self):
        r=self.evaluate(fixture("positive"))
        self.assertEqual((r["expected_count"],r["compared_count"],r["issue_count"],r["unknown_count"]),(2,2,0,0))
        self.assertEqual((r["verdict"],r["required_verdict"],r["evaluation"]),("pass","pass","complete"))
        other=r["cases"][1]
        self.assertEqual(other["masked_pixels"],1)
        self.assertEqual(other["comparison"],{"comparable_pixels":5,"changed_pixels":1,
            "changed_fraction_ppm_floor":200000,"max_absolute_channel_delta":3,"max_channel_deltas_rgba":[3,0,0,0]})

    def test_negative_fixture_alpha_and_union_masks(self):
        r=self.evaluate(fixture("negative"))
        self.assertEqual((r["verdict"],r["required_verdict"],r["evaluation"]),("fail","fail","complete"))
        self.assertEqual((r["issue_count"],r["required_issue_count"],r["unknown_count"]),(3,2,0))
        first,second=r["cases"]
        self.assertEqual(first["comparison"]["max_channel_deltas_rgba"],[3,0,0,255])
        self.assertEqual(second["masked_pixels"],3)
        self.assertEqual(second["comparison"]["comparable_pixels"],3)

    def test_incomplete_fixture_no_fake_zero_difference(self):
        r=self.evaluate(fixture("incomplete"))
        self.assertEqual((r["compared_count"],r["issue_count"],r["unknown_count"]),(0,0,6))
        self.assertEqual((r["verdict"],r["required_verdict"],r["evaluation"]),("indeterminate","indeterminate","partial"))
        self.assertTrue(all(c["comparison"] is None for c in r["cases"]))
        for code in ("no_comparable_pixels","candidate_identity_mismatch","baseline_missing","candidate_missing",
                     "baseline_blocked","candidate_not_run"):
            self.assertEqual(r["finding_counts"][code],1)

    def test_exact_fraction_boundary_floor_does_not_affect_verdict(self):
        c=expected(w=3,h=1)
        b=bytes(12);a=bytes([1])+bytes(11)
        c["threshold"]["max_changed_ppm"]=333333
        r=self.single(c,capture(c,b),capture(c,a))
        self.assertEqual(r["comparison"]["changed_fraction_ppm_floor"],333333)
        self.assertEqual(r["findings"],["changed_fraction_exceeds_threshold"])
        c["threshold"]["max_changed_ppm"]=333334
        self.assertEqual(self.single(c,capture(c,b),capture(c,a))["verdict"],"pass")
        c=expected(w=2,h=1);c["threshold"]["max_changed_ppm"]=500000
        self.assertEqual(self.single(c,capture(c),capture(c,bytes([1])+bytes(7)))["verdict"],"pass")

    def test_channel_tolerance_and_max_threshold_independent(self):
        c=expected(w=1,h=1)
        c["threshold"].update(channel_tolerance=5,max_absolute_channel_delta=4)
        r=self.single(c,capture(c,bytes([10,0,0,0])),capture(c,bytes([5,0,0,0])))
        self.assertEqual(r["comparison"]["changed_pixels"],0)
        self.assertEqual(r["findings"],["maximum_absolute_delta_exceeds_threshold"])
        c["threshold"]["max_absolute_channel_delta"]=5
        self.assertEqual(self.single(c,capture(c,bytes([10,0,0,0])),capture(c,bytes([5,0,0,0])))["verdict"],"pass")

    def test_raw_invisible_rgb_and_alpha_are_compared(self):
        c=expected(w=2,h=1)
        r=self.single(c,capture(c,bytes([255,0,0,0,0,5,0,1])),
                      capture(c,bytes([0,255,0,0,0,5,255,254])))
        self.assertEqual(r["comparison"]["changed_pixels"],2)
        self.assertEqual(r["comparison"]["max_channel_deltas_rgba"],[255,255,255,253])

    def test_mask_union_overlap_and_row_coordinates(self):
        c=expected(w=3,h=3)
        c["masks"]=[rect(0,0,2,2),rect(1,1,2,2)]
        c["threshold"]["max_masked_ppm"]=777778
        a=bytearray(36)
        # Union excludes seven positions, but not top-right nor bottom-left.
        for i in (0,1,3,4,5,7,8): a[i*4]=255
        r=self.single(c,capture(c),capture(c,a))
        self.assertEqual((r["masked_pixels"],r["unmasked_grid_pixels"]),(7,2))
        self.assertEqual(r["comparison"]["max_absolute_channel_delta"],0)
        self.assertEqual(r["verdict"],"pass")
        c["threshold"]["max_masked_ppm"]=777777
        r=self.single(c,capture(c),capture(c,a))
        self.assertEqual(r["masked_fraction_ppm_floor"],777777)
        self.assertEqual(r["findings"],["mask_fraction_exceeds_threshold"])
        a[2*4]=1
        r=self.single(c,capture(c),capture(c,a))
        self.assertEqual(r["comparison"]["changed_pixels"],1)
        self.assertEqual(r["comparison"]["changed_fraction_ppm_floor"],500000)

    def test_all_masked_unknown_even_allowed_or_policy_violation(self):
        c=expected(w=1,h=1);c["masks"]=[rect(0,0,1,1)]
        c["threshold"]["max_masked_ppm"]=1000000
        r=self.single(c,capture(c),capture(c))
        self.assertEqual(r["verdict"],"indeterminate")
        self.assertIsNone(r["comparison"])
        self.assertEqual(r["findings"],["no_comparable_pixels"])
        c["threshold"]["max_masked_ppm"]=999999
        r=self.single(c,capture(c),capture(c))
        self.assertEqual(r["verdict"],"fail")
        self.assertEqual(r["unknown_count"],1)
        self.assertIsNone(r["comparison"])

    def test_known_mask_policy_issue_with_both_captures_missing(self):
        c=expected();c["masks"]=[rect(0,0,1,1)]
        r=self.evaluate(manifest([c],[]))
        self.assertEqual((r["verdict"],r["evaluation"]),("fail","partial"))
        self.assertEqual(r["issue_count"],1)
        self.assertEqual(r["unknown_count"],2)
        self.assertIsNone(r["cases"][0]["comparison"])

    def test_identity_mismatch_each_field_and_both_equal_wrong(self):
        c=expected()
        mismatches={"route_id":"Private-OtherRoute","state_id":"Private-OtherState",
                    "config_id":"Private-OtherConfig","viewport_width_css_px":391,
                    "viewport_height_css_px":845,"grid_width_px":1,"grid_height_px":1}
        for field,value in mismatches.items():
            with self.subTest(field=field):
                same_wrong=capture(c,**{field:value})
                r=self.single(c,same_wrong,same_wrong)
                self.assertEqual(r["verdict"],"indeterminate")
                self.assertIsNone(r["comparison"])
                self.assertEqual(r["capture"]["baseline"]["mismatch_fields"],[field])
                self.assertEqual(r["capture"]["candidate"]["mismatch_fields"],[field])
                self.assertEqual(r["unknown_count"],2)

    def test_missing_side_and_expected_required_advisory_split(self):
        a,b=expected(),expected("Private-Advisory",required=False)
        r=self.evaluate(manifest([a,b],[observation(a,capture(a),capture(a)),
            observation(b,capture(b),None)]))
        self.assertEqual((r["verdict"],r["required_verdict"]),("indeterminate","pass"))
        r=self.evaluate(manifest([a,b],[observation(a,capture(a),capture(a)),
            observation(b,capture(b),capture(b,bytes([1])+bytes(15)))]))
        self.assertEqual((r["verdict"],r["required_verdict"]),("fail","pass"))

    def test_permissive_thresholds_are_only_declared_policy(self):
        c=expected(w=1,h=1);c["threshold"].update(channel_tolerance=255,max_changed_ppm=1000000)
        r=self.single(c,capture(c),capture(c,b"\xff"*4))
        self.assertEqual(r["comparison"]["changed_pixels"],0)
        self.assertEqual(r["comparison"]["max_absolute_channel_delta"],255)
        self.assertEqual(r["verdict"],"pass")

    def test_actual_ppm_and_delta_against_independent_small_grid_oracle(self):
        rng=random.Random(20261231)
        for n in range(100):
            w,h=rng.randrange(1,7),rng.randrange(1,7)
            c=expected(w=w,h=h)
            excluded=set()
            for _ in range(5):
                x,y=rng.randrange(w),rng.randrange(h)
                spanx,spany=rng.randrange(1,w-x+1),rng.randrange(1,h-y+1)
                rectangle=rect(x,y,spanx,spany)
                if rectangle in c["masks"]:continue
                c["masks"].append(rectangle)
                excluded.update((xx,yy) for xx in range(x,x+spanx) for yy in range(y,y+spany))
            threshold=c["threshold"]
            threshold.update(channel_tolerance=rng.randrange(256),
                             max_changed_ppm=rng.randrange(1000001),
                             max_masked_ppm=rng.randrange(1000001),
                             max_absolute_channel_delta=rng.choice([None,rng.randrange(256)]))
            # Independent lists of pixel tuples, then serialize only for wire.
            p=[tuple(rng.randrange(256) for _ in range(4)) for __ in range(w*h)]
            q=[tuple(rng.randrange(256) for _ in range(4)) for __ in range(w*h)]
            r=self.single(c,capture(c,bytes(v for px in p for v in px)),
                          capture(c,bytes(v for px in q for v in px)))
            self.assertEqual(r["masked_pixels"],len(excluded),n)
            distances=[tuple(abs(a-b) for a,b in zip(p[y*w+x],q[y*w+x]))
                       for y in range(h) for x in range(w) if (x,y) not in excluded]
            if not distances:
                self.assertIsNone(r["comparison"]);continue
            changed=sum(max(d)>threshold["channel_tolerance"] for d in distances)
            maxima=[max(v[i] for v in distances) for i in range(4)]
            self.assertEqual(r["comparison"]["changed_pixels"],changed)
            self.assertEqual(r["comparison"]["max_channel_deltas_rgba"],maxima)
            issues=int(len(excluded)*1000000>threshold["max_masked_ppm"]*w*h)
            issues+=int(changed*1000000>threshold["max_changed_ppm"]*len(distances))
            issues+=int(threshold["max_absolute_channel_delta"] is not None and
                        max(maxima)>threshold["max_absolute_channel_delta"])
            self.assertEqual(r["issue_count"],issues)

    def test_privacy_no_raw_pixels_ids_or_mask_coordinates(self):
        c=expected(w=3,h=1);c["masks"]=[rect(1,0,1,1)]
        c["threshold"]["max_masked_ppm"]=333334
        b=b"Private-12!!";a=b"Private-34??"
        raw=manifest([c],[observation(c,capture(c,b),capture(c,a))])
        raw["source"]="recorded_declaration"
        r=self.evaluate(raw);wire=audit.encode(r)
        self.assertNotIn(b"Private-",wire)
        self.assertNotIn(base64.b64encode(b),wire);self.assertNotIn(base64.b64encode(a),wire)
        self.assertNotIn(b'"rgba_base64"',wire);self.assertNotIn(b'"masks"',wire)
        self.assertEqual(r["source"],"recorded_declaration")

    def test_maximum_full_grid_and_pair_budget(self):
        cases=[expected(f"Private-{i}",w=256,h=244) for i in range(4)]
        cases.append(expected("Private-final",w=144,h=1)) # 250,000 exact
        raw=manifest(cases)
        self.assertLess(len(json.dumps(raw).encode()),audit.MAX_BYTES)
        r=self.evaluate(raw)
        self.assertEqual(r["compared_count"],5)
        self.assertEqual(sum(x["comparison"]["comparable_pixels"] for x in r["cases"]),250000)
        self.assertEqual(r["verdict"],"pass")


class InvalidTests(unittest.TestCase):
    def invalid(self, raw, reason):
        wire=raw if isinstance(raw,bytes) else json.dumps(raw).encode()
        code,r=audit.evaluate_bytes(wire)
        self.assertEqual(code,1);self.assertEqual(r["reason_code"],reason)
        self.assertEqual(r["verdict"],"indeterminate");self.assertEqual(r["gate"],"indeterminate")
        self.assertNotIn(b"Private-",audit.encode(r))

    def test_key_duplicates_and_unknown_missing_required(self):
        raw=manifest();raw["expected"]*=2;self.invalid(raw,"duplicate_expected_case")
        raw=manifest();raw["observations"]*=2;self.invalid(raw,"duplicate_observation_case")
        raw=manifest();raw["observations"][0]["case_id"]="Private-Another";self.invalid(raw,"unexpected_observation_case")
        self.invalid(manifest([expected(required=False)]),"required_case_missing")

    def test_strict_json_schema_types_duplicates_and_limits(self):
        for version in (True,2,"1"):
            raw=manifest();raw["schema_version"]=version;self.invalid(raw,"unsupported_schema_version")
        raw=manifest();raw["expected"][0]["required"]=1;self.invalid(raw,"invalid_required")
        raw=manifest();raw["source"]="Private-Unknown";self.invalid(raw,"unsupported_source")
        raw=manifest();raw["extra"]="Private-X";self.invalid(raw,"invalid_manifest_fields")
        self.invalid(b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member")
        self.invalid(b'{"Private-Malformed":',"malformed_json")
        self.invalid(b'"\xff"',"malformed_json")
        for literal in (b'1.0',b'1e0',b'NaN',b'Infinity'):
            self.invalid(b'{"schema_version":'+literal+b'}',"noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*100000+b'}',"integer_literal_limit")
        self.invalid(b'['*30+b'0'+b']'*30,"input_structure_limit")
        self.invalid(b'x'*(audit.MAX_BYTES+1),"input_byte_limit")

    def test_invalid_identity_and_threshold(self):
        for field,value,reason in (("grid_width_px",257,"invalid_grid_width"),
                ("grid_height_px",0,"invalid_grid_height"),("viewport_width_css_px",3841,"invalid_viewport_width"),
                ("viewport_height_css_px",True,"invalid_viewport_height"),("route_id","../Private-X","invalid_identifier")):
            raw=manifest();raw["expected"][0]["identity"][field]=value;self.invalid(raw,reason)
        for field,value,reason in (("channel_tolerance",256,"invalid_channel_tolerance"),
                ("max_changed_ppm",1000001,"invalid_changed_fraction_threshold"),
                ("max_masked_ppm",-1,"invalid_masked_fraction_threshold"),
                ("max_absolute_channel_delta",True,"invalid_absolute_delta_threshold")):
            raw=manifest();raw["expected"][0]["threshold"][field]=value;self.invalid(raw,reason)

    def test_mask_invalid_dimensions_duplicate_and_count(self):
        for masks,reason in (([rect(0,0,0,1)],"invalid_mask_width"),([rect(1,0,2,1)],"mask_outside_grid"),
                ([rect(0,2,1,1)],"mask_outside_grid"),([rect(0,0,1,0)],"invalid_mask_height"),
                ([rect(0,0,1,1)]*2,"duplicate_mask_rectangle"),([{}]*65,"mask_count_limit")):
            raw=manifest();raw["expected"][0]["masks"]=masks;self.invalid(raw,reason)

    def test_capture_shapes_and_canonical_base64(self):
        c=expected(w=1,h=1)
        for value,reason in (("AAAAA","invalid_rgba_encoded_length"),("AAAAAA==\n","invalid_rgba_encoded_length"),
                ("AAAAAA--","invalid_rgba_base64"),("AAAAAé==","invalid_rgba_base64"),
                ("AAAAAB==","noncanonical_rgba_base64"),("AAAAAAAA","invalid_rgba_decoded_length")):
            raw=manifest([c]);raw["observations"][0]["baseline"]["rgba_base64"]=value;self.invalid(raw,reason)
        raw=manifest();raw["observations"][0]["baseline"]["capture"]="blocked";self.invalid(raw,"uncaptured_record_has_pixels_or_identity")
        raw=manifest();raw["observations"][0]["candidate"]["identity"]=None;self.invalid(raw,"invalid_identity_fields")
        raw=manifest();raw["observations"][0]["baseline"]["capture"]="Private-Unrecognized";self.invalid(raw,"invalid_capture_status")

    def test_resource_caps_expected_and_actual_mismatched_grid_pixels(self):
        cases=[expected(f"Private-{i}",w=256,h=256) for i in range(4)]
        self.invalid(manifest(cases,[]),"total_expected_pixel_limit")
        cases=[expected(f"Private-{i}",w=1,h=1) for i in range(4)]
        o=[observation(c,capture(c,grid_width_px=256,grid_height_px=256),
                       capture(c,grid_width_px=256,grid_height_px=256)) for c in cases]
        raw=manifest(cases,o)
        self.assertLess(len(json.dumps(raw).encode()),audit.MAX_BYTES)
        self.invalid(raw,"total_captured_pixel_limit")
        raw=manifest();raw["expected"]=[{}]*(audit.MAX_CASES+1);self.invalid(raw,"expected_count_limit")
        raw=manifest();raw["observations"]=[{}]*(audit.MAX_CASES+1);self.invalid(raw,"observation_count_limit")

    def test_input_read_oserror_no_payload_or_traceback(self):
        class BadInput:
            @property
            def buffer(self):return self
            def read(self,_size):raise OSError("Private-error-payload /private/path")
        class Output:
            buffer=io.BytesIO()
        output=Output()
        with patch.object(audit.sys,"stdin",BadInput()),patch.object(audit.sys,"stdout",output):
            code=audit.main([])
        self.assertEqual(code,1)
        wire=output.buffer.getvalue()
        self.assertEqual(json.loads(wire)["reason_code"],"input_unavailable")
        self.assertNotIn(b"Private-",wire);self.assertNotIn(b"/private/path",wire)

    def test_actual_cli_determinism_invalid_args_privacy(self):
        args=[sys.executable,"-I","-B","-S",str(DIRECTORY/"rgba_compare.py")]
        data=(DIRECTORY/"fixtures"/"negative.json").read_bytes()
        a=subprocess.run(args,input=data,capture_output=True,timeout=10)
        b=subprocess.run(args,input=data,capture_output=True,timeout=10)
        self.assertEqual((a.returncode,b.returncode),(0,0));self.assertEqual(a.stdout,b.stdout)
        self.assertEqual(a.stderr+b.stderr,b"")
        bad=subprocess.run(args,input=b'{"Private-X":',capture_output=True,timeout=10)
        self.assertEqual(bad.returncode,1);self.assertNotIn(b"Private-",bad.stdout+bad.stderr)
        usage=subprocess.run([*args,"Private-Arg"],capture_output=True,timeout=10)
        self.assertEqual(usage.returncode,2);self.assertNotIn(b"Private-",usage.stdout+usage.stderr)


if __name__ == "__main__":
    unittest.main()
