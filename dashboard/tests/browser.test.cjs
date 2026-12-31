'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { runInNewContext } = require('node:vm');
const { chromium } = require('playwright');

const directory = path.resolve(__dirname, '..');
const fixture = JSON.parse(fs.readFileSync(path.join(directory, 'sample-report.json'), 'utf8'));
const pageUrl = pathToFileURL(path.join(directory, 'index.html')).href;
const clone = (value) => structuredClone(value);
const summary = (raw) => {
  const counts = { total: raw.tasks.length, ready: 0, retry: 0, waiting: 0, blocked: 0, review: 0, due: 0 };
  raw.tasks.forEach((entry) => counts[entry.decision.status]++);
  raw.summary = counts;
  return raw;
};

test('bundled demo report is identical to the importable JSON', () => {
  const scope = { window: {} };
  runInNewContext(fs.readFileSync(path.join(directory, 'sample-data.js'), 'utf8'), scope);
  assert.equal(JSON.stringify(scope.window.WAKEQUEUE_SAMPLE), JSON.stringify(fixture));
  assert.ok(fixture.tasks.every((entry) => entry.task.demo));
  assert.ok(fixture.tasks.flatMap((t) => t.attempts).every((a) => a.evidence_kind === 'demo'));
});

test('review desk browser behavior', async (t) => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.WQ_CHROMIUM_PATH || undefined,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
  });
  t.after(() => browser.close());
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  const errors = [], external = [];
  page.on('pageerror', (err) => errors.push(err.message));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push(msg.text()); });
  page.on('request', (req) => { if (/^https?:\/\//.test(req.url())) external.push(req.url()); });
  const count = () => page.locator('.task-row').count();
  const input = (raw) => page.locator('#report-file').setInputFiles({
    name: 'test-report.json', mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(raw)),
  });
  const imported = async () => { await page.waitForFunction(() => document.querySelector('#report-source').textContent === 'test-report.json'); };
  const reject = async () => { await page.locator('#import-error').waitFor({ state: 'visible' }); };
  const openDemo = async () => { await page.goto(pageUrl); await page.locator('.task-row').first().waitFor({ state: 'visible' }); };

  await t.test('opens the real file entrypoint with demo metadata and accurate grouped counts', async () => {
    await openDemo();
    assert.equal(await count(), 8);
    assert.match(await page.locator('#source-kind').textContent(), /Illustrative demo/);
    assert.match(await page.locator('#data-notice').textContent(), /does not measure/);
    const total = await page.locator('[data-count]').allTextContents();
    assert.deepEqual(total, ['3', '2', '2', '1']);
    assert.equal(await page.locator('.detail-title').textContent(), 'Stream large exports');
    assert.equal(await page.locator('img').evaluate((img) => img.naturalWidth), 64);
  });

  await t.test('each decision card toggles the corresponding filter', async () => {
    for (const [group, expected] of [['now', 3], ['wait', 2], ['review', 2], ['blocked', 1]]) {
      await page.locator(`[data-group="${group}"]`).click();
      assert.equal(await count(), expected);
      assert.equal(await page.locator('#decision-filter').inputValue(), group);
      assert.equal(await page.locator(`[data-group="${group}"]`).getAttribute('aria-pressed'), 'true');
      await page.locator(`[data-group="${group}"]`).click();
      assert.equal(await count(), 8);
    }
  });

  await t.test('combined risk, provenance, decision and search filters; empty and clear states', async () => {
    await page.locator('#risk-filter').selectOption('critical');
    assert.equal(await count(), 1);
    await page.locator('#data-filter').selectOption('demo');
    assert.equal(await count(), 1);
    await page.locator('#search').fill('session');
    assert.equal(await count(), 1);
    await page.locator('#decision-filter').selectOption('wait');
    assert.equal(await count(), 0);
    assert.equal(await page.locator('#empty-list').isVisible(), true);
    await page.locator('#clear-filters').click();
    assert.equal(await count(), 8);
    assert.equal(await page.locator('#search').evaluate((el) => el === document.activeElement), true);
    await page.locator('#data-filter').selectOption('actual');
    assert.equal(await count(), 0);
    await page.locator('#clear-filters').click();
  });

  await t.test('keyboard shortcut, task selection, comparison and evidence expansion', async () => {
    await page.locator('h1').click();
    await page.keyboard.press('/');
    assert.equal(await page.locator('#search').evaluate((el) => el === document.activeElement), true);
    await page.locator('#search').fill('WQ-100');
    assert.equal(await count(), 1);
    await page.locator('.task-row').focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('.detail-title').textContent(), 'Stream large exports');
    assert.equal(await page.locator('.comparison-grid .compare-card').count(), 2);
    assert.match(await page.locator('.comparison-grid').textContent(), /\$1\.40 USD/);
    assert.match(await page.locator('.comparison-grid').textContent(), /\$0\.86 USD/);
    await page.locator('details summary').first().focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('details').first().evaluate((el) => el.open), true);
    assert.match(await page.locator('details').first().textContent(), /No digest recorded/);
    await page.locator('#clear-filters').click();
  });

  await t.test('sample import, real record and untrusted strings are local text', async () => {
    await input(fixture); await imported();
    assert.equal(await count(), 8);
    assert.match(await page.locator('#source-kind').textContent(), /Contains demo data/);
    const raw = summary(clone(fixture));
    raw.tasks = [raw.tasks[0]];
    const entry = raw.tasks[0]; entry.task.demo = false;
    entry.task.title = '<img src=x onerror=window.pwned=true>';
    entry.task.description = '<script>window.pwned=true</script>';
    entry.task.id = 'LOCAL-001';
    entry.attempts = [entry.attempts.at(-1)];
    Object.assign(entry.attempts[0], { evidence_kind: 'measured', candidate_revision: 'a'.repeat(40), cost_micros: 1, evidence: [{ name: '<img src=x onerror=alert(1)>', location: 'javascript:alert(1)', sha256: 'a'.repeat(64) }] });
    await input(summary(raw));
    await page.waitForFunction(() => document.querySelector('.detail-title')?.textContent.includes('<img'));
    assert.match(await page.locator('#source-kind').textContent(), /Imported report/);
    assert.equal(await page.locator('.detail-title img').count(), 0);
    assert.equal(await page.evaluate(() => window.pwned), undefined);
    assert.match(await page.locator('.attempt').textContent(), /\$0\.000001 USD/);
    assert.match(await page.locator('.attempt').textContent(), /Candidate revision:/);
    assert.match(await page.locator('.attempt').textContent(), /not independent validation/);
    await page.locator('details summary').click();
    assert.match(await page.locator('.evidence-list').textContent(), /javascript:alert\(1\)/);
    assert.equal(await page.locator('.evidence-list a, .evidence-list img').count(), 0);
    await page.locator('.brand').click();
    assert.equal(await count(), 1);
    assert.match(page.url(), /index\.html#top$/);
    await page.locator('#reset-sample').click();
    assert.equal(await count(), 8);
  });

  await t.test('invalid file boundaries preserve the current report', async () => {
    const invalid = [
      (r) => { r.tasks[0].attempts[0].evidence_kind = 'measured'; },
      (r) => { r.tasks[0].attempts[0].evidence_kind = 'measured'; r.tasks[0].attempts[0].candidate_revision = 'a'.repeat(40); },
      (r) => { r.tasks[0].task.demo = false; },
      (r) => { r.tasks[0].task.deadline = '2020-01-01'; },
      (r) => { r.tasks[0].task.base_revision = 'abc'; },
      (r) => { r.tasks[0].task.title = 'a'.repeat(201); },
      (r) => { r.tasks[0].task.secrets = 'unexpected'; },
      (r) => { r.tasks[0].attempts[0].recorded_at = '2027-01-01T12:00:00Z'; },
      (r) => { r.schema_version = 2; },
      (r) => { r.generated_for.task_id = r.tasks[0].task.id; },
      (r) => { r.tasks[1].task.id = r.tasks[0].task.id; },
      (r) => { r.summary.total = -1; },
      (r) => { r.tasks[0].task.review_on = '2026-02-31'; },
      (r) => { r.tasks[0].task.budget.max_runtime_seconds = 86401; },
      (r) => { r.tasks[0].task.budget.max_cost_micros = -1; },
      (r) => { r.tasks[0].task.budget.max_tokens = null; },
      (r) => { r.tasks[0].decision.status = 'unknown'; },
      (r) => { r.tasks[0].attempts[0].evidence[0].location = null; },
      (r) => { r.tasks[0].attempts[0].recorded_at = '2026-12-03T12:00:00'; },
    ];
    for (const mutate of invalid) {
      const raw = clone(fixture); mutate(raw);
      await input(raw); await reject();
      assert.equal(await count(), 8);
      assert.match(await page.locator('#import-error').textContent(), /current view is unchanged/);
      // A successful import/reset clears the error without altering the report fixture.
      await input(fixture); await imported();
      await page.waitForFunction(() => document.querySelector('#import-error').hidden);
      await page.locator('#reset-sample').click();
    }
    await page.locator('#report-file').setInputFiles({ name: 'bad.json', mimeType: 'application/json', buffer: Buffer.from('{bad') });
    await reject(); assert.equal(await count(), 8);
    await openDemo();
  });

  await t.test('valid omitted optional values and measured synthetic evidence remain distinguishable', async () => {
    const raw = clone(fixture); raw.tasks = [raw.tasks[0]];
    const entry = raw.tasks[0]; delete entry.task.deadline;
    entry.attempts = [entry.attempts[0], clone(entry.attempts[1])];
    const first = entry.attempts[0];
    delete first.cost_micros; delete first.tokens; delete first.evidence[0].sha256;
    Object.assign(entry.attempts[1], { evidence_kind: 'measured', candidate_revision: 'a'.repeat(40), evidence: [{ name: 'Local log', location: 'example/local.log', sha256: 'b'.repeat(64) }] });
    await input(summary(raw)); await imported();
    assert.match(await page.locator('#data-notice').textContent(), /Synthetic tasks, recorded evidence/);
    assert.match(await page.locator('#data-notice').textContent(), /does not establish real-world/);
    assert.match(await page.locator('.detail-provenance').textContent(), /Illustrative task/);
    assert.match(await page.locator('.attempt').first().textContent(), /measured · demo task/);
    assert.match(await page.locator('.attempt').last().textContent(), /Not recorded/);
    await page.locator('#reset-sample').click();
  });

  await t.test('task-scoped reports state their scope', async () => {
    const raw = clone(fixture);
    raw.tasks = [raw.tasks[0]];
    raw.generated_for.task_id = raw.tasks[0].task.id;
    await input(summary(raw)); await imported();
    assert.equal(await count(), 1);
    assert.equal(await page.locator('#report-scope-row').isVisible(), true);
    assert.equal(await page.locator('#report-scope').textContent(), raw.generated_for.task_id);
    await page.locator('#reset-sample').click();
    assert.equal(await page.locator('#report-scope-row').isVisible(), false);
  });

  await t.test('mixed provenance and policy discrepancies stay visible', async () => {
    const raw = clone(fixture);
    const nonDemo = raw.tasks[0];
    nonDemo.task.demo = false;
    nonDemo.task.risk = 'critical';
    nonDemo.decision.status = 'waiting';
    nonDemo.attempts[0].evidence_kind = 'reported';
    nonDemo.attempts[1].evidence_kind = 'reported';
    await input(summary(raw)); await imported();
    assert.match(await page.locator('#data-notice').textContent(), /Mixed provenance/);
    assert.match(await page.locator('#data-notice').textContent(), /Review immediately/);
    await page.locator('#data-filter').selectOption('actual');
    assert.equal(await count(), 1);
    assert.match(await page.locator('.row-id').textContent(), /WQ-100/);
    await page.locator('#reset-sample').click();
  });

  await t.test('pagination, older attempts, and unknown usage work without inventing values', async () => {
    const raw = clone(fixture);
    raw.tasks = Array.from({ length: 15 }, (_, index) => {
      const entry = clone(fixture.tasks[0]); entry.task.id = `PAGE-${String(index).padStart(2, '0')}`;
      entry.attempts = Array.from({ length: 11 }, (_, i) => ({ ...clone(entry.attempts[0]), model: `example-${i}`, recorded_at: `2026-12-${String(i + 1).padStart(2, '0')}T10:00:00Z`, cost_micros: null, tokens: null }));
      return entry;
    });
    await input(summary(raw)); await imported();
    assert.equal(await count(), 12); await page.locator('#show-more').click(); assert.equal(await count(), 15);
    assert.equal(await page.locator('.attempt').count(), 8);
    await page.getByRole('button', { name: 'Show older attempts' }).click();
    assert.equal(await page.locator('.attempt').count(), 11);
    assert.match(await page.locator('.attempt').first().textContent(), /Not recorded/);
    await page.locator('#reset-sample').click();
  });

  await t.test('responsive layout 320–3840 and mobile touch targets', async () => {
    for (const width of [320, 390, 600, 768, 920, 1024, 1280, 1440, 1920, 2560, 3840]) {
      await page.setViewportSize({ width, height: 850 });
      const result = await page.evaluate(() => ({
        width: document.documentElement.clientWidth,
        scroll: document.documentElement.scrollWidth,
        tiny: [...document.querySelectorAll('button, select, input[type="search"]')].filter((el) => el.getClientRects().length > 0 && el.getBoundingClientRect().height < 43.9).map((el) => el.textContent.trim()),
      }));
      assert.equal(result.scroll, result.width, `horizontal overflow at ${width}px`);
      assert.deepEqual(result.tiny, [], `touch targets at ${width}px`);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator('.task-row').nth(1).click();
    assert.equal(await page.locator('.detail-title').textContent(), 'Accessible keyboard navigation');
    assert.equal(await page.locator('#detail-panel').evaluate((el) => el === document.activeElement), true);
    await page.getByRole('button', { name: /Back to tasks/ }).click();
    assert.equal(await page.locator('.task-row').nth(1).evaluate((el) => el === document.activeElement), true);
  });

  await t.test('long valid content does not overflow', async () => {
    const r = clone(fixture); r.tasks = [r.tasks[0]];
    r.tasks[0].task.title = 'A'.repeat(200);
    r.tasks[0].task.id = 'X'.repeat(80);
    r.tasks[0].task.description = 'B'.repeat(3000);
    r.tasks[0].task.requirements = ['C'.repeat(800)];
    r.tasks[0].decision.reason = 'D'.repeat(2500);
    await input(summary(r)); await imported();
    for (const width of [320, 390, 1280, 3840]) {
      await page.setViewportSize({ width, height: 800 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width, `long content overflow at ${width}px`);
    }
  });

  await t.test('empty report is handled; no external requests or runtime errors', async () => {
    const empty = { ...fixture, tasks: [] };
    await input(summary(empty)); await imported(); assert.equal(await count(), 0);
    assert.equal(await page.locator('#empty-list').isVisible(), true);
    assert.deepEqual(await page.locator('[data-count]').allTextContents(), ['0', '0', '0', '0']);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  });
});
