from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import schema_drift as app
from fixture_builder import build,column,constraint,table,digest


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.data=build()

    def result(self):
        return app.evaluate(self.data)

    def table_row(self, key):
        names=sorted({t["id"] for s in ("documented","observed") for t in self.data[s]["tables"]})
        ref=f"table_{names.index(key)+1:04d}"
        return next(r for r in self.result()["tables"] if r["table_ref"]==ref)

    def child(self, table_id, kind, key):
        listing=[t[kind] for s in ("documented","observed") for t in self.data[s]["tables"] if t["id"]==table_id]
        names=sorted({item["id"] for rows in listing for item in rows})
        ref=f"{'column' if kind=='columns' else 'constraint'}_{names.index(key)+1:04d}"
        return next(x for x in self.table_row(table_id)[kind] if x["ref"]==ref)

    def test_fixture_and_counts(self):
        self.assertEqual(app.decode((ROOT/"fixtures/synthetic.json").read_bytes()),self.data)
        result=self.result()
        self.assertEqual(result["counts"],{
            "tables":{"matched":0,"changed":1,"added":1,"removed":1,"unknown":1},
            "columns":{"matched":2,"changed":2,"added":1,"removed":1,"unknown":3},
            "constraints":{"matched":1,"changed":1,"added":1,"removed":1,"unknown":2},
        })
        self.assertEqual(result["attribute_counts"],{"matched":16,"changed":4,"unknown":7})

    def test_added_removed_table(self):
        self.assertEqual(self.table_row("added_table")["status"],"added")
        self.assertEqual(self.table_row("removed_table")["status"],"removed")
        self.assertEqual(self.table_row("removed_table")["columns"],[])

    def test_type_and_nullability_changes_distinct(self):
        row=self.child("asset","columns","label")
        self.assertEqual(row["status"],"changed")
        self.assertEqual(row["attributes"],[{"attribute":"type","status":"changed"},
                                          {"attribute":"nullable","status":"changed"},
                                          {"attribute":"default","status":"matched"}])

    def test_default_hash_change(self):
        self.assertEqual(self.child("asset","columns","hours")["attributes"][-1],{"attribute":"default","status":"changed"})

    def test_default_none_vs_fingerprint(self):
        self.data["observed"]["tables"][0]["columns"][1].update(default_kind="fingerprint",default_sha256=digest("new-default"))
        self.assertEqual(self.child("asset","columns","label")["attributes"][-1]["status"],"changed")

    def test_unknown_columns_not_matched(self):
        row=self.child("asset","columns","maybe")
        self.assertEqual(row["status"],"unknown")
        self.assertTrue(all(x["status"]=="unknown" for x in row["attributes"]))
        self.assertEqual(self.child("asset","columns","unknown_default")["attributes"][-1]["status"],"unknown")

    def test_missing_and_added_columns(self):
        self.assertEqual(self.child("asset","columns","added")["status"],"added")
        self.assertEqual(self.child("asset","columns","obsolete")["status"],"removed")

    def test_missing_constraint_and_changed_definition(self):
        self.assertEqual(self.child("asset","constraints","old_check")["status"],"removed")
        self.assertEqual(self.child("asset","constraints","new_check")["status"],"added")
        self.assertEqual(self.child("asset","constraints","ref")["attributes"][-1],{"attribute":"definition","status":"changed"})

    def test_unknown_constraint_attributes(self):
        row=self.child("asset","constraints","mystery")
        self.assertEqual(row["status"],"unknown")
        self.assertTrue(all(x["status"]=="unknown" for x in row["attributes"]))

    def test_partial_scope_child_not_missing(self):
        self.assertEqual(self.table_row("partial")["status"],"unknown")
        self.assertEqual(self.child("partial","columns","not_observed")["status"],"unknown")
        self.assertEqual(self.child("partial","constraints","not_observed_check")["status"],"unknown")
        self.assertEqual(self.result()["declared_listing_coverage"],"partial_or_unknown_listing")

    def test_partial_table_listing_no_inferred_add_remove(self):
        self.data["documented"]["table_coverage"]="partial"
        self.data["observed"]["table_coverage"]="partial"
        self.assertEqual(self.table_row("added_table")["reason_code"],"documented_listing_incomplete")
        self.assertEqual(self.table_row("removed_table")["reason_code"],"observed_listing_incomplete")
        self.assertEqual(self.table_row("removed_table")["status"],"unknown")
        # Explicit, matching table-level complete column listing still comparable.
        self.assertEqual(self.child("asset","columns","added")["status"],"added")

    def test_unknown_scope_and_mismatch_inconclusive(self):
        self.data["observed"]["scope_id"]=None
        self.assertEqual(self.result()["reason_code"],"scope_identity_unknown")
        self.data["observed"]["scope_id"]="other"
        self.assertEqual(self.result()["reason_code"],"scope_identity_mismatch")

    def test_duplicate_tables_columns_constraints_invalid(self):
        for key,reason in (("tables","duplicate_table_id"),("columns","duplicate_column_id"),("constraints","duplicate_constraint_id")):
            self.data=build()
            rows=self.data["observed"]["tables"] if key=="tables" else self.data["observed"]["tables"][0][key]
            rows.append(deepcopy(rows[0]))
            self.assertEqual(self.result()["reason_code"],reason)

    def test_invalid_nullability_and_fingerprint(self):
        self.data["observed"]["tables"][0]["columns"][0]["nullable"]=1
        self.assertEqual(self.result()["reason_code"],"invalid_nullability")
        self.data=build()
        self.data["observed"]["tables"][0]["columns"][2]["default_sha256"]="raw default expression"
        self.assertEqual(self.result()["reason_code"],"invalid_fingerprint")

    def test_conflicting_unknown_metadata_rejected(self):
        self.data["observed"]["tables"][0]["columns"][0]["default_sha256"]=digest("unexpected")
        self.assertEqual(self.result()["reason_code"],"unexpected_default_fingerprint")
        self.data=build();self.data["observed"]["tables"][0]["column_coverage"]="unknown"
        self.assertEqual(self.result()["reason_code"],"unknown_column_coverage_has_items")

    def test_constraint_columns_known_or_unknown(self):
        self.data["observed"]["tables"][0]["constraints"][0]["column_ids"]=["absent_col"]
        self.assertEqual(self.result()["reason_code"],"constraint_references_absent_declared_column")
        self.data["observed"]["tables"][0]["column_coverage"]="partial"
        self.assertEqual(self.child("asset","constraints","pk")["attributes"][1]["status"],"changed")
        self.data["observed"]["tables"][0]["constraints"][0]["column_ids"]=["id","id"]
        self.assertEqual(self.result()["reason_code"],"duplicate_constraint_column_id")

    def test_order_of_members_vs_ordered_constraint_columns(self):
        for s in ("documented","observed"):
            t=self.data[s]["tables"][0]
            t["constraints"][0]["column_ids"]=["id","hours"] if s=="documented" else ["hours","id"]
        self.assertEqual(self.child("asset","constraints","pk")["attributes"][1]["status"],"changed")
        before=self.result()
        self.data["observed"]["tables"].reverse()
        self.data["documented"]["tables"].reverse()
        self.assertEqual(before,self.result())

    def test_no_declaration_or_empty_scope_not_project_pass(self):
        for side in ("documented","observed"):
            self.data[side]["tables"]=[]
            self.data[side]["table_coverage"]="unknown"
        result=self.result()
        self.assertEqual(result["whole_scope_verdict"],"not_established")
        self.assertTrue(result["unknown_comparisons_present"])
        self.assertEqual(result["tables"],[])

    def test_known_changes_preserved_with_unknown(self):
        self.assertTrue(self.result()["unknown_comparisons_present"])
        self.assertTrue(self.result()["unknown_attributes_present"])
        self.assertEqual(self.table_row("asset")["status"],"changed")

    def test_private_ids_fingerprints_and_no_mutation(self):
        marker="PrivateMarkerZX"
        for s in ("documented","observed"):
            snap=self.data[s]
            snap["scope_id"]=marker+snap["scope_id"]
            for t in snap["tables"]:
                t["id"]=marker+t["id"]
                for c in t["columns"]:
                    c["id"]=marker+c["id"]
                    if c["type_id"] is not None:c["type_id"]=marker+c["type_id"]
                for c in t["constraints"]:
                    c["id"]=marker+c["id"]
                    if c["column_ids"] is not None:c["column_ids"]=[marker+x for x in c["column_ids"]]
        original=deepcopy(self.data)
        output=json.dumps(self.result(),sort_keys=True)
        self.assertNotIn(marker,output)
        for side in ("documented","observed"):
            for t in self.data[side]["tables"]:
                for c in t["columns"]:
                    if c["default_sha256"] is not None:self.assertNotIn(c["default_sha256"],output)
                for c in t["constraints"]:
                    if c["definition_sha256"] is not None:self.assertNotIn(c["definition_sha256"],output)
        self.assertEqual(self.data,original)
        self.assertEqual(output,json.dumps(self.result(),sort_keys=True))

    def test_no_live_source_and_unknown_field(self):
        self.data["source"]="live"
        self.assertEqual(self.result()["reason_code"],"unsupported_source")
        self.data=build();self.data["observed"]["tables"][0]["columns"][0]["raw_sql"]="sensitive"
        self.assertEqual(self.result()["reason_code"],"invalid_column_shape")

    def test_input_limits_and_malformed(self):
        for raw in (b'\xff',b'{"x":1,"x":2}',b'1.2',b'NaN',b'9999',b'['*25+b']'*25,b' '*(app.MAX_INPUT+1)):
            with self.subTest(raw=raw[:24]):
                with self.assertRaises(app.InputIssue):
                    app.decode(raw)

    def test_cli_and_no_database(self):
        args=[sys.executable,"-B",str(ROOT/"schema_drift.py")]
        for fixture,code,status in (("synthetic.json",0,"evaluated"),("malformed.json",2,"inconclusive")):
            proc=subprocess.run(args,input=(ROOT/"fixtures"/fixture).read_bytes(),capture_output=True,timeout=5)
            self.assertEqual(proc.returncode,code)
            self.assertEqual(proc.stderr,b"")
            report=json.loads(proc.stdout)
            self.assertEqual(report["status"],status)
            self.assertFalse(report["database_connected"])
            self.assertFalse(report["sql_executed"])
        proc=subprocess.run(args+["PrivateMarkerZX"],capture_output=True,timeout=5)
        self.assertEqual(proc.returncode,2)
        self.assertNotIn(b"PrivateMarkerZX",proc.stdout+proc.stderr)


if __name__=="__main__":
    unittest.main()
