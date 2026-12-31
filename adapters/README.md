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

From the source checkout run the two built-in offline test suites:

```sh
python3 -B scripts/check_offline_adapters.py
```

See individual directories for precise input contracts and exit semantics.
Results represent only the supplied artifact, not authenticity of its source.
Use strictly local, explicitly selected files. Never provide sensitive data,
production credentials, raw queries, or real customer data. No external
adapter execution is enabled by the Rust CLI.
