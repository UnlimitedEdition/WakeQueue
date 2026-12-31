# Bounded RGBA visual comparison (offline preparation)

Partial roadmap item 19. This standard-library Python 3.10+ evaluator
performs deterministic raw RGBA **byte-grid arithmetic**, using two
caller-supplied grids for each explicitly declared case. It does not
capture a screenshot, render a page, open an image file, launch a
browser, perform a network request, discover tests, decode PNG/JPEG,
rescale, align, color-convert, or judge visual quality. The bundled grids
are synthetic small arrays. No real screenshot, application, device,
perceptual similarity, accessibility or rendering correctness is verified.

```sh
python3 -I -B -S rgba_compare.py < fixtures/positive.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means valid input was compared (including declared policy issues
or unknown evidence); exit 1 means invalid/unavailable/unsupported or
over-limit input, exit 2 unsupported CLI arguments. Verification remains
`unverified_input` and gate `indeterminate`. Byte arithmetic is real;
the origin and correctness of the supplied pixel data are not verified.

## Version 1 manifest

All objects have exactly the described keys; required null values must be
explicit. Unknown keys and duplicate JSON members are rejected. See
[fixtures](fixtures/) for complete small examples.

- Top-level fields: `schema_version: 1`, `source` (`synthetic` or
  `recorded_declaration`), `expected` array and `observations` array.
  Source is a producer's declaration.
- Each expected case has unique opaque `case_id`, boolean `required`,
  frozen declared `identity`, `threshold`, and `masks` array.
  At least one required case is necessary.
- Identity: exact `route_id`, `state_id`, `config_id` opaque tokens;
  integer `viewport_width_css_px` 1–3840 and
  `viewport_height_css_px` 1–4320; integer `grid_width_px` and
  `grid_height_px` 1–256. The configuration label stands for the
  producer's declared fixed environment/crop/scale configuration.
  No relation between CSS viewport dimensions and grid size is
  inferred. A grid may be a synthetic tile or a declared small crop, not
  necessarily an entire viewport. The tool does not independently verify
  that two captures came from the same app state, renderer, device,
  coordinates, font, pixel scale or configuration.
- Threshold contains integer `channel_tolerance` 0–255,
  `max_changed_ppm` and `max_masked_ppm` 0–1,000,000, and
  `max_absolute_channel_delta` 0–255 or null (no separate maximum).
  Parts per million are fractions; 100,000 ppm = 10%. These are caller
  policies, not recommended or validated visual tolerances.
- Each mask: integer `x`, `y`, `width`, `height` in grid pixels,
  top-left origin, half-open rectangle [x,x+width) × [y,y+height).
  It must have positive dimensions and be wholly inside the expected
  grid. Exact duplicate rectangles are invalid; other overlap is allowed.
  Masks apply identically to both grids.
- Observation: `case_id`, `baseline`, `candidate`. Unknown or
  duplicate observed case IDs reject input. Baseline and candidate can
  each be null (missing), or an object with `capture`, `identity` and
  `rgba_base64`. Missing whole observation means both sides missing.
  Capture is `recorded`, `blocked`, or `not_run`; the latter two must
  have identity and rgba_base64 null. Recorded requires a full identity
  and valid exact-length bytes encoded as canonical standard Base64
  (ASCII alphabet, required padding, no whitespace, no alternate alphabets
  or excess/noncanonical padding bits). Grid data is row-major from
  top-left, four unsigned 8-bit bytes R,G,B,A per pixel, with no headers,
  compression, format detection, color profile, stride padding, or URL.
  A recorded input is validated against its own dimensions. Arithmetic
  requires *both* identities to match expected exactly, not simply match
  each other. An identity mismatch is unknown, not a resized comparison
  or count of changed pixels.

## Exact arithmetic

The mask union marks excluded pixels; overlaps count once. Let N be
expected grid pixels, M the count masked, U=N−M the unmasked count.
The mask threshold is violated exactly when
`M * 1_000_000 > max_masked_ppm * N`. This known policy issue is
reported even when capture data is missing. All-masked means no comparable
pixels and remains unknown, even if the mask policy allows 100% masking.

For each unmasked position when both exact identities and bytes exist,
compute `d=max(abs(baseline[R,G,B,A] - candidate[R,G,B,A]))` across
the four corresponding channels. A changed pixel is one with
`d > channel_tolerance`. No subtraction in unsigned byte space, color
weighting, premultiplication, compositing, gamma conversion or alpha
special case occurs: even RGB changes at alpha zero count as raw byte
differences if above tolerance. Let C be changed pixel count.

- Changed fraction policy fails exactly if
  `C * 1_000_000 > max_changed_ppm * U`.
- Separate max absolute channel policy, if non-null, fails if any
  comparable channel's absolute delta exceeds that value, independent
  of changed fraction and the per-pixel tolerance.
- Equality to either threshold is allowed. Fractions are compared via
  exact integer cross-products, not rounded display values.
- Derived output includes integers C and U, the max raw absolute
  difference for each R,G,B,A channel and overall, plus floor-PPM
  values for display. Masked pixels do not contribute. Missing data,
  identity mismatch or no comparable pixels produces null comparison,
  never a fabricated zero-difference result. An overly broad mask with
  unmasked pixels and otherwise valid data still yields those metrics,
  along with a known mask policy issue.

The case verdict is fail on any declared policy violation, indeterminate
on unknown evidence without a violation, or pass when compared within the
declared thresholds. Overall verdict covers all cases; required verdict
covers only required cases. Advisory-only failures remain visible. Unknown
evidence is not hidden by a known issue; evaluation is partial whenever
unknowns remain. `compared_count` counts arithmetic performed, not
screenshots validated. Even a pass can allow substantial difference under
permissive thresholds; no result is subjective or real visual approval.
No result is projected into a verified shared gate.

## Privacy, bounds and fixtures

Report uses only case ordinals, fixed identity field names on mismatches,
status/category codes, counts and derived integer metrics/thresholds.
It copies no identifiers, raw pixel bytes, Base64 strings, filenames,
coordinates of masks, images, per-pixel values, URLs, argument values or
parser exception messages. Structural counts and derived metrics may still
be sensitive; review before sharing. The private manifest correlates ordinals.

Limits: 4 MiB raw UTF-8 JSON, 16 value levels, 150,000 JSON values,
20-digit integers (no float/exponents/non-finite), 128 expected/observed
cases, grid size 1–256 each dimension, 250,000 total expected grid pixels,
500,000 total recorded captured pixels (both sides; including mismatched
grids), 64 mask rectangles per case, identifiers at most 80 safe ASCII
characters (no '..' or trailing dot), 2 MiB output. Limits are independent;
bytes and dimensions must both satisfy bounds. Malformed/unsupported
input receives fixed reason code and indeterminate verdicts, not a
zero-difference result. Input read failure receives a fixed code without
exposing exception payload. No input path is opened.

Positive fixture includes equal grids, one changed pixel at exact fraction
threshold and a tolerated delta. Negative includes alpha/raw-byte
regression and excessive overlapping-mask union. Incomplete includes
all-masked, identity mismatch, wholly missing and blocked/not-run pairs.
Full roadmap item 19 still requires independently collected and provenance-
verified images, frozen renderer/font/scale/locale/state configurations,
representative visual coverage, baseline review, and real-device/browser
testing and perceptual/manual quality review.
