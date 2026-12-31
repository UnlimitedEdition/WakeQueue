#!/usr/bin/env python3
"""Boundary tests for report staging and host-package assembly; no network."""
import csv
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import tarfile
import sys
import unittest
from unittest.mock import patch
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def module(filename):
    spec = importlib.util.spec_from_file_location(filename, HERE / (filename + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


report = module("ci_report")
package = module("ci_package")
catalog = module("check_development_catalog")


@unittest.skipUnless(sys.platform == "linux", "action supports Linux runners")
class Staging(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "checkout"
        self.workspace.mkdir()
        (self.workspace / ".wakequeue").mkdir()
        self.input = self.workspace / ".wakequeue" / "queue.json"
        self.input.write_text('{"tasks":[]}', encoding="utf-8")
        self.out = self.root / "staged.json"

    def stage(self, name):
        report.stage_queue(self.workspace, name, self.out)

    def test_valid_queue_copied_verbatim(self):
        self.stage(".wakequeue/queue.json")
        self.assertEqual(self.out.read_bytes(), self.input.read_bytes())

    def test_paths_outside_or_git_metadata_rejected(self):
        for name in ("", "/tmp/x.json", "../x.json", "sub/../../outside.json",
                     "./ok.json", "a//b.json", ".git/config.json", "a/../x.json",
                     "q\r\nname.json", "a\\b.json", "note.txt"):
            with self.subTest(name=name), self.assertRaises((OSError, ValueError)):
                self.stage(name)
        self.assertFalse(self.out.exists())

    def test_no_symlink_traversal(self):
        (self.workspace / "inside.json").symlink_to(self.input)
        (self.workspace / "alias").symlink_to(self.workspace / ".wakequeue",
                                              target_is_directory=True)
        for name in ("inside.json", "alias/queue.json"):
            with self.subTest(name=name), self.assertRaises((OSError, ValueError)):
                self.stage(name)

    def test_hardlink_and_directory_are_not_queue_files(self):
        os.link(self.input, self.workspace / "linked.json")
        (self.workspace / "directory.json").mkdir()
        for name in ("linked.json", "directory.json"):
            with self.subTest(name=name), self.assertRaises((OSError, ValueError)):
                self.stage(name)

    def test_fifo_rejected_without_blocking(self):
        os.mkfifo(self.workspace / "fifo.json")
        with self.assertRaises((OSError, ValueError)):
            self.stage("fifo.json")

    def test_byte_limit_checked(self):
        with patch.object(report, "MAX_QUEUE_BYTES", 5), self.assertRaises(ValueError):
            self.stage(".wakequeue/queue.json")


class Options(unittest.TestCase):
    def test_model_option_not_interpreted(self):
        for value in ("", "--help", "model\nnext", "a b", "A" * 161):
            with self.subTest(value=value), self.assertRaises(ValueError):
                report.validate_options(value, "")

    def test_valid_metadata(self):
        report.validate_options("lab/runner-v2.1:small", "2028-02-29")
        report.validate_options("candidate", "")
        for date in ("2026-02-29", "20260103", "--verbose", "20-03-42"):
            with self.subTest(date=date), self.assertRaises(ValueError):
                report.validate_options("candidate", date)

    def test_cli_only_gets_readonly_report(self):
        self.assertEqual(report.report_argv("wakequeue", "queue", "out", "example", ""),
                         ["wakequeue", "--queue", "queue", "report", "--model", "example",
                          "--out", "out"])
        self.assertEqual(report.report_argv("bin", "dir x", "o", "model", "2026-12-31"),
                         ["bin", "--queue", "dir x", "report", "--model", "model", "--date",
                          "2026-12-31", "--out", "o"])


class Packaging(unittest.TestCase):
    files = [("LICENSE", b"a license", False), ("wakequeue", b"binary sample", True)]

    def test_unix_archive_and_checksum_stable(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            item, first = package.bundle(root, "test", self.files, False)
            with tarfile.open(item, "r:gz") as f:
                self.assertEqual(f.getnames(), ["test/LICENSE", "test/wakequeue"])
                self.assertEqual(f.getmember("test/wakequeue").mode, 0o755)
            _, repeat = package.bundle(root, "test", list(reversed(self.files)), False)
            self.assertEqual(first, repeat)
            self.assertEqual((root / (item.name + ".sha256")).read_text().split(),
                             [first, item.name])

    def test_windows_archive_has_stable_member_names(self):
        with tempfile.TemporaryDirectory() as d:
            path, digest = package.bundle(Path(d), "test", self.files, True)
            with zipfile.ZipFile(path) as f:
                self.assertIsNone(f.testzip())
                self.assertEqual(f.namelist(), ["test/LICENSE", "test/wakequeue"])
            self.assertEqual(package.bundle(Path(d), "test", self.files, True)[1], digest)


    def test_rust_legacy_notice_layout_preserves_exact_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = {"COPYRIGHT": b"legacy index", "LICENSE-APACHE": b"apache", "LICENSE-MIT": b"mit"}
            for name, data in records.items():
                (root / name).write_bytes(data)
            files = {name: data for name, data, _ in package.license_files({"packages": []}, root, root)}
            for name, data in records.items():
                self.assertEqual(files["licenses/rust/" + name], data)
            self.assertIn(b"licenses/rust/COPYRIGHT", files["THIRD-PARTY-NOTICES.txt"])

    def test_rust_legacy_incomplete_or_empty_notice_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "COPYRIGHT").write_bytes(b"legacy")
            (root / "LICENSE-APACHE").write_bytes(b"apache")
            with self.assertRaisesRegex(ValueError, "legacy license text missing"):
                package.license_files({"packages": []}, root, root)
            (root / "LICENSE-MIT").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "legacy license text missing"):
                package.license_files({"packages": []}, root, root)

    def test_rust_modern_attribution_precedes_legacy_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "COPYRIGHT-library.html").write_bytes(b"library attribution")
            (root / "COPYRIGHT").write_bytes(b"legacy")
            (root / "licenses").mkdir()
            (root / "licenses" / "extra.txt").write_bytes(b"notice")
            files = {name: data for name, data, _ in package.license_files({"packages": []}, root, root)}
            self.assertEqual(files["licenses/rust/COPYRIGHT-library.html"], b"library attribution")
            self.assertEqual(files["licenses/rust/licenses/extra.txt"], b"notice")
            self.assertNotIn("licenses/rust/COPYRIGHT", files)

    def test_invalid_modern_notice_never_silently_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "COPYRIGHT-library.html").write_bytes(b"")
            (root / "COPYRIGHT").write_bytes(b"legacy")
            with self.assertRaisesRegex(ValueError, "invalid Rust standard-library"):
                package.license_files({"packages": []}, root, root)
            (root / "COPYRIGHT-library.html").write_bytes(b"html")
            (root / "LICENSE-MIT").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "invalid Rust top-level"):
                package.license_files({"packages": []}, root, root)
            (root / "LICENSE-MIT").unlink()
            (root / "licenses").mkdir()
            (root / "licenses" / "empty.txt").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "invalid or unsupported Rust notice"):
                package.license_files({"packages": []}, root, root)

    def test_rust_notice_directory_must_not_be_regular_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "COPYRIGHT-library.html").write_bytes(b"library attribution")
            (root / "licenses").write_bytes(b"not a directory")
            with self.assertRaisesRegex(ValueError, "invalid Rust notice directory"):
                package.license_files({"packages": []}, root, root)

    def test_rust_linked_notice_directory_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "COPYRIGHT-library.html").write_bytes(b"library attribution")
            original = Path.is_symlink
            def simulated(path):
                return path == root / "licenses" or original(path)
            with patch.object(Path, "is_symlink", simulated):
                with self.assertRaisesRegex(ValueError, "linked Rust notice directory"):
                    package.license_files({"packages": []}, root, root)

    def test_lab_bundle_contains_only_named_inputs_and_validated_fixtures(self):
        names = [name for name, _, _ in package.lab_content(ROOT)]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("lab/evidence/starter-v1.json", names)
        self.assertIn("lab/evidence/pilot-catalog-row/grade.json", names)
        self.assertIn("lab/v1/catalog-row/TASK.md", names)
        self.assertNotIn("lab/runs/", " ".join(names))

    def test_lab_bundle_refuses_unexpected_source_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lab = root / "lab"; lab.mkdir()
            (lab / "manifest.json").write_text(json.dumps({"files": {
                "../private.txt": "0" * 64}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected lab manifest path"):
                package.lab_content(root)


class EvidenceIndex(unittest.TestCase):
    def setUp(self):
        self.rows = [{"id": "1", "status": "partial"}, {"id": "2", "status": "planned"}]
        self.item = {"id": "1", "evidence_file": "docs/development-evidence-w1.md",
                     "implemented_slice": "declared input", "remaining_evidence": "actual capture"}

    def test_current_catalog_index_exact(self):
        with catalog.CATALOG.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        with catalog.EVIDENCE_INDEX.open(newline="", encoding="utf-8") as stream:
            index = list(csv.DictReader(stream))
        catalog.validate(rows)
        catalog.validate_evidence(rows, index, ROOT)

    def test_missing_duplicate_or_planned_id_refused(self):
        for entries in ([], [self.item, self.item], [self.item, {**self.item, "id": "2"}]):
            with self.subTest(entries=entries):
                with self.assertRaises(ValueError):
                    catalog.validate_evidence(self.rows, entries, ROOT)

    def test_pointer_must_be_named_review_inside_docs(self):
        for path in ("../private.md", "/tmp/document.md", "docs/development-evidence-alpha99999.md"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    catalog.validate_evidence(self.rows, [{**self.item, "evidence_file": path}], ROOT)

    def test_review_pointer_may_not_follow_symlink(self):
        original = Path.is_symlink
        def simulated(path):
            return path == ROOT / self.item["evidence_file"] or original(path)
        with patch.object(Path, "is_symlink", simulated):
            with self.assertRaises(ValueError):
                catalog.validate_evidence(self.rows, [self.item], ROOT)

    def test_noncanonical_id_and_empty_remaining_work_refused(self):
        for update in ({"id": "01"}, {"remaining_evidence": ""}, {"extra": "unexpected"}):
            with self.subTest(update=update):
                with self.assertRaises(ValueError):
                    catalog.validate_evidence(self.rows, [{**self.item, **update}], ROOT)


class RepositoryPolicy(unittest.TestCase):
    def test_no_active_hosted_workflows(self):
        workflows = ROOT / ".github/workflows"
        if workflows.exists():
            self.assertEqual(list(workflows.glob("*.yml")) + list(workflows.glob("*.yaml")), [])

    def test_metadata_never_uploads_or_runs_queue(self):
        text = (ROOT / "action.yml").read_text()
        self.assertIn("using: composite", text)
        self.assertIn('python3 -I "$GITHUB_ACTION_PATH/scripts/ci_report.py"', text)
        self.assertNotIn("uses:", text)
        self.assertNotIn("GITHUB_TOKEN", text)
        self.assertNotIn("upload-artifact", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
