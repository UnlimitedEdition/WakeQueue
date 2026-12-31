# Comparing imported check declarations

The v1 evidence contract can compare declarations from two bounded, validated
`CheckRun` documents. Context equality does **not** establish a fair empirical
experiment, comparable machine conditions, or better software. Both documents
are untrusted even if their producers claim measured and verified evidence.

## Matching rules

`compare_declared(left, right)` validates both documents again, evaluates their
separate aggregate summaries, and compares:

- the declared base commit;
- the declared criteria, input and environment SHA-256 digests;
- the declared adapter identifier and version;
- the complete map of expected case IDs to their required/optional flags.

Array order is irrelevant for the expected case map. The map must match exactly:
identical counts or matching IDs with changed required flags are not enough.
The measured results, evidence claims and coverage may differ; these remain in
separate aggregate summaries and do not change the declared context label.
An invalid run is rejected, including any missing mandatory context field.

## Output

`declared_context_match` is true precisely when all those **declarations** match.
It is false if one or more differ. The `mismatches` array lists only the following
fixed codes in this order when they apply:

1. `base_commit`
2. `criteria_sha256`
3. `input_sha256`
4. `environment_sha256`
5. `adapter_id`
6. `adapter_version`
7. `expected_cases`

`left` and `right` contain the same fixed-count `CheckSummary` records produced
by the import evaluator. Their names describe argument order, not chronology.
Neither the differing values nor case IDs, digests, paths, or log content are
included. Each summary and the comparison itself always report
`verification: "unverified_import"` and `gate: "indeterminate"`.

## Limits and non-goals

This is a partial implementation of the context-comparison part of development
item 87; it is not an independent evidence verifier, experiment runner or model
ranking. The v1 envelope has no independently authenticated model identity,
resource budget, actual test definition or actual input bytes. Digest equality
compares supplied strings; their correspondence to real data is not proven.
An all-zero syntactically valid digest, for example, conveys no authenticity.
Even a true declared context match cannot authorize a pass, name a winner,
compute savings, or assert that measurement conditions were genuinely equal.

No external command, network request, evidence attachment, or queue update
is needed. More complete experiment manifests and trustworthy verification
require a separately designed and reviewed versioned contract.

The local CLI accepts two explicit regular inputs with the same bounded,
import-only file reader as `check`:

```sh
wakequeue check-compare --left examples/check-run.json --right examples/check-run.json
```

Exit 0 means a declaration comparison was emitted (even for mismatches), not a
pass. An invalid input returns exit 1 and a fixed sanitized error. No queue is
read or changed and no input or adapter is executed.
