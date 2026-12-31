# Synthetic adapter demonstration

Run the six reviewed offline adapters together against their **bundled,
fictional controls** using an already available Python 3.11+ interpreter.
From the repository root:

```sh
python3 -I -B -S adapters/demo-pack/demo_pack.py
```

No arguments choose adapters, commands, files, directories, URLs or
projects. This is an intentionally fixed product demonstration **not an
arbitrary adapter execution system, general plugin runtime, or production
audit**. It does not contact databases, APIs, payment services, registries,
websites or external tools.

## What it demonstrates

| Module | Fixed synthetic controls |
|---|---|
| PostgreSQL projections | Candidate and unknown observations under declared metadata; raw unsupported projection field rejected. No database connection, SQL execution, or verified vulnerability. |
| API workflow | Correct synthetic effect; correct HTTP 200 response accompanied by the wrong row detected; missing snapshot blocked; not-run preserved. No API call. |
| Translation parity | Equal declared dictionaries; missing/extra/duplicate keys and mismatched placeholders; unsupported brace format indeterminate. |
| Cargo lock diff | Unchanged declared graph; uniquely inferred transitive identity change without direct identity change; ambiguous reference inconclusive. No package authenticity or vulnerability claim. |
| LCOV coverage | Exactly 7 of 10 declared line entries hit; partial declarations hide percentage; empty report blocked. Not project-wide coverage. |
| Pricing arithmetic | 25 correct fictional reference cases; wrong expected calculation detected; unsupported interpretation indeterminate. No real charge, tax/legal assertion or production checkout. |

Each of the 18 controls has a frozen expected exit and essential report
status, counts and/or categories derived from the fixture specification and
the adapter's tests. A deliberately failing or blocked scenario matching its
expected classification is **matched_expected**, not an application pass.
If an actual result, exit or output format disagrees, the control is marked
mismatch. Timeouts, output overflow and subprocess errors remain separate.

The aggregate reports ordinal, fixed module/control/result labels and
allowlisted synthetic numeric or enumerated observations. It never copies
child stdout/stderr, paths, filenames, raw reports, input identities or
diagnostics. Every report has `source=synthetic_demo`,
`verification=unverified_input` and `gate=indeterminate`.
Exit 0 means all expected demo outcomes matched; exit 3 means the demo is
incomplete. Neither is an application release gate. Unknown CLI arguments
return 2 without echoing them.

## Execution boundary

The runner derives repository location only from its own checked-in location.
Only a fixed set of 25 reviewed source/fixture files is used. Their exact raw
SHA-256 pins are compiled into this runner and checked before any adapter
runs; no dynamic discovery, accepting report commands, installation or
external model invocation occurs. A changed or absent pin blocks the complete
demo instead of executing a changed script. Do not update pins automatically
after a source change; review the new bytes and fixture expectations first.
Use an exact checkout, preserving LF bytes for the included text files.
Line-ending conversion can invalidate a pin.

The selected local files are copied into one uniquely owned temporary
directory and the preflight must finish before any subprocess launch.
No adapter runs inside a user's application working tree. The six reviewed
scripts are launched using the current Python interpreter in isolated
interpreter mode (-I, -B, -S) with no shell and a minimal environment.
Each launch is limited to 10 seconds after process creation; stdout is
captured through a bounded 256 KiB pipe reader, stderr 16 KiB. An exceeding
or timed-out direct child is killed and its partial output discarded.
The temporary directory is removed on normal completion or handled failure.

These mechanisms are **not OS confinement or a proven process-tree
sandbox**. The interpreter, code in this checked-in runner and stable local
filesystem remain trusted. Parent directory links/mapped drives, concurrent
same-user tampering, OS process creation and hostile descendants are outside
the guarantee. No arbitrary or untrusted user code is accepted. No active
runner isolation gate, network isolation guarantee or native Windows
behavior is asserted. The reviewed scripts perform no network operations;
use strictly local checkouts and temporary files.

## Local tests

```sh
python3 -B -m unittest discover -s adapters/demo-pack/tests -v
```

The tests check the fixed allowlist, exact pinned input, absent/modified
fixture refusal before launches, symlink rejection, actual bounded
child timeout/output controls, invalid/mismatching output privacy and
two actual CLI runs against the staged reviewed files. Test-only bounded
child snippets are not part of the CLI's permitted cases. No GitHub Actions
or paid services are involved.

Validation compares the selected essential fields and expected synthetic facts
for each fixed control. It is not exhaustive validation of every field in
a child report. Fields not used by a control are not copied into the aggregate;
no child report is promoted to verified evidence.
