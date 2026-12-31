# Synthetic calendar reference (preparatory evaluator)

Scope: partial WakeQueue roadmap **96**, declared recurrence/calendar-rule
arithmetic. Python 3.10+ standard library using only already-available local
`zoneinfo` data. This tool computes a comparison, not an actual scheduling
operation. It does not read the current clock, start timers, run cron, create
jobs, send reminders, execute application code, connect to any service, fetch
timezone data or make filesystem changes. The test fixture declares all date,
recurrence, DST and invalid-date policies. These are fictional rules, not
assumptions about employment calendars, tax periods, national holidays,
billing deadlines, or business-hour policies.

```sh
python3 -B calendar_check.py < fixtures/known-cases.json
python3 -B calendar_check.py < fixtures/wrong-expected.json
python3 -B -m unittest discover -s tests -v
```

The historical 2024 DST examples require local `Europe/Belgrade`,
`America/New_York` and `UTC` ZoneInfo data. If a requested zone is not locally
available, that case is `blocked` with `timezone_data_unavailable`; there is
no runtime fallback, download, or conversion using a guessed offset. Some
Windows Python installations have no local IANA data, including the `UTC`
ZoneInfo file. The unit suite probes the three required zone names locally
and explicitly skips tests/subtests whose named-zone assertions cannot be
checked, including the complete real-zone fixture. UTC-only arithmetic is
still checked using the built-in `datetime.timezone.utc` reference in tests
if the `UTC` ZoneInfo file itself is absent. This test-only substitution is
not a runtime fallback or evidence of real timezone data; separate tests
always check that missing zones produce `blocked`. A suite with skips is
incomplete, not a passing release gate. No installation is attempted.
Record the actual local tzdata version for independent future comparisons where possible;
this prototype does not attest its version or correctness. Timezone data can
change, especially for future dates. Historical and Gregorian synthetic
controls are not promises about future government time rules.

Exit 0 means the document was evaluated, **not** that the software, a real
job, or a release passed. Exit 1 means invalid/unreadable input, and exit 2
means invalid CLI usage. `verification` is always `offline_unverified_input`.

## Manifest v1 and rule boundaries

A manifest has `schema_version: 1`, `schedules`, and `cases`. See
`fixtures/known-cases.json` for all fields. Schedule IDs must be unique (even
identical or conflicting duplicate definitions are invalid). Identical
calendar rules under distinct IDs may intentionally represent different jobs;
the evaluator does not merge or diagnose those as duplicate executions. Each
case has a unique ID and references one declared schedule. Multiple cases may
exercise a schedule against different anchors. Unknown schedule references
are indeterminate. All UTC anchors must use exact `YYYY-MM-DDTHH:MM:SSZ` UTC
seconds; non-UTC offsets, leap seconds and malformed dates are unsupported.
Timestamps and recurrence search dates have an explicit year domain 1900–2199.

Supported rule shapes (exact fields):

- `{"kind":"daily","local_time":"12:00:00"}`: every nominal local day.
- `{"kind":"monthly_day","day":31,"local_time":"12:00:00"}`: declared day
  of each nominal month, 1–31.
- `{"kind":"yearly_month_day","month":2,"day":29,"local_time":"12:00:00"}`:
  declared annual month/day. The month/day must be possible in at least a
  leap year; February 30 is outside the domain.

`timezone` is the explicit `UTC` or a bounded slash-delimited local IANA-style
zone name. Traversal, absolute paths, `posix`/`right` alternate roots and
other unsupported strings are rejected before loading zone data. This narrow
validator is not a complete IANA registry validator. `search_periods` is
explicit: 1–730 daily, 1–120 monthly, 1–12 yearly nominal calendar periods,
including the anchor's current **local** period. A skipped past date or
invalid/gap period consumes a period. `no_occurrence_within_limit` is a finite
search outcome, not proof there is never an occurrence. Search beyond the
supported year domain is indeterminate, rather than silently truncating.

All policy fields required:

| Field | Values |
|---|---|
| `anchor` | `strictly_after`: chosen UTC occurrence must be later than the explicit anchor. |
| `ambiguous` | `earlier`, `later`, or `reject`. |
| `nonexistent` | `skip` or `reject` (never shift automatically). |
| `invalid_date` | `skip`, `last_day` (clamp to month's actual last day), or `reject`. |

Compute in local civil calendar periods starting at the anchor's local day,
month or year, not in fixed UTC 24-hour increments. In an annual rule, the
current year's target month is skipped if already elapsed. For a nominal
invalid date in a searched nonelapsed calendar period, the declared rule
applies; a reject policy deliberately rejects that period rather than guessing
where an impossible ordinal date should be placed, including the current
month when the nominal day does not exist. The next period is a new nominal
period; clamping does not change the original requested day number for
subsequent months.

For an actual local wall time, try both `fold=0` and `fold=1`, convert to UTC
and round-trip to the same local wall time. Deduplicate instants. Zero
round-tripping choices denotes a nonexistent local time; two denote an
ambiguous time. Reject a nonexistent wall time only if its nominal local
wall time is later than the local anchor, so an already elapsed spring gap
does not reject every later-day request. For ambiguity `earlier`/`later`
chooses the corresponding instant first, **then** compares it with the UTC
anchor. If the chosen earlier occurrence has already elapsed, the later
fold is not silently substituted. `reject` rejects ambiguity only if at
least one possible UTC instant is still upcoming. A valid UTC anchor can
land between the folds. Ordinary nonambiguous local times use their single
round-tripping instant. The selected occurrence contains exact UTC and local
wall seconds, UTC offset in seconds, and fold. No implicit shift, duplicate
execution or missed execution prediction is claimed.

Expected result categories are `occurrence` with exact `utc`, `local`,
`offset_seconds`, and `fold`; `rejected` with a fixed supported reason; or
`no_occurrence_within_limit`. The expected local and UTC values must be
consistent with the supplied offset, and the expected UTC instant must be
strictly after the anchor. Expected values are independently supplied, not
computed by the fixture builder using the evaluator. Their actual provenance
and correctness are not authenticated. Inconsistent or unsupported expected
inputs are indeterminate; coherent expected/actual discrepancy is a fixture
failure, not evidence of a malfunctioning actual job.

## Controls, reporting and safety

`fixture_builder.py` constructs 25 manually determined example outcomes,
including noon-to-noon 23/25 UTC-hour intervals across historical European
DST transitions, the gap and fold choices/rejections, an anchor between folds,
month-end and leap-day clamping/skipping/rejection, explicit finite search,
Gregorian nonleap century in UTC, UTC/local date rollover in both directions,
and strict exclusion of the anchor. It never calls the evaluator. A deliberately
wrong but coherent expected occurrence is a fail; unsupported policy is
indeterminate; absent local timezone data is blocked. Tests also cover
conflicting/identical duplicate schedule IDs, missing policy, path-like zone
names, malformed/unsupported inputs, no raw values in output and exit semantics.

Inputs are bounded to 1 MiB, 24 nesting levels, 100,000 JSON values, 500
schedules and 500 cases, and 20 digits per integer before conversion. Floats,
nonfinite numbers, duplicate object members and unknown structural fields are
rejected. The evaluator reads one bounded stdin document, not a web source
or automatically discovered private project. Reports include fixed verdicts,
counts, reason codes and case ordinal; they do not echo IDs, zone names,
raw timestamps, offsets, submitted expected/actual values or raw input text.
Counts may still convey information about the scope; review before sharing.
Original inputs must be privately retained to reproduce comparisons.
The evaluator's `complete` concerns only evaluated declared cases and is not
proof of real scheduling behavior. A blocked or indeterminate sibling makes
the evaluation partial without hiding a separately supported discrepancy.

This is an internal standalone synthetic reference format, not native
WakeQueue evidence or a verified release gate. Missing scope: actual job-run
records, cron parsing, business days/holidays, arbitrary recurrence expressions,
working calendars, real reminders, missed/doubled execution reconciliation,
concurrent clocks, system scheduling, and independently verified tzdata
provenance. Integration and activity #95's actual job monitoring remain
separate, explicitly authorized work.
