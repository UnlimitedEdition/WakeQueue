'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const { MAX_BYTES } = require('../summary.js');

const pageUrl = pathToFileURL(path.resolve(__dirname, '../index.html')).href;
const fixture = Object.freeze({
  expected_count: 12,
  required_count: 10,
  result_count: 10,
  missing_required: 2,
  skips: 1,
  declared_verdict: 'indeterminate',
  verification: 'unverified_import',
  gate: 'indeterminate',
});

test('CheckSummary inspector in Chromium', async (t) => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.WQ_CHROMIUM_PATH || undefined,
    args: ['--disable-dev-shm-usage', '--disable-gpu'],
  });
  t.after(() => browser.close());
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  // Arm the browser's native filechooser interception before any navigation
  // or input. Playwright subscribes asynchronously on the first listener;
  // subscribing only immediately before Enter can miss the browser event.
  // The persistent observer keeps the subscription active across subtests.
  let fileChooserEvents = 0;
  page.on('filechooser', () => { fileChooserEvents += 1; });
  const errors = [];
  const external = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  await page.route(/^(https?|wss?):\/\//, (route) => {
    external.push(route.request().url());
    return route.abort();
  });
  page.on('websocket', (socket) => external.push(socket.url()));

  const text = (id) => page.locator('#' + id).textContent();
  const choose = (value, name = 'summary.json') => page.locator('#summary-file').setInputFiles({
    name, mimeType: 'application/json', buffer: Buffer.from(typeof value === 'string' ? value : JSON.stringify(value)),
  });
  const waitLoaded = async () => {
    await page.locator('#summary').waitFor({ state: 'visible' });
    assert.match(await text('import-status'), /Verification remains unverified/);
  };
  const assertTrust = async () => {
    assert.equal(await text('verification'), 'unverified_import');
    assert.equal(await text('gate'), 'indeterminate');
    assert.ok(await page.locator('.trust-panel').isVisible());
  };

  await t.test('actual local file entrypoint and empty state', async () => {
    await page.goto(pageUrl);
    assert.equal(await page.title(), 'WakeQueue · Check summary');
    assert.ok(await page.getByRole('heading', { level: 1 }).isVisible());
    assert.ok(await page.locator('#summary').isHidden());
    assert.ok(await page.locator('#clear-button').isDisabled());
    assert.equal(await text('import-status'), 'No summary loaded.');
    await assertTrust();
  });

  await t.test('valid import renders the exact five numbers and verdict', async () => {
    await choose(fixture);
    await waitLoaded();
    for (const [id, value] of [
      ['expected-count', 12], ['required-count', 10], ['result-count', 10],
      ['missing-required', 2], ['skips', 1],
    ]) assert.equal(await text(id), String(value));
    assert.equal(await text('declared-verdict'), 'indeterminate');
    await assertTrust();
  });

  await t.test('positive declaration is neutral, all other declarations preserve the same gate', async () => {
    for (const verdict of ['pass', 'fail', 'indeterminate', 'not_run', 'blocked']) {
      await choose({
        ...fixture,
        declared_verdict: verdict,
        missing_required: verdict === 'pass' ? 0 : fixture.missing_required,
        result_count: verdict === 'pass' ? 11 : fixture.result_count,
        skips: verdict === 'not_run' ? fixture.result_count : fixture.skips,
      });
      await waitLoaded();
      assert.equal(await text('declared-verdict'), verdict);
      const card = await page.locator('.declared-verdict').textContent();
      assert.match(card, /Declared verdict/);
      assert.match(card, /Not independently verified/);
      await assertTrust();
    }
  });

  await t.test('rejected input hides previous data and does not echo content or filename', async () => {
    const privateFragment = 'PRIVATE-INPUT-8AZ';
    for (const raw of [
      { ...fixture, log: privateFragment },
      { ...fixture, gate: 'pass' },
      { ...fixture, result_count: 13 },
      '{"expected_count":12,' + JSON.stringify(fixture).slice(1),
      '{"' + privateFragment,
      { ...fixture, declared_verdict: '<script>' + privateFragment + '</script>' },
      ' '.repeat(MAX_BYTES + 1),
    ]) {
      await choose(raw, privateFragment + '.json');
      await page.locator('#import-error').waitFor({ state: 'visible' });
      assert.ok(await page.locator('#summary').isHidden());
      assert.equal(await text('expected-count'), '—');
      assert.ok(!(await page.locator('body').textContent()).includes(privateFragment));
      await assertTrust();
    }
  });

  await t.test('recovery after rejected file, clear resets all counts and restores focus', async () => {
    await choose(fixture);
    await waitLoaded();
    await page.locator('#clear-button').click();
    assert.ok(await page.locator('#summary').isHidden());
    assert.ok(await page.locator('#import-error').isHidden());
    assert.equal(await text('import-status'), 'No summary loaded.');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'import-button');
    assert.equal(await text('declared-verdict'), '—');
  });

  await t.test('keyboard skip link, import via Enter and clear via keyboard', async () => {
    await page.goto(pageUrl);
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.className), 'skip-link');
    await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'main');
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'import-button');
    const priorChooserEvents = fileChooserEvents;
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      page.keyboard.press('Enter'),
    ]);
    assert.equal(fileChooserEvents, priorChooserEvents + 1);
    assert.equal(await chooser.element().getAttribute('id'), 'summary-file');
    await chooser.setFiles({
      name: 'keyboard.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(fixture)),
    });
    await waitLoaded();
    await page.locator('#clear-button').focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'import-button');
    assert.ok(await page.locator('#summary').isHidden());
  });

  await t.test('eleven viewport widths 320–3840, no overflow and controls at least 44px', async () => {
    await choose(fixture);
    await waitLoaded();
    for (const width of [320, 360, 390, 768, 1024, 1280, 1440, 1920, 2560, 3440, 3840]) {
      await page.setViewportSize({ width, height: 900 });
      const measured = await page.evaluate(() => ({
        viewport: document.documentElement.clientWidth,
        scrollWidth: document.documentElement.scrollWidth,
        controls: Array.from(document.querySelectorAll('button')).map((button) => {
          const { width, height } = button.getBoundingClientRect();
          return { width, height };
        }),
        allInside: Array.from(document.querySelectorAll('main section, .metrics div, .controls button')).every((element) => {
          const bounds = element.getBoundingClientRect();
          return bounds.left >= -1 && bounds.right <= document.documentElement.clientWidth + 1;
        }),
      }));
      assert.ok(measured.scrollWidth <= measured.viewport + 1, 'overflow at ' + width);
      assert.ok(measured.allInside, 'element outside viewport at ' + width);
      assert.ok(measured.controls.every(({ width, height }) => width >= 44 && height >= 44));
    }
  });

  await t.test('no browser runtime errors or external requests and no app persistence', async () => {
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    // file:// origins may deny storage access. The application does not call
    // storage APIs, and a reload always resets the imported data.
    await page.reload();
    assert.ok(await page.locator('#summary').isHidden());
    assert.equal(await text('import-status'), 'No summary loaded.');
    await assertTrust();
  });
});
