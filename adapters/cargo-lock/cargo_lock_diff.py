"""Offline, advisory comparison of two explicit Cargo.lock v3/v4 projections.

No Cargo commands, package code, source URLs, network or file writes.
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import sys
import tomllib
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
MAX_PACKAGES = 5_000
MAX_PACKAGE_REFS = 500
MAX_TOTAL_REFS = 50_000
MAX_SOURCE_LENGTH = 2_048
NAME = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
                     r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
                     r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\Z")
CHECKSUM = re.compile(r"[0-9a-f]{64}\Z")
REFERENCE = re.compile(r"([A-Za-z0-9_-]{1,128})(?: ([^ ()]+)(?: \((.+)\))?)?\Z")
SCOPES = ("root", "direct", "transitive", "outside_root")
PACKAGE_FIELDS = {"name", "version", "source", "checksum", "dependencies"}


class InputIssue(ValueError):
    """Fixed reason code for malformed or unsupported declared lock data."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputIssue(reason)


def package_name(value: Any) -> str:
    require(isinstance(value, str) and NAME.fullmatch(value) is not None, "invalid_package_name")
    return value


def package_version(value: Any) -> str:
    require(isinstance(value, str) and len(value) <= 128 and VERSION.fullmatch(value) is not None,
            "invalid_package_version")
    core = value.split("+", 1)[0]
    if "-" in core:
        identifiers = core.split("-", 1)[1].split(".")
        require(not any(item.isdigit() and len(item) > 1 and item.startswith("0") for item in identifiers),
                "invalid_package_version")
    return value


def package_source(value: Any) -> str:
    require(isinstance(value, str) and 1 <= len(value) <= MAX_SOURCE_LENGTH
            and all(33 <= ord(char) <= 126 for char in value)
            and value.startswith(("registry+", "git+", "sparse+"))
            and len(value.split("+", 1)[1]) > 0, "unsupported_package_source")
    # Source strings are opaque. Never parse or fetch URLs.
    return value


@dataclass(frozen=True)
class Key:
    name: str
    version: str
    source: str | None


@dataclass(frozen=True)
class Package:
    ordinal: int
    key: Key
    checksum: str | None
    dependencies: tuple[str, ...]


@dataclass(frozen=True)
class Graph:
    lock_version: int
    packages: dict[Key, Package]
    edges: dict[Key, frozenset[Key]]


def parse_reference(value: str) -> tuple[str, str | None, str | None]:
    require(isinstance(value, str) and len(value) <= MAX_SOURCE_LENGTH + 260,
            "invalid_dependency_reference")
    match = REFERENCE.fullmatch(value)
    require(match is not None, "invalid_dependency_reference")
    name, version, source = match.groups()
    return package_name(name), package_version(version) if version is not None else None, (
        package_source(source) if source is not None else None)


def parse_lock(data: bytes) -> Graph:
    require(len(data) <= MAX_BYTES, "lock_exceeds_byte_limit")
    try:
        raw = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, ValueError, RecursionError, OverflowError) as exc:
        raise InputIssue("malformed_lock") from exc
    require(set(raw) == {"version", "package"}, "unsupported_lock_fields")
    require(type(raw["version"]) is int and raw["version"] in (3, 4), "unsupported_lock_version")
    items = raw["package"]
    require(isinstance(items, list) and 1 <= len(items) <= MAX_PACKAGES, "invalid_package_count")
    packages: dict[Key, Package] = {}
    by_name: dict[str, list[Key]] = collections.defaultdict(list)
    by_version: dict[tuple[str, str], list[Key]] = collections.defaultdict(list)
    total_refs = 0
    for ordinal, item in enumerate(items, 1):
        require(isinstance(item, dict) and {"name", "version"} <= set(item) <= PACKAGE_FIELDS,
                "unsupported_package_fields")
        name = package_name(item["name"])
        version = package_version(item["version"])
        source = package_source(item["source"]) if "source" in item else None
        checksum = item.get("checksum")
        require(checksum is None or (isinstance(checksum, str) and CHECKSUM.fullmatch(checksum) is not None),
                "invalid_checksum")
        references = item.get("dependencies", [])
        require(isinstance(references, list) and len(references) <= MAX_PACKAGE_REFS
                and all(isinstance(ref, str) and len(ref) <= MAX_SOURCE_LENGTH + 260 for ref in references),
                "invalid_dependency_list")
        require(len(set(references)) == len(references), "duplicate_dependency_reference")
        total_refs += len(references)
        require(total_refs <= MAX_TOTAL_REFS, "lock_exceeds_reference_limit")
        key = Key(name, version, source)
        require(key not in packages, "duplicate_package_identity")
        packages[key] = Package(ordinal, key, checksum, tuple(references))
        by_name[name].append(key)
        by_version[name, version].append(key)

    edges: dict[Key, frozenset[Key]] = {}
    for key, package in packages.items():
        targets: set[Key] = set()
        for raw_ref in package.dependencies:
            name, version, source = parse_reference(raw_ref)
            if source is not None:
                candidate = Key(name, version, source)
                matches = [candidate] if candidate in packages else []
            elif version is not None:
                matches = by_version.get((name, version), [])
            else:
                matches = by_name.get(name, [])
            require(bool(matches), "unresolved_dependency_reference")
            require(len(matches) == 1, "ambiguous_dependency_reference")
            require(matches[0] not in targets, "duplicate_resolved_dependency")
            targets.add(matches[0])
        edges[key] = frozenset(targets)
    return Graph(raw["version"], packages, edges)


