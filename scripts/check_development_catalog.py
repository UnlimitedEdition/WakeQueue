#!/usr/bin/env python3
"""Validate the ownership and wave gates of the development register."""
import csv
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs" / "development-catalog.csv"
EVIDENCE_INDEX = ROOT / "docs" / "development-evidence-index.csv"
EVIDENCE_FIELDS = {"id", "evidence_file", "implemented_slice", "remaining_evidence"}
EVIDENCE_PATH = re.compile(r"docs/development-evidence-(?:w1|w2-prep|alpha[1-9][0-9]*)\.md\Z")
OWNERSHIP = {"A": 27, "B": 20, "C": 22, "D": 20, "E": 16, "F": 8}
STATES = {"planned", "partial", "implemented", "verified", "blocked"}


def parse_ids(value):
    return [int(part) for part in value.split(";") if part]


def validate(rows):
    ids = [int(row["id"]) for row in rows]
    if ids != list(range(1, 114)):
        raise ValueError("catalog must contain each ID from 1 to 113, in order")
    if Counter(row["owner"] for row in rows) != OWNERSHIP:
        raise ValueError("unexpected ownership distribution")
    by_id = dict(zip(ids, rows))
    for row in rows:
        item = int(row["id"])
        wave = row["wave"]
        if wave not in {f"W{i}" for i in range(6)} or row["status"] not in STATES:
            raise ValueError(f"invalid wave or status for item {item}")
        if not row["title"].strip():
            raise ValueError(f"empty title for item {item}")
        for key in ("wave_gate_ids", "collaboration_ids"):
            links = parse_ids(row[key])
            if len(links) != len(set(links)) or item in links or not set(links) <= set(ids):
                raise ValueError(f"invalid {key} for item {item}")
            if key == "wave_gate_ids" and any(by_id[link]["wave"] >= wave for link in links):
                raise ValueError(f"non-earlier prerequisite for item {item}")


def validate_evidence(rows, index_rows, root):
    """Require one review pointer per progressed item, not proof of acceptance."""
    expected_ids = [int(row["id"]) for row in rows if row["status"] != "planned"]
    actual_ids = []
    for item in index_rows:
        if (set(item) != EVIDENCE_FIELDS
                or any(not isinstance(v, str) or not v.strip() for v in item.values())):
            raise ValueError("invalid evidence index row")
        if not re.fullmatch(r"[1-9][0-9]{0,2}", item["id"]):
            raise ValueError("invalid evidence index ID")
        actual_ids.append(int(item["id"]))
        path = item["evidence_file"]
        candidate = root / path
        if (not EVIDENCE_PATH.fullmatch(path)
                or (root / "docs").is_symlink() or candidate.is_symlink()
                or not candidate.is_file()
                or not candidate.resolve().is_relative_to(root.resolve())):
            raise ValueError("missing or invalid review pointer")
    if actual_ids != expected_ids:
        raise ValueError("evidence index must cover progressed IDs exactly and in order")


def main():
    with CATALOG.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    validate(rows)
    with EVIDENCE_INDEX.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if set(reader.fieldnames or ()) != EVIDENCE_FIELDS or len(reader.fieldnames or ()) != len(EVIDENCE_FIELDS):
            raise ValueError("invalid evidence index header")
        validate_evidence(rows, list(reader), ROOT)
    print(f"Development register: {len(rows)} unique IDs; ownership, wave gates and evidence pointers valid.")
    print("Implementation status:", dict(sorted(Counter(row["status"] for row in rows).items())))


if __name__ == "__main__":
    main()
