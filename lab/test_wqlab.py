"""Structural tests for the offline lab contract. No provider calls or mutable repo files."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import wqlab as lab


class LabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sha = lab.verified_manifest()
        cls.receipt = lab.strict_json(
            lab.read_limited(lab.ROOT / "evidence" / "starter-v1.json")
        )

    def test_manifest_and_schema(self):
        self.assertEqual(len(lab.ids()), 8)
        self.assertEqual(sum(len(lab.load_cases(n)) for n in lab.ids()), 64)
        self.assertEqual(lab.lf(b"a\r\nb\n"), b"a\nb\n")

    def test_handoff_contains_only_three_files(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "packet"
            lab.prepare("window-union", d)
            self.assertEqual(
                {p.name for p in d.iterdir()}, {"TASK.md", "main.py", "solution.py"}
            )
            with self.assertRaises(lab.LabError):
                lab.prepare("window-union", d)

    def test_traversal_and_unknown_ids(self):
        for x in ("../", "../v1/window-union", "missing", "window-union/"):
            with self.assertRaises(lab.LabError):
                lab.inputs(x)

    def test_roundtrip_of_expected_answers_tests_the_grader_not_models(self):
        for n in lab.ids():
            rows = lab.load_cases(n)
            raw = b"\n".join(
                lab.canonical({"case": k, "value": v["expected"]})
                for k, v in reversed(list(rows.items()))
            )
            self.assertEqual(lab.grade(n, raw, self.sha)["outcome"], "passed")

    def test_missing_and_exceptions_are_not_passes(self):
        one = lab.grade("window-union", b'{"case":"c01","exception":true}\n', self.sha)
        self.assertEqual(one["cases_passed"], 0)
        self.assertEqual(one["cases"][0]["status"], "exception")
        self.assertEqual(one["cases"][1]["status"], "missing")

    def test_json_type_equality_and_repeatability(self):
        for wrong in ("false", "0.0", '"0"'):
            raw = ('{"case":"c01","value":' + wrong + "}\n").encode()
            scored = lab.grade("window-union", raw, self.sha)
            self.assertEqual(scored["cases"][0]["status"], "mismatch")
            self.assertEqual(scored, lab.grade("window-union", raw, self.sha))

    def test_reject_malformed_evidence(self):
        errors = [
            b"{",
            b'{"case":"c99","value":0}',
            b'{"case":"c01","value":0,"extra":42}',
            b'{"case":"c01","exception":false}',
            b'{"case":"c01","value":0,"value":1}',
            b'{"case":"c01","value":NaN}',
            b'{"case":"c01","value":0}\n{"case":"c01","value":0}',
            b'{"case":[],"value":0}',
            b"x" * (lab.LIMIT + 1),
        ]
        for bad in errors:
            with self.assertRaises(ValueError):
                lab.grade("window-union", bad, self.sha)

    def test_published_receipt(self):
        self.assertEqual(
            lab.audit(self.receipt, self.sha),
            dict(tasks=8, cases=64, tasks_passed=0, cases_passed=28),
        )

    def test_bad_receipts(self):
        for key, val in [
            ("tasks", []),
            ("tasks", ["x"]),
            ("suite_sha256", "bad"),
            ("summary", None),
            ("model", "test"),
        ]:
            r = copy.deepcopy(self.receipt)
            r[key] = val
            with self.assertRaises(lab.LabError):
                lab.audit(r, self.sha)
        r = copy.deepcopy(self.receipt)
        r["tasks"][0]["answers_utf8"] = ""
        with self.assertRaises(lab.LabError):
            lab.audit(r, self.sha)

    def test_committed_baseline_replays_and_digests_match(self):
        fresh = lab.run_starters(self.sha)
        for old, new in zip(self.receipt["tasks"], fresh["tasks"]):
            self.assertEqual(old["score"], new["score"])
            self.assertEqual(old["answers_utf8"], new["answers_utf8"])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "answers"
            a.write_bytes(b"")
            args = [
                sys.executable,
                "-B",
                str(lab.ROOT / "wqlab.py"),
                "grade",
                "window-union",
                str(a),
            ]
            p = subprocess.run(args, capture_output=True)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(json.loads(p.stdout)["cases_passed"], 0)
            a.write_bytes(b'{"case": "unknown", "value": 0}')
            p = subprocess.run(args, capture_output=True)
            self.assertEqual(p.returncode, 2)
            self.assertNotIn(b"Traceback", p.stderr)

    def test_external_bridge_supplies_no_invented_costs(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "a.jsonl"
            a.write_bytes(b"")
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(lab.ROOT / "queue_card.py"),
                    "attempt",
                    "window-union",
                    str(a),
                    "--runner",
                    "documented-control",
                    "--recorded-at",
                    "2026-12-31T00:00:00Z",
                    "--duration-ms",
                    "5",
                ],
                capture_output=True,
                check=True,
            )
            m = json.loads(p.stdout)
            self.assertEqual(m["evidence_kind"], "reported")
            self.assertIsNone(m["cost_micros"])
            self.assertIsNone(m["tokens"])
            self.assertEqual(m["outcome"], "failed")


if __name__ == "__main__":
    unittest.main()
