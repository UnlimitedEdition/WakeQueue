# Maintaining WakeQueue

WakeQueue uses a small set of versioned data contracts and explicit execution
boundaries. The design goal is to let a maintainer reproduce decisions without
relying on a specific model provider, hosted service, or historical conversation.

## Compatibility policy

- The Cargo package uses semantic versioning. Version `0.x` is pre-stable;
  breaking changes must be called out in the changelog. No promise of a stable
  1.0 interface is implied by a 0.x release.
- Queue and report formats carry schema versions separate from package versions;
  task and attempt objects follow the matching versioned schemas. Readers must
  reject unknown container versions rather than silently reinterpret them.
  A changed data contract must include a new schema, a compatibility test, and
  documented migration instructions. Preserve the old schema and fixtures.
- Keep date semantics explicit (UTC for recorded instants, calendar dates for
  review policy), monetary amounts in integer micro-units, and unknown values
  distinguishable from zero. Do not change those meanings without a new format.
- The local queue is the source of task and attempt history. Back it up before
  upgrading. Reports are derived snapshots; they are not a substitute for the
  queue, a signed audit trail, or permission to deploy.
- Keep the core independent of the terminal, browser and model providers.
  Changes to policy should be tested through the pure decision layer and the
  public CLI. Browser rendering must not reinterpret a decision or issue one.

## Release checklist

1. Review the change against the documented feature and threat boundaries.
2. Run the local quality gate, including formatter, strict lint, unit and
   integration tests, and release-mode walkthrough. Keep inputs and fixtures
   reproducible; do not substitute an illustrative result for a measurement.
3. Validate all published JSON examples against the matching schemas; audit the
   lab's frozen manifest before changing or comparing its results.
4. Review changed dependencies and the locked dependency graph for known
   advisories, licensing changes, and unsupported components. Document the date
   and scope of the review. Absence of a known advisory is not a security proof.
5. Review dashboard import, keyboard access, and mobile/desktop rendering. Test
   clean checkouts; record any unverified operating systems or browser engines.
6. Verify README commands from the packaged sources. Remove local queues,
   credentials, generated test output, caches and build artifacts from release
   contents. Preserve license notices and the provenance of shipped assets.
7. Inspect the public tree, changelog, and version. No automatic hosted CI is
   enabled in this repository. Run optional hosted integration only with an
   explicit budget and runner authorization.

## Evolution without coupling

Prefer a documented adapter to a provider-specific feature in the core; keep
provider access, patch execution, and external side effects out of reporting.
Avoid speculative infrastructure. If the local persistence format outgrows a
single JSON file, preserve its export contract and provide an explicit migration
rather than tying users to a new service.

For public issues, use minimal reproducible examples. For a security issue,
follow [SECURITY.md](../SECURITY.md) rather than publishing sensitive evidence.

The development preview adds a small Node.js standard-library summary test suite to
the manual gate. Real-browser checks additionally require a local Chromium and
Playwright and remain opt-in via `WQ_BROWSER_TEST=1`.

For a strictly offline Windows run use an already installed Rust toolchain and
locally cached dependencies, set `$env:CARGO_NET_OFFLINE = "true"`, and do not
install tools or packages as part of the gate. Platform-specific unsupported
conformance probes cause a final exit code 2 (incomplete), after remaining
checks execute. A nonzero failure remains a failure; a skipped FIFO probe on
Windows is not a verified Unix file-boundary test.

Full optional offline adapter gate currently requires Python 3.11+ for the
standard-library TOML reader. This requirement applies to development tests,
not to the Rust executable. Missing support yields an incomplete gate.

The offline adapter gate also treats skipped tests or missing required runtime
capabilities as incomplete (exit 2 after other groups/checks). Do not install
time-zone data on an offline target; named-zone tests require an existing local
IANA database. The calendar checker reports unavailable data as blocked.
