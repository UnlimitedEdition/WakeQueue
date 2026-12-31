"""Independent hand-declared fictional expectations; no requests or checker calls."""
from copy import deepcopy
import hashlib
import json


def encode(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def error(field_id,code):
    return {"field_id":field_id,"code":code}


def manifest():
    fields=[
        {"id":"quantity","required":True,"nullable":False,
         "rule":{"type":"integer","minimum":1,"maximum":5}},
        {"id":"enabled","required":True,"nullable":True,"rule":{"type":"boolean"}},
        {"id":"label","required":False,"nullable":False,
         "rule":{"type":"string","min_length":1,"max_length":3,"allowed_values":["A","é","😀"]}},
        {"id":"note","required":False,"nullable":True,
         "rule":{"type":"string","min_length":0,"max_length":3,"allowed_values":None}},
    ]
    cases=[]
    def case(record,status,errors):
        cases.append({"ordinal":len(cases)+1,"input":record,
                      "expected":{"status":status,"errors":deepcopy(errors)}})
    case({"quantity":1,"enabled":True,"label":"é","note":""},201,[])
    case({"enabled":None},422,[error("quantity","missing_required")])
    case({"quantity":None},422,[error("quantity","null_not_allowed"),
                                 error("enabled","missing_required")])
    case({"quantity":True,"enabled":1,"label":""},422,
         [error("quantity","wrong_type"),error("enabled","wrong_type"),error("label","too_short")])
    case({"quantity":0,"enabled":False,"label":"ABCD"},422,
         [error("quantity","below_min"),error("label","too_long")])
    case({"quantity":6,"enabled":False,"label":"B"},422,
         [error("quantity","above_max"),error("label","not_allowed")])
    case({"quantity":5,"enabled":None,"label":"😀","note":None},201,[])
    case({"quantity":2,"enabled":False,"extra":True},422,[error("extra","unknown_field")])
    case({"quantity":2,"enabled":False,"note":"a\u0301"},201,[])
    # Deliberately coherent but wrong independent plan expectations.
    case({"quantity":2,"enabled":False},422,[error("quantity","below_min")])
    case({"quantity":0,"enabled":False},201,[])
    case({"quantity":2,"enabled":True},201,[])  # known response code mismatch
    case({"quantity":0,"enabled":True},422,[error("quantity","below_min")])
    case({"enabled":True},422,[error("quantity","missing_required")])
    case({"quantity":2,"enabled":True},201,[])  # absent observation
    case({"quantity":3,"enabled":True},201,[])  # blocked
    case({"quantity":4,"enabled":True},201,[])  # not run
    case({"quantity":2,"enabled":False},201,[])  # unrelated declaration
    case({"quantity":0,"enabled":True},422,[error("quantity","below_min")])
    plan={"source":"synthetic","unknown_fields":"reject","accepted_status":201,
          "rejected_status":422,"fields":fields,"cases":cases}
    sha=hashlib.sha256(encode({"schema_version":1,"plan":plan})).hexdigest()
    observations=[]
    def recorded(ordinal,status,coverage,items,digest=sha):
        observations.append({"ordinal":ordinal,"plan_sha256":digest,"capture":"recorded",
                             "status":status,"errors":{"coverage":coverage,"items":deepcopy(items)}})
    for c in cases[:11]:
        expected=c["expected"]
        recorded(c["ordinal"],expected["status"],"complete",list(reversed(expected["errors"])))
    recorded(12,500,"partial",[])
    recorded(13,422,"partial",[error("quantity","below_min"),error("quantity","wrong_type")])
    recorded(14,422,"complete",[])
    observations.extend({"ordinal":ordinal,"plan_sha256":sha,"capture":capture,
                         "status":None,"errors":None}
                        for ordinal,capture in ((16,"blocked"),(17,"not_run")))
    recorded(18,500,"complete",[error("unrelated","wrong_type")],"a"*64)
    recorded(19,None,"complete",[error("quantity","below_min")])
    return {"schema_version":1,"plan":plan,"plan_sha256":sha,"observations":observations}


if __name__ == "__main__":
    print(json.dumps(manifest(),sort_keys=True,indent=2,ensure_ascii=True))
