"""Compare supplied fictional inventory and notice declarations, not legal rights.

No project discovery, license-text retrieval, file reads (except stdin),
network access, dependency commands or redistribution approval.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import re
import sys
from typing import Any

MAX_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 3 * 1024 * 1024
MAX_DEPTH = 24
MAX_VALUES = 150_000
MAX_INTEGER_DIGITS = 20
MAX_COMPONENTS = 2_000
MAX_NOTICES = 2_000
MAX_ALTERNATIVES = 16
NAME = re.compile(r"(?:@[A-Za-z0-9][A-Za-z0-9_.-]{0,63}/)?[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+!-]{0,127}\Z")
LICENSE_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,79}\+?\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
UNKNOWN_LICENSE_TOKENS = frozenset(("UNKNOWN", "NOASSERTION", "NONE"))
LICENSE_OPERATOR_TOKENS = frozenset(("OR", "AND", "WITH"))
COMPLETENESS = ("declared_complete", "declared_partial", "unknown")
ASSET_KINDS = ("library", "source_code", "font", "image", "audio", "video", "documentation", "data", "tool", "other")
LICENSE_STATES = (
    "single_declared", "explicit_choice_declared", "ambiguous_choice", "unknown_expression",
    "unknown_expression_with_choice", "unsupported_expression", "choice_not_declared",
)
IDENTITY_STATES = ("matched", "not_listed", "conflicting", "ambiguous", "unknown_metadata")
DIGEST_STATES = ("declared_present", "unknown", "not_established")
NOTICE_STATES = (
    "required_digest_declared", "not_required_by_policy", "required_notice_missing_from_complete_declaration",
    "unknown_notice_completeness", "unknown_notice_digest", "ambiguous_notice_identity",
    "conflicting_notice_identity", "unknown_notice_metadata", "unknown_required_policy",
)
RECORD_STATES = ("metadata_matched", "metadata_conflict", "metadata_unknown", "not_in_declared_inventory", "unknown_inventory_scope")


class InputIssue(ValueError):
    """Only caller-independent reason codes are allowed in this exception."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, code)
    return value


def bounded_list(value: Any, limit: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= limit, code)
    return value


