# Native Windows verification — alpha.2

Date: 2026-12-31. Scope: the unsigned internal alpha.2 Windows x86-64 test
package, distinct from the stable 0.1.0 release and subsequent alpha.3+ source.
No installer, public release binary, or Windows user-data changes.

- Archive 949,119 bytes, SHA-256
  `352484dab6c625b29ea95870a88c6489d4238522329de7c804d1387358a4eec2`.
- Windows executable SHA-256
  `5367d5d7072b9f816fc3d45f4e78319214f3dad5816a2ecfdc47683cd83a6d43`.
- All 108 manifest payload hashes matched both before and after tests. Test
  package contained 109 files including its manifest.
- Native `--version` returned 0.2.0-alpha.2; declared sample pass remained
  `unverified_import / indeterminate`; matching declared contexts were not
  represented as verified. A v0.1 example queue report was read without
  altering its original digest. Native explicit local verbatim-path rejection
  returned a fixed error; no UNC server was accessed.

The independent frozen conformance suite reported **96 passed, 0 failed,
2 skipped** (98 definitions); actual exit code **2: incomplete**. FIFO is
unsupported and creating the final symbolic link was not available under the
test account's privileges. Ordinary missing/directory/path controls passed.
No privilege or security configuration was changed to force a pass. Browser
visual behavior and the whole PowerShell build gate were not independently
executed on Windows. The native result is not a full Windows certification.

The previously installed v0.1 was not overwritten. The test package was
transferred through the authorized connection from the cloud, with exact
archive verification, and run using existing local tools. No public Internet
request or download was initiated on the owner's computer.
