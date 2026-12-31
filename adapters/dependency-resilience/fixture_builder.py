"""Hand-declared fictional dependency scenarios; no real fault or request."""
from copy import deepcopy
import hashlib
import json


def encode(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def upstream(event=None,status=None,payload=None,capture="recorded"):
    return {"capture":capture,"event":event,"status":status,"payload_validity":payload}


def fallback(marker=None,capture="recorded"):
    return {"capture":capture,"marker":marker}


def result(outcome=None,status=None,capture="recorded"):
    return {"capture":capture,"outcome":outcome,"status":status}


def manifest():
    cases=[]; captures=[]
    def case(scenario,expected_fallback,expected_outcome,expected_status,
             event,decision,final,*,cid="fictional-dependency",**changes):
        ordinal=len(cases)+1
        cases.append({"ordinal":ordinal,"dependency_id":cid,"scenario":scenario,
                      "expected_fallback":expected_fallback,"expected_outcome":expected_outcome,
                      "expected_status":expected_status})
        if event is not None:
            row={"ordinal":ordinal,"dependency_id":cid,"upstream":deepcopy(event),
                 "fallback":deepcopy(decision),"result":deepcopy(final)}
            row.update(changes);captures.append(row)
    case("unavailable","controlled_error","controlled_error",503,
         upstream("unavailable"),fallback("controlled_error"),result("controlled_error",503))
    case("timeout","cached_result","degraded_success",200,
         upstream("timeout"),fallback("cached_result"),result("degraded_success",200))
    case("rate_limited","defer_work","deferred",202,
         upstream("response",429),fallback("defer_work"),result("deferred",202))
    case("upstream_client_error","controlled_error","controlled_error",400,
         upstream("response",404),fallback("controlled_error"),result("controlled_error",400))
    case("upstream_server_error","alternate_result","degraded_success",200,
         upstream("response",500),fallback("alternate_result"),result("degraded_success",200))
    case("invalid_success_payload","controlled_error","controlled_error",502,
         upstream("response",200,"invalid"),fallback("controlled_error"),result("controlled_error",502))
    case("successful_response","none","normal_success",200,
         upstream("response",200,"valid"),fallback("none"),result("normal_success",200))
    # The declared fault differs: don't misattribute supplied behavior.
    case("unavailable","controlled_error","controlled_error",503,
         upstream("timeout"),fallback("none"),result("normal_success",200))
    case("successful_response","none","normal_success",200,
         upstream("response",204,None),fallback("none"),result("normal_success",204))
    case("timeout","cached_result","degraded_success",200,
         upstream(capture="collection_timeout"),fallback("cached_result"),result("degraded_success",200))
    case("unavailable","controlled_error","controlled_error",503,
         upstream("unavailable"),fallback("none"),result())
    case("timeout","cached_result","degraded_success",200,
         upstream("timeout"),fallback("cached_result"),result("normal_success",200))
    case("rate_limited","defer_work","deferred",202,
         upstream("response",429),fallback("defer_work"),result("deferred",503))
    case("upstream_client_error","controlled_error","controlled_error",None,
         upstream("response",401),fallback("controlled_error"),result("controlled_error",None))
    case("unavailable","controlled_error","controlled_error",503,
         upstream("unavailable"),fallback("none"),result("normal_success",200),
         dependency_id="fictional-other-dependency")
    case("timeout","cached_result","degraded_success",200,None,None,None)
    case("successful_response","none","normal_success",200,
         upstream("response",302),fallback("none"),result("normal_success",200))
    case("successful_response","none","normal_success",200,
         upstream("response",199),fallback("none"),result("normal_success",200))
    case("successful_response","none","normal_success",200,
         upstream("response",None,"valid"),fallback("none"),result("normal_success",200))
    case("successful_response","none","normal_success",200,
         upstream("response",200,"valid"),fallback(capture="blocked"),result("controlled_error",200))
    plan={"source":"synthetic","cases":cases}
    sha=hashlib.sha256(encode({"schema_version":1,"plan":plan})).hexdigest()
    for row in captures:row["plan_sha256"]=sha
    return {"schema_version":1,"plan":plan,"plan_sha256":sha,"observations":captures}


if __name__=="__main__":
    print(json.dumps(manifest(),indent=2,sort_keys=True,ensure_ascii=True))
