#!/usr/bin/env python3
"""Bounded offline LCOV record accounting; no instrumentation or trust promotion."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys

MAX_BYTES = 2 * 1024 * 1024
MAX_PHYSICAL_LINES = 200_000
MAX_LINE_BYTES = 16_384
MAX_SOURCES = 1_000
MAX_DETAIL_RECORDS = 100_000
MAX_INTEGER = 10**12
METRICS = ("lines", "branches", "functions")
TOTALS = {
    "LF": ("lines", "found"), "LH": ("lines", "hit"),
    "BRF": ("branches", "found"), "BRH": ("branches", "hit"),
    "FNF": ("functions", "found"), "FNH": ("functions", "hit"),
}


class InputError(ValueError):
    """Only fixed reason codes; never source text or names."""


class Blocked(ValueError):
    """Input cannot be obtained; no result is established."""


def integer(text: str, *, positive: bool = False) -> int:
    if re.fullmatch(r"[0-9]{1,13}", text) is None:
        raise InputError("invalid_number")
    value = int(text)
    if not (int(positive) <= value <= MAX_INTEGER):
        raise InputError("number_out_of_range")
    return value


def opaque(text: str, limit: int = 4096, *, allow_empty: bool = False) -> str:
    if len(text) > limit or (not allow_empty and not text.strip()):
        raise InputError("invalid_opaque_field")
    if any(not char.isprintable() for char in text):
        raise InputError("invalid_opaque_field")
    return text


@dataclass
class Source:
    lines: dict[int, int] = field(default_factory=dict)
    branches: dict[tuple[int, int, int], int] = field(default_factory=dict)
    functions: dict[str, tuple[int, int | None]] = field(default_factory=dict)
    function_hits: dict[str, int] = field(default_factory=dict)
    claims: dict[str, dict[str, int]] = field(
        default_factory=lambda: {metric: {} for metric in METRICS}
    )


def insert(target: dict, key, value) -> None:
    if key in target:
        raise InputError("duplicate_detail_record")
    target[key] = value


def add_record(source: Source, tag: str, value: str) -> bool:
    """Return whether this is a detailed record (for the global record cap)."""
    if tag in TOTALS:
        metric, counter = TOTALS[tag]
        if counter in source.claims[metric]:
            raise InputError("duplicate_claim")
        source.claims[metric][counter] = integer(value)
        return False
    if tag == "DA":
        parts = value.split(",")
        if len(parts) not in (2, 3):
            raise InputError("invalid_line_record")
        number, count = integer(parts[0], positive=True), integer(parts[1])
        if len(parts) == 3 and re.fullmatch(r"[A-Za-z0-9_+/=.-]{1,128}", parts[2]) is None:
            raise InputError("invalid_checksum")
        insert(source.lines, number, count)
    elif tag == "BRDA":
        parts = value.split(",")
        if len(parts) != 4:
            raise InputError("invalid_branch_record")
        key = (integer(parts[0], positive=True), integer(parts[1]), integer(parts[2]))
        # LCOV '-' means the containing block was not executed; branch is known,
        # present in the denominator, and not hit. It is not missing telemetry.
        count = 0 if parts[3] == "-" else integer(parts[3])
        insert(source.branches, key, count)
    elif tag == "FN":
        first, separator, name = value.partition(",")
        if not separator:
            raise InputError("invalid_function_record")
        start, end = integer(first, positive=True), None
        # Support legacy FN:start,name and FN:start,end,name. A numeric second
        # component followed by a comma denotes end line; names with other
        # commas remain intact.
        second, more, remaining = name.partition(",")
        if more and re.fullmatch(r"[0-9]+", second):
            end, name = integer(second, positive=True), remaining
            if end < start:
                raise InputError("invalid_function_range")
        insert(source.functions, opaque(name), (start, end))
    elif tag == "FNDA":
        first, separator, name = value.partition(",")
        if not separator:
            raise InputError("invalid_function_count")
        insert(source.function_hits, opaque(name), integer(first))
    else:
        raise InputError("unsupported_record")
    return True


def parse(data: bytes) -> list[Source]:
    if len(data) > MAX_BYTES:
        raise InputError("input_byte_limit")
    if data.count(b"\n") >= MAX_PHYSICAL_LINES:
        raise InputError("physical_line_limit")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise InputError("invalid_utf8") from None
    sources: list[Source] = []
    seen_sources: set[str] = set()
    active = None
    pending_test_name = False
    detail_count = 0
    for raw in text.split("\n"):
        line = raw.removesuffix("\r")
        if len(line.encode("utf-8")) > MAX_LINE_BYTES:
            raise InputError("line_byte_limit")
        if "\r" in line or "\x00" in line:
            raise InputError("invalid_control_character")
        if not line:
            continue
        if line == "end_of_record":
            if active is None:
                raise InputError("unexpected_record_end")
            sources.append(active)
            active = None
            pending_test_name = False
            continue
        tag, separator, value = line.partition(":")
        if not separator:
            raise InputError("malformed_record")
        if tag == "TN":
            if active is not None or pending_test_name:
                raise InputError("unexpected_test_name")
            opaque(value, allow_empty=True)
            pending_test_name = True
        elif tag == "SF":
            if active is not None:
                raise InputError("missing_record_end")
            identity = opaque(value)
            if identity in seen_sources:
                raise InputError("duplicate_source")
            if len(seen_sources) >= MAX_SOURCES:
                raise InputError("source_limit")
            seen_sources.add(identity)
            active = Source()
        else:
            if active is None:
                raise InputError("record_without_source")
            detail_count += int(add_record(active, tag, value))
            if detail_count > MAX_DETAIL_RECORDS:
                raise InputError("detail_record_limit")
    if active is not None or pending_test_name:
        raise InputError("missing_record_end")
    return sources


@dataclass(frozen=True)
class Counts:
    found: int
    hit: int
    unknown_hit: int
    claimed_found: int | None
    claimed_hit: int | None

    @property
    def reported(self) -> bool:
        return self.found > 0 or self.claimed_found is not None or self.claimed_hit is not None

    @property
    def complete(self) -> bool:
        return self.claimed_found is not None and self.claimed_hit is not None and self.unknown_hit == 0


def checked_counts(values, claims: dict[str, int]) -> Counts:
    values = list(values)
    found = len(values)
    hit = sum(value is not None and value > 0 for value in values)
    unknown_hit = sum(value is None for value in values)
    cf, ch = claims.get("found"), claims.get("hit")
    # Compare per source: opposing mistakes must not cancel in a global sum.
    if cf is not None and cf != found:
        raise InputError("claimed_found_mismatch")
    if ch is not None and not hit <= ch <= hit + unknown_hit:
        raise InputError("claimed_hit_mismatch")
    return Counts(found, hit, unknown_hit, cf, ch)


def source_counts(source: Source) -> dict[str, Counts]:
    if not source.function_hits.keys() <= source.functions.keys():
        raise InputError("function_count_without_definition")
    return {
        "lines": checked_counts(source.lines.values(), source.claims["lines"]),
        "branches": checked_counts(source.branches.values(), source.claims["branches"]),
        "functions": checked_counts(
            (source.function_hits.get(name) for name in source.functions),
            source.claims["functions"],
        ),
    }


def metric_summary(counts: list[Counts]) -> dict:
    reporting = sum(count.reported for count in counts)
    complete = sum(count.complete for count in counts)
    all_complete = bool(counts) and complete == len(counts)
    found = sum(count.found for count in counts)
    hit = sum(count.hit for count in counts)
    unknown_hit = sum(count.unknown_hit for count in counts)
    declared_found = (
        sum(count.claimed_found for count in counts)
        if counts and all(count.claimed_found is not None for count in counts) else None
    )
    declared_hit = (
        sum(count.claimed_hit for count in counts)
        if counts and all(count.claimed_hit is not None for count in counts) else None
    )
    percent = None
    if all_complete and found:
        status = "declared_consistent"
        percent = str((Decimal(hit) * 100 / Decimal(found)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    elif all_complete:
        status = "not_instrumented"
    elif reporting:
        status = "partial"
    else:
        status = "unknown"
    return {
        "status": status,
        "recorded_found": found if reporting else None,
        "recorded_known_hit": hit if reporting else None,
        "recorded_unknown_hit": unknown_hit if reporting else None,
        "declared_found": declared_found,
        "declared_hit": declared_hit,
        "source_records_total": len(counts),
        "source_records_reporting": reporting,
        "source_records_complete": complete,
        "coverage_percent": percent,
    }


def envelope(status: str, reason: str, source_records: int = 0, metrics=None) -> dict:
    return {
        "schema_version": 1,
        "status": status,
        "reason_code": reason,
        "verification": "unverified_import",
        "gate": "indeterminate",
        "source_records": source_records,
        "metrics": metrics if metrics is not None else {name: metric_summary([]) for name in METRICS},
    }


def evaluate(data: bytes) -> dict:
    sources = parse(data)
    if not sources:
        raise Blocked("no_coverage_records")
    accounting = [source_counts(source) for source in sources]
    metrics = {name: metric_summary([source[name] for source in accounting]) for name in METRICS}
    status = "evaluated" if any(metric["status"] != "unknown" for metric in metrics.values()) else "unknown"
    return envelope(status, "offline_record_accounting", len(sources), metrics)


def windows_local_path(value: str) -> None:
    path = PureWindowsPath(value)
    if path.drive and re.fullmatch(r"[A-Za-z]:", path.drive) is None:
        raise InputError("unsupported_windows_path")
    if value.startswith(("\\\\", "//")):
        raise InputError("unsupported_windows_path")
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    reserved |= {prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"}
    for component in path.parts:
        if component == path.anchor:
            continue
        base = component.split(".", 1)[0].rstrip(" .").upper()
        if ":" in component or base in reserved:
            raise InputError("unsupported_windows_path")


def read_local(path: Path) -> bytes:
    if os.name == "nt":
        windows_local_path(str(path))
    try:
        initial = path.lstat()
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if not stat.S_ISREG(initial.st_mode) or getattr(initial, "st_file_attributes", 0) & reparse:
            raise InputError("input_not_regular")
        if initial.st_size > MAX_BYTES:
            raise InputError("input_byte_limit")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or getattr(opened, "st_file_attributes", 0) & reparse:
                raise InputError("input_not_regular")
            if not (initial.st_dev == opened.st_dev and initial.st_ino == opened.st_ino):
                raise InputError("input_identity_changed")
            if opened.st_size > MAX_BYTES:
                raise InputError("input_byte_limit")
            return stream.read(MAX_BYTES + 1)
    except OSError:
        raise Blocked("input_unavailable") from None


class QuietParser(argparse.ArgumentParser):
    def error(self, _message):
        print(json.dumps(envelope("invalid", "invalid_arguments"), sort_keys=True))
        raise SystemExit(2)


def main() -> int:
    parser = QuietParser(description=__doc__)
    parser.add_argument("path", type=Path, help="local LCOV tracefile; no source files are opened")
    args = parser.parse_args()
    try:
        report = evaluate(read_local(args.path))
        code = 0
    except InputError as error:
        report, code = envelope("invalid", str(error)), 2
    except Blocked as error:
        report, code = envelope("blocked", str(error)), 3
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
