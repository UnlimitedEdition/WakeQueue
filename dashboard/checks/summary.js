/* Strict local import boundary for the CLI's sanitized CheckSummary. */
(function (root) {
  'use strict';

  const MAX_BYTES = 16 * 1024;
  const MAX_COUNT = 1000;
  const COUNT_FIELDS = Object.freeze([
    'expected_count', 'required_count', 'result_count', 'missing_required', 'skips',
  ]);
  const VERDICTS = Object.freeze(['pass', 'fail', 'indeterminate', 'not_run', 'blocked']);
  const FIELDS = Object.freeze([
    ...COUNT_FIELDS, 'declared_verdict', 'verification', 'gate',
  ]);

  class SummaryError extends Error {}

  function checkByteLength(byteLength) {
    if (byteLength > MAX_BYTES) {
      throw new SummaryError('The summary exceeds the 16 KiB import limit.');
    }
  }

  // JSON.parse permits duplicate object members. The accepted document is flat
  // and contains only scalar values. After parsing, count all member separators
  // outside JSON strings; this also rejects a nested or duplicate member that
  // might otherwise have been overwritten by a later valid member.
  function inspectMemberSyntax(text) {
    let count = 0;
    let unsignedIntegers = true;
    let inString = false;
    let escaped = false;
    for (let index = 0; index < text.length; index += 1) {
      const symbol = text[index];
      if (inString) {
        if (escaped) {
          escaped = false;
        } else if (symbol === '\\') {
          escaped = true;
        } else if (symbol === '"') {
          inString = false;
        }
      } else if (symbol === '"') {
        inString = true;
      } else if (symbol === ':') {
        count += 1;
        // Check the original token, not the rounded JavaScript Number. JSON
        // emitted by the CLI contains unsigned integer literals for counts.
        const remainder = text.slice(index + 1).trimStart();
        if (/^[-0-9]/.test(remainder) && !/^(?:0|[1-9][0-9]*)(?=[\t\n\r ]*[,}])/.test(remainder)) {
          unsignedIntegers = false;
        }
      }
    }
    return { count, unsignedIntegers };
  }

  function parseSummaryText(text) {
    if (typeof text !== 'string') {
      throw new SummaryError('The summary must be UTF-8 JSON text.');
    }
    checkByteLength(text.length);
    checkByteLength(new TextEncoder().encode(text).byteLength);
    let value;
    try {
      value = JSON.parse(text);
    } catch {
      // Never surface parser snippets: the rejected file may contain private data.
      throw new SummaryError('The selected file is not valid JSON.');
    }
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      throw new SummaryError('A CheckSummary JSON object is required.');
    }
    const keys = Object.keys(value);
    const syntax = inspectMemberSyntax(text);
    if (
      keys.length !== FIELDS.length ||
      !FIELDS.every((key) => Object.hasOwn(value, key)) ||
      syntax.count !== FIELDS.length
    ) {
      throw new SummaryError('The file must contain exactly the eight CheckSummary fields, without duplicates.');
    }
    if (!syntax.unsignedIntegers) {
      throw new SummaryError('Check counts must be unsigned integer literals.');
    }
    for (const key of COUNT_FIELDS) {
      if (!Number.isSafeInteger(value[key]) || value[key] < 0 || value[key] > MAX_COUNT) {
        throw new SummaryError('Check counts must be integers from 0 to 1000.');
      }
    }
    if (
      value.expected_count === 0 ||
      value.missing_required > value.required_count ||
      value.required_count > value.expected_count ||
      value.result_count > value.expected_count ||
      value.skips > value.result_count ||
      value.required_count - value.missing_required > value.result_count ||
      value.missing_required > value.expected_count - value.result_count
    ) {
      throw new SummaryError('The check counts are inconsistent.');
    }
    if (!VERDICTS.includes(value.declared_verdict)) {
      throw new SummaryError('The declared verdict is not recognized.');
    }
    // Reject claims with counts that the CLI could not have emitted. Even
    // a consistent pass is only a declaration, not observation of execution.
    const remainingResults = value.result_count - value.skips;
    if (
      (value.result_count === 0 && value.declared_verdict !== 'not_run') ||
      (value.declared_verdict === 'not_run' && remainingResults !== 0) ||
      ((value.declared_verdict === 'fail' || value.declared_verdict === 'blocked') && remainingResults === 0) ||
      (value.declared_verdict === 'pass' && (
        value.required_count === 0 || value.missing_required !== 0 || remainingResults < value.required_count
      ))
    ) {
      throw new SummaryError('The declared verdict is inconsistent with the counts.');
    }
    if (value.verification !== 'unverified_import' || value.gate !== 'indeterminate') {
      throw new SummaryError('An imported summary must remain unverified with an indeterminate gate.');
    }

    // Reconstruct an allowlisted scalar record rather than retaining parsed input.
    return Object.freeze({
      expected_count: value.expected_count,
      required_count: value.required_count,
      result_count: value.result_count,
      missing_required: value.missing_required,
      skips: value.skips,
      declared_verdict: value.declared_verdict,
      verification: 'unverified_import',
      gate: 'indeterminate',
    });
  }

  function parseSummaryBytes(bytes) {
    if (!(bytes instanceof ArrayBuffer) && !ArrayBuffer.isView(bytes)) {
      throw new SummaryError('The summary must be a local UTF-8 file.');
    }
    checkByteLength(bytes.byteLength);
    let text;
    try {
      text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    } catch {
      throw new SummaryError('The selected file is not valid UTF-8.');
    }
    return parseSummaryText(text);
  }

  const api = Object.freeze({ MAX_BYTES, SummaryError, parseSummaryText, parseSummaryBytes });
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  } else {
    root.WakeQueueCheckSummary = api;
  }
}(globalThis));
