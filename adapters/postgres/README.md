# Offline PostgreSQL evidence projection (prototype)

**Scope:** partial WakeQueue roadmap #1 (exact-definition review and recorded zero scans), #2 (plan shape and declared estimate-divergence heuristic), #92 (repeated-query growth using request-correlated records). No PostgreSQL library, DSN, SQL execution, database, credentials, command runner, production audit, or automatic fix is included. This is an independent standard-library Python reference evaluator, not an installed WakeQueue module or a complete W2 delivery.

Execute locally with an already available Python 3.10+:

```
python3 -B postgres_offline.py fixtures/synthetic-v1.json
python3 -B -m unittest discover -s tests -v
```

The test suite exercises projected JSON, not PostgreSQL itself. The synthetic fixture can be regenerated from `fixture_builder.py`; that program emits to standard output only. The invalid fixture demonstrates rejection of an unexpected raw SQL field.

## Input contract v1

UTF-8 JSON object; max 2 MiB, 32 nesting levels, 150,000 values; duplicate JSON keys, nonfinite numbers, unexpected fields and invalid identifiers rejected. Only bounded regular input files are accepted. Initial lstat rejects final symlinks, Windows reparse points, devices, and oversized files; the opened descriptor is checked again for size, kind and identity. Windows explicit UNC/device paths and alternate data streams are rejected before file metadata access; no-follow/nonblocking flags are used where supported. These checks are not filesystem confinement: mapped drives, parent directory links, same-inode concurrent edits and underlying filesystem races remain outside the guarantee. Select strictly local files only. This is not an OS sandbox. IDs are opaque synthetic or producer-redacted ASCII aliases, starting with a letter, 1–80 characters, limited to letters/digits/period/underscore/colon/hyphen. Never pass relation names, SQL, predicate text, real keys/parameters, personal values, credentials or unsanitized logs. Numeric fields are bounded; integer JSON tokens are limited to 20 digits before conversion. Decimal numbers permit at most 32 significant digits and exponents from -18 through 18. Decimal thresholds are parsed and compared as exact rationals, rather than in binary floating point. Reported ratios and row-count displays are approximate numeric presentations; declared thresholds are losslessly represented as reduced fraction strings (such as 7/50 for 0.14). Arrays have per-domain bounds. Output limit is 8 MiB. Errors identify fixed paths, not supplied values.

The root has precisely these fields:

- `schema_version`: integer 1.
- `source`: `synthetic` or `recorded_redacted`. Both remain unverified assertions; there is no live collection mode.
- `catalog`: normalized catalog projection.
- `plans`: array of bounded projected plan records.
- `traces`: array of bounded request-level trace records.

The evaluator never copies supplied identifiers to output: index, plan, trace, route and query references are deterministic ordinal aliases, independently assigned per collection in sorted identity order (query aliases are scoped to a trace). A caller can reconstruct the private mapping locally from its original redacted input; the tool neither writes nor emits that mapping. Such aliases are not globally persistent across changed snapshots. The fixture demonstrates every accepted field. The strict parser defines exact field names/types and allowed enums; its contract is not yet the common WakeQueue evidence schema.

### Catalog

`catalog.server_major` is the declared version, `normalization` must be `opaque-catalog-v1`, and `min_window_seconds` is the project owner's policy, not a recommendation. Each index has relation ID, method, declared completeness, valid/ready/live flags and constraint ownership. The ordered key signatures include column vs expression identity, operator class, collation, direction and NULL ordering. Include column IDs are ordered. Predicate ID (or null), options ID, uniqueness and NULLS NOT DISTINCT are compared exactly. The adapter producer must map equivalent catalog identities consistently within a snapshot; never use raw SQL text or assume that distinct expressions are equivalent. Opaque aliases need to incorporate all properties relevant to the intended comparison, including physical option distinctions if the producer has them. Partial data must declare an incomplete definition.

Two or more identical projected signatures are a **candidate** only if all are declared complete, valid, ready, live, supported (btree), and no member owns an identified or unknown constraint. Otherwise the group is unknown. An excluded constraint is never a drop candidate. Different ordering, inclusion, expression, uniqueness, operator class, collation, predicate, relation or options is not grouped. This detects *equal projected definitions* only, not covering/prefix relationships, semantic equivalence, functional dependencies, physical interchangeability or missing indexes.

For recorded zero-scan review, `stats.scans` and `stats.window_seconds` can be null. `stats.aligned` asserts that the index existed and statistics are valid and aligned for the entire stated window. An insufficient or unknown reset/alignment window produces unknown, even when scans is zero. Positive scans produce a distinct noncandidate reason; not all use is reflected in the scan statistic. Zero scans in a known sufficient window only identifies a review candidate. It says nothing about write cost, constraint support, rare queries, dependencies, partition hierarchy, seasonality or future usage.

### Plan records

