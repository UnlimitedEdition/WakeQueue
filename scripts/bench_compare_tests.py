#!/usr/bin/env python3
"""Deterministic scope and arithmetic tests; no actual benchmark in the gate."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
import bench_compare as comparison


class PairedBenchmark(unittest.TestCase):
    def test_exact_median_and_nearest_rank(self):
        self.assertEqual(comparison.summarize_ns([3, 1, 2]), {
            "n": 3, "median_twice_ns": 4, "p95_ns": 3, "min_ns": 1, "max_ns": 3})
        self.assertEqual(comparison.summarize_ns([1, 2])["median_twice_ns"], 3)
        self.assertEqual(comparison.summarize_ns(list(range(1, 21)))["p95_ns"], 19)
        self.assertEqual(comparison.summarize_ns(list(range(1, 22)))["p95_ns"], 20)

    def test_invalid_sample_values(self):
        for samples in ([], [True], [-1], [1, "2"], [1.0]):
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                comparison.summarize_ns(samples)

    def test_output_count_validation(self):
        good = {"summary": {"total": 1}, "tasks": [{"attempts": [1, 2, 3]}]}
        comparison.validate_report(json.dumps(good).encode(), 1)
        for bad in ({"summary": {"total": 0}, "tasks": []},
                    {"summary": {"total": 1}, "tasks": [{"attempts": [1]}]}):
            with self.assertRaises(ValueError):
                comparison.validate_report(json.dumps(bad).encode(), 1)

    def test_different_output_suppresses_timing(self):
        with tempfile.TemporaryDirectory() as d:
            left = Path(d) / "left"
            right = Path(d) / "right"
            left.write_bytes(b"fixture left")
            right.write_bytes(b"fixture right")
            a = json.dumps({"summary": {"total": 1}, "tasks": [{"attempts": [1,2,3]}]}).encode()
            b = a + b" "
            with patch.object(comparison, "SIZES", (1,)), \
                 patch.object(comparison.subprocess, "check_output", side_effect=[a, b]), \
                 patch.object(comparison, "measure") as measure:
                result = comparison.run_pair(left, right, 3, 0)
            row = result["workloads"][0]
            self.assertFalse(row["output_bytes_equal"])
            self.assertIsNone(row["timing"])
            self.assertIsNone(row["samples_ns"])
            measure.assert_not_called()

    def test_direct_api_rejects_invalid_counts(self):
        for counts in ((2, 0), (3, -1), (True, 1), (1001, 0), (3, 21)):
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                comparison.run_pair(Path("left"), Path("right"), *counts)

    def test_input_mutation_refused_after_preflight(self):
        with tempfile.TemporaryDirectory() as d:
            left = Path(d) / "left"
            right = Path(d) / "right"
            left.write_bytes(b"fixture left")
            right.write_bytes(b"fixture right")
            def mutate(command, **kwargs):
                Path(command[2]).write_bytes(b"changed")
                return b"{}"
            with patch.object(comparison, "SIZES", (1,)),                  patch.object(comparison.subprocess, "check_output", side_effect=mutate):
                with self.assertRaisesRegex(ValueError, "input changed"):
                    comparison.run_pair(left, right, 3, 0)

    def test_executable_mutation_refused_after_pair(self):
        with tempfile.TemporaryDirectory() as d:
            left = Path(d) / "left"
            right = Path(d) / "right"
            left.write_bytes(b"fixture left")
            right.write_bytes(b"fixture right")
            output = json.dumps({"summary": {"total":1}, "tasks":[{"attempts":[1,2,3]}]}).encode()
            def mutate(command, directory):
                left.write_bytes(b"changed")
                return 1
            with patch.object(comparison, "SIZES", (1,)),                  patch.object(comparison.subprocess, "check_output", return_value=output),                  patch.object(comparison, "measure", side_effect=mutate):
                with self.assertRaisesRegex(ValueError, "executable changed"):
                    comparison.run_pair(left, right, 3, 0)

    def test_alternation_and_equal_workload(self):
        with tempfile.TemporaryDirectory() as d:
            left = Path(d) / "left"
            right = Path(d) / "right"
            left.write_bytes(b"fixture left")
            right.write_bytes(b"fixture right")
            output = json.dumps({"summary": {"total": 1}, "tasks": [{"attempts": [1,2,3]}]}).encode()
            with patch.object(comparison, "SIZES", (1,)), \
                 patch.object(comparison.subprocess, "check_output", return_value=output), \
                 patch.object(comparison, "measure", side_effect=[3,4,5,6,7,8,9,10]) as measure:
                result = comparison.run_pair(left, right, 3, 1)
            commands = [Path(c.args[0][0]).name for c in measure.call_args_list]
            self.assertEqual(commands, ["left", "right", "left", "right", "right", "left", "left", "right"])
            row = result["workloads"][0]
            self.assertEqual(row["samples_ns"], {"left": [5,8,9], "right": [6,7,10]})
            self.assertTrue(row["output_bytes_equal"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
