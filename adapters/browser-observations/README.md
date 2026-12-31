# Browser observation matrix (offline preparation)

Partial roadmap item 21. A standard-library Python 3.10+ evaluator compares
an explicit expected route/state/occurrence matrix with supplied synthetic or
recorded declarations of console errors, page errors, terminal HTTP
observations and link-target observations. It does not start a browser,
capture the console, open links, inspect a repository, crawl, make requests
or validate a live application. Examples are fictional. A declared result
is not independent evidence.

```sh
python3 -I -B -S browser_observations.py < fixtures/positive.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means valid declarations were compared, including reported issues
and unknowns; exit 1 means malformed/unavailable/unsupported/over-limit
input, and exit 2 unsupported CLI arguments. Verification remains
`unverified_input` and gate always `indeterminate`.

## Version 1 input

Every object has exactly the specified fields, including explicit nulls;
unknown keys and duplicate JSON members are rejected. See the three
[fixtures](fixtures/) for complete examples.

- Top level: `schema_version: 1`, `source` (`synthetic` or
  `recorded_declaration`), `expected` and `observations` arrays.
- Expected case: opaque private `route_id`, `state_id`, integer
  `occurrence` (1–512), boolean `required`, and `policy`. Each exact
  route/state/occurrence key is unique and at least one case is required.
  A repeated visit must be declared with its own occurrence.
- Policy object has exactly four categories: `console_errors`,
  `page_errors`, `http_requests`, `links`. The two error policies are
  null (unknown) or arrays of unique private IDs of explicitly permitted
  error observations; an empty array explicitly permits none.
- A request/link policy is null (unknown) or an object with
  `default_response` and `targets`. Default allows all terminal
  responses in 200–299 (`success_only`) or 200–399
  (`success_or_redirect`), denies any unlisted target/outcome
  (`deny_unlisted`), or is null (no general unlisted-target policy).
  All explicit defaults reject undeclared network errors.
- Each target rule has a unique private `target_id`, a unique integer
  `allowed_statuses` array (200–599), and boolean
  `allow_network_error`. A target rule replaces the default: an expected
  401 does not also allow 200/404 unless those are explicitly listed.
  An empty statuses array allows no responses. An allowance never requires
  an event to occur. This is explicit policy accounting, not a claim that
  a status is objectively correct for the application's intent.
- Observation: exactly the same case key, `capture` (`recorded`,
  `blocked`, `not_run`), and `categories`. Unknown/duplicate
  observation keys reject input. For blocked/not_run, categories must be
  null. A completely absent observation is missing.
- Recorded case: four category objects each with `completeness` and
  `events`. Completeness is the producer's own declaration:
  `complete`, `partial` or `unknown`. Complete requires an event
  array, possibly empty; partial/unknown permit a supplied array or null.
  Supplied events are evaluated even when coverage is incomplete.
  Capture completeness is not proof that collection actually occurred.
- Console/page error event: private `event_id` (null if unknown), and
  opaque `message` (string/null). These lists are intended for errors
  only, not console info/warnings. The producer supplies the category
  and normalized identity; the evaluator cannot verify that the message
  actually corresponds to the identity.
- HTTP/link event: private `target_id` (null if unknown), opaque
  `url` (string/null), `outcome` (`response`, `network_error`,
  `unknown`), and `status_code` (100–599 integer/null). A non-null
  status requires response; a response without status is unknown.
  100–199 is unknown because it is not a terminal response. URLs are
  never parsed or accessed. Event arrays are ordered occurrences and may
  repeat an identity; each occurrence has its own evidence ordinal.

## Interpretation

Error events with an explicitly allowed identity count as expected. An
unlisted error under a known error policy is unexpected. Unknown identity
under a nonempty allowlist is unknown; an explicitly empty allowlist makes
any declared error unexpected regardless of identity. Null policy never
produces a pass.

For requests and links, exact target rules take precedence over default.
If identity is unavailable and overrides exist, no default is applied:
the applicable rule could differ. If no overrides exist, the explicit
default can classify by response/outcome alone, not by target correctness.
With a null default, the category is policy-incomplete even if all supplied
events match explicit target rules; unlisted targets have unknown policy.

A permitted terminal 2xx/3xx response is normal under the declared rule.
A specifically permitted 4xx/5xx response or network failure is an
informational expected error, not evidence of a real application failure.
Known status/network policy violations and unexpected console/page errors
remain explicit issues. Unknown status, outcome, applicable policy,
identity, incomplete capture, and missing/blocked/not-run cases remain
unknown. This model cannot verify redirects/final destinations, link
correctness/content, all requests, event multiplicities beyond supplied
occurrences, event order/timing, or whether errors were collected from
iframes, workers, service workers or an actual browser.

`verdict` summarizes all declared cases; `required_verdict` only required
cases. Issues take precedence over unknown evidence; without an issue,
unknown evidence is indeterminate. Thus an advisory-only issue is visible
even if required verdict is pass. `evaluation=complete` indicates no
unknowns in the supplied comparison, and can include failures.
`declared_complete_capture_count` counts cases whose recorded category
completeness labels are all complete, not measured real-world coverage.
No report establishes a verified pass or opens a release gate.

## Privacy and bounds

The report contains fixed categories/codes, case positions in the expected
array, event positions within their category, booleans and counts, and
bounded HTTP status integers on relevant findings. It never reproduces raw
routes, state IDs, event/target IDs, URLs, messages, paths, exception text
or argument values. Keep the private manifest to correlate positions.
Aggregate counts may still disclose structure; review before sharing.

Limits: 2 MiB raw UTF-8 JSON, 16 value levels, 200,000 JSON values,
20-digit integers (no floating-point/exponent/non-finite numbers), 256
expected cases/observations, 1,024 events per category/20,000 total,
256 rules per category/20,000 total (including status entries), 2,048
characters per opaque annotation, identifiers at most 80 safe ASCII
characters (no '..' or trailing dot). No NUL or unpaired surrogate in
raw annotations. At most 1,000 detailed findings are emitted; exact total
counts and omitted detail count remain. Maximum output 3 MiB.
Invalid inputs produce fixed codes and indeterminate verdicts, no hidden
zero-error success.

Fixtures: positive includes exact expected authorization/not-found responses
and deliberate error allowances; negative includes unexpected errors,
HTTP 500, broken link 404, unknown policy and partial evidence; incomplete
contains missing/blocked/not-run captures and unknown/nonterminal response
evidence. Complete roadmap coverage still requires independently collected
browser traces, network and link validation, error classification reviewed
against the intended product and roles, real browser/device checks and
a verified execution boundary.
