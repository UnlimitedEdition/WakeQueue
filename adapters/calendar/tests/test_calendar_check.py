"""Historical synthetic calendar examples and bounded private reports."""
from copy import deepcopy
from datetime import timezone
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import calendar_check as app
import fixture_builder as fixtures


def encode(value):
    return json.dumps(value,sort_keys=True).encode()


def zone_available(name):
    """Probe only the supplied local timezone database."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, OSError, ValueError):
        return False
    return True


def utc_reference_zone(name):
    """Test-only UTC arithmetic reference, never a runtime fallback."""
    return timezone.utc if name == 'UTC' else ZoneInfo(name)


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.data=fixtures.manifest()
        self.schedules={s['schedule_id']:s for s in self.data['schedules']}
        self.cases={c['case_id']:c for c in self.data['cases']}
        self.base={'schema_version':1,'schedules':[deepcopy(self.data['schedules'][0])],
                   'cases':[deepcopy(self.data['cases'][0])]}
        self.utc_base={'schema_version':1,'schedules':[deepcopy(self.schedules['utc-daily'])],
                       'cases':[deepcopy(self.cases['utc-anchor-excluded'])]}
        self.available_zones={name:zone_available(name) for name in
                              ('UTC','Europe/Belgrade','America/New_York')}
        # On installations without even the UTC ZoneInfo file we can still
        # exercise Gregorian/UTC arithmetic against the built-in UTC tzinfo.
        # The full real-zone fixture is separately skipped and the missing
        # runtime data path is checked unmocked below.
        if not self.available_zones['UTC']:
            reference=patch('calendar_check.ZoneInfo',side_effect=utc_reference_zone)
            reference.start()
            self.addCleanup(reference.stop)

    def require_zone_data(self, *names):
        if any(not self.available_zones[name] for name in names):
            self.skipTest('required local ZoneInfo test data unavailable')

    def wrong_expected_manifest(self):
        if self.available_zones['Europe/Belgrade']:
            return json.loads((ROOT/'fixtures/wrong-expected.json').read_bytes())
        # The discrepancy and report tests do not require named-zone rules.
        # Use a coherent but wrong independent UTC expectation when absent.
        value=deepcopy(self.utc_base)
        value['cases'][0]['expected']=fixtures.occurrence(
            '2025-01-01T00:01:00Z','2025-01-01T00:01:00',0)
        return value

    def case_result(self, name):
        case=self.cases[name]
        return app.next_occurrence(self.schedules[case['schedule_id']],app.date_stamp(case['anchor_utc'],True))

    def test_independent_known_fixture(self):
        data=(ROOT/'fixtures/known-cases.json').read_bytes()
        self.assertEqual(json.loads(data),self.data)
        self.require_zone_data('UTC','Europe/Belgrade','America/New_York')
        result=app.evaluate(data)
        self.assertEqual(result['verdict'],'pass')
        self.assertEqual(result['case_counts'],{'pass':25,'fail':0,'indeterminate':0,'blocked':0})

    def test_individual_expected_values(self):
        for case in self.data['cases']:
            with self.subTest(case=case['case_id']):
                zone=self.schedules[case['schedule_id']]['timezone']
                if zone != 'UTC':
                    self.require_zone_data(zone)
                self.assertEqual(self.case_result(case['case_id']),case['expected'])

    def test_wall_clock_days_23_and_25_utc_hours(self):
        self.require_zone_data('Europe/Belgrade')
        for name,hours in [('spring-day-23-hours',23),('autumn-day-25-hours',25)]:
            anchor=app.date_stamp(self.cases[name]['anchor_utc'],True)
            result=app.date_stamp(self.case_result(name)['utc'],True)
            self.assertEqual((result-anchor).days*24+(result-anchor).seconds//3600,hours)

    def test_ambiguous_instants_and_fold(self):
        self.require_zone_data('Europe/Belgrade')
        a=self.case_result('autumn-earlier-fold');b=self.case_result('autumn-later-fold')
        self.assertEqual(a['local'],b['local'])
        self.assertEqual((a['fold'],b['fold']),(0,1))
        self.assertEqual((app.date_stamp(b['utc'],True)-app.date_stamp(a['utc'],True)).seconds,3600)
        self.assertEqual(self.case_result('autumn-reject-fold')['reason'],'ambiguous_local_time')

    def test_gap_does_not_shift_implicitly(self):
        self.require_zone_data('Europe/Belgrade')
        self.assertEqual(self.case_result('spring-gap-skip')['local'],'2024-04-01T02:30:00')
        self.assertEqual(self.case_result('spring-gap-reject')['reason'],'nonexistent_local_time')
        self.assertEqual(self.case_result('past-spring-gap')['local'],'2024-04-01T02:30:00')

    def test_anchor_between_folds_respects_nominal_choice(self):
        self.require_zone_data('Europe/Belgrade')
        self.assertEqual(self.case_result('earlier-already-past')['local'],'2024-10-28T02:30:00')
        self.assertEqual(self.case_result('later-still-upcoming')['fold'],1)
        self.assertEqual(self.case_result('reject-between-folds')['reason'],'ambiguous_local_time')
        self.assertEqual(self.case_result('past-both-folds')['local'],'2024-10-28T02:30:00')

    def test_invalid_date_policy_does_not_reject_elapsed_annual_month(self):
        schedule=self.schedules['leap-reject']
        actual=app.next_occurrence(schedule,app.date_stamp('2023-12-01T00:00:00Z',True))
        self.assertEqual(actual,fixtures.occurrence('2024-02-29T12:00:00Z','2024-02-29T12:00:00',0))

    def test_leap_day_month_end_and_search_limit(self):
        self.assertEqual(self.case_result('month-end-leap-clamp')['local'],'2024-02-29T10:00:00')
        self.assertEqual(self.case_result('month-end-nonleap-clamp')['local'],'2023-02-28T10:00:00')
        self.assertEqual(self.case_result('month-end-skip')['local'],'2024-03-31T10:00:00')
        self.assertEqual(self.case_result('month-end-reject')['reason'],'invalid_calendar_date')
        self.assertEqual(self.case_result('yearly-leap-skip')['local'],'2028-02-29T12:00:00')
        self.assertEqual(self.case_result('yearly-explicit-limit')['status'],'no_occurrence_within_limit')
        self.assertEqual(self.case_result('nonleap-century')['local'],'2104-02-29T12:00:00')

    def test_missing_local_zone_is_blocked_not_failure(self):
        report=app.evaluate((ROOT/'fixtures/unavailable-zone.json').read_bytes())
        self.assertEqual(report['verdict'],'indeterminate')
        self.assertEqual(report['case_counts']['blocked'],1)
        self.assertEqual(report['findings'][0]['codes'],['timezone_data_unavailable'])
        with patch('calendar_check.ZoneInfo',side_effect=ZoneInfoNotFoundError('synthetic-private-marker')):
            for base in (self.base,self.utc_base):
                blocked=app.evaluate(encode(base))
                self.assertEqual(blocked['case_counts']['blocked'],1)
                self.assertEqual(blocked['findings'][0]['codes'],['timezone_data_unavailable'])
                self.assertNotIn('synthetic-private-marker',json.dumps(blocked))
        # Explicitly check real unavailable local UTC if the installation
        # lacks it, without the test-only reference used for arithmetic.
        if not self.available_zones['UTC']:
            with patch('calendar_check.ZoneInfo',ZoneInfo):
                actual=app.evaluate(encode(self.utc_base))
            self.assertEqual(actual['verdict'],'indeterminate')
            self.assertEqual(actual['case_counts']['blocked'],1)
            self.assertEqual(actual['findings'][0]['codes'],['timezone_data_unavailable'])

    def test_duplicate_schedule_ids_rejected_even_identical(self):
        value=deepcopy(self.base);value['schedules'].append(deepcopy(value['schedules'][0]))
        result=app.evaluate(encode(value))
        self.assertEqual(result['reason_code'],'duplicate_schedule_id')
        self.assertEqual(result['verdict'],'indeterminate')
        value['schedules'][1]['rule']['local_time']='01:00:00'
        self.assertEqual(app.evaluate(encode(value))['reason_code'],'duplicate_schedule_id')

    def test_duplicate_case_ids_rejected(self):
        value=deepcopy(self.base);value['cases'].append(deepcopy(value['cases'][0]))
        self.assertEqual(app.evaluate(encode(value))['reason_code'],'duplicate_case_id')

    def test_missing_or_unsupported_policy(self):
        result=app.evaluate((ROOT/'fixtures/unsupported-policy.json').read_bytes())
        self.assertEqual(result['verdict'],'indeterminate')
        self.assertEqual(result['reason_code'],'invalid_policy_fields')
        value=deepcopy(self.base);value['schedules'][0]['policy']['nonexistent']='shift'
        self.assertEqual(app.evaluate(encode(value))['reason_code'],'unsupported_nonexistent_policy')

    def test_timezone_pathlike_names_rejected(self):
        for name in ('/etc/localtime','../../private','Europe/../Belgrade','posix/Europe/Belgrade','right/UTC','Europe//Belgrade'):
            value=deepcopy(self.base);value['schedules'][0]['timezone']=name
            report=app.evaluate(encode(value))
            self.assertEqual(report['reason_code'],'invalid_timezone_name')
            self.assertNotIn(name,json.dumps(report))

    def test_explicit_utc_and_calendar_bounds(self):
        for stamp in ('2024-01-01T00:00:00+01:00','2024-02-30T00:00:00Z','2024-04-01T00:00:60Z','2024-01-01T00:00Z'):
            value=deepcopy(self.base);value['cases'][0]['anchor_utc']=stamp
            self.assertEqual(app.evaluate(encode(value))['findings'][0]['codes'],['invalid_timestamp'])
        value=deepcopy(self.base);value['cases'][0]['anchor_utc']='1899-12-31T23:00:00Z'
        self.assertEqual(app.evaluate(encode(value))['findings'][0]['codes'],['timestamp_year_out_of_domain'])

    def test_expectation_must_match_local_offset_and_future_anchor(self):
        value=deepcopy(self.base);value['cases'][0]['expected']['offset_seconds']=3600
        self.assertEqual(app.evaluate(encode(value))['findings'][0]['codes'],['inconsistent_expected_local_utc'])
        value=deepcopy(self.base);value['cases'][0]['expected']=fixtures.occurrence('2024-03-30T11:00:00Z','2024-03-30T12:00:00',3600)
        self.assertEqual(app.evaluate(encode(value))['findings'][0]['codes'],['expected_occurrence_not_after_anchor'])

    def test_wrong_coherent_expected_time_detected(self):
        report=app.evaluate(encode(self.wrong_expected_manifest()))
        self.assertEqual(report['verdict'],'fail')
        self.assertEqual(report['findings'],[{'case':1,'verdict':'fail','codes':['local_mismatch','utc_mismatch']}])

    def test_unknown_schedule_is_indeterminate(self):
        value=deepcopy(self.base);value['cases'][0]['schedule_id']='unknown'
        self.assertEqual(app.evaluate(encode(value))['findings'][0]['codes'],['unknown_schedule_id'])

    def test_yearly_impossible_date_and_invalid_search_limit(self):
        value=deepcopy(self.base);value['schedules'][0]['rule']={'kind':'yearly_month_day','month':2,'day':30,'local_time':'00:00:00'}
        self.assertEqual(app.evaluate(encode(value))['reason_code'],'impossible_yearly_date')
        value=deepcopy(self.base);value['schedules'][0]['search_periods']=731
        self.assertEqual(app.evaluate(encode(value))['reason_code'],'search_period_limit')

    def test_malformed_duplicate_and_bounded_numeric(self):
        for raw,code in [(b'{"schema_version":1,"schema_version":1}', 'duplicate_json_member'),
                         (b'{"schema_version":1.0}', 'noninteger_numeric_literal'),
                         (b'{"schema_version":NaN}', 'noninteger_numeric_literal'),
                         (b'{"schema_version":'+b'9'*100000+b'}','integer_literal_limit'),
                         (b' '* (app.MAX_BYTES+1),'input_byte_limit'),(b'['*25+b']'*25,'input_structure_limit')]:
            with self.subTest(code=code): self.assertEqual(app.evaluate(raw)['reason_code'],code)

    def test_private_metadata_and_raw_times_not_echoed(self):
        wrong=self.wrong_expected_manifest()
        c=deepcopy(wrong['cases'][0])
        s=deepcopy(next(schedule for schedule in wrong['schedules']
                        if schedule['schedule_id']==c['schedule_id']))
        value={'schema_version':1,'schedules':[s],'cases':[c]}
        s['schedule_id']='synthetic-private-schedule';c['schedule_id']=s['schedule_id'];c['case_id']='synthetic-private-case'
        report=json.dumps(app.evaluate(encode(value)))
        for marker in ('synthetic-private','Europe/Belgrade','UTC','2024-','2025-',
                       '12:01:00','10:01:00','00:01:00'):
            self.assertNotIn(marker,report)
        self.assertEqual(json.loads(report)['verdict'],'fail')

    def test_partial_report_keeps_definite_discrepancy(self):
        mixed=self.wrong_expected_manifest(); missing=deepcopy(mixed['cases'][0])
        missing['case_id']='missing-case';missing['schedule_id']='unknown'
        mixed['cases'].append(missing)
        report=app.evaluate(encode(mixed))
        self.assertEqual(report['verdict'],'fail');self.assertEqual(report['evaluation'],'partial')
        self.assertEqual(report['case_counts']['indeterminate'],1)

    def test_cli_errors_do_not_echo_and_exit0_only_evaluation(self):
        args=[sys.executable,'-B']
        if sys.flags.no_site:
            args.append('-S')
        args.append(str(ROOT/'calendar_check.py'))
        result=subprocess.run(args+['PRIVATE-ARG'],capture_output=True,timeout=5)
        self.assertEqual(result.returncode,2);self.assertNotIn(b'PRIVATE-ARG',result.stdout+result.stderr)
        result=subprocess.run(args,input=b'{"PRIVATE-UNFINISHED',capture_output=True,timeout=5)
        self.assertEqual(result.returncode,1);self.assertNotIn(b'PRIVATE-UNFINISHED',result.stdout+result.stderr)
        result=subprocess.run(args,input=(ROOT/'fixtures/wrong-expected.json').read_bytes(),capture_output=True,timeout=5)
        self.assertEqual(result.returncode,0)
        report=json.loads(result.stdout)
        if self.available_zones['Europe/Belgrade']:
            self.assertEqual(report['verdict'],'fail')
        else:
            self.assertEqual(report['verdict'],'indeterminate')
            self.assertEqual(report['case_counts']['blocked'],1)
            self.assertEqual(report['findings'][0]['codes'],['timezone_data_unavailable'])


if __name__=='__main__':
    unittest.main()
