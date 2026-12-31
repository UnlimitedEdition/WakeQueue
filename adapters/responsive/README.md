# Responsive snapshot matrix (preparatory evaluator)

Partial roadmap item 18. Standard-library Python 3.10+ evaluates one
explicit local matrix of **supplied synthetic or recorded declarations**.
It performs no browser launch, screen capture, DOM/CSS measurement, URL
request, application execution or production access. It does not establish
that an actual route, device or viewport was tested.

```sh
python3 -B responsive_check.py < fixtures/positive.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means the input was evaluated, not that a product or the declared
criteria passed. Exit 1 means invalid/unsupported input, exit 2 means
unsupported CLI arguments. Report verdicts are only a comparison of the
declared measurements with the declared policy. The gate is always
`indeterminate` and verification always `unverified_input`.

## Version 1 explicit manifest

See [positive.json](fixtures/positive.json) for the exact data shape.
Top-level fields are exactly:

- `schema_version: 1` and `source`: `synthetic` or
  `recorded_declaration`. Neither is independently verified.
- `policy`: declared `document_overflow_tolerance_px`,
  `primary_clip_tolerance_px`, `minimum_touch_width_px`,
  `minimum_touch_height_px`. Tolerances 0–8 CSS px; target minima
  1–128 CSS px. These are supplied project rules, not a general
  accessibility certification.
- `expected`: a nonempty list of unique case keys. Each case declares
  opaque `route_id`, `state_id`, integer `width_px` (320–3840),
  integer `height_px` (200–4320), boolean `required` and
  `primary_action_required`, and integer `touch_target_count` and
  `scroll_container_count`. There must be at least one required case.
- `observations`: zero or more unique exact case keys from the expected
  list. Unknown or duplicate keys reject the manifest, not silently
  expand the matrix. The same requested width with another route,
  state or height is a different case.

Every observation has the same four key fields and:

- `capture`: `recorded`, `blocked` or `not_run`. All measurement
  fields must be null for blocked/not-run. A wholly absent observation
  is missing. A recorded observation may contain individual unknown
  measurements as null.
- `viewport_width_px`, `viewport_height_px`: the separately declared
  captured viewport dimensions. If unavailable or not exactly the
  requested dimensions, the remaining measurements are uncorrelated
  with the case; no policy mismatch is attributed to that requested case.
- `document_client_width_px`, `document_scroll_width_px`: compare the
  document's scroll width with its own client width (not the requested
  window width). A positive delta **greater** than the declared tolerance
  is a document overflow finding. Zero client width, client width
  exceeding viewport, or scroll width below client width is inconsistent.
  Missing/inconsistent dimensions are unknown.
- `primary_action`: null or a record with `visible`, `clipped`,
  and `obstructed` (each true/false/null), plus `rectangle` (null or
  x/y/width/height fields in CSS pixels in the viewport coordinate
  system). When the case declares a primary action, hidden, clipped,
  obstructed, zero area or rectangle outside the declared viewport beyond
  primary tolerance are distinct issues. Missing evidence is unknown.
  Rectangle arithmetic does not independently establish paint, clipping,
  occlusion, usability, accessibility or correct scroll position.
  Cases that do not declare a primary action must not supply one.
- `touch_targets`: null or records with unique one-based `ordinal`
  within the declared target count and `width_px`, `height_px` (each
  numeric/null). Each available dimension below the declared threshold
  is a separate known issue; absent measurements or target ordinals
  are unknown. No undeclared target is evaluated.
- `scroll_containers`: null or records with unique declared `ordinal`,
  `kind` (`intentional`, `unintentional`, `unknown`), and
  `client_width_px` / `scroll_width_px` (numeric/null). The same
  overflow tolerance is applied to internal width differences.
  Intentional internal scrolling is informational, never automatically
  a document overflow. Known unintentional internal overflow is a separate
  issue; unknown kind, absent/inconsistent widths and missing ordinals are
  unknown. No absence of other containers is inferred.
- `sticky_overlap`: explicitly supplied true/false/null. True is a known
  declared overlap, null unknown. No computed intersection is fabricated.

Numeric pixel measurements are integers or fixed decimal literals with one
or two decimal places, no exponent. Calculations use exact integer
hundredths of a CSS pixel. Requested dimensions are integer labels; a
producer must choose its own consistent measurement and rounding process.
Zero declared elements means no such element expectations; a null or empty
list in that category does not establish coverage of untargeted UI elements.

## Evidence and limits

`verdict` summarizes all declared cases; `required_verdict` summarizes
only required cases. A known issue stays a failure even if other evidence is
missing. A case with unknown/missing/blocked/not-run evidence and no known
issue is indeterminate, not falsely green. Advisory failures remain visible
in the all-case verdict and separate counts. No matrix verdict opens a gate.

Per-width summary distinguishes declared capture records from records whose
supplied viewport values match the requested width **and height**. Matching
does not authenticate the capture. Only the explicitly listed matrix is
assessed. The eleven synthetic widths in the positive example are 320,
360, 390, 768, 1024, 1280, 1440, 1920, 2560, 3440 and 3840 CSS px.
They do not measure every intermediate width, breakpoints, physical displays,
all pages, browser engines, devices or UI states.

Output uses 1-based case positions in the expected list, fixed codes,
declared dimensions, booleans/counts and element ordinals only. It does not
copy route/state IDs, content, URLs, rectangles, raw measurements or parser
diagnostics. Numeric differences in findings are integer hundredths of a
pixel. Keep the input privately to correlate ordinals. Counts and positions
can still describe product structure; review aggregate reports before
sharing.

Bounds: 2 MiB UTF-8 JSON, nesting 16, integer literals 20 digits,
decimal literals 20 characters and at most two places, 1–256 expected
cases, up to 256 observations, 0–128 touch/scroll elements per case and
20,000 total declared elements; identifiers at most 80 safe ASCII
characters; observed viewport dimensions 0–10,000 integer pixels;
measurements 0–100,000 px (signed for rectangle coordinates). At most
1,000 detail findings are emitted; totals and omitted counts remain exact.
Malformed, unsupported and out-of-bounds input is indeterminate with a fixed
reason code, not a false zero-count success.

The synthetic fixtures exercise an internally consistent 11-width matrix,
document/internal overflow and action/touch/sticky issues, missing/blocked/
not-run and wrong-viewport evidence, and requested widths outside the cap.
This evaluator is not a browser QA suite, WCAG audit, performance benchmark,
live-site test or active adapter execution boundary.
