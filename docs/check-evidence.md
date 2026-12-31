# Check evidence (development preview)

The import-only command deals with a **new independent report format**, not the
task queue's attempt or review report. It accepts a single local JSON file:

```sh
wakequeue check --input examples/check-run.json > check-summary.json
```

The supplied example is illustrative; its reported-pass declaration is not an
actual application measurement. The global queue option is ignored by the
check command: it does not read or modify the queue.

The CLI returns only fixed counts and enumerated statuses. Exit code 0 means
the document was successfully read and summarized. **It never means the
application passed.** Exit 1 means the import was rejected. The assertion
`verification: "unverified_import"` and release `gate: "indeterminate"` are
mandatory regardless of what an external producer claimed. No adapter is
started, no queue entry is written and no network request is issued explicitly by this
command. Select a local filesystem file; operating-system access to a mapped
network drive or remotely mounted filesystem can itself cause network traffic.

[Check run schema](../schemas/check-run.schema.json) documents the bounded
wire format. Structural validation also enforces invariants that JSON Schema
does not express, including unique and known case IDs, consistent statuses,
and exact identifiers/digests. The upper input limit is 1 MiB and each case
list may contain at most 1,000 entries. Input files must be regular files;
choose only files you intended to examine. This is not a sandbox or a
general filesystem confinement system. Explicit Windows UNC, device and
verbatim paths and final reparse points are rejected; parent links or mapped
filesystems are not guaranteed to be confined.

An expected case set is nonempty. Missing required cases, a report with zero
results, stale or insufficient evidence claims, or inconsistent claims cannot
turn a declared outcome green. The count of missing required cases includes
only absent result IDs; explicit not-run or not-applicable results add to
the skip count. Optional absent or inapplicable cases can remain out of the
required set, but a failing optional case is still visible in declared
evaluation. Read the summary alongside the original private report;
the summary's intentionally aggregated data does not contain case names,
paths, identifiers, input digests or raw details.

`declared_verdict` summarizes claims under the contract using declared
evidence status. The importer does not verify claims of measurement, origin
or validity. Use a future independently verified runner for a true pass
decision; there is no promotion operation in this preview.

For the local visual view, open `dashboard/checks/index.html` and select the
summary JSON, not raw producer evidence. The viewer does not authenticate the
producer or independently execute any test. Do not use it to establish proof
of a passing system.

See [ADR 0001](decisions/0001-import-only-check-evidence.md), the
[development program](development-plan.md), and the
[security model](security-model.md).