def enum(value: Any, choices: tuple[str, ...], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def text(value: Any, maximum: int, code: str) -> str:
    # Opaque, bounded, printable ASCII. Never interpreted as a path, URL,
    # argument, license text or external identifier with verified semantics.
    require(type(value) is str and 1 <= len(value) <= maximum and value.strip() == value
            and all(32 <= ord(char) <= 126 for char in value), code)
    return value


def optional_text(value: Any, maximum: int, code: str) -> str | None:
    return None if value is None else text(value, maximum, code)


def exact_token(value: Any, pattern: re.Pattern[str], maximum: int, code: str) -> str:
    require(type(value) is str and len(value) <= maximum and pattern.fullmatch(value) is not None
            and ".." not in value and not value.endswith("."), code)
    return value


def version_one(value: Any, code: str) -> None:
    require(type(value) is int and value == 1, code)


def unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_member")
        result[key] = value
    return result


def bounded_integer(raw: str) -> int:
    require(len(raw[1:] if raw.startswith("-") else raw) <= MAX_INTEGER_DIGITS,
            "integer_literal_limit")
    return int(raw)


def reject_noninteger(_raw: str) -> Any:
    raise InputIssue("noninteger_numeric_literal")


def parse_json(data: bytes) -> Any:
    require(len(data) <= MAX_BYTES, "input_byte_limit")
    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members,
                          parse_int=bounded_integer, parse_float=reject_noninteger,
                          parse_constant=reject_noninteger)
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("malformed_json") from exc
    pending = [(root, 1)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(value) is list:
            pending.extend((child, depth + 1) for child in value)
        elif type(value) is dict:
            pending.extend((child, depth + 1) for child in value.values())
    return root


@dataclass(frozen=True)
class Identity:
    name: str
    version: str
    supplier: str | None
    source: str | None
    asset_kind: str | None

    @property
    def primary(self) -> tuple[str, str]:
        return self.name, self.version

    @property
    def metadata(self) -> tuple[str | None, str | None, str | None]:
        return self.supplier, self.source, self.asset_kind


@dataclass(frozen=True)
class Component:
    identity: Identity
    license_expression: str | None
    license_choice: str | None
    notice_required: bool | None


@dataclass(frozen=True)
class Notice:
    identity: Identity
    digest: str | None


@dataclass(frozen=True)
class Manifest:
    inventory_completeness: str
    notice_completeness: str
    components: tuple[Component, ...]
    notices: tuple[Notice, ...]


IDENTITY_FIELDS = {"name", "version", "supplier", "source", "asset_kind"}


def identity(row: dict[str, Any]) -> Identity:
    name = exact_token(row["name"], NAME, 128, "invalid_component_name")
    version = exact_token(row["version"], VERSION, 128, "invalid_exact_version")
    supplier = optional_text(row["supplier"], 160, "invalid_supplier")
    source = optional_text(row["source"], 256, "invalid_source")
    kind = None if row["asset_kind"] is None else enum(row["asset_kind"], ASSET_KINDS, "invalid_asset_kind")
    return Identity(name, version, supplier, source, kind)


def validate(raw: Any) -> Manifest:
    top = exact(raw, {"schema_version", "source_kind", "inventory", "notices"}, "invalid_manifest_fields")
    version_one(top["schema_version"], "unsupported_manifest_version")
    require(type(top["source_kind"]) is str and top["source_kind"] == "synthetic", "unsupported_source_kind")
    inventory = exact(top["inventory"], {"schema_version", "completeness", "components"}, "invalid_inventory_fields")
    notices = exact(top["notices"], {"schema_version", "completeness", "records"}, "invalid_notices_fields")
    version_one(inventory["schema_version"], "unsupported_inventory_version")
    version_one(notices["schema_version"], "unsupported_notices_version")
    inventory_completeness = enum(inventory["completeness"], COMPLETENESS, "invalid_inventory_completeness")
    notice_completeness = enum(notices["completeness"], COMPLETENESS, "invalid_notice_completeness")
    components: list[Component] = []
    component_keys: set[tuple[str, str]] = set()
    for value in bounded_list(inventory["components"], MAX_COMPONENTS, "component_count_limit"):
        row = exact(value, IDENTITY_FIELDS | {"license_expression", "license_choice", "notice_required"},
                    "invalid_component_fields")
        key = identity(row)
        require(key.primary not in component_keys, "duplicate_component_identity")
        component_keys.add(key.primary)
        expression = optional_text(row["license_expression"], 256, "invalid_license_expression")
        choice = optional_text(row["license_choice"], 81, "invalid_license_choice")
        if choice is not None:
            require(is_license_token(choice), "invalid_license_choice")
        policy = row["notice_required"]
        require(policy is None or type(policy) is bool, "invalid_notice_policy")
        components.append(Component(key, expression, choice, policy))
    notice_rows: list[Notice] = []
    seen_notices: set[Identity] = set()
    for value in bounded_list(notices["records"], MAX_NOTICES, "notice_count_limit"):
        row = exact(value, IDENTITY_FIELDS | {"digest"}, "invalid_notice_fields")
        key = identity(row)
        require(key not in seen_notices, "duplicate_notice_identity")
        seen_notices.add(key)
        digest = row["digest"]
        require(digest is None or type(digest) is str and DIGEST.fullmatch(digest) is not None,
                "invalid_notice_digest")
        notice_rows.append(Notice(key, digest))
    return Manifest(inventory_completeness, notice_completeness, tuple(components), tuple(notice_rows))


def is_license_token(value: str) -> bool:
    # A literal SPDX-like token, not an SPDX vocabulary lookup. Reserved
    # expression words and unknown/no-assertion placeholders are not licenses.
    return (LICENSE_TOKEN.fullmatch(value) is not None and ".." not in value
            and not value.endswith((".", ".+"))
            and value.upper().rstrip("+") not in UNKNOWN_LICENSE_TOKENS | LICENSE_OPERATOR_TOKENS)


def license_state(component: Component) -> str:
    expression, choice = component.license_expression, component.license_choice
    if expression is None or expression.upper() in UNKNOWN_LICENSE_TOKENS:
        return "unknown_expression" if choice is None else "unknown_expression_with_choice"
    if is_license_token(expression):
        return "single_declared" if choice is None or choice == expression else "choice_not_declared"
    alternatives = expression.split(" OR ")
    if not 2 <= len(alternatives) <= MAX_ALTERNATIVES or not all(is_license_token(option) for option in alternatives):
        return "unsupported_expression"
    if len(set(alternatives)) != len(alternatives):
        return "unsupported_expression"
    if choice is None:
        return "ambiguous_choice"
    return "explicit_choice_declared" if choice in alternatives else "choice_not_declared"


def metadata_state(intended: Identity, recorded: Identity) -> str:
    pairs = tuple(zip(intended.metadata, recorded.metadata))
    if any(left is not None and right is not None and left != right for left, right in pairs):
        return "metadata_conflict"
    if any(left != right for left, right in pairs):
        return "metadata_unknown"
    return "metadata_matched"


def notice_status(policy: bool | None, match: str, digest: str, completeness: str) -> str:
    if policy is None:
        return "unknown_required_policy"
    if policy is False:
        return "not_required_by_policy"
    if match == "matched":
        return "required_digest_declared" if digest == "declared_present" else "unknown_notice_digest"
    if match == "not_listed":
        return ("required_notice_missing_from_complete_declaration" if completeness == "declared_complete"
                else "unknown_notice_completeness")
    return {
        "conflicting": "conflicting_notice_identity",
        "ambiguous": "ambiguous_notice_identity",
        "unknown_metadata": "unknown_notice_metadata",
    }[match]


def fixed_counts(rows: list[dict[str, Any]], key: str, choices: tuple[str, ...]) -> dict[str, int]:
    counts = Counter(row[key] for row in rows)
    return {choice: counts[choice] for choice in choices}


def report_base() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "report_type": "synthetic_notice_inventory",
        "verification": "offline_unverified_input",
        "gate": "indeterminate",
        "redistribution_assessment": "not_evaluated",
    }


