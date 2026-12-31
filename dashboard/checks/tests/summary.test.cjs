'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const { MAX_BYTES, SummaryError, parseSummaryText, parseSummaryBytes } = require('../summary.js');

const base = Object.freeze({
  expected_count: 4,
  required_count: 2,
  result_count: 3,
  missing_required: 0,
  skips: 1,
  declared_verdict: 'pass',
  verification: 'unverified_import',
  gate: 'indeterminate',
});
const json = (overrides = {}) => JSON.stringify({ ...base, ...overrides });
const reject = (text) => assert.throws(() => parseSummaryText(text), SummaryError);

test('valid sanitized summary is reconstructed and frozen', () => {
  const result = parseSummaryText(json());
  assert.deepEqual(result, base);
  assert.ok(Object.isFrozen(result));
  assert.notEqual(result, base);
});

test('all verdict values remain declared data, never verified or gate pass', () => {
  for (const verdict of ['pass', 'fail', 'indeterminate', 'not_run', 'blocked']) {
    const actual = parseSummaryText(json({
      declared_verdict: verdict, skips: verdict === 'not_run' ? base.result_count : base.skips,
    }));
    assert.equal(actual.declared_verdict, verdict);
    assert.equal(actual.verification, 'unverified_import');
    assert.equal(actual.gate, 'indeterminate');
  }
});

test('empty results, zero optional counts, and maximum allowed counts are supported', () => {
  const empty = parseSummaryText(json({
    expected_count: 1, required_count: 0, result_count: 0,
    missing_required: 0, skips: 0, declared_verdict: 'not_run',
  }));
  assert.equal(empty.result_count, 0);
  const maximum = parseSummaryText(json({
    expected_count: 1000, required_count: 1000, result_count: 1000,
    missing_required: 0, skips: 0, declared_verdict: 'pass',
  }));
  assert.equal(maximum.expected_count, 1000);
  reject(json({ expected_count: 0, required_count: 0, result_count: 0, missing_required: 0, skips: 0, declared_verdict: 'not_run' }));
});

test('wrong envelope, missing field, additional field, exotic property', () => {
  const { gate, ...missing } = base;
  for (const raw of [null, [], true, 0, 'str', { summary: base }, missing, { ...base, trace: 'private' }]) {
    reject(JSON.stringify(raw));
  }
  reject(json().replace('"gate"', '"__proto__"'));
  reject(json().slice(0, -1) + ',"__proto__":{"polluted":true}}');
  assert.equal(Object.prototype.polluted, undefined);
});

test('duplicate member keys including encoded keys and overwritten nesting rejected', () => {
  const suffix = json().slice(1);
  reject('{"expected_count":4,' + suffix);
  reject('{"expected\\u005fcount":4,' + suffix);
  reject('{"expected_count":{"nested":1},' + suffix);
  // A single escaped property key is valid JSON.
  assert.deepEqual(parseSummaryText(json().replace('expected_count', 'expected\\u005fcount')), base);
});

test('wrong count types and bounds rejected for every count field', () => {
  for (const field of ['expected_count', 'required_count', 'result_count', 'missing_required', 'skips']) {
    for (const wrong of [null, '2', false, -1, 0.25, 1001, NaN, Infinity, {}, []]) {
      reject(json({ [field]: wrong }));
    }
  }
  for (const token of ['1e999', '4.0', '4e0', '-0', '4.00000000000000001']) {
    reject(json().replace('"expected_count":4', '"expected_count":' + token));
  }
});

test('inconsistent count inequalities rejected', () => {
  reject(json({ required_count: 5 }));
  reject(json({ missing_required: 3 }));
  reject(json({ result_count: 5 }));
  reject(json({ skips: 4 }));
  reject(json({ required_count: 2, result_count: 1, missing_required: 0 }));
  reject(json({ expected_count: 4, required_count: 4, result_count: 3, missing_required: 2 }));
});

test('impossible verdict and count combinations are rejected', () => {
  reject(json({ expected_count: 2, required_count: 2, result_count: 1, missing_required: 1, skips: 0 }));
  reject(json({ required_count: 0 }));
  reject(json({ skips: 2 }));
  reject(json({ declared_verdict: 'not_run', skips: 0 }));
  reject(json({ declared_verdict: 'fail', skips: 3 }));
  reject(json({ declared_verdict: 'blocked', skips: 3 }));
  reject(json({ result_count: 0, missing_required: 2, skips: 0, declared_verdict: 'indeterminate' }));
});

test('unrecognized verdict and attempted trust escalation rejected', () => {
  for (const verdict of ['passed', 'PASS', '', '<img src=x onerror=alert(1)>', null, [], {}]) {
    reject(json({ declared_verdict: verdict }));
  }
  reject(json({ verification: 'verified' }));
  reject(json({ gate: 'pass' }));
});

test('malformed text produces a generic error without revealing source', () => {
  const secret = 'PRIVATE-INPUT-FRAGMENT';
  assert.throws(() => parseSummaryText('{"' + secret), (error) =>
    error instanceof SummaryError && !error.message.includes(secret));
  reject(''); reject('{} trailing text'); reject(undefined);
});

test('bounded input uses bytes and checks size before parsing', () => {
  const serialized = json();
  assert.equal(parseSummaryText(serialized.padEnd(MAX_BYTES, ' ')).expected_count, 4);
  reject(serialized.padEnd(MAX_BYTES + 1, ' '));
  const multiByte = json({ declared_verdict: 'é'.repeat(MAX_BYTES / 2) });
  assert.throws(() => parseSummaryText(multiByte), /16 KiB/);
  assert.throws(() => parseSummaryBytes(new Uint8Array(MAX_BYTES + 1)), /16 KiB/);
});

test('UTF-8 decode is fatal for malformed bytes; no path or log passed', () => {
  const bytes = new TextEncoder().encode(json());
  assert.deepEqual(parseSummaryBytes(bytes), base);
  assert.deepEqual(parseSummaryBytes(bytes.buffer), base);
  assert.throws(() => parseSummaryBytes(new Uint8Array([0xc0, 0x80])), /UTF-8/);
  assert.throws(() => parseSummaryBytes({ byteLength: 10 }), SummaryError);
});
