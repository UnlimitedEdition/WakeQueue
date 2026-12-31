# ADR 0002: Import-only checks and public-summary boundary

- Status: accepted for the W1 contract, pending implementation and test evidence
- Scope: roadmap 105 (isolation) and 107 (report privacy)
- Decision: keep check ingestion separate from executing trusted commands
- Review: revisit this record before any execution adapter is enabled

## Context

WakeQueue 0.1 records deferred tasks, attempts, and evidence. Its existing
`verify --trusted` runs an explicitly selected command in a clean committed
Git checkout. It scopes the inherited environment, omits stdout and stderr from
receipts, and applies a timeout. Those measures are useful for reproducing a
trusted command, but are not a sandbox.

A clean checkout does not authenticate ignored files, installed tools, executable
dependencies, system configuration, or the entire filesystem. Clearing some
environment variables does not remove access to the user's home directory,
credentials on disk, network, or services. Timeout and process-group termination
are best-effort; particularly on Windows, the direct child can be stopped without
guaranteeing cleanup of arbitrary descendants. The receipt is not an independently
authenticated statement that the advertised criteria were met.

## Decision for W1

The `wakequeue check --input FILE` command imports one explicitly selected
local JSON check envelope. This command is an importer, not a runner, verifier,
plugin installer, credential manager, or publishing mechanism.

- The accepted document is schema version 1, capped at 1 MiB, with at most
  1,000 cases in each of the expected and result lists. Treat the document as
  untrusted data. Reject unknown fields, duplicate object keys, malformed or
  unsupported data, and invalid or ambiguous identifiers and values.
- Adapter IDs, case IDs, versions and context digests have narrow syntax.
  Reasons are enumerated, not arbitrary text. There are no artifact paths,
  URLs, blobs, command arguments, executable names, environment variables,
  source snippets, screenshots, stack traces, or logs in this contract.
- Do not derive filesystem operations from JSON. Read only the operator's
  separately specified, bounded regular input file. Refuse a directly supplied
  symlink or special file; apply a byte limit both before and during reading.
  A local file selector is not permission to inspect unrelated project files.
  In particular, regular-file checks do not provide a security boundary
  against a concurrent attacker changing the filesystem.
- Do not launch subprocesses, open network connections, load external code,
  query a database, modify the queue, schedule hosted work, or transmit data.
  W1 does not offer an option that activates a runner.
- A valid import returns exit status 0. Exit status 1 rejects an invalid
  import. A successful import is not a passing test. Even an imported result
  declaring measured, verified evidence is an unverified import, and its gate
  remains indeterminate. The importer can summarize declared verdicts, not
  authenticate the assertions.

Keep the `verify --trusted` semantics distinct. Do not route imported cases
through `verify`, nor silently use it as an isolation fallback.

## Public-summary projection

The output is a newly constructed summary with an explicit allowlist:
`expected_count`, `required_count`, `result_count`, `missing_required`,
`skips`, `declared_verdict`, `verification`, and `gate` (plus fixed format
version metadata if defined by the summary schema). Only counts and fixed
enum values are emitted. No imported strings, identifiers, versions, context
digests, reasons, paths, raw JSON or diagnostics are copied into the summary.

Valid syntax alone does not imply harmless content. Any syntactically valid
adapter ID, case ID, version or hexadecimal digest could carry a private value.
Do not reproduce those fields even on successful imports. Use stable, bounded
error messages for malformed content, invalid fields, oversize files, and
input-file failures; do not attach the deserializer's source text, unknown
field names, parser error chains, or a private path. CLI usage diagnostics
outside the import operation are not a general redaction service; do not put
secrets in arguments or filenames.

The summary reduces accidental disclosure, but this is not a proof of
anonymization. Counts and stated outcomes may reveal business-sensitive
aggregates. Review the summary before any publication. No publication occurs
inside W1.

The original input file stays private and unchanged. The tool does not make a
raw evidence copy. Future report formats that add metadata or attachments
require a new privacy review, including generated filenames, URL parameters,
HAR and trace records, screenshots, PDFs, DOM text and console output.
Start with synthetic test data; build public artifacts from the approved
projection, rather than attempting to scrub arbitrary private logs afterward.

## Verification required before external execution (future; disabled)

A separate runner interface and explicit permission are required. Merely
discovering a sandbox binary, an environment variable or a capability flag is
not proof that isolation works. The runner must:

1. Identify a supported platform and verified runner configuration. Pin the
   intended executable/package, reviewed command and input contracts. Hashes
   establish content integrity, not publisher identity or trust.
2. Use a disposable workspace and a minimally privileged account/process.
   Expose only declared inputs and designated output storage; no personal
   home, credential store, unrelated repositories or inherited sensitive
   descriptors/sockets. Prefer read-only source and bounded writes.
3. Enforce network denial by default at the operating-system isolation layer.
   Explicitly allowed local test services belong to a separately reviewed
   profile. Browser request interception alone does not establish denial.
4. Enforce per-run and aggregate resource limits: elapsed time, CPU, memory,
   descendants/processes, file/output bytes and aggregate budget. Stop and
   account for descendants at termination.
5. Before declaring a profile supported, run positive and negative controls
   in an isolated synthetic lab. A permitted fixture must work; a synthetic
   inaccessible file must remain inaccessible; a lab-controlled network
   destination outside the permitted scope must remain unreachable; resource
   and teardown controls must have measured outcomes. Scope the evidence to
   the actual OS, runtime, configuration and probe coverage.
6. If capability, enforcement, any required control, or evidence is missing,
   stale or inconclusive, report the runner as blocked. Do not attempt the
   real workload; never fall back to host execution.

W1 deliberately has no implementation of this runner. Platform capability
inspection is diagnostic only. No claim of operating-system isolation,
production compatibility, or arbitrary plugin safety is made.

## Database metadata reads (future; disabled)

Production metadata access is not in W1. Do not connect using imported
data. Future metadata adapters must require separate operator authorization
for a named environment, least-privilege read-only credentials, a fixed
allowlisted set of metadata statements, bounded statement/lock time and
result limits. Use a read-only transaction as defense in depth; it does not
by itself guarantee that arbitrary functions, extensions or user-supplied SQL
are free of side effects. Do not accept arbitrary SQL, credentials, DDL,
DML, unbounded scans or `EXPLAIN ANALYZE` as metadata checks.

Inspect only necessary metadata (table/index definitions and approved
statistics), not customer rows or secret values. Credentials and connection
strings stay outside the import and evidence files. Missing permissions or
unavailable statistics are unknown, not a passing assessment. Index
recommendations require workload/context checks; never add, drop or alter
an index automatically. Heavy, write-based, failure-injection and load tests
belong solely to a disposable synthetic database. No production connection
or live query is used to verify this ADR.

## Acceptance and limitations

- A known valid envelope imports successfully, while its verification is
  unverified and its gate indeterminate.
- Syntactically valid synthetic private values in all identifier/digest
  fields are absent from summary and error output.
- Unknown fields (including their names), invalid enum values, duplicate
  keys, path-like identifiers, malformed input, missing/special files and
  excessive input/case count are rejected without revealing a marker or
  private input pathname.
- A successful or rejected import leaves the queue and the input unchanged.
- No hosted actions, production endpoints, actual secrets, unknown code or
  arbitrary plugins are exercised by these acceptance tests.

These tests establish a narrow import/projection boundary. They do not
establish operating-system isolation, validate privacy of legacy commands,
authenticate user-submitted evidence, or prove absence of all vulnerabilities.
