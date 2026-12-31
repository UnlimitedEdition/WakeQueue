# Declared review evidence (offline preparation)

Partial development item 38. This module aggregates a bounded local
declaration of frozen review contexts, case coverage, reviewer/implementer
labels, dispositions, findings and explicit rechecks. It does not perform a
review, discover source files, reproduce test results, validate a claim
against a database, authenticate an actor, establish actual independence,
adjudicate a finding, or authorize code changes or release. It is distinct
from the development evidence index (which points to reviewed project
documents) and from the import-only check-run contract (which evaluates
declared criterion/execution/evidence axes).

APIs: `parse_review_manifest(&[u8]) -> Result<ReviewManifest>`,
`evaluate_review_evidence(&ReviewManifest) -> Result<ReviewSummary>` and
`declared_scope_sha256(&[ReviewScopeItem]) -> Result<String>`.

## Frozen context and provenance boundaries

The [v1 manifest schema](../schemas/review-evidence.schema.json) has three
top-level members: `schema_version: 1`, `current` and `reviews`.
Every context, including the current one and **each individual review's
own frozen** `reviewed_context`, has exactly these fields:

- `scope`: unique items with `id` and boolean `required`. Nonempty,
  with at least one required case.
- `scope_sha256`: the deterministic digest of that declared scope.
- `source_sha256`, `criteria_sha256`, `environment_sha256`,
  `evidence_sha256`: producer-supplied digests of the frozen source,
  criteria, surrounding evaluation context and evidence, respectively.
  These are not recalculated from any actual source or evidence file.
- `implementer_label`: the producer's opaque implementer label.

The scope digest algorithm is explicitly reproducible. Sort entries by
their ASCII ID (not by input position); hash the following exact byte
stream with SHA-256:

```text
wakequeue-review-scope-v1\n
<id>\t<required or optional>\n
...
```

Here `\n` and `\t` represent one actual ASCII LF and tab. For each
sorted case append its ID, tab, the ASCII word `required` or `optional`,
and LF. Lowercase hexadecimal output is required. No spaces, extra newline,
or JSON text enter that hash. The evaluator checks the digest against the
supplied scope and compares actual case identities/required flags as well
as the digest across contexts. Reordering a scope list does not change
its declared identity, although local output ordinals follow input order.

A review is **current in this declaration** only when all scope/source/
criteria/environment/evidence identities and implementer label exactly
match the current context. Mismatches are reported separately. Altering
any of these does not silently transfer an earlier approval claim to
the new context. Even exact matching digests and the scope calculation
are not proof of authentic evidence, immutable provenance, or an actually
performed review.

Labels are canonical lowercase opaque tokens. The reviewer label must
differ from the review's declared implementer label to contribute to
distinct-label review coverage. Equality is same-label, and difference is
only a declared label relationship, not a verified separate person or
organization. Case variants cannot manufacture a distinct-label claim.
The report uses first-appearance reviewer ordinals, never raw labels.

## Review records and coverage

Each entry of `reviews` is one declared record, in the supplied order
(which is only producer-declared chronology, not a verified timeline):

- unique `id`, `reviewer_label`, own frozen `reviewed_context`;
- `disposition`: `approval_claimed`, `changes_requested`, or
  `inconclusive`;
- `coverage`: at most one entry per frozen case, with `case_id` and
  `state` (`reviewed`, `blocked`, `not_reviewed`). An absent entry
  stays `missing`; it is neither reviewed nor a negative product result.
  Optional cases cannot fill gaps in required coverage;
- `findings` and `rechecks`, defined below.

For each distinct reviewer label, only its latest **current-context**
record contributes to current distinct-label coverage and current
disposition counts. Earlier current records of that label remain visible
as superseded, not erased. A later stale-context record is not a new
current-context review. Same-label and stale-context records are visible
but never contribute to the current distinct-label union.

Current case reports count `reviewed`, `blocked`, `not_reviewed`,
and `missing` entries across those latest qualifying records. A required
case has a review claim if at least one such record says `reviewed`;
opposing or incomplete coverage remains visible in the other counters.
If every required case has some review claim, that is a **union of
declared coverage**, not proof of complete review by one reviewer.
Missing required cases remain in the denominator.

