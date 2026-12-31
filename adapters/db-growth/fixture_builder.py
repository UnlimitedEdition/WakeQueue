#!/usr/bin/env python3
"""Original declared synthetic snapshots; no database connection."""
import json


def relation(identity, table, index, version="definition-v1", coverage="measured"):
    return {"id": identity, "identity_id": version, "coverage": coverage,
            "table_bytes": table, "index_bytes": index}


def snapshot(at, records, maintenance="none", coverage="measured", schema="schema-v1", scope="scope-v1", units="bytes"):
    return {"at_utc": at, "scope_id": scope, "schema_id": schema, "units": units,
            "coverage": coverage, "maintenance": maintenance, "relations": records}


def build():
    item_a=relation("grow",1000,200)
    item_b=relation("zero",100,20)
    item_c=relation("drop",80,20)
    future=[relation("grow",900,210),item_b,relation("new",10,5)]
    return {
        "schema_version":1,"source":"synthetic","as_of_utc":"2026-01-01T10:00:00Z",
        "policy":{"max_gap_seconds":7200,"max_staleness_seconds":3600},
        "snapshots":[
            snapshot("2026-01-01T00:00:00Z",[item_a,item_b,item_c,relation("lost",40,10)],"initial"),
            snapshot("2026-01-01T01:00:00Z",[relation("grow",1120,230),item_b,relation("drop",60,20),relation("new",10,5)]),
            snapshot("2026-01-01T02:00:00Z",future,"maintenance"),
            snapshot("2026-01-01T03:00:00Z",future,"reset"),
            snapshot("2026-01-01T04:00:00Z",[],coverage="unknown"),
            snapshot("2026-01-01T05:00:00Z",future,schema="schema-v2"),
            snapshot("2026-01-01T08:00:00Z",future,schema="schema-v2"),
        ],
    }


if __name__=="__main__":
    print(json.dumps(build(),indent=2,sort_keys=True,ensure_ascii=True))
