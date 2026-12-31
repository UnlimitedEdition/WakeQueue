# Alpha 5 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.5. Prior development
checkpoint `07079fd28dffc47642a86ceb94a28017a07402da`.
No stable main merge, release tag, real production request, or hosted Actions.

## New reviewed slices

- **#4/#71, normalized data reference checking.** Explicit typed schema,
  required/nullable distinctions, enum/reference rules, duplicate policy and
  partial versus reject-batch disposition. Synthetic 11-row fixture: 2
  accepted/9 rejected in partial mode; all 11 rejected in the other mode.
  Independent review identified a contradictory identity membership policy
  that was incorrectly treated as an evaluated all-rejected batch. The
  corrected evaluator returns indeterminate with all 11 rows not evaluated.
  Normal deliberately restrictive policies remain distinct. Independent
  repeat: 27/27 tests and 26/26 extra controls after the correction. No import,
  database write, authorization testing or inference of actual schema.
- **#22, static technical SEO snapshot checks.** Declared route classes and
  SSR/rendered HTML snippets, canonical/lang, supported global noindex tokens,
  scoped robots and sitemap rules. Independent review found an unsupported
  XML encoding could pass the original DTD prefilter; hardened encoding and
  DTD checks before parsing. Other corrections make raw-text handling
  independent of parser version, restrict qualified/unknown meta directives
  to indeterminate, respect supported line separators, and reject raw
  invalid URL punctuation. Corrected 34/34 tests independently repeated and
  original issue closed using fictional local inputs only. HTMLParser is
  structural and not a browser-conformance or DOM-repair engine. No search
  engine, HTTP, real index status, network request or production site claim.
- **Synthetic six-adapter demo pack.** Static reviewed source/fixture allowlist
  (25 exact file hashes), 18 fixed positive/negative/unknown controls, scrubbed
  subprocess environment, bounded wall time/output, no user-supplied command
  or dynamic discovery. It checks selected essential result fields and never
  emits raw child output; a changed pin stops rather than executing changed
  input. Independent review 13/13 supplied and 26/26 additional controls;
  integrated demonstration 18/18 matched expected. This is a local demo of
  known trusted source and invented data, not OS isolation, external plugin
  support, verified evidence, or real application auditing. An expectation
  that a fictional scenario fails is not an application pass.

## Local integrated gate

Rust 1.85.0 Linux x86_64, locked Cargo offline; Python standard library, trusted
local Chromium. All counters are from a single complete run; extra independent
controls and demo's 18 internal expectations are not added a second time.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Prior alpha.4 suites (rerun) | 516 | 0 | 0 |
| Normalized data evaluator | 27 | 0 | 0 |
| Static SEO evaluator | 34 | 0 | 0 |
| Fixed synthetic demo-pack tests | 13 | 0 | 0 |
| **Total** | **590** | **0** | **0** |

Format, strict lint, catalog validation, release build, local report smoke and
distribution listing passed. Local release binary SHA-256:
`d28e734b085795d4421434b551f4f5d3400b3a24ef142b7e13059a88c014c64f`.

The development register has **26 partial and 87 planned** items; no fully
verified item is asserted. The application deliberately keeps independent
offline prototypes separate from the Rust evidence trust boundary. Shared
adapter contracts, actual measurement collection, reproducible runtime
isolation, sustainable maintenance and complete coverage are still required
before a production auditing platform can be claimed. Native Windows evidence
remains limited to alpha.2; no real browser/device certification.