def evaluate(manifest: Manifest) -> dict[str, Any]:
    component_map = {component.identity.primary: component for component in manifest.components}
    groups: dict[tuple[str, str], list[tuple[int, Notice, str]]] = {}
    notice_rows: list[dict[str, Any]] = []
    for ordinal, record in enumerate(manifest.notices, 1):
        component = component_map.get(record.identity.primary)
        if component is None:
            record_state = ("not_in_declared_inventory" if manifest.inventory_completeness == "declared_complete"
                            else "unknown_inventory_scope")
        else:
            record_state = metadata_state(component.identity, record.identity)
            groups.setdefault(record.identity.primary, []).append((ordinal, record, record_state))
        notice_rows.append({
            "notice": ordinal, "record_status": record_state,
            "digest_status": "declared_present" if record.digest is not None else "unknown",
        })

    component_rows: list[dict[str, Any]] = []
    for ordinal, component in enumerate(manifest.components, 1):
        candidates = groups.get(component.identity.primary, [])
        compatible = [row for row in candidates if row[2] != "metadata_conflict"]
        matched_notice: int | None = None
        digest_state = "not_established"
        if not candidates:
            match = "not_listed"
        elif not compatible:
            match = "conflicting"
        elif len(compatible) > 1:
            match = "ambiguous"
        elif compatible[0][2] == "metadata_unknown":
            match = "unknown_metadata"
        else:
            match = "matched"
            matched_notice, record, _status = compatible[0]
            digest_state = "declared_present" if record.digest is not None else "unknown"
        policy = component.notice_required
        component_rows.append({
            "component": ordinal,
            "license_status": license_state(component),
            "notice_policy": "unknown" if policy is None else ("required" if policy else "not_required"),
            "notice_identity_status": match,
            "notice_digest_status": digest_state,
            "notice_status": notice_status(policy, match, digest_state, manifest.notice_completeness),
            "same_primary_candidate_count": len(candidates),
            "compatible_candidate_count": len(compatible),
            "conflicting_candidate_count": len(candidates) - len(compatible),
            "matched_notice": matched_notice,
        })

    # Complete is completion of this declaration comparison only, even if a
    # determinate discrepancy exists; it is never legal or release approval.
    resolved_licenses = {"single_declared", "explicit_choice_declared"}
    determinate_notice = {"required_digest_declared", "not_required_by_policy",
                          "required_notice_missing_from_complete_declaration", "conflicting_notice_identity"}
    complete = (
        bool(component_rows) and manifest.inventory_completeness == manifest.notice_completeness == "declared_complete"
        and all(row["license_status"] in resolved_licenses
                and row["notice_status"] in determinate_notice
                and row["notice_identity_status"] not in {"ambiguous", "unknown_metadata"}
                for row in component_rows)
    )
    return {
        **report_base(),
        "input_status": "evaluated",
        "evaluation": "complete" if complete else "partial",
        "inventory_completeness": manifest.inventory_completeness,
        "notice_completeness": manifest.notice_completeness,
        "component_count": len(component_rows),
        "notice_record_count": len(notice_rows),
        "license_counts": fixed_counts(component_rows, "license_status", LICENSE_STATES),
        "notice_policy_counts": fixed_counts(component_rows, "notice_policy", ("required", "not_required", "unknown")),
        "notice_identity_counts": fixed_counts(component_rows, "notice_identity_status", IDENTITY_STATES),
        "notice_digest_counts": fixed_counts(component_rows, "notice_digest_status", DIGEST_STATES),
        "notice_status_counts": fixed_counts(component_rows, "notice_status", NOTICE_STATES),
        "notice_record_counts": fixed_counts(notice_rows, "record_status", RECORD_STATES),
        "notice_record_digest_counts": fixed_counts(notice_rows, "digest_status", ("declared_present", "unknown")),
        "components": component_rows,
        "notices": notice_rows,
    }


def invalid(code: str) -> dict[str, Any]:
    return {**report_base(), "input_status": "invalid", "evaluation": "not_evaluated", "reason_code": code}


def evaluate_bytes(data: bytes) -> tuple[int, dict[str, Any]]:
    try:
        return 0, evaluate(validate(parse_json(data)))
    except InputIssue as exc:
        return 1, invalid(str(exc))


def encode(report: dict[str, Any]) -> bytes:
    return json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def main(args: list[str]) -> int:
    if args:
        sys.stderr.write("Usage: python3 -B notice_inventory.py < manifest.json\n")
        return 2
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    except OSError:
        code, result = 1, invalid("input_unavailable")
    else:
        code, result = evaluate_bytes(raw)
    output = encode(result)
    if len(output) > MAX_OUTPUT_BYTES:
        code, output = 1, encode(invalid("output_byte_limit"))
    sys.stdout.buffer.write(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
