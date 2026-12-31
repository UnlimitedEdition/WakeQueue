#!/usr/bin/env python3
"""Produce invented normalized export-row declarations, not exported data."""
from __future__ import annotations

import hashlib
import json


def identities():
    return {
        "run_id": "synthetic_run", "scope_id": "synthetic_scope",
        "dataset_id": "synthetic_dataset", "profile_id": "synthetic_profile",
    }


def record(name, values, coverage="complete"):
    return {
        "id": name, "field_coverage": coverage,
        "fields": [{"id": key, "value": value} for key, value in values.items()],
    }


def inventory(records, coverage="complete", total_count=None):
    return {"coverage": coverage, "total_count": total_count, "records": records}


def digest(plan):
    serialized = json.dumps(plan, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(serialized.encode("ascii")).hexdigest()


def declaration(expected, observed, *, policy=None):
    plan = {
        **identities(),
        "field_policy": [
            {"id": "item", "required": True}, {"id": "note", "required": False},
        ] if policy is None else policy,
        "expected": expected,
    }
    return {
        "schema_version": 1, "source": "synthetic", "plan": plan,
        "observation": {"capture": "recorded", "identity": identities(),
                        "plan_sha256": digest(plan), "inventory": observed},
    }


def build():
    expected = inventory([
        record("a", {"item": "value_a", "note": None}),
        record("b", {"item": 1}),
        record("c", {"item": "value_c"}),
        record("d", {"item": "value_d", "note": "value_note"}),
        record("e", {"item": "value_e"}),
    ], total_count=5)
    observed = inventory([
        record("a", {"item": "value_a", "note": None}),
        record("b", {"item": True, "note": "unexpected_note"}),
        record("c", {"forbidden": "unknown_field"}, coverage="partial"),
        record("d", {}),
        record("f", {"item": "value_f", "forbidden": False}),
        record("g", {"note": "value_g"}),
    ], total_count=6)
    return declaration(expected, observed)


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True))
