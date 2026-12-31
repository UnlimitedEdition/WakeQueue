# Alpha 9 offline preparation evidence

Date: 2026-12-31. Development preview 0.2.0-alpha.9; previous verified
checkpoint `ed117a18806321268a974a3ae18411e68cbec2d5`.
No stable-main merge, production audit, release publication or hosted Actions.

## Reviewed slices

- **#6:** compare explicitly correlated source/target snapshot declarations
  following four reported restore steps. Unknown scope, capture or correlation
  and incomplete listings cannot establish a successful restore. Independent
  review repeated 27/27 tests, 1,329 inventory manifests/3,201 table
  comparisons, 2,500 step-state/capture combinations and 54 correlation
  refusal controls. Distinct declared instances are not independent evidence
  of isolation. No actual backup, restore, database connection or data read.
- **#19:** calculate exact bytewise RGBA differences over supplied small grids
  with mask union and declared identity, integer thresholds and explicit
  unavailable/unknown outcomes. 23/23 tests repeated plus 94,812 independent
  arithmetic cases, 75 identity/mask policy combinations and two cap controls.
  No real screenshot collection, perceptual similarity or actual visual
  quality verification.
- **#76:** supplied fictional inline bytes compared to declared size and
  SHA-256 references, strict limits, missing/extra/unknown retained. Independent
  review 29/29 tests and 5,982 additional controls. No real artifact opening,
  archive execution, authentication, signatures or release integrity claim.

- **Evidence index:** every progressed item has an explicit review document,
  scoped implemented slice and remaining acceptance work. The catalog is
  authoritative; existence of a file is not verification. Independent review
  checked all 40 rows, all nine referenced documents, the package inclusion
  lists, five index tests and two actual temporary symlink escape controls.
  The test harness refuses missing/duplicate/planned-only entries, invalid
  paths, empty evidence and symlink review pointers. Native package carries
  the referenced review records; transitive source-checkout links may refer
  to source-only files not shipped in the binary archive.

## Integrated Linux gate

Rust 1.85.0, offline locked Cargo, Python standard library and local Chromium.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Rust | 146 | 0 | 0 |
| Python | 685 | 0 | 0 |
| Node/browser tests | 45 | 0 | 0 |
| Native result projection | 5 | 0 | 0 |
| CLI conformance | 98 | 0 | 0 |
| **Total** | **979** | **0** | **0** |

Independent oracle and repeated packaging controls are not counted above.
Format, lint, catalog, release build, smoke and package listing passed.
A binary-bundle README clarification was checked separately by the focused
20-test package/catalog suite. Local normal release binary SHA-256:
`3db9a76dd759042f92948044c118176b9cf9e30be9ddf5e4a707a0cc2339aae7`.

The catalog has 40 partial and 73 planned items, none fully verified.
Actual isolated application and database observation, native Windows testing
of this version, signed distributor provenance and production acceptance are
not established. A concrete adapter mapping and retry composition remain
under independent review and are not included in this checkpoint.

Separate native Linux package attempt using Rust 1.85 failed during license
collection with `Rust standard-library copyright record missing from
toolchain`. No archive was created by that attempt. The toolchain supplies
an older text COPYRIGHT layout while the packager currently expects one of
two HTML names. The passing development gate and source distribution listing
are separate from native archive validation.

A separate native package was successfully assembled with the already
installed Rust stable 1.101 toolchain, including its copyright record.
The local, unsigned test archive contained 215 regular files (214 listed
by PACKAGE.json plus the manifest), all 214 file digests matched, 111
third-party/Rust notice files, and every one of the 40 evidence-index
pointers resolved inside the archive. That package is an unpublished test
artifact from the snapshot before this verification note; it is not a
signed distribution or legal review. Its own stable-toolchain host suite
passed separately, without increasing the 979-counter normal gate.
