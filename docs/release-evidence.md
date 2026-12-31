# WakeQueue 0.1.0 — local verification record

Checked on 31 December 2026, including a clean clone of the published source. This is a report
of the tests run, not a certification or a guarantee of future behavior.

| Check | Observed result |
| --- | --- |
| Rust 1.101.0, Linux x86-64: format and strict Clippy | Passed |
| Rust tests, CLI/decision/comparison | 34 passed, 0 failed |
| Rust 1.85.0 minimum-version repeat | 34 passed, 0 failed |
| Integration and archive boundary tests | 15 passed, 0 failed |
| Lab unit/integration tests | 12 passed, 0 failed |
| Chromium browser tests, local file entrypoint | 15 passed, 0 failed; 320–3840 px |
| JSON Schema Draft 2020-12 and input/output validation | 5 schemas, 9 documents passed |
| Frozen starter receipt regrade | 28/64 cases; 0/8 entire tasks |
| Catalog pilot replay/regrade | 8/8 cases, unchanged starter 2/8 |
| RustSec and OSV snapshot | No matching advisories in the checked lockfile at time of query |
| Windows x86-64 native release smoke | 14 passed, 0 failed; all 184 payload hashes matched |
| Hosted GitHub Actions | No workflows enabled; zero runs observed for source publication |

The lockfile digest was
`d563321bb9ec7c3d325229712bdb58593dda27b24b7de24aa369b90218527397`.
It contains 57 registry dependency entries plus the WakeQueue package. The
initial dependency scan detected an **informational unmaintained advisory** for
chrono (RUSTSEC-2026-0543); the dependency was replaced with jiff before the final
scan. The final result is not a proof of vulnerability-free software.

The final local GNU/Linux optimized binary was 2,454,992 bytes (SHA-256
`f45647a3d35eab8e882a706b2a77d327895bc71750b376cf22887159f24d033f`).
The reproducible `scripts/bench_report.py` harness, 25 repeats, measured a
1,000-task synthetic queue with 3,000 recorded attempts at median **11.53 ms**,
p95 **15.98 ms** on the shared test host (Linux 6.18.64 x86-64; Python 3.12.16).
This measures parsing, decisions and report writing, including process startup;
not model inference, an SLA, or a prediction of other hardware performance.

Portable Linux (musl, x86-64) and GNU/Linux archives were built, unpacked and
exercised with their bundled CLI, queue, comparison and lab receipts. The Windows
x86-64 cross-compiled archive was extracted and tested on native Windows.
The 14 smoke checks covered demo reports against golden output, comparison,
queue creation, no-overwrite behavior, adding/recording, wake/report and a
trusted verifier in a disposable committed Git fixture. The local command
returned a measured pass, and the fixture worktree remained clean. Archive and per-file SHA-256 checksums, upstream
license notices, build inputs and explicit host/target metadata accompany
these local release bundles. No binary was published to a package registry.

The security and integration review covered input validation, private-data
packaging, explicit command consent, concurrent queue writes, invalid/oversized
JSON, exact Git base and candidate revisions, receipt integrity and recording
failure, deadline/risk precedence, report scope, schema parity,
label/provenance distinctions, and browser import handling. Known pre-release
findings were corrected and the local quality gate rerun.

Not established by these checks: validity for every workload or operating
system, full accessibility conformance, model provider identity or performance
improvement over time, a sandbox for untrusted verifier commands, third-party
billing guarantees, or production readiness of a change merely because one
command passed. Read the [security model](security-model.md) and
[experiment protocol](experiment-protocol.md).
