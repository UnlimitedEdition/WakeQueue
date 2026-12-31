#!/usr/bin/env python3
"""Deterministic hand-constructed normalized JSON illustration."""
import json


def field(label, kind, required=True, nullable=False, bounds=None, enum=None, reference=None):
    return {
        "name": label, "required": required, "nullable": nullable, "type": kind,
        "integer_min": None if bounds is None else bounds[0],
        "integer_max": None if bounds is None else bounds[1],
        "enum": enum, "reference_set": reference,
    }


def build(batch_mode="partial"):
    return {
        "schema_version": 1, "source": "synthetic",
        "policy": {"batch_mode": batch_mode, "duplicate_ids": "reject_all", "unknown_fields": "reject",
                   "id_field": "reading_id", "id_existing_set": "existing_readings"},
        "fields": [
            field("reading_id", "string"),
            field("quantity", "integer", bounds=(0, 10)),
            field("state", "string", enum=["draft", "confirmed"]),
            field("asset_id", "string", reference="assets"),
            field("note", "string", nullable=True),
            field("enabled", "boolean", required=False),
        ],
        "reference_sets": [
            {"name": "assets", "type": "string", "values": ["demo-a", "demo-b"]},
            {"name": "existing_readings", "type": "string", "values": ["existing-1"]},
        ],
        "records": [
            {"reading_id":"sample-1","quantity":0,"state":"draft","asset_id":"demo-a","note":"", "enabled":False},
            {"reading_id":"sample-2","quantity":10,"state":"confirmed","asset_id":"demo-b","note":None},
            {"reading_id":"sample-3","quantity":True,"state":"draft","asset_id":"demo-a","note":None},
            {"reading_id":"sample-4","quantity":7,"state":"draft","asset_id":"missing-demo","note":None},
            {"reading_id":"duplicate-1","quantity":4,"state":"unknown-state","asset_id":"demo-a","note":None},
            {"reading_id":"duplicate-1","quantity":4,"state":"draft","asset_id":"demo-a","note":None},
            {"reading_id":"existing-1","quantity":4,"state":"draft","asset_id":"demo-a","note":None},
            {"reading_id":"sample-8","quantity":4,"state":"draft","asset_id":"demo-a"},
            {"reading_id":"sample-9","quantity":4,"state":"draft","asset_id":"demo-a","note":None,"extra":True},
            "not-an-object",
            {"reading_id":"sample-11","quantity":11,"state":"draft","asset_id":"demo-a","note":None},
        ],
    }


def contradictory():
    result = build()
    result["fields"][0]["reference_set"] = result["policy"]["id_existing_set"]
    return result


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False))
