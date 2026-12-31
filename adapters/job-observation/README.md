# Scheduled-job observation (preparatory evaluator)

Scope: partial WakeQueue roadmap **95**, comparison of a finite, explicitly
supplied expected-occurrence plan and explicitly supplied synthetic run
observations. Python 3.10+ standard library. No actual scheduler, cron, task
execution, clock reading, automation, log discovery, database, service,
network, or existing project access is used. This is a reference report
on declarations, **not** evidence that any real job ran or failed.

```sh
python3 -B job_check.py < fixtures/complete-24-23.json
python3 -B job_check.py < fixtures/gap-24-23.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means the manifest was evaluated (including declared issues and
indeterminate results), not operational success. Exit 1 means invalid or
unreadable manifest; exit 2 means unsupported arguments. No report is saved
or transmitted by the checker. It reads one bounded stdin stream; provide
only a local synthetic fixture. The report says `verification:
offline_unverified_input` in every outcome.

## Explicit v1 manifest

See `fixtures/complete-24-23.json`. The manifest has exactly `schema_version`,
`plan` and `capture`. Timestamps use `YYYY-MM-DDTHH:MM:SSZ` with UTC seconds,
valid calendar dates, years 1900–2199, no offset guessing, wall-clock defaults,
leap seconds or recurrence inference. Generate any expected occurrence list
independently; the tool does not generate recurrence rules.

`plan`: explicit `window_start_utc` inclusive, `window_end_utc` exclusive,
and nonempty unique-ID `occurrences`. Each occurrence has `id`,
`scheduled_utc`, and `start_deadline_exclusive_utc`: expected starts belong to
`[scheduled, deadline)`, wholly within the plan window. A zero-length,
out-of-window or inverted expected interval invalidates the manifest.
Multiple expected IDs at the same scheduled time may represent different
jobs; the tool does not guess they are duplicate jobs.

`capture`: `state` = `provided`, `unavailable`, or `not_run`; `intervals` and
`records` are explicit lists. An unavailable/not-run capture must have no
intervals or records. For provided capture:

- Each interval specifies `start_utc`, `end_utc` and `completeness` (`complete`
  or `incomplete`). These intervals are half-open and within the plan window,
  and represent the producer's **declared completeness of collecting START
  records**, not all side effects or terminal observations. They must not
  overlap. Adjacent complete intervals can jointly cover an expected start
  window; even a one-second gap or incomplete segment prevents a declared
  completeness conclusion for that window. Missing intervals do not mean
  zero starts. Complete intervals themselves are unverified producer claims.
- Each run record declares `run_id`, `occurrence_id`, `scheduled_utc`,
  `started_utc`, nullable `ended_utc`, and `status` (`succeeded`, `failed`,
  `running`, `cancelled`). Only `running` has null end time; terminal end cannot
  precede start. Terminal time is a supplied declaration, possibly later than
  the start coverage window, not proof of an as-of observation or actual
  execution outcome. A record's start must be in a declared capture interval
  and the plan window to be used. An incomplete interval can still contain
  a positive observation. IDs are exact bounded tokens, never file paths.
  Match the declared occurrence ID **and scheduled UTC timestamp**; don't
  infer a match merely from temporal proximity or successful status.

## Outcome interpretation

Each expected occurrence gets one fixed status:

- `missed`: no correlated record and the expected start window is fully
  covered by claimed-complete capture. This is a **declared** omission only;
  authenticity and actual job execution were not independently established.
- `not_observed`: no record available and complete start coverage is not
  established for that occurrence. A gap or truncated/incomplete interval is
  not evidence of a miss.
- `unknown`: unavailable or not-run capture, or contradictory records for
  that occurrence (e.g. wrong scheduled identity, conflicting repeated run ID,
  or a record outside captured time). Positively correlated sibling records
  remain visible even if an ambiguity prevents an occurrence conclusion.
- `observed_succeeded`, `observed_failed`, `observed_running`, or
  `observed_cancelled`: one correlated distinct run ID with its declared
  status. Failure/cancellation is an observed terminal issue, **not absence**.
  Running is an observed start with pending terminal outcome (partial).
- `multiple_observed_runs`: multiple distinct, correlated run IDs for the
  same occurrence. This is a repeated-run review candidate (not authenticated
  proof of actual duplicate executions). The individual statuses remain visible.

An observed early or late start in the captured plan interval is still a
recorded run, but `within_start_window=false` and
`observed_start_outside_expected_window` indicate the timing discrepancy;
it is not silently labeled missed or on-time. The exclusive deadline excludes
a start at precisely the deadline. Repeated IDENTICAL records of one run ID
are counted as `repeated_identical_run_record`: one observed run, not proof
of duplicate execution. Conflicting records for the same run ID produce
`conflicting_run_id` and indeterminate correlation, rather than choosing a
status or counting both executions. An in-capture record for an ID not in
the plan is `unexpected_occurrence_record` (plan mismatch, not a conclusion
that an unauthorized job ran). Out-of-capture/plan starts or wrong scheduled
identity are contradictory observations; they do not fill a missing record.
Other independent occurrence windows continue to be compared under the
supplied declaration, while the aggregate remains partial when any unknown
is present.

`evaluation=complete` refers to declared start coverage and absence of
unresolved record relationships/pending terminal outcomes for the expected
set. Other scopes are not inferred. `verdict=issues_detected` preserves a
known declared omission, failed/cancelled or late/early run, repeated record,
multiple run IDs or unexpected occurrence, even if another occurrence is
unknown. Otherwise partial scope yields `indeterminate`. A complete,
nonconflicting report can say `no_declared_issues`, never verified safe or
operationally healthy. The report has fixed status counts, occurrence/run
ordinals and reason codes, not a success percentage of a real system.

## Synthetic controls, evidence and limits

`fixture_builder.py` constructs a fixed UTC day with 24 expected starts,
one per hour, and 23 fictional observations (ordinal 8 omitted). It never
invokes or reads the evaluator. In `complete-24-23.json` there is one
claimed miss. In `gap-24-23.json` the corresponding interval is missing and
that same occurrence is not observed instead. Other synthetic fixtures
exercise reported failure/cancellation/duplicate log record/distinct-run
behaviors (also via unit tests), unavailable capture and a start exactly at
the exclusive deadline. Tests include conflicting duplicate run IDs,
missing or malformed evidence, gaps, running/terminal statuses, out-of-window
records, invalid timestamp, limits and privacy canaries.

Bounded JSON: 2 MiB UTF-8 input, 24 nesting levels, 100,000 values, at most
1,000 expected IDs, 1,000 coverage intervals and 5,000 records, integer
literals at most 20 digits pre-conversion. Floats, nonfinite numbers,
duplicate object keys and unknown structural fields are rejected. No raw
expected/run IDs, UTC times, log content, paths or diagnostic input are
emitted. Occurrence and record ordinals are one-based positions in the
private manifest, not durable global IDs. Counts/ordinals can still convey
organizational information; review before sharing. All detail arrays are
bounded by the allowed occurrence/record counts. Keep input and plan privately
for reproducibility; the summary is not an authenticated producer artifact.

This is a standalone preparatory format, not a native CheckRun or verified
release gate. Remaining work includes an independently authorized collector,
proof of capture completeness, real application correlation/identity and
clock synchronization, real job scheduling/retry semantics, exactly-once
execution and side-effect verification, monitoring and notification delivery.
Neither incomplete records nor a fully matching synthetic fixture establish
production reliability. Do not connect to production as part of this evaluator.