def root_of(graph: Graph, name: str, version: str) -> Key:
    # Explicit selection, never guess among members of a workspace.
    root = Key(package_name(name), package_version(version), None)
    require(root in graph.packages, "selected_local_root_missing")
    return root


def classify(graph: Graph, root: Key) -> dict[Key, str]:
    direct = graph.edges[root] - {root}
    reachable = {root}
    stack = list(direct)
    while stack:
        key = stack.pop()
        if key in reachable:
            continue
        reachable.add(key)
        stack.extend(graph.edges[key] - reachable)
    return {key: ("root" if key == root else "direct" if key in direct else
                  "transitive" if key in reachable else "outside_root") for key in graph.packages}


def base_report(status: str, reasons: list[dict[str, str]]) -> dict[str, Any]:
    return {"schema_version": 1, "format": "wakequeue.cargo_lock_diff",
            "verification": "offline_unverified_input", "status": status,
            "complete": status == "observed", "reasons": reasons,
            "comparison": None}


def compare(before: Graph, after: Graph, name: str, before_version: str, after_version: str) -> dict[str, Any]:
    """Compare literal lock metadata; ordinal references never echo identity strings."""
    old_root = root_of(before, name, before_version)
    new_root = root_of(after, name, after_version)
    old_scopes = classify(before, old_root)
    new_scopes = classify(after, new_root)
    old_keys, new_keys = set(before.packages), set(after.packages)
    shared = old_keys & new_keys
    # Preserve all shared package identities even when the selected root
    # changes. A root-version transition may be paired only if both identities
    # are otherwise unmatched; exact package identities take precedence.
    paired = [(key, key, "exact_identity") for key in shared]
    old_unpaired, new_unpaired = old_keys - shared, new_keys - shared
    if old_root != new_root and old_root in old_unpaired and new_root in new_unpaired:
        paired.append((old_root, new_root, "explicit_root_transition"))
        old_unpaired.remove(old_root)
        new_unpaired.remove(new_root)

    old_by_name: dict[str, list[Key]] = collections.defaultdict(list)
    new_by_name: dict[str, list[Key]] = collections.defaultdict(list)
    for key in old_unpaired:
        old_by_name[key.name].append(key)
    for key in new_unpaired:
        new_by_name[key.name].append(key)
    ambiguous_groups = 0
    for pkg_name in set(old_by_name) & set(new_by_name):
        old_matches, new_matches = old_by_name[pkg_name], new_by_name[pkg_name]
        if len(old_matches) == len(new_matches) == 1:
            # Not an authenticated identity: same-name replacement, inferred
            # only when unambiguous among the remaining package identities.
            old, new = old_matches[0], new_matches[0]
            paired.append((old, new, "inferred_unique_name_transition"))
            old_unpaired.remove(old)
            new_unpaired.remove(new)
        else:
            ambiguous_groups += 1
    reasons = ([{"side": "comparison", "code": "ambiguous_same_name_replacements"}]
               if ambiguous_groups else [])
    report = base_report("inconclusive" if ambiguous_groups else "observed", reasons)
    changes = []
    categories: collections.Counter[str] = collections.Counter()
    old_identity_scopes: collections.Counter[str] = collections.Counter()
    new_identity_scopes: collections.Counter[str] = collections.Counter()

    def append(old: Key | None, new: Key | None, matching: str, kinds: list[str]) -> None:
        old_scope = old_scopes.get(old) if old is not None else None
        new_scope = new_scopes.get(new) if new is not None else None
        old_edges = before.edges[old] if old is not None else frozenset()
        new_edges = after.edges[new] if new is not None else frozenset()
        removed_edges, added_edges = len(old_edges - new_edges), len(new_edges - old_edges)
        if removed_edges or added_edges:
            kinds.append("dependency_edges_changed")
        if old is not None and new is not None and old_scope != new_scope:
            kinds.append("scope_changed")
        if not kinds:
            return
        identity_changed = matching != "exact_identity"
        if identity_changed and old_scope is not None:
            old_identity_scopes[old_scope] += 1
        if identity_changed and new_scope is not None:
            new_identity_scopes[new_scope] += 1
        categories.update(kinds)
        changes.append({
            "before_ordinal": before.packages[old].ordinal if old is not None else None,
            "after_ordinal": after.packages[new].ordinal if new is not None else None,
            "before_scope": old_scope, "after_scope": new_scope,
            "matching": matching, "kinds": sorted(kinds),
            "added_dependency_edges": added_edges, "removed_dependency_edges": removed_edges,
        })

    for old, new, matching in paired:
        a, b = before.packages[old], after.packages[new]
        kinds = []
        if old.version != new.version:
            kinds.append("version_changed")
        if old.source != new.source:
            kinds.append("source_changed")
        if (a.checksum is None) != (b.checksum is None):
            kinds.append("checksum_presence_changed")
        elif a.checksum != b.checksum:
            kinds.append("checksum_value_changed")
        append(old, new, matching, kinds)
    for key in old_unpaired:
        append(key, None, "unpaired_removal", ["package_removed"])
    for key in new_unpaired:
        append(None, key, "unpaired_addition", ["package_added"])
    changes.sort(key=lambda c: (c["before_ordinal"] is None, c["before_ordinal"] or 0,
                                c["after_ordinal"] is None, c["after_ordinal"] or 0))
    old_direct, new_direct = before.edges[old_root] - {old_root}, after.edges[new_root] - {new_root}
    old_scope_counts = collections.Counter(old_scopes.values())
    new_scope_counts = collections.Counter(new_scopes.values())
    report["comparison"] = {
        "before_lock_version": before.lock_version, "after_lock_version": after.lock_version,
        "selected_root": {"before_ordinal": before.packages[old_root].ordinal,
                          "after_ordinal": after.packages[new_root].ordinal,
                          "identity_changed": old_root != new_root},
        "before_package_counts": {scope: old_scope_counts[scope] for scope in SCOPES},
        "after_package_counts": {scope: new_scope_counts[scope] for scope in SCOPES},
        "before_identity_changes": {scope: old_identity_scopes[scope] for scope in SCOPES},
        "after_identity_changes": {scope: new_identity_scopes[scope] for scope in SCOPES},
        "root_direct_identity_edges_removed": len(old_direct - new_direct),
        "root_direct_identity_edges_added": len(new_direct - old_direct),
        "before_checksum_missing_count": sum(p.checksum is None for p in before.packages.values()),
        "after_checksum_missing_count": sum(p.checksum is None for p in after.packages.values()),
        "ambiguous_replacement_name_groups": ambiguous_groups,
        "category_counts": dict(sorted(categories.items())),
        "changes": changes,
    }
    return report


