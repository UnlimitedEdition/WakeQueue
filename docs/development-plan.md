# Development program

The [catalog](development-catalog.csv) preserves 113 work-item IDs, ownership,
planned delivery waves and dependencies. It is a backlog and coverage register,
not an implemented-feature list. The [evidence index](development-evidence-index.csv)
links each progressed item to its review record and its outstanding
acceptance evidence; the catalog remains the authoritative status.
All work must have independently reviewable
acceptance evidence. No item is complete simply because a plan, a parser or a
fixture exists.

## Waves and release gates

- W0: inventory a clean baseline; freeze identifiers, architecture decision and
  ownership. No adapter implementation may redefine shared semantics.
- W1: local import-only contract and conforming examples, with an independent
  negative-control suite. Existing queue readers remain compatible; arbitrary
  tool execution stays disabled. Redacted summaries do not assert verification.
- W2: one PostgreSQL/HTTP vertical slice. In an isolated disposable lab compare
  request, response, request-level SQL evidence and trusted before/after state.
  An HTTP success with the wrong effect must not pass. A failed observation is
  not a failure of the product. If isolation cannot be demonstrated, use only
  offline observations and leave the active laboratory unverified.
- W3: static analyzers and bounded functional adapters, one profile at a time.
- W4: experiments, runtime isolation, cross-version reliability, resources and
  transportability. Device and service claims require matching actual evidence.
- W5: independent handover rehearsal and release evidence, with gaps explicit.

The catalog's hard prerequisites block the full acceptance of an item; its
collaboration links indicate shared contracts or reference fixtures, not
blocking dependencies. W1 items 81/84/85/87/89/106 and the import-only boundary
are designed as a coordinated protocol tranche. Minimal fixture interfaces can
be used before their later full implementations, but may not be called full
support. Scope changes require an ADR and an independent review.

## Ownership and working rules

- A: core protocol, evidence, experiments and scheduling.
- B: database metadata, data fixtures, snapshots and reconciliation.
- C: API scenarios and business-side effects.
- D: security, distribution, operational controls and public report privacy.
- E: browser and device profiles.
- F: independent acceptance tests, maintainability and handover.

One owner per ID, one review from outside that module. The integrator maintains
shared dependency versions, module interfaces and the final integration. Use
isolated worktrees or reserved subdirectories, never modify another owner's
files without coordination. Goldens are frozen by the reviewer; an implementation
must not weaken them. Every change/pull request must include scope, tests,
limitations and a rollback plan. The gate is local only; no hosted workflow is
activated. No credentials, personal data, production writes or real charges.

## Safety and evidence

All active integration probes require a verified isolated environment,
allowlisted local targets, resource and time limits, no production credentials,
network restrictions, and process cleanup. Missing isolation means import-only,
not an unsafe fallback. A future remote PostgreSQL metadata audit is disabled
until separately authorized. Restrict it to vetted catalog queries, least
privilege read-only access, bounded time/row counts, and no arbitrary functions,
query execution against business rows, DDL, or EXPLAIN ANALYZE. Never print raw
statements, bindings or credentials. Index candidates are not a direction to
drop or add an index and never become verified optimization without measured
tradeoffs on comparable local fixtures.

The first runnable proof should demonstrate (1) correct synthetic business
effect, (2) success HTTP response with wrong/missing/duplicated effect, (3)
unavailable observation, (4) zero cases, (5) a predeclared N+1 threshold under
identical workload conditions. Evidence must be traceable to a specific
fixture/request/target and comparison conditions. Never present a recorded or
synthetic fixture evaluation as a live system observation.

## Definition of done

Per item: positive control, known negative control, unavailable or skipped
condition where relevant; explicit input and actor scope; measured or declared
outcome; independently checked report; compatible existing behavior; no secrets
in public evidence. Generic, automatic certification is not in scope.
