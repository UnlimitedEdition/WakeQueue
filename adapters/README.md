# Offline adapter prototypes

These explicitly invoked, standard-library Python reference evaluators are
**source-checkout** tools, not installed execution plugins or trusted evidence
collectors. They consume bounded, already supplied synthetic or redacted data.
They do not connect to a database, execute SQL, visit a website, send mail,
make a charge or alter a project. Their output cannot be submitted as verified
evidence. The common CheckRun integration and a genuinely isolated live
laboratory remain separate work.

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
