'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { parseSummaryBytes, parseSummaryText } = require('../summary.js');

// This test consumes the integration team's frozen conformance cases. It
// never rewrites a fixture or calculates its expected verdict from the viewer.
const directory = process.env.WQ_CHECK_CONFORMANCE_PATH
  ? path.resolve(process.env.WQ_CHECK_CONFORMANCE_PATH)
  : path.resolve(__dirname, '../../../tests/check-conformance');
const manifest = JSON.parse(fs.readFileSync(path.join(directory, 'manifest.json'), 'utf8'));
const successful = manifest.fixtures.filter((entry) => entry.exit === 0);

test('every accepted frozen conformance summary is valid for the viewer', () => {
  assert.ok(successful.length > 0);
  for (const entry of successful) {
    const actual = parseSummaryText(JSON.stringify(entry.summary));
    assert.deepEqual(actual, entry.summary, entry.name);
  }
});

test('actual file-backed local CLI outputs match frozen summaries and viewer import', {
  skip: !process.env.WQ_CLI_PATH,
}, () => {
  const cli = path.resolve(process.env.WQ_CLI_PATH);
  const fileCases = successful.filter((entry) => typeof entry.file === 'string');
  assert.ok(fileCases.length > 0);
  // The deterministic generated-input recipes are exercised by the separate
  // conformance runner; all of their output schemas were checked above.
  for (const entry of fileCases) {
    assert.match(entry.file, /^cases\/[a-z0-9-]+\.json$/);
    const input = path.join(directory, entry.file);
    const source = fs.readFileSync(input);
    assert.equal(createHash('sha256').update(source).digest('hex'), entry.sha256, entry.name);
    const result = spawnSync(cli, ['check', '--input', input], {
      encoding: null,
      timeout: 10000,
      maxBuffer: 64 * 1024,
    });
    assert.equal(result.error, undefined, entry.name);
    assert.equal(result.status, 0, entry.name);
    assert.equal(result.stderr.length, 0, entry.name);
    assert.deepEqual(parseSummaryBytes(result.stdout), entry.summary, entry.name);
  }
});
