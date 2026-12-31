"""Exercise the fixed demo and its local child-process bounds using synthetic data."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACK))
import demo_pack as demo

# The environment override exists only for testing an isolated staging copy.
# The actual demo CLI never accepts a repository path.
REPO = Path(os.environ.get("WQ_DEMO_TEST_REPO", str(PACK.parents[1]))).resolve()


class BundleTests(unittest.TestCase):
    def test_all_fixed_controls_reference_only_pinned_paths(self):
        self.assertEqual(demo.pins_for_controls(), set(demo.FILE_SHA256))
        self.assertEqual(len(demo.CONTROLS), 18)
        self.assertEqual(len(set(c.module for c in demo.CONTROLS)), 6)
        self.assertEqual(len(set(c.outcome for c in demo.CONTROLS)), 18)
        self.assertEqual(len(demo.FILE_SHA256), 25)

    def test_all_pinned_files_are_reviewed_checkout_exact_bytes(self):
        for relative, digest in demo.FILE_SHA256.items():
            with self.subTest(relative=relative):
                data = demo.read_pinned(REPO, relative, digest)
                if relative == "adapters/coverage/fixtures/empty.info":
                    self.assertEqual(data, b"")
                else:
                    self.assertGreater(len(data), 0)

    def test_missing_bundle_does_not_launch_any_adapter(self):
        with tempfile.TemporaryDirectory() as root, patch.object(demo, "_run_control") as launch:
            report = demo._run_demo(Path(root))
            launch.assert_not_called()
        self.assertEqual(report["status"], "incomplete_demo")
        self.assertEqual(report["counts"]["bundle_unavailable"], 18)
        self.assertTrue(all(row["observations"] is None for row in report["controls"]))

    def test_modified_fixture_refuses_all_subprocess_launches(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            demo.stage_reviewed_files(REPO, root)
            target = root / demo.CONTROLS[0].args[0]
            target.write_bytes(b"PRIVATE-UNTRUSTED-FIXTURE")
            with patch.object(demo, "_run_control") as launch:
                report = demo._run_demo(root)
                launch.assert_not_called()
        self.assertEqual(report["counts"]["bundle_mismatch"], 18)
        self.assertNotIn("PRIVATE", json.dumps(report))

    def test_symlinked_script_is_not_staged(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            demo.stage_reviewed_files(REPO, root)
            relative = demo.CONTROLS[0].script
            script = root / relative
            script.unlink()
            try:
                script.symlink_to(REPO / relative)
            except (OSError, NotImplementedError):
                self.skipTest("This environment cannot create a synthetic symlink.")
            with self.assertRaisesRegex(demo.BundleIssue, "bundle_mismatch"):
                demo.read_pinned(root, relative, demo.FILE_SHA256[relative])

    def test_programmatic_unallowlisted_control_cannot_launch(self):
        bad = demo.Control("other", "unexpected", "bad.py", (), None, 0)
        with patch.object(demo, "_capture_process") as launch:
            result = demo._run_control(REPO, bad)
            launch.assert_not_called()
        self.assertEqual(result.state, "subprocess_error")


class CaptureTests(unittest.TestCase):
    def python(self, source, **limits):
        # These are test-only fixed snippets, not accepted by the demo CLI.
        with tempfile.TemporaryDirectory() as root:
            return demo._capture_process(
                [sys.executable, "-I", "-B", "-S", "-c", source],
                cwd=Path(root), stdin=subprocess.DEVNULL, **limits,
            )

    def test_timeout_is_a_real_child_timeout(self):
        result = self.python("import time; time.sleep(5)", timeout=0.05)
        self.assertEqual(result.state, "timeout")
        self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_real_child_stdout_and_stderr_limits_and_exact_limit(self):
        for source in ("import sys; sys.stdout.write('x'*100000)", "import sys; sys.stderr.write('x'*100000)"):
            result = self.python(source, stdout_limit=100, stderr_limit=100)
            self.assertEqual(result.state, "output_limit")
            self.assertEqual((result.stdout, result.stderr), (b"", b""))
        result = self.python("import sys; sys.stdout.write('x'*100)", stdout_limit=100)
        self.assertEqual(result.state, "completed")
        self.assertEqual(result.stdout, b"x" * 100)

    def test_spawn_error_is_bounded_and_no_path_is_echoed(self):
        with tempfile.TemporaryDirectory() as root:
            result = demo._capture_process([str(Path(root) / "PRIVATE-NOT-A-COMMAND")], cwd=Path(root), stdin=subprocess.DEVNULL)
        self.assertEqual(result, demo.Capture("subprocess_error", None))

    def test_mismatch_or_invalid_child_output_not_matched(self):
        control = demo.CONTROLS[2]
        for capture in (
            demo.Capture("completed", 0, b'{"PRIVATE":'), demo.Capture("completed", 1),
            demo.Capture("completed", 0, b'{"schema_version":true}'),
            demo.Capture("completed", 0, b'{"schema_version":1,"schema_version":1}'),
            demo.Capture("completed", 0, b'{"schema_version":1,"private":"LEAK"}'),
            demo.Capture("matched_expected", None),
        ):
            result, details = demo.evaluate_capture(control, capture)
            self.assertNotEqual(result, "matched_expected")
            self.assertIsNone(details)

    def test_type_strict_values_do_not_equate_true_and_one(self):
        with self.assertRaises(demo.Mismatch):
            demo.assert_equal({"count": True}, {"count": 1})

    def test_bundle_failure_and_timeout_never_promote_gate_or_echo_data(self):
        outcomes = [("timeout", None)] * len(demo.CONTROLS)
        outcomes[0] = ("mismatch", {"private": "DO-NOT-EXPORT"})
        report = demo.summarize(outcomes)
        self.assertEqual(report["status"], "incomplete_demo")
        self.assertEqual(report["counts"]["mismatch"], 1)
        self.assertEqual(report["counts"]["timeout"], 17)
        self.assertEqual(report["verification"], "unverified_input")
        self.assertEqual(report["gate"], "indeterminate")
        self.assertNotIn("DO-NOT-EXPORT", json.dumps(report))


class ActualDemoTests(unittest.TestCase):
    def test_actual_reviewed_demo_controls_through_cli(self):
        # Mirror only pinned bytes plus the actual runner to exercise the
        # integrated relative entrypoint without editing the main checkout.
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            demo.stage_reviewed_files(REPO, root)
            location = root / "adapters" / "demo-pack"
            location.mkdir()
            script = location / "demo_pack.py"
            script.write_bytes((PACK / "demo_pack.py").read_bytes())
            first = subprocess.run([sys.executable, "-I", "-B", "-S", str(script)], capture_output=True, timeout=60)
            second = subprocess.run([sys.executable, "-I", "-B", "-S", str(script)], capture_output=True, timeout=60)
            self.assertEqual(first.returncode, 0)
            self.assertEqual(second.returncode, 0)
            self.assertEqual(first.stderr + second.stderr, b"")
            self.assertEqual(first.stdout, second.stdout)
            output = json.loads(first.stdout)
            self.assertEqual(output["source"], "synthetic_demo")
            self.assertEqual(output["verification"], "unverified_input")
            self.assertEqual(output["gate"], "indeterminate")
            self.assertEqual(output["status"], "matched_controls")
            self.assertEqual(output["modules"], 6)
            self.assertEqual(output["control_count"], 18)
            self.assertEqual(output["counts"]["matched_expected"], 18)
            self.assertEqual([control["ordinal"] for control in output["controls"]], list(range(1, 19)))
            self.assertTrue(all(row["result"] == "matched_expected" for row in output["controls"]))
            # Deliberate negative controls are matched observations, not a
            # release pass; missing evidence stays blocked/indeterminate.
            self.assertEqual(output["controls"][3]["observations"]["synthetic_status"], "FAIL")
            self.assertEqual(output["controls"][3]["observations"]["declared_http_status_check"], "PASS")
            self.assertEqual(output["controls"][7]["observations"]["missing_keys"], 3)
            self.assertEqual(output["controls"][16]["observations"]["reference_case_verdict"], "fail")
            self.assertEqual(output["controls"][14]["observations"]["coverage_status"], "blocked")
            self.assertNotIn(str(root).encode(), first.stdout)
            self.assertNotIn(b"Cargo.lock", first.stdout)
            usage = subprocess.run([sys.executable, "-I", "-B", "-S", str(script), "PRIVATE-ARG"], capture_output=True, timeout=10)
            self.assertEqual(usage.returncode, 2)
            self.assertNotIn(b"PRIVATE-ARG", usage.stdout + usage.stderr)


if __name__ == "__main__":
    unittest.main()
