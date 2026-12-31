'use strict';

// Bundled sample works without fetch() so it can be opened directly from disk.
// Generate sample-report.json with the Rust CLI before regenerating this file.
const fs = require('node:fs');
const path = require('node:path');
const data = JSON.parse(fs.readFileSync(path.join(__dirname, 'sample-report.json'), 'utf8'));
if (data.schema_version !== 1 || !Array.isArray(data.tasks) || data.tasks.some((entry) => !entry.task.demo || entry.attempts.some((attempt) => attempt.evidence_kind !== 'demo'))) {
  throw new Error('Bundled sample must contain only v1 demo tasks and demo evidence.');
}
fs.writeFileSync(path.join(__dirname, 'sample-data.js'), '// Illustrative sample only. Generated from sample-report.json.\nwindow.WAKEQUEUE_SAMPLE = ' + JSON.stringify(data, null, 2) + ';\n');
