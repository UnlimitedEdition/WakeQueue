from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE))
from fixture_builder import build, declaration, fingerprint, table
import restore_observation as restore


def known():
    return declaration([table("one", ("first", "second"))], [table("one", ("second", "first"))])


class RestoreTests(unittest.TestCase):
    def test_frozen_control_counts(self):
        raw = (MODULE / "fixtures/synthetic.json").read_bytes()
        self.assertEqual(restore.decode(raw), build())
        report, status = restore.run(raw)
        self.assertEqual(status, 0)
        self.assertEqual(report["outcome"], "declared_difference")
        self.assertEqual(report["comparison_coverage"], "partial")
        self.assertEqual(report["counts"], {
            "tables": {"matched": 2, "changed": 4, "added": 1, "removed": 1, "unknown": 2},
            "row_count": {"matched": 4, "changed": 2, "unknown": 2, "not_compared": 2},
            "row_digest": {"matched": 2, "changed": 3, "unknown": 3, "not_compared": 2},
        })
        self.assertEqual([row["state"] for row in report["tables"]], [
            "matched", "changed", "changed", "removed", "added",
            "unknown", "matched", "changed", "changed", "unknown",
        ])

    def test_positive_reordered_rows(self):
        result = restore.evaluate(known())
        self.assertEqual(result["outcome"], "declared_match")
        self.assertEqual(result["comparison_coverage"], "complete_declared_inventory")
        self.assertEqual(result["tables"][0]["count_state"], "matched")
        self.assertEqual(result["tables"][0]["digest_state"], "matched")

    def test_equal_count_changed_digest_is_difference(self):
        result = restore.evaluate(declaration([table("one", ("a",))], [table("one", ("b",))]))
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["tables"][0]["count_state"], "matched")
        self.assertEqual(result["tables"][0]["digest_state"], "changed")

    def test_digest_match_count_difference_is_not_corroboration(self):
        result = restore.evaluate(declaration([table("one", ("a",))],
                                              [table("one", ("a",), count=2)]))
        row = result["tables"][0]
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["comparison_coverage"], "partial")
        self.assertEqual(row["count_state"], "changed")
        self.assertEqual(row["digest_state"], "unknown")
        self.assertEqual(row["reason_code"], "equal_digest_with_changed_count")

    def test_count_and_content_observations_independent(self):
        cases = (
            (table("one", ("a",), digest=None), table("one", ("a", "b"), digest=None),
             "changed", "unknown", "declared_difference"),
            (table("one", ("a",), count=None), table("one", ("b",), count=None),
             "unknown", "changed", "declared_difference"),
            (table("one", ("a",), digest=None), table("one", ("a",)),
             "matched", "unknown", "indeterminate"),
            (table("one", ("a",), count=None), table("one", ("a",)),
             "unknown", "matched", "indeterminate"),
        )
        for left, right, count, digest, outcome in cases:
            with self.subTest(count=count, digest=digest):
                result = restore.evaluate(declaration([left], [right]))
                self.assertEqual(result["tables"][0]["count_state"], count)
                self.assertEqual(result["tables"][0]["digest_state"], digest)
                self.assertEqual(result["outcome"], outcome)
                self.assertEqual(result["comparison_coverage"], "partial")

    def test_zero_rows_is_known_not_missing(self):
        self.assertEqual(fingerprint(()), hashlib.sha256(b"").hexdigest())
        self.assertEqual(fingerprint(()), restore.EMPTY_DIGEST)
        self.assertNotEqual(fingerprint(("",)), restore.EMPTY_DIGEST)
        result = restore.evaluate(declaration([table("zero")], [table("zero")]))
        self.assertEqual(result["outcome"], "declared_match")
        result = restore.evaluate(declaration([table("zero")], [table("zero", digest=None)]))
        self.assertEqual(result["outcome"], "indeterminate")
        result = restore.evaluate(declaration([table("zero")], [table("zero", ("",))]))
        self.assertEqual(result["outcome"], "declared_difference")

    def test_empty_fingerprint_contradictions_refused(self):
        for invalid in (table("one", ("x",), count=0), table("one", (), count=1)):
            report = restore.evaluate(declaration([table("one")], [invalid]))
            self.assertEqual(report["reason_code"], "contradictory_empty_fingerprint")
            self.assertEqual(report["status"], "inconclusive")
            self.assertEqual(report["tables"], [])

    def test_framing_counts_multiplicity_and_boundaries(self):
        self.assertNotEqual(fingerprint(("ab", "c")), fingerprint(("a", "bc")))
        self.assertNotEqual(fingerprint(("x",)), fingerprint(("x", "x")))

    def test_added_and_removed_only_complete_opposite_inventory(self):
        raw = declaration([table("old")], [table("new")])
        result = restore.evaluate(raw)
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["counts"]["tables"]["added"], 1)
        self.assertEqual(result["counts"]["tables"]["removed"], 1)
        self.assertEqual(result["counts"]["row_count"]["not_compared"], 2)
        raw["before"]["coverage"] = raw["after"]["coverage"] = "partial"
        result = restore.evaluate(raw)
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["counts"]["tables"]["unknown"], 2)

    def test_known_comparison_in_partial_inventory(self):
        raw = known()
        raw["before"]["coverage"] = "partial"
        result = restore.evaluate(raw)
        self.assertEqual(result["tables"][0]["state"], "matched")
        self.assertEqual(result["outcome"], "indeterminate")
        raw["after"]["tables"][0] = table("one", ("new",))
        result = restore.evaluate(raw)
        self.assertEqual(result["outcome"], "declared_difference")
        self.assertEqual(result["comparison_coverage"], "partial")

    def test_unknown_inventory_not_zero(self):
        raw = declaration([], [table("one")])
        raw["before"]["coverage"] = "unknown"
        result = restore.evaluate(raw)
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["tables"][0]["reason_code"], "source_inventory_incomplete")
        raw["before"]["tables"] = [table("one")]
        self.assertEqual(restore.evaluate(raw)["reason_code"], "unknown_inventory_has_items")

    def test_empty_complete_inventory_has_no_positive_verdict(self):
        result = restore.evaluate(declaration([], []))
        self.assertEqual(result["outcome"], "indeterminate")
        self.assertEqual(result["reason_code"], "no_tables_declared")
        self.assertEqual(result["comparison_coverage"], "partial")

    def test_step_failure_blocks_comparison(self):
        for index in range(4):
            raw = known()
            raw["steps"][index]["state"] = "failed"
            result = restore.evaluate(raw)
            self.assertEqual(result["outcome"], "declared_step_failed")
            self.assertEqual(result["steps"][index]["state"], "failed")
            self.assertEqual(result["comparison_coverage"], "not_compared")
            self.assertIsNone(result["counts"])
            self.assertEqual(result["tables"], [])

    def test_missing_not_run_unknown_steps_block_data_verdict(self):
        for index in range(4):
            for alternative in ("missing", "not_run", "unknown"):
                with self.subTest(index=index, alternative=alternative):
                    raw = known()
                    if alternative == "missing":
                        raw["steps"].pop(index)
                    else:
                        raw["steps"][index]["state"] = alternative
                    result = restore.evaluate(raw)
                    self.assertEqual(result["outcome"], "indeterminate")
                    self.assertEqual(result["steps"][index]["state"], alternative)
                    self.assertEqual(result["reason_code"], "step_evidence_incomplete")
                    self.assertEqual(result["tables"], [])

    def test_missing_snapshot_despite_completed_steps(self):
        for phase in ("before", "after"):
            raw = known()
            raw[phase] = None
            result = restore.evaluate(raw)
            self.assertEqual(result["reason_code"], "required_snapshot_missing")
            self.assertEqual(result["outcome"], "indeterminate")

    def test_full_correlation_tuple_for_every_observation(self):
        for phase in ("source_capture", "backup", "restore", "target_capture", "before", "after"):
            for item in restore.PLAN_FIELDS:
                with self.subTest(phase=phase, item=item):
                    raw = known()
                    observation = (raw[phase] if phase in ("before", "after")
                                   else raw["steps"][restore.STAGES.index(phase)])
                    observation["correlation"][item] = "DifferentAlias"
                    result = restore.evaluate(raw)
                    if item == "scope_id":
                        reason = "scope_identity_mismatch"
                    elif item == "profile_id":
                        reason = "profile_identity_mismatch"
                    else:
                        reason = ("snapshot_correlation_mismatch" if phase in ("before", "after")
                                  else "step_correlation_mismatch")
                    self.assertEqual(result["reason_code"], reason)
                    self.assertEqual(result["status"], "inconclusive")
                    self.assertEqual(result["tables"], [])

    def test_records_bound_to_actual_declared_instance_and_snapshot(self):
        for phase in ("before", "after"):
            for field in ("instance_id", "snapshot_id"):
                raw = known()
                raw[phase][field] = "OtherAlias"
                result = restore.evaluate(raw)
                reason = "snapshot_instance_mismatch" if field == "instance_id" else "snapshot_identity_mismatch"
                self.assertEqual(result["reason_code"], reason)

    def test_source_target_alias_reuse_refused(self):
        for item, reason in (
            ("instance_id", "source_and_target_alias_equal"),
            ("snapshot_id", "snapshot_alias_equal"),
        ):
            raw = known()
            raw["plan"][f"target_{item}"] = raw["plan"][f"source_{item}"]
            self.assertEqual(restore.evaluate(raw)["reason_code"], reason)

    def test_duplicate_or_out_of_order_steps(self):
        raw = known()
        raw["steps"][1] = copy.deepcopy(raw["steps"][0])
        self.assertEqual(restore.evaluate(raw)["reason_code"], "duplicate_step_stage")
        raw = known()
        raw["steps"][1], raw["steps"][2] = raw["steps"][2], raw["steps"][1]
        self.assertEqual(restore.evaluate(raw)["reason_code"], "step_sequence_not_ordered")

    def test_disallow_other_digest_scheme(self):
        raw = known()
        raw["digest_scheme"] = "other"
        self.assertEqual(restore.evaluate(raw)["reason_code"], "unsupported_digest_scheme")

    def test_duplicate_tables_and_bad_attributes(self):
        raw = declaration([table("one"), table("one")], [table("one")])
        self.assertEqual(restore.evaluate(raw)["reason_code"], "duplicate_table_id")
        for count in (-1, restore.MAX_ROWS+1, 2.0, True, "10"):
            result = restore.evaluate(declaration([table("one", count=count)], []))
            self.assertEqual(result["reason_code"], "invalid_row_count")
        for digest in ("invalid", "A"*64, 0):
            result = restore.evaluate(declaration([table("one", digest=digest)], []))
            self.assertEqual(result["reason_code"], "invalid_row_digest")

    def test_table_count_bounds(self):
        raw = declaration([table(f"x{i}") for i in range(restore.MAX_TABLES+1)], [])
        self.assertEqual(restore.evaluate(raw)["reason_code"], "table_count_limit")

    def test_strict_bounded_json(self):
        cases = (
            (b'{"x":1,"x":2}', "duplicate_json_key"),
            (b'{"x":0.1}', "unsupported_numeric_literal"),
            (b'{"x":NaN}', "unsupported_numeric_literal"),
            (b'{"x":12345678901234567890}', "integer_token_limit"),
            (b'\xff', "invalid_json"),
            (b'['*25+b'0'+b']'*25, "input_structure_limit"),
            (b'['+b'0,'*restore.MAX_VALUES+b'0]', "input_structure_limit"),
            (b' '*(restore.MAX_INPUT+1), "input_byte_limit"),
        )
        for value, expected in cases:
            result, status = restore.run(value)
            self.assertEqual(status, 2)
            self.assertEqual(result["reason_code"], expected)

    def test_table_ordinals_stable_under_reordering(self):
        raw = build()
        rearranged = copy.deepcopy(raw)
        rearranged["before"]["tables"].reverse()
        rearranged["after"]["tables"].reverse()
        self.assertEqual(restore.evaluate(raw), restore.evaluate(rearranged))

    def test_no_identifiers_digests_or_raw_fields_in_output(self):
        marker = "PrivateMarker"
        digest = "a"*64
        raw = declaration([table(marker, ("a",), digest=digest)],
                          [table(marker, ("b",), digest=digest)])
        for field in raw["plan"]:
            raw["plan"][field] = f"{marker}_{field}"
        for step in raw["steps"]:
            step["correlation"] = dict(raw["plan"])
        for phase, snap in (("source", raw["before"]), ("target", raw["after"])):
            snap["correlation"] = dict(raw["plan"])
            snap["instance_id"] = raw["plan"][f"{phase}_instance_id"]
            snap["snapshot_id"] = raw["plan"][f"{phase}_snapshot_id"]
        serialized = json.dumps(restore.evaluate(raw))
        self.assertNotIn(marker, serialized)
        self.assertNotIn(digest, serialized)
        self.assertEqual(restore.evaluate(raw)["outcome"], "declared_match")
        raw[marker] = marker
        serialized = json.dumps(restore.evaluate(raw))
        self.assertNotIn(marker, serialized)
        self.assertNotIn(digest, serialized)

    def test_cli_output_flags_and_error(self):
        call = [sys.executable, "-B", str(MODULE / "restore_observation.py")]
        good = subprocess.run(call, input=(MODULE / "fixtures/synthetic.json").read_bytes(),
                              capture_output=True, timeout=5, check=False)
        self.assertEqual(good.returncode, 0)
        self.assertEqual(good.stderr, b"")
        result = json.loads(good.stdout)
        for flag in ("database_connected", "sql_executed", "backup_executed", "restore_executed",
                     "artifact_bytes_verified", "isolation_verified", "restore_assurance_verified"):
            self.assertIs(result[flag], False)
        self.assertEqual(result["evidence"], "offline_manifest_unverified")
        bad = subprocess.run(call, input=(MODULE / "fixtures/malformed.json").read_bytes(),
                             capture_output=True, timeout=5, check=False)
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(json.loads(bad.stdout)["status"], "inconclusive")
        arg = subprocess.run(call + ["PrivateMarkerPath"], input=b"", capture_output=True,
                             timeout=5, check=False)
        self.assertEqual(arg.returncode, 2)
        self.assertNotIn(b"PrivateMarkerPath", arg.stdout + arg.stderr)

    def test_failed_input_read_redacted(self):
        broken = Mock()
        broken.buffer.read.side_effect = OSError("PrivateMarkerReadError")
        output = Mock()
        output.buffer = io.BytesIO()
        with patch.object(sys, "argv", ["restore_observation.py"]), \
                patch.object(sys, "stdin", broken), patch.object(sys, "stdout", output):
            result = restore.main()
        self.assertEqual(result, 2)
        payload = output.buffer.getvalue()
        self.assertNotIn(b"PrivateMarkerReadError", payload)
        self.assertEqual(json.loads(payload)["reason_code"], "input_read_failed")


if __name__ == "__main__":
    unittest.main()
