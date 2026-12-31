#!/usr/bin/env python3
"""Evaluate a bounded, declared documentation tree without following its links."""
from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from typing import Any

MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MAX_FILES = 2000
MAX_SNAPSHOTS = 256
MAX_MARKDOWN = 256 * 1024
MAX_LINES = 20_000
MAX_LINE = 16_384
MAX_LINKS = 10_000
MAX_DEPTH = 12
MAX_VALUES = 20_000
MAX_PATH = 1024
MAX_COMPONENTS = 32
SEGMENT = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INLINE = re.compile(r"\[([^\[\]\\`<>\r\n]+)\]\(([^()\[\]\r\n]*)\)")
BACKTICKS = re.compile(r"`+")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
BARE_URL = re.compile(r"(?:https?://|mailto:|www\.)", re.IGNORECASE)
LINK_STATUSES = ("target_present", "target_missing", "invalid_relative_path", "unverified")


class InputError(ValueError):
    """Messages are fixed reason codes, never untrusted input."""


class UnsupportedMarkdown(ValueError):
    """A document cannot be interpreted by this deliberately narrow grammar."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InputError(reason)


def exact(value: Any, keys: set[str], reason: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == keys, reason)
    return value


def load_json(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result

    def integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 3, "integer_token_limit")
        return int(raw)

    def other_number(_raw: str) -> None:
        raise InputError("unsupported_numeric_value")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                          parse_int=integer, parse_float=other_number,
                          parse_constant=other_number)
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, InputError):
            raise
        raise InputError("invalid_json") from None

    pending = [(root, 1)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        require(count <= MAX_VALUES and depth <= MAX_DEPTH, "input_structure_limit")
        if type(value) is dict:
            for key, item in value.items():
                require(len(key) <= 64 and not has_surrogate(key), "invalid_json_key")
                pending.append((item, depth + 1))
        elif type(value) is list:
            pending.extend((item, depth + 1) for item in value)
        elif type(value) is str:
            require(len(value) <= MAX_MARKDOWN and not has_surrogate(value), "invalid_json_string")
    return root


def has_surrogate(text: str) -> bool:
    return any(0xD800 <= ord(char) <= 0xDFFF for char in text)


def valid_component(component: str) -> bool:
    return (SEGMENT.fullmatch(component) is not None and
            component not in (".", "..") and not component.endswith("."))


def manifest_path(value: Any) -> str:
    require(type(value) is str and 0 < len(value) <= MAX_PATH, "invalid_manifest_path")
    parts = value.split("/")
    require(len(parts) <= MAX_COMPONENTS and all(map(valid_component, parts)),
            "invalid_manifest_path")
    return value


def is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))


def validate(raw: Any) -> tuple[list[str], dict[str, str], set[str]]:
    root = exact(raw, {"schema_version", "source", "files", "documents"}, "invalid_manifest_shape")
    require(type(root["schema_version"]) is int and root["schema_version"] == 1,
            "unsupported_schema_version")
    require(type(root["source"]) is str and root["source"] in ("synthetic", "recorded_redacted"),
            "unsupported_source")
    require(type(root["files"]) is list and len(root["files"]) <= MAX_FILES,
            "invalid_manifest_files")
    files: list[str] = []
    for item in root["files"]:
        files.append(manifest_path(item))
    file_set = set(files)
    require(len(file_set) == len(files), "duplicate_manifest_path")
    directories = {""}
    for path in files:
        parts = path.split("/")
        directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
    require(not file_set.intersection(directories), "manifest_file_directory_conflict")

    require(type(root["documents"]) is list and len(root["documents"]) <= MAX_SNAPSHOTS,
            "invalid_document_snapshots")
    snapshots: dict[str, str] = {}
    for item in root["documents"]:
        doc = exact(item, {"path", "markdown"}, "invalid_document_shape")
        path = manifest_path(doc["path"])
        require(path in file_set and is_markdown(path), "snapshot_not_declared_markdown")
        require(path not in snapshots, "duplicate_document_snapshot")
        content = doc["markdown"]
        require(type(content) is str and not has_surrogate(content), "invalid_markdown_text")
        require(len(content.encode("utf-8")) <= MAX_MARKDOWN, "markdown_byte_limit")
        require(not any(ord(c) < 32 and c not in "\t\r\n" for c in content),
                "invalid_markdown_text")
        snapshots[path] = content
    return files, snapshots, directories


def scan(markdown: str) -> tuple[list[str], int, int]:
    """Parse only a conservative, top-level, single-line inline-link subset.

    Complex context makes the *whole* source unknown, not a partial green.
    Top-level fenced code and same-line balanced code spans are ignored.
    """
    # A single leading Unicode BOM is a transport marker, not prose.
    lines = markdown.removeprefix("\ufeff").split("\n")
    require(len(lines) <= MAX_LINES, "markdown_line_limit")
    if lines[0].rstrip(" \t\r") in ("---", "+++"):
        raise UnsupportedMarkdown
    links: list[str] = []
    ignored_fences = ignored_spans = 0
    opened: tuple[str, int] | None = None
    for line in lines:
        if line.endswith("\r"):
            line = line[:-1]
        require(len(line.encode("utf-8")) <= MAX_LINE, "markdown_line_byte_limit")
        if "\r" in line:
            raise UnsupportedMarkdown
        fence = FENCE.fullmatch(line)
        if opened is not None:
            if (fence and fence[1][0] == opened[0] and len(fence[1]) >= opened[1]
                    and not fence[2].strip()):
                opened = None
            continue
        if fence:
            marker, info = fence.groups()
            if marker[0] == "`" and "`" in info:
                raise UnsupportedMarkdown
            opened = (marker[0], len(marker))
            ignored_fences += 1
            continue
        if not line.strip():
            continue
        # Blockquote, indented blocks, and complex nesting are outside scope.
        if line.startswith((" ", "\t", ">", "$$")):
            raise UnsupportedMarkdown
        # Scan only unescaped, nonnested labels with an unambiguous delimiter.
        offset = 0
        while offset < len(line):
            char = line[offset]
            if char == "`":
                run = BACKTICKS.match(line, offset)
                assert run is not None
                end = next((match.end() for match in BACKTICKS.finditer(line, run.end())
                            if len(match[0]) == len(run[0])), None)
                if end is None:
                    raise UnsupportedMarkdown
                offset = end
                ignored_spans += 1
                continue
            if char == "[":
                candidate = INLINE.match(line, offset)
                if candidate is None or (offset > 0 and line[offset - 1] == "!"):
                    raise UnsupportedMarkdown
                links.append(candidate[2])
                require(len(links) <= MAX_LINKS, "link_observation_limit")
                offset = candidate.end()
                continue
            # Reference labels, HTML/autolinks, escape context, and raw URLs
            # may alter the interpretation. Refuse rather than guess.
            if char in ("]", "<", chr(92)) or BARE_URL.match(line, offset):
                raise UnsupportedMarkdown
            offset += 1
    if opened is not None:
        raise UnsupportedMarkdown
    return links, ignored_fences, ignored_spans


def classify(destination: str, source: str, files: set[str], directories: set[str]) -> tuple[str, str]:
    # External and ambiguous syntax is never fetched or interpreted as a URL.
    if destination.startswith("//"):
        return "unverified", "external_destination"
    if re.match(r"^[A-Za-z]:", destination) or "\\" in destination:
        return "invalid_relative_path", "unsupported_relative_path"
    if SCHEME.match(destination):
        return "unverified", "external_destination"
    if destination.startswith("/"):
        return "invalid_relative_path", "absolute_relative_path"
    if "#" in destination:
        return "unverified", "anchor_not_checked"
    if "?" in destination:
        return "unverified", "query_not_checked"
    if not destination:
        return "unverified", "empty_destination"
    if (any(c.isspace() or ord(c) > 127 for c in destination)
            or any(c in "%<>\"'&`" for c in destination)):
        return "unverified", "unsupported_destination_syntax"
    if len(destination) > MAX_PATH:
        return "invalid_relative_path", "unsupported_relative_path"

    segments = destination.split("/")
    trailing_slash = segments[-1] == ""
    if trailing_slash:
        segments.pop()
    if not segments or len(segments) > MAX_COMPONENTS:
        return "invalid_relative_path", "unsupported_relative_path"
    base = source.split("/")[:-1]
    for item in segments:
        if "/".join(base) in files:
            return "invalid_relative_path", "file_used_as_directory"
        if item == ".":
            continue
        if item == "..":
            if not base:
                return "invalid_relative_path", "outside_declared_root"
            base.pop()
            continue
        if not valid_component(item):
            return "invalid_relative_path", "unsupported_relative_path"
        base.append(item)
        if len(base) > MAX_COMPONENTS:
            return "invalid_relative_path", "unsupported_relative_path"
    target = "/".join(base)
    if len(target) > MAX_PATH:
        return "invalid_relative_path", "unsupported_relative_path"
    if target in files and trailing_slash:
        return "invalid_relative_path", "file_used_as_directory"
    if target in directories or trailing_slash:
        return "unverified", "directory_target_not_checked"
    if target in files:
        return "target_present", "listed_in_manifest"
    return "target_missing", "absent_from_manifest"


def inconclusive(reason: str) -> dict[str, Any]:
    return {"schema_version": 1, "format": "wakequeue.offline_document_links",
            "evidence": "offline_manifest_unverified", "status": "inconclusive",
            "whole_project_verdict": "not_established", "reason_code": reason,
            "counts": None, "documents": []}


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        files, snapshots, directories = validate(raw)
        file_set = set(files)
        counts = {
            "declared_files": len(files),
            "declared_documents": sum(is_markdown(path) for path in files),
            "snapshots_present": len(snapshots), "snapshots_missing": 0,
            "documents_analyzed": 0, "documents_unverified": 0,
            "links_observed": 0, "fenced_blocks_ignored": 0, "inline_spans_ignored": 0,
            **dict.fromkeys(LINK_STATUSES, 0),
        }
        results = []
        for index, path in enumerate(files, 1):
            if not is_markdown(path):
                continue
            record = {"source_ref": f"file_{index:04d}", "links": []}
            if path not in snapshots:
                record.update(status="unverified", reason_code="missing_document_snapshot")
                counts["snapshots_missing"] += 1
                counts["documents_unverified"] += 1
            else:
                try:
                    links, fences, spans = scan(snapshots[path])
                except UnsupportedMarkdown:
                    record.update(status="unverified", reason_code="unsupported_markdown_syntax")
                    counts["documents_unverified"] += 1
                else:
                    require(counts["links_observed"] + len(links) <= MAX_LINKS, "link_observation_limit")
                    record.update(status="analyzed", reason_code=None)
                    counts["documents_analyzed"] += 1
                    counts["fenced_blocks_ignored"] += fences
                    counts["inline_spans_ignored"] += spans
                    for position, dest in enumerate(links, 1):
                        status, reason = classify(dest, path, file_set, directories)
                        record["links"].append({"link_ref": f"link_{position:04d}",
                                                "status": status, "reason_code": reason})
                        counts[status] += 1
                    counts["links_observed"] += len(links)
            results.append(record)

        return {"schema_version": 1, "format": "wakequeue.offline_document_links",
                "evidence": "offline_manifest_unverified", "status": "evaluated",
                "whole_project_verdict": "not_established", "counts": counts,
                "documents": results}
    except InputError as exc:
        return inconclusive(str(exc))


def guard_windows_path(value: str) -> None:
    path = PureWindowsPath(value)
    require(not path.drive or re.fullmatch(r"[A-Za-z]:", path.drive) is not None,
            "unsupported_input_path")
    require(not value.startswith(chr(92) * 2) and not value.startswith("//"),
            "unsupported_input_path")
    devices = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    devices |= {prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"}
    for part in path.parts:
        if part != path.anchor:
            base = part.split(".", 1)[0].rstrip(" .").upper()
            require(":" not in part and base not in devices, "unsupported_input_path")


def read_input(path: Path) -> Any:
    if os.name == "nt":
        guard_windows_path(str(path))
    before = path.lstat()
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

    def regular(info: os.stat_result) -> bool:
        return (stat.S_ISREG(info.st_mode) and info.st_size <= MAX_INPUT
                and not bool(getattr(info, "st_file_attributes", 0) & reparse))

    require(regular(before), "invalid_input_file")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(regular(opened), "invalid_input_file")
        require((before.st_dev, before.st_ino) == (opened.st_dev, opened.st_ino), "input_file_changed")
        return load_json(stream.read(MAX_INPUT + 1))


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["--help"], ["-h"]):
        print("Usage: doc_links.py <local frozen JSON manifest>")
        return 0
    if len(args) != 1 or args[0].startswith("-"):
        result = inconclusive("invalid_cli_arguments")
    else:
        try:
            result = evaluate(read_input(Path(args[0])))
        except InputError as exc:
            result = inconclusive(str(exc))
        except (OSError, ValueError):
            result = inconclusive("input_unavailable")
    encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    if len(encoded) > MAX_OUTPUT:
        result = inconclusive("output_byte_limit")
        encoded = json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False)
    print(encoded)
    return 0 if result["status"] == "evaluated" else 2


if __name__ == "__main__":
    raise SystemExit(main())
