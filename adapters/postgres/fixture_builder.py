#!/usr/bin/env python3
"""Build original deterministic, synthetic projections; emits JSON to stdout only."""
from __future__ import annotations

import copy
import json


def key(identity: str = "company", **changes) -> dict:
    return {
        "kind": "column", "identity": identity, "opclass_id": "int8_ops",
        "collation_id": None, "order": "asc", "nulls": "last",
    } | changes


def index(identity: str, **changes) -> dict:
    return {
        "id": identity, "relation_id": "assets", "method": "btree",
        "keys": [key(), key("asset")], "includes": [], "predicate_id": None,
        "options_id": "default_opts", "unique": False, "nulls_not_distinct": False,
        "constraint": "none", "valid": True, "ready": True, "live": True,
        "definition_complete": True,
        "stats": {"scans": 0, "window_seconds": 604800, "aligned": True},
    } | changes


def plan_node(kind: str, estimate: int, actual=None, loops=None, children=None):
    return {"Node Type": kind, "Plan Rows": estimate, "Actual Rows": actual,
            "Actual Loops": loops, "Plans": children or []}


def trace(identity: str, mode: str) -> dict:
    result = {
        "id": identity, "route_id": "assets_list", "context_id": "synthetic_profile_v1",
        "small_rows": 10, "large_rows": 60,
        "policy": {"min_replicates": 2, "min_row_delta": 50,
                   "min_large_calls": 20, "min_growth_per_row": 0.8},
        "requests": [],
    }
    for rows in (10, 60):
        for run in (1, 2):
            request_id = f"{identity}_r{rows}_{run}"
            ids = ["list_base", "detail_lookup"]
            if mode == "repeated":
                ids = ["list_base"] + ["detail_lookup"] * rows
            queries = [{"invocation_id": f"{request_id}_q{i}", "request_id": request_id,
                        "query_id": qid} for i, qid in enumerate(ids)]
            result["requests"].append({
                "id": request_id, "route_id": result["route_id"],
                "context_id": result["context_id"], "rows_returned": rows,
                "complete": True, "success": True, "queries": queries,
            })
    return result


def build() -> dict:
    # Names below denote invented opaque identities only.
    correlated_bad = trace("bad_correlation", "constant")
    correlated_bad["requests"][0]["queries"][0]["request_id"] = "unrelated_request"
    return {
        "schema_version": 1, "source": "synthetic",
        "catalog": {
            "server_major": 16, "normalization": "opaque-catalog-v1",
            "min_window_seconds": 604800,
            "indexes": [
                index("dup_a"), index("dup_b"),
                index("reverse_order", keys=[key("asset"), key()]),
                index("different_sort", keys=[key(order="desc", nulls="first"), key("asset")]),
                index("partial", predicate_id="active_predicate"),
                index("expression", keys=[key("normalized_expression", kind="expression"), key("asset")]),
                index("included", includes=["extra_field"]),
                index("other_opclass", keys=[key(opclass_id="example_operator_class"), key("asset")]),
                index("other_collation", keys=[key(collation_id="example_collation"), key("asset")]),
                index("different_options", options_id="different_opts"),
                index("unique_plain", unique=True),
                index("unique_nulls", unique=True, nulls_not_distinct=True),
                index("constraint_owned", relation_id="protected", unique=True, constraint="unique"),
                index("constraint_peer", relation_id="protected", unique=True),
                index("invalid_index", relation_id="invalid_relation", valid=False),
                index("invalid_peer", relation_id="invalid_relation"),
                index("short_observation", relation_id="new_table", stats={"scans": 0, "window_seconds": 10, "aligned": True}),
                index("uncertain_stats", relation_id="unknown_window", stats={"scans": 0, "window_seconds": None, "aligned": False}),
                index("active_reads", relation_id="active_table", stats={"scans": 25, "window_seconds": 604800, "aligned": True}),
            ],
        },
        "plans": [
            {"id": "estimate_only", "mode": "estimated", "divergence_ratio": 10,
             "min_row_difference": 100,
             "root": plan_node("Seq Scan", 10000)},
            {"id": "measured_example", "mode": "observed", "divergence_ratio": 10,
             "min_row_difference": 100,
             "root": plan_node("Nested Loop", 1, 1000, 1, [
                 plan_node("Index Scan", 25, 25, 100),
                 plan_node("Seq Scan", 300, 0, 0),
                 plan_node("Seq Scan", 150, 151, 1),
             ])},
        ],
        "traces": [trace("repeated", "repeated"), trace("constant", "constant"), correlated_bad],
    }


def invalid() -> dict:
    result = copy.deepcopy(build())
    result["catalog"]["indexes"][0]["raw_sql"] = "unsupported_field"
    return result


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False))
