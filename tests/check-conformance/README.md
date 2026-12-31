# CheckRun conformance fixtures

This corpus is a separately specified collection of synthetic inputs and expected CLI outcomes for the CheckRun schema 1 import contract. It uses only Python's standard library. No production data, credentials, network traffic, Git mutations, external commands embedded in input, or hosted workflows are required.

Run the integrity check from any directory:

```sh
python3 -B /path/to/check_conformance.py --validate-only
```

Run conformance with the **actual compiled executable**, not a mocked CLI:

```sh
python3 -B /path/to/check_conformance.py --binary /absolute/path/to/wakequeue
```

On Windows, use the locally compiled or supplied Windows executable and the installed Python interpreter. Each fixture runs in a fresh temporary directory with a scrubbed environment, a fixed timeout and an explicit input path. This runner is not an OS sandbox; it accepts only an explicitly selected, trusted product binary. It does not execute fixture content.

The frozen manifest records the fixture name, byte length, SHA-256, expected process exit, independently specified exact summary and a design note. Small cases are stored byte-for-byte, including deliberately malformed JSON and invalid UTF-8. Large, deterministic recipes avoid committing megabytes of whitespace and repetitive documents; the produced bytes have frozen digests.

Conformance distinguishes:
- A successfully imported declared PASS from an actual verified gate. The latter is not provided by this import-only release.
- Valid fail/blocked/indeterminate/not_run reports (successful import, exit 0) from malformed or unsupported input (exit 1, no stdout and one fixed sanitized stderr message).
- Missing required tests, explicit skips, optional omissions, stale or missing evidence, synthetic origin, invalid states, duplicate IDs and keys, record and byte limits.
- An unchanged input file and no additional working-directory artifacts.

The suite validates exact summary names, types and values, including counters, verdict, verification and gate. It refuses a silently missing binary and reports every failing case. It performs no automatic rewrites to expected outcomes. Change a fixture or its expected output only through an explicitly reviewed contract change, and update its checksum as part of that change.

A successful integrity check alone is **not** a product conformance result. Passing the corpus is not certification of arbitrary test correctness, tool identity, isolation, production security, or enterprise readiness.

The additional shape controls explicitly reject all six positional object
representations (including omitted, null and string result reasons) and
externally tagged object representations of the five string/nullable enums.
These are schema-conformance tests, not new semantics.

The separate local file-boundary controls reject a missing path, directory,
final symlink to a known valid local report and a FIFO with no writer. A five
second deadline prevents a FIFO regression from hanging the suite. A platform
without FIFO or permission/support for symlink creation reports **SKIP**, never
PASS; the summary denominator includes those skipped checks. The runner
returns 0 only for a complete successful suite, 1 for failure and 2 for
incomplete platform coverage without failures. These local
probes do not contact UNC paths or network-mounted filesystems. Windows
reparse-point flags and UNC/device-path guards require separate Windows
verification; Linux results cannot establish their behavior on Windows.
