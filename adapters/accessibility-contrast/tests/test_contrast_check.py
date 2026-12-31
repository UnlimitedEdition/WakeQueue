"""Synthetic opaque-color arithmetic; no actual pages or WCAG audit."""
from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest
from unittest.mock import patch

DIRECTORY=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(DIRECTORY))
import contrast_check as audit


def gray(n,alpha=255):
    return [n,n,n,alpha]


def case(name="Private-Case",required=True,category="normal_text",foreground=None,background=None):
    return {"case_id":name,"required":required,"category":category,
            "foreground_rgba":gray(0) if foreground is None else foreground,
            "background_rgba":gray(255) if background is None else background}


def manifest(cases=None):
    return {"schema_version":1,"source":"synthetic","cases":[case()] if cases is None else cases}


def fixture(name):
    return json.loads((DIRECTORY/"fixtures"/(name+".json")).read_text())


def decimal_channel(n):
    with localcontext() as ctx:
        ctx.prec=80
        x=Decimal(n)/Decimal(255)
        if x<=Decimal("0.04045"):
            return x/Decimal("12.92")
        return ((x+Decimal("0.055"))/Decimal("1.055")) ** Decimal("2.4")


class ArithmeticTests(unittest.TestCase):
    def test_all_256_channels_outward_bounds_and_endpoints(self):
        with localcontext() as ctx:
            ctx.prec=80
            for n in range(256):
                lo,hi=audit.channel_interval(n)
                expected=decimal_channel(n)
                scale=Decimal(audit.CHANNEL_SCALE)
                self.assertLessEqual(Decimal(lo)/scale,expected,n)
                self.assertGreaterEqual(Decimal(hi)/scale,expected,n)
                self.assertIn(hi-lo,(0,1))
                if n!=0:self.assertLess(prev,lo,n)
                prev=hi
        self.assertEqual(audit.channel_interval(0),(0,0))
        self.assertEqual(audit.channel_interval(255),(audit.CHANNEL_SCALE,)*2)

    def test_linear_n10_nonlinear_n11(self):
        lo,hi=audit.channel_interval(10)
        actual=Fraction(10*25,255*323)
        self.assertLessEqual(Fraction(lo,audit.CHANNEL_SCALE),actual)
        self.assertGreaterEqual(Fraction(hi,audit.CHANNEL_SCALE),actual)
        lo,hi=audit.channel_interval(11)
        linear=Fraction(11*25,255*323)
        self.assertFalse(Fraction(lo,audit.CHANNEL_SCALE)<=linear<=Fraction(hi,audit.CHANNEL_SCALE))

    def test_identical_and_black_white_exact_symmetric(self):
        for a,b,value in [((0,0,0,255),(255,255,255,255),21),
                          ((87,65,43,255),(87,65,43,255),1),
                          ((0,0,0,255),(0,0,0,255),1)]:
            self.assertEqual(audit.contrast_interval(a,b),(Fraction(value),)*2)
            self.assertEqual(audit.contrast_interval(b,a),(Fraction(value),)*2)
        self.assertEqual(audit.floor_display(Fraction(1,3)),333333)
        self.assertEqual(audit.ceil_display(Fraction(1,3)),333334)

    def test_threshold_boundary_and_disallow_rounding(self):
        c=audit.Case(1,True,"normal_text",(0,0,0,255),(255,255,255,255))
        threshold=Fraction(9,2)
        for bounds,expected in [((threshold,threshold),"meets_declared_threshold"),
                                ((Fraction(44999999,10000000),Fraction(449999999,100000000)),"below_declared_threshold"),
                                ((Fraction(44999999,10000000),threshold),"indeterminate")]:
            with patch.object(audit,"contrast_interval",return_value=bounds):
                r=audit.compare_case(c)
            self.assertEqual(r["status"],expected)
            if expected=="indeterminate":
                self.assertIn("threshold_interval_indeterminate",r["uncertainty_codes"])
            if expected=="below_declared_threshold":
                self.assertEqual(r["ratio_bounds"]["upper_ratio_millionths_ceil"],4500000)

    def test_independent_high_precision_pair_oracle(self):
        rng=random.Random(20261231)
        with localcontext() as ctx:
            ctx.prec=80
            lut=[decimal_channel(i) for i in range(256)]
            def light(rgb):
                return sum(Decimal(w)*lut[n] for w,n in zip(("0.2126","0.7152","0.0722"),rgb[:3]))
            for n in range(2048):
                a=tuple(rng.randrange(256) for _ in range(3))+(255,)
                b=tuple(rng.randrange(256) for _ in range(3))+(255,)
                x,y=light(a),light(b)
                expected=(max(x,y)+Decimal("0.05"))/(min(x,y)+Decimal("0.05"))
                lo,hi=audit.contrast_interval(a,b)
                self.assertLessEqual(Decimal(lo.numerator)/Decimal(lo.denominator),expected,n)
                self.assertGreaterEqual(Decimal(hi.numerator)/Decimal(hi.denominator),expected,n)
                self.assertEqual((lo,hi),audit.contrast_interval(b,a),n)
                self.assertTrue(Fraction(1)<=lo<=hi<=Fraction(21))
                label="normal_text" if n%2 else "large_text"
                case=audit.Case(1,True,label,a,b)
                result=audit.compare_case(case)
                expected_status="meets_declared_threshold" if expected>=Decimal("4.5" if n%2 else "3") else "below_declared_threshold"
                self.assertEqual(result["status"],expected_status,n)

    def test_direct_channel_input_not_bool_or_float(self):
        audit.channel_interval(1)
        for value in (True,1.0,-1,256):
            with self.assertRaises(audit.InputIssue):
                audit.channel_interval(value)


