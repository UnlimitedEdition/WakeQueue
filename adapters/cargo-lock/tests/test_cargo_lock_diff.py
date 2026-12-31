"""Synthetic lock data only. No Cargo, package code, database or network."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cargo_lock_diff as app

FIXTURES = ROOT / "fixtures"


def fixture(name):
    return FIXTURES / name / "Cargo.lock"


def lock(items, version=4):
    data = [f"version = {version}"]
    for item in items:
        data.append("[[package]]")
        for key, value in item.items():
            data.append(f"{key} = {json.dumps(value)}")
    return app.parse_lock(("\n".join(data) + "\n").encode())


def package(name, version="1.0.0", source=None, checksum=None, dependencies=None):
    item = {"name": name, "version": version}
    if source is not None:
        item["source"] = source
    if checksum is not None:
        item["checksum"] = checksum
    if dependencies is not None:
        item["dependencies"] = dependencies
    return item


class LockDiffTests(unittest.TestCase):
    def compare_fixture(self, after):
        return app.assess_files(fixture("before"), fixture(after), "project", "1.0.0", "1.0.0")

    def test_only_transitive_identity_changes(self):
        report = self.compare_fixture("transitive")
        self.assertEqual(report["status"], "observed")
        self.assertTrue(report["complete"])
        comparison = report["comparison"]
        self.assertEqual(comparison["before_identity_changes"], {"root": 0, "direct": 0, "transitive": 1, "outside_root": 0})
        self.assertEqual(comparison["after_identity_changes"], comparison["before_identity_changes"])
        self.assertEqual(comparison["root_direct_identity_edges_added"], 0)
        self.assertEqual(comparison["root_direct_identity_edges_removed"], 0)
        self.assertEqual(comparison["before_package_counts"]["outside_root"], 1)
        leaf = next(item for item in comparison["changes"] if item["before_scope"] == "transitive")
        self.assertIn("version_changed", leaf["kinds"])
        self.assertEqual(leaf["matching"], "inferred_unique_name_transition")
        parent = next(item for item in comparison["changes"] if item["before_scope"] == "direct")
        self.assertEqual(parent["kinds"], ["dependency_edges_changed"])

    def test_source_change_detected(self):
        result = self.compare_fixture("source-change")["comparison"]
        self.assertEqual(result["category_counts"]["source_changed"], 1)
        self.assertNotIn("version_changed", result["category_counts"])

    def test_ambiguous_reference_inconclusive_not_guessed(self):
        report = self.compare_fixture("ambiguous")
        self.assertEqual(report["status"], "inconclusive")
        self.assertIsNone(report["comparison"])
        self.assertEqual(report["reasons"], [{"side": "after", "code": "ambiguous_dependency_reference"}])

    def test_malformed_lock_inconclusive(self):
        self.assertEqual(self.compare_fixture("malformed")["status"], "inconclusive")

    def test_missing_lock_blocked(self):
        report = self.compare_fixture("absent")
        self.assertEqual(report["status"], "blocked")
        self.assertIsNone(report["comparison"])

    def test_explicit_local_root_required(self):
        report = app.assess_files(fixture("before"), fixture("transitive"), "missing", "1.0.0", "1.0.0")
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["reasons"][0]["code"], "selected_local_root_missing")

    def test_fully_qualified_reference_resolves_same_version_different_sources(self):
        source_a = "registry+https://a.synthetic.invalid/index"
        source_b = "git+https://b.synthetic.invalid/project#abc"
        graph = lock([package("root", dependencies=[f"dep 1.0.0 ({source_b})"]),
                      package("dep", source=source_a), package("dep", source=source_b)])
        root = app.root_of(graph, "root", "1.0.0")
        self.assertEqual(graph.edges[root], {app.Key("dep", "1.0.0", source_b)})
        self.assertEqual(list(app.classify(graph, root).values()).count("outside_root"), 1)

    def test_name_version_reference_requires_exact_resolution(self):
        graph = lock([package("root", dependencies=["dep 2.0.0"]),
                      package("dep"), package("dep", version="2.0.0")])
        root = app.root_of(graph, "root", "1.0.0")
        self.assertEqual(graph.edges[root], {app.Key("dep", "2.0.0", None)})
        with self.assertRaisesRegex(app.InputIssue, "ambiguous_dependency_reference"):
            lock([package("root", dependencies=["dep 1.0.0"]), package("dep"),
                  package("dep", source="registry+https://synthetic.invalid/index")])

    def test_missing_reference_is_not_empty_graph(self):
        with self.assertRaisesRegex(app.InputIssue, "unresolved_dependency_reference"):
            lock([package("root", dependencies=["absent"])])

    def test_duplicate_identity_and_dependency_alias(self):
        with self.assertRaisesRegex(app.InputIssue, "duplicate_package_identity"):
            lock([package("root"), package("root")])
        with self.assertRaisesRegex(app.InputIssue, "duplicate_resolved_dependency"):
            lock([package("root", dependencies=["dep", "dep 1.0.0"]), package("dep")])

    def test_cycles_and_direct_precedence(self):
        graph = lock([package("root", dependencies=["direct", "shared"]),
                      package("direct", dependencies=["shared", "root"]),
                      package("shared", dependencies=["leaf"]), package("leaf", dependencies=["direct"])])
        scopes = app.classify(graph, app.root_of(graph, "root", "1.0.0"))
        self.assertEqual(scopes[app.Key("root", "1.0.0", None)], "root")
        self.assertEqual(scopes[app.Key("shared", "1.0.0", None)], "direct")
        self.assertEqual(scopes[app.Key("leaf", "1.0.0", None)], "transitive")

    def test_checksum_value_and_presence_not_integrity_claim(self):
        source = "registry+https://synthetic.invalid/index"
        before = lock([package("root", dependencies=["dep"]), package("dep", source=source, checksum="a"*64)])
        after = lock([package("root", dependencies=["dep"]), package("dep", source=source, checksum="b"*64)])
        comparison = app.compare(before, after, "root", "1.0.0", "1.0.0")["comparison"]
        self.assertEqual(comparison["category_counts"], {"checksum_value_changed": 1})
        without = lock([package("root", dependencies=["dep"]), package("dep", source=source)])
        comparison = app.compare(before, without, "root", "1.0.0", "1.0.0")["comparison"]
        self.assertEqual(comparison["category_counts"], {"checksum_presence_changed": 1})

    def test_ambiguous_replacements_not_paired(self):
        before = lock([package("root", dependencies=["dep 1.0.0", "dep 2.0.0"]), package("dep"), package("dep", "2.0.0")])
        after = lock([package("root", dependencies=["dep 3.0.0", "dep 4.0.0"]), package("dep", "3.0.0"), package("dep", "4.0.0")])
        report = app.compare(before, after, "root", "1.0.0", "1.0.0")
        self.assertEqual(report["status"], "inconclusive")
        self.assertFalse(report["complete"])
        self.assertEqual(report["comparison"]["ambiguous_replacement_name_groups"], 1)
        self.assertEqual(report["comparison"]["category_counts"]["package_added"], 2)
        self.assertEqual(report["comparison"]["category_counts"]["package_removed"], 2)
        self.assertNotIn("version_changed", report["comparison"]["category_counts"])

    def test_root_selection_change_does_not_erase_exact_identities(self):
        graph = lock([package("root"), package("root", "2.0.0")])
        comparison = app.compare(graph, graph, "root", "1.0.0", "2.0.0")["comparison"]
        self.assertTrue(comparison["selected_root"]["identity_changed"])
        self.assertEqual(comparison["category_counts"], {"scope_changed": 2})
        self.assertEqual(comparison["before_identity_changes"]["root"], 0)

    def test_explicit_root_version_transition(self):
        before = lock([package("root")])
        after = lock([package("root", "2.0.0")])
        change = app.compare(before, after, "root", "1.0.0", "2.0.0")["comparison"]["changes"][0]
        self.assertEqual(change["matching"], "explicit_root_transition")
        self.assertEqual(change["kinds"], ["version_changed"])

    def test_scope_change_when_direct_edge_added(self):
        before = lock([package("root", dependencies=["mid"]), package("mid", dependencies=["leaf"]), package("leaf")])
        after = lock([package("root", dependencies=["mid", "leaf"]), package("mid", dependencies=["leaf"]), package("leaf")])
        comparison = app.compare(before, after, "root", "1.0.0", "1.0.0")["comparison"]
        leaf = next(c for c in comparison["changes"] if c["before_scope"] == "transitive")
        self.assertEqual(leaf["after_scope"], "direct")
        self.assertEqual(leaf["kinds"], ["scope_changed"])
        self.assertEqual(comparison["root_direct_identity_edges_added"], 1)

    def test_private_tokens_never_echoed(self):
        source = "git+https://synthetic-private-marker.invalid/source#abc"
        before = lock([package("synthetic-private-root", dependencies=["synthetic-private-leaf"]), package("synthetic-private-leaf", source=source, checksum="a"*64)])
        after = lock([package("synthetic-private-root", dependencies=["synthetic-private-leaf"]), package("synthetic-private-leaf", "2.0.0", source=source, checksum="b"*64)])
        output = json.dumps(app.compare(before, after, "synthetic-private-root", "1.0.0", "1.0.0"))
        for marker in ("synthetic-private", "a"*64, "b"*64, "2.0.0"):
            self.assertNotIn(marker, output)

    def test_deterministic_summary_ordinal_references(self):
        old = self.compare_fixture("transitive")
        new = self.compare_fixture("transitive")
        self.assertEqual(json.dumps(old, sort_keys=True), json.dumps(new, sort_keys=True))
        self.assertEqual([x["before_ordinal"] for x in new["comparison"]["changes"]], [2, 3])

    def test_no_change_is_observed_not_product_pass(self):
        report = self.compare_fixture("before")
        self.assertEqual(report["status"], "observed")
        self.assertEqual(report["verification"], "offline_unverified_input")
        self.assertEqual(report["comparison"]["changes"], [])

    def test_invalid_metadata_and_unsupported_version(self):
        for item in (package("root", "01.0.0"), package("root", "1.0.0-01"),
                     package("root", checksum="bad"), package("root", source="unknown+opaque"),
                     {**package("root"), "raw_secret_field": "synthetic"}):
            with self.subTest(item=item), self.assertRaises(app.InputIssue):
                lock([item])
        with self.assertRaisesRegex(app.InputIssue, "unsupported_lock_version"):
            lock([package("root")], version=2)

    def test_duplicate_toml_key_and_overflow_rejected(self):
        for data in (b"version=4\nversion=4\n", b" "*(app.MAX_BYTES+1), b"version = 4\npackage = [[[", b"\xff"):
            with self.subTest(length=len(data)), self.assertRaises(app.InputIssue):
                app.parse_lock(data)

    def test_cli_usage_errors_do_not_echo_private_marker(self):
        marker = "synthetic-private-marker"
        result = subprocess.run([sys.executable, "-B", str(ROOT / "cargo_lock_diff.py"),
                                 "--" + marker, marker], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertNotIn(marker.encode(), result.stderr)
        self.assertEqual(result.stderr, b"Invalid or incomplete arguments. Use --help.\n")
        # Also reject an extra token after a fully populated command.
        args = [sys.executable, "-B", str(ROOT / "cargo_lock_diff.py"),
                "--before", str(fixture("before")), "--after", str(fixture("before")),
                "--root-name", "project", "--before-root-version", "1.0.0",
                "--after-root-version", "1.0.0", "--" + marker]
        result = subprocess.run(args, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertNotIn(marker.encode(), result.stderr)

    def test_oversized_numeric_lock_versions_not_accepted(self):
        for number in ("9" * 5_000, "0x" + "f" * 5_000):
            data = ("version = " + number + "\n[[package]]\nname = \"root\"\nversion = \"1.0.0\"\n").encode()
            with self.subTest(length=len(number)), self.assertRaises(app.InputIssue):
                app.parse_lock(data)

    def test_explicit_regular_cargo_lock_required(self):
        with self.assertRaisesRegex(app.InputIssue, "explicit_cargo_lock_required"):
            app.read_lock(FIXTURES)
        with self.assertRaisesRegex(app.InputIssue, "explicit_cargo_lock_required"):
            app.read_lock(Path("/dev/null"))


if __name__ == "__main__":
    unittest.main()
