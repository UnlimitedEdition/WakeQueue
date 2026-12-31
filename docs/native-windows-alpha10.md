# Native Windows alpha.10 internal QA

Date: 2026-12-31. Tested the exact reviewed alpha.10 GitHub source
`92de5d050ab1dc38860e27e1a03431a3e4427ecd`, tree
`3e69eac88c666f356369584922dd601b54e50696`. No stable-main merge or
public release.

The Windows x64 executable was cross-built on the cloud with the installed
Rust 1.101 and LLVM-MinGW toolchains. Target tests were compiled with
`--no-run`; they were not executed as a full native Rust suite. Unsigned
internal QA archive SHA-256:
`cce957efb5a451cb082d2c113faec95064f61e4d3948347f53e6cb73c6d1ec61`.
Executable SHA-256:
`c0b2041c14a434ca0cdc6766b7ade0bfa332b1f2f71284df98a94aff293f4f4b`.
All 86 transfer fragments verified; 107 archive members including the
manifest, all 106 payload digests matched before and after tests. The
operator's existing setup and older workspaces were untouched; only an
explicit new offline test directory was used; transfer used the existing
connected-computer service only. No public Internet request from Windows,
downloads from external sites, installations or security setting changes.

| Actual native suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Frozen CheckRun conformance (94 JSON and 4 file checks) | 96 | 0 | 2 |
| Separate read-only CLI controls | 14 | 0 | 0 |

Conformance exits 2 (incomplete). The skipped cases require unavailable
FIFO support and final-symlink creation privilege. The JSON and two
supported file checks passed. Additional actual native cases exercised
budget exact and unknown-lock scenarios, dependency graph, freshness,
triage, bound retry review, exact-context comparison, fixed error paths,
changed or missing retry snapshots and the explicit verbatim local-path
guard. Inputs and deliberately malformed global queue unchanged; public
results fixed unverified/indeterminate, no extra artifacts generated.
Native read-only suite exited 0.

The two results are deliberately separate from Linux integrated test totals.
Native Rust target tests, real browser, reparse/symlink and UNC boundary
coverage, other machine/device profiles and the complete native gate are
not established. This is not a signed installer, release certification
or production verification.