class EvaluationTests(unittest.TestCase):
    def evaluate(self,raw):
        code,result=audit.evaluate_bytes(json.dumps(raw).encode())
        self.assertEqual(code,0);self.assertEqual(result["input_status"],"evaluated")
        self.assertEqual(result["gate"],"indeterminate")
        self.assertEqual(result["verification"],"unverified_input")
        self.assertEqual(result["wcag_conformance"],"not_established")
        self.assertEqual(result["actual_page_assessment"],"not_performed")
        for projection in ("all_pairs","required_pairs"):
            p=result[projection]
            self.assertEqual(sum(p["case_counts"].values()),p["case_count"])
        return result

    def test_positive_gray_boundaries_and_exact_black_white(self):
        r=self.evaluate(fixture("positive"))
        self.assertEqual(r["all_pairs"]["case_counts"]["meets_declared_threshold"],4)
        self.assertEqual(r["all_pairs"]["status"],"no_declared_threshold_gap")
        self.assertEqual(r["cases"][0]["ratio_bounds"],{"lower_ratio_millionths_floor":21000000,"upper_ratio_millionths_ceil":21000000})
        self.assertGreater(r["cases"][1]["ratio_bounds"]["lower_ratio_millionths_floor"],4500000)
        self.assertGreater(r["cases"][2]["ratio_bounds"]["lower_ratio_millionths_floor"],3000000)

    def test_negative_gray_and_identical(self):
        r=self.evaluate(fixture("negative"))
        self.assertEqual(r["all_pairs"]["case_counts"]["below_declared_threshold"],3)
        self.assertEqual(r["required_pairs"]["case_counts"]["below_declared_threshold"],2)
        self.assertEqual(r["all_pairs"]["evaluation"],"complete_declared_pairs")
        self.assertLess(r["cases"][0]["ratio_bounds"]["upper_ratio_millionths_ceil"],4500000)
        self.assertLess(r["cases"][1]["ratio_bounds"]["upper_ratio_millionths_ceil"],3000000)
        self.assertEqual(r["cases"][2]["ratio_bounds"],{"lower_ratio_millionths_floor":1000000,"upper_ratio_millionths_ceil":1000000})

    def test_incomplete_null_alpha_and_category(self):
        r=self.evaluate(fixture("incomplete"))
        self.assertEqual(r["all_pairs"]["status"],"indeterminate")
        self.assertEqual(r["all_pairs"]["case_counts"]["indeterminate"],4)
        self.assertEqual(r["all_pairs"]["computed_ratio_count"],1)
        self.assertEqual(r["required_pairs"]["computed_ratio_count"],1)
        self.assertTrue(all(r["cases"][i]["ratio_bounds"] is None for i in (0,1,3)))
        self.assertEqual(r["cases"][2]["minimum_ratio_x100"],None)
        self.assertEqual(r["cases"][2]["uncertainty_codes"],["category_unknown"])

    def test_known_gap_and_unknown_optional_and_required_split(self):
        a=case();b=case("Private-Optional",required=False,foreground=gray(255),background=gray(255))
        c=case("Private-Unknown",category="unknown")
        r=self.evaluate(manifest([a,b,c]))
        self.assertEqual(r["all_pairs"]["status"],"declared_threshold_gap")
        self.assertEqual(r["all_pairs"]["evaluation"],"partial")
        self.assertEqual(r["required_pairs"]["status"],"indeterminate")
        r=self.evaluate(manifest([a,b]))
        self.assertEqual(r["required_pairs"]["status"],"no_declared_threshold_gap")

    def test_no_alpha_composite_even_if_identical_or_zero(self):
        for alpha in (0,1,127,254):
            r=self.evaluate(manifest([case(foreground=gray(255,alpha),background=gray(255,alpha))]))
            row=r["cases"][0]
            self.assertIsNone(row["ratio_bounds"]);self.assertEqual(row["status"],"indeterminate")
            self.assertEqual(row["uncertainty_codes"],["foreground_alpha_unsupported","background_alpha_unsupported"])

    def test_category_labels_not_actual_font_or_adjacent_semantics(self):
        rows=[case("Private-"+category,category=category,foreground=gray(148)) for category in audit.CATEGORIES]
        r=self.evaluate(manifest(rows))
        self.assertEqual([x["minimum_ratio_x100"] for x in r["cases"]],[450,300,300,None])
        self.assertEqual([x["status"] for x in r["cases"]],["below_declared_threshold","meets_declared_threshold","meets_declared_threshold","indeterminate"])
        self.assertEqual(len({tuple(x["ratio_bounds"].values()) for x in r["cases"]}),1)

    def test_explicit_missing_both_colors_and_unknown_category(self):
        c=case(category="unknown");c["foreground_rgba"]=None;c["background_rgba"]=None
        r=self.evaluate(manifest([c]))["cases"][0]
        self.assertIsNone(r["ratio_bounds"])
        self.assertEqual(r["uncertainty_codes"],["category_unknown","foreground_missing","background_missing"])

    def test_privacy_exact_case_ordinals_and_recorded_label(self):
        raw=manifest([case("Private-B",foreground=[17,41,93,255],background=[151,43,11,255]),
                      case("Private-A")]);raw["source"]="recorded_declaration"
        r=self.evaluate(raw);wire=audit.encode(r)
        self.assertNotIn(b"Private-",wire)
        self.assertNotIn(b"17,41,93,255",wire);self.assertNotIn(b"151,43,11,255",wire)
        self.assertNotIn(b"foreground_rgba",wire);self.assertNotIn(b"background_rgba",wire)
        self.assertEqual([x["case"] for x in r["cases"]],[1,2])
        self.assertEqual(r["source"],"recorded_declaration")

    def test_exact_512_case_limit(self):
        raw=manifest([case(f"Private-{i}",required=(i%2==0)) for i in range(512)])
        r=self.evaluate(raw)
        self.assertEqual(r["all_pairs"]["case_count"],512)
        self.assertEqual(r["required_pairs"]["case_count"],256)
        self.assertLessEqual(len(audit.encode(r)),audit.MAX_OUTPUT)


