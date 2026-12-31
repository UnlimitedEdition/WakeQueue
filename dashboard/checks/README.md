# Check-summary inspector

The offline page at [index.html](index.html) accepts the sanitized JSON output
of the import-only WakeQueue check command. Keep this directory with the
review desk. To generate a summary from a synthetic fixture in the repository:

```sh
wakequeue check --input tests/check-conformance/cases/missing-required.json > check-summary.json
```

Open `dashboard/checks/index.html` locally, choose **Choose summary**, and
select the resulting JSON. Do not import the producer's raw CheckRun report;
it is a different format. Exit 0 from `wakequeue check` means successful
import, not that the product passed.

## Trust and validation

The viewer accepts an exact, flat eight-field CheckSummary. The input limit is
16 KiB of UTF-8 JSON. It rejects duplicate members, unrecognized fields,
unknown verdicts, non-integer count literals, counts outside their allowed
bounds, and impossible count/verdict combinations. The expected count is
1–1000; other counts are 0–1000. Missing required results are absent result
IDs, while skips include explicitly not-run and not-applicable cases.

Even a structurally consistent `declared_verdict: "pass"` remains an
unverified declaration. The verification status is always
`unverified_import`; the gate is always `indeterminate`. The counts alone
cannot establish whether every test was actually executed or which result
applies to a given requirement. The viewer never promotes claimed evidence,
permits a release, or independently verifies the producer.

Only the allowed scalar fields are displayed. The viewer does not read
evidence locations, execute a check, display a selected filename, retain raw
logs, or use application storage. Import errors use fixed messages; a rejected
or cleared import hides and resets the preceding counts. The page itself uses
only local scripts and styles, with a restrictive Content Security Policy and
no application-initiated network requests. Select local files; an
operating-system file chooser may itself access mapped or network filesystems.

## Checks

No runtime dependencies or hosted workflows are required. From the repository
root, run the parser and controller tests:

```sh
node --test dashboard/checks/tests/summary.test.cjs dashboard/checks/tests/controller.test.cjs
```

Check compatibility against the frozen conformance corpus and a locally
compiled CLI:

```sh
cargo build
WQ_CLI_PATH=target/debug/wakequeue node --test dashboard/checks/tests/cli-compat.test.cjs
```

The second test uses an explicitly selected, trusted local binary. It checks
actual CLI outputs for file-backed successful cases; generated input recipes
are checked by the separate conformance runner, and their expected summaries
are also checked by the viewer test. Without `WQ_CLI_PATH`, the actual-CLI test
is skipped, not passed.

The real-browser suite optionally requires Playwright 1.62.1 and a local
Chromium executable:

```sh
WQ_CHROMIUM_PATH=/path/to/chromium node --test dashboard/checks/tests/browser.test.cjs
```

It opens the actual local page, checks all five verdict declarations, rejects
unsafe inputs, exercises keyboard file selection and clearing, and measures
11 viewport widths from 320 to 3840 CSS pixels. It also observes browser
runtime errors and external page requests. The source does not assume the
presence of a browser installation. Passing these checks is not a WCAG
certification, native-device validation, or proof that an imported test passed.
