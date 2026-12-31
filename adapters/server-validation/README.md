# Synthetic server-input validation reference

Partial WakeQueue roadmap **#10**. Compare a bounded synthetic flat request
against explicitly supplied validation rules and a separately authored
expected response; then compare a supplied fictional response declaration
against the confirmed baseline. This is not an API client, fuzzer, exploit
tool, product validation collector, authentication probe, database/import
quality checker, or side-effect assessment. It neither calls a server nor
executes application code, SQL, commands, user regexes, or network requests.
It does not write files, change data, inspect an existing project or infer
any real validation policy. Every input and response is synthetic.

```sh
python3 -B validation_check.py < fixtures/hand-declared.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means the declaration was evaluated, including mismatch or unknown
outcomes; exit 1 means malformed/unreadable/over-limit input (or output
failure); exit 2 means unsupported arguments. All reports contain
`verification: "offline_unverified_input"` and `gate: "indeterminate"`.
A comparison match is not server correctness, and a mismatch is not
proof of a live application vulnerability. The reference is a standalone
declaration format, not a native CheckRun, collector or release gate.

## Frozen manifest v1

Exactly four root fields: integer `schema_version: 1`, `plan`,
`plan_sha256`, and `observations`. All nested object fields are explicit.
The plan must be independently created before preparing fictional
observations. Use `fixture_builder.py` as a manual example; it never
calls the evaluator or a real endpoint.

`plan`: exactly `source: "synthetic"`, `unknown_fields` ("reject" or
"ignore"), `accepted_status` (one chosen literal 200/201/204),
`rejected_status` (one chosen literal 400/422), `fields` and `cases`.
These exact status choices are the producer's narrow fictional contract,
not a recommended HTTP status for every application. It does not infer
200 versus 201 versus 204, or 400 versus 422, from the request. An observed
204 does not establish the error-capture completeness.

### Field rules

Each field has an opaque unique `id`, Boolean `required` and `nullable`,
and exactly one supported `rule` shape:

- `{"type":"boolean"}`: exact JSON Boolean.
- `{"type":"integer","minimum":1,"maximum":5}`: exact JSON integer, both
  bounds inclusive, signed bounded domain ±10^15. A Boolean is not an
  integer. No floating-point, exponent, numeric-string conversion or
  rounding.
- `{"type":"string","min_length":1,"max_length":3,"allowed_values":null}`:
  exact JSON string, inclusive length in Unicode scalar code points, not
  bytes or grapheme clusters. No trimming, case folding, normalization,
  regular expressions or coercion. The allowed-values field is null for no
  literal enum restriction or an explicitly nonempty array of unique exact
  string literals within the stated length/domain.

Field rules must have coherent, ordered min/max bounds; contradictory
lengths, invalid enum members and unsupported rule kinds are invalid input,
not validation failures. Lone surrogate escapes are invalid even if the
outer JSON bytes are valid UTF-8. Within the explicit scalar domain, a
wrong scalar type is a deterministic validation error; nested objects/
arrays, floating/nonfinite JSON numbers and out-of-domain scalar sizes are
unsupported declaration inputs, not tested error payloads.

Each case input is a flat object with scalar values (null, exact Boolean,
bounded integer, bounded string). The primary validation precedence is:

1. Required field absent -> `missing_required`. Optional absent accepted.
2. Present null -> `null_not_allowed` unless nullable (then accepted).
   Nullable does not mean that a required field may be absent.
3. Present nonnull wrong exact type -> `wrong_type`.
4. Integer outside inclusive bounds -> `below_min` or `above_max`;
   string outside inclusive lengths -> `too_short` or `too_long`.
5. String in-domain but outside explicit literal enum -> `not_allowed`.
6. For unknown input properties, the declared reject policy yields one
   `unknown_field` per extra alias; ignore yields none.

At most one primary error per field/property is computed. No partial
normalization or business-rule inference. All field errors are compact
`{"field_id":"opaque-id","code":"fixed-code"}` records, not free message
text. This contract does not judge whether rejecting or ignoring an
unknown property is desirable for a particular real application.

### Case expectations and correlation

Each ordered case has exactly `ordinal` (1..N in order), `input`, and
`expected`. Expected is exactly `status` (the plan's selected accepted or
rejected status) and `errors` (unordered primary field/code pairs). It
must be coherent: accepted status requires an empty set, rejected status
requires at least one pair; no repeated pair or multiple primary codes
on the same field. The expected set is supplied manually and can disagree
with the deterministic reference. A coherent mismatch is a synthetic
**reference-plan discrepancy** and prevents every dependent comparison with
the response; it is not a server rejection or failure.

The canonical SHA-256 digest is lowercase hex of
`{"schema_version":1,"plan":<validated full plan>}` encoded by
`json.dumps(...,sort_keys=True,separators=(",",":"),ensure_ascii=True)`
to ASCII bytes, no trailing newline. This retains order of arrays,
including case order and expected error lists (comparison itself ignores
error order), plus all explicit rules, inputs and expectations. It is a
digest of the declared representation, not proof of semantic identity,
real request identity, trusted capture or provenance. A producer can
fabricate both plan and digest. Freeze and retain the exact private plan.

Each observation has exactly `ordinal`, `plan_sha256`, `capture`,
`status`, `errors`. An ordinal must refer to the expected plan and occur
at most once. A validly shaped but differing claimed digest marks the
capture `mismatched_plan`, with both dependent comparisons unknown. It
does not become a mismatch against the wrong baseline. An unsubmitted
observation is `missing`. The producer may also declare `blocked` or
`not_run` with explicit null status and errors. A `recorded` declaration
has literal HTTP integer status 100–599 or null when unavailable. A
different supplied code (including 1xx or 500) differs from the expected
literal; this is not a claim a network response was terminal or observed.

Recorded `errors` is `{"coverage":"complete|partial|unknown","items":[...]}`
with fixed field/code pairs. Unknown coverage requires no listed items;
partial may be empty or a subset; complete may be explicitly empty.
Multiple distinct observed codes for one field are retained (they may
be unexpected) and other bounded field aliases are compared literally.
Duplicate identical pairs or unknown code vocabulary invalidate the
declaration rather than disappearing from the result. A known status with
unavailable error coverage is not enough for a passing response.

## Independent comparison dimensions

For each case first compare deterministic reference status and error set
with the independently supplied expected pair, giving a reference match or
mismatch. Only when both agree:

- Status comparison is matched, mismatch, or unknown. Known literal status
  discrepancy remains a mismatch even when error capture is incomplete.
- Complete error capture: exact unordered set comparison; extra or missing
  expected pairs cause mismatch. The reported missing-error count applies
  only to this declared complete set.
- Partial/unknown capture: a supplied unexpected pair is a known declared
  mismatch. An expected pair not supplied is unobserved, not proven absent,
  and is counted separately from missing errors. No known extra does not
  establish equality, even if all expected pairs were supplied in a
  partial list. Some fields remain indeterminate.
- Wrong reference baseline makes both dependent comparisons
  `not_evaluated`; missing/blocked/not-run/mismatched correlation leaves
  unknown, not a success or a statement of product failure.

Evaluation is complete only if every expected baseline is matched and
the compared status and complete error list are supplied for every case.
A complete comparison can include observed mismatches; incomplete
coverage remains partial even when another discrepancy is known.
`issues_declared` preserves a known reference or response mismatch;
otherwise partial yields `indeterminate`; complete without mismatch gives
`no_issues_declared`. None changes the independent gate.

## Bounds, visibility and controls

Input is one bounded UTF-8 JSON stdin document, maximum 1 MiB original bytes,
16 nesting levels, 100,000 values; integers have at most 20 digits before
conversion, values ±10^15. Maximum 64 schema fields, 128 input properties,
128 error pairs/list, 256 cases and observations, strings 256 Unicode scalar
code points, enum 64 literals, opaque identifiers up to 80 restricted ASCII
characters (no adjacent dots/trailing dot). The potential number of primary
field errors (schema fields plus unknown keys under reject policy) must fit
the same 128-pair output-domain bound. Unsupported arrays, objects,
floating/exponent/nonfinite numbers, malformed/duplicate JSON keys and
contradictory declarations are rejected. Output has a separate 1 MiB bound.

The public report contains only one-based case ordinals, fixed categories,
Boolean comparisons, bounded counts and reason codes. It does not reproduce
field names, input or response values, HTTP codes, message strings, plan
hashes, parser messages or paths. Counts/ordinals can still disclose
structure; immutable plans must be retained privately. No evidence is
authenticated. No general sandbox is implemented. The native common
result contract may later receive a separate reviewed synthetic mapping;
no conversion/automatic regression gate is enabled here.

The hand-authored fixture has 19 fictional cases: nine agreeing validation
and supplied response controls, two intentionally coherent wrong expected
baselines, a supplied 500 against the expected status with incomplete
errors, partial extra known error, complete missing error, absent/blocked/
not-run response, unrelated digest, and unavailable status with matching
errors. Tests also exercise ordinary Unicode code points vs normalization,
exact scalar types and bounds, unknown field policies, distinct observed
codes per field, exact status policy, schema/digest/coverage contradictions,
privacy canaries and input/CLI/output limits.

Remaining #10 work includes a separately authorized independent capture
method, real application/schema/error-code correspondence, negative and
boundary integration checks in an isolated test environment, and verified
evidence of the actual product response. This module deliberately never
attempts those operations.
