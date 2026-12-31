'use strict';

// All imported values are rendered as text. This viewer neither executes commands
// nor follows locations stored in evidence records.
(() => {
  const $ = (id) => document.getElementById(id);
  const MAX_FILE_BYTES = 32 * 1024 * 1024;
  const MAX_TASKS = 10000;
  const MAX_ATTEMPTS = 1000;
  const PAGE_SIZE = 12;
  const statuses = Object.freeze({
    ready: { group: 'now', label: 'Ready to attempt' },
    retry: { group: 'now', label: 'Retry candidate' },
    due: { group: 'now', label: 'Due for review' },
    waiting: { group: 'wait', label: 'Waiting' },
    review: { group: 'review', label: 'Ready for review' },
    blocked: { group: 'blocked', label: 'Blocked' },
  });
  const groups = ['now', 'wait', 'review', 'blocked'];
  const riskLevels = ['low', 'medium', 'high', 'critical'];
  const outcomes = ['passed', 'failed', 'inconclusive', 'error'];
  const evidenceKinds = ['measured', 'reported', 'demo'];
  let report = null;
  let selectedId = null;
  let visibleLimit = PAGE_SIZE;
  let filtered = [];
  let isSample = true;
  let importGeneration = 0;
  const numberFormat = new Intl.NumberFormat('en', { maximumFractionDigits: 2 });
  const costFormat = new Intl.NumberFormat('en', { minimumFractionDigits: 2, maximumFractionDigits: 6 });
  const dateFormat = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' });
  const timestampFormat = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' });

  const create = (tag, className = '', contents) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (contents !== undefined) element.textContent = contents;
    return element;
  };
  const set = (id, contents) => { $(id).textContent = contents; };
  const missing = 'Not recorded';
  const formatNumber = (n) => n === null ? missing : numberFormat.format(n);
  const formatCost = (n) => n === null ? missing : '$' + costFormat.format(n / 1_000_000) + ' USD';
  const formatMilliseconds = (n) => {
    if (n === null) return missing;
    if (n === 0) return '0 ms';
    if (n < 1000) return `${formatNumber(n)} ms`;
    const s = n / 1000;
    if (s < 60) return `${numberFormat.format(s)} s`;
    const mins = Math.floor(s / 60);
    const seconds = Math.round(s % 60);
    if (mins < 60) return seconds === 60 ? `${mins + 1}m` : `${mins}m ${seconds}s`;
    return `${Math.floor(mins / 60)}h ${mins % 60}m`;
  };
  const formatSeconds = (n) => n === null ? 'Not set' : formatMilliseconds(n * 1000);
  const formatDate = (value) => {
    if (!value) return 'Not set';
    const parsed = new Date(value.length === 10 ? value + 'T00:00:00Z' : value);
    return Number.isNaN(parsed.getTime()) ? value : dateFormat.format(parsed);
  };
  const formatTimestamp = (value) => {
    if (value.length === 10) return formatDate(value);
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? value : `${timestampFormat.format(parsed)} UTC`;
  };

  function fail(path, description) { throw new Error(`${path}: ${description}`); }
  function object(input, path, keys) {
    if (!input || typeof input !== 'object' || Array.isArray(input)) fail(path, 'expected an object');
    if (keys && Object.keys(input).some((key) => !keys.includes(key))) fail(path, 'unexpected field for v1 schema');
    return input;
  }
  const encoder = new TextEncoder();
  function text(input, path, maximum, multiline = false) {
    if (typeof input !== 'string' || !input.trim() || encoder.encode(input).length > maximum) fail(path, `expected nonblank text up to ${maximum} UTF-8 bytes`);
    const invalidControl = multiline ? /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/ : /[\u0000-\u001f\u007f-\u009f]/;
    if (invalidControl.test(input)) fail(path, 'text contains forbidden control characters');
    return input;
  }
  function optionalText(input, path, maximum) { return input === undefined || input === null ? null : text(input, path, maximum); }
  function integer(input, path, maximum, optional = false) {
    if (optional && (input === undefined || input === null)) return null;
    if (!Number.isSafeInteger(input) || input < 0 || input > maximum) fail(path, `expected a non-negative integer no greater than ${maximum}`);
    return input;
  }
  function oneOf(input, allowed, path) {
    if (!allowed.includes(input)) fail(path, `expected one of ${allowed.join(', ')}`);
    return input;
  }
  function bool(input, path) {
    if (typeof input !== 'boolean') fail(path, 'expected true or false');
    return input;
  }
  function entries(input, path, maximum, convert, minimum = 0) {
    if (!Array.isArray(input) || input.length < minimum || input.length > maximum) fail(path, `expected an array with ${minimum}–${maximum} items`);
    return input.map((v, index) => convert(v, `${path}[${index}]`));
  }
  function date(input, path, optional = false) {
    if (optional && (input === undefined || input === null)) return null;
    const v = text(input, path, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) fail(path, 'expected YYYY-MM-DD');
    const t = new Date(v + 'T00:00:00Z');
    if (Number.isNaN(t.getTime()) || t.toISOString().slice(0, 10) !== v || v < '1970-01-01') fail(path, 'calendar date must be valid and on or after 1970-01-01');
    return v;
  }
  function timestamp(input, path) {
    const v = text(input, path, 80);
    // RFC3339 timestamps include an explicit offset. Do not silently assume the local timezone.
    const match = /^(\d{4}-\d{2}-\d{2})T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.exec(v);
    if (!match || Number.isNaN(Date.parse(v))) fail(path, 'expected an RFC3339 timestamp');
    date(match[1], path);
    date(new Date(v).toISOString().slice(0, 10), path);
    return v;
  }
  function revision(input, path, optional = false) {
    if (optional && (input === undefined || input === null)) return null;
    const v = text(input, path, 64);
    if (!/^(?:[0-9a-f]{40}|[0-9a-f]{64})$/.test(v)) fail(path, 'expected a lowercase full Git object ID');
    return v;
  }
  function model(input, path) {
    const v = text(input, path, 200);
    if (v.trim() !== v) fail(path, 'model must not have surrounding whitespace');
    return v;
  }
  function convertEvidence(raw, path) {
    const e = object(raw, path, ['name', 'sha256', 'location']);
    const sha256 = optionalText(e.sha256, `${path}.sha256`, 64);
    if (sha256 !== null && !/^[a-f0-9]{64}$/.test(sha256)) fail(`${path}.sha256`, 'expected 64 lowercase hexadecimal characters or null');
    const location = optionalText(e.location, `${path}.location`, 2048);
    if (sha256 === null && location === null) fail(path, 'expected a digest or an evidence location');
    return { name: text(e.name, `${path}.name`, 200), sha256, location };
  }
  function convertAttempt(raw, path) {
    const a = object(raw, path, ['model', 'recorded_at', 'outcome', 'evidence_kind', 'duration_ms', 'cost_micros', 'tokens', 'summary', 'evidence', 'candidate_revision']);
    const attempt = {
      model: model(a.model, `${path}.model`),
      recorded_at: timestamp(a.recorded_at, `${path}.recorded_at`),
      outcome: oneOf(a.outcome, outcomes, `${path}.outcome`),
      evidence_kind: oneOf(a.evidence_kind, evidenceKinds, `${path}.evidence_kind`),
      duration_ms: integer(a.duration_ms, `${path}.duration_ms`, 604800000),
      cost_micros: integer(a.cost_micros, `${path}.cost_micros`, 1000000000000, true),
      tokens: integer(a.tokens, `${path}.tokens`, 1000000000, true),
      summary: text(a.summary, `${path}.summary`, 4096, true),
      candidate_revision: revision(a.candidate_revision, `${path}.candidate_revision`, true),
      evidence: entries(a.evidence, `${path}.evidence`, 64, convertEvidence, 1),
    };
    if (attempt.evidence_kind === 'measured') {
      if (attempt.candidate_revision === null) fail(path, 'measured attempts require a candidate revision');
      if (!attempt.evidence.some((e) => e.sha256 !== null && e.location !== null)) fail(path, 'measured attempts require an evidence reference with both digest and location');
    }
    return attempt;
  }
  function convertEntry(raw, path) {
    const record = object(raw, path, ['task', 'decision', 'attempts']);
    const t = object(record.task, `${path}.task`, ['id', 'title', 'description', 'base_revision', 'requirements', 'acceptance_criteria', 'risk', 'review_on', 'deadline', 'budget', 'demo']);
    const d = object(record.decision, `${path}.decision`, ['status', 'reason']);
    const b = object(t.budget, `${path}.task.budget`, ['max_runtime_seconds', 'max_cost_micros', 'max_tokens']);
    const runtime = integer(b.max_runtime_seconds, `${path}.task.budget.max_runtime_seconds`, 86400);
    if (runtime < 1) fail(`${path}.task.budget.max_runtime_seconds`, 'expected 1–86400 seconds');
    const id = text(t.id, `${path}.task.id`, 80);
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(id)) fail(`${path}.task.id`, 'invalid task ID');
    const review = date(t.review_on, `${path}.task.review_on`);
    const deadline = date(t.deadline, `${path}.task.deadline`, true);
    if (deadline !== null && deadline < review) fail(`${path}.task.deadline`, 'must be on or after review_on');
    const task = {
      id,
      title: text(t.title, `${path}.task.title`, 200),
      description: text(t.description, `${path}.task.description`, 8192, true),
      base_revision: revision(t.base_revision, `${path}.task.base_revision`),
      requirements: entries(t.requirements, `${path}.task.requirements`, 64, (v, p) => text(v, p, 2048, true), 1),
      acceptance_criteria: entries(t.acceptance_criteria, `${path}.task.acceptance_criteria`, 64, (v, p) => text(v, p, 2048, true), 1),
      risk: oneOf(t.risk, riskLevels, `${path}.task.risk`),
      review_on: review,
      deadline,
      budget: {
        max_runtime_seconds: runtime,
        max_cost_micros: integer(b.max_cost_micros, `${path}.task.budget.max_cost_micros`, 1000000000000),
        max_tokens: integer(b.max_tokens, `${path}.task.budget.max_tokens`, 1000000000),
      },
      demo: bool(t.demo, `${path}.task.demo`),
    };
    const attempts = entries(record.attempts, `${path}.attempts`, MAX_ATTEMPTS, convertAttempt);
    if (!task.demo && attempts.some((a) => a.evidence_kind === 'demo')) fail(`${path}.attempts`, 'demo evidence may only be attached to a demo task');
    return {
      task,
      decision: { status: oneOf(d.status, Object.keys(statuses), `${path}.decision.status`), reason: text(d.reason, `${path}.decision.reason`, 4096, true) },
      attempts,
    };
  }
  function normalize(raw) {
    const r = object(raw, 'report', ['schema_version', 'generated_for', 'summary', 'tasks']);
    if (r.schema_version !== 1) fail('schema_version', 'unsupported report version; this viewer supports version 1');
    const forTarget = object(r.generated_for, 'generated_for', ['model', 'date', 'task_id']);
    const reportDate = date(forTarget.date, 'generated_for.date');
    const taskId = optionalText(forTarget.task_id, 'generated_for.task_id', 80);
    if (taskId !== null && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(taskId)) fail('generated_for.task_id', 'invalid task scope');
    const tasks = entries(r.tasks, 'tasks', MAX_TASKS, convertEntry);
    const ids = new Set();
    if (taskId !== null && (tasks.length !== 1 || tasks[0].task.id !== taskId)) fail('generated_for.task_id', 'scoped report must contain exactly the named task');
    for (const item of tasks) {
      if (ids.has(item.task.id)) fail('tasks', `duplicate task ID: ${item.task.id}`);
      ids.add(item.task.id);
      if (item.attempts.some((a) => new Date(a.recorded_at).toISOString().slice(0, 10) > reportDate)) fail('tasks', `attempt recorded after report date for ${item.task.id}`);
    }
    const summary = { total: tasks.length, ready: 0, retry: 0, waiting: 0, blocked: 0, review: 0, due: 0 };
    for (const item of tasks) summary[item.decision.status] += 1;
    object(r.summary, 'summary', Object.keys(summary));
    for (const [key, count] of Object.entries(summary)) {
      if (r.summary[key] !== count) fail(`summary.${key}`, `does not match the ${count} corresponding task records`);
    }
    return { schema_version: 1, generated_for: { model: model(forTarget.model, 'generated_for.model'), date: reportDate, task_id: taskId }, summary, tasks };
  }

  const statusGroup = (entry) => statuses[entry.decision.status].group;
  const hasDemoEvidence = (entry) => entry.task.demo || entry.attempts.some((a) => a.evidence_kind === 'demo');
  const statusChip = (entry) => create('span', `decision-pill ${statusGroup(entry)}`, statuses[entry.decision.status].label);
  const riskChip = (task) => create('span', `risk-pill ${task.risk}`, `${task.risk} risk`);
  const evidenceKind = (attempt, task) => {
    const kind = attempt.evidence_kind;
    const label = task.demo && kind !== 'demo' ? `${kind} · demo task` : kind === 'measured' ? 'Measured · recorded' : `${kind} evidence`;
    return create('span', `evidence-kind ${task.demo ? 'demo' : kind}`, label);
  };
  const outcomeChip = (attempt) => create('span', `outcome ${attempt.outcome}`, attempt.outcome);
  function appendFact(parent, label, value, cls = '') {
    const group = create('div', `fact${cls ? ` ${cls}` : ''}`);
    const dt = create('dt', '', label);
    const dd = create('dd', '', value);
    group.append(dt, dd); parent.append(group);
  }
  function fact(parent, label, value) { const div = create('div'); div.append(create('dt', '', label), create('dd', '', value)); parent.append(div); }

  function showNotice() {
    const notice = $('data-notice');
    const p = notice.querySelector('p');
    const demoTasks = report.tasks.filter((entry) => entry.task.demo).length;
    const actualDemoAttempts = report.tasks.filter((entry) => entry.task.demo).flatMap((entry) => entry.attempts).filter((a) => a.evidence_kind !== 'demo').length;
    let title, message;
    if (isSample) {
      title = 'Illustrative data.';
      message = ' The built-in sample does not measure or claim real model savings.';
    } else if (demoTasks > 0 && demoTasks === report.tasks.length) {
      title = actualDemoAttempts ? 'Synthetic tasks, recorded evidence.' : 'Illustrative data.';
      message = actualDemoAttempts
        ? ` All tasks are illustrative. ${actualDemoAttempts} measured or reported attempt${actualDemoAttempts === 1 ? ' retains its evidence label' : 's retain their evidence labels'}; this does not establish real-world model performance or savings.`
        : ' All tasks and attempt data are illustrative. No real model performance or savings are established.';
    } else if (demoTasks > 0) {
      title = 'Mixed provenance.';
      message = ` ${demoTasks} of ${report.tasks.length} tasks are illustrative. Each attempt retains its measured, reported or demo evidence label; do not infer real-world performance from synthetic tasks.`;
    } else {
      title = 'Imported report.';
      message = ' The viewer displays recorded decisions and evidence, not an independently verified or signed result.';
    }
    if (!isSample) message += ' Inspect the original artifacts before acting.';
    const overdue = report.tasks.filter((entry) => ((entry.task.risk === 'critical' || entry.task.risk === 'high') && entry.decision.status !== 'blocked') || (entry.decision.status === 'waiting' && entry.task.deadline && entry.task.deadline <= report.generated_for.date)).length;
    if (overdue) message += ` Warning: ${overdue} decision${overdue === 1 ? '' : 's'} conflict with the high-risk or deadline policy. Review immediately.`;
    notice.classList.toggle('neutral', demoTasks === 0 && !isSample && overdue === 0);
    p.replaceChildren(create('strong', '', title), document.createTextNode(message));
    set('source-kind', isSample ? 'Illustrative demo' : demoTasks ? 'Contains demo data' : 'Imported report');
    $('source-kind').classList.toggle('loaded', !isSample && !demoTasks);
  }
  function renderOverview() {
    const counts = { now: 0, wait: 0, review: 0, blocked: 0 };
    for (const item of report.tasks) counts[statusGroup(item)] += 1;
    for (const group of groups) document.querySelector(`[data-count="${group}"]`).textContent = formatNumber(counts[group]);
    set('summary-total', `${formatNumber(report.tasks.length)} tracked task${report.tasks.length === 1 ? '' : 's'}`);
    set('report-model', report.generated_for.model);
    set('report-date', formatDate(report.generated_for.date));
    $('report-scope-row').hidden = report.generated_for.task_id === null;
    set('report-scope', report.generated_for.task_id ?? 'All tasks');
    set('schema-version', `v${report.schema_version}`);
    showNotice();
    $('reset-sample').hidden = isSample;
  }
  function filtersActive() { return $('decision-filter').value !== 'all' || $('risk-filter').value !== 'all' || $('data-filter').value !== 'all' || $('search').value.trim() !== ''; }
  function applyFilters(resetLimit = true) {
    if (resetLimit) visibleLimit = PAGE_SIZE;
    const group = $('decision-filter').value;
    const risk = $('risk-filter').value;
    const data = $('data-filter').value;
    const search = $('search').value.trim().toLocaleLowerCase('en');
    filtered = report.tasks.filter((item) => (
      (group === 'all' || statusGroup(item) === group) &&
      (risk === 'all' || item.task.risk === risk) &&
      (data === 'all' || (data === 'demo' ? hasDemoEvidence(item) : !hasDemoEvidence(item))) &&
      (!search || [item.task.id, item.task.title, item.task.description, item.decision.reason].join(' ').toLocaleLowerCase('en').includes(search))
    ));
    // Preserve selection only when it remains visible after filtering/paging.
    if (!isSample) filtered.sort((a, b) => {
      const urgent = (item) => item.task.risk === 'critical' || item.task.risk === 'high' || (item.task.deadline !== null && item.task.deadline <= report.generated_for.date);
      return Number(urgent(b)) - Number(urgent(a)) || a.task.id.localeCompare(b.task.id, 'en');
    });
    const visible = filtered.slice(0, visibleLimit);
    if (!visible.some((item) => item.task.id === selectedId)) selectedId = visible[0]?.task.id ?? null;
    for (const button of document.querySelectorAll('.metric')) button.setAttribute('aria-pressed', String(button.dataset.group === group));
    $('clear-filters').hidden = !filtersActive();
    set('queue-count', `${formatNumber(filtered.length)} task${filtered.length === 1 ? '' : 's'}`);
    renderTaskList(); renderDetail();
  }
  function renderTaskList() {
    const fragment = document.createDocumentFragment();
    const visible = filtered.slice(0, visibleLimit);
    for (const entry of visible) {
      const row = $('task-row-template').content.cloneNode(true);
      const btn = row.querySelector('button');
      btn.dataset.id = entry.task.id;
      btn.setAttribute('aria-pressed', String(selectedId === entry.task.id));
      row.querySelector('.row-id').textContent = entry.task.id;
      row.querySelector('.row-provenance').textContent = entry.task.demo ? 'Demo task' : (hasDemoEvidence(entry) ? 'Demo evidence' : '');
      row.querySelector('.row-title').textContent = entry.task.title;
      row.querySelector('.row-reason').textContent = entry.decision.reason;
      row.querySelector('.decision-pill').replaceWith(statusChip(entry));
      row.querySelector('.risk-pill').replaceWith(riskChip(entry.task));
      btn.addEventListener('click', () => choose(entry.task.id));
      fragment.append(row);
    }
    $('task-list').replaceChildren(fragment);
    $('empty-list').hidden = filtered.length !== 0;
    $('pagination').hidden = filtered.length <= PAGE_SIZE;
    $('show-more').hidden = visible.length >= filtered.length;
    set('visible-count', `Showing ${formatNumber(visible.length)} of ${formatNumber(filtered.length)}`);
  }
  function choose(id) {
    selectedId = id;
    for (const row of $('task-list').querySelectorAll('.task-row')) row.setAttribute('aria-pressed', String(row.dataset.id === id));
    renderDetail();
    if (window.matchMedia('(max-width: 920px)').matches) {
      $('detail-panel').focus({ preventScroll: true });
      $('detail-panel').scrollIntoView({ block: 'start', behavior: 'auto' });
    }
  }
  function listSection(parent, heading, lines, emptyText) {
    const section = create('section', 'detail-section');
    section.append(create('h3', '', heading));
    if (!lines.length) section.append(create('p', 'small', emptyText));
    else {
      const list = create('ul', 'requirement-list');
      for (const line of lines) list.append(create('li', '', line));
      section.append(list);
    }
    parent.append(section);
  }
  function comparisonCard(attempt, entry) {
    const card = create('div', 'compare-card');
    const top = create('div', 'compare-card-top');
    top.append(create('span', 'model-name', attempt.model), outcomeChip(attempt));
    const dl = create('dl');
    fact(dl, 'Time', formatMilliseconds(attempt.duration_ms));
    fact(dl, 'Cost', formatCost(attempt.cost_micros));
    fact(dl, 'Tokens', formatNumber(attempt.tokens));
    card.append(top, evidenceKind(attempt, entry.task), dl);
    return card;
  }
  function attemptsSection(parent, entry) {
    const section = create('section', 'detail-section');
    section.append(create('h3', '', `Attempt history · ${formatNumber(entry.attempts.length)}`));
    if (!entry.attempts.length) {
      section.append(create('p', 'small', 'No attempts have been recorded. A fresh attempt is not a guarantee of success.'));
      parent.append(section); return;
    }
    const attempts = [...entry.attempts].sort((a, b) => Date.parse(b.recorded_at) - Date.parse(a.recorded_at));
    if (attempts.length >= 2) {
      const box = create('div', 'comparison');
      box.append(create('h4', '', 'Latest two recorded attempts'));
      const grid = create('div', 'comparison-grid');
      grid.append(comparisonCard(attempts[1], entry), comparisonCard(attempts[0], entry));
      box.append(grid, create('p', 'comparison-caption', 'Observed or reported values as supplied. This comparison does not attribute changes to the model or calculate a return on waiting.'));
      section.append(box);
    }
    const timeline = create('div', 'timeline');
    // Large reports remain usable: show the most recent eight attempts initially.
    let limit = 8;
    const renderAttempts = () => {
      const fragment = document.createDocumentFragment();
      for (const attempt of attempts.slice(0, limit)) {
        const article = create('article', 'attempt');
        const header = create('div', 'attempt-head');
        header.append(create('strong', '', attempt.model), outcomeChip(attempt), evidenceKind(attempt, entry.task));
        article.append(header, create('p', 'attempt-date', formatTimestamp(attempt.recorded_at)));
        if (attempt.candidate_revision) article.append(create('p', 'mono attempt-candidate', 'Candidate revision: ' + attempt.candidate_revision));
        if (attempt.summary) article.append(create('p', 'attempt-summary', attempt.summary));
        if (attempt.evidence_kind === 'measured') article.append(create('p', 'attempt-summary', 'Measured command execution only; this is not independent validation of the task or proof that a model solved it.'));
        const dl = create('dl', 'attempt-metrics');
        fact(dl, 'Time', formatMilliseconds(attempt.duration_ms)); fact(dl, 'Cost', formatCost(attempt.cost_micros)); fact(dl, 'Tokens', formatNumber(attempt.tokens));
        article.append(dl);
        if (attempt.evidence.length) {
          const details = create('details', 'evidence-details');
          details.append(create('summary', '', `Recorded evidence · ${formatNumber(attempt.evidence.length)}`));
          const list = create('ul', 'evidence-list');
          for (const e of attempt.evidence) {
            const li = create('li');
            li.append(create('strong', '', e.name));
            if (e.location) li.append(create('p', '', `Location: ${e.location}`));
            if (e.sha256) {
              const p = create('p', '', 'SHA-256: '); p.append(create('code', '', e.sha256)); li.append(p);
            } else li.append(create('p', '', 'No digest recorded.'));
            list.append(li);
          }
          details.append(list); article.append(details);
        }
        fragment.append(article);
      }
      timeline.replaceChildren(fragment);
      more.hidden = limit >= attempts.length;
    };
    const more = create('button', 'button button-secondary', 'Show older attempts'); more.type = 'button';
    more.addEventListener('click', () => { limit += 8; renderAttempts(); if (more.hidden) timeline.lastElementChild?.querySelector('summary')?.focus(); });
    section.append(timeline, more); renderAttempts(); parent.append(section);
  }
  function renderDetail() {
    const entry = filtered.find((item) => item.task.id === selectedId);
    const target = $('task-detail');
    if (!entry) { target.replaceChildren(create('p', 'detail-empty', 'Select a matching task to inspect its requirements, history and evidence.')); return; }
    const { task } = entry;
    const inner = create('div', 'detail-inner');
    const back = create('button', 'button button-secondary back-to-list', '← Back to tasks'); back.type = 'button';
    back.addEventListener('click', () => {
      const selected = [...$('task-list').querySelectorAll('.task-row')].find((row) => row.dataset.id === selectedId);
      if (selected) { selected.focus({ preventScroll: true }); selected.scrollIntoView({ block: 'center', behavior: 'auto' }); }
      else $('search').focus();
    });
    const badges = create('div', 'detail-badges');
    badges.append(create('span', 'mono', task.id), statusChip(entry), riskChip(task));
    if (task.demo) badges.append(create('span', 'detail-provenance', 'Illustrative task'));
    else if (hasDemoEvidence(entry)) badges.append(create('span', 'detail-provenance', 'Contains demo evidence'));
    inner.append(back, badges, create('h3', 'detail-title', task.title));
    if (task.description) inner.append(create('p', 'task-description', task.description));
    const decisionBox = create('div', `decision-box ${statusGroup(entry)}`);
    decisionBox.append(create('span', 'decision-label', 'Recorded decision · ' + statuses[entry.decision.status].label), create('p', '', entry.decision.reason));
    inner.append(decisionBox);
    const facts = create('dl', 'fact-grid');
    appendFact(facts, task.demo ? 'Example base revision' : 'Frozen base revision', task.base_revision);
    appendFact(facts, 'Review date', formatDate(task.review_on));
    appendFact(facts, 'Deadline', formatDate(task.deadline));
    appendFact(facts, 'Provenance', task.demo ? 'Illustrative task' : 'Imported task record');
    inner.append(facts);
    listSection(inner, 'Acceptance criteria', task.acceptance_criteria, 'No acceptance criteria recorded.');
    listSection(inner, 'Requirements', task.requirements, 'No requirements recorded.');
    const budgetSection = create('section', 'detail-section');
    budgetSection.append(create('h3', '', 'Attempt budget')); const budget = create('dl', 'budget-list');
    appendFact(budget, 'Max time', formatSeconds(task.budget.max_runtime_seconds));
    appendFact(budget, 'Max cost', task.budget.max_cost_micros === null ? 'Not set' : formatCost(task.budget.max_cost_micros));
    appendFact(budget, 'Max tokens', task.budget.max_tokens === null ? 'Not set' : formatNumber(task.budget.max_tokens));
    budgetSection.append(budget); inner.append(budgetSection);
    attemptsSection(inner, entry);
    target.replaceChildren(inner);
  }
  function clearFilters() {
    $('search').value = '';
    for (const id of ['decision-filter', 'risk-filter', 'data-filter']) $(id).value = 'all';
  }
  function loadReport(raw, source, sample) {
    const validReport = normalize(raw);
    report = validReport;
    isSample = sample;
    selectedId = null;
    visibleLimit = PAGE_SIZE;
    clearFilters();
    $('import-error').hidden = true;
    set('report-source', source);
    renderOverview(); applyFilters();
  }
  function error(message) { $('import-error').textContent = message; $('import-error').hidden = false; }

  // Import is explicitly user initiated. No report is sent or stored remotely.
  $('import-report').addEventListener('click', () => $('report-file').click());
  $('report-file').addEventListener('change', async (event) => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    const generation = ++importGeneration;
    try {
      if (file.size > MAX_FILE_BYTES) throw new Error('report exceeds the 32 MiB viewer limit');
      const contents = await file.text();
      if (generation !== importGeneration) return;
      const raw = JSON.parse(contents.replace(/^\uFEFF/, ''));
      loadReport(raw, file.name, false);
    } catch (err) {
      if (generation === importGeneration) error(`Could not open this report. The current view is unchanged. ${err.message}`);
    }
  });
  $('reset-sample').addEventListener('click', () => { importGeneration++; loadReport(window.WAKEQUEUE_SAMPLE, 'Built-in sample', true); $('import-report').focus(); });
  for (const button of document.querySelectorAll('.metric')) button.addEventListener('click', () => {
    const group = button.dataset.group;
    $('decision-filter').value = $('decision-filter').value === group ? 'all' : group;
    applyFilters();
  });
  $('search').addEventListener('input', () => applyFilters());
  for (const id of ['decision-filter', 'risk-filter', 'data-filter']) $(id).addEventListener('change', () => applyFilters());
  $('clear-filters').addEventListener('click', () => { clearFilters(); applyFilters(); $('search').focus(); });
  $('show-more').addEventListener('click', () => {
    const previousLimit = visibleLimit;
    visibleLimit += PAGE_SIZE; applyFilters(false);
    $('task-list').querySelectorAll('.task-row')[previousLimit]?.focus();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === '/' && !event.ctrlKey && !event.altKey && !event.metaKey && !(event.target instanceof Element && event.target.matches('input, textarea, select, [contenteditable]'))) { event.preventDefault(); $('search').focus(); }
  });
  try { loadReport(window.WAKEQUEUE_SAMPLE, 'Built-in sample', true); }
  catch (err) { error(`The built-in sample is invalid. ${err.message}`); }
})();
