# Explicit browser-observation to common ordinal mapping

This combines only the reviewed #21 browser-observation **declaration report**
format v1 and the common ordinal-result reference contract v1. It does not
start or import the browser evaluator, discover routes, collect logs, invoke
commands, open URLs, inspect a server, or verify any evidence. It is not a
general report mapper. The only runtime module dependency is the explicitly
named local `result_contract` reference. No adapter discovery, arbitrary
code loading or queue changes occur. Both tools remain preparatory; no
verified gate is available.

In the eventual shared result-contract directory (where the approved
`result_contract.py` is alongside this script):

```sh
python3 -B browser_mapping.py < fixtures/browser-negative.json
python3 -B -m unittest discover -s tests -v
```

For isolated development before integration, set Python's module search path
explicitly to the separately reviewed reference-contract directory. The
module itself does not alter that path. Exit 0 means a valid supplied report
was mapped to declarations; exit 1 means rejected/unreadable input; exit 2
means unsupported arguments. No private-envelope CLI export is available.

## Independently planned input v1

Exactly four fields: integer `schema_version: 1`, `mapping_plan`,
`mapping_plan_sha256`, and the already supplied `report`. The caller must
freeze the mapping plan **independently of the resulting report** before
review/capture and retain the private corresponding source manifest and
criterion policy. It must not construct the plan from the report under
review.

`mapping_plan` contains exactly:

- `source`: `synthetic` or `recorded_declaration`, the source's own
  declaration label, not authenticated provenance.
- `context`: explicit null, or the native four-field CheckRun context
  discussed in the common contract: `base_commit` (40/64 lower-hex),
  `criteria_sha256`, `input_sha256`, `environment_sha256` (64 lower-hex
  each). No value is generated or verified here. Maintain a private mapping
  of expected cases to source policies and scope; appropriate criteria and
  input digests must correspond to that mapping if a caller uses native
  context. Do not invent a context to obtain a projection.
- `expected_cases`: nonempty ordered array of exactly `{"case":i,
  "required":boolean}` where i ranges from 1 through N, at most 256, at
  least one required. These are the expected-case positions and requirement
  flags of the independently frozen source plan, not the contents of a later
  report. The source report cannot create, remove, or reorder positions.

Hash canonical `{"schema_version":1,"mapping_plan":<validated plan>}` with
SHA-256: JSON sorted object keys, compact separators `(",",":")`, ASCII
encoding via `ensure_ascii=True`, no newline, array order preserved. Supply
its lowercase hexadecimal digest as `mapping_plan_sha256`. Changing source,
required flags or context invalidates the old plan digest. This binds a
declaration only. The v1 source report does not contain its original
private manifest digest or route/state identities. Consequently matching
case count, source label, ordinal order and flags **cannot establish the
report corresponds to the same actual underlying route, state, policy or
capture**. A producer can fabricate a matching report, plan and digest;
retain the independent original for private review. Context, when supplied,
is likewise unauthenticated.

`report` must be an evaluated v1 `browser_observation_matrix` declaration,
including its fixed `verification: "unverified_input"`,
`gate: "indeterminate"` markers. Its source and all expected case positions
and required flags must match the independent plan. Invalid, absent,
unsupported, malformed or inconsistent source reports are rejected; no empty
success is fabricated. The mapper validates the exact report, case, category,
count, detail and code shapes in the reviewed source format, including
recorded vs unavailable/missing/not-run cases; event-list presence;
classification count totals; case/global/required findings and verdicts;
complete-capture counts; unknown-event/capture/policy totals; bounded
detail code, position, category and status values; and count relationships
for emitted/capped details, including a per-case bound on visible unknown
policy declarations. An omitted policy unknown from another case cannot
be reassigned to a visible case. Visible event-policy unknown findings and
visible category-policy unknown findings share the same per-case category
allowance. Omitted network-only unknown codes must fit remaining network
unknown-event slots, and omitted event-policy unknown codes must fit the
maximum remaining capacity of eligible unknown-policy categories. In
console/page categories a declared null policy permits only unknown event
classifications with the policy-unknown reason; a known classification or
visible identity-unknown event disallows that category as an unknown
policy. A zero-event error category may still have unknown policy. Network
unknown default policies can coexist with explicit target overrides and
known classifications. The mapper bounds both the minimum mandatory and
maximum possible omitted policy-event counts over eligible category
subsets per case, without choosing or inventing any omitted detail.
These are necessary consistency bounds, not exhaustive reconstruction of
the omitted records. Where detail records are capped, the mapper
retains and checks essential declared totals, not the contents or accuracy
of omitted details; it cannot independently verify policy or collection
completeness even with a non-capped report. No raw source IDs, URLs, messages,
paths, or diagnostic text are accepted as part of this normalized report.

