'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const api = require('../summary.js');

const html = fs.readFileSync(path.resolve(__dirname, '../index.html'), 'utf8');
const app = fs.readFileSync(path.resolve(__dirname, '../app.js'), 'utf8');
const parser = fs.readFileSync(path.resolve(__dirname, '../summary.js'), 'utf8');
const fixture = Object.freeze({
  expected_count: 3,
  required_count: 2,
  result_count: 2,
  missing_required: 0,
  skips: 0,
  declared_verdict: 'pass',
  verification: 'unverified_import',
  gate: 'indeterminate',
});
const bytes = (raw = fixture) => new TextEncoder().encode(JSON.stringify(raw)).buffer;

function setup() {
  // A deliberately small, non-browser fixture for the controller's state
  // transitions. Missing element references fail immediately.
  const elements = new Map();
  for (const match of html.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    const id = match[1];
    assert.ok(!elements.has(id), 'duplicate ID in HTML: ' + id);
    elements.set(id, {
      id, files: [], value: '', textContent: '',
      hidden: /\bhidden\b/.test(match[0]),
      disabled: /\bdisabled\b/.test(match[0]),
      handlers: new Map(),
      addEventListener(event, callback) { this.handlers.set(event, callback); },
      click() { this.clicked = true; },
      focus() { this.focused = true; },
      fire(event) { return this.handlers.get(event)(); },
    });
  }
  const get = (id) => {
    assert.ok(elements.has(id), 'missing HTML element: ' + id);
    return elements.get(id);
  };
  vm.runInNewContext(app, {
    WakeQueueCheckSummary: api,
    document: { getElementById: get },
  });
  const select = (file) => {
    const input = get('summary-file');
    input.files = [file];
    input.value = 'untrusted-path';
    return input.fire('change');
  };
  const choose = (raw) => {
    const encoded = bytes(raw);
    return select({ size: encoded.byteLength, arrayBuffer: async () => encoded });
  };
  return { get, select, choose };
}

test('static entrypoint has only local resources, strict CSP and labelled controls', () => {
  assert.match(html, /<html lang="en">/);
  assert.match(html, /name="viewport" content="width=device-width, initial-scale=1"/);
  assert.match(html, /default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'none'/);
  assert.match(html, /id="import-status"[^>]*role="status"/);
  assert.match(html, /id="import-error"[^>]*role="alert"/);
  assert.match(html, /id="verification">unverified_import<\/dd>/);
  assert.match(html, /id="gate">indeterminate<\/dd>/);
  const links = Array.from(html.matchAll(/(?:src|href)="([^"]+)"/g), (match) => match[1]);
  assert.deepEqual(links, [
    'styles.css', 'summary.js', 'app.js', '#main', '../index.html', '../index.html',
  ]);
  assert.ok(!/\son\w+\s*=/i.test(html), 'inline event handler');
  assert.ok(!/\b(innerHTML|outerHTML|insertAdjacentHTML|eval|fetch|XMLHttpRequest|localStorage|sessionStorage|indexedDB)\b/.test(app + parser));
});

test('import selection and clear state transitions do not promote pass', async () => {
  const { get, choose } = setup();
  get('import-button').fire('click');
  assert.equal(get('summary-file').clicked, true);
  await choose(fixture);
  assert.equal(get('summary').hidden, false);
  assert.equal(get('declared-verdict').textContent, 'pass');
  assert.equal(get('required-count').textContent, '2');
  assert.equal(get('summary-file').value, '');
  assert.match(get('import-status').textContent, /unverified; gate remains indeterminate/);
  get('clear-button').fire('click');
  assert.equal(get('summary').hidden, true);
  assert.equal(get('required-count').textContent, '—');
  assert.equal(get('declared-verdict').textContent, '—');
  assert.equal(get('clear-button').disabled, true);
  assert.equal(get('import-button').focused, true);
});

test('invalid imports clear any previously displayed summary with a safe error', async () => {
  const { get, choose } = setup();
  await choose(fixture);
  assert.equal(get('summary').hidden, false);
  await choose({ ...fixture, path: 'PRIVATE-FILE' });
  assert.equal(get('summary').hidden, true);
  assert.equal(get('expected-count').textContent, '—');
  assert.equal(get('import-error').hidden, false);
  assert.ok(!get('import-error').textContent.includes('PRIVATE-FILE'));
  await choose(fixture);
  assert.equal(get('summary').hidden, false);
  assert.equal(get('import-error').hidden, true);
});

test('oversized selected file is rejected before reading bytes', async () => {
  const { get, select } = setup();
  let read = false;
  await select({
    size: api.MAX_BYTES + 1,
    async arrayBuffer() { read = true; return bytes(); },
  });
  assert.equal(read, false);
  assert.equal(get('summary').hidden, true);
  assert.match(get('import-error').textContent, /16 KiB/);
});

test('untrusted file read exception is not echoed', async () => {
  const { get, select } = setup();
  await select({
    size: 5,
    async arrayBuffer() { throw new Error('PRIVATE-FILE-NAME'); },
  });
  assert.equal(get('import-error').hidden, false);
  assert.equal(get('import-error').textContent, 'The selected file could not be read.');
});

test('later selection wins and stale read success cannot replace it', async () => {
  const { get, select, choose } = setup();
  let resolve;
  const pending = select({ size: 500, arrayBuffer: () => new Promise((done) => { resolve = done; }) });
  await choose({ ...fixture, declared_verdict: 'fail' });
  resolve(bytes());
  await pending;
  assert.equal(get('declared-verdict').textContent, 'fail');
  assert.equal(get('summary').hidden, false);
});

test('clearing pending read prevents both stale success and stale errors', async () => {
  for (const shouldResolve of [true, false]) {
    const { get, select } = setup();
    let settle;
    const pending = select({
      size: 500,
      arrayBuffer: () => new Promise((resolve, reject) => {
        settle = shouldResolve ? () => resolve(bytes()) : () => reject(new Error('PRIVATE'));
      }),
    });
    get('clear-button').fire('click');
    settle();
    await pending;
    assert.equal(get('summary').hidden, true);
    assert.equal(get('import-error').hidden, true);
    assert.equal(get('import-status').textContent, 'No summary loaded.');
  }
});
