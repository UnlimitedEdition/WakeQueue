# Alpha 6 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.6; prior checkpoint
`7c70b0bd03dd3c9021097944573d162ca0209c17`. No stable-main merge,
production audit, release publication or hosted Actions.

## Independently reviewed changes

| Item | Offline scope | Module tests | Independent review |
| --- | --- | ---: | --- |
| 8 | Declared table/index size history, exact deltas and rates; gaps, resets and maintenance remain unknown | 23 | 28 additional controls |
| 18 | Declared route, state and viewport measurements, bounded 320–3840 px; no actual browser measurement | 26 | 2,158 oracle cases and 46 controls |
| 31 | Literal declared license/notice selection; no legal approval or automatic dependency discovery | 29 | 4,439 additional controls |
| 32 | Static local documentation manifest and link checks; corrected BOM/trailing-whitespace frontmatter handling | 32 | 7 correction controls |
| 36 | Ordinal technical-debt triage, unknown impact preserved, urgent/due work requires human review; no automatic deferral | 13 + 2 CLI | 3,456 and 4,608 independent combinations; 11 CLI controls |
| 95 | Declared job observations over complete or incomplete windows; missing evidence remains unknown | 21 | 33 controls and 15,309 oracle cases |

Calendar portability tests distinguish missing named timezone data from actual
UTC arithmetic. An independent run without timezone data produced 19 skip
events and exit 2, not a successful full gate. The adapter runner rejects
failed, skipped, expected-failure and zero-test outcomes as complete evidence.
Independent harness controls: 8 driver, 4 wrapper and 7 Bash controls.
PowerShell integration was source-reviewed; native Windows alpha.6 not run.

All new evaluators use local declarations only. They do not collect real
database, browser or cron observations, issue network requests, or schedule
work. Declared data are not verified facts merely because an evaluator runs.

## Integrated Linux gate

Rust 1.85.0, locked offline Cargo, Python standard library and local Chromium.
Two independent integration reviews checked source identity, the gate,
distribution listing and limited CLI result semantics.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 124 | 0 | 0 |
| Python | 469 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **736** | **0** | **0** |

Independent oracle counts are not added to the integrated total. Local release
build hash:
`8fcd396e14cfbf658272c87fe7e160133d8a52e7f749a3d8967193f9ee12cf41`.

The catalog contains 113 planned areas: 32 partially implemented and 81
planned. None is asserted fully verified. Shared adapter contracts, collection
and provenance verification, actual database/HTTP runtime testing, complete
cross-platform checks, and release readiness remain open. Native Windows
evidence is limited to alpha.2 (96/98 controls, two explicitly skipped,
zero failed); native Windows approval does not transfer to later versions.
