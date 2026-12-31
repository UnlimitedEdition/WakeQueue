from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE))
from fixture_builder import build, declaration, episode, sample, wait
import lock_observation as audit


def known(tx=None, waiting=None):
    return declaration(
        [episode("a", 0, 1000), episode("b", 0, 1000)] if tx is None else tx,
        [wait("a", "a", 100, 200, blocker_sample=sample(150, ("b",)))]
        if waiting is None else waiting,
    )


class LockTests(unittest.TestCase):
    def test_frozen_fixture_counts(self):
        raw = (MODULE / "fixtures/synthetic.json").read_bytes()
        self.assertEqual(audit.decode(raw), build())
        result, status = audit.run(raw)
        self.assertEqual(status, 0)
        self.assertEqual(result["counts"], {
            "transactions": {"duration_kinds": {"exact": 2, "lower_bound": 3, "unknown": 2},
                             "threshold_states": {"reached": 2, "not_reached": 1, "unknown": 4}},
            "waits": {"duration_kinds": {"exact": 4, "lower_bound": 3, "unknown": 1},
                      "threshold_states": {"reached": 5, "not_reached": 1, "unknown": 2}},
            "waiter_bounds": {"within_declared_bounds": 4, "unknown": 4},
            "blocker_samples": {"declared_complete": 3, "partial": 3, "unknown": 0, "missing": 2},
        })
        self.assertEqual(result["evaluation_coverage"], "partial")

    def test_threshold_below_at_above(self):
        raw = known(waiting=[wait(f"w{i}", "a", 10, 10+elapsed) for i, elapsed in enumerate((99, 100, 101))])
        rows = audit.evaluate(raw)["waits"]
        self.assertEqual([row["duration"] for row in rows], [
            {"kind": "exact", "elapsed_ms": 99, "threshold_state": "not_reached"},
            {"kind": "exact", "elapsed_ms": 100, "threshold_state": "reached"},
            {"kind": "exact", "elapsed_ms": 101, "threshold_state": "reached"},
        ])

    def test_known_zero_duration(self):
        raw = known(waiting=[wait("w", "a", 500, 500)])
        self.assertEqual(audit.evaluate(raw)["waits"][0]["duration"],
                         {"kind": "exact", "elapsed_ms": 0, "threshold_state": "not_reached"})

    def test_open_lower_bound_reached_or_unknown(self):
        raw = known(tx=[episode("a", 0, end_state="open_at_window_end")],
                    waiting=[wait(f"w{i}", "a", start, end_state="open_at_window_end")
                             for i, start in enumerate((899, 900, 901, 1000))])
        rows = audit.evaluate(raw)["waits"]
        self.assertEqual([row["duration"] for row in rows], [
            {"kind": "lower_bound", "elapsed_ms": 101, "threshold_state": "reached"},
            {"kind": "lower_bound", "elapsed_ms": 100, "threshold_state": "reached"},
            {"kind": "lower_bound", "elapsed_ms": 99, "threshold_state": "unknown"},
            {"kind": "lower_bound", "elapsed_ms": 0, "threshold_state": "unknown"},
        ])

    def test_carry_in_known_lower_bound_and_unknown_actual_start(self):
        raw = known(tx=[episode("a", start_state="before_window", end_state="open_at_window_end")],
                    waiting=[wait(f"w{i}", "a", end=end, start_state="before_window")
                             for i, end in enumerate((99, 100, 101))])
        rows = audit.evaluate(raw)["waits"]
        self.assertEqual([row["duration"]["threshold_state"] for row in rows], ["unknown", "reached", "reached"])
        self.assertEqual([row["duration"]["kind"] for row in rows], ["lower_bound"]*3)
        self.assertEqual([row["waiter_bounds"] for row in rows], ["unknown"]*3)

    def test_unknown_start_or_end_does_not_manufacture_zero_or_duration(self):
        raw = known(waiting=[
            wait("a", "a", end=500, start_state="unknown"),
            wait("b", "a", start_state="unknown", end_state="open_at_window_end"),
            wait("c", "a", 100, end_state="unknown"),
            wait("d", "a", 200),  # Declared completed, timing unreported.
        ])
        result = audit.evaluate(raw)
        self.assertEqual(result["counts"]["waits"]["duration_kinds"]["unknown"], 4)
        self.assertTrue(all(row["duration"]["elapsed_ms"] is None for row in result["waits"]))
        self.assertEqual(result["counts"]["waits"]["threshold_states"]["unknown"], 4)

    def test_all_known_complete_coverage_no_health_verdict(self):
        result = audit.evaluate(known())
        self.assertEqual(result["evaluation_coverage"], "complete_declared_observations")
        self.assertEqual(result["waits"][0]["waiter_bounds"], "within_declared_bounds")
        self.assertEqual(result["waits"][0]["blocker_sample"]["state"], "declared_complete")
        self.assertEqual(result["whole_scope_verdict"], "not_established")
        self.assertIs(result["deadlock_verified"], False)

    def test_missing_waiter_partial_retains_independent_elapsed(self):
        raw = declaration([], [wait("w", "unlisted", 100, 200)],
                          tx_coverage="partial")
        result = audit.evaluate(raw)
        row = result["waits"][0]
        self.assertEqual(row["duration"]["threshold_state"], "reached")
        self.assertIsNone(row["waiter_transaction_ref"])
        self.assertEqual(row["waiter_bounds"], "unknown")
        raw["window"]["transaction_coverage"] = "complete"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "transaction_reference_absent_complete_inventory")

    def test_blocker_missing_in_partial_inventory(self):
        raw = known(waiting=[wait("w", "a", 0, 100, blocker_sample=sample(50, ("b", "unlisted")))])
        raw["window"]["transaction_coverage"] = "partial"
        row = audit.evaluate(raw)["waits"][0]["blocker_sample"]
        self.assertEqual(row["state"], "partial")
        self.assertEqual(row["unresolved_reference_count"], 1)
        self.assertEqual(row["declared_reference_count"], 2)
        self.assertEqual(row["listed_transaction_refs"], ["transaction_0002"])
        raw["window"]["transaction_coverage"] = "complete"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "transaction_reference_absent_complete_inventory")

    def test_missing_unknown_partial_and_explicit_empty_samples(self):
        words = (None, sample(150, (), "unknown"), sample(150, (), "partial"), sample(150))
        expected = ("missing", "unknown", "partial", "declared_complete")
        for observation, state in zip(words, expected):
            row = audit.evaluate(known(waiting=[
                wait("w", "a", 100, 200, blocker_sample=observation)
            ]))["waits"][0]["blocker_sample"]
            self.assertEqual(row["state"], state)
            self.assertEqual(row["declared_reference_count"], None if state in ("missing", "unknown") else 0)

    def test_blocker_unknown_bounds_remain_partial(self):
        case = known(tx=[episode("a", 0, 1000), episode("b", 10, end_state="unknown")])
        row = audit.evaluate(case)["waits"][0]["blocker_sample"]
        self.assertEqual(row["state"], "partial")
        self.assertEqual(row["unknown_blocker_bounds_count"], 1)
        self.assertEqual(row["unresolved_reference_count"], 0)

    def test_episode_time_contradictions(self):
        for tx, reason in (
            (episode("a", 201, 200), "episode_time_reversed"),
            (episode("a", -1, 200), "time_outside_window"),
            (episode("a", 100, 1001), "time_outside_window"),
            (episode("a", None, 200), "inconsistent_start_time"),
            (episode("a", 100, 200, start_state="before_window"), "inconsistent_start_time"),
            (episode("a", 100, 200, end_state="open_at_window_end"), "inconsistent_end_time"),
            (episode("a", 100, 200, end_state="unknown"), "inconsistent_end_time"),
        ):
            with self.subTest(reason=reason, tx=tx):
                self.assertEqual(audit.evaluate(known(tx=[tx], waiting=[]))["reason_code"], reason)

    def test_wait_chronology_outside_waiter(self):
        cases = (
            (episode("a", 100, 800), wait("w", "a", 99, 300), "wait_outside_waiter_bounds"),
            (episode("a", 100, 800), wait("w", "a", 100, 801), "wait_outside_waiter_bounds"),
            (episode("a", 0, 800), wait("w", "a", 100, end_state="open_at_window_end"),
             "wait_outside_waiter_bounds"),
            (episode("a", 0, 800), wait("w", "a", end=500, start_state="before_window"),
             "wait_before_waiter_start"),
        )
        for tx, observation, reason in cases:
            self.assertEqual(audit.evaluate(known(tx=[tx], waiting=[observation]))["reason_code"], reason)

    def test_same_tick_open_vs_completed_remains_unknown_order(self):
        raw = known(tx=[episode("a", 0, 1000)], waiting=[
            wait("w", "a", 100, end_state="open_at_window_end")
        ])
        row = audit.evaluate(raw)["waits"][0]
        self.assertEqual(row["waiter_bounds"], "unknown")
        self.assertEqual(row["duration"]["threshold_state"], "reached")

    def test_sample_outside_wait_or_transaction_bounds(self):
        raw = known(waiting=[wait("w", "a", 150, 200, blocker_sample=sample(149, ("b",)))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "sample_outside_wait_bounds")
        raw = known(tx=[episode("a", 200, 900), episode("b", 0, 1000)],
                    waiting=[wait("w", "a", end=800, start_state="unknown",
                                  blocker_sample=sample(199, ("b",)))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "sample_outside_waiter_bounds")
        raw = known(tx=[episode("a", 0, 1000), episode("b", 151, 1000)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "sample_outside_blocker_bounds")
        raw = known(tx=[episode("a", 0, 1000), episode("b", 0, 149)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "sample_outside_blocker_bounds")

    def test_sample_boundary_equality_allowed_at_resolution(self):
        raw = known(tx=[episode("a", 0, 200), episode("b", 200, 200)],
                    waiting=[wait("w", "a", 100, 200, blocker_sample=sample(200, ("b",)))])
        self.assertEqual(audit.evaluate(raw)["status"], "evaluated")

    def test_duplicate_references_and_self_rejected(self):
        for ids, reason in ((("b", "b"), "duplicate_blocker_reference"),
                            (("a",), "self_blocker_reference")):
            raw = known(waiting=[wait("w", "a", 100, 200, blocker_sample=sample(150, ids))])
            self.assertEqual(audit.evaluate(raw)["reason_code"], reason)
        raw = known(waiting=[wait("w", "a", 100, 200, blocker_sample=sample(150, ("b",), "unknown"))])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_blocker_sample_has_items")

    def test_empty_or_unknown_inventory_no_pass(self):
        result = audit.evaluate(declaration([], []))
        self.assertEqual(result["reason_code"], "no_episodes_declared")
        self.assertEqual(result["evaluation_coverage"], "partial")
        self.assertEqual(result["whole_scope_verdict"], "not_established")
        raw = known()
        raw["window"]["transaction_coverage"] = "unknown"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_transaction_inventory_has_items")
        raw = known()
        raw["window"]["wait_coverage"] = "unknown"
        self.assertEqual(audit.evaluate(raw)["reason_code"], "unknown_wait_inventory_has_items")

    def test_correlations_and_duplicate_id_rejection(self):
        for collection in ("transactions", "waits"):
            for field, reason in (("scope_id", "scope_identity_mismatch"),
                                  ("window_id", "window_identity_mismatch")):
                raw = known()
                raw[collection][0]["correlation"][field] = "OtherAlias"
                self.assertEqual(audit.evaluate(raw)["reason_code"], reason)
        raw = known()
        raw["transactions"] *= 2
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_transaction_id")
        raw = known()
        raw["waits"] *= 2
        self.assertEqual(audit.evaluate(raw)["reason_code"], "duplicate_wait_id")

    def test_invalid_policy_fields_and_types(self):
        for value in (0, -1, True, 0.5, audit.MAX_MS+1):
            raw = known()
            raw["policy"]["wait_threshold_ms"] = value
            self.assertEqual(audit.evaluate(raw)["reason_code"], "invalid_wait_threshold")
        raw = known()
        raw["window"]["duration_ms"] = False
        self.assertEqual(audit.evaluate(raw)["reason_code"], "invalid_window_duration")
        raw = known()
        raw["policy"]["extra"] = 3
        self.assertEqual(audit.evaluate(raw)["reason_code"], "invalid_policy_shape")

    def test_limits(self):
        raw = declaration([episode(f"t{i}", 0, 100) for i in range(audit.MAX_TRANSACTIONS+1)], [])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "transaction_count_limit")
        raw = declaration([episode("a", 0, 100)], [wait(f"w{i}", "a", 0, 100)
                          for i in range(audit.MAX_WAITS+1)])
        self.assertEqual(audit.evaluate(raw)["reason_code"], "wait_count_limit")
        raw = declaration([episode("a", 0, 100)], [wait("w", "a", 0, 100,
                          blocker_sample=sample(50, tuple(f"t{i}" for i in range(audit.MAX_BLOCKERS+1))))],
                          tx_coverage="partial")
        self.assertEqual(audit.evaluate(raw)["reason_code"], "blocker_count_limit")
        raw = declaration([episode("a", 0, 1000)], [
            wait(f"w{i}", "a", 0, 100, blocker_sample=sample(50, tuple(f"t{j}" for j in range(64))))
            for i in range(126)
        ], tx_coverage="partial")
        self.assertEqual(audit.evaluate(raw)["reason_code"], "total_blocker_reference_limit")

    def test_strict_bounded_json(self):
        cases = (
            (b'{"x":1,"x":2}', "duplicate_json_key"),
            (b'{"x":0.1}', "unsupported_numeric_literal"),
            (b'{"x":NaN}', "unsupported_numeric_literal"),
            (b'{"x":12345678901}', "integer_token_limit"),
            (b'\xff', "invalid_json"),
            (b'['*25+b'0'+b']'*25, "input_structure_limit"),
            (b'['+b'0,'*audit.MAX_VALUES+b'0]', "input_structure_limit"),
            (b' '*(audit.MAX_INPUT+1), "input_byte_limit"),
        )
        for value, reason in cases:
            report, status = audit.run(value)
            self.assertEqual(status, 2)
            self.assertEqual(report["reason_code"], reason)

    def test_reordering_inventories_and_sample_refs(self):
        raw = build()
        revised = copy.deepcopy(raw)
        revised["transactions"].reverse()
        revised["waits"].reverse()
        for row in revised["waits"]:
            if row["blocker_sample"] is not None:
                row["blocker_sample"]["transaction_ids"].reverse()
        self.assertEqual(audit.evaluate(raw), audit.evaluate(revised))

    def test_privacy_no_raw_id_or_times(self):
        marker = "PrivateMarker"
        raw = declaration([episode(marker+"A", 311, 899), episode(marker+"B", 300, 998)], [
            wait(marker+"W", marker+"A", 511, 822, blocker_sample=sample(777, (marker+"B",)))
        ])
        for field in ("scope_id", "window_id"):
            raw["window"][field] = marker+field
            for item in raw["transactions"] + raw["waits"]:
                item["correlation"][field] = marker+field
        encoded = json.dumps(audit.evaluate(raw))
        self.assertNotIn(marker, encoded)
        self.assertNotIn('"start_ms"', encoded)
        self.assertNotIn('"end_ms"', encoded)
        self.assertNotIn('"sample_ms"', encoded)
        self.assertNotIn("777", encoded)
        raw[marker] = marker
        self.assertNotIn(marker, json.dumps(audit.evaluate(raw)))

    def test_cli_and_fixed_scope_flags(self):
        cmd = [sys.executable, "-B", str(MODULE / "lock_observation.py")]
        p = subprocess.run(cmd, input=(MODULE / "fixtures/synthetic.json").read_bytes(),
                           capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stderr, b"")
        output = json.loads(p.stdout)
        for flag in ("database_connected", "sql_executed", "monitoring_executed",
                     "deadlock_verified", "blocker_root_cause_verified"):
            self.assertIs(output[flag], False)
        p = subprocess.run(cmd, input=(MODULE / "fixtures/malformed.json").read_bytes(),
                           capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)["status"], "inconclusive")
        p = subprocess.run(cmd+["PrivateMarker"], input=b"", capture_output=True, timeout=5, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(b"PrivateMarker", p.stdout+p.stderr)

    def test_failed_stdin_read_redacted(self):
        broken = Mock()
        broken.buffer.read.side_effect = OSError("PrivateMarker")
        output = Mock()
        output.buffer = io.BytesIO()
        with patch.object(sys, "argv", ["lock_observation.py"]), \
                patch.object(sys, "stdin", broken), patch.object(sys, "stdout", output):
            rc = audit.main()
        self.assertEqual(rc, 2)
        self.assertNotIn(b"PrivateMarker", output.buffer.getvalue())
        self.assertEqual(json.loads(output.buffer.getvalue())["reason_code"], "input_read_failed")


if __name__ == "__main__":
    unittest.main()
