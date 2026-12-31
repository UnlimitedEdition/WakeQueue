from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import db_growth as app
from fixture_builder import build, relation, snapshot


class GrowthTests(unittest.TestCase):
    def setUp(self):
        self.data = build()

    def result(self):
        return app.evaluate(self.data)

    def records(self, interval):
        aliases = {f"relation_{i:04d}": k for i, k in enumerate(sorted({
            r["id"] for s in self.data["snapshots"] for r in s["relations"]
        }), 1)}
        return {aliases[r["relation_ref"]]: r for r in self.result()["intervals"][interval]["relations"]}

    def test_fixture_reproducible_and_known_first_interval(self):
        self.assertEqual(app.load_json((ROOT/"fixtures/synthetic.json").read_bytes()), self.data)
        result = self.result()
        self.assertEqual(result["snapshot_count"], 7)
        self.assertEqual(result["intervals"][0]["status"], "partial")
        self.assertEqual(result["intervals"][0]["elapsed_seconds"], 3600)

    def test_exact_positive_zero_and_negative_deltas(self):
        rows = self.records(0)
        self.assertEqual(rows["grow"]["delta_bytes"], {"table":120,"index":30,"total":150})
        self.assertEqual(rows["grow"]["observed_rate_bytes_per_second"], {"numerator":1,"denominator":24})
        self.assertEqual(rows["zero"]["direction"], "unchanged")
        self.assertEqual(rows["zero"]["observed_rate_bytes_per_second"], {"numerator":0,"denominator":1})
        self.assertEqual(rows["drop"]["direction"], "decrease")
        self.assertEqual(rows["drop"]["observed_rate_bytes_per_second"], {"numerator":-1,"denominator":180})

    def test_no_zero_fabrication_for_missing_relation(self):
        rows=self.records(0)
        for identity in ("new","lost"):
            self.assertEqual(rows[identity]["status"], "unknown")
            self.assertEqual(rows[identity]["reason_codes"], ["relation_missing_at_endpoint"])
            self.assertIsNone(rows[identity]["delta_bytes"])

    def test_maintenance_decrease_no_rate(self):
        row=self.records(1)["grow"]
        self.assertEqual(row["status"], "observed_after_maintenance")
        self.assertEqual(row["direction"], "decrease")
        self.assertEqual(row["delta_bytes"], {"table":-220,"index":-20,"total":-240})
        self.assertIsNone(row["observed_rate_bytes_per_second"])

    def test_reset_interval_unknown(self):
        self.assertIn("measurement_reset",self.result()["intervals"][2]["reason_codes"])
        for row in self.records(2).values():
            self.assertEqual(row["status"],"unknown")
            self.assertIsNone(row["delta_bytes"])

    def test_unknown_snapshot_not_bridged(self):
        first=self.result()["intervals"][3]
        second=self.result()["intervals"][4]
        self.assertIn("snapshot_coverage_unknown",first["reason_codes"])
        self.assertIn("snapshot_coverage_unknown",second["reason_codes"])
        self.assertEqual(first["to_snapshot_ref"],second["from_snapshot_ref"])
        self.assertEqual(len(self.result()["intervals"]),6)

    def test_schema_changed_and_gap(self):
        self.assertIn("schema_changed", self.result()["intervals"][4]["reason_codes"])
        self.assertIn("gap_exceeds_declared_limit", self.result()["intervals"][5]["reason_codes"])
        self.assertEqual(self.records(5)["grow"]["status"],"unknown")

    def test_stale_as_of_is_explicit(self):
        self.assertEqual(self.result()["latest_freshness"]["status"],"stale")
        self.assertEqual(self.result()["latest_freshness"]["age_seconds"],7200)
        self.data["as_of_utc"]="2026-01-01T09:00:00Z"
        self.assertEqual(self.result()["latest_freshness"]["status"],"within_declared_age_limit")

    def test_changed_scope_and_relation_identity(self):
        self.data["snapshots"][1]["scope_id"]="different"
        self.assertIn("scope_changed",self.records(0)["grow"]["reason_codes"])
        self.data["snapshots"][1]["scope_id"]="scope-v1"
        self.data["snapshots"][1]["relations"][0]["identity_id"]="version-v2"
        self.assertEqual(self.records(0)["grow"]["reason_codes"],["relation_identity_changed"])

    def test_unknown_units_not_assumed_bytes(self):
        self.data["snapshots"][1]["units"]="unknown"
        self.data["snapshots"][1]["coverage"]="unknown"
        self.data["snapshots"][1]["relations"]=[]
        self.assertIn("units_unknown",self.result()["intervals"][0]["reason_codes"])

    def test_unknown_relation_measurements(self):
        self.data["snapshots"][1]["relations"][0]=relation("grow",None,None,coverage="unknown")
        self.assertEqual(self.records(0)["grow"]["reason_codes"],["relation_coverage_unknown"])
        self.data["snapshots"][1]["relations"][0]["table_bytes"]=0
        self.assertEqual(self.result()["reason_code"],"unknown_coverage_has_measurement")

    def test_unknown_scope_identity_or_maintenance(self):
        self.data["snapshots"][1]["scope_id"]=None
        self.data["snapshots"][1]["relations"][0]["identity_id"]=None
        self.data["snapshots"][1]["maintenance"]="unknown"
        self.assertEqual(self.records(0)["grow"]["reason_codes"],
                         ["maintenance_status_unknown","relation_identity_unknown","scope_unknown"])

    def test_nonmonotonic_duplicate_or_future_is_inconclusive(self):
        self.data["snapshots"][1]["at_utc"]=self.data["snapshots"][0]["at_utc"]
        self.assertEqual(self.result()["reason_code"],"duplicate_or_nonmonotonic_timestamp")
        self.data=build();self.data["snapshots"][1]["at_utc"]="2025-12-31T23:59:59Z"
        self.assertEqual(self.result()["reason_code"],"duplicate_or_nonmonotonic_timestamp")
        self.data=build();self.data["snapshots"][-1]["at_utc"]="2026-01-01T11:00:00Z"
        self.assertEqual(self.result()["reason_code"],"snapshot_after_declared_as_of")

    def test_duplicate_relation_is_inconclusive(self):
        self.data["snapshots"][0]["relations"].append(deepcopy(self.data["snapshots"][0]["relations"][0]))
        self.assertEqual(self.result()["reason_code"],"duplicate_relation_id")

    def test_invalid_size_and_unsupported_units(self):
        for value in (True,-1,app.MAX_BYTES_VALUE+1,"100"):
            self.data["snapshots"][0]["relations"][0]["table_bytes"]=value
            self.assertEqual(self.result()["reason_code"],"invalid_table_bytes")
        self.data=build();self.data["snapshots"][0]["units"]="kilobytes"
        self.assertEqual(self.result()["reason_code"],"unsupported_units")

    def test_large_integer_exact_rate_and_bounds(self):
        self.data["snapshots"]= [
            snapshot("2026-01-01T00:00:00Z",[relation("large",0,0)],"initial"),
            snapshot("2026-01-01T00:00:03Z",[relation("large",app.MAX_BYTES_VALUE,app.MAX_BYTES_VALUE)]),
        ]
        row=self.records(0)["large"]
        total=2*app.MAX_BYTES_VALUE
        self.assertEqual(row["delta_bytes"]["total"],total)
        rate=row["observed_rate_bytes_per_second"]
        self.assertEqual(rate["numerator"]*3,total*rate["denominator"])

    def test_missing_policy_and_initial_maintenance(self):
        del self.data["policy"]["max_gap_seconds"]
        self.assertEqual(self.result()["status"],"inconclusive")
        self.data=build();self.data["snapshots"][0]["maintenance"]="reset"
        self.assertEqual(self.result()["reason_code"],"invalid_maintenance_flag")

    def test_insufficient_observations_and_empty_scope(self):
        self.data["snapshots"]=[]
        self.assertEqual(self.result()["status"],"insufficient_observations")
        self.assertEqual(self.result()["latest_freshness"]["status"],"unknown")
        self.data=build();self.data["snapshots"]=self.data["snapshots"][:1]
        self.assertEqual(self.result()["intervals"],[])
        self.data["snapshots"].append(snapshot("2026-01-01T01:00:00Z",[]))
        self.data["snapshots"][0]["relations"]=[]
        self.assertEqual(self.result()["intervals"][0]["reason_codes"],["no_relations_observed"])

    def test_all_relation_pairs_unknown_interval_not_partial(self):
        self.data["snapshots"]=[snapshot("2026-01-01T00:00:00Z",[relation("old",1,0)],"initial"),
                                snapshot("2026-01-01T01:00:00Z",[relation("new",1,0)])]
        self.assertEqual(self.result()["intervals"][0]["status"],"unknown")

    def test_private_markers_and_timestamps_absent(self):
        marker="PrivateMarkerZX"
        for snap in self.data["snapshots"]:
            snap["scope_id"]=marker+snap["scope_id"]
            snap["schema_id"]=marker+snap["schema_id"]
            for row in snap["relations"]:
                row["id"]=marker+row["id"]
                row["identity_id"]=marker+row["identity_id"]
        original=deepcopy(self.data)
        report=json.dumps(self.result(),sort_keys=True)
        self.assertNotIn(marker,report)
        self.assertNotIn("2026-01-01T",report)
        self.assertEqual(self.data,original)
        self.assertEqual(report,json.dumps(self.result(),sort_keys=True))

    def test_invalid_timestamp_and_no_source(self):
        self.data["snapshots"][0]["at_utc"]="2026-02-31T00:00:00Z"
        self.assertEqual(self.result()["reason_code"],"invalid_utc_timestamp")
        self.data=build();self.data["source"]="live"
        self.assertEqual(self.result()["reason_code"],"unsupported_source")

    def test_bounded_malformed_json(self):
        for raw in (b'{"x":1,"x":2}',b'\xff',b'NaN',b'1.0',b'9'*5000,b'['*25+b']'*25,b' '*(app.MAX_INPUT+1)):
            with self.subTest(sample=raw[:30]):
                with self.assertRaises(app.InputIssue):
                    app.load_json(raw)

    def test_cli_and_no_actual_database_or_forecast(self):
        args=[sys.executable,"-B",str(ROOT/"db_growth.py")]
        for fixture,code in (("synthetic.json",0),("malformed.json",2)):
            proc=subprocess.run(args,input=(ROOT/"fixtures"/fixture).read_bytes(),capture_output=True,timeout=5)
            self.assertEqual(proc.returncode,code)
            self.assertEqual(proc.stderr,b"")
            report=json.loads(proc.stdout)
            self.assertFalse(report["database_connected"])
            self.assertFalse(report["sql_executed"])
            if code==0:self.assertFalse(report["forecast_generated"])
        proc=subprocess.run(args+["PrivateMarkerZX"],capture_output=True,timeout=5)
        self.assertEqual(proc.returncode,2)
        self.assertNotIn(b"PrivateMarkerZX",proc.stdout+proc.stderr)


if __name__=="__main__":
    unittest.main()
