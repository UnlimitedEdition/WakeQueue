"""Manually declared fictional replay examples, with no operation or network."""
from copy import deepcopy
import hashlib
import json

PRIMARY = "a" * 64
DIFFERENT = "b" * 64
RESULT = "c" * 64
OTHER_RESULT = "d" * 64
UNRELATED = "e" * 64


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def manifest():
    cases=[]
    def case(scope,key,attempts,expected_effect=1,result=RESULT):
        cases.append({"ordinal":len(cases)+1,"scope_id":scope,"replay_key":key,
                      "primary_payload_sha256":PRIMARY,
                      "expected_primary_effect_count":expected_effect,
                      "expected_success_result_sha256":result,
                      "attempts":[{"ordinal":i,"payload_sha256":payload,
                                   "expected_disposition":disposition}
                                  for i,(payload,disposition) in enumerate(attempts,1)]})
    twice=[(PRIMARY,"success"),(PRIMARY,"success")]
    case("fictional-scope-a","replay-shared",twice)
    case("fictional-scope-a","duplicate-effect",twice)
    case("fictional-scope-a","conflict-effect",[(PRIMARY,"success"),(DIFFERENT,"conflict")])
    case("fictional-scope-a","ambiguous-effect",twice)
    case("fictional-scope-a","timeout-response",twice)
    case("fictional-scope-a","complete-deficit",twice)
    case("fictional-scope-a","partial-deficit",twice)
    case("fictional-scope-a","unstable-result",twice+[(PRIMARY,"success")])
    case("fictional-scope-b","replay-shared",[(PRIMARY,"failure"),(PRIMARY,"failure")],0,None)
    case("fictional-scope-a","unrelated-evidence",twice)
    case("fictional-scope-a","known-and-ambiguous",twice)
    case("fictional-scope-a","one-planned-success",[(PRIMARY,"success"),(PRIMARY,"failure")])
    case("fictional-scope-a","absent-possible-success",[(PRIMARY,"failure"),(PRIMARY,"failure")],0,None)
    plan={"source":"synthetic","cases":cases}
    digest=hashlib.sha256(encode({"schema_version":1,"plan":plan})).hexdigest()
    responses=[];captures=[]
    def response(c,at,disposition=None,result=None,capture="recorded",**changes):
        item=cases[c-1];attempt=item["attempts"][at-1]
        raw={"case":c,"attempt":at,"scope_id":item["scope_id"],"replay_key":item["replay_key"],
             "payload_sha256":attempt["payload_sha256"],"plan_sha256":digest,"capture":capture,
             "disposition":disposition,"success_result_sha256":result}
        raw.update(changes);responses.append(raw)
    def effects(c,coverage,items,**changes):
        item=cases[c-1]
        raw={"case":c,"scope_id":item["scope_id"],"replay_key":item["replay_key"],
             "plan_sha256":digest,"coverage":coverage,
             "effects":[{"effect_id":eid,"origin_attempt":origin,"payload_sha256":payload}
                        for eid,origin,payload in items]}
        raw.update(changes);captures.append(raw)
    for c in (1,2,4,6,7,11):
        response(c,1,"success",RESULT);response(c,2,"success",RESULT)
    response(3,1,"success",RESULT)
    response(3,2,capture="not_run")
    response(5,1,capture="timeout");response(5,2,"success",RESULT)
    response(8,1,"success",RESULT);response(8,2,"success",OTHER_RESULT);response(8,3,"success",None)
    response(9,1,"failure");response(9,2,"failure")
    response(10,1,"success",RESULT,plan_sha256=UNRELATED)
    response(10,2,"success",RESULT,payload_sha256=DIFFERENT)
    response(12,1,"success",RESULT);response(12,2,"failure")
    response(13,2,"failure")
    # Identical repeated declaration represents one claimed effect.
    effects(1,"complete",[("logical-one",1,PRIMARY),("logical-one",1,PRIMARY)])
    effects(2,"partial",[("logical-one",1,PRIMARY),("logical-two",2,PRIMARY)])
    effects(3,"complete",[("logical-one",1,PRIMARY),("conflict-origin",2,DIFFERENT)])
    effects(4,"complete",[("unstable-id",1,PRIMARY),("unstable-id",2,PRIMARY)])
    effects(5,"complete",[("logical-one",1,PRIMARY)])
    effects(6,"complete",[])
    effects(7,"partial",[])
    effects(8,"complete",[("logical-one",1,PRIMARY)])
    effects(9,"complete",[])
    effects(10,"complete",[("unrelated-effect",1,PRIMARY)],scope_id="fictional-other-scope")
    effects(11,"complete",[("logical-one",1,PRIMARY),("logical-two",2,PRIMARY),
                            ("ambiguous",1,PRIMARY),("ambiguous",2,PRIMARY),
                            ("wrong-origin",3,PRIMARY),("wrong-payload",1,DIFFERENT)])
    effects(12,"complete",[("logical-one",1,PRIMARY)])
    effects(13,"complete",[])
    return {"schema_version":1,"plan":plan,"plan_sha256":digest,
            "responses":responses,"effect_captures":captures}


if __name__=="__main__":
    print(json.dumps(manifest(),sort_keys=True,indent=2,ensure_ascii=True))
