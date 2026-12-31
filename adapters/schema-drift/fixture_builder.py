#!/usr/bin/env python3
"""Build hand-authored invented schema manifests; no observation collector."""
import hashlib
import json


def digest(label):
    return hashlib.sha256(("synthetic-fixture:" + label).encode()).hexdigest()


def column(identity, kind="type_text", nullable=False, default="none", label=None):
    return {"id":identity,"type_id":kind,"nullable":nullable,"default_kind":default,
            "default_sha256":digest(label) if default=="fingerprint" else None}


def constraint(identity, kind, columns, label=None):
    return {"id":identity,"kind":kind,"column_ids":columns,"definition_sha256":digest(label) if label is not None else None}


def table(identity, columns, constraints, column_coverage="complete", constraint_coverage="complete"):
    return {"id":identity,"column_coverage":column_coverage,"constraint_coverage":constraint_coverage,
            "columns":columns,"constraints":constraints}


def build():
    base_id=column("id","type_bigint")
    docs=table("asset",[
        base_id,column("label"),column("hours","type_integer",False,"fingerprint","documented-default"),
        column("obsolete"),column("maybe"),column("unknown_default",default="unknown"),
    ],[
        constraint("pk","primary_key",["id"],"pk-id"),
        constraint("old_check","check",["hours"],"old-check"),
        constraint("ref","foreign_key",["id"],"old-fk"),
        constraint("mystery","unknown",None),
    ])
    actual=table("asset",[
        base_id,column("label","type_varchar",True),column("hours","type_integer",False,"fingerprint","observed-default"),
        column("added"),column("maybe",None,None,"unknown"),column("unknown_default",default="none"),
    ],[
        constraint("pk","primary_key",["id"],"pk-id"),
        constraint("new_check","check",["hours"],"new-check"),
        constraint("ref","foreign_key",["id"],"new-fk"),
        constraint("mystery","check",None),
    ])
    documented_partial=table("partial",[column("id"),column("not_observed")],[constraint("not_observed_check","check",["id"],"partial-check")])
    observed_partial=table("partial",[column("id")],[],column_coverage="partial",constraint_coverage="unknown")
    return {
        "schema_version":1,"source":"synthetic",
        "documented":{"scope_id":"demo-scope","table_coverage":"complete",
                      "tables":[docs,documented_partial,table("removed_table",[column("id")],[])]},
        "observed":{"scope_id":"demo-scope","table_coverage":"complete",
                    "tables":[actual,observed_partial,table("added_table",[column("id")],[])]},
    }


if __name__=="__main__":
    print(json.dumps(build(),indent=2,sort_keys=True,ensure_ascii=True))
