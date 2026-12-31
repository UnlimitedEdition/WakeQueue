"""Deterministic tests; no network, project execution or private fixture data."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import unittest

DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DIRECTORY))
import parity


def encoded(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def locale(name, messages, fallback=None):
    return {"locale": name, "fallback": fallback, "messages": messages}


def manifest(*locales, baseline="en"):
    return {"schema_version": 1, "baseline_locale": baseline, "locales": list(locales)}


def evaluate(value):
    return parity.evaluate(encoded(value))


class FixtureTests(unittest.TestCase):
    def fixture(self, filename):
        return parity.evaluate((DIRECTORY / "fixtures" / filename).read_bytes())

    def test_equal_locales_with_reordered_placeholders_and_baseline_not_first(self):
        result = self.fixture("equal.json")
        self.assertEqual(result["evaluation"], "complete")
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["baseline_locale"], 2)
        self.assertEqual(result["locale_count"], 3)
        self.assertEqual(result["baseline_key_count"], 4)
        self.assertEqual(result["counts"], dict.fromkeys(parity.CATEGORIES, 0))
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["locale_summaries"], [
            {"locale": 1, "baseline": False, "unique_keys": 4, "fallback_state": "declared_valid", "fallback_locale": 2},
            {"locale": 2, "baseline": True, "unique_keys": 4, "fallback_state": "none", "fallback_locale": None},
            {"locale": 3, "baseline": False, "unique_keys": 4, "fallback_state": "declared_valid", "fallback_locale": 1},
        ])

    def test_gaps_have_exact_counts_and_ordinal_refs(self):
        result = self.fixture("gaps.json")
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["evaluation"], "partial")
        expected_counts = dict.fromkeys(parity.CATEGORIES, 0)
        expected_counts.update({
            "missing_key": 3,
            "extra_key": 1,
            "duplicate_key": 1,
            "placeholder_mismatch": 2,
            "placeholder_comparison_unavailable": 1,
            "fallback_resolvable": 1,
            "fallback_comparison_unavailable": 1,
            "fallback_placeholder_mismatch": 1,
        })
        self.assertEqual(result["counts"], expected_counts)
        self.assertEqual(result["findings"], [
            {"category": "duplicate_key", "locale": 2, "key": 1, "occurrences": 2},
            {"category": "placeholder_comparison_unavailable", "locale": 2, "key": 1},
            {"category": "placeholder_mismatch", "locale": 2, "key": 2},
            {"category": "missing_key", "locale": 2, "key": 3},
            {"category": "fallback_resolvable", "locale": 2, "key": 3, "fallback_locale": 1},
            {"category": "extra_key", "locale": 2, "key": 5},
            {"category": "missing_key", "locale": 3, "key": 1},
            {"category": "fallback_comparison_unavailable", "locale": 3, "key": 1, "fallback_locale": 2},
            {"category": "missing_key", "locale": 3, "key": 2},
            {"category": "fallback_placeholder_mismatch", "locale": 3, "key": 2, "fallback_locale": 2},
            {"category": "placeholder_mismatch", "locale": 3, "key": 3},
        ])
        self.assertEqual(result["findings_omitted"], 0)

    def test_unsupported_icu_not_a_pass_or_known_failure(self):
        result = self.fixture("unsupported.json")
        self.assertEqual(result["verdict"], "indeterminate")
        self.assertEqual(result["evaluation"], "partial")
        self.assertEqual(result["counts"]["placeholder_syntax_unsupported"], 2)
        self.assertEqual(result["counts"]["placeholder_comparison_unavailable"], 1)
        self.assertEqual(sum(result["counts"][name] for name in parity.FAIL_CATEGORIES), 0)


class PlaceholderTests(unittest.TestCase):
    def test_supported_named_fields_and_literal_braces(self):
        self.assertEqual(parity.placeholders("{{literal}} {n} {n} {_x}"), Counter(n=2, _x=1))
        self.assertEqual(parity.placeholders("{{{n}}}"), Counter(n=1))
        self.assertEqual(parity.placeholders("ordinary text"), Counter())

    def test_unbalanced_braces_non_named_fields_and_other_brace_grammars_unknown(self):
        for text in ("{", "}", "{0}", "{x-y}", "{x y}", "{x:02}", "{x, plural}", "{x{y}}"):
            with self.subTest(text=text):
                self.assertIsNone(parity.placeholders(text))

    def test_placeholder_multiplicity_is_checked_not_just_set_equality(self):
        result = evaluate(manifest(locale("en", {"a": "{x} {x}"}), locale("sr", {"a": "{x}"})))
        self.assertEqual(result["counts"]["placeholder_mismatch"], 1)
        self.assertEqual(result["verdict"], "fail")

    def test_escaped_braces_not_a_named_field(self):
        result = evaluate(manifest(locale("en", {"a": "{x}"}), locale("sr", {"a": "{{x}}"})))
        self.assertEqual(result["counts"]["placeholder_mismatch"], 1)


class FallbackTests(unittest.TestCase):
    def test_missing_keys_are_not_excused_by_a_resolvable_fallback(self):
        result = evaluate(manifest(locale("en", {"a": "A"}), locale("sr", {}, "en")))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["counts"]["missing_key"], 1)
        self.assertEqual(result["counts"]["fallback_resolvable"], 1)
        self.assertEqual(result["locale_summaries"][1]["fallback_state"], "declared_valid")

    def test_fallback_traverses_chain_and_nearest_provider(self):
        result = evaluate(manifest(
            locale("en", {"a": "{n}"}),
            locale("sr", {"a": "{n}"}, "en"),
            locale("de", {}, "sr"),
        ))
        self.assertIn({"category": "fallback_resolvable", "locale": 3, "key": 1, "fallback_locale": 2}, result["findings"])

    def test_unknown_fallback_reference_and_inherited_unknown_chain(self):
        result = evaluate(manifest(locale("en", {"a": "A"}), locale("sr", {}, "de"), locale("hu", {}, "sr")))
        self.assertEqual(result["counts"]["fallback_unknown"], 2)
        self.assertEqual(result["counts"]["fallback_unresolved"], 2)
        self.assertEqual(result["locale_summaries"][2]["fallback_state"], "unknown_target")

    def test_cycles_including_self_are_detected(self):
        result = evaluate(manifest(
            locale("en", {"a": "A"}),
            locale("de", {}, "sr"),
            locale("sr", {}, "de"),
            locale("hu", {}, "hu"),
        ))
        self.assertEqual(result["counts"]["fallback_cycle"], 3)
        self.assertEqual(result["counts"]["fallback_unresolved"], 3)

    def test_valid_chain_can_lack_requested_key(self):
        result = evaluate(manifest(locale("en", {"a": "A"}), locale("sr", {}), locale("de", {}, "sr")))
        self.assertEqual(result["counts"]["fallback_unresolved"], 1)


class ValidationTests(unittest.TestCase):
    def valid(self):
        return manifest(locale("en", {"a": "A"}), locale("sr", {"a": "B"}))

    def assert_invalid(self, raw, code, status="invalid_input"):
        self.assertEqual(parity.evaluate(raw), {
            "schema_version": 1,
            "report_type": "dictionary_parity",
            "evaluation": status,
            "verdict": "indeterminate",
            "reason_code": code,
        })

    def test_duplicate_structural_members_are_rejected_not_overwritten(self):
        raw = encoded(self.valid())
        self.assert_invalid(b'{"schema_version":1,' + raw[1:], "duplicate_structural_member")
        self.assert_invalid(raw.replace(b'"fallback": null', b'"fallback":null,"fallback":null', 1), "duplicate_structural_member")

    def test_duplicate_dictionary_key_escaped_alias_not_silently_overwritten(self):
        raw = encoded(self.valid()).replace(b'"a": "B"', b'"a":"B","\\u0061":"C"')
        result = parity.evaluate(raw)
        self.assertEqual(result["counts"]["duplicate_key"], 1)
        self.assertEqual(result["counts"]["placeholder_comparison_unavailable"], 1)
        self.assertEqual(result["verdict"], "fail")

    def test_unsupported_version_vs_invalid_version_type(self):
        value = self.valid()
        value["schema_version"] = 2
        self.assert_invalid(encoded(value), "unsupported_schema_version", "unsupported_input")
        for version in [True, "1", 1.0, None]:
            value["schema_version"] = version
            self.assert_invalid(encoded(value), "invalid_schema_version")

    def test_malformed_json_invalid_utf8_and_non_json_constants(self):
        for data in [b'{', b'{} {}', b'{"x":NaN}', b'{"x":1e999999,}', b'[' * 2000]:
            self.assert_invalid(data, "malformed_json")
        self.assert_invalid(b"\xff\xfe", "invalid_utf8")

    def test_integer_literal_limit_independent_of_interpreter_guard(self):
        raw = encoded(self.valid())
        has_guard = hasattr(sys, "set_int_max_str_digits")
        prior = sys.get_int_max_str_digits() if has_guard else None
        try:
            if has_guard:
                sys.set_int_max_str_digits(0)
            for length in [21, 5_000, 100_000]:
                for prefix in [b"", b"-"]:
                    digits = prefix + b"9" * length
                    self.assert_invalid(
                        raw.replace(b'"schema_version": 1', b'"schema_version": ' + digits),
                        "integer_literal_limit",
                    )
            self.assert_invalid(
                raw.replace(b'"schema_version": 1', b'"schema_version": ' + b"9" * 20),
                "unsupported_schema_version", "unsupported_input",
            )
        finally:
            if has_guard:
                sys.set_int_max_str_digits(prior)

    def test_shape_and_locale_contract(self):
        value = self.valid()
        value["extra"] = "PRIVATE"
        self.assert_invalid(encoded(value), "invalid_structure")
        self.assert_invalid(encoded(manifest(locale("en", {"a": "A"}), locale("EN", {"a": "B"}))), "duplicate_locale")
        self.assert_invalid(encoded(manifest(locale("en", {"a": "A"}), locale("sr_R", {"a": "B"}))), "invalid_locale")
        self.assert_invalid(encoded(manifest(locale("en", {"a": "A"}), locale("sr", {"a": "B"}), baseline="de")), "baseline_not_found")
        self.assert_invalid(encoded(manifest(locale("en", {"a": "A"}, "sr"), locale("sr", {"a": "B"}))), "baseline_fallback_must_be_null")

    def test_no_comparison_scope_and_empty_baseline_cannot_be_green(self):
        self.assert_invalid(encoded(manifest(locale("en", {"a": "A"}))), "locale_count_limit")
        self.assert_invalid(encoded(manifest(locale("en", {}), locale("sr", {}))), "empty_baseline")

    def test_case_insensitive_locale_references_but_literal_keys(self):
        result = evaluate(manifest(locale("EN", {"A": "A"}), locale("sr-Latn-RS", {"a": "B"}, "en"), baseline="en"))
        self.assertEqual(result["counts"]["missing_key"], 1)
        self.assertEqual(result["counts"]["extra_key"], 1)
        self.assertEqual(result["counts"]["fallback_resolvable"], 1)

    def test_key_and_value_limits_types_and_lone_surrogates(self):
        for key in ["", "line\nbreak", "a" * (parity.MAX_KEY_BYTES + 1), "é" * 81]:
            self.assert_invalid(encoded(manifest(locale("en", {key: "A"}), locale("sr", {}))), "invalid_message_key")
        for value in [True, [], {}, None, "x" * (parity.MAX_TEXT_BYTES + 1)]:
            self.assert_invalid(encoded(manifest(locale("en", {"a": value}), locale("sr", {}))), "invalid_message_value")
        raw = encoded(self.valid()).replace(b'"a": "B"', b'"a":"\\ud800"')
        self.assert_invalid(raw, "invalid_message_value")

    def test_byte_limit_checked_before_parsing(self):
        raw = encoded(self.valid())
        padded = raw + b" " * (parity.MAX_BYTES - len(raw))
        self.assertEqual(parity.evaluate(padded)["verdict"], "pass")
        self.assert_invalid(padded + b" ", "input_size_limit")

    def test_message_count_and_total_entry_limits(self):
        messages = {str(n): "x" for n in range(parity.MAX_MESSAGES_PER_LOCALE + 1)}
        self.assert_invalid(encoded(manifest(locale("en", messages), locale("sr", {}))), "message_count_limit")
        messages.pop(str(parity.MAX_MESSAGES_PER_LOCALE))
        locales = [locale("en", messages)] + [locale("zz-X" + str(n), messages) for n in range(5)]
        self.assert_invalid(encoded(manifest(*locales)), "message_count_limit")

    def test_bounded_details_keep_complete_counts(self):
        messages = {str(n): "x" for n in range(2_000)}
        result = evaluate(manifest(locale("en", messages), locale("sr", {}), locale("hu", {})))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["counts"]["missing_key"], 4_000)
        self.assertEqual(len(result["findings"]), parity.MAX_FINDINGS)
        self.assertEqual(result["findings_omitted"], 4_000 - parity.MAX_FINDINGS)


class PrivacyAndCliTests(unittest.TestCase):
    def test_output_has_only_fixed_categories_counts_and_ordinal_identifiers(self):
        raw = manifest(
            locale("zz-SECRET99", {"PRIVATE-KEY": "{secret_field} PRIVATE-TEXT"}),
            locale("zz-PRIVATE9", {"PRIVATE-KEY": "{wrong_field} PRIVATE-OTHER", "PRIVATE-EXTRA": "PRIVATE-TEXT"}, "zz-SECRET99"),
            baseline="zz-SECRET99",
        )
        result = evaluate(raw)
        rendered = json.dumps(result)
        for fragment in ["zz-SECRET99", "zz-PRIVATE9", "PRIVATE-KEY", "PRIVATE-TEXT", "PRIVATE-OTHER", "PRIVATE-EXTRA", "secret_field", "wrong_field"]:
            self.assertNotIn(fragment, rendered)
        self.assertTrue(all(type(row["locale"]) is int for row in result["findings"]))
        self.assertTrue(all(type(row["key"]) is int for row in result["findings"] if "key" in row))

    def test_malformed_input_never_echoed_and_exit_status_represents_input_only(self):
        script = DIRECTORY / "parity.py"
        malformed = subprocess.run([sys.executable, "-B", str(script)], input=b'{"PRIVATE-UNFINISHED', capture_output=True, timeout=10)
        self.assertEqual(malformed.returncode, 1)
        self.assertEqual(malformed.stderr, b"")
        self.assertNotIn(b"PRIVATE", malformed.stdout)
        self.assertEqual(json.loads(malformed.stdout)["reason_code"], "malformed_json")

        bad = subprocess.run([sys.executable, "-B", str(script)], input=(DIRECTORY / "fixtures" / "gaps.json").read_bytes(), capture_output=True, timeout=10)
        self.assertEqual(bad.returncode, 0)
        self.assertEqual(bad.stderr, b"")
        self.assertEqual(json.loads(bad.stdout)["verdict"], "fail")

        unknown_arg = subprocess.run([sys.executable, "-B", str(script), "PRIVATE-ARG"], capture_output=True, timeout=10)
        self.assertEqual(unknown_arg.returncode, 2)
        self.assertNotIn(b"PRIVATE-ARG", unknown_arg.stderr + unknown_arg.stdout)

    def test_reproducible_output_given_same_bytes(self):
        data = (DIRECTORY / "fixtures" / "gaps.json").read_bytes()
        self.assertEqual(parity.evaluate(data), parity.evaluate(data))


if __name__ == "__main__":
    unittest.main()
