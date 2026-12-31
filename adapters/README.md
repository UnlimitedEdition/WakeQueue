# Offline adapter prototypes

These explicitly invoked, standard-library Python reference evaluators are
**source-checkout** tools, not installed execution plugins or trusted evidence
collectors. They consume bounded, already supplied synthetic or redacted data.
They do not connect to a database, execute SQL, visit a website, send mail,
make a charge or alter a project. Their output cannot be submitted as verified
evidence. A shared ordinal reference now projects explicitly to CheckRun;
one explicit [browser observation mapping](result-contract/BROWSER-MAPPING.md)
is reviewed, along with a [synthetic workflow composition](result-contract/WORKFLOW-COMPOSITION.md);
other producer mappings and a genuinely isolated live laboratory remain
separate work.

| Directory | Initial scope | Current limitation |
| --- | --- | --- |
| [postgres](postgres/README.md) | projected index metadata, execution plan shape, correlated query-growth candidates | no actual PostgreSQL collector; candidate does not mean change an index |
| [api-workflows](api-workflows/README.md) | captured synthetic HTTP response plus independent before/after row states | no real API or DB; both captures must match the full frozen plan |
| [i18n](i18n/README.md) | declared dictionary keys, placeholders and fallback graph | no runtime or natural-language validation |
| [cargo-lock](cargo-lock/README.md) | declared Cargo lock-graph changes | no package execution or authenticated source |
| [coverage](coverage/README.md) | LCOV record consistency and supplied counts | no instrumentation or total-repository coverage claim |
| [pricing](pricing/README.md) | declared integer money, tax and coupon arithmetic | no legal advice or real billing |
| [advisories](advisories/README.md) | exact literal match against a supplied synthetic advisory list | no present-day security or safety claim |
| [calendar](calendar/README.md) | declared recurrence and time-zone arithmetic | no actual job scheduling or frozen time-zone database |
| [data-quality](data-quality/README.md) | declared normalized-row and import policy evaluation | no live DB/import, schema inference or mutation |
| [seo](seo/README.md) | technical crawl metadata and SSR/rendered snapshot comparison | no browser, crawler, HTTP header or index verification |
| [db-growth](db-growth/README.md) | adjacent declared table/index size observations | no DB connection, telemetry or forecast |
| [job-observation](job-observation/README.md) | expected job occurrences versus declared capture windows | no actual jobs, cron or observed live log |
| [doc-links](doc-links/README.md) | relative Markdown links within a declared tree | no target filesystem reads, URLs, snippet execution or full Markdown grammar |
| [license-inventory](license-inventory/README.md) | declared component/notice consistency | no SPDX validation or legal/redistribution approval |
| [responsive](responsive/README.md) | declared viewport/overflow/touch/sticky measurements | no actual browser or every-width coverage claim |
| [schema-drift](schema-drift/README.md) | normalized declared schema/documentation comparison | no database queries, live metadata or verified schema |
| [browser-observations](browser-observations/README.md) | explicitly declared console, page, HTTP and link observations | no browser execution, navigation or actual route observation |
| [index-compatibility](index-compatibility/README.md) | literal declared B-tree shape preservation before/after | no SQL execution, optimizer behavior, DDL advice or actual migration verification |
| [result-contract](result-contract/README.md) | shared bounded ordinal result-envelope reference and private native projection | no automatic adapters, runner, authentication or trust promotion |
| [route-coverage](route-coverage/README.md) | declared route/role/device/locale/state matrix coverage | no actual route discovery, permissions, devices or live browser proof |
| [restore-observation](restore-observation/README.md) | declared correlated restore steps and table count/digest snapshot comparison | no backup/restore execution, database access, isolation or actual data integrity verification |
| [distribution-integrity](distribution-integrity/README.md) | supplied synthetic bytes hash/size versus declared manifest | no actual artifact collection, authenticity or release certification |
| [visual-regression](visual-regression/README.md) | explicit small RGBA arrays, masks and exact integer pixel thresholds | no screenshot capture, actual device comparison, perceptual or visual-quality claim |
| [lock-observation](lock-observation/README.md) | declared transaction/wait chronology and threshold bounds | no database monitor, root-cause/deadlock diagnosis or operational commands |
| [data-purpose](data-purpose/README.md) | declared field-purpose and lifecycle documentation references | no actual data discovery, lifecycle execution or legal compliance determination |
| [secret-observation](secret-observation/README.md) | fictional reserved canary observation and policy counting | no real secret scan, credentials, provider patterns or exposure assessment |
| [accessibility-contrast](accessibility-contrast/README.md) | bounded opaque sRGB contrast ratio intervals and declared thresholds | no real page/text categorization, alpha compositing or WCAG conformance claim |
| [server-validation](server-validation/README.md) | synthetic scalar reference policy and declared response comparison | no endpoint execution, authentication, database effects or actual server validation claim |
| [export-observation](export-observation/README.md) | synthetic correlated export row/field and count comparison | no export execution, actual personal data, authorization or data-rights claim |
| [idempotency-observation](idempotency-observation/README.md) | declared replay responses, effect attribution and result stability | no actual request/replay, concurrency, payment, database or verified effect claim |
| [complexity-metrics](complexity-metrics/README.md) | exact graph metrics on explicitly supplied normalized synthetic control-flow multigraphs | no actual source-code parsing, executable-path or quality claim |
| [api-compatibility](api-compatibility/README.md) | directional declared request/response structural inclusion | no actual HTTP endpoint, client, OpenAPI parser, authentication or release proof |
| [dependency-resilience](dependency-resilience/README.md) | synthetic dependency condition, fallback and final outcome comparison | no actual faults, circuit breaker, dependency requests or live resilience proof |

The [synthetic demo pack](demo-pack/README.md) runs a fixed set of known
reviewed source scripts and bundled fixtures (with exact digests). It is not
a general-purpose plugin runner and cannot verify a real system.

From the source checkout run the built-in offline test suites with Python 3.11+:

```sh
python3 -B scripts/check_offline_adapters.py
```

See individual directories for precise input contracts and exit semantics.
Results represent only the supplied artifact, not authenticity of its source.
Use strictly local, explicitly selected files. Never provide sensitive data,
production credentials, raw queries, or real customer data. No external
adapter execution is enabled by the Rust CLI.
