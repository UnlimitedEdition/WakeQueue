"""Historical synthetic examples; expected UTC/local values are written by hand."""
from copy import deepcopy
import json

POLICY={"anchor":"strictly_after","ambiguous":"earlier","nonexistent":"skip","invalid_date":"skip"}


def schedule(sid, zone, kind, clock, periods=10, *, day=None, month=None, **policy):
    rule={"kind":kind,"local_time":clock}
    if day is not None: rule["day"]=day
    if month is not None: rule["month"]=month
    return {"schedule_id":sid,"timezone":zone,"rule":rule,"policy":{**POLICY,**policy},"search_periods":periods}


def occurrence(utc,local,offset,fold=0):
    return {"status":"occurrence","utc":utc,"local":local,"offset_seconds":offset,"fold":fold}


def reject(reason):
    return {"status":"rejected","reason":reason}


def case(cid,sid,anchor,expected):
    return {"case_id":cid,"schedule_id":sid,"anchor_utc":anchor,"expected":deepcopy(expected)}


def manifest():
    belgrade="Europe/Belgrade"
    schedules=[
        schedule("noon",belgrade,"daily","12:00:00"),
        schedule("daily-earlier",belgrade,"daily","02:30:00"),
        schedule("daily-later",belgrade,"daily","02:30:00",ambiguous="later"),
        schedule("daily-ambiguity-reject",belgrade,"daily","02:30:00",ambiguous="reject"),
        schedule("daily-gap-reject",belgrade,"daily","02:30:00",nonexistent="reject"),
        schedule("monthly-clamp","UTC","monthly_day","10:00:00",day=31,invalid_date="last_day"),
        schedule("monthly-skip","UTC","monthly_day","10:00:00",day=31,invalid_date="skip"),
        schedule("monthly-reject","UTC","monthly_day","10:00:00",day=31,invalid_date="reject"),
        schedule("leap-skip","UTC","yearly_month_day","12:00:00",periods=10,month=2,day=29),
        schedule("leap-clamp","UTC","yearly_month_day","12:00:00",month=2,day=29,invalid_date="last_day"),
        schedule("leap-reject","UTC","yearly_month_day","12:00:00",month=2,day=29,invalid_date="reject"),
        schedule("leap-limited","UTC","yearly_month_day","12:00:00",periods=4,month=2,day=29),
        schedule("new-york-evening","America/New_York","daily","21:00:00"),
        schedule("belgrade-one",belgrade,"daily","01:00:00"),
        schedule("utc-daily","UTC","daily","00:00:00"),
        schedule("utc-limited","UTC","daily","00:00:00",periods=1),
    ]
    cases=[
        # On 31 Mar 2024 CET switches to CEST; noon-to-noon 23 UTC hours.
        case("spring-day-23-hours","noon","2024-03-30T11:00:00Z",occurrence("2024-03-31T10:00:00Z","2024-03-31T12:00:00",7200)),
        # On 27 Oct 2024 CEST switches to CET; noon-to-noon 25 UTC hours.
        case("autumn-day-25-hours","noon","2024-10-26T10:00:00Z",occurrence("2024-10-27T11:00:00Z","2024-10-27T12:00:00",3600)),
        case("spring-gap-skip","daily-earlier","2024-03-30T12:00:00Z",occurrence("2024-04-01T00:30:00Z","2024-04-01T02:30:00",7200)),
        case("spring-gap-reject","daily-gap-reject","2024-03-30T12:00:00Z",reject("nonexistent_local_time")),
        # Past a gap in the current local day: don't reject the already elapsed wall time.
        case("past-spring-gap","daily-gap-reject","2024-03-31T01:30:00Z",occurrence("2024-04-01T00:30:00Z","2024-04-01T02:30:00",7200)),
        case("autumn-earlier-fold","daily-earlier","2024-10-26T12:00:00Z",occurrence("2024-10-27T00:30:00Z","2024-10-27T02:30:00",7200)),
        case("autumn-later-fold","daily-later","2024-10-26T12:00:00Z",occurrence("2024-10-27T01:30:00Z","2024-10-27T02:30:00",3600,1)),
        case("autumn-reject-fold","daily-ambiguity-reject","2024-10-26T12:00:00Z",reject("ambiguous_local_time")),
        # Anchor UTC 00:45 is between the two 02:30 local occurrences.
        case("earlier-already-past","daily-earlier","2024-10-27T00:45:00Z",occurrence("2024-10-28T01:30:00Z","2024-10-28T02:30:00",3600)),
        case("later-still-upcoming","daily-later","2024-10-27T00:45:00Z",occurrence("2024-10-27T01:30:00Z","2024-10-27T02:30:00",3600,1)),
        case("reject-between-folds","daily-ambiguity-reject","2024-10-27T00:45:00Z",reject("ambiguous_local_time")),
        case("past-both-folds","daily-ambiguity-reject","2024-10-27T02:30:00Z",occurrence("2024-10-28T01:30:00Z","2024-10-28T02:30:00",3600)),
        case("month-end-leap-clamp","monthly-clamp","2024-01-31T10:00:00Z",occurrence("2024-02-29T10:00:00Z","2024-02-29T10:00:00",0)),
        case("month-end-nonleap-clamp","monthly-clamp","2023-01-31T10:00:00Z",occurrence("2023-02-28T10:00:00Z","2023-02-28T10:00:00",0)),
        case("month-end-skip","monthly-skip","2024-01-31T10:00:00Z",occurrence("2024-03-31T10:00:00Z","2024-03-31T10:00:00",0)),
        case("month-end-reject","monthly-reject","2024-01-31T10:00:00Z",reject("invalid_calendar_date")),
        case("yearly-leap-skip","leap-skip","2024-02-29T12:00:00Z",occurrence("2028-02-29T12:00:00Z","2028-02-29T12:00:00",0)),
        case("yearly-leap-clamp","leap-clamp","2024-02-29T12:00:00Z",occurrence("2025-02-28T12:00:00Z","2025-02-28T12:00:00",0)),
        case("yearly-leap-reject","leap-reject","2024-02-29T12:00:00Z",reject("invalid_calendar_date")),
        case("yearly-explicit-limit","leap-limited","2024-02-29T12:00:00Z",{"status":"no_occurrence_within_limit"}),
        # Gregorian century year 2100 is not a leap year; UTC has no DST.
        case("nonleap-century","leap-skip","2096-02-29T12:00:00Z",occurrence("2104-02-29T12:00:00Z","2104-02-29T12:00:00",0)),
        case("new-york-previous-local-day","new-york-evening","2024-01-01T01:30:00Z",occurrence("2024-01-01T02:00:00Z","2023-12-31T21:00:00",-18000)),
        case("belgrade-next-local-day","belgrade-one","2024-01-01T23:30:00Z",occurrence("2024-01-02T00:00:00Z","2024-01-02T01:00:00",3600)),
        case("utc-anchor-excluded","utc-daily","2024-12-31T00:00:00Z",occurrence("2025-01-01T00:00:00Z","2025-01-01T00:00:00",0)),
        case("utc-limited-anchor-excluded","utc-limited","2024-12-31T00:00:00Z",{"status":"no_occurrence_within_limit"}),
    ]
    return {"schema_version":1,"schedules":schedules,"cases":cases}


if __name__ == "__main__":
    print(json.dumps(manifest(),indent=2,sort_keys=True))
