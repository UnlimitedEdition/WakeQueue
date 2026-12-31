from copy import deepcopy
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import doc_links as links
from fixture_builder import eighty, golden


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        self.data = golden()

    def result(self):
        # Every case exercises the bounded decoder, not just the evaluator.
        return links.evaluate(links.load_json(json.dumps(self.data).encode("utf-8")))

    def assert_inconclusive(self, reason):
        result = self.result()
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["reason_code"], reason)
        self.assertIsNone(result["counts"])
        self.assertEqual(result["documents"], [])
        self.assertEqual(result["whole_project_verdict"], "not_established")

    def assert_accounting(self, result):
        counts = result["counts"]
        self.assertEqual(counts["declared_documents"],
                         counts["snapshots_present"] + counts["snapshots_missing"])
        self.assertEqual(counts["declared_documents"],
                         counts["documents_analyzed"] + counts["documents_unverified"])
        self.assertEqual(counts["links_observed"], sum(counts[key] for key in links.LINK_STATUSES))
        self.assertEqual(counts["links_observed"], sum(len(doc["links"]) for doc in result["documents"]))
        self.assertEqual(result["whole_project_verdict"], "not_established")
        self.assertEqual(result["evidence"], "offline_manifest_unverified")

    def set_text(self, text):
        self.data = {"schema_version": 1, "source": "synthetic",
                     "files": ["README.md", "docs/target.txt"],
                     "documents": [{"path": "README.md", "markdown": text}]}

    def test_frozen_fixtures(self):
        self.assertEqual(links.read_input(ROOT / "fixtures/golden.json"), golden())
        self.assertEqual(links.read_input(ROOT / "fixtures/eighty-links.json"), eighty())

    def test_golden_reconciliation(self):
        result = self.result()
        self.assertEqual(result["status"], "evaluated")
        self.assert_accounting(result)
        self.assertEqual(result["counts"], {
            "declared_files": 6, "declared_documents": 4,
            "snapshots_present": 3, "snapshots_missing": 1,
            "documents_analyzed": 2, "documents_unverified": 2,
            "links_observed": 14, "target_present": 6, "target_missing": 2,
            "invalid_relative_path": 2, "unverified": 4,
            "fenced_blocks_ignored": 1, "inline_spans_ignored": 1,
        })
        self.assertEqual([doc["source_ref"] for doc in result["documents"]],
                         ["file_0001", "file_0002", "file_0003", "file_0004"])
        self.assertEqual(result["documents"][0]["links"][8]["status"], "target_present")
        self.assertEqual(result["documents"][2]["reason_code"], "missing_document_snapshot")
        self.assertEqual(result["documents"][3]["reason_code"], "unsupported_markdown_syntax")
        self.assertEqual(result["documents"][3]["links"], [])

    def test_eighty_links_exact(self):
        self.data = eighty()
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["links_observed"], 80)
        self.assertEqual(result["counts"]["target_present"], 80)
        self.assertEqual(result["documents"][0]["source_ref"], "file_0002")
        self.assertEqual([row["link_ref"] for row in result["documents"][0]["links"]],
                         [f"link_{n:04d}" for n in range(1, 81)])

    def test_empty_manifest_no_pass(self):
        self.data["files"] = []
        self.data["documents"] = []
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["links_observed"], 0)

    def test_missing_every_snapshot_no_pass(self):
        self.data["documents"] = []
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["snapshots_missing"], 4)
        self.assertEqual(result["counts"]["documents_unverified"], 4)
        self.assertEqual(result["counts"]["documents_analyzed"], 0)
        self.assertEqual(result["counts"]["links_observed"], 0)

    def test_empty_snapshot_distinct_from_missing(self):
        self.set_text("")
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["documents_analyzed"], 1)
        self.assertEqual(result["counts"]["links_observed"], 0)

    def test_relative_parent_and_case(self):
        statuses = [(row["status"], row["reason_code"]) for row in self.result()["documents"][1]["links"]]
        self.assertEqual(statuses, [
            ("target_present", "listed_in_manifest"),
            ("target_present", "listed_in_manifest"),
            ("target_present", "listed_in_manifest"),
            ("invalid_relative_path", "outside_declared_root"),
            ("target_missing", "absent_from_manifest"),
        ])

    def test_invalid_relative_paths(self):
        values = ["../docs/target.txt", "/etc/passwd", "C:/private.txt",
                  "C:private.txt", "docs" + chr(92) + "target.txt",
                  "docs//target.txt", "docs/target.txt/../target.txt",
                  "docs/target.txt/", "docs/target.txt/.",
                  "./../README.md", "docs/a./target.txt"]
        self.set_text("\n".join(f"[Example]({value})" for value in values))
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["invalid_relative_path"], len(values))

    def test_ambiguous_and_external_unverified(self):
        values = ["https://example.test/file", "mailto:demo@example.test",
                  "//example.test/file", "file:///etc/passwd", "#section",
                  "docs/target.txt#heading", "docs/target.txt?query=1",
                  "docs/target.txt \"Title\"", "<docs/target.txt>",
                  "docs/my%20target.txt", "docs/Š.txt", "docs/", "docs", ".", ""]
        self.set_text("\n".join(f"[Example]({value})" for value in values))
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["unverified"], len(values))

    def test_literal_paths_no_filesystem(self):
        self.set_text("[Host path](README.md) [Host absent](etc/passwd)")
        with patch("os.open", side_effect=AssertionError("filesystem access")), \
                patch("pathlib.Path.lstat", side_effect=AssertionError("filesystem access")), \
                patch("socket.socket", side_effect=AssertionError("network access")):
            result = self.result()
        self.assertEqual(result["counts"]["target_present"], 1)
        self.assertEqual(result["counts"]["target_missing"], 1)

    def test_balanced_fences_and_code_spans(self):
        mark = chr(96)
        self.set_text("\n".join([
            mark * 4 + "markdown", "[Ignored](missing.txt)", mark * 3,
            "[Also ignored](missing.txt)", mark * 5,
            "~~~", "[Ignored](missing.txt)", "~~~~",
            mark * 2 + "[Code](missing.txt)" + mark * 2 + " [Real](docs/target.txt)",
            "Example " + mark + "[Code](missing.txt)" + mark,
        ]))
        result = self.result()
        self.assert_accounting(result)
        self.assertEqual(result["counts"]["target_present"], 1)
        self.assertEqual(result["counts"]["links_observed"], 1)
        self.assertEqual(result["counts"]["fenced_blocks_ignored"], 2)
        self.assertEqual(result["counts"]["inline_spans_ignored"], 2)

    def test_complex_context_is_not_partially_green(self):
        mark = chr(96)
        variants = [
            "[label][ref]\n[ref]: docs/target.txt",
            "![image](chart.svg)",
            "[nested [label]](docs/target.txt)",
            "[label](foo(bar).txt)",
            "[multi\nline](docs/target.txt)",
            "<a href='docs/target.txt'>link</a>",
            "<!--\n[Not rendered](docs/target.txt)\n-->",
            mark * 3 + "\n[Unclosed](docs/target.txt)",
            "Open " + mark + "\n[Ambiguous](docs/target.txt)",
            "  [Indented](docs/target.txt)",
            "> [Quote](docs/target.txt)",
            "https://example.test/",
            chr(92) + "[escaped](docs/target.txt)",
            "$$\n[math](docs/target.txt)\n$$",
        ]
        for complex_text in variants:
            with self.subTest(complex_text=complex_text):
                self.set_text("[Present](docs/target.txt)\n" + complex_text)
                result = self.result()
                self.assert_accounting(result)
                self.assertEqual(result["counts"]["documents_unverified"], 1)
                self.assertEqual(result["counts"]["links_observed"], 0)
                self.assertEqual(result["documents"][0]["reason_code"], "unsupported_markdown_syntax")

    def test_frontmatter_is_unverified(self):
        self.set_text("---\nexample: '[x](docs/target.txt)'\n---\n[Present](docs/target.txt)")
        self.assertEqual(self.result()["counts"]["documents_unverified"], 1)

    def test_bom_prefixed_frontmatter_is_unverified(self):
        self.set_text("\ufeff---\nexample: '[ghost](docs/target.txt)'\n---\n[Present](docs/target.txt)")
        result = self.result()
        self.assertEqual(result["counts"]["documents_unverified"], 1)
        self.assertEqual(result["counts"]["links_observed"], 0)

    def test_frontmatter_trailing_ascii_whitespace_is_unverified(self):
        for marker in ("--- ", "---\t", "\ufeff+++ \t\r", "---\r"):
            self.set_text(marker + "\nexample: '[ghost](docs/target.txt)'\n---\n[Present](docs/target.txt)")
            result = self.result()
            self.assertEqual(result["counts"]["documents_unverified"], 1)
            self.assertEqual(result["counts"]["links_observed"], 0)

    def test_leading_bom_does_not_hide_fence(self):
        mark = chr(96)
        self.set_text("\ufeff" + mark * 3 + "\n[Ignored](missing.txt)\n" +
                      mark * 3 + "\n[Present](docs/target.txt)")
        result = self.result()
        self.assertEqual(result["counts"]["links_observed"], 1)
        self.assertEqual(result["counts"]["target_present"], 1)
        self.assertEqual(result["counts"]["fenced_blocks_ignored"], 1)

    def test_crlf(self):
        self.set_text("# Heading\r\n[Present](docs/target.txt)\r\n")
        self.assertEqual(self.result()["counts"]["target_present"], 1)

    def test_duplicate_manifest_and_prefix_conflicts(self):
        self.data["files"].append(self.data["files"][0])
        self.assert_inconclusive("duplicate_manifest_path")
        self.data = golden()
        self.data["files"].append("docs")
        self.assert_inconclusive("manifest_file_directory_conflict")

    def test_normalized_manifest_paths_required(self):
        variants = ["../private", ".", "docs/../private", "/root.txt",
                    "docs//x.md", "docs/./x.md", "docs/x.md/",
                    "docs" + chr(92) + "x.md", "X:drive", "docs/.", "docs/Š.md",
                    "a" * 129, "x/é.md"]
        for value in variants:
            with self.subTest(value=value):
                self.data = golden()
                self.data["files"].append(value)
                self.assert_inconclusive("invalid_manifest_path")

    def test_snapshot_must_be_unique_declared_markdown(self):
        self.data["documents"].append(deepcopy(self.data["documents"][0]))
        self.assert_inconclusive("duplicate_document_snapshot")
        for path in ("does-not-exist.md", "assets/chart.svg"):
            self.data = golden()
            self.data["documents"][0]["path"] = path
            self.assert_inconclusive("snapshot_not_declared_markdown")

    def test_strict_schema_and_types(self):
        variants = [
            (lambda x: x.update(extra=True), "invalid_manifest_shape"),
            (lambda x: x.update(schema_version=True), "unsupported_schema_version"),
            (lambda x: x.update(schema_version=2), "unsupported_schema_version"),
            (lambda x: x.update(source="live"), "unsupported_source"),
            (lambda x: x.update(files={}), "invalid_manifest_files"),
            (lambda x: x.update(documents=None), "invalid_document_snapshots"),
            (lambda x: x["documents"][0].update(unknown=True), "invalid_document_shape"),
            (lambda x: x["documents"][0].update(markdown=123), "invalid_markdown_text"),
            (lambda x: x["documents"][0].update(markdown="x\u0000"), "invalid_markdown_text"),
        ]
        for mutation, reason in variants:
            self.data = golden()
            mutation(self.data)
            self.assert_inconclusive(reason)

    def test_decoder_rejects_invalid_bytes_keys_and_numbers(self):
        variants = [
            (b'{"schema_version":1,"schema_version":1}', "duplicate_json_key"),
            (b'{"x":{"name":1,"nam\\u0065":2}}', "duplicate_json_key"),
            (b'{"a": 1.0}', "unsupported_numeric_value"),
            (b'{"a": NaN}', "unsupported_numeric_value"),
            (b'{"a":1234}', "integer_token_limit"),
            (b'{"a":"\\ud800"}', "invalid_json_string"),
            (b'{"\\ud800":""}', "invalid_json_key"),
            (b'\xff', "invalid_json"),
            (b'[', "invalid_json"),
        ]
        for payload, reason in variants:
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(links.InputError, f"^{reason}$"):
                    links.load_json(payload)

    def test_declared_limits(self):
        with patch.object(links, "MAX_FILES", 1):
            self.assert_inconclusive("invalid_manifest_files")
        with patch.object(links, "MAX_SNAPSHOTS", 1):
            self.assert_inconclusive("invalid_document_snapshots")
        with patch.object(links, "MAX_LINES", 1):
            self.assert_inconclusive("markdown_line_limit")
        with patch.object(links, "MAX_LINE", 5):
            self.assert_inconclusive("markdown_line_byte_limit")
        with patch.object(links, "MAX_LINKS", 13):
            self.assert_inconclusive("link_observation_limit")
        self.set_text("é" * 20)
        with patch.object(links, "MAX_MARKDOWN", 32):
            self.assert_inconclusive("markdown_byte_limit")

    def test_decoder_input_depth_and_values(self):
        with patch.object(links, "MAX_INPUT", 1):
            with self.assertRaisesRegex(links.InputError, "^input_byte_limit$"):
                links.load_json(b"[]")
        with patch.object(links, "MAX_DEPTH", 2):
            with self.assertRaisesRegex(links.InputError, "^input_structure_limit$"):
                links.load_json(b"[[[]]]")
        with patch.object(links, "MAX_VALUES", 2):
            with self.assertRaisesRegex(links.InputError, "^input_structure_limit$"):
                links.load_json(b"[0,0]")

    def test_private_names_and_text_do_not_escape(self):
        self.set_text("[private_label](docs/secret_target.txt)\n[External](https://private_host.test)")
        self.data["files"] = ["private_manuscript.md", "docs/secret_target.txt"]
        self.data["documents"][0]["path"] = "private_manuscript.md"
        result = self.result()
        encoded = json.dumps(result)
        for marker in ("private_label", "secret_target", "private_host", "private_manuscript"):
            self.assertNotIn(marker, encoded)

    def test_cli_missing_file_directory_and_malformed(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            malformed = folder / "PRIVATE_QRE__invalid.json"
            malformed.write_bytes(b'{"private_key":1,"private_key":2}')
            for path, reason in [(folder / "PRIVATE_QRE_missing", "input_unavailable"),
                                 (folder, "invalid_input_file"), (malformed, "duplicate_json_key")]:
                run = subprocess.run([sys.executable, "-B", str(ROOT / "doc_links.py"), str(path)],
                                     capture_output=True, text=True, timeout=3)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stderr, "")
                self.assertNotIn("PRIVATE_QRE", run.stdout)
                self.assertNotIn("private_key", run.stdout)
                self.assertEqual(json.loads(run.stdout)["reason_code"], reason)

    def test_cli_final_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            link = Path(temp) / "PRIVATE_QRE_symlink"
            try:
                link.symlink_to(ROOT / "fixtures/golden.json")
            except (NotImplementedError, OSError):
                self.skipTest("symbolic link unsupported or not permitted")
            run = subprocess.run([sys.executable, "-B", str(ROOT / "doc_links.py"), str(link)],
                                 capture_output=True, text=True, timeout=3)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stderr, "")
            self.assertNotIn("PRIVATE_QRE", run.stdout)
            self.assertEqual(json.loads(run.stdout)["reason_code"], "invalid_input_file")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO unavailable")
    def test_cli_fifo_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            fifo = Path(temp) / "PRIVATE_QRE_fifo"
            os.mkfifo(fifo)
            run = subprocess.run([sys.executable, "-B", str(ROOT / "doc_links.py"), str(fifo)],
                                 capture_output=True, text=True, timeout=3)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stderr, "")
            self.assertEqual(json.loads(run.stdout)["reason_code"], "invalid_input_file")

    def test_cli_oversized_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "PRIVATE_QRE_large"
            with path.open("wb") as stream:
                stream.truncate(links.MAX_INPUT + 1)
            run = subprocess.run([sys.executable, "-B", str(ROOT / "doc_links.py"), str(path)],
                                 capture_output=True, text=True, timeout=3)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stderr, "")
            self.assertEqual(json.loads(run.stdout)["reason_code"], "invalid_input_file")

    def test_cli_output_limit_and_invalid_arguments(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(links, "MAX_OUTPUT", 100):
            code = links.main([str(ROOT / "fixtures/golden.json")])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["reason_code"], "output_byte_limit")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = links.main(["--PRIVATE_CANARY"])
        self.assertEqual(code, 2)
        self.assertNotIn("PRIVATE_CANARY", out.getvalue())

    def test_windows_syntax_without_touching_remote_paths(self):
        sep = chr(92)
        bad = [sep * 2 + "remote" + sep + "share", "//remote/share",
               sep * 2 + "?" + sep + "C:" + sep + "x",
               "C:" + sep + "work" + sep + "x:stream",
               "C:" + sep + "work" + sep + "NUL.txt", "COM¹"]
        for value in bad:
            with self.assertRaisesRegex(links.InputError, "^unsupported_input_path$"):
                links.guard_windows_path(value)
        links.guard_windows_path("C:" + sep + "work" + sep + "manifest.json")

    def test_cli_good_report_exit_only_evaluation(self):
        run = subprocess.run([sys.executable, "-B", str(ROOT / "doc_links.py"),
                              str(ROOT / "fixtures/golden.json")],
                             capture_output=True, text=True, timeout=3)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stderr, "")
        result = json.loads(run.stdout)
        self.assertEqual(result["counts"]["target_missing"], 2)
        self.assertEqual(result["counts"]["invalid_relative_path"], 2)
        self.assertEqual(result["whole_project_verdict"], "not_established")


if __name__ == "__main__":
    unittest.main()
