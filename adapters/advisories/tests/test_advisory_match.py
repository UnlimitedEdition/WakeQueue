"""Synthetic controls only; no registry, provider, private records or network."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import advisory_match as app

FIXTURE = ROOT / "fixtures" / "synthetic-current.json"
MARKER = "PrivateCanaryF47B"


def sample():
    return json.loads(FIXTURE.read_bytes())


def report(value):
    return app.evaluate(json.dumps(value, separators=(",", ":")).encode())


def advisory(identifier="advisory-extra", eco="cargo", name="fixture-lib",
             versions=None):
    return {"id": identifier, "ecosystem": eco,
            "affected": [{"name": name, "versions": versions or ["1.0.0"]}]}


class AdvisoryTests(unittest.TestCase):
    def assert_invalid(self, value, code):
        result = report(value)
        self.assertEqual(result["evaluation"], "invalid_input")
        self.assertEqual(result["reason_code"], code)
        self.assertEqual(result["verification"], "offline_unverified_input")
        self.assertEqual(result["gate"], "indeterminate")
        self.assertNotIn("results", result)
        self.assertNotIn(MARKER, json.dumps(result))

    def test_fixture_literal_matching_and_unknown_coverage(self):
        result = app.evaluate(FIXTURE.read_bytes())
        self.assertEqual(result["snapshot_state"], "fresh")
        self.assertEqual(result["evaluation"], "partial")
        self.assertEqual(result["package_count"], 5)
        self.assertEqual(result["declared_matched_package_count"], 2)
        self.assertEqual(result["declared_match_count"], 2)
        self.assertEqual(result["unknown_package_count"], 2)
        self.assertEqual([row["status"] for row in result["results"]], [
            "exact_match_in_supplied_snapshot",
            "no_exact_match_in_supplied_snapshot",
            "exact_match_in_supplied_snapshot",
            "unknown_partial_coverage",
            "unknown_missing_ecosystem_coverage",
        ])
        self.assertEqual([row["declared_advisory_ordinals"] for row in result["results"]],
                         [[1], [], [2], [], []])
        self.assertEqual(result["verification"], "offline_unverified_input")
        self.assertEqual(result["gate"], "indeterminate")

    def test_exact_literal_identity_includes_ecosystem_case_and_build(self):
        value = sample()
        value["snapshot"]["advisories"] = [
            advisory(eco="cargo", name="Fixture", versions=["1.0.0+build"])
        ]
        value["lock"]["packages"] = [
            {"ecosystem": "cargo", "name": "Fixture", "version": "1.0.0+build"},
            {"ecosystem": "cargo", "name": "fixture", "version": "1.0.0+build"},
            {"ecosystem": "cargo", "name": "Fixture", "version": "1.0.0"},
            {"ecosystem": "npm", "name": "Fixture", "version": "1.0.0+build"},
        ]
        result = report(value)
        self.assertEqual([row["declared_match_count"] for row in result["results"]],
                         [1, 0, 0, 0])

    def test_multiple_distinct_advisory_ordinals_not_collapsed(self):
        value = sample()
        value["snapshot"]["advisories"].append(advisory())
        result = report(value)
        self.assertEqual(result["results"][0]["declared_advisory_ordinals"], [1, 3])
        self.assertEqual(result["declared_matched_package_count"], 2)
        self.assertEqual(result["declared_match_count"], 3)

    def test_fresh_literal_match_survives_missing_coverage_claim(self):
        value = sample()
        value["snapshot"]["coverage"] = []
        result = report(value)
        self.assertEqual(result["results"][0]["coverage_claim"], "undeclared")
        self.assertEqual(result["results"][0]["status"], "exact_match_in_supplied_snapshot")
        self.assertEqual(result["results"][1]["status"], "unknown_missing_ecosystem_coverage")

    def test_no_match_never_means_safe_even_with_complete_claim(self):
        value = sample()
        value["snapshot"]["advisories"] = []
        value["lock"]["packages"] = value["lock"]["packages"][:2]
        result = report(value)
        self.assertEqual(result["evaluation"], "complete")
        self.assertEqual(result["status_counts"]["no_exact_match_in_supplied_snapshot"], 2)
        self.assertEqual(result["gate"], "indeterminate")
        self.assertEqual(result["verification"], "offline_unverified_input")
        self.assertNotIn("safe", json.dumps(result))
        self.assertNotIn("pass", json.dumps(result))

    def test_snapshot_age_boundary_is_inclusive(self):
        value = sample()  # exactly 86,400 seconds old
        self.assertEqual(report(value)["snapshot_state"], "fresh")
        value["as_of"] = "2027-01-01T00:00:01Z"
        result = report(value)
        self.assertEqual(result["snapshot_state"], "stale")
        self.assertEqual(result["unknown_package_count"], 5)
        self.assertEqual(result["status_counts"]["unknown_stale_snapshot"], 5)
        self.assertEqual(result["declared_matched_package_count"], 2)
        self.assertEqual(result["results"][0]["declared_advisory_ordinals"], [1])

    def test_future_snapshot_is_unknown_and_preserves_literal_matches(self):
        value = sample()
        value["as_of"] = "2026-12-30T23:59:59Z"
        result = report(value)
        self.assertEqual(result["snapshot_state"], "future")
        self.assertEqual(result["status_counts"]["unknown_future_snapshot"], 5)
        self.assertEqual(result["declared_match_count"], 2)
        self.assertEqual(result["gate"], "indeterminate")

    def test_zero_age_and_calendar_boundaries(self):
        value = sample()
        value["max_snapshot_age_seconds"] = 0
        value["as_of"] = value["snapshot"]["captured_at"]
        self.assertEqual(report(value)["snapshot_state"], "fresh")
        value["as_of"] = "2026-12-31T00:00:01Z"
        self.assertEqual(report(value)["snapshot_state"], "stale")
        value["snapshot"]["captured_at"] = "2028-02-29T23:59:59Z"
        value["as_of"] = "2028-03-01T00:00:00Z"
        value["max_snapshot_age_seconds"] = 1
        self.assertEqual(report(value)["snapshot_state"], "fresh")
        for invalid in ["2027-02-29T00:00:00Z", "2027-01-01T24:00:00Z",
                        "2027-01-01T00:00:60Z", "2027-01-01T00:00:00+00:00"]:
            copy = deepcopy(value)
            copy["as_of"] = invalid
            self.assert_invalid(copy, "invalid_utc_timestamp")

    def test_duplicate_coverage_and_invalid_claim_rejected(self):
        value = sample()
        value["snapshot"]["coverage"].append(deepcopy(value["snapshot"]["coverage"][0]))
        self.assert_invalid(value, "duplicate_coverage_ecosystem")
        value = sample()
        value["snapshot"]["coverage"][0]["claim"] = "guaranteed_safe"
        self.assert_invalid(value, "unsupported_coverage_claim")

    def test_duplicate_advisory_ids_rejected_even_across_ecosystems(self):
        value = sample()
        row = deepcopy(value["snapshot"]["advisories"][0])
        row["ecosystem"] = "pypi"
        value["snapshot"]["advisories"].append(row)
        self.assert_invalid(value, "duplicate_advisory_id")

    def test_duplicate_affected_names_and_versions_are_rejected(self):
        value = sample()
        affected = value["snapshot"]["advisories"][0]["affected"]
        affected.append(deepcopy(affected[0]))
        self.assert_invalid(value, "duplicate_affected_name")
        value = sample()
        value["snapshot"]["advisories"][0]["affected"][0]["versions"] = ["1.0.0", "1.0.0"]
        self.assert_invalid(value, "duplicate_affected_version")

    def test_duplicate_locked_identity_rejected_but_distinct_versions_allowed(self):
        value = sample()
        value["lock"]["packages"].append(deepcopy(value["lock"]["packages"][0]))
        self.assert_invalid(value, "duplicate_locked_package")
        value = sample()
        value["lock"]["packages"].append(
            {"ecosystem": "cargo", "name": "fixture-lib", "version": "1.1.0"})
        self.assertEqual(report(value)["declared_matched_package_count"], 3)

    def test_range_tokens_and_unrecognized_exact_versions_rejected(self):
        for version in ["*", "^1.0.0", "~1.0.0", ">=1.0.0", "1.0 || 2.0",
                        "1.0,2.0", "v1.0/2.0", "", "a..b", "x\n"]:
            value = sample()
            value["snapshot"]["advisories"][0]["affected"][0]["versions"] = [version]
            self.assert_invalid(value, "invalid_exact_version")
            value = sample()
            value["lock"]["packages"][0]["version"] = version
            self.assert_invalid(value, "invalid_exact_version")

    def test_token_bounds_and_path_like_names_never_accepted(self):
        for name in ["../fixture", "/root", "scope/extra/pkg", "@scope/../fixture",
                     "x\n", "a" * 129, "a..b"]:
            value = sample()
            value["lock"]["packages"][0]["name"] = name
            self.assert_invalid(value, "invalid_package_name")
        value = sample()
        value["snapshot"]["advisories"][0]["id"] = "a" * 81
        self.assert_invalid(value, "invalid_advisory_id")
        value = sample()
        value["snapshot"]["coverage"][0]["ecosystem"] = "CARGO"
        self.assert_invalid(value, "invalid_ecosystem")

    def test_version_and_age_fields_exact_not_boolean_or_string(self):
        for field, value, error in [
            ("schema_version", True, "unsupported_manifest_version"),
            ("schema_version", "1", "unsupported_manifest_version"),
            ("max_snapshot_age_seconds", -1, "snapshot_age_limit_out_of_domain"),
            ("max_snapshot_age_seconds", True, "snapshot_age_limit_out_of_domain"),
            ("max_snapshot_age_seconds", app.MAX_AGE_SECONDS + 1,
             "snapshot_age_limit_out_of_domain"),
        ]:
            copy = sample()
            copy[field] = value
            self.assert_invalid(copy, error)
        for section, reason in [("snapshot", "unsupported_snapshot_version"),
                                ("lock", "unsupported_lock_version")]:
            copy = sample()
            copy[section]["schema_version"] = False
            self.assert_invalid(copy, reason)

    def test_unsupported_provenance_does_not_imply_verified_source(self):
        value = sample()
        value["snapshot"]["source_kind"] = "real"
        self.assert_invalid(value, "unsupported_source_kind")

    def test_unknown_fields_not_silently_dropped_at_any_level(self):
        for target in ("top", "snapshot", "coverage", "advisory", "affected", "lock", "package"):
            value = sample()
            locations = {"top": value, "snapshot": value["snapshot"],
                         "coverage": value["snapshot"]["coverage"][0],
                         "advisory": value["snapshot"]["advisories"][0],
                         "affected": value["snapshot"]["advisories"][0]["affected"][0],
                         "lock": value["lock"], "package": value["lock"]["packages"][0]}
            locations[target][MARKER] = MARKER
            result = report(value)
            self.assertEqual(result["evaluation"], "invalid_input")
            self.assertNotIn(MARKER, json.dumps(result))

    def test_duplicate_json_keys_escaped_and_nested_rejected(self):
        raw = json.dumps(sample(), separators=(",", ":"))
        duplicates = [
            raw.replace('"schema_version":1', '"schema_version":1,"schema_versi\\u006fn":1', 1),
            raw.replace('"claim":"declared_complete"',
                        '"claim":"declared_complete","claim":"declared_partial"', 1),
            raw.replace('"name":"fixture-lib"',
                        '"name":"fixture-lib","name":"fixture-other"', 1),
        ]
        for raw in duplicates:
            self.assertEqual(app.evaluate(raw.encode())["reason_code"], "duplicate_json_member")

    def test_invalid_numeric_and_deep_or_malformed_json_rejected(self):
        for data in [b'{"schema_version":1.0}', b'{"schema_version":1e0}',
                     b'{"schema_version":NaN}', b'{"schema_version":Infinity}']:
            self.assertEqual(app.evaluate(data)["reason_code"], "noninteger_numeric_literal")
        giant = b'{"schema_version":' + b'9' * 5000 + b'}'
        self.assertEqual(app.evaluate(giant)["reason_code"], "integer_literal_limit")
        deep = b"[" * 30 + b"0" + b"]" * 30
        self.assertEqual(app.evaluate(deep)["reason_code"], "input_structure_limit")
        for data in [b"{}", b"[", b"\xff", b"{}{}"]:
            self.assertEqual(app.evaluate(data)["evaluation"], "invalid_input")

    def test_byte_limit_uses_otherwise_valid_json(self):
        raw = json.dumps(sample(), separators=(",", ":")).encode()
        padded = raw.ljust(app.MAX_BYTES, b" ")
        self.assertEqual(app.evaluate(padded)["snapshot_state"], "fresh")
        self.assertEqual(app.evaluate(padded + b" ")["reason_code"], "input_byte_limit")

    def test_exact_locked_package_count_limit(self):
        value = sample()
        value["lock"]["packages"] = [
            {"ecosystem": "cargo", "name": f"pkg-{i}", "version": "1"}
            for i in range(app.MAX_PACKAGES)]
        result = report(value)
        self.assertEqual(result["package_count"], app.MAX_PACKAGES)
        self.assertLess(len(json.dumps(result, separators=(",", ":")).encode()),
                        app.MAX_OUTPUT_BYTES)
        value["lock"]["packages"].append(
            {"ecosystem": "cargo", "name": "extra", "version": "1"})
        self.assert_invalid(value, "package_count_limit")

    def test_empty_or_excess_advisory_coverage_affected_lists(self):
        value = sample()
        value["lock"]["packages"] = []
        self.assert_invalid(value, "package_count_limit")
        value = sample()
        value["snapshot"]["coverage"] = [
            {"ecosystem": f"eco-{i}", "claim": "declared_partial"}
            for i in range(app.MAX_COVERAGE + 1)]
        self.assert_invalid(value, "coverage_count_limit")
        value = sample()
        value["snapshot"]["advisories"] = [
            advisory(identifier=f"a-{i}") for i in range(app.MAX_ADVISORIES + 1)]
        self.assert_invalid(value, "advisory_count_limit")
        value = sample()
        value["snapshot"]["advisories"][0]["affected"] = []
        self.assert_invalid(value, "affected_name_count_limit")
        value = sample()
        value["snapshot"]["advisories"][0]["affected"] = [
            {"name": f"item-{i}", "versions": ["1"]}
            for i in range(app.MAX_NAMES_PER_ADVISORY + 1)]
        self.assert_invalid(value, "affected_name_count_limit")
        value = sample()
        value["snapshot"]["advisories"][0]["affected"][0]["versions"] = [
            f"v-{i}" for i in range(app.MAX_VERSIONS_PER_NAME + 1)]
        self.assert_invalid(value, "affected_version_count_limit")

    def test_total_affected_version_budget(self):
        value = sample()
        versions = [f"v{i}" for i in range(app.MAX_VERSIONS_PER_NAME)]
        value["snapshot"]["advisories"] = [
            advisory(identifier=f"a-{i}", versions=versions)
            for i in range(app.MAX_AFFECTED_VERSIONS // app.MAX_VERSIONS_PER_NAME)]
        value["lock"]["packages"] = [
            {"ecosystem": "cargo", "name": "fixture-lib", "version": "v0"}]
        result = report(value)
        self.assertEqual(result["affected_version_count"], app.MAX_AFFECTED_VERSIONS)
        self.assertEqual(result["declared_match_count"], 500)
        value["snapshot"]["advisories"].append(advisory(identifier="extra"))
        self.assert_invalid(value, "affected_version_total_limit")

    def test_private_valid_identifiers_versions_and_invalid_diagnostics_never_echo(self):
        value = sample()
        private_eco = "private-ecosystem-f47b"
        private_version = "PrivateVersionF47B"
        private_name = "PrivateNameF47B"
        value["snapshot"]["coverage"] = [
            {"ecosystem": private_eco, "claim": "declared_complete"}]
        value["snapshot"]["advisories"] = [
            advisory(identifier=MARKER, eco=private_eco, name=private_name,
                     versions=[private_version])]
        value["lock"]["packages"] = [
            {"ecosystem": private_eco, "name": private_name, "version": private_version}]
        result = report(value)
        self.assertEqual(result["declared_match_count"], 1)
        for private in [MARKER, private_eco, private_version, private_name]:
            self.assertNotIn(private, json.dumps(result))
        value["lock"]["packages"][0]["version"] = "/" + MARKER
        self.assert_invalid(value, "invalid_exact_version")

    def test_cli_exit_usage_and_fixed_sanitized_errors(self):
        command = [sys.executable, "-B", str(ROOT / "advisory_match.py")]
        success = subprocess.run(command, input=FIXTURE.read_bytes(),
                                 capture_output=True, timeout=5)
        self.assertEqual(success.returncode, 0)
        self.assertEqual(json.loads(success.stdout)["gate"], "indeterminate")
        self.assertEqual(success.stderr, b"")
        invalid = subprocess.run(command, input=("{\""+MARKER+"\":").encode(),
                                 capture_output=True, timeout=5)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["evaluation"], "invalid_input")
        self.assertNotIn(MARKER.encode(), invalid.stdout + invalid.stderr)
        usage = subprocess.run(command + ["--" + MARKER],
                               capture_output=True, timeout=5)
        self.assertEqual(usage.returncode, 2)
        self.assertEqual(usage.stdout, b"")
        self.assertNotIn(MARKER.encode(), usage.stderr)


if __name__ == "__main__":
    unittest.main()
