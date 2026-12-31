"""Synthetic offline controls. No actual source file, test runner or network is used."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import lcov_offline as app


def trace(body, source="synthetic/source.rs"):
    return (f"SF:{source}\n{body}\nend_of_record\n").encode()


def evaluate(body):
    return app.evaluate(trace(body))


class CoverageTests(unittest.TestCase):
    def test_fixture_exact_seven_of_ten(self):
        result = app.evaluate((ROOT / "fixtures/synthetic-7-of-10.info").read_bytes())
        self.assertEqual(result["gate"], "indeterminate")
        self.assertEqual(result["verification"], "unverified_import")
        self.assertEqual(result["status"], "evaluated")
        metrics = result["metrics"]
        for name, found, hit, percent in (
            ("lines", 10, 7, "70.00"), ("branches", 4, 2, "50.00"),
            ("functions", 2, 1, "50.00"),
        ):
            with self.subTest(name=name):
                self.assertEqual(metrics[name]["recorded_found"], found)
                self.assertEqual(metrics[name]["recorded_known_hit"], hit)
                self.assertEqual(metrics[name]["coverage_percent"], percent)
                self.assertEqual(metrics[name]["status"], "declared_consistent")

    def test_zero_count_is_not_a_hit(self):
        lines = evaluate("DA:1,0\nLF:1\nLH:0")["metrics"]["lines"]
        self.assertEqual(lines["coverage_percent"], "0.00")
        self.assertEqual(lines["recorded_found"], 1)
        self.assertEqual(lines["recorded_known_hit"], 0)

    def test_absent_metric_never_zero_percentage(self):
        result = evaluate("DA:1,1\nLF:1\nLH:1")
        for name in ("branches", "functions"):
            metric = result["metrics"][name]
            self.assertEqual(metric["status"], "unknown")
            self.assertIsNone(metric["recorded_found"])
            self.assertIsNone(metric["coverage_percent"])

    def test_explicit_zero_instrumentation(self):
        result = evaluate("LF:0\nLH:0\nBRF:0\nBRH:0\nFNF:0\nFNH:0")
        for metric in result["metrics"].values():
            self.assertEqual(metric["status"], "not_instrumented")
            self.assertIsNone(metric["coverage_percent"])
            self.assertEqual(metric["recorded_found"], 0)

    def test_missing_totals_percent_null_even_all_hit(self):
        metric = evaluate("DA:1,1\nDA:2,1")["metrics"]["lines"]
        self.assertEqual(metric["status"], "partial")
        self.assertEqual(metric["recorded_known_hit"], 2)
        self.assertIsNone(metric["declared_found"])
        self.assertIsNone(metric["coverage_percent"])

    def test_one_missing_total_percent_null(self):
        result = evaluate("DA:1,1\nLF:1")["metrics"]["lines"]
        self.assertEqual(result["declared_found"], 1)
        self.assertIsNone(result["declared_hit"])
        self.assertIsNone(result["coverage_percent"])

    def test_partial_source_blocks_total_percentage(self):
        first = trace("DA:1,1\nLF:1\nLH:1", "a")
        second = trace("DA:1,1", "b")
        metric = app.evaluate(first + second)["metrics"]["lines"]
        self.assertEqual(metric["source_records_complete"], 1)
        self.assertEqual(metric["source_records_total"], 2)
        self.assertEqual(metric["status"], "partial")
        self.assertIsNone(metric["coverage_percent"])

    def test_weighted_counts_not_average_percent(self):
        first = trace("DA:1,1\nLF:1\nLH:1", "a")
        second = trace("DA:1,0\nDA:2,0\nDA:3,0\nLF:3\nLH:0", "b")
        metric = app.evaluate(first + second)["metrics"]["lines"]
        self.assertEqual(metric["declared_found"], 4)
        self.assertEqual(metric["declared_hit"], 1)
        self.assertEqual(metric["coverage_percent"], "25.00")

    def test_percentage_rounding(self):
        metric = evaluate("DA:1,1\nDA:2,1\nDA:3,0\nLF:3\nLH:2")["metrics"]["lines"]
        self.assertEqual(metric["coverage_percent"], "66.67")

    def test_empty_and_unknown(self):
        with self.assertRaisesRegex(app.Blocked, "no_coverage_records"):
            app.evaluate((ROOT / "fixtures/empty.info").read_bytes())
        result = evaluate("")
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(all(metric["coverage_percent"] is None for metric in result["metrics"].values()))

    def test_claim_mismatch_found(self):
        with self.assertRaisesRegex(app.InputError, "claimed_found_mismatch"):
            evaluate("DA:1,1\nLF:2\nLH:1")

    def test_claim_mismatch_hit(self):
        with self.assertRaisesRegex(app.InputError, "claimed_hit_mismatch"):
            evaluate("DA:1,0\nLF:1\nLH:1")

    def test_aggregate_cannot_cancel_per_source_mismatch(self):
        left = trace("DA:1,1\nLF:2\nLH:1", "a")
        right = trace("DA:1,1\nDA:2,0\nLF:1\nLH:1", "b")
        with self.assertRaisesRegex(app.InputError, "claimed_found_mismatch"):
            app.evaluate(left + right)

    def test_duplicate_source_not_merged(self):
        with self.assertRaisesRegex(app.InputError, "duplicate_source"):
            app.evaluate(trace("DA:1,1") + trace("DA:1,0"))

    def test_duplicate_details(self):
        for body in (
            "DA:1,0\nDA:1,1",
            "BRDA:1,0,0,1\nBRDA:1,0,0,0",
            "FN:1,a\nFN:2,a",
            "FN:1,a\nFNDA:1,a\nFNDA:0,a",
        ):
            with self.subTest(body=body), self.assertRaisesRegex(app.InputError, "duplicate_detail_record"):
                evaluate(body)

    def test_duplicate_claim(self):
        with self.assertRaisesRegex(app.InputError, "duplicate_claim"):
            evaluate("LF:0\nLF:0")

    def test_branch_dash_counts_as_known_not_hit(self):
        metric = evaluate("BRDA:1,0,0,-\nBRDA:1,0,1,0\nBRDA:2,0,0,3\nBRF:3\nBRH:1")["metrics"]["branches"]
        self.assertEqual(metric["coverage_percent"], "33.33")
        self.assertEqual(metric["recorded_unknown_hit"], 0)

    def test_branch_mismatch(self):
        with self.assertRaisesRegex(app.InputError, "claimed_hit_mismatch"):
            evaluate("BRDA:1,0,0,-\nBRF:1\nBRH:1")

    def test_function_unknown_hit_not_assumed_zero(self):
        result = app.evaluate((ROOT / "fixtures/partial.info").read_bytes())
        function = result["metrics"]["functions"]
        self.assertEqual(function["recorded_unknown_hit"], 1)
        self.assertEqual(function["status"], "partial")
        self.assertIsNone(function["coverage_percent"])
        self.assertIsNone(result["metrics"]["lines"]["coverage_percent"])

    def test_function_unknown_hit_impossible_claim(self):
        with self.assertRaisesRegex(app.InputError, "claimed_hit_mismatch"):
            evaluate("FN:1,a\nFNF:1\nFNH:2")

    def test_legacy_function_names_and_order(self):
        metric = evaluate("FNDA:2,namespace::f<int,int>\nFN:1,3,namespace::f<int,int>\nFNF:1\nFNH:1")["metrics"]["functions"]
        self.assertEqual(metric["coverage_percent"], "100.00")

    def test_function_without_definition_and_bad_range(self):
        with self.assertRaisesRegex(app.InputError, "function_count_without_definition"):
            evaluate("FNDA:1,ghost")
        with self.assertRaisesRegex(app.InputError, "invalid_function_range"):
            evaluate("FN:10,4,backwards")

    def test_function_totals_only_invalid_positive(self):
        with self.assertRaisesRegex(app.InputError, "claimed_found_mismatch"):
            evaluate("FNF:1\nFNH:1")

    def test_unsupported_extensions(self):
        for record in ("FNL:1,2", "FNA:1,2,3", "VER:1", "MCDC:private", "secret_tag:value"):
            with self.subTest(record=record), self.assertRaisesRegex(app.InputError, "unsupported_record"):
                evaluate(record)

    def test_malformed_records(self):
        for data in (
            b"DA:1,1\nend_of_record\n",
            b"SF:a\nDA:1,1\n",
            b"SF:a\nSF:b\nend_of_record\n",
            b"end_of_record\n",
            b"TN:private\n",
            b"SF:a\nTN:private\nend_of_record\n",
            b"SF:a\nnot_record\nend_of_record\n",
            b"SF:a\nDA:1,1\x00\nend_of_record\n",
            b"SF:\xff\nend_of_record\n",
        ):
            with self.subTest(data=data), self.assertRaises(app.InputError):
                app.evaluate(data)

    def test_invalid_numeric_fields(self):
        for body in ("DA:0,1", "DA:1,-1", "BRDA:1,x,1,0", "FN:0,a", "LF:1e1",
                     "LH:" + "9"*5000, "DA:1,1000000000001"):
            with self.subTest(body=body[:40]), self.assertRaises(app.InputError):
                evaluate(body)

    def test_limits(self):
        with self.assertRaisesRegex(app.InputError, "input_byte_limit"):
            app.evaluate(b"x" * (app.MAX_BYTES + 1))
        with patch.object(app, "MAX_LINE_BYTES", 10), self.assertRaisesRegex(app.InputError, "line_byte_limit"):
            app.evaluate(trace("DA:1,1", "synthetic_long"))
        with patch.object(app, "MAX_SOURCES", 1), self.assertRaisesRegex(app.InputError, "source_limit"):
            app.evaluate(trace("", "a") + trace("", "b"))
        with patch.object(app, "MAX_DETAIL_RECORDS", 1), self.assertRaisesRegex(app.InputError, "detail_record_limit"):
            evaluate("DA:1,1\nDA:2,1")
        with patch.object(app, "MAX_PHYSICAL_LINES", 3), self.assertRaisesRegex(app.InputError, "physical_line_limit"):
            evaluate("DA:1,1")

    def test_crlf_and_checksum(self):
        original = trace("DA:1,1,opaque-checksum\nLF:1\nLH:1")
        self.assertEqual(app.evaluate(original), app.evaluate(original.replace(b"\n", b"\r\n")))

    def test_public_aggregate_omits_names(self):
        text = b"TN:PrivateMarkerZ-Test\nSF:PrivateMarkerZ-path.rs\nDA:1,1,PrivateMarkerZ-checksum\nLF:1\nLH:1\nFN:1,PrivateMarkerZ-function\nFNDA:1,PrivateMarkerZ-function\nFNF:1\nFNH:1\nend_of_record\n"
        result = app.evaluate(text)
        self.assertNotIn("PrivateMarkerZ", json.dumps(result))

    def test_windows_path_guards_pure_only(self):
        for value in (r"\\server\share\file.info", r"\\?\C:\x.info", r"\\.\NUL",
                      "C:/temp/NUL.txt", "file.info:stream", "COM1", "//server/share/file.info"):
            with self.subTest(value=value), self.assertRaises(app.InputError):
                app.windows_local_path(value)
        app.windows_local_path("C:/temp/data.info")
        app.windows_local_path("relative/data.info")

    def run_cli(self, path):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "lcov_offline.py"), str(path)],
            capture_output=True, timeout=5, check=False,
        )

    def test_cli_good_and_empty(self):
        result = self.run_cli(ROOT / "fixtures/synthetic-7-of-10.info")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["metrics"]["lines"]["coverage_percent"], "70.00")
        self.assertEqual(result.stderr, b"")
        blocked = self.run_cli(ROOT / "fixtures/empty.info")
        self.assertEqual(blocked.returncode, 3)
        self.assertEqual(json.loads(blocked.stdout)["status"], "blocked")

    def test_missing_file_blocked_and_private_path_omitted(self):
        blocked = self.run_cli(ROOT / "fixtures/PrivateMarkerZ-absent.info")
        self.assertEqual(blocked.returncode, 3)
        value = json.loads(blocked.stdout)
        self.assertEqual(value["reason_code"], "input_unavailable")
        self.assertNotIn(b"PrivateMarkerZ", blocked.stdout + blocked.stderr)
        self.assertTrue(all(metric["coverage_percent"] is None for metric in value["metrics"].values()))

    def test_directory_input_invalid(self):
        invalid = self.run_cli(ROOT / "fixtures")
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(json.loads(invalid.stdout)["reason_code"], "input_not_regular")

    def test_cli_malformed_private_inputs_sanitized(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "PrivateMarkerZ-local.info"
            p.write_bytes(trace("PrivateMarkerZ:payload", "PrivateMarkerZ-source"))
            before = p.read_bytes()
            invalid = self.run_cli(p)
            self.assertEqual(invalid.returncode, 2)
            self.assertEqual(json.loads(invalid.stdout)["status"], "invalid")
            self.assertNotIn(b"PrivateMarkerZ", invalid.stdout + invalid.stderr)
            self.assertEqual(p.read_bytes(), before)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "mkfifo"), "POSIX special file controls")
    def test_fifo_symlink_oversized_path_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fifo = root / "fifo"
            os.mkfifo(fifo)
            link = root / "link.info"
            link.symlink_to(ROOT / "fixtures/synthetic-7-of-10.info")
            huge = root / "large.info"
            with huge.open("wb") as handle:
                handle.truncate(app.MAX_BYTES + 1)
            for path, reason in ((fifo, "input_not_regular"), (link, "input_not_regular"), (huge, "input_byte_limit")):
                with self.subTest(path=path.name):
                    result = self.run_cli(path)
                    self.assertEqual(result.returncode, 2)
                    value = json.loads(result.stdout)
                    self.assertEqual(value["reason_code"], reason)
                    self.assertEqual(result.stderr, b"")
                    self.assertIsNone(value["metrics"]["lines"]["coverage_percent"])


if __name__ == "__main__":
    unittest.main()