Projected PostgreSQL JSON-plan fields are limited to Node Type, Plan Rows, Actual Rows (null or number), Actual Loops (null or integer), and child Plans. This is **not raw EXPLAIN JSON**, which can contain unsanitized predicates, values and relation names. Producer should map unknown node types to Other and remove everything outside this projection. Estimated mode forbids measured fields; observed mode requires paired actual fields when present. An actual loop count of zero is unexecuted/unknown. Actual Rows is the per-execution average for repeated nodes, so it must not be multiplied by Actual Loops when compared with Plan Rows.

A candidate requires divergence reaching both user-declared ratio and absolute row-count thresholds. Zero denominator is handled without outputting Infinity. Node types and threshold-not-exceeded are observations, not proof of efficiency; neither do estimated-only figures prove measured performance. No plan costs, elapsed times, buffer I/O, row estimates or sample quality are independently verified.

### Trace records

Every trace specifies route ID, context ID, exact small/large returned-row counts and thresholds. Every request repeats its route/context/ID, returned-row count, completion and success flags. Every query event explicitly repeats the corresponding request ID, contains a distinct invocation ID, and an opaque query signature ID. Global counters cannot be substituted. Missing replicates, mismatched context/correlation and incomplete/failed requests result in unknown. No events, or even one otherwise complete request with zero query events, means unknown: the producer declaration alone does not independently establish that instrumentation captured zero SQL calls. Identical conditions and instrumentation completeness are producer assertions, not independently verified.

For a query signature, candidate classification requires the minimum count among all large replicates to exceed the maximum small-replicate count by the declared proportional row delta, plus an absolute minimum repetition count. Medians and total SQL calls are also shown. This deliberately conservative criterion prevents one large outlier from producing a candidate. A candidate is correlated repeated-call growth, not proof of N+1 causation; a threshold-not-exceeded result does not establish absence. The analyzer never asserts API semantic correctness; that requires the future DB/API end-to-end acceptance protocol.

## Output interpretation

`candidate` means review suggested under the declared inputs and policy, `observed` means a measurement/projection statistic was reported but is not a product-pass claim, `unknown` means there is insufficient or inconclusive basis. Every output declares `offline_projection_unverified`, `database_connected=false`, `sql_executed=false` and `database_mutated=false`. Exit 0 means a projection was evaluated, **not** that a product passed. Exit 2 means the input or output could not be accepted. Future common evidence import must preserve these distinctions; never translate all exit-0 observations/candidates/unknowns into passed tests.

## Future local lab prerequisite — not yet implemented

Do not execute untrusted tests or connect to any DB before the coordinator proves the approved isolation boundary. The first local prototype needs an already installed, approved PostgreSQL binary/version and disposable isolated execution environment. Use a new unique temporary instance, no external network route/DNS, private socket/ephemeral endpoint, no inherited credentials, no mounts from real projects beyond separately approved read-only input, no production endpoints, synthetic fixture and per-run identity. Verify local target against explicit allowlist and attestation (run ID + schema/fixture hash), then reset/initialize exactly that owned instance per scenario. Limit wall time, resource quotas, rows and parallel workers. Prove termination and register cleanup; do not touch existing services, paths or processes. Missing isolation, binaries, ownership or fixture => blocked; never silently connect elsewhere. Keep non-network import-only profile usable without PostgreSQL.

DB module owns versioned synthetic schema, reset/initialization and independent state observations. API module owns scenarios, expected outcomes, authorized test identities and the HTTP contract. Core owns IDs, evidence and result status. Correlate a single request to its own SQL events and independent before/after business snapshots, excluding query text/bind values. Record observed rows and controlled fixture hashes, not secrets. Test HTTP-success / wrong write as failure; missing evidence/disabled database as blocked/indeterminate; not executed as NOT RUN. No assertion of true N+1 or business correctness from a projected count alone. Tests that write should run solely inside the approved disposable lab, never against production.

## Future production read-only profile — explicitly out of scope

Before adding any live collector: separate explicit target and scope authorization, least-privilege dedicated read-only role, exact supported server version, approved network/TLS configuration, fixed parameter-free collection templates and allowlisted schemas. Do not accept arbitrary user SQL or connection commands from a report. Collect bounded, necessary catalog metadata only (index definitions projected locally to opaque IDs, stats counters and bounded aggregate observations); require known reset/index lifetime evidence for zero-scan candidates. Set read-only transaction, statement/lock timeout and explicit query/cardinality limits; no full-table scans, user rows, SQL text, bind values, raw plan dumps, pg_stat_activity query, EXPLAIN ANALYZE, DDL, writes, vacuum, process termination, changes of settings, credential export or permission escalation. No automatic recommendations to add/drop/modify without independent workload evidence and isolated test. Catalog/permission limitations yield unknown. Read-only does not itself guarantee absence of performance effects or confidentiality leakage; refuse heavy/unbounded queries.

Any future EXPLAIN or plan timing work must start with sanitized local fixture or separately approved fixed safe read-only queries and be evaluated for locks/resource cost. This prototype neither runs nor claims readiness for that work.
