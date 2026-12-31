#!/usr/bin/env python3
"""Emit invented documentation-reference declarations only."""
from __future__ import annotations

import json


def slot(expectation="optional", refs=(), coverage="complete"):
    return {"expectation": expectation, "coverage": coverage, "references": list(refs)}


def field(name, category="declared_non_personal", **overrides):
    return {
        "id": name, "category": category,
        "slots": {
            "purpose": slot("required", ("purpose_a",)),
            "retention": slot(), "export": slot(), "erasure": slot(),
            **overrides,
        },
    }


def collection(entries, coverage="complete"):
    return {"scope_id": "synthetic_scope", "coverage": coverage, "entries": entries}


def declaration(fields, *, purposes=None, controls=None, purpose_coverage="complete",
                control_coverage="complete", inventory_coverage="complete"):
    return {
        "schema_version": 1, "source": "synthetic", "scope_id": "synthetic_scope",
        "inventory": collection(fields, inventory_coverage),
        "purposes": collection(["purpose_a"] if purposes is None else purposes, purpose_coverage),
        "controls": collection([
            {"id": "retention_a", "kind": "retention"},
            {"id": "export_a", "kind": "export"},
            {"id": "erasure_a", "kind": "erasure"},
        ] if controls is None else controls, control_coverage),
    }


def build():
    return declaration([
        field("a", "declared_personal", retention=slot("required", ("retention_a",)),
              export=slot("required", ("export_a",)), erasure=slot("required", ("erasure_a",))),
        field("b", "declared_personal", purpose=slot("required"),
              retention=slot("required", ("export_a",)), erasure=slot("not_applicable")),
        field("c", "declared_personal", purpose=slot("required", ("purpose_a", "unlisted_purpose")),
              retention=slot("required", ("unlisted_retention",)),
              export=slot("required", ("export_a", "unlisted_export"), coverage="partial"),
              erasure=slot("unknown", ("erasure_a",))),
        field("d", retention=slot("not_applicable"), export=slot("not_applicable"),
              erasure=slot("not_applicable")),
        field("e", "unknown"),
        field("f", purpose=slot()),
        field("g", purpose=slot("required", ("purpose_a",), coverage="partial")),
    ], purpose_coverage="partial")


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True))
