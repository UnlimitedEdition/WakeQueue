"""Bounded, local dictionary parity evaluator. No project execution or network."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import re
import sys
from typing import Any

MAX_BYTES = 1024 * 1024
MAX_LOCALES = 32
MAX_MESSAGES_PER_LOCALE = 2_000
MAX_TOTAL_ENTRIES = 10_000
MAX_KEY_BYTES = 160
MAX_TEXT_BYTES = 4_096
MAX_FINDINGS = 1_000
MAX_INTEGER_DIGITS = 20

LOCALE_PATTERN = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,6}")
PLACEHOLDER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")

# All emitted categories are program-owned literals, not strings from the input.
FAIL_CATEGORIES = (
    "missing_key",
    "extra_key",
    "duplicate_key",
    "placeholder_mismatch",
    "fallback_unknown",
    "fallback_cycle",
    "fallback_placeholder_mismatch",
)
UNKNOWN_CATEGORIES = (
    "placeholder_syntax_unsupported",
    "placeholder_comparison_unavailable",
    "fallback_comparison_unavailable",
)
INFO_CATEGORIES = ("fallback_resolvable", "fallback_unresolved")
CATEGORIES = FAIL_CATEGORIES + UNKNOWN_CATEGORIES + INFO_CATEGORIES


class InputError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class JSONObject:
    """Keep JSON object member order and duplicates, unlike a standard dict."""

    def __init__(self, pairs: list[tuple[str, Any]]):
        self.pairs = pairs


@dataclass
class Dictionary:
    ordinal: int
    locale: str
    fallback: str | None
    keys: dict[str, list[str]]
    placeholders: dict[str, Counter[str] | None]


def object_fields(value: Any, expected: set[str]) -> dict[str, Any]:
    if not isinstance(value, JSONObject):
        raise InputError("invalid_structure")
    result = {}
    for name, content in value.pairs:
        if name in result:
            raise InputError("duplicate_structural_member")
        result[name] = content
    if set(result) != expected:
        raise InputError("invalid_structure")
    return result


def valid_locale(value: Any) -> bool:
    return isinstance(value, str) and LOCALE_PATTERN.fullmatch(value) is not None


def utf8_size(value: str, reason: str) -> int:
    try:
        return len(value.encode("utf-8", errors="strict"))
    except UnicodeEncodeError as exc:
        raise InputError(reason) from exc


def placeholders(text: str) -> Counter[str] | None:
    """Parse only simple named fields and doubled literal braces.

    Returning None means unsupported syntax; it does not imply an empty set.
    Repeated fields are significant for this intentionally strict contract.
    """
    counts: Counter[str] = Counter()
    index = 0
    while index < len(text):
        if text.startswith("{{", index) or text.startswith("}}", index):
            index += 2
        elif text[index] == "{":
            end = text.find("}", index + 1)
            if end == -1:
                return None
            name = text[index + 1:end]
            if PLACEHOLDER_PATTERN.fullmatch(name) is None:
                return None
            counts[name] += 1
            index = end + 1
        elif text[index] == "}":
            return None
        else:
            index += 1
    return counts


def _reject_constant(_: str) -> None:
    raise ValueError("non-JSON numeric constant")


def _bounded_integer(token: str) -> int:
    # Reject long integer literals before conversion even if the interpreter's
    # own integer-digit guard is disabled or unavailable.
    digits = token[1:] if token.startswith("-") else token
    if len(digits) > MAX_INTEGER_DIGITS:
        raise InputError("integer_literal_limit")
    return int(token)


def parse_document(data: bytes) -> tuple[Dictionary, list[Dictionary]]:
    if not isinstance(data, bytes):
        raise InputError("invalid_input_type")
    if len(data) > MAX_BYTES:
        raise InputError("input_size_limit")
    try:
        source = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise InputError("invalid_utf8") from exc
    try:
        document = json.loads(
            source,
            object_pairs_hook=JSONObject,
            parse_constant=_reject_constant,
            parse_int=_bounded_integer,
        )
    except InputError:
        raise
    except (ValueError, RecursionError, OverflowError) as exc:
        raise InputError("malformed_json") from exc

    top = object_fields(document, {"schema_version", "baseline_locale", "locales"})
    version = top["schema_version"]
    if type(version) is not int:
        raise InputError("invalid_schema_version")
    if version != 1:
        raise InputError("unsupported_schema_version")
    if not valid_locale(top["baseline_locale"]):
        raise InputError("invalid_locale")
    baseline_id = top["baseline_locale"].lower()
    raw_locales = top["locales"]
    if not isinstance(raw_locales, list):
        raise InputError("invalid_structure")
    if not 2 <= len(raw_locales) <= MAX_LOCALES:
        raise InputError("locale_count_limit")

    dictionaries: list[Dictionary] = []
    by_locale: dict[str, Dictionary] = {}
    total_entries = 0
    for ordinal, raw in enumerate(raw_locales, 1):
        fields = object_fields(raw, {"locale", "fallback", "messages"})
        if not valid_locale(fields["locale"]):
            raise InputError("invalid_locale")
        locale = fields["locale"].lower()
        if locale in by_locale:
            raise InputError("duplicate_locale")
        fallback = fields["fallback"]
        if fallback is not None:
            if not valid_locale(fallback):
                raise InputError("invalid_fallback")
            fallback = fallback.lower()
        messages = fields["messages"]
        if not isinstance(messages, JSONObject):
            raise InputError("invalid_messages")
        total_entries += len(messages.pairs)
        if len(messages.pairs) > MAX_MESSAGES_PER_LOCALE or total_entries > MAX_TOTAL_ENTRIES:
            raise InputError("message_count_limit")
        keys: dict[str, list[str]] = {}
        for key, text in messages.pairs:
            if (
                not key
                or utf8_size(key, "invalid_message_key") > MAX_KEY_BYTES
                or any(ord(character) < 32 or ord(character) == 127 for character in key)
            ):
                raise InputError("invalid_message_key")
            if not isinstance(text, str) or utf8_size(text, "invalid_message_value") > MAX_TEXT_BYTES:
                raise InputError("invalid_message_value")
            keys.setdefault(key, []).append(text)
        parsed = {
            key: placeholders(values[0]) if len(values) == 1 else None
            for key, values in keys.items()
        }
        dictionary = Dictionary(ordinal, locale, fallback, keys, parsed)
        dictionaries.append(dictionary)
        by_locale[locale] = dictionary

    baseline = by_locale.get(baseline_id)
    if baseline is None:
        raise InputError("baseline_not_found")
    if baseline.fallback is not None:
        raise InputError("baseline_fallback_must_be_null")
    if not baseline.keys:
        raise InputError("empty_baseline")
    return baseline, dictionaries


def fallback_chain(
    dictionary: Dictionary, by_locale: dict[str, Dictionary]
) -> tuple[str, list[Dictionary]]:
    if dictionary.fallback is None:
        return "none", []
    chain = []
    seen = {dictionary.locale}
    next_locale = dictionary.fallback
    while next_locale is not None:
        if next_locale in seen:
            return "cycle", chain
        target = by_locale.get(next_locale)
        if target is None:
            return "unknown_target", chain
        seen.add(next_locale)
        chain.append(target)
        next_locale = target.fallback
    return "declared_valid", chain


class Findings:
    """Complete counters with a bounded, deterministic ordinal-only detail list."""

    def __init__(self):
        self.counts = {category: 0 for category in CATEGORIES}
        self.rows: list[dict[str, Any]] = []

    def add(
        self,
        category: str,
        locale: int,
        key: int | None = None,
        *,
        occurrences: int | None = None,
        fallback_locale: int | None = None,
    ) -> None:
        self.counts[category] += 1
        if len(self.rows) >= MAX_FINDINGS:
            return
        row: dict[str, Any] = {"category": category, "locale": locale}
        if key is not None:
            row["key"] = key
        if occurrences is not None:
            row["occurrences"] = occurrences
        if fallback_locale is not None:
            row["fallback_locale"] = fallback_locale
        self.rows.append(row)

    def total(self) -> int:
        return sum(self.counts.values())


def evaluate(data: bytes) -> dict[str, Any]:
    try:
        baseline, dictionaries = parse_document(data)
    except InputError as exc:
        return invalid_report(exc.code)

    by_locale = {item.locale: item for item in dictionaries}
    # Ordinals are local to this report, stable for this exact ordered manifest.
    # The baseline's unique keys come first, then first-seen target-only keys.
    key_ordinals = {key: index for index, key in enumerate(baseline.keys, 1)}
    for dictionary in dictionaries:
        for key in dictionary.keys:
            if key not in key_ordinals:
                key_ordinals[key] = len(key_ordinals) + 1

    findings = Findings()
    locale_rows = []
    for dictionary in dictionaries:
        locale = dictionary.ordinal
        fallback_state, chain = fallback_chain(dictionary, by_locale)
        if fallback_state == "unknown_target":
            findings.add("fallback_unknown", locale)
        elif fallback_state == "cycle":
            findings.add("fallback_cycle", locale)
        direct_target = by_locale.get(dictionary.fallback) if dictionary.fallback else None
        locale_rows.append({
            "locale": locale,
            "baseline": dictionary is baseline,
            "unique_keys": len(dictionary.keys),
            "fallback_state": fallback_state,
            "fallback_locale": direct_target.ordinal if direct_target is not None else None,
        })

        for key, values in dictionary.keys.items():
            ordinal = key_ordinals[key]
            if len(values) > 1:
                findings.add("duplicate_key", locale, ordinal, occurrences=len(values))
            elif dictionary.placeholders[key] is None:
                findings.add("placeholder_syntax_unsupported", locale, ordinal)

        if dictionary is baseline:
            continue

        for key in baseline.keys:
            ordinal = key_ordinals[key]
            source_fields = baseline.placeholders[key]
            if key in dictionary.keys:
                fields = dictionary.placeholders[key]
                if source_fields is None or fields is None:
                    findings.add("placeholder_comparison_unavailable", locale, ordinal)
                elif fields != source_fields:
                    findings.add("placeholder_mismatch", locale, ordinal)
                continue

            findings.add("missing_key", locale, ordinal)
            if dictionary.fallback is None:
                continue
            # Do not infer a valid fallback through a broken or cyclic chain.
            if fallback_state != "declared_valid":
                findings.add("fallback_unresolved", locale, ordinal)
                continue
            provider = next((candidate for candidate in chain if key in candidate.keys), None)
            if provider is None:
                findings.add("fallback_unresolved", locale, ordinal)
                continue
            # A duplicate is ambiguous; an unsupported value cannot establish
            # placeholder parity. Preserve the missing-key result regardless.
            fields = provider.placeholders[key]
            if source_fields is None or fields is None:
                findings.add(
                    "fallback_comparison_unavailable", locale, ordinal,
                    fallback_locale=provider.ordinal,
                )
            elif fields != source_fields:
                findings.add(
                    "fallback_placeholder_mismatch", locale, ordinal,
                    fallback_locale=provider.ordinal,
                )
            else:
                findings.add(
                    "fallback_resolvable", locale, ordinal,
                    fallback_locale=provider.ordinal,
                )

        for key in dictionary.keys:
            if key not in baseline.keys:
                findings.add("extra_key", locale, key_ordinals[key])

    failed = any(findings.counts[category] for category in FAIL_CATEGORIES)
    unknown = any(findings.counts[category] for category in UNKNOWN_CATEGORIES)
    return {
        "schema_version": 1,
        "report_type": "dictionary_parity",
        "evaluation": "partial" if unknown else "complete",
        "verdict": "fail" if failed else "indeterminate" if unknown else "pass",
        "baseline_locale": baseline.ordinal,
        "locale_count": len(dictionaries),
        "baseline_key_count": len(baseline.keys),
        "locale_summaries": locale_rows,
        "counts": findings.counts,
        "findings": findings.rows,
        "findings_omitted": findings.total() - len(findings.rows),
    }


def invalid_report(code: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "dictionary_parity",
        "evaluation": "unsupported_input" if code == "unsupported_schema_version" else "invalid_input",
        "verdict": "indeterminate",
        "reason_code": code,
    }


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print("Usage: python3 -B parity.py < local-manifest.json")
        print("Outputs ordinal-only dictionary parity JSON; never executes a project.")
        return 0
    if args:
        print("Unsupported arguments; use --help.", file=sys.stderr)
        return 2
    try:
        report = evaluate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except OSError:
        report = invalid_report("input_read_error")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
    return 1 if report["evaluation"] in {"invalid_input", "unsupported_input"} else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
