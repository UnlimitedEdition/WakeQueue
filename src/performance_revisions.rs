//! Pure offline descriptive statistics for supplied synthetic latency series.
//!
//! No benchmark is run; matching context declarations do not prove equal
//! conditions or actual ancestry. Observed spread is a caller-defined heuristic,
//! not a confidence interval, and no causal performance claim is produced.
use crate::checks::{ImportGate, ImportVerification};
use anyhow::{ensure, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::collections::HashSet;

pub const PERFORMANCE_SCHEMA_VERSION: u32 = 1;
pub const MAX_PERFORMANCE_BYTES: usize = 1024 * 1024;
pub const MAX_SERIES: usize = 32;
pub const MAX_SAMPLES: usize = 1_000;
pub const MAX_WARMUPS: usize = 100;
pub const MAX_TOTAL_SLOTS: usize = 10_000;
pub const MAX_DURATION_NS: u64 = 1_000_000_000_000_000;
pub const MAX_POLICY_BPS: u32 = 1_000_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PerformanceSource {
    Synthetic,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Metric {
    WallTimeNs,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PerformancePolicy {
    pub minimum_samples: usize,
    pub max_observed_range_bps: u32,
    pub practical_median_difference_bps: u32,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PerformanceContext {
    pub project_scope_sha256: Option<String>,
    pub workload_sha256: Option<String>,
    pub input_sha256: Option<String>,
    pub host_sha256: Option<String>,
    pub compiler_sha256: Option<String>,
    pub settings_sha256: Option<String>,
    pub measurement_protocol_sha256: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ObservationState {
    Recorded,
    Failed,
    Timeout,
    NotRun,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Observation {
    pub ordinal: usize,
    pub state: ObservationState,
    pub duration_ns: Option<u64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PerformanceSeries {
    /// Declared revision label, not proof of Git ancestry or actual checkout.
    pub revision: Option<String>,
    pub context: PerformanceContext,
    pub expected_warmups: usize,
    pub expected_samples: usize,
    pub warmups: Vec<Observation>,
    pub samples: Vec<Observation>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PerformanceManifest {
    pub schema_version: u32,
    pub source_kind: PerformanceSource,
    pub metric: Metric,
    pub policy: PerformancePolicy,
    /// Adjacent comparisons follow this declared order, not verified chronology.
    pub series: Vec<PerformanceSeries>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ContextAxis {
    ProjectScope,
    Workload,
    Input,
    Host,
    Compiler,
    Settings,
    MeasurementProtocol,
    ExpectedWarmups,
    ExpectedSamples,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ContextComparison {
    DeclaredMatch,
    KnownMismatch,
    Indeterminate,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RevisionRelation {
    DistinctDeclared,
    SameDeclared,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SampleCoverage {
    Complete,
    Partial,
    NoneRecorded,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SpreadAssessment {
    WithinDeclaredLimit,
    AboveDeclaredLimit,
    UndefinedZeroMedian,
    IncompleteOrInsufficient,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PairLimitation {
    SameDeclaredRevision,
    UnknownRevision,
    ContextMismatch,
    UnknownContext,
    LeftWarmupsIncomplete,
    RightWarmupsIncomplete,
    LeftSamplesIncomplete,
    RightSamplesIncomplete,
    LeftBelowMinimum,
    RightBelowMinimum,
    LeftSpreadAboveLimit,
    RightSpreadAboveLimit,
    LeftMedianZero,
    RightMedianZero,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum MedianAssessment {
    NotCompared,
    RelativeUndefined,
    NoiseLimited,
    WithinDeclaredTolerance,
    LowerObservedMedian,
    HigherObservedMedian,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct PhaseCounts {
    pub expected: usize,
    pub submitted: usize,
    pub recorded: usize,
    pub failed: usize,
    pub timeout: usize,
    pub not_run: usize,
    pub unknown: usize,
    pub missing: usize,
}

impl PhaseCounts {
    fn complete(self) -> bool {
        self.recorded == self.expected
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct LatencyStats {
    pub recorded_count: usize,
    pub min_ns: u64,
    pub max_ns: u64,
    pub range_ns: u64,
    /// Exact median multiplied by two: preserves half-nanosecond averages.
    pub median_twice_ns: u64,
    /// Nearest rank, ceil(0.95 * n), one-based, no interpolation.
    pub p95_ns: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct SeriesSummary {
    pub series_ordinal: usize,
    pub revision_known: bool,
    pub context_complete: bool,
    pub warmup_counts: PhaseCounts,
    pub sample_counts: PhaseCounts,
    pub sample_coverage: SampleCoverage,
    pub minimum_recorded_count_met: bool,
    /// Descriptive known-subset statistics, not estimates for omitted samples.
    /// Null when no measurement was recorded.
    pub sample_statistics: Option<LatencyStats>,
    pub observed_spread: SpreadAssessment,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct NumericalDelta {
    /// Signed right minus left, in twice-nanoseconds.
    pub median_twice_ns: i64,
    /// Signed right minus left nearest-rank p95, in nanoseconds.
    pub p95_ns: i64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct AdjacentComparison {
    pub left_series_ordinal: usize,
    pub right_series_ordinal: usize,
    pub revision_relation: RevisionRelation,
    pub context_comparison: ContextComparison,
    /// Known differences and unknown axes are retained independently, not
    /// collapsed into a single cause of incomparability.
    pub context_mismatches: Vec<ContextAxis>,
    pub unknown_context_axes: Vec<ContextAxis>,
    pub limitations: Vec<PairLimitation>,
    /// Null unless distinct known revisions, complete matching declarations,
    /// and enough observations. A descriptive delta is not a speedup claim.
    pub numerical_delta: Option<NumericalDelta>,
    pub median_assessment: MedianAssessment,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PerformanceSummary {
    pub schema_version: u32,
    pub source_kind: PerformanceSource,
    pub metric: Metric,
    pub policy: PerformancePolicy,
    pub series_count: usize,
    pub adjacent_pair_count: usize,
    pub numerically_compared_pairs: usize,
    pub series: Vec<SeriesSummary>,
    pub comparisons: Vec<AdjacentComparison>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

fn object<'a>(value: &'a Value, fields: &[&str]) -> Option<&'a Map<String, Value>> {
    let object = value.as_object()?;
    (object.len() == fields.len() && fields.iter().all(|f| object.contains_key(*f)))
        .then_some(object)
}
fn unsigned(value: &Value) -> bool {
    value.as_u64().is_some()
}
fn nullable_string(value: &Value) -> bool {
    value.is_null() || value.is_string()
}

const CONTEXT_FIELDS: [&str; 7] = [
    "project_scope_sha256",
    "workload_sha256",
    "input_sha256",
    "host_sha256",
    "compiler_sha256",
    "settings_sha256",
    "measurement_protocol_sha256",
];
fn context_shape(value: &Value) -> bool {
    object(value, &CONTEXT_FIELDS).is_some_and(|object| object.values().all(nullable_string))
}
fn observation_list_shape(value: &Value) -> bool {
    value.as_array().is_some_and(|items| {
        items.iter().all(|item| {
            object(item, &["ordinal", "state", "duration_ns"]).is_some_and(|observation| {
                unsigned(&observation["ordinal"])
                    && observation["state"].is_string()
                    && (observation["duration_ns"].is_null()
                        || unsigned(&observation["duration_ns"]))
            })
        })
    })
}
fn manifest_shape(value: &Value) -> bool {
    let Some(root) = object(
        value,
        &[
            "schema_version",
            "source_kind",
            "metric",
            "policy",
            "series",
        ],
    ) else {
        return false;
    };
    unsigned(&root["schema_version"])
        && root["source_kind"].is_string()
        && root["metric"].is_string()
        && object(
            &root["policy"],
            &[
                "minimum_samples",
                "max_observed_range_bps",
                "practical_median_difference_bps",
            ],
        )
        .is_some_and(|p| p.values().all(unsigned))
        && root["series"].as_array().is_some_and(|series| {
            series.iter().all(|row| {
                object(
                    row,
                    &[
                        "revision",
                        "context",
                        "expected_warmups",
                        "expected_samples",
                        "warmups",
                        "samples",
                    ],
                )
                .is_some_and(|series| {
                    nullable_string(&series["revision"])
                        && context_shape(&series["context"])
                        && unsigned(&series["expected_warmups"])
                        && unsigned(&series["expected_samples"])
                        && observation_list_shape(&series["warmups"])
                        && observation_list_shape(&series["samples"])
                })
            })
        })
}

/// Reject alternate object/enum encodings before deserializing the original
/// bytes, preserving duplicate-member detection and fixed error messages.
pub fn parse_performance_manifest(bytes: &[u8]) -> Result<PerformanceManifest> {
    ensure!(
        bytes.len() <= MAX_PERFORMANCE_BYTES,
        "performance manifest exceeds size limit"
    );
    const INVALID: &str = "invalid performance manifest JSON";
    {
        let shape: Value = serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
        ensure!(manifest_shape(&shape), INVALID);
    }
    let manifest: PerformanceManifest =
        serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
    manifest.validate()?;
    Ok(manifest)
}
fn is_hex(value: &str) -> bool {
    value
        .bytes()
        .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}
fn valid_revision(value: Option<&str>) -> bool {
    value.is_none_or(|v| matches!(v.len(), 40 | 64) && is_hex(v))
}
fn valid_digest(value: Option<&str>) -> bool {
    value.is_none_or(|v| v.len() == 64 && is_hex(v))
}
impl PerformanceContext {
    fn axes(&self) -> [(ContextAxis, Option<&str>); 7] {
        [
            (
                ContextAxis::ProjectScope,
                self.project_scope_sha256.as_deref(),
            ),
            (ContextAxis::Workload, self.workload_sha256.as_deref()),
            (ContextAxis::Input, self.input_sha256.as_deref()),
            (ContextAxis::Host, self.host_sha256.as_deref()),
            (ContextAxis::Compiler, self.compiler_sha256.as_deref()),
            (ContextAxis::Settings, self.settings_sha256.as_deref()),
            (
                ContextAxis::MeasurementProtocol,
                self.measurement_protocol_sha256.as_deref(),
            ),
        ]
    }
    fn complete(&self) -> bool {
        self.axes().iter().all(|(_, digest)| digest.is_some())
    }
}
fn validate_observations(expected: usize, observations: &[Observation]) -> Result<()> {
    ensure!(
        observations.len() <= expected,
        "performance observations exceed expected slots"
    );
    let mut ordinals = HashSet::with_capacity(observations.len());
    for item in observations {
        ensure!(
            (1..=expected).contains(&item.ordinal),
            "invalid performance observation ordinal"
        );
        ensure!(
            ordinals.insert(item.ordinal),
            "duplicate performance observation ordinal"
        );
        match item.state {
            ObservationState::Recorded => ensure!(
                item.duration_ns.is_some_and(|n| n <= MAX_DURATION_NS),
                "recorded performance observation requires bounded duration"
            ),
            _ => ensure!(
                item.duration_ns.is_none(),
                "unrecorded performance observation cannot contain duration"
            ),
        }
    }
    Ok(())
}

impl PerformanceManifest {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == PERFORMANCE_SCHEMA_VERSION,
            "unsupported performance manifest version"
        );
        ensure!(
            (3..=MAX_SAMPLES).contains(&self.policy.minimum_samples),
            "invalid performance minimum sample policy"
        );
        ensure!(
            self.policy.max_observed_range_bps <= MAX_POLICY_BPS
                && self.policy.practical_median_difference_bps <= MAX_POLICY_BPS,
            "performance policy exceeds basis-point limit"
        );
        ensure!(
            (1..=MAX_SERIES).contains(&self.series.len()),
            "invalid performance series count"
        );
        let mut slots = 0;
        for series in &self.series {
            ensure!(
                valid_revision(series.revision.as_deref()),
                "invalid performance revision"
            );
            ensure!(
                series
                    .context
                    .axes()
                    .iter()
                    .all(|(_, digest)| valid_digest(*digest)),
                "invalid performance context digest"
            );
            ensure!(
                series.expected_warmups <= MAX_WARMUPS
                    && (1..=MAX_SAMPLES).contains(&series.expected_samples),
                "invalid performance planned count"
            );
            slots += series.expected_warmups + series.expected_samples;
            ensure!(slots <= MAX_TOTAL_SLOTS, "performance slot limit exceeded");
            validate_observations(series.expected_warmups, &series.warmups)?;
            validate_observations(series.expected_samples, &series.samples)?;
        }
        Ok(())
    }
}

fn counts(expected: usize, observations: &[Observation]) -> PhaseCounts {
    let mut counts = PhaseCounts {
        expected,
        submitted: observations.len(),
        missing: expected - observations.len(),
        ..PhaseCounts::default()
    };
    for observation in observations {
        match observation.state {
            ObservationState::Recorded => counts.recorded += 1,
            ObservationState::Failed => counts.failed += 1,
            ObservationState::Timeout => counts.timeout += 1,
            ObservationState::NotRun => counts.not_run += 1,
            ObservationState::Unknown => counts.unknown += 1,
        }
    }
    counts
}
fn stats(observations: &[Observation]) -> Option<LatencyStats> {
    let mut values: Vec<_> = observations
        .iter()
        .filter_map(|observation| observation.duration_ns)
        .collect();
    values.sort_unstable();
    let n = values.len();
    let min_ns = *values.first()?;
    let max_ns = *values.last()?;
    // Value limits ensure all sums, including twice-nanosecond medians,
    // fit u64, i64, and exact common JavaScript integer range.
    let median_twice_ns = if n % 2 == 0 {
        values[n / 2 - 1] + values[n / 2]
    } else {
        2 * values[n / 2]
    };
    let rank = (95 * n).div_ceil(100);
    Some(LatencyStats {
        recorded_count: n,
        min_ns,
        max_ns,
        range_ns: max_ns - min_ns,
        median_twice_ns,
        p95_ns: values[rank - 1],
    })
}
fn observed_spread(
    stats: Option<LatencyStats>,
    complete: bool,
    minimum: bool,
    limit: u32,
) -> SpreadAssessment {
    let Some(stats) = stats.filter(|_| complete && minimum) else {
        return SpreadAssessment::IncompleteOrInsufficient;
    };
    if stats.median_twice_ns == 0 {
        SpreadAssessment::UndefinedZeroMedian
    } else if u128::from(stats.range_ns) * 20_000
        > u128::from(stats.median_twice_ns) * u128::from(limit)
    {
        SpreadAssessment::AboveDeclaredLimit
    } else {
        SpreadAssessment::WithinDeclaredLimit
    }
}
fn summarize_series(
    ordinal: usize,
    series: &PerformanceSeries,
    policy: PerformancePolicy,
) -> SeriesSummary {
    let warmup_counts = counts(series.expected_warmups, &series.warmups);
    let sample_counts = counts(series.expected_samples, &series.samples);
    let sample_statistics = stats(&series.samples);
    let complete = sample_counts.complete();
    let minimum = sample_counts.recorded >= policy.minimum_samples;
    SeriesSummary {
        series_ordinal: ordinal,
        revision_known: series.revision.is_some(),
        context_complete: series.context.complete(),
        warmup_counts,
        sample_counts,
        sample_coverage: if complete {
            SampleCoverage::Complete
        } else if sample_counts.recorded == 0 {
            SampleCoverage::NoneRecorded
        } else {
            SampleCoverage::Partial
        },
        minimum_recorded_count_met: minimum,
        sample_statistics,
        observed_spread: observed_spread(
            sample_statistics,
            complete,
            minimum,
            policy.max_observed_range_bps,
        ),
    }
}

fn compare_context(
    left: &PerformanceSeries,
    right: &PerformanceSeries,
) -> (ContextComparison, Vec<ContextAxis>, Vec<ContextAxis>) {
    let mut mismatches = Vec::new();
    let mut unknown = Vec::new();
    for ((axis, l), (_, r)) in left.context.axes().into_iter().zip(right.context.axes()) {
        match (l, r) {
            (Some(a), Some(b)) if a != b => mismatches.push(axis),
            (Some(_), Some(_)) => {}
            _ => unknown.push(axis),
        }
    }
    if left.expected_warmups != right.expected_warmups {
        mismatches.push(ContextAxis::ExpectedWarmups);
    }
    if left.expected_samples != right.expected_samples {
        mismatches.push(ContextAxis::ExpectedSamples);
    }
    let status = if !mismatches.is_empty() {
        ContextComparison::KnownMismatch
    } else if !unknown.is_empty() {
        ContextComparison::Indeterminate
    } else {
        ContextComparison::DeclaredMatch
    };
    (status, mismatches, unknown)
}
fn revision_relation(left: Option<&str>, right: Option<&str>) -> RevisionRelation {
    match (left, right) {
        (Some(a), Some(b)) if a == b => RevisionRelation::SameDeclared,
        (Some(_), Some(_)) => RevisionRelation::DistinctDeclared,
        _ => RevisionRelation::Unknown,
    }
}
fn describe_pair(
    left: &PerformanceSeries,
    right: &PerformanceSeries,
    l: &SeriesSummary,
    r: &SeriesSummary,
    policy: PerformancePolicy,
) -> Result<AdjacentComparison> {
    let revision = revision_relation(left.revision.as_deref(), right.revision.as_deref());
    let (context, mismatches, unknown) = compare_context(left, right);
    let mut limitations = Vec::new();
    for (condition, reason) in [
        (
            revision == RevisionRelation::SameDeclared,
            PairLimitation::SameDeclaredRevision,
        ),
        (
            revision == RevisionRelation::Unknown,
            PairLimitation::UnknownRevision,
        ),
        (!mismatches.is_empty(), PairLimitation::ContextMismatch),
        (!unknown.is_empty(), PairLimitation::UnknownContext),
        (
            !l.warmup_counts.complete(),
            PairLimitation::LeftWarmupsIncomplete,
        ),
        (
            !r.warmup_counts.complete(),
            PairLimitation::RightWarmupsIncomplete,
        ),
        (
            !l.sample_counts.complete(),
            PairLimitation::LeftSamplesIncomplete,
        ),
        (
            !r.sample_counts.complete(),
            PairLimitation::RightSamplesIncomplete,
        ),
        (
            !l.minimum_recorded_count_met,
            PairLimitation::LeftBelowMinimum,
        ),
        (
            !r.minimum_recorded_count_met,
            PairLimitation::RightBelowMinimum,
        ),
    ] {
        if condition {
            limitations.push(reason);
        }
    }
    let comparable = limitations.is_empty();
    // Spread limitations are useful even when other reasons already suppress a
    // pair. They do not make a known context mismatch disappear.
    for (assessment, above, zero) in [
        (
            l.observed_spread,
            PairLimitation::LeftSpreadAboveLimit,
            PairLimitation::LeftMedianZero,
        ),
        (
            r.observed_spread,
            PairLimitation::RightSpreadAboveLimit,
            PairLimitation::RightMedianZero,
        ),
    ] {
        match assessment {
            SpreadAssessment::AboveDeclaredLimit => limitations.push(above),
            SpreadAssessment::UndefinedZeroMedian => limitations.push(zero),
            _ => {}
        }
    }
    let mut comparison = AdjacentComparison {
        left_series_ordinal: l.series_ordinal,
        right_series_ordinal: r.series_ordinal,
        revision_relation: revision,
        context_comparison: context,
        context_mismatches: mismatches,
        unknown_context_axes: unknown,
        limitations,
        numerical_delta: None,
        median_assessment: MedianAssessment::NotCompared,
    };
    if !comparable {
        return Ok(comparison);
    }
    let ls = l
        .sample_statistics
        .ok_or_else(|| anyhow::anyhow!("missing validated latency summary"))?;
    let rs = r
        .sample_statistics
        .ok_or_else(|| anyhow::anyhow!("missing validated latency summary"))?;
    let signed_delta = |a: u64, b: u64| -> Result<i64> {
        let a =
            i64::try_from(a).map_err(|_| anyhow::anyhow!("latency difference exceeds limit"))?;
        let b =
            i64::try_from(b).map_err(|_| anyhow::anyhow!("latency difference exceeds limit"))?;
        b.checked_sub(a)
            .ok_or_else(|| anyhow::anyhow!("latency difference exceeds limit"))
    };
    let delta = NumericalDelta {
        median_twice_ns: signed_delta(ls.median_twice_ns, rs.median_twice_ns)?,
        p95_ns: signed_delta(ls.p95_ns, rs.p95_ns)?,
    };
    comparison.numerical_delta = Some(delta);
    comparison.median_assessment = if ls.median_twice_ns == 0 || rs.median_twice_ns == 0 {
        MedianAssessment::RelativeUndefined
    } else if l.observed_spread == SpreadAssessment::AboveDeclaredLimit
        || r.observed_spread == SpreadAssessment::AboveDeclaredLimit
    {
        MedianAssessment::NoiseLimited
    } else if u128::from(delta.median_twice_ns.unsigned_abs()) * 10_000
        <= u128::from(ls.median_twice_ns) * u128::from(policy.practical_median_difference_bps)
    {
        MedianAssessment::WithinDeclaredTolerance
    } else if delta.median_twice_ns < 0 {
        MedianAssessment::LowerObservedMedian
    } else {
        MedianAssessment::HigherObservedMedian
    };
    Ok(comparison)
}

/// Compare adjacent synthetic observations only. The per-series statistics are
/// descriptive, and no pair produces a verified speedup, causal claim or gate.
pub fn evaluate_performance(manifest: &PerformanceManifest) -> Result<PerformanceSummary> {
    manifest.validate()?;
    let series: Vec<_> = manifest
        .series
        .iter()
        .enumerate()
        .map(|(index, s)| summarize_series(index + 1, s, manifest.policy))
        .collect();
    let comparisons = manifest
        .series
        .windows(2)
        .zip(series.windows(2))
        .map(|(pair, summary)| {
            describe_pair(
                &pair[0],
                &pair[1],
                &summary[0],
                &summary[1],
                manifest.policy,
            )
        })
        .collect::<Result<Vec<_>>>()?;
    let numerically_compared_pairs = comparisons
        .iter()
        .filter(|pair| pair.numerical_delta.is_some())
        .count();
    Ok(PerformanceSummary {
        schema_version: PERFORMANCE_SCHEMA_VERSION,
        source_kind: manifest.source_kind,
        metric: manifest.metric,
        policy: manifest.policy,
        series_count: series.len(),
        adjacent_pair_count: comparisons.len(),
        numerically_compared_pairs,
        series,
        comparisons,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn context() -> PerformanceContext {
        PerformanceContext {
            project_scope_sha256: Some("1".repeat(64)),
            workload_sha256: Some("2".repeat(64)),
            input_sha256: Some("3".repeat(64)),
            host_sha256: Some("4".repeat(64)),
            compiler_sha256: Some("5".repeat(64)),
            settings_sha256: Some("6".repeat(64)),
            measurement_protocol_sha256: Some("7".repeat(64)),
        }
    }
    fn observation(
        ordinal: usize,
        state: ObservationState,
        duration_ns: Option<u64>,
    ) -> Observation {
        Observation {
            ordinal,
            state,
            duration_ns,
        }
    }
    fn series(rev: char, samples: &[u64]) -> PerformanceSeries {
        PerformanceSeries {
            revision: Some(rev.to_string().repeat(40)),
            context: context(),
            expected_warmups: 0,
            expected_samples: samples.len(),
            warmups: vec![],
            samples: samples
                .iter()
                .enumerate()
                .map(|(i, &v)| observation(i + 1, ObservationState::Recorded, Some(v)))
                .collect(),
        }
    }
    fn manifest(series: Vec<PerformanceSeries>) -> PerformanceManifest {
        PerformanceManifest {
            schema_version: 1,
            source_kind: PerformanceSource::Synthetic,
            metric: Metric::WallTimeNs,
            policy: PerformancePolicy {
                minimum_samples: 3,
                max_observed_range_bps: MAX_POLICY_BPS,
                practical_median_difference_bps: 100,
            },
            series,
        }
    }
    fn evaluate(m: &PerformanceManifest) -> PerformanceSummary {
        evaluate_performance(&parse_performance_manifest(&serde_json::to_vec(m).unwrap()).unwrap())
            .unwrap()
    }
    #[test]
    fn exact_odd_and_even_median_and_noninterpolated_p95() {
        let m = manifest(vec![
            series('a', &[3, 1, 2]),
            series('b', &[4, 2, 3, 1]),
            series('c', &(1..=20).rev().collect::<Vec<_>>()),
            series('d', &(1..=21).rev().collect::<Vec<_>>()),
        ]);
        let r = evaluate(&m);
        assert_eq!(
            r.series[0].sample_statistics,
            Some(LatencyStats {
                recorded_count: 3,
                min_ns: 1,
                max_ns: 3,
                range_ns: 2,
                median_twice_ns: 4,
                p95_ns: 3
            })
        );
        assert_eq!(r.series[1].sample_statistics.unwrap().median_twice_ns, 5);
        assert_eq!(r.series[2].sample_statistics.unwrap().median_twice_ns, 21);
        assert_eq!(r.series[2].sample_statistics.unwrap().p95_ns, 19);
        assert_eq!(r.series[3].sample_statistics.unwrap().median_twice_ns, 22);
        assert_eq!(r.series[3].sample_statistics.unwrap().p95_ns, 20);
        // Different planned sample counts never get a cross-revision delta.
        assert_eq!(r.numerically_compared_pairs, 0);
    }
    #[test]
    fn exact_practical_threshold_boundary_and_signed_direction() {
        let a = series('a', &[100, 100, 100]);
        for (value, assessment, delta) in [
            (101, MedianAssessment::WithinDeclaredTolerance, 2),
            (99, MedianAssessment::WithinDeclaredTolerance, -2),
            (102, MedianAssessment::HigherObservedMedian, 4),
            (98, MedianAssessment::LowerObservedMedian, -4),
            (100, MedianAssessment::WithinDeclaredTolerance, 0),
        ] {
            let r = evaluate(&manifest(vec![
                a.clone(),
                series('b', &[value, value, value]),
            ]));
            let p = &r.comparisons[0];
            assert_eq!(p.median_assessment, assessment);
            assert_eq!(
                p.numerical_delta,
                Some(NumericalDelta {
                    median_twice_ns: delta,
                    p95_ns: delta / 2
                })
            );
            assert_eq!(p.context_comparison, ContextComparison::DeclaredMatch);
            assert_eq!(r.gate, ImportGate::Indeterminate);
        }
        let mut m = manifest(vec![a.clone(), series('b', &[100, 100, 100])]);
        m.policy.practical_median_difference_bps = 0;
        assert_eq!(
            evaluate(&m).comparisons[0].median_assessment,
            MedianAssessment::WithinDeclaredTolerance
        );
    }
    #[test]
    fn range_threshold_exact_equality_allowed_and_high_spread_retains_numeric_delta() {
        let mut m = manifest(vec![
            series('a', &[95, 100, 105]),
            series('b', &[90, 90, 90]),
        ]);
        m.policy.max_observed_range_bps = 1_000;
        let r = evaluate(&m);
        assert_eq!(
            r.series[0].observed_spread,
            SpreadAssessment::WithinDeclaredLimit
        );
        assert_eq!(
            r.comparisons[0].median_assessment,
            MedianAssessment::LowerObservedMedian
        );
        m.policy.max_observed_range_bps = 999;
        let r = evaluate(&m);
        assert_eq!(
            r.series[0].observed_spread,
            SpreadAssessment::AboveDeclaredLimit
        );
        assert_eq!(
            r.comparisons[0].median_assessment,
            MedianAssessment::NoiseLimited
        );
        assert_eq!(
            r.comparisons[0].limitations,
            vec![PairLimitation::LeftSpreadAboveLimit]
        );
        assert_eq!(
            r.comparisons[0].numerical_delta,
            Some(NumericalDelta {
                median_twice_ns: -20,
                p95_ns: -15
            })
        );
    }
    #[test]
    fn equal_half_nanosecond_median_and_zero_practical_tolerance() {
        let mut m = manifest(vec![series('a', &[1, 2, 3, 4]), series('b', &[0, 2, 3, 9])]);
        m.policy.practical_median_difference_bps = 0;
        let r = evaluate(&m);
        assert_eq!(r.series[0].sample_statistics.unwrap().median_twice_ns, 5);
        assert_eq!(r.series[1].sample_statistics.unwrap().median_twice_ns, 5);
        assert_eq!(
            r.comparisons[0].median_assessment,
            MedianAssessment::WithinDeclaredTolerance
        );
        assert_eq!(
            r.comparisons[0].numerical_delta,
            Some(NumericalDelta {
                median_twice_ns: 0,
                p95_ns: 5
            })
        );
    }
    #[test]
    fn zero_recorded_median_preserves_absolute_arithmetic_but_relative_undefined() {
        for (a, b) in [
            ([0, 0, 0], [5, 5, 5]),
            ([5, 5, 5], [0, 0, 0]),
            ([0, 0, 0], [0, 0, 0]),
            ([0, 0, 7], [2, 2, 2]),
        ] {
            let r = evaluate(&manifest(vec![series('a', &a), series('b', &b)]));
            let p = &r.comparisons[0];
            assert_eq!(p.median_assessment, MedianAssessment::RelativeUndefined);
            assert!(p.numerical_delta.is_some());
            assert!(
                p.limitations.contains(&PairLimitation::LeftMedianZero)
                    || p.limitations.contains(&PairLimitation::RightMedianZero)
            );
            assert_eq!(r.series[0].sample_counts.recorded, 3);
            assert_eq!(r.series[1].sample_counts.recorded, 3);
        }
    }
    #[test]
    fn zero_median_and_noise_both_visible() {
        let mut m = manifest(vec![series('a', &[0, 0, 0]), series('b', &[1, 2, 3])]);
        m.policy.max_observed_range_bps = 0;
        let r = evaluate(&m);
        assert_eq!(
            r.comparisons[0].median_assessment,
            MedianAssessment::RelativeUndefined
        );
        assert_eq!(
            r.comparisons[0].limitations,
            vec![
                PairLimitation::LeftMedianZero,
                PairLimitation::RightSpreadAboveLimit
            ]
        );
        assert_eq!(r.comparisons[0].numerical_delta.unwrap().median_twice_ns, 4);
    }
    #[test]
    fn partial_samples_keep_known_subset_statistics_but_never_compare() {
        let a = series('a', &[1, 3, 5, 7, 9, 11, 13, 15]);
        let mut b = series('b', &[2, 4, 6, 8, 10, 12, 14, 16]);
        b.samples = vec![
            observation(1, ObservationState::Recorded, Some(2)),
            observation(2, ObservationState::Failed, None),
            observation(3, ObservationState::Timeout, None),
            observation(4, ObservationState::NotRun, None),
            observation(5, ObservationState::Unknown, None),
            observation(7, ObservationState::Recorded, Some(14)),
            observation(8, ObservationState::Recorded, Some(16)),
        ];
        let r = evaluate(&manifest(vec![a, b]));
        assert_eq!(
            r.series[1].sample_counts,
            PhaseCounts {
                expected: 8,
                submitted: 7,
                recorded: 3,
                failed: 1,
                timeout: 1,
                not_run: 1,
                unknown: 1,
                missing: 1
            }
        );
        assert_eq!(r.series[1].sample_coverage, SampleCoverage::Partial);
        assert_eq!(r.series[1].sample_statistics.unwrap().recorded_count, 3);
        assert_eq!(r.series[1].sample_statistics.unwrap().median_twice_ns, 28);
        assert_eq!(r.series[1].sample_statistics.unwrap().p95_ns, 16);
        assert!(r.series[1].minimum_recorded_count_met);
        assert_eq!(
            r.series[1].observed_spread,
            SpreadAssessment::IncompleteOrInsufficient
        );
        assert_eq!(r.comparisons[0].numerical_delta, None);
        assert_eq!(
            r.comparisons[0].median_assessment,
            MedianAssessment::NotCompared
        );
        assert!(r.comparisons[0]
            .limitations
            .contains(&PairLimitation::RightSamplesIncomplete));
    }
    #[test]
    fn no_recorded_values_no_statistics_and_complete_small_count_not_compared() {
        let mut a = series('a', &[0, 0, 0]);
        a.samples.clear();
        let r = evaluate(&manifest(vec![a, series('b', &[3, 4, 5])]));
        assert_eq!(r.series[0].sample_coverage, SampleCoverage::NoneRecorded);
        assert_eq!(r.series[0].sample_statistics, None);
        assert_eq!(r.series[0].sample_counts.missing, 3);
        assert!(r.comparisons[0]
            .limitations
            .contains(&PairLimitation::LeftBelowMinimum));
        let r = evaluate(&manifest(vec![series('a', &[1, 2]), series('b', &[8, 9])]));
        assert_eq!(r.series[0].sample_coverage, SampleCoverage::Complete);
        assert!(!r.series[0].minimum_recorded_count_met);
        assert_eq!(r.series[0].sample_statistics.unwrap().median_twice_ns, 3);
        assert_eq!(r.comparisons[0].numerical_delta, None);
    }
    #[test]
    fn warmups_excluded_zero_warmup_valid_and_missing_warmup_blocks_pair() {
        let mut a = series('a', &[9, 9, 9]);
        let mut b = series('b', &[8, 8, 8]);
        assert!(
            evaluate(&manifest(vec![a.clone(), b.clone()])).comparisons[0]
                .numerical_delta
                .is_some()
        );
        a.expected_warmups = 1;
        a.warmups.push(observation(
            1,
            ObservationState::Recorded,
            Some(MAX_DURATION_NS),
        ));
        b.expected_warmups = 1;
        b.warmups.push(observation(
            1,
            ObservationState::Recorded,
            Some(MAX_DURATION_NS),
        ));
        let r = evaluate(&manifest(vec![a.clone(), b.clone()]));
        assert_eq!(r.series[0].sample_statistics.unwrap().max_ns, 9);
        assert_eq!(
            r.comparisons[0].numerical_delta.unwrap().median_twice_ns,
            -2
        );
        b.warmups.clear();
        let r = evaluate(&manifest(vec![a.clone(), b.clone()]));
        assert_eq!(r.series[1].warmup_counts.missing, 1);
        assert_eq!(r.comparisons[0].numerical_delta, None);
        for state in [
            ObservationState::Failed,
            ObservationState::Timeout,
            ObservationState::NotRun,
            ObservationState::Unknown,
        ] {
            b.warmups = vec![observation(1, state, None)];
            let r = evaluate(&manifest(vec![a.clone(), b.clone()]));
            assert_eq!(r.comparisons[0].numerical_delta, None);
            assert!(r.comparisons[0]
                .limitations
                .contains(&PairLimitation::RightWarmupsIncomplete));
        }
        b.expected_warmups = 0;
        b.warmups.clear();
        let r = evaluate(&manifest(vec![a, b]));
        assert_eq!(
            r.comparisons[0].context_mismatches,
            vec![ContextAxis::ExpectedWarmups]
        );
    }
    #[test]
    fn all_context_axes_exact_known_mismatch_and_null_null_unknown() {
        let a = series('a', &[1, 1, 1]);
        for axis in 0..7 {
            let mut b = series('b', &[2, 2, 2]);
            let target = match axis {
                0 => &mut b.context.project_scope_sha256,
                1 => &mut b.context.workload_sha256,
                2 => &mut b.context.input_sha256,
                3 => &mut b.context.host_sha256,
                4 => &mut b.context.compiler_sha256,
                5 => &mut b.context.settings_sha256,
                _ => &mut b.context.measurement_protocol_sha256,
            };
            *target = Some("f".repeat(64));
            let r = evaluate(&manifest(vec![a.clone(), b]));
            assert_eq!(
                r.comparisons[0].context_comparison,
                ContextComparison::KnownMismatch
            );
            assert_eq!(
                r.comparisons[0].context_mismatches,
                vec![a.context.axes()[axis].0]
            );
            assert_eq!(r.comparisons[0].numerical_delta, None);
        }
        let mut b = series('b', &[2, 2, 2]);
        b.context.host_sha256 = None;
        b.context.compiler_sha256 = Some("f".repeat(64));
        let mut a = a;
        a.context.host_sha256 = None;
        let r = evaluate(&manifest(vec![a.clone(), b.clone()]));
        assert_eq!(
            r.comparisons[0].context_mismatches,
            vec![ContextAxis::Compiler]
        );
        assert_eq!(
            r.comparisons[0].unknown_context_axes,
            vec![ContextAxis::Host]
        );
        assert_eq!(
            r.comparisons[0].limitations,
            vec![
                PairLimitation::ContextMismatch,
                PairLimitation::UnknownContext
            ]
        );
        b.context.compiler_sha256 = a.context.compiler_sha256.clone();
        let r = evaluate(&manifest(vec![a, b]));
        assert_eq!(
            r.comparisons[0].context_comparison,
            ContextComparison::Indeterminate
        );
        assert_eq!(r.comparisons[0].numerical_delta, None);
    }
    #[test]
    fn planned_count_mismatch_even_when_both_complete_blocks_delta() {
        let r = evaluate(&manifest(vec![
            series('a', &[1, 1, 1]),
            series('b', &[2, 2, 2, 2]),
        ]));
        assert_eq!(
            r.comparisons[0].context_mismatches,
            vec![ContextAxis::ExpectedSamples]
        );
        assert_eq!(r.comparisons[0].numerical_delta, None);
    }
    #[test]
    fn same_or_unknown_revision_not_cross_revision_comparison() {
        let a = series('a', &[4, 4, 4]);
        let same = series('a', &[3, 3, 3]);
        let r = evaluate(&manifest(vec![a.clone(), same]));
        assert_eq!(
            r.comparisons[0].revision_relation,
            RevisionRelation::SameDeclared
        );
        assert_eq!(r.comparisons[0].numerical_delta, None);
        let mut b = series('b', &[8, 8, 8]);
        b.revision = None;
        let r = evaluate(&manifest(vec![a, b]));
        assert_eq!(
            r.comparisons[0].revision_relation,
            RevisionRelation::Unknown
        );
        assert_eq!(r.comparisons[0].numerical_delta, None);
    }
    #[test]
    fn adjacent_pairs_not_pooled_or_skipped_and_reverse_sign_exact() {
        let a = series('a', &[4, 4, 4]);
        let mut b = series('b', &[2, 2, 2]);
        b.context.host_sha256 = None;
        let c = series('c', &[8, 8, 8]);
        let r = evaluate(&manifest(vec![a.clone(), b, c.clone()]));
        assert_eq!(r.adjacent_pair_count, 2);
        assert_eq!(r.numerically_compared_pairs, 0);
        assert_eq!(
            (
                r.comparisons[1].left_series_ordinal,
                r.comparisons[1].right_series_ordinal
            ),
            (2, 3)
        );
        let forward = evaluate(&manifest(vec![a.clone(), c.clone()]));
        let reverse = evaluate(&manifest(vec![c, a]));
        assert_eq!(
            forward.comparisons[0]
                .numerical_delta
                .unwrap()
                .median_twice_ns,
            8
        );
        assert_eq!(
            reverse.comparisons[0]
                .numerical_delta
                .unwrap()
                .median_twice_ns,
            -8
        );
        assert_eq!(forward.comparisons[0].numerical_delta.unwrap().p95_ns, 4);
        assert_eq!(reverse.comparisons[0].numerical_delta.unwrap().p95_ns, -4);
    }
    #[test]
    fn large_exact_integer_arithmetic_no_overflow_or_float_rounding() {
        let a = series('a', &[1, 1, 1, 1]);
        let b = series(
            'b',
            &[
                MAX_DURATION_NS - 1,
                MAX_DURATION_NS - 1,
                MAX_DURATION_NS,
                MAX_DURATION_NS,
            ],
        );
        let mut m = manifest(vec![a, b]);
        m.policy.practical_median_difference_bps = MAX_POLICY_BPS;
        let r = evaluate(&m);
        assert_eq!(
            r.series[1].sample_statistics.unwrap().median_twice_ns,
            2 * MAX_DURATION_NS - 1
        );
        assert_eq!(
            r.comparisons[0].numerical_delta.unwrap().median_twice_ns,
            2 * MAX_DURATION_NS as i64 - 3
        );
        assert_eq!(
            r.comparisons[0].median_assessment,
            MedianAssessment::HigherObservedMedian
        );
    }
    #[test]
    fn invalid_observation_states_ordinals_ranges_and_duplicates_rejected() {
        let good = series('a', &[1, 2, 3]);
        for bad in [
            observation(0, ObservationState::Recorded, Some(1)),
            observation(4, ObservationState::Recorded, Some(1)),
            observation(2, ObservationState::Recorded, Some(1)),
            observation(1, ObservationState::Recorded, None),
            observation(1, ObservationState::Recorded, Some(MAX_DURATION_NS + 1)),
            observation(1, ObservationState::Failed, Some(0)),
            observation(1, ObservationState::Timeout, Some(1)),
            observation(1, ObservationState::Unknown, Some(1)),
            observation(1, ObservationState::NotRun, Some(0)),
        ] {
            let mut s = good.clone();
            s.samples[0] = bad;
            assert!(evaluate_performance(&manifest(vec![s])).is_err());
        }
        let mut s = good;
        s.warmups
            .push(observation(1, ObservationState::Recorded, Some(0)));
        assert!(evaluate_performance(&manifest(vec![s])).is_err());
    }
    #[test]
    fn strict_wire_shapes_and_enum_literal_types_original_duplicates() {
        let m = manifest(vec![series('a', &[1, 2, 3])]);
        let v = serde_json::to_value(&m).unwrap();
        let mut invalid = vec![json!([])];
        let mut x = v.clone();
        x["source_kind"] = json!("recorded");
        invalid.push(x);
        let mut x = v.clone();
        x["metric"] = json!("peak_mem");
        invalid.push(x);
        let mut x = v.clone();
        x["policy"] = json!([3, 100, 100]);
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["context"] = json!([]);
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["samples"][0] = json!([1, "recorded", 1]);
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["samples"][0]["state"] = json!({"recorded":null});
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["samples"][0]["duration_ns"] = json!(1.0);
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["samples"][0]
            .as_object_mut()
            .unwrap()
            .remove("duration_ns");
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["context"]
            .as_object_mut()
            .unwrap()
            .remove("host_sha256");
        invalid.push(x);
        let mut x = v.clone();
        x["series"][0]["private_extra"] = json!("private_marker");
        invalid.push(x);
        for value in invalid {
            assert!(parse_performance_manifest(&serde_json::to_vec(&value).unwrap()).is_err());
        }
        let raw = serde_json::to_string(&m).unwrap();
        for (needle, replacement) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_version\":1",
            ),
            ("\"duration_ns\":1", "\"duration_ns\":0,\"duration_ns\":1"),
            ("\"host_sha256\":", "\"host_sha256\":null,\"host_sha256\":"),
        ] {
            assert!(raw.contains(needle));
            assert!(
                parse_performance_manifest(raw.replace(needle, replacement).as_bytes()).is_err()
            );
        }
    }
    #[test]
    fn bounds_policy_digests_and_empty_series() {
        assert!(evaluate_performance(&manifest(vec![])).is_err());
        let mut m = manifest(vec![series('a', &[1, 2, 3])]);
        m.policy.minimum_samples = 2;
        assert!(evaluate_performance(&m).is_err());
        m.policy.minimum_samples = 1001;
        assert!(evaluate_performance(&m).is_err());
        m.policy.minimum_samples = 3;
        m.policy.max_observed_range_bps = MAX_POLICY_BPS + 1;
        assert!(evaluate_performance(&m).is_err());
        m.policy.max_observed_range_bps = 0;
        m.policy.practical_median_difference_bps = MAX_POLICY_BPS + 1;
        assert!(evaluate_performance(&m).is_err());
        m.policy.practical_median_difference_bps = 0;
        m.series[0].context.host_sha256 = Some("A".repeat(64));
        assert!(evaluate_performance(&m).is_err());
        m.series[0].context.host_sha256 = None;
        m.series[0].revision = Some("a".repeat(39));
        assert!(evaluate_performance(&m).is_err());
        let mut m = manifest(vec![series('a', &[1, 2, 3]); MAX_SERIES + 1]);
        assert!(evaluate_performance(&m).is_err());
        m.series.truncate(1);
        m.series[0].expected_samples = 0;
        assert!(evaluate_performance(&m).is_err());
        m.series[0].expected_samples = MAX_SAMPLES + 1;
        assert!(evaluate_performance(&m).is_err());
        m.series[0].expected_samples = 3;
        m.series[0].expected_warmups = MAX_WARMUPS + 1;
        assert!(evaluate_performance(&m).is_err());
        let empty = PerformanceSeries {
            expected_samples: 1_000,
            expected_warmups: 100,
            samples: vec![],
            ..series('a', &[1, 2, 3])
        };
        assert!(evaluate_performance(&manifest(vec![empty; 10])).is_err());
        let mut bytes = serde_json::to_vec(&manifest(vec![series('a', &[1, 2, 3])])).unwrap();
        bytes.resize(MAX_PERFORMANCE_BYTES, b' ');
        assert!(parse_performance_manifest(&bytes).is_ok());
        bytes.push(b' ');
        assert!(parse_performance_manifest(&bytes).is_err());
    }
    #[test]
    fn sample_order_ordinal_stability_single_series_and_private_data_absent() {
        let mut m = manifest(vec![series('a', &[8, 7, 6]), series('b', &[9, 8, 7])]);
        let original = evaluate(&m);
        m.series[1].samples.reverse();
        assert_eq!(original, evaluate(&m));
        let output = serde_json::to_string(&original).unwrap();
        for marker in [
            "\"revision\"",
            "\"samples\"",
            "\"duration_ns\"",
            &"a".repeat(40),
            &"b".repeat(40),
            &"4".repeat(64),
        ] {
            assert!(!output.contains(marker));
        }
        assert_eq!(original.verification, ImportVerification::UnverifiedImport);
        assert_eq!(original.gate, ImportGate::Indeterminate);
        m.series.truncate(1);
        assert_eq!(evaluate(&m).adjacent_pair_count, 0);
    }
}