The count of current latest full-required approval claims is stricter:
an individual latest current-context distinct-label record must have
disposition `approval_claimed` and explicitly reviewed **every required
case**. A disposition with omitted, blocked or not-reviewed required
cases is a partial approval claim. Earlier/same-label/stale claims are
counted separately. The latest disposition may supersede an earlier
approval claim or request for changes without deleting the earlier
record or its findings. A full-required approval claim can still conflict
with unresolved blocking findings, including findings from that same
record or another reviewer. The separate conflict flag and unresolved
finding counts expose this; no aggregate approved/clean state is
synthesized.

## Findings and explicit rechecks

A finding has a globally unique `id`, `case_id` in the introducing
review's frozen scope, and declared `severity` (`blocking` or
`nonblocking`). The introducing record must explicitly have reviewed
or blocked that case. These are claims of observations, not independently
verified defects.

A recheck has `finding_id` and `state` (`resolved_claimed`,
`still_open`, or `inconclusive`). It can reference only a finding
introduced in an earlier record, and the rechecking record must
explicitly review that same case in its own frozen scope. Duplicate
rechecks of a finding in one record and forward/unknown references
reject the declaration. A disposition by itself never resolves a finding.

Every finding and every recheck are retained. The report's finding status
for the current context is:

| Status | Declared meaning |
| --- | --- |
| `outside_current_scope_reassessment` | The introduced case has no ID in the current scope. This is a remaining reassessment, not resolved or dismissed. |
| `open_claim` | No explicit recheck, or the latest recheck has current context, different labels and `still_open`. |
| `resolution_claimed_current` | The latest recheck matches current context, has different labels, explicitly reviewed the same case and declares `resolved_claimed`. Not actual verified resolution. |
| `re_review_required` | Latest recheck is stale, same-label or inconclusive. A later nonqualifying assertion cannot silently close the finding or mask a possible conflict. |

If a finding's case ID reappears in a different declared scope, an explicit
qualifying current recheck is still necessary to establish a resolution
claim for that context. A changed evidence/source/criteria/environment/
scope/implementer identity invalidates old resolution claims as current.
A later qualifying explicit `still_open` reopens an earlier claimed
resolution. A later same-label, stale-context or inconclusive recheck
requires reassessment rather than carrying an older claimed closure
forward. A review record being superseded as a disposition does not
erase its individual recheck; only the relevant explicit chronology
determines finding status.

Unresolved blocking and nonblocking counts include open,
re-review-required and outside-current-scope findings. They are
unresolved **claims**, not confirmed actual vulnerabilities. A current
full-required approval claim plus any unresolved blocking claim is
explicitly flagged. Other adverse dispositions remain visible.

## Input limits and report privacy

The parser accepts only UTF-8 JSON object encodings, required known fields,
integer schema version and string enum values. Duplicate members are
rejected using the original bytes. Bounds: 1 MiB input, up to 200 reviews,
500 cases in any scope, up to 500 coverage/finding/recheck entries per
review, 10,000 combined scope and review components. Scope, review and
finding IDs and actor labels are canonical lowercase ASCII tokens of
1–80 bytes, beginning alphanumeric; allowable subsequent characters
are lowercase alphanumeric, dot, underscore and hyphen, without double
dots or trailing dot. Digests must be 64 lowercase hex characters.
Scope, coverage, review/finding IDs and recheck references obey the
declared uniqueness and membership rules, beyond structural JSON Schema.
Direct Rust API declarations are also revalidated. An empty review
history is valid but establishes no coverage, review, approval or resolution.

Output uses ordinal references (current-scope order, each frozen scope
order, review chronology and finding introduction order), fixed
classifications and aggregate counters only. Raw labels, case/finding/
review IDs, digests, criteria, evidence content, paths and arbitrary
diagnostics are not returned. The same stored label gets the same
reviewer ordinal across records. Counts and associations may themselves
be sensitive. Keep declarations privately to correlate output; ordinal
positions are not durable identities across edits. The module cannot
determine whether records or earlier history were omitted.

All output has `verification=unverified_import` and
`gate=indeterminate`. These values cannot be upgraded by input claims.
Authenticating independent review, evidence provenance, complete history,
actual re-review and release decisions requires a separate trusted
workflow. This preparation includes only the supplied declarations.

The [example](../examples/review-evidence.json) is wholly invented: an
older approval claim and blocker, a current same-label resolution
assertion, and a current distinct-label full-required approval claim.
The old approval is stale, the same-label resolution does not close the
blocker, and the current approval claim conflicts with the unresolved
blocking claim. The independent gate stays indeterminate.
