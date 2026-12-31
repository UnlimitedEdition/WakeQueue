# Synthetic latency across declared revisions

Partial development item 39. This pure offline Rust evaluator produces
descriptive statistics over **invented** supplied wall-time observations and
compares adjacent declared revision series only under strictly matching
declared conditions. It does not run a benchmark, read a project, identify
a machine, discover actual performance, establish a causal regression,
estimate a speedup/saving, compare models, or prove any revision is better.
The existing local report benchmark harness is a separate measurement task;
actual controlled experiments and statistical uncertainty (item 88) are
not supplied by this evaluator.

APIs:
`parse_performance_manifest(&[u8]) -> Result<PerformanceManifest>` and
`evaluate_performance(&PerformanceManifest) -> Result<PerformanceSummary>`.

## Exact synthetic input

The [v1 schema](../schemas/performance-manifest.schema.json) requires the
top-level `schema_version:1`, `source_kind:"synthetic"`,
`metric:"wall_time_ns"`, `policy` and `series`. Only invented wall-time
nanoseconds are supported, not throughput or memory metrics, actual captured
logs, or real benchmark declarations. The producer's source label is not an
attestation.

The explicit policy includes:

- `minimum_samples`: 3–1,000 recorded timed observations required for a pair;
  the chosen minimum is a policy floor, not a guarantee of adequate power.
  A smaller planned sample count is permitted but never eligible for a
  numerical pair comparison.
- `max_observed_range_bps`: maximum relative observed range, integer basis
  points 0–1,000,000. A caller-selected descriptive spread heuristic,
  neither a confidence interval nor a variance estimate.
- `practical_median_difference_bps`: relative median difference threshold,
  integer basis points 0–1,000,000. This is a declared practical tolerance,
  not a test of significance.

One to 32 series are permitted (one gives only a standalone summary).
Input order defines declared adjacency, not actual Git chronology or
ancestry. Each `series` has exactly:

- `revision`: full lowercase 40/64 hexadecimal revision label or explicit
  null (unknown). The label is not a measured checkout; same revision
  repeats do not establish an across-revision comparison.
- `context`: seven explicit lowercase 64-hex digests, each nullable:
  `project_scope_sha256`, `workload_sha256`, `input_sha256`, `host_sha256`,
  `compiler_sha256`, `settings_sha256`, `measurement_protocol_sha256`.
  The producer must use consistent meanings; for example one exact
  workload, input, host identity, compiler/toolchain, build/runtime
  settings, and measurement/warmup protocol. Digest equality is only
  equality of declarations, not evidence that these conditions really
  matched. Null is unknown, even against another null.
- `expected_warmups`: integer 0–100; zero explicitly plans no warmup
  observations (not a claim about caches).
- `expected_samples`: integer 1–1,000.
- `warmups` and `samples`: sparse arrays of observations for the
  corresponding phase. Each has a unique one-based `ordinal` within that
  planned count, `state` and `duration_ns`. A `recorded` state requires
  a nonnegative integer nanosecond value, including genuine declared zero.
  `failed`, `timeout`, `not_run` and `unknown` require explicit null;
  these are capture declarations, not product-defect verdicts and never
  substitute for zero timing. Absent ordinals are missing, not skipped or
  imputed. No undeclared sample is evaluated.

Every object field is required, including nullable values. Unknown fields,
duplicates and alternate positional/enum-object encodings are rejected.
Quantities, counts and schema version must use JSON integer syntax.
Limits: 1 MiB original JSON, 32 series, 100 warmup and 1,000 timed slots
per series, 10,000 planned slots overall, and 1,000,000,000,000,000 ns
per recorded duration. Original byte and combined/reference/ordinal
validation strengthens structural JSON Schema. Direct Rust evaluation
revalidates the typed declaration.

## Descriptive statistics and denominator

Each phase reports expected/submitted/recorded/failed/timeout/not_run/
unknown/missing counts, with no silent exclusion from coverage. Warmup
durations do not enter timed statistics. The measured-sample coverage is
`complete` if every planned timed slot is recorded, `partial` if some
are recorded, or `none_recorded`. A separate minimum-count flag reports
whether the number of recorded timed observations reaches the policy floor.

