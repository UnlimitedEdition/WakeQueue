//! Paired, historical observations on the same frozen tasks.
//!
//! This intentionally reports observed changes, not rankings, causal claims,
//! model capability estimates, or guarantees about comparable execution conditions.
use crate::model::{validate_date, validate_model, Attempt, Outcome, Queue, SCHEMA_VERSION};
use anyhow::{ensure, Result};
use jiff::{civil::Date, tz::TimeZone};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Classification {
    PassAfterFail,
    FailAfterPass,
    BothPassed,
    BothFailed,
    Unresolved,
    MixedEvidence,
    Missing,
}

impl Classification {
    pub fn label(self) -> &'static str {
        match self {
            Self::PassAfterFail => "pass_after_fail",
            Self::FailAfterPass => "fail_after_pass",
            Self::BothPassed => "both_passed",
            Self::BothFailed => "both_failed",
            Self::Unresolved => "unresolved",
            Self::MixedEvidence => "mixed_evidence",
            Self::Missing => "missing",
        }
    }

    fn decisive(self) -> bool {
        matches!(
            self,
            Self::PassAfterFail | Self::FailAfterPass | Self::BothPassed | Self::BothFailed
        )
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ComparisonEntry {
    pub task_id: String,
    pub title: String,
    pub base_revision: String,
    pub demo: bool,
    pub baseline: Option<Attempt>,
    pub candidate: Option<Attempt>,
    pub classification: Classification,
    /// Candidate minus baseline, only for same-kind decisive pairs.
    pub duration_delta_ms: Option<i64>,
    /// Optional observed usage difference; null never means zero.
    pub cost_delta_micros: Option<i64>,
    pub tokens_delta: Option<i64>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ComparisonSummary {
    pub total_tasks: usize,
    pub included_tasks: usize,
    pub excluded_demo: usize,
    pub included_demo: usize,
    pub pairs: usize,
    pub pass_after_fail: usize,
    pub fail_after_pass: usize,
    pub both_passed: usize,
    pub both_failed: usize,
    pub unresolved: usize,
    pub mixed_evidence: usize,
    pub missing: usize,
}

impl ComparisonSummary {
    fn add(&mut self, entry: &ComparisonEntry) {
        self.included_tasks += 1;
        if entry.demo {
            self.included_demo += 1;
        }
        if entry.baseline.is_some() && entry.candidate.is_some() {
            self.pairs += 1;
        }
        match entry.classification {
            Classification::PassAfterFail => self.pass_after_fail += 1,
            Classification::FailAfterPass => self.fail_after_pass += 1,
            Classification::BothPassed => self.both_passed += 1,
            Classification::BothFailed => self.both_failed += 1,
            Classification::Unresolved => self.unresolved += 1,
            Classification::MixedEvidence => self.mixed_evidence += 1,
            Classification::Missing => self.missing += 1,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ComparisonScope {
    pub baseline: String,
    pub candidate: String,
    #[serde(deserialize_with = "crate::model::deserialize_date")]
    pub date: Date,
    pub include_demo: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Comparison {
    pub schema_version: u32,
    pub generated_for: ComparisonScope,
    pub summary: ComparisonSummary,
    pub tasks: Vec<ComparisonEntry>,
    pub interpretation: String,
}

fn latest<'a>(attempts: &'a [Attempt], model: &str, date: Date) -> Option<&'a Attempt> {
    // max_by_key returns the last entry on exact timestamp ties. This is
    // deterministic in persisted insertion order; record's sort is stable.
    attempts
        .iter()
        .filter(|attempt| {
            attempt.model == model && attempt.recorded_at.to_zoned(TimeZone::UTC).date() <= date
        })
        .max_by_key(|attempt| attempt.recorded_at)
}

fn classify(baseline: Option<&Attempt>, candidate: Option<&Attempt>) -> Classification {
    match (baseline, candidate) {
        (Some(a), Some(b)) if a.evidence_kind != b.evidence_kind => Classification::MixedEvidence,
        (Some(a), Some(b)) => match (a.outcome, b.outcome) {
            (Outcome::Failed, Outcome::Passed) => Classification::PassAfterFail,
            (Outcome::Passed, Outcome::Failed) => Classification::FailAfterPass,
            (Outcome::Passed, Outcome::Passed) => Classification::BothPassed,
            (Outcome::Failed, Outcome::Failed) => Classification::BothFailed,
            _ => Classification::Unresolved,
        },
        _ => Classification::Missing,
    }
}

fn delta(a: Option<u64>, b: Option<u64>) -> Option<i64> {
    // Validation bounds all applicable integers safely below i64::MAX.
    Some(i64::try_from(b?).ok()? - i64::try_from(a?).ok()?)
}

pub fn compare(
    queue: &Queue,
    baseline: &str,
    candidate: &str,
    date: Date,
    include_demo: bool,
) -> Result<Comparison> {
    queue.validate()?;
    validate_model(baseline)?;
    validate_model(candidate)?;
    validate_date(date)?;
    ensure!(
        baseline != candidate,
        "baseline and candidate must be different exact model identifiers"
    );
    let mut summary = ComparisonSummary {
        total_tasks: queue.tasks.len(),
        ..Default::default()
    };
    let mut entries = Vec::new();
    for entry in &queue.tasks {
        if entry.task.demo && !include_demo {
            summary.excluded_demo += 1;
            continue;
        }
        let a = latest(&entry.attempts, baseline, date);
        let b = latest(&entry.attempts, candidate, date);
        let classification = classify(a, b);
        let (duration_delta_ms, cost_delta_micros, tokens_delta) = if classification.decisive() {
            if let (Some(a), Some(b)) = (a, b) {
                (
                    delta(Some(a.duration_ms), Some(b.duration_ms)),
                    delta(a.cost_micros, b.cost_micros),
                    delta(a.tokens, b.tokens),
                )
            } else {
                (None, None, None)
            }
        } else {
            (None, None, None)
        };
        let row = ComparisonEntry {
            task_id: entry.task.id.clone(),
            title: entry.task.title.clone(),
            base_revision: entry.task.base_revision.clone(),
            demo: entry.task.demo,
            baseline: a.cloned(),
            candidate: b.cloned(),
            classification,
            duration_delta_ms,
            cost_delta_micros,
            tokens_delta,
        };
        summary.add(&row);
        entries.push(row);
    }
    entries.sort_by(|a, b| a.task_id.cmp(&b.task_id));
    Ok(Comparison {
        schema_version: SCHEMA_VERSION,
        generated_for: ComparisonScope { baseline: baseline.into(), candidate: candidate.into(), date, include_demo },
        summary,
        tasks: entries,
        interpretation: "Latest recorded observations for the same frozen task and base revision. Pair labels describe baseline and candidate roles, not chronological order. Only same-evidence-kind decisive pairs receive outcome and usage comparisons; null usage is unknown. Equal evidence kinds do not prove matched execution conditions, model provenance, or independent task correctness. No effect size, model ranking or causal claim is inferred. Demo task data is synthetic; evidence_kind=demo is illustrative. Actual measurements on synthetic tasks do not establish real-world generalization.".into(),
    })
}