## Fixed mapping and public report

Each independent original case i creates **two different criteria** in the
common plan, with that case's required flag on both:

| Common ordinal | Declared criterion |
| --- | --- |
| 2i−1 | Policy conformity of classified supplied observations |
| 2i | Completeness/classifiability under the supplied observation and policy declaration |

A recorded case maps the first criterion to completed fail if any known
declared issue exists, otherwise completed indeterminate if the source has
unknowns, otherwise completed pass. The second is completed indeterminate
if unknowns exist, otherwise completed pass. A partially classifiable
case with a known defect therefore retains **both** a fail and a separate
indeterminate criterion. Criterion counts are not defect counts and the
number of generated checks is not independently observed coverage.
Recorded evidence is present but unverified, not verified/measured.

Missing capture produces no submitted results for either position. Blocked
capture maps both to blocked/indeterminate/missing, with fixed
`input_unavailable` meaning the observation input is unavailable, not an
inferred tool/environment/underlying failure reason. Explicit not-run maps
both to not_run/indeterminate/missing with skipped reason. Optional
unknowns remain visible. Origins are demo for synthetic and reported for
recorded_declaration. No mapper output asserts measured/verified evidence.
Demo controls cannot resolve non-demo criteria or create a non-demo
issue verdict in the common summary. Declared findings from fictional
controls remain visible under demo counts and source-declaration labels.

The public CLI output is an object with schema/version/type, fixed
`verification: "offline_unverified_input"`,
`gate: "indeterminate"`, `mapping_status: "evaluated"`, source label,
source case and required case counts, explicitly declared source verdicts
and evaluation, source issue/unknown/information counts, and
`common_summary` (the shared reference redacted ordinal summary).
These source counts are distinct from common two-criterion counts; do not
sum them. On rejection the object instead contains fixed reason_code and
`mapping_status: "rejected"` (no case counts or summary). No raw source
report, context/digest, route/state/event identities, URL, message, detailed
HTTP status, command or parser message is emitted. Counts and positions
can still reveal structure; review before sharing.

The explicit private library function
`private_envelope(data: bytes)` revalidates the supplied wrapper and returns
an in-memory common envelope with the checker plan and its canonical plan
digest. The expected list is derived only from the independently supplied
plan. This private representation may contain the caller's context; it
is not the public summary. The common `private_check_run` function can
then explicitly project it to native CheckRun v1, only when nonnull context
is supplied, with evidence validity at most unverified. No automatic
execution, artifact persistence, or release decision occurs. Common plan
identity cannot distinguish underlying source policy if its private context
is missing or misdeclared. The native import's declared verdict is not
the standalone source/common declaration verdict, and independent gate
remains indeterminate.

## Limits and reproducibility

Wrapper cap 4 MiB UTF-8 JSON, nested canonical normalized source report cap
3 MiB, depth 24, 200,000 JSON values, integers no more than 20 digits before
conversion, 256 source cases (512 common criteria), 1,024 category events,
20,000 total declared events, at most 1,000 emitted source details and
bounded consistent omitted counts. Reject duplicate JSON members, floats,
nonfinite values, invalid UTF-8, unrecognized shapes and inconsistent counts.
Output cap 1 MiB. No automatic truncation to a successful partial report.
This is a fixed reference contract, not an arbitrary untrusted-code
sandbox.

The bundled browser-positive/negative/incomplete wrappers contain synthetic
reports from the existing #21 test manifests; expected positional requirement
flags were independently written for these controls. The capped wrapper
has 1,024 fictional unexpected console events, 1,000 emitted details and
24 omitted. A second capped-policy wrapper has two cases: one visible
unknown event in the first, one omitted unknown policy in the second,
and confirms that moving that policy finding into the first case is rejected.
Two additional capped controls reject a network-only unknown code when
only a console unknown event remains, an omitted policy-event code with
no unknown-policy category available, and inconsistent visible categories
requiring more unknown policies than the case declares. Additional controls
reject moving a policy-unknown category into error groups with a known
classification or visible identity-unknown event, preserve valid unknown
policy on zero events and network overrides, and reject omitted policy
reason demand below the mandatory remaining error-event minimum.
The **fictional-recorded-negative** wrapper tests the
recorded_declaration label with invented context hashes; it is still fictional
and no browser was run. Fixture generation invoked only the fixed reviewed
offline evaluator on those synthetic inputs, outside this mapper.
The tests run solely the fixed normalized reports, deliberately alter
source/plan shapes and counts, and verify redaction and common/native
projection rules. No existing adapter code, demo pins or live configurations
are changed.
