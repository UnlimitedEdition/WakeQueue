"""Tests of the offline evaluator only. No database/network is used."""
from __future__ import annotations

import copy
import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from decimal import Decimal
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fixture_builder as fixtures
import postgres_offline as app


class OfflineProjectionTests(unittest.TestCase):
    def setUp(self):
        self.data = fixtures.build()

    def result(self):
        return app.evaluate(self.data)

    @staticmethod
    def private_map(ids, prefix):
        return {f"{prefix}_{n:04d}": identity for n, identity in enumerate(sorted(set(ids)), 1)}

    def groups(self):
        result = self.result()["catalog"]["duplicate_definition_review"]
        mapping = self.private_map([x["id"] for x in self.data["catalog"]["indexes"]], "index")
        return [
            {**{k: v for k, v in group.items() if k != "index_refs"},
             "index_ids": [mapping[r] for r in group["index_refs"]]}
            for group in result
        ]

    def unused(self):
        mapping = self.private_map([x["id"] for x in self.data["catalog"]["indexes"]], "index")
        return {mapping[r["index_ref"]]: r for r in self.result()["catalog"]["zero_scan_review"]}

    def test_fixture_is_reproducible(self):
        path = ROOT / "fixtures" / "synthetic-v1.json"
        expected = json.dumps(self.data, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"
        self.assertEqual(path.read_text(encoding="utf-8"), expected)
        self.assertEqual(app.evaluate(app.bounded_json(path.read_bytes())), self.result())

    def test_exact_duplicate_is_candidate_only(self):
        matches = [g for g in self.groups() if g["status"] == "candidate"]
        self.assertEqual(matches, [{
            "index_ids": ["dup_a", "dup_b"], "status": "candidate",
            "reason_codes": ["identical_declared_definition"],
        }])

    def test_semantic_differences_do_not_group(self):
        groups = self.groups()
        grouped = {i for g in groups for i in g["index_ids"]}
        self.assertFalse(grouped & {
            "reverse_order", "different_sort", "partial", "expression", "included",
            "other_opclass", "other_collation", "different_options", "unique_plain",
            "unique_nulls",
        })

    def test_constraint_owned_group_not_actionable(self):
        group = next(g for g in self.groups() if "constraint_owned" in g["index_ids"])
        self.assertEqual(group["status"], "unknown")
        self.assertIn("constraint_owned_or_unknown", group["reason_codes"])
        self.assertEqual(self.unused()["constraint_owned"]["status"], "unknown")

    def test_invalid_index_never_candidate(self):
        group = next(g for g in self.groups() if "invalid_index" in g["index_ids"])
        self.assertEqual(group["status"], "unknown")
        self.assertIn("index_not_ready_valid_live", group["reason_codes"])

    def test_unknown_constraint_and_definition(self):
        self.data["catalog"]["indexes"][0]["constraint"] = "unknown"
        self.data["catalog"]["indexes"][1]["definition_complete"] = False
        group = next(g for g in self.groups() if "dup_a" in g["index_ids"])
        self.assertEqual(group["status"], "unknown")
        self.assertEqual(group["reason_codes"], ["constraint_owned_or_unknown", "definition_incomplete"])

    def test_scan_candidate_requires_known_sufficient_observation(self):
        unused = self.unused()
        self.assertEqual(unused["dup_a"]["status"], "candidate")
        self.assertEqual(unused["short_observation"]["reason_codes"], ["observation_below_declared_minimum"])
        self.assertEqual(unused["uncertain_stats"]["reason_codes"], ["statistics_unknown_or_reset_unaligned"])
        self.assertEqual(unused["active_reads"]["reason_codes"], ["positive_scan_count"])

    def test_non_btree_is_unknown(self):
        self.data["catalog"]["indexes"][0]["method"] = "gin"
        self.assertIn("unsupported_method", self.unused()["dup_a"]["reason_codes"])

    def test_unique_nulls_version_inconsistent(self):
        self.data["catalog"]["server_major"] = 14
        with self.assertRaises(app.InputError):
            self.result()

    def test_include_order_and_expression_partial_identity(self):
        for changes in (
            {"includes": ["one", "two"]},
            {"predicate_id": "condition_a"},
            {"keys": [fixtures.key("exp_a", kind="expression")]},
        ):
            with self.subTest(changes=changes):
                a = fixtures.index("a", **changes)
                b = copy.deepcopy(a)
                b["id"] = "b"
                self.data["catalog"]["indexes"] = [a, b]
                self.assertEqual(self.groups()[0]["status"], "candidate")
                if "includes" in changes:
                    b["includes"] = ["two", "one"]
                elif "predicate_id" in changes:
                    b["predicate_id"] = "condition_b"
                else:
                    b["keys"][0]["identity"] = "exp_b"
                self.assertEqual(self.groups(), [])

    def test_estimate_only_does_not_diagnose_seq_scan(self):
        nodes = self.result()["plans"][0]["nodes"]
        self.assertEqual(nodes[0]["status"], "unknown")
        self.assertEqual(nodes[0]["node_type"], "Seq Scan")
        self.assertIsNone(nodes[0]["actual_rows_per_execution"])

    def test_plan_divergence_per_execution_and_unexecuted(self):
        nodes = self.result()["plans"][1]["nodes"]
        self.assertEqual(nodes[0]["status"], "candidate")
        self.assertEqual(nodes[0]["ratio"], 1000.0)
        self.assertEqual(nodes[1]["status"], "observed")
        self.assertEqual(nodes[1]["actual_loops"], 100)
        self.assertEqual(nodes[1]["ratio"], 1.0)
        self.assertEqual(nodes[2]["reason_code"], "node_not_executed")
        self.assertEqual(nodes[3]["status"], "observed")

    def test_plan_divergence_with_zero_and_tiny_denominator(self):
        for estimated in (0, Decimal("1e-18")):
            self.data["plans"][1]["root"]["Plan Rows"] = estimated
            node = self.result()["plans"][1]["nodes"][0]
            self.assertEqual(node["status"], "candidate")
            if estimated == 0:
                self.assertIsNone(node["ratio"])
            else:
                self.assertGreater(node["ratio"], 1e20)
            json.dumps(node, allow_nan=False)

    def test_plan_rejects_conflicting_measurements(self):
        self.data["plans"][0]["root"]["Actual Rows"] = 1
        self.data["plans"][0]["root"]["Actual Loops"] = 1
        with self.assertRaises(app.InputError):
            self.result()

    def test_repeated_query_growth_detected(self):
        trace = self.result()["traces"][0]
        repeated = next(q for q in trace["query_reviews"] if q["query_ref"] == "query_0001")
        self.assertEqual(trace["status"], "candidate")
        self.assertEqual(repeated["status"], "candidate")
        self.assertEqual(repeated["small_median_calls"], 10)
        self.assertEqual(repeated["large_median_calls"], 60)
        self.assertEqual(trace["total_median_sql_calls_by_rows"], {"10": 11, "60": 61})

    def test_constant_query_count_no_candidate_but_not_pass(self):
        trace = self.result()["traces"][1]
        self.assertEqual(trace["status"], "observed")
        self.assertTrue(all(q["status"] == "observed" for q in trace["query_reviews"]))
        self.assertEqual(trace["total_median_sql_calls_by_rows"], {"10": 2, "60": 2})

    def test_bad_correlation_is_unknown(self):
        trace = self.result()["traces"][2]
        self.assertEqual(trace["status"], "unknown")
        self.assertIn("request_correlation_mismatch", trace["reason_codes"])
        self.assertEqual(trace["query_reviews"], [])

    def test_partial_trace_unknown(self):
        self.data["traces"][0]["requests"][0]["complete"] = False
        trace = self.result()["traces"][0]
        self.assertEqual(trace["status"], "unknown")
        self.assertIn("failed_or_incomplete_request", trace["reason_codes"])

    def test_context_mismatch_unknown(self):
        self.data["traces"][0]["requests"][0]["context_id"] = "different_fixture"
        trace = self.result()["traces"][0]
        self.assertEqual(trace["status"], "unknown")
        self.assertIn("route_context_or_row_count_mismatch", trace["reason_codes"])

    def test_insufficient_replicates_unknown(self):
        self.data["traces"][0]["requests"].pop()
        trace = self.result()["traces"][0]
        self.assertEqual(trace["status"], "unknown")
        self.assertIn("insufficient_replicates", trace["reason_codes"])

    def test_zero_events_unknown(self):
        for request in self.data["traces"][0]["requests"]:
            request["queries"] = []
        trace = self.result()["traces"][0]
        self.assertEqual(trace["status"], "unknown")
        self.assertIn("no_correlated_query_events", trace["reason_codes"])

    def test_duplicate_invocations_rejected(self):
        q = self.data["traces"][0]["requests"][0]["queries"]
        q[1]["invocation_id"] = q[0]["invocation_id"]
        with self.assertRaises(app.InputError):
            self.result()

    def test_one_outlier_does_not_create_candidate(self):
        requests = self.data["traces"][0]["requests"]
        requests[2]["queries"] = requests[2]["queries"][:2]
        trace = self.result()["traces"][0]
        self.assertEqual(trace["status"], "observed")

    def test_invalid_raw_parameter_field_rejected(self):
        raw = (ROOT / "fixtures" / "invalid-raw-field.json").read_bytes()
        with self.assertRaises(app.InputError):
            app.evaluate(app.bounded_json(raw))

    def test_nonfinite_duplicate_and_limits(self):
        for raw in (b'{"schema_version":1,"schema_version":1}', b'NaN', b'1e400', b'[' * 50 + b']' * 50, b' ' * (app.MAX_BYTES + 1)):
            with self.subTest(case=raw[:80]):
                with self.assertRaises(app.InputError):
                    app.bounded_json(raw)

    def test_type_and_id_validation(self):
        self.data["catalog"]["indexes"][0]["stats"]["scans"] = True
        with self.assertRaises(app.InputError):
            self.result()
        self.data = fixtures.build()
        self.data["catalog"]["indexes"][0]["id"] = "raw sql or name"
        with self.assertRaises(app.InputError):
            self.result()

    def test_source_not_live_and_no_database_claims(self):
        out = self.result()
        self.assertFalse(out["database_connected"])
        self.assertFalse(out["sql_executed"])
        self.assertFalse(out["database_mutated"])
        self.assertEqual(out["evidence"], "offline_projection_unverified")
        self.data["source"] = "live"
        with self.assertRaises(app.InputError):
            self.result()

    def test_one_empty_request_trace_unknown(self):
        self.data["traces"][0]["requests"][0]["queries"] = []
        trace = self.result()["traces"][0]
        self.assertEqual(trace["status"], "unknown")
        self.assertIn("query_events_absent_in_request", trace["reason_codes"])

    def test_exact_growth_threshold_below_at_above(self):
        for large_calls, expected_status in ((8, "observed"), (9, "candidate"), (10, "candidate")):
            with self.subTest(large_calls=large_calls):
                self.data["traces"][0] = fixtures.trace("repeated", "repeated")
                tr = self.data["traces"][0]
                tr["policy"]["min_growth_per_row"] = Decimal("0.14")
                tr["policy"]["min_large_calls"] = 2
                for req in tr["requests"]:
                    n = 2 if req["rows_returned"] == 10 else large_calls
                    # Retain the base event plus precisely n detail events.
                    req["queries"] = req["queries"][:n + 1]
                result = self.result()["traces"][0]
                self.assertEqual(result["status"], expected_status)
                self.assertEqual(result["declared_policy"]["min_growth_per_row"], "7/50")

    def test_exact_plan_threshold_below_at_above(self):
        plan = self.data["plans"][1]
        plan["divergence_ratio"] = Decimal("1.14")
        plan["min_row_difference"] = 1
        plan["root"]["Plan Rows"] = 50
        for actual, expected in (("56.99", "observed"), ("57", "candidate"), ("57.01", "candidate")):
            with self.subTest(actual=actual):
                plan["root"]["Actual Rows"] = Decimal(actual)
                result = self.result()["plans"][1]
                self.assertEqual(result["nodes"][0]["status"], expected)
                self.assertEqual(result["declared_divergence_ratio"], "57/50")

    def test_all_identifier_outputs_are_ordinals(self):
        marker = "PrivateMarkerZ"
        # Rename every accepted identifier position, preserving equivalence.
        for index in self.data["catalog"]["indexes"]:
            for col in ("id", "relation_id", "options_id", "predicate_id"):
                if index[col] is not None:
                    index[col] = marker + index[col]
            index["includes"] = [marker + x for x in index["includes"]]
            for k in index["keys"]:
                for col in ("identity", "opclass_id", "collation_id"):
                    if k[col] is not None:
                        k[col] = marker + k[col]
        for plan in self.data["plans"]:
            plan["id"] = marker + plan["id"]
        for trace in self.data["traces"]:
            for col in ("id", "route_id", "context_id"):
                trace[col] = marker + trace[col]
            for req in trace["requests"]:
                for col in ("id", "route_id", "context_id"):
                    req[col] = marker + req[col]
                for query in req["queries"]:
                    for col in ("invocation_id", "request_id", "query_id"):
                        query[col] = marker + query[col]
        encoded = json.dumps(self.result(), sort_keys=True)
        self.assertNotIn(marker, encoded)
        self.assertTrue(all(x["index_ref"].startswith("index_") for x in self.result()["catalog"]["zero_scan_review"]))
        self.assertTrue(all(x["plan_ref"].startswith("plan_") for x in self.result()["plans"]))
        self.assertTrue(all(x["trace_ref"].startswith("trace_") and x["route_ref"].startswith("route_") for x in self.result()["traces"]))
        self.assertTrue(all(q["query_ref"].startswith("query_") for t in self.result()["traces"] for q in t["query_reviews"]))

    def test_decimal_parser_preserves_boundary(self):
        number = app.bounded_json(b"0.14")
        self.assertEqual(number, Decimal("0.14"))
        for raw in (b"0.0000000000000000001", b"0.123456789012345678901234567890123"):
            with self.subTest(raw=raw):
                with self.assertRaises(app.InputError):
                    app.bounded_json(raw)

    def test_bounded_integer_tokens_before_conversion(self):
        for raw in (b"9" * 21, b"-" + b"9" * 21, b"1" * 5000):
            with self.subTest(length=len(raw)):
                with self.assertRaisesRegex(app.InputError, "integer token digit limit exceeded"):
                    app.bounded_json(raw)
        self.assertEqual(app.bounded_json(b"12345678901234567890"), 12345678901234567890)

    def test_regular_file_safety(self):
        self.assertEqual(app.evaluate(app.read_projection(ROOT / "fixtures" / "synthetic-v1.json")), self.result())
        with self.assertRaises(app.InputError):
            app.read_projection(ROOT / "fixtures")
        if Path("/dev/null").exists():
            with self.assertRaises(app.InputError):
                app.read_projection(Path("/dev/null"))

    def test_opened_file_identity_must_match(self):
        original = ROOT / "fixtures" / "synthetic-v1.json"
        stat = original.lstat()
        changed = SimpleNamespace(st_mode=stat.st_mode, st_size=stat.st_size,
                                  st_dev=stat.st_dev, st_ino=stat.st_ino + 1)
        with patch("postgres_offline.os.fstat", return_value=changed), self.assertRaisesRegex(app.InputError, "identity changed"):
            app.read_projection(original)

    def test_windows_local_file_path_guard_without_io(self):
        for value in (
            r"\\server\share\file.json", r"\\?\C:\x.json", r"\\.\NUL",
            "C:/temp/NUL.txt", "file.json:stream", "COM1", "LPT3.txt", "C:/AUX/file.json", "//server/share/file.json",
        ):
            with self.subTest(value=value):
                with self.assertRaises(app.InputError):
                    app.windows_local_path(value)
        for value in ("C:/temp/data.json", "relative/input.json", r"C:\folder\readings.json"):
            app.windows_local_path(value)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "mkfifo"), "POSIX special-file test")
    def test_fifo_symlink_and_oversized_file_rejected(self):
        with tempfile.TemporaryDirectory(prefix="wq-db-test-") as directory:
            base = Path(directory)
            fifo = base / "fifo"
            os.mkfifo(fifo)
            link = base / "link.json"
            link.symlink_to(ROOT / "fixtures" / "synthetic-v1.json")
            large = base / "large.json"
            with large.open("wb") as stream:
                stream.truncate(app.MAX_BYTES + 1)
            for candidate in (fifo, link, large):
                with self.subTest(kind=candidate.name):
                    with self.assertRaises(app.InputError):
                        app.read_projection(candidate)
                    process = subprocess.run([sys.executable, "-B", str(ROOT / "postgres_offline.py"), str(candidate)],
                                             capture_output=True, timeout=2)
                    self.assertEqual(process.returncode, 2)
                    self.assertEqual(process.stdout, b"")

    def test_cli_success_deterministic(self):
        args = [sys.executable, "-B", str(ROOT / "postgres_offline.py"), str(ROOT / "fixtures" / "synthetic-v1.json")]
        a = subprocess.run(args, capture_output=True, check=True, timeout=5)
        b = subprocess.run(args, capture_output=True, check=True, timeout=5)
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(json.loads(a.stdout), self.result())
        self.assertEqual(a.stderr, b"")

    def test_cli_rejects_invalid_without_echoing_raw_values(self):
        args = [sys.executable, "-B", str(ROOT / "postgres_offline.py"), str(ROOT / "fixtures" / "invalid-raw-field.json")]
        proc = subprocess.run(args, capture_output=True, timeout=5)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, b"")
        self.assertIn(b"invalid projection:", proc.stderr)
        self.assertNotIn(b"unsupported_field", proc.stderr)

    def test_missing_file_and_directory_not_success(self):
        for path in (ROOT / "nonexistent", ROOT / "fixtures"):
            proc = subprocess.run([sys.executable, "-B", str(ROOT / "postgres_offline.py"), str(path)], capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, b"")


if __name__ == "__main__":
    unittest.main()
