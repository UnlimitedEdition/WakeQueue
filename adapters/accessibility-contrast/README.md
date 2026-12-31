# Opaque sRGB contrast comparison (offline preparation)

Partial roadmap item 20. This standalone Python 3.10+ standard-library
evaluator performs deterministic color-pair contrast arithmetic on explicit
caller-supplied **8-bit opaque sRGB** values, with a declared threshold
category. It does not discover or inspect pages, CSS, screenshots, DOM,
computed styles, fonts, actual adjacent colors, accessibility trees or
contrast exemptions. It does not run a browser, network, assistive
technology, or make a WCAG conformance determination.

The arithmetic uses the sRGB relative luminance and contrast definitions in
the [W3C WCAG 2.2 Recommendation, 12 December 2024](https://www.w3.org/TR/2024/REC-WCAG22-20241212/),
and numerical minimum thresholds from
[1.4.3](https://www.w3.org/TR/2024/REC-WCAG22-20241212/#contrast-minimum)
and [1.4.11](https://www.w3.org/TR/2024/REC-WCAG22-20241212/#non-text-contrast).
These references establish the math and conditional criteria, not an
assertion that a supplied color pair falls within their real-world scope.

```sh
python3 -I -B -S contrast_check.py < fixtures/positive.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means valid declarations were evaluated, including below-threshold
pairs and unknowns. Exit 1 means invalid/unavailable/unsupported/over-limit
input, exit 2 unsupported CLI arguments. All reports retain verification
`unverified_input`, gate `indeterminate`, actual_page_assessment
`not_performed` and wcag_conformance `not_established`. These are local
synthetic arithmetic controls, not verified accessibility test results.

## Version 1 manifest

Each object has exactly the fields specified. Unknown keys and duplicate
JSON members reject input. See [fixtures](fixtures/) for complete examples.

- Top level: `schema_version: 1`, `source` (`synthetic` or
  `recorded_declaration`), `cases` array. Source is a caller declaration,
  not verification of where the color was obtained.
- Each case: unique opaque `case_id`, boolean `required`, declared
  `category`, `foreground_rgba`, `background_rgba`. At least one
  required case must be declared. The list is the full explicitly supplied
  scope; unseen color pairs and real pages are outside it.
- Category: `normal_text` selects minimum 4.5:1;
  `large_text` selects 3:1; `non_text` selects 3:1; `unknown`
  has no threshold and remains indeterminate. These categories are explicit
  **producer labels** for comparison, not measured classifications. The
  evaluator does not know actual text purpose, font size/weight, component
  state, graphical meaning, adjacency or the exemptions in WCAG. It does
  not claim that any arbitrary UI color pair is subject to 3:1 or 4.5:1.
- Colors: exactly four JSON integers [R,G,B,A], each 0–255 (booleans,
  floating-point channels, CSS strings and alternate color spaces are not
  accepted), or null for a missing explicit color. The producer explicitly
  supplies the correct foreground/background pair; the evaluator never
  invents a background. Only both A=255 permit comparison. Any other alpha
  produces unsupported-color uncertainty; there is no compositing,
  assumed underlying color, gradient handling, opacity blending or
  perceptual model. Unknown category with two opaque colors can produce
  ratio bounds but no threshold verdict. Pair ordering is symmetric in
  this raw contrast formula.

## Exact arithmetic, conservative bounds

For an 8-bit channel n, normalize by 255. For n≤10 (the discrete sRGB
0.04045 breakpoint), convert to linear light exactly as
`n*25/(255*323)`. Otherwise convert as
`((200*n+2805)/(255*211))^(12/5)`, the exact rational form of the sRGB
nonlinear branch. Luminance combines linear channels with integer weights
2126, 7152, 722 over 10000.

Rather than rely on binary floating-point near the threshold, each
nonlinear channel is bounded on the 10^15 grid using integer inequalities.
Find the greatest integer k satisfying
`k^5 * denominator^12 <= scale^5 * numerator^12`. If equality holds
both bounds are k; otherwise upper is k+1. The linear branch uses exact
division with outward remainder. Endpoints are bounded to [0,1].
Weighted luminance intervals have the same denominator 10^19.

Contrast ratio is (lighter luminance + 1/20)/(darker luminance + 1/20).
For two luminance intervals, the lower bound is the maximum of 1 and
both forward/reverse lower-numerator/upper-denominator ratios. The upper
bound is the maximum of 1 and both forward/reverse upper-numerator/
lower-denominator ratios, capped at 21. This avoids selecting the brighter
color using a rounded midpoint, and remains valid even if intervals overlap.
Identical supplied RGBA values have exact contrast 1; black/white exactly 21.

Decisions use exact rational comparisons of the outward bounds:

- Lower bound ≥ declared threshold: `meets_declared_threshold`.
- Upper bound < declared threshold: `below_declared_threshold`.
- Threshold straddled by the interval: `indeterminate` (no guessed
  rounding or forced verdict).

Exact equality is allowed. The output shows display-only outward bounds
as `lower_ratio_millionths_floor` and `upper_ratio_millionths_ceil`
(1,000,000 units = ratio 1:1), and fixed threshold in hundredths
(e.g. 450 = 4.5:1). Do not substitute rounded display values for threshold
comparisons. Unknown/unsupported color has null ratio, never fabricated
zero. These metrics are derived arithmetic, not an accessibility or design
grade.

All-pairs and required-pairs summaries are separate. A known below-
threshold pair yields `declared_threshold_gap` even if other pairs
are unknown; without a known gap, unknown cases yield `indeterminate`.
Otherwise `no_declared_threshold_gap` means only that the explicit
comparable pairs meet their declared numerical thresholds. Evaluation
coverage is partial if any case is indeterminate; a complete-declared-
pairs comparison may contain known numeric failures. Optional failures
remain visible. No result opens a release gate or implies that all
color pairs or other accessibility criteria were examined.

## Privacy and bounds

Raw color bytes, case aliases, CSS/source values, paths, URLs, parser
exceptions and argument values are never reproduced. Output only fixed
codes, ordinal references, aggregate counts, fixed threshold/category
labels and derived ratio bounds. These counts and ratios may still
reveal private structure or design choices; review before sharing.
Keep the private input to correlate ordinal positions.

Limits: 1 MiB UTF-8 input, 16 levels, 100,000 JSON values, integer
literals no more than 20 digits, no float/exponent/nonfinite literals,
512 expected pairs, IDs 1–80 safe ASCII characters (no '..' or trailing
dot), 2 MiB output. No path dereferencing, dynamic data execution, or
actual image ingestion. Input read error and malformed/oversized input
receive fixed reasons.

Fixtures: positive covers black/white and gray pairs just above the
normal/large thresholds; negative includes adjacent gray steps below
the same thresholds and identical colors; incomplete includes null,
unsupported alpha and unknown categories with calculated ratio but
no criterion decision. Further roadmap work needs independently measured
app colors and adjacent states, classification and exemption review,
keyboard/focus/semantics and other criteria, assistive technology and
real device/user testing. None is inferred from this comparator.
