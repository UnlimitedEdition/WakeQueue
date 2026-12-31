#!/usr/bin/env python3
"""Create an entirely synthetic declared-index compatibility manifest."""
from __future__ import annotations

import json


def key(identity, *, kind="column", opclass="ops_default", collation=None,
        order="asc", nulls="last"):
    return {
        "kind": kind, "identity": identity, "opclass_id": opclass,
        "collation_id": collation, "order": order, "nulls": nulls,
    }


def required(name, keys=None, columns=(), **overrides):
    return {
        "id": f"requirement_{name}", "relation_id": f"relation_{name}",
        "keys": [key("first")] if keys is None else keys,
        "required_columns": list(columns), "predicate_id": None,
        "options_id": "options_standard", **overrides,
    }


def index(name, keys=None, includes=(), **overrides):
    return {
        "id": f"index_{name}", "relation_id": f"relation_{name}",
        "method": "btree", "topology": "ordinary",
        "keys": [key("first")] if keys is None else keys,
        "includes": list(includes), "predicate_id": None,
        "options_id": "options_standard", "definition_complete": True,
        "valid": True, "ready": True, "live": True, **overrides,
    }


def snapshot(indexes, **overrides):
    return {
        "scope_id": "synthetic_scope", "server_major": 17,
        "normalization": "opaque-catalog-v1", "coverage": "complete",
        "indexes": indexes, **overrides,
    }


def build():
    requirements = [
        required("a", columns=("payload",)),
        required("b", keys=[key("first"), key("second")]),
        required("c"), required("d"), required("e"),
        required("f", predicate_id="some_predicate"),
        required("g"),
        required("h", keys=[key("first", kind="expression")], columns=("first",)),
        required("i"),
        required("j", keys=[key("first", collation="collation_one")]),
        required("k", options_id="options_special"),
    ]
    before = [
        index("a", includes=("payload",)),
        index("b", keys=[key("first"), key("second")]),
        index("e"), index("f", predicate_id="other_predicate"),
        index("g", valid=False),
        index("h", keys=[key("first", kind="expression")]),
        index("i"),
        index("j", keys=[key("first", collation="collation_one")]),
        index("k", options_id="options_special"),
    ]
    after = [
        index("a", keys=[key("first"), key("payload")], id="index_a_replacement"),
        index("b", keys=[key("second"), key("first")]),
        index("c"), index("e", keys=[], definition_complete=False, options_id=None),
        index("f", predicate_id="some_predicate"), index("g"),
        index("h", keys=[key("first", kind="expression")], includes=("first",)),
        index("i", topology="partitioned"),
        index("j", keys=[key("first", collation="collation_two")]),
        index("k", options_id="options_standard"),
    ]
    return {
        "schema_version": 1, "source": "synthetic", "policy": "literal_btree_prefix_v1",
        "requirements": requirements, "before": snapshot(before), "after": snapshot(after),
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True))
