#!/usr/bin/env python3
"""Emit invented restore declarations; hashes are from synthetic UTF-8 rows only."""

from __future__ import annotations
import hashlib
import json


MISSING = object()
STAGES = ("source_capture", "backup", "restore", "target_capture")


def fingerprint(rows):
    framed = hashlib.sha256()
    for row in sorted(value.encode("utf-8") for value in rows):
        framed.update(len(row).to_bytes(8, "big"))
        framed.update(row)
    return framed.hexdigest()


def table(name, rows=(), *, count=MISSING, digest=MISSING):
    return {
        "id": f"table_{name}",
        "row_count": len(rows) if count is MISSING else count,
        "row_digest_sha256": fingerprint(rows) if digest is MISSING else digest,
    }


def plan():
    return {
        "run_id": "synthetic_run", "artifact_id": "synthetic_artifact",
        "scope_id": "synthetic_scope", "profile_id": "invented_utf8_row_profile",
        "source_instance_id": "synthetic_source_instance",
        "target_instance_id": "synthetic_target_instance",
        "source_snapshot_id": "synthetic_source_snapshot",
        "target_snapshot_id": "synthetic_target_snapshot",
    }


def snapshot(correlation, phase, tables, *, coverage="complete"):
    return {
        "correlation": dict(correlation), "instance_id": correlation[f"{phase}_instance_id"],
        "snapshot_id": correlation[f"{phase}_snapshot_id"], "coverage": coverage, "tables": tables,
    }


def declaration(before, after):
    context = plan()
    return {
        "schema_version": 1, "source": "synthetic", "digest_scheme": "length_framed_rows_sha256_v1",
        "plan": context, "steps": [
            {"stage": stage, "state": "completed", "correlation": dict(context)}
            for stage in STAGES
        ],
        "before": snapshot(context, "source", before),
        "after": snapshot(context, "target", after),
    }


def build():
    before = [
        table("a", ("one", "two")), table("b", ("one",)), table("c", ("one",)),
        table("d", ("old",)), table("f", ("record",)), table("g"),
        table("h", ("one",)), table("i", ("one",), count=None),
        table("j", count=None, digest=None),
    ]
    after = [
        table("a", ("two", "one")), table("b", ("changed",)), table("c", ("one", "two")),
        table("e", ("new",)), table("f", ("record",), digest=None), table("g"),
        table("h", ("one",), count=2), table("i", ("other",), count=None),
        table("j", count=None, digest=None),
    ]
    return declaration(before, after)


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True))
