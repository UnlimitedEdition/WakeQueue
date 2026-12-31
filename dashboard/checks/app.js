/* File-only import. No network, storage, execution or evidence navigation. */
(function () {
  'use strict';
  const { MAX_BYTES, SummaryError, parseSummaryBytes } = globalThis.WakeQueueCheckSummary;
  const find = (id) => document.getElementById(id);
  const input = find('summary-file');
  const importButton = find('import-button');
  const clearButton = find('clear-button');
  const summaryPanel = find('summary');
  const status = find('import-status');
  const errorDisplay = find('import-error');
  const fieldElements = Object.freeze({
    expected_count: find('expected-count'),
    required_count: find('required-count'),
    result_count: find('result-count'),
    missing_required: find('missing-required'),
    skips: find('skips'),
    declared_verdict: find('declared-verdict'),
  });
  let generation = 0;

  function resetDisplay(message, canClear) {
    summaryPanel.hidden = true;
    for (const element of Object.values(fieldElements)) {
      element.textContent = '—';
    }
    status.textContent = message;
    errorDisplay.textContent = '';
    errorDisplay.hidden = true;
    clearButton.disabled = !canClear;
  }

  function showSummary(summary) {
    for (const [key, element] of Object.entries(fieldElements)) {
      element.textContent = String(summary[key]);
    }
    // Verification and gate are constants in the static page, independent of
    // every input value. Passing claims never become a verified UI state.
    summaryPanel.hidden = false;
    status.textContent = 'Summary imported. Verification remains unverified; gate remains indeterminate.';
    clearButton.disabled = false;
  }

  function showError(message) {
    resetDisplay('No summary loaded.', true);
    errorDisplay.textContent = message;
    errorDisplay.hidden = false;
  }

  importButton.addEventListener('click', () => input.click());
  clearButton.addEventListener('click', () => {
    generation += 1; // Ignore any in-flight file read after clearing.
    input.value = '';
    resetDisplay('No summary loaded.', false);
    importButton.focus();
  });

  input.addEventListener('change', async () => {
    const file = input.files && input.files[0];
    input.value = ''; // Permit selecting the same file again.
    if (!file) return;
    const request = ++generation;
    resetDisplay('Reading local summary…', true);
    try {
      if (file.size > MAX_BYTES) {
        throw new SummaryError('The summary exceeds the 16 KiB import limit.');
      }
      const bytes = await file.arrayBuffer();
      if (request !== generation) return;
      showSummary(parseSummaryBytes(bytes));
    } catch (error) {
      if (request !== generation) return;
      showError(error instanceof SummaryError ? error.message : 'The selected file could not be read.');
    }
  });
}());
