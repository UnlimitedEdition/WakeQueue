from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import data_quality as dq
from fixture_builder import build, contradictory, field


class DataQualityTests(unittest.TestCase):
    def setUp(self):
        self.data = build()

    def result(self):
        return dq.evaluate(self.data)

    def codes(self, index):
        return [issue["code"] for issue in self.result()["rows"][index]["issues"]]

    def assert_counts(self, accepted, rejected):
        result = self.result()
        self.assertEqual(result["status"], "evaluated")
        counts = result["counts"]
        self.assertEqual((counts["accepted"], counts["rejected"]), (accepted, rejected))
        self.assertEqual(counts["input"], accepted + rejected)
        self.assertEqual(len(result["rows"]), counts["input"])
        self.assertEqual(counts["not_evaluated"], 0)
        return result

    def test_fixture_reproducibility(self):
        self.assertEqual(dq.read_input(ROOT / "fixtures/partial.json"), self.data)
        self.assertEqual(dq.read_input(ROOT / "fixtures/reject-batch.json"), build("reject_batch"))
        self.assertEqual(dq.read_input(ROOT / "fixtures/contradictory-policy.json"), contradictory())

    def test_partial_counts(self):
        result = self.assert_counts(2, 9)
        self.assertEqual(result["batch_disposition"], "partial")
        self.assertEqual([r["row_ref"] for r in result["rows"]], [f"row_{i:04d}" for i in range(1, 12)])

    def test_reject_batch_counts(self):
        self.data["policy"]["batch_mode"] = "reject_batch"
        result = self.assert_counts(0, 11)
        self.assertEqual(result["counts"]["invalid_before_batch_policy"], 9)
        self.assertEqual(result["issue_counts"]["batch_rejected"], 2)
        self.assertEqual(self.codes(0), ["batch_rejected"])
        self.assertEqual(self.codes(2), ["type_mismatch"])

    def test_required_nullable_and_optional_missing(self):
        self.assertEqual(self.codes(0), [])
        self.assertEqual(self.codes(1), [])
        self.assertIn("required_field_missing", self.codes(7))
        self.data["records"][1]["enabled"] = None
        self.assertIn("null_not_allowed", self.codes(1))

    def test_type_bool_not_integer_and_no_string_coercion(self):
        self.assertEqual(self.codes(2), ["type_mismatch"])
        for value in ("1", Decimal("1.0"), 1.0, []):
            self.data["records"][0]["quantity"] = value
            self.assertEqual(self.codes(0), ["type_mismatch"])

    def test_integer_min_max_inclusive(self):
        self.assertNotIn("integer_out_of_bounds", self.codes(0))
        self.assertNotIn("integer_out_of_bounds", self.codes(1))
        self.assertEqual(self.codes(10), ["integer_out_of_bounds"])
        self.data["records"][0]["quantity"] = -1
        self.assertEqual(self.codes(0), ["integer_out_of_bounds"])

    def test_confirmed_reference_and_missing_reference(self):
        self.assertEqual(self.codes(0), [])
        self.assertEqual(self.codes(3), ["reference_missing"])
        self.data["records"][0]["asset_id"] = "Demo-a"
        self.assertEqual(self.codes(0), ["reference_missing"])

    def test_duplicate_id_reject_every_occurrence(self):
        self.assertEqual(self.codes(4), ["duplicate_id", "enum_mismatch"])
        self.assertEqual(self.codes(5), ["duplicate_id"])
        self.assertEqual(self.result()["issue_counts"]["duplicate_id"], 2)

    def test_existing_conflict(self):
        self.assertEqual(self.codes(6), ["existing_id_conflict"])
        self.data["policy"]["id_existing_set"] = None
        self.assertEqual(self.codes(6), [])

    def test_unknown_field_scalar_shape(self):
        self.assertEqual(self.codes(8), ["unknown_field"])
        self.assertEqual(self.codes(9), ["invalid_record_shape"])

    def test_empty_id_not_null(self):
        self.data["records"][0]["reading_id"] = ""
        self.assertEqual(self.codes(0), ["id_invalid"])
        self.data["records"][0]["reading_id"] = None
        self.assertEqual(self.codes(0), ["null_not_allowed"])

    def test_identity_exact_not_normalized(self):
        row = deepcopy(self.data["records"][0])
        for other in (" SAMPLE-1", "SAMPLE-1", "sample-1 ", "Š", "S\u030c"):
            self.data["records"] = [deepcopy(row), dict(row, reading_id=other)]
            self.assert_counts(2, 0)

    def test_integer_id_and_reference_type(self):
        self.data["fields"][0] = field("reading_id", "integer", bounds=(0, 3))
        self.data["reference_sets"][1] = {"name": "existing_readings", "type": "integer", "values": [3]}
        base = self.data["records"][0]
        self.data["records"] = [dict(base, reading_id=0), dict(base, reading_id=3), dict(base, reading_id=True)]
        result = self.assert_counts(1, 2)
        self.assertEqual(self.codes(1), ["existing_id_conflict"])
        self.assertEqual(self.codes(2), ["type_mismatch"])

    def test_nullable_reference(self):
        self.data["fields"][3]["nullable"] = True
        self.data["records"][0]["asset_id"] = None
        self.assertEqual(self.codes(0), [])

    def test_unsupported_policy_is_inconclusive_not_inferred(self):
        del self.data["policy"]
        result = self.result()
        self.assertEqual(result["reason_code"], "missing_policy")
        self.assertEqual(result["counts"], {"input":11,"accepted":0,"rejected":0,"not_evaluated":11})
        self.assertEqual(result["rows"], [])
        self.data = build()
        self.data["policy"]["duplicate_ids"]="first_wins"
        self.assertEqual(self.result()["status"], "inconclusive")

    def test_bad_schema_is_inconclusive(self):
        variants = [
            lambda x: x["fields"][1].update(integer_min=100),
            lambda x: x["fields"][3].update(reference_set="unknown"),
            lambda x: x["fields"][2].update(enum=[True]),
            lambda x: x["fields"][0].update(nullable=True),
            lambda x: x["reference_sets"][0]["values"].append("demo-a"),
            lambda x: x["reference_sets"][0]["values"].append(1),
        ]
        for change in variants:
            self.data=build()
            change(self.data)
            self.assertEqual(self.result()["status"], "inconclusive")

    def test_contradictory_id_set_membership_inconclusive(self):
        self.data = contradictory()
        result = self.result()
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["reason_code"], "contradictory_id_membership_policy")
        self.assertEqual(result["counts"], {"input":11,"accepted":0,"rejected":0,"not_evaluated":11})
        self.assertEqual(result["rows"], [])

    def test_no_live_source_no_claims(self):
        result=self.result()
        self.assertFalse(result["database_connected"])
        self.assertFalse(result["import_performed"])
        self.data["source"]="live"
        self.assertEqual(self.result()["reason_code"],"unsupported_source")

    def test_no_rows_no_false_pass(self):
        self.data["records"]=[]
        result=self.assert_counts(0,0)
        self.assertEqual(result["batch_disposition"], "empty")

    def test_all_valid_batch(self):
        self.data["records"]=self.data["records"][:2]
        self.data["policy"]["batch_mode"]="reject_batch"
        self.assertEqual(self.assert_counts(2,0)["batch_disposition"],"accepted")

    def test_no_mutation_no_raw_values(self):
        marker="PrivateMarkerZX"
        # Rename ALL declared fields, record keys and reference sets, and one value.
        renames={field["name"]:marker+field["name"] for field in self.data["fields"]}
        self.data["policy"]["id_field"]=renames["reading_id"]
        self.data["policy"]["id_existing_set"]=marker+"existing_readings"
        for f in self.data["fields"]:
            f["name"]=renames[f["name"]]
            if f["reference_set"] is not None:
                f["reference_set"]=marker+f["reference_set"]
        for ref in self.data["reference_sets"]:
            ref["name"]=marker+ref["name"]
        self.data["records"]=[{renames.get(k,marker+k):v for k,v in row.items()} if isinstance(row,dict) else marker for row in self.data["records"]]
        self.data["records"][0][renames["reading_id"]]=marker+"id"
        self.data["records"][0][renames["note"]]=marker+"value"
        original=deepcopy(self.data)
        result=self.assert_counts(2,9)
        self.assertEqual(self.data,original)
        self.assertNotIn(marker,json.dumps(result))
        self.assertEqual(result,self.result())

    def test_input_limits_and_unicode(self):
        for raw in (b'{"x":1,"x":2}', b'\xff', b'NaN', b'1e400', b'9'*5000,
                    b'['*33+b']'*33, b'"'+b'a'*4097+b'"', b'"\\ud800"', b' '* (dq.MAX_INPUT+1)):
            with self.subTest(sample=raw[:40]):
                with self.assertRaises(dq.InvalidInput):
                    dq.load_json(raw)

    def test_schema_and_reference_bound(self):
        self.data["records"]=[{}]*(dq.MAX_RECORDS+1)
        self.assertEqual(self.result()["reason_code"], "invalid_records")
        self.data=build()
        self.data["reference_sets"][0]["values"]=["x"]*(dq.MAX_REFERENCES+1)
        self.assertEqual(self.result()["reason_code"], "invalid_reference_values")

    def test_unknown_field_report_does_not_disclose_name(self):
        self.data["records"][0]["private_unknown"]="private_value"
        report=self.result()
        self.assertNotIn("private_unknown", json.dumps(report))
        self.assertNotIn("private_value",json.dumps(report))

    def test_cli_valid_and_malformed(self):
        base=[sys.executable,"-B",str(ROOT/"data_quality.py")]
        for filename,code,status in (("partial.json",0,"evaluated"),("reject-batch.json",0,"evaluated"),("malformed.json",2,"inconclusive"),("contradictory-policy.json",2,"inconclusive")):
            with self.subTest(filename=filename):
                proc=subprocess.run(base+[str(ROOT/"fixtures"/filename)],capture_output=True,timeout=5)
                self.assertEqual(proc.returncode,code)
                self.assertEqual(json.loads(proc.stdout)["status"],status)
                self.assertEqual(proc.stderr,b"")

    def test_cli_bad_args_no_echo(self):
        proc=subprocess.run([sys.executable,"-B",str(ROOT/"data_quality.py"),"--PrivateMarkerZX"],capture_output=True,timeout=5)
        self.assertEqual(proc.returncode,2)
        self.assertNotIn(b"PrivateMarkerZX",proc.stdout+proc.stderr)

    def test_regular_file_input(self):
        with self.assertRaises(dq.InvalidInput):
            dq.read_input(ROOT/"fixtures")
        if Path("/dev/null").exists():
            with self.assertRaises(dq.InvalidInput):
                dq.read_input(Path("/dev/null"))


if __name__ == "__main__":
    unittest.main()