The statistics object is null for zero recorded samples; otherwise it
summarizes exactly the recorded timed subset. Partial subsets can still
give descriptive statistics, but these do not estimate missing/failed
samples and never yield a revision delta. Output includes the actual
recorded denominator, minimum, maximum, range, exact median and p95.
The median is encoded as `median_twice_ns`: for odd n, twice the middle
sorted value; for even n, sum of the two middle values. Divide by 2 to
obtain median nanoseconds, including half-nanosecond medians.
`p95_ns` is the sorted sample at nearest rank ceil(95*n/100), one-based.
There is no interpolation. At small n this can be the maximum, not a
reliable population-tail estimate.

For complete timed samples meeting the minimum and nonzero median, the
observed relative range is evaluated with **exact integer arithmetic**.
A range exceeding the declared threshold is
`above_declared_limit` if:

```text
range_ns * 20000 > max_observed_range_bps * median_twice_ns
```

Equality is within the limit. Zero median, including an all-zero series,
is `undefined_zero_median` (no assumed zero ratio). Partial data or fewer
than the minimum timed samples makes spread classification
`incomplete_or_insufficient`. The range heuristic is not a statistical
uncertainty interval. It does not establish measurement independence,
representative sampling, stable noise or performance guarantees.

## Adjacent comparison

Return one row for each adjacent pair of the manifest series. No series
pooling, regression fitting, comparison across a skipped middle series,
inferred ancestry, or actual benchmark execution occurs. A numerical
delta requires all of:

1. Distinct known declared revision IDs.
2. Every one of the seven context digests known and exactly matching across
   the pair; planned warmup and sample counts equal.
3. Both phases fully recorded for each series (zero *planned* warmups is
   valid). Both recorded timed counts meet the minimum.

Known mismatches and unknown axes remain separate, even if both occur in
one pair. The context comparison is `declared_match`, `known_mismatch`
or `indeterminate`. Missing or failed observations, same revision,
unknown revision, count difference, missing context and insufficient
samples have separate limitation codes. No numerical delta is manufactured
when any of the prerequisites are absent.

When all prerequisites hold, report **signed right-minus-left**
`numerical_delta.median_twice_ns` and `numerical_delta.p95_ns`. These are
descriptive differences in twice-nanoseconds and nanoseconds respectively.
Even if high observed spread or zero median limits interpretation, the
known descriptive absolute differences remain visible. No percentage
or speedup is calculated. The median assessment is:

- `not_compared` when prerequisites are absent.
- `relative_undefined` when either median is zero. Both zero and any
  simultaneously above-limit spread remain visible as limitation reasons.
- `noise_limited` when neither median is zero but either observed relative
  range exceeds its own declared threshold.
- Otherwise, compare the exact relative median difference against the
  practical threshold:

```text
abs(right_median_twice_ns - left_median_twice_ns) * 10000
    <= practical_median_difference_bps * left_median_twice_ns
```

  Equality is `within_declared_tolerance` (equal medians also within a
  threshold of zero). Otherwise `lower_observed_median` or
  `higher_observed_median` describes the arithmetic direction only.
  It does not identify a winner or causal regression.

All arithmetic is bounded integer arithmetic (cross-products use u128;
median and signed-delta output fit exact common JavaScript integer
representation). No floating-point rounding changes a threshold. The
output reports the fixed supplied synthetic source, metric and policy,
ordinal-only series/pairs, aggregate counts/stats/limitations. It emits no
raw revision IDs, context digests, individual sample rows, source paths or
producer diagnostics. Aggregates, especially min/max with few samples,
can still reveal individual values; review before sharing.

Every report stays `unverified_import` with gate `indeterminate`.
Neither a declared numerical match nor an arithmetic lower median verifies
actual benchmark conditions, statistical significance, cost savings or
production suitability.

## Invented example

The [synthetic example](../examples/performance-manifest.json) has three
declared series. The first two have matching contexts, equal planned
counts, complete captures, one warmup each and four timed values. Their
median twice-nanoseconds are 200 and 180, p95 values 105 ns and 91 ns.
The first pair's signed differences are -20 twice-nanoseconds and -14
nanoseconds, with the median classification `lower_observed_median`.
The first relative range is exactly the declared bound, so is within
the limit. The third series declares an unknown host, a missing warmup
and timeout; its recorded-subset statistics remain visible, but the
second pair has no numerical delta. No real timing or experiment is
represented by these invented numbers.