class InvalidTests(unittest.TestCase):
    def invalid(self,raw,reason):
        code,result=audit.evaluate_bytes(raw if isinstance(raw,bytes) else json.dumps(raw).encode())
        self.assertEqual(code,1);self.assertEqual(result["reason_code"],reason)
        self.assertEqual(result["gate"],"indeterminate");self.assertNotIn("cases",result)
        self.assertNotIn(b"Private-",audit.encode(result))

    def test_bad_color_shapes_and_strict_integer_types(self):
        for color in ([],[1,2,3],[1,2,3,4,5],"#000",{"r":0,"g":0,"b":0,"a":255}):
            self.invalid(manifest([case(foreground=color)]),"invalid_rgba_shape")
        for color in ([True,1,2,255],[1.0,2,3,255],[0,0,256,255],[-1,0,0,255],[0,0,0,None]):
            self.invalid(manifest([case(foreground=color)]),"noninteger_numeric_literal" if 1.0 in color and any(type(x) is float for x in color) else "invalid_rgba_channel")

    def test_bad_schema_enum_and_identifier(self):
        for version in (True,2,"1"):
            raw=manifest();raw["schema_version"]=version;self.invalid(raw,"unsupported_version")
        raw=manifest();raw["source"]="Private-Unknown";self.invalid(raw,"unsupported_source")
        self.invalid(manifest([case(category="Private-Category")]),"invalid_category")
        self.invalid(manifest([case(name="../Private-Path")]),"invalid_identifier")
        self.invalid(manifest([case(required=1)]),"invalid_required_flag")
        raw=manifest();raw["cases"][0]["css"]="Private-Code";self.invalid(raw,"invalid_case_fields")

    def test_duplicates_and_required_count(self):
        self.invalid(manifest([case(),case()]),"duplicate_case_id")
        self.invalid(manifest([]),"case_count_limit")
        self.invalid(manifest([case(required=False)]),"required_case_missing")
        self.invalid(manifest([{}]*513),"case_count_limit")
        self.invalid(b'{"schema_version":1,"schema_versi\\u006fn":1}',"duplicate_json_member")

    def test_raw_json_bounds_no_numeric_rounding_or_diagnostics(self):
        self.invalid(b'{"Private-Malformed":',"malformed_json")
        self.invalid(b'"\xff"',"malformed_json")
        for value in (b'1.0',b'1e0',b'NaN',b'Infinity'):
            self.invalid(b'{"schema_version":'+value+b'}',"noninteger_numeric_literal")
        self.invalid(b'{"schema_version":'+b'1'*100000+b'}',"integer_literal_limit")
        self.invalid(b'['*30+b'0'+b']'*30,"input_structure_limit")
        self.invalid(b'x'*(audit.MAX_INPUT+1),"input_byte_limit")

    def test_input_read_oserror_and_output_safe(self):
        class Input:
            @property
            def buffer(self):return self
            def read(self,_size):raise OSError("Private-Failed /private/path")
        class Output:buffer=io.BytesIO()
        out=Output()
        with patch.object(audit.sys,"stdin",Input()),patch.object(audit.sys,"stdout",out):
            code=audit.main([])
        self.assertEqual(code,1)
        self.assertEqual(json.loads(out.buffer.getvalue())["reason_code"],"input_read_error")
        self.assertNotIn(b"Private-",out.buffer.getvalue())

    def test_actual_cli_deterministic_privacy_and_fixed_args(self):
        args=[sys.executable,"-I","-B","-S",str(DIRECTORY/"contrast_check.py")]
        wire=json.dumps(manifest()).encode()
        a=subprocess.run(args,input=wire,capture_output=True,timeout=10)
        b=subprocess.run(args,input=wire,capture_output=True,timeout=10)
        self.assertEqual((a.returncode,b.returncode),(0,0));self.assertEqual(a.stdout,b.stdout)
        self.assertEqual(a.stderr+b.stderr,b"");self.assertNotIn(b"Private-",a.stdout)
        bad=subprocess.run(args,input=b'{"Private-X":',capture_output=True,timeout=10)
        self.assertEqual(bad.returncode,1);self.assertNotIn(b"Private-",bad.stdout+bad.stderr)
        usage=subprocess.run([*args,"Private-Argument"],capture_output=True,timeout=10)
        self.assertEqual(usage.returncode,2);self.assertNotIn(b"Private-",usage.stdout+usage.stderr)


if __name__=="__main__":
    unittest.main()
