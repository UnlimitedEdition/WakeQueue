"""Fictional UTC-hour plan and observations; no evaluator, scheduler or wall clock."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json

BASE=datetime(2024,1,1,tzinfo=timezone.utc)


def utc(value):
    return value.strftime('%Y-%m-%dT%H:%M:%SZ')


def fixture():
    expected=[]
    records=[]
    for hour in range(24):
        scheduled=BASE+timedelta(hours=hour)
        occurrence_id=f"synthetic-occurrence-{hour+1:02d}"
        expected.append({'id':occurrence_id,'scheduled_utc':utc(scheduled),
                         'start_deadline_exclusive_utc':utc(scheduled+timedelta(hours=1))})
        # Omit exactly occurrence ordinal 8 from this declared complete capture.
        if hour==7:continue
        records.append({'run_id':f'synthetic-run-{hour+1:02d}','occurrence_id':occurrence_id,
                        'scheduled_utc':utc(scheduled),'started_utc':utc(scheduled+timedelta(seconds=30)),
                        'ended_utc':utc(scheduled+timedelta(seconds=120)),'status':'succeeded'})
    return {'schema_version':1,'plan':{'window_start_utc':utc(BASE),'window_end_utc':utc(BASE+timedelta(days=1)),
            'occurrences':expected},'capture':{'state':'provided','intervals':[{'start_utc':utc(BASE),
            'end_utc':utc(BASE+timedelta(days=1)),'completeness':'complete'}],'records':records}}


def fixtures():
    gap=fixture()
    gap['capture']['intervals']=[{'start_utc':utc(BASE),'end_utc':utc(BASE+timedelta(hours=7)),'completeness':'complete'},
                                 {'start_utc':utc(BASE+timedelta(hours=8)),'end_utc':utc(BASE+timedelta(days=1)),'completeness':'complete'}]
    repeated=fixture()
    repeated['capture']['records'][0]['status']='failed'
    repeated['capture']['records'].append(deepcopy(repeated['capture']['records'][1]))
    distinct=deepcopy(repeated['capture']['records'][2]);distinct['run_id']='synthetic-run-03-b';repeated['capture']['records'].append(distinct)
    unavailable=fixture();unavailable['capture']={'state':'unavailable','intervals':[],'records':[]}
    late=fixture();late['capture']['records'][0]['started_utc']='2024-01-01T01:00:00Z';late['capture']['records'][0]['ended_utc']='2024-01-01T01:00:01Z'
    return {'complete-24-23':fixture(),'gap-24-23':gap,'failed-and-duplicates':repeated,'capture-unavailable':unavailable,'late-start':late}


if __name__=='__main__':
    print(json.dumps(fixture(),indent=2,sort_keys=True))
