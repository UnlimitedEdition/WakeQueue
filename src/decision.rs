//! Deterministic, conservative review policy. A new model name is an
//! opportunity to test, not a prediction of improved capability.
use crate::model::{
    validate_date, validate_model, Attempt, EvidenceKind, Outcome, Queue, QueueEntry, Risk, Task,
    SCHEMA_VERSION,
};
use anyhow::Result;
use jiff::{civil::Date, tz::TimeZone};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Ready,
    Retry,
    Waiting,
    Blocked,
    Review,
    Due,
}

impl Status {
    pub fn label(self) -> &'static str {
        match self {
            Self::Ready => "ready",
            Self::Retry => "retry",
            Self::Waiting => "waiting",
            Self::Blocked => "blocked",
            Self::Review => "review",
            Self::Due => "due",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Decision {
    pub status: Status,
    pub reason: String,
}

impl Decision {
    fn new(status: Status, reason: impl Into<String>) -> Self {
        Self {
            status,
            reason: reason.into(),
        }
    }
}

fn exceeds_budget(task: &Task, attempt: &Attempt) -> bool {
    attempt.duration_ms > task.budget.max_runtime_seconds * 1000
        || attempt
            .cost_micros
            .is_some_and(|value| value > task.budget.max_cost_micros)
        || attempt
            .tokens
            .is_some_and(|value| value > task.budget.max_tokens)
}

fn review_pass(task: &Task, attempt: &Attempt) -> Decision {
    let details = match attempt.evidence_kind {
        EvidenceKind::Measured => "A locally executed command exited successfully; inspect its evidence and independently check the acceptance criteria before approving any changes.",
        EvidenceKind::Reported => "A reported pass is not independently verified; inspect the evidence and validate the acceptance criteria before approving any changes.",
        EvidenceKind::Demo => "Illustrative pass only; this is not a measured or independently verified result.",
    };
    let budget = if exceeds_budget(task, attempt) {
        " Recorded run exceeded at least one budget; review the overrun."
    } else if attempt.cost_micros.is_none() || attempt.tokens.is_none() {
        " Cost/token usage is not fully reported."
    } else {
        ""
    };
    Decision::new(Status::Review, format!("{details}{budget}"))
}

/// Prioritizes risk and deadlines over optimistic model upgrade heuristics.
/// The supplied date is used for reproducible reports and filters future-dated records.
pub fn decide(entry: &QueueEntry, model: &str, date: Date) -> Decision {
    let task = &entry.task;
    if matches!(task.risk, Risk::High | Risk::Critical) {
        return Decision::new(Status::Blocked, "High or critical risk: do not defer to future models; an owner must triage immediately.");
    }
    if task.deadline.is_some_and(|deadline| deadline <= date) {
        return Decision::new(
            Status::Due,
            "Hard deadline reached: owner must prioritize and decide next action now.",
        );
    }
    let mut relevant: Vec<&Attempt> = entry
        .attempts
        .iter()
        .filter(|a| a.recorded_at.to_zoned(TimeZone::UTC).date() <= date)
        .collect();
    relevant.sort_by_key(|a| a.recorded_at);
    // Evaluate each model's most recent attempt; obsolete successes should not hide
    // a later failed attempt on that same model.
    let mut seen_models = HashSet::new();
    if let Some(pass) = relevant
        .iter()
        .rev()
        .copied()
        .find(|a| seen_models.insert(a.model.as_str()) && a.outcome == Outcome::Passed)
    {
        return review_pass(task, pass);
    }
    if let Some(attempt) = relevant.iter().rev().find(|a| a.model == model) {
        if exceeds_budget(task, attempt) {
            return Decision::new(Status::Blocked, "Latest attempt with this candidate exceeded a configured budget; review the budget and evidence before retrying.");
        }
        return match attempt.outcome {
            Outcome::Failed => Decision::new(Status::Waiting, "This exact model was already tried without success; choose a different model or manually reassess the task."),
            Outcome::Inconclusive | Outcome::Error if date >= task.review_on => Decision::new(Status::Retry, "Previous attempt with this model was inconclusive or encountered an execution error; review date reached, so a bounded retry is eligible."),
            Outcome::Inconclusive | Outcome::Error => Decision::new(Status::Waiting, format!("Previous attempt with this model did not yield a verdict; wait until the review date ({}), or select another candidate.", task.review_on)),
            Outcome::Passed => review_pass(task, attempt),
        };
    }
    if !relevant.is_empty() {
        return Decision::new(Status::Retry, "No prior attempt with this exact model identifier. A bounded retry is eligible; improvement is not guaranteed.");
    }
    if date >= task.review_on {
        Decision::new(Status::Ready, "Review date reached and there is no recorded attempt; eligible for owner-approved evaluation.")
    } else {
        Decision::new(
            Status::Waiting,
            format!("Review date is {}; no prior attempt yet.", task.review_on),
        )
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GeneratedFor {
    pub model: String,
    #[serde(deserialize_with = "crate::model::deserialize_date")]
    pub date: Date,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub task_id: Option<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Summary {
    pub total: usize,
    pub ready: usize,
    pub retry: usize,
    pub waiting: usize,
    pub blocked: usize,
    pub review: usize,
    pub due: usize,
}

impl Summary {
    fn add(&mut self, status: Status) {
        self.total += 1;
        match status {
            Status::Ready => self.ready += 1,
            Status::Retry => self.retry += 1,
            Status::Waiting => self.waiting += 1,
            Status::Blocked => self.blocked += 1,
            Status::Review => self.review += 1,
            Status::Due => self.due += 1,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReportEntry {
    pub task: Task,
    pub decision: Decision,
    pub attempts: Vec<Attempt>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Report {
    pub schema_version: u32,
    pub generated_for: GeneratedFor,
    pub summary: Summary,
    pub tasks: Vec<ReportEntry>,
}

pub fn report(queue: &Queue, model: &str, date: Date) -> Result<Report> {
    report_selected(queue, model, date, None)
}

pub fn report_selected(
    queue: &Queue,
    model: &str,
    date: Date,
    selected_task: Option<&str>,
) -> Result<Report> {
    queue.validate()?;
    if let Some(id) = selected_task {
        queue.get(id)?;
    }
    validate_model(model)?;
    validate_date(date)?;
    let mut entries: Vec<_> = queue
        .tasks
        .iter()
        .filter(|entry| selected_task.is_none_or(|id| entry.task.id == id))
        .map(|entry| {
            let mut attempts: Vec<_> = entry
                .attempts
                .iter()
                .filter(|a| a.recorded_at.to_zoned(TimeZone::UTC).date() <= date)
                .cloned()
                .collect();
            attempts.sort_by_key(|a| a.recorded_at);
            ReportEntry {
                task: entry.task.clone(),
                decision: decide(entry, model, date),
                attempts,
            }
        })
        .collect();
    entries.sort_by(|a, b| a.task.id.cmp(&b.task.id));
    let mut summary = Summary::default();
    for entry in &entries {
        summary.add(entry.decision.status);
    }
    Ok(Report {
        schema_version: SCHEMA_VERSION,
        generated_for: GeneratedFor {
            model: model.into(),
            date,
            task_id: selected_task.map(str::to_owned),
        },
        summary,
        tasks: entries,
    })
}