def read_lock(path: Path) -> Graph:
    require(path.name == "Cargo.lock", "explicit_cargo_lock_required")
    if os.name == "nt":
        require(not path.drive or (len(path.drive) == 2 and path.drive[0].isalpha()
                                  and path.drive[1] == ":"), "unsupported_input_path")
    initial = path.lstat()
    require(stat.S_ISREG(initial.st_mode) and initial.st_size <= MAX_BYTES, "invalid_lock_file")
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    require(not (getattr(initial, "st_file_attributes", 0) & reparse), "invalid_lock_file")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(stat.S_ISREG(opened.st_mode) and opened.st_size <= MAX_BYTES, "invalid_lock_file")
        require(not (getattr(opened, "st_file_attributes", 0) & reparse), "invalid_lock_file")
        require((initial.st_dev, initial.st_ino) == (opened.st_dev, opened.st_ino), "input_file_changed")
        return parse_lock(stream.read(MAX_BYTES + 1))


def assess_files(before: Path, after: Path, name: str, before_version: str, after_version: str) -> dict[str, Any]:
    graphs: dict[str, Graph] = {}
    reasons: list[dict[str, str]] = []
    invalid = False
    for side, path in (("before", before), ("after", after)):
        try:
            graphs[side] = read_lock(path)
        except OSError:
            reasons.append({"side": side, "code": "lock_unavailable"})
        except InputIssue as exc:
            reasons.append({"side": side, "code": str(exc)})
            invalid = True
    if reasons:
        return base_report("inconclusive" if invalid else "blocked", reasons)
    try:
        return compare(graphs["before"], graphs["after"], name, before_version, after_version)
    except InputIssue as exc:
        return base_report("inconclusive", [{"side": "comparison", "code": str(exc)}])


class SafeArgumentParser(argparse.ArgumentParser):
    """Keep usage diagnostics free of arbitrary supplied argv strings."""

    def error(self, _message: str) -> None:
        self.exit(2, "Invalid or incomplete arguments. Use --help.\n")


def main(argv: list[str] | None = None) -> int:
    parser = SafeArgumentParser(prog="cargo-lock-diff", description=__doc__)
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--root-name", required=True)
    parser.add_argument("--before-root-version", required=True)
    parser.add_argument("--after-root-version", required=True)
    args = parser.parse_args(argv)
    report = assess_files(args.before, args.after, args.root_name, args.before_root_version,
                          args.after_root_version)
    encoded = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False)
    if len(encoded.encode("ascii")) + 1 > MAX_OUTPUT_BYTES:
        report = base_report("inconclusive", [{"side": "comparison", "code": "output_limit_exceeded"}])
        encoded = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True)
    print(encoded)
    return 0 if report["status"] == "observed" else 3


if __name__ == "__main__":
    sys.exit(main())
