#!/usr/bin/env python3
"""Validate the ownership and wave gates of the development register."""
import csv
from collections import Counter
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "docs" / "development-catalog.csv"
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


def main():
    with CATALOG.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    validate(rows)
    print(f"Development register: {len(rows)} unique IDs; ownership and wave gates valid.")
    print("Implementation status:", dict(sorted(Counter(row["status"] for row in rows).items())))


if __name__ == "__main__":
    main()
