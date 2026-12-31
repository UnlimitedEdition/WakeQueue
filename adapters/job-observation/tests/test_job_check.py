"""Synthetic occurrence controls; no logs, scheduler, database or network accessed."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import fixture_builder as fixture
import job_check as app


def encode(value):return json.dumps(value,sort_keys=True).encode()


class JobObservationTests(unittest.TestCase):
    def setUp(self):self.data=fixture.fixture()

    def result(self):return app.evaluate(encode(self.data))

    def fixture_result(self,name):return app.evaluate((ROOT/'fixtures'/f'{name}.json').read_bytes())

    def test_24_expected_23_observed_complete_capture(self):
        expected=(ROOT/'fixtures/complete-24-23.json').read_bytes()
        self.assertEqual(json.loads(expected),self.data)
        result=app.evaluate(expected)
        self.assertEqual((result['expected_count'],result['observed_record_count']),(24,23))
        self.assertEqual(result['status_counts'],{'missed':1,'observed_succeeded':23})
        self.assertEqual(result['occurrences'][7]['status'],'missed')
        self.assertTrue(result['occurrences'][7]['declared_complete_start_window'])
        self.assertEqual((result['verdict'],result['evaluation']),('issues_detected','complete'))

    def test_gap_missing_occurrence_not_missed(self):
        result=self.fixture_result('gap-24-23')
        self.assertEqual(result['status_counts'],{'not_observed':1,'observed_succeeded':23})
        self.assertFalse(result['occurrences'][7]['declared_complete_start_window'])
        self.assertEqual((result['verdict'],result['evaluation']),('indeterminate','partial'))

    def test_incomplete_declared_interval_not_missed(self):
        self.data['capture']['intervals'][0]['completeness']='incomplete'
        result=self.result()
        self.assertEqual(result['status_counts'],{'not_observed':1,'observed_succeeded':23})
        self.assertTrue(all(not row['declared_complete_start_window'] for row in result['occurrences']))
        self.assertEqual(result['evaluation'],'partial')

    def test_failed_run_is_observed_not_absent_and_duplicates_distinct(self):
        result=self.fixture_result('failed-and-duplicates')
        self.assertEqual(result['status_counts'],{'missed':1,'multiple_observed_runs':1,'observed_failed':1,'observed_succeeded':21})
        self.assertEqual(result['record_anomaly_counts'],{'repeated_identical_run_record':1})
        self.assertEqual(result['occurrences'][1]['status'],'observed_succeeded')
        self.assertEqual(len(result['occurrences'][1]['observed_runs']),1)
        self.assertEqual(len(result['occurrences'][2]['observed_runs']),2)
        self.assertEqual(result['run_status_counts'],{'failed':1,'succeeded':23})

    def test_conflicting_duplicate_run_id_unknown_not_duplicate_execution(self):
        copy=deepcopy(self.data['capture']['records'][0]);copy['status']='failed'
        self.data['capture']['records'].append(copy)
        result=self.result()
        self.assertEqual(result['occurrences'][0]['status'],'unknown')
        self.assertEqual(result['record_anomaly_counts']['conflicting_run_id'],2)
        self.assertEqual(result['occurrences'][0]['observed_runs'],[])
        self.assertEqual(result['evaluation'],'partial')

    def test_capture_unavailable_or_not_run_unknown(self):
        for state in ('unavailable','not_run'):
            self.data['capture']={'state':state,'intervals':[],'records':[]}
            result=self.result()
            self.assertEqual(result['status_counts'],{'unknown':24})
            self.assertEqual((result['evaluation'],result['verdict']),('partial','indeterminate'))
        self.assertEqual(self.fixture_result('capture-unavailable')['status_counts'],{'unknown':24})

    def test_complete_empty_log_proves_only_declared_missed(self):
        self.data['capture']['records']=[]
        self.assertEqual(self.result()['status_counts'],{'missed':24})
        self.data['capture']['intervals']=[]
        self.assertEqual(self.result()['status_counts'],{'not_observed':24})

    def test_late_start_at_exclusive_deadline_not_missed(self):
        result=self.fixture_result('late-start')
        row=result['occurrences'][0]
        self.assertEqual(row['status'],'observed_succeeded')
        self.assertFalse(row['observed_runs'][0]['within_start_window'])
        self.assertIn('observed_start_outside_expected_window',row['reasons'])
        self.assertEqual(result['status_counts']['missed'],1)

    def test_record_outside_plan_window_does_not_establish_observation(self):
        record=self.data['capture']['records'][0];record['started_utc']='2024-01-02T00:00:00Z';record['ended_utc']='2024-01-02T00:01:00Z'
        result=self.result()
        self.assertEqual(result['occurrences'][0]['status'],'unknown')
        self.assertEqual(result['record_anomaly_counts']['record_outside_capture_window'],1)
        self.assertEqual(result['evaluation'],'partial')

    def test_record_in_log_gap_cannot_be_trusted(self):
        self.data=fixture.fixtures()['gap-24-23']
        self.data['capture']['records'].append({'run_id':'synthetic-gap-run','occurrence_id':'synthetic-occurrence-08',
            'scheduled_utc':'2024-01-01T07:00:00Z','started_utc':'2024-01-01T07:00:01Z','ended_utc':'2024-01-01T07:00:02Z','status':'succeeded'})
        self.assertEqual(self.result()['occurrences'][7]['status'],'unknown')

    def test_wrong_scheduled_timestamp_does_not_satisfy_id(self):
        self.data['capture']['records'][0]['scheduled_utc']='2024-01-01T00:01:00Z'
        result=self.result()
        self.assertEqual(result['occurrences'][0]['status'],'unknown')
        self.assertEqual(result['record_anomaly_counts']['scheduled_identity_mismatch'],1)

    def test_unexpected_record_not_in_plan(self):
        record=deepcopy(self.data['capture']['records'][0]);record['run_id']='unexpected-run';record['occurrence_id']='unknown-occurrence'
        self.data['capture']['records'].append(record)
        result=self.result()
        self.assertEqual(result['record_anomaly_counts']['unexpected_occurrence_record'],1)
        self.assertEqual(result['run_status_counts']['succeeded'],23)

    def test_adjacent_complete_intervals_cover_start_window(self):
        self.data['capture']['intervals']=[{'start_utc':'2024-01-01T00:00:00Z','end_utc':'2024-01-01T07:30:00Z','completeness':'complete'},
            {'start_utc':'2024-01-01T07:30:00Z','end_utc':'2024-01-02T00:00:00Z','completeness':'complete'}]
        result=self.result();self.assertEqual(result['occurrences'][7]['status'],'missed')
        self.data['capture']['intervals'][1]['start_utc']='2024-01-01T07:30:01Z'
        self.assertEqual(self.result()['occurrences'][7]['status'],'not_observed')

    def test_running_is_known_start_but_terminal_unknown(self):
        self.data['capture']['records'][0]['status']='running';self.data['capture']['records'][0]['ended_utc']=None
        result=self.result();row=result['occurrences'][0]
        self.assertEqual(row['status'],'observed_running');self.assertIn('terminal_status_pending',row['reasons'])
        self.assertEqual(result['evaluation'],'partial')

    def test_cancelled_distinct_terminal_outcome(self):
        self.data['capture']['records'][0]['status']='cancelled'
        self.assertEqual(self.result()['occurrences'][0]['status'],'observed_cancelled')

    def test_terminal_fields_and_time_order_invalid(self):
        for changes,reason in [({'ended_utc':None},'inconsistent_terminal_state'),({'status':'running'},'inconsistent_terminal_state'),
                               ({'ended_utc':'2023-12-31T23:59:59Z'},'end_before_start'),({'started_utc':'2024-01-01T00:00:00+01:00'},'invalid_utc_timestamp')]:
            data=fixture.fixture();data['capture']['records'][0].update(changes)
            result=app.evaluate(encode(data));self.assertEqual(result['reason_code'],reason);self.assertEqual(result['verdict'],'indeterminate')

    def test_duplicate_expected_ids_and_invalid_plan_window(self):
        self.data['plan']['occurrences'].append(deepcopy(self.data['plan']['occurrences'][0]))
        self.assertEqual(self.result()['reason_code'],'duplicate_expected_id')
        self.data=fixture.fixture();self.data['plan']['occurrences'][0]['start_deadline_exclusive_utc']='2024-01-01T00:00:00Z'
        self.assertEqual(self.result()['reason_code'],'expected_window_out_of_plan')

    def test_invalid_overlapping_bounds_and_capture_state(self):
        self.data['capture']['intervals'].append(deepcopy(self.data['capture']['intervals'][0]))
        self.assertEqual(self.result()['reason_code'],'overlapping_capture_intervals')
        self.data=fixture.fixture();self.data['capture']['state']='unavailable'
        self.assertEqual(self.result()['reason_code'],'capture_state_conflicts_with_evidence')
        self.data=fixture.fixture();self.data['capture']['intervals'][0]['end_utc']='2024-01-03T00:00:00Z'
        self.assertEqual(self.result()['reason_code'],'capture_interval_out_of_plan')

    def test_private_markers_and_timestamps_never_echoed(self):
        first=self.data['plan']['occurrences'][0];rec=self.data['capture']['records'][0]
        first['id']='synthetic-private-occurrence';rec['occurrence_id']=first['id'];rec['run_id']='synthetic-private-run';rec['scheduled_utc']='2024-01-01T00:01:00Z'
        result=json.dumps(self.result())
        for marker in ('synthetic-private','2024-01','00:01:00Z'):
            self.assertNotIn(marker,result)

    def test_malformed_and_boundaries(self):
        for data,reason in [(b'{"schema_version":1,"schema_version":1}','duplicate_json_member'),(b'{"schema_version":1.0}','noninteger_numeric_literal'),
                            (b'{"schema_version":'+b'9'*100000+b'}','integer_literal_limit'),(b' '*(app.MAX_BYTES+1),'input_byte_limit'),
                            (b'['*25+b']'*25,'input_structure_limit')]:
            self.assertEqual(app.evaluate(data)['reason_code'],reason)
        self.data['plan']['occurrences']=[];self.assertEqual(self.result()['reason_code'],'expected_count_limit')

    def test_cli_usage_diagnostics_and_exit0_evaluation_only(self):
        args=[sys.executable,'-B',str(ROOT/'job_check.py')]
        result=subprocess.run(args+['PRIVATE-ARG'],capture_output=True,timeout=5);self.assertEqual(result.returncode,2);self.assertNotIn(b'PRIVATE-ARG',result.stdout+result.stderr)
        result=subprocess.run(args,input=b'{"PRIVATE-UNFINISHED',capture_output=True,timeout=5);self.assertEqual(result.returncode,1);self.assertNotIn(b'PRIVATE-UNFINISHED',result.stdout+result.stderr)
        result=subprocess.run(args,input=(ROOT/'fixtures/complete-24-23.json').read_bytes(),capture_output=True,timeout=5);self.assertEqual(result.returncode,0);self.assertEqual(json.loads(result.stdout)['verdict'],'issues_detected')


if __name__=='__main__':unittest.main()
