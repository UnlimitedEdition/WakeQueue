# ADR 0001: Import-only check evidence and staged adapters

- Status: accepted for the initial implementation
- Date: 2026-12-31
- Scope: independent check-report protocol, not the v1 task queue format

## Context

The task queue records attempts, including explicit trusted verification commands.
An exit code alone does not establish that every required case ran, nor that an
external report is true. Extending the queue's attempt format in place would
risk changing the interpretation of historical evidence.

## Decision

Introduce a separate versioned check-run envelope with a finite, declared case
set, independent execution and criterion statuses, and separate provenance and
validity claims. Parse strictly and enforce byte/list limits. Evaluate structural
consistency and declared coverage, but treat all imported evidence as
unverified; a valid import cannot open a verified release gate. Emit only
bounded counts and fixed enumerations, never raw inputs, names, paths, hashes,
logs or parser diagnostic text.

The existing v1 queue, report, compare and verifier remain compatible and keep
their prior semantics. The new command makes no external requests, writes no
queue entries, and does not execute adapters. Externally reported claims cannot
silently acquire measured provenance.

## Alternatives considered

- Reuse the v1 attempt outcome: rejected because it conflates a task's past
  outcome with a new many-case report.
- Execute arbitrary third-party tools to check reports: rejected until a
  platform-specific isolation and resource policy is demonstrated.
- Accept a valid digest as proof of execution: rejected because a digest
  identifies bytes, not whether the reported event happened.

## Consequences

The first release slice can reliably expose gaps and contradictory reports but
cannot certify application behavior. A future independent execution attestation
must be designed, reviewed and versioned separately. The existing trusted
command verifier is deliberately not advertised as an isolation boundary.
