# Review desk

A dependency-free, offline viewer for WakeQueue v1 reports. Open `dashboard/index.html` directly from the repository checkout, or serve the repository root with any static file server and open `/dashboard/`. Keep the sibling `assets/` directory with the dashboard.

- **Now** groups ready, retry and due. **Wait** shows waiting decisions. **Ready for review** and **Blocked** preserve the corresponding CLI decisions.
- Click a summary card or use the decision, risk and provenance filters. Search by task ID, title, description or decision reason. On smaller screens, select a task to jump to its details and use Back to tasks to return.
- Press `/` to focus search.
- Inspect exact task metadata, requirements, acceptance criteria, budgets, chronological attempt records and evidence references. The comparison displays the latest two attempts as recorded, not an estimate of model improvement or savings.
- Select **Import report** and choose JSON produced by `wakequeue report`. A task-scoped report states that scope. The viewer validates v1 structure, bounded input, report date, counts, IDs and provenance requirements. Imports do not execute commands, follow evidence locations or authenticate evidence. They stay in memory until the page is closed or reloaded.
- The built-in sample is illustrative. A measured command on a synthetic task remains a measured command on a synthetic task; it is not evidence of real-world model performance.
- Import limits: 32 MiB, up to 10,000 tasks and 1,000 attempts per task. Large lists and older attempts are paginated. The viewer makes no network requests.

## Regenerate the built-in sample

From the repository root:

```sh
cargo run -- --queue dashboard/sample-queue.json report --model example-b --date 2026-12-31 --out dashboard/sample-report.json
node dashboard/generate-sample.cjs
```

The JSON records are illustrative, not measurements. This generation uses the same decision policy as the CLI. The JavaScript data file makes the initial view available even on `file://`.

## Browser checks

The viewer has no runtime dependencies. Browser checks optionally use Playwright and Chromium:

```sh
npm install --no-save --no-package-lock --prefix dashboard playwright@1.62.1
npx --prefix dashboard playwright install chromium
node --test dashboard/tests/browser.test.cjs
```

Set `WQ_CHROMIUM_PATH` to a local Chromium executable to use it instead of the Playwright-managed browser. Tests cover the actual disk entrypoint, filters, import validation and optional fields, task scopes, provenance, pagination, evidence references as inert text, keyboard navigation and widths from 320 to 3840 pixels.

A passing browser check is not a WCAG certification or proof of physical-device behavior.
