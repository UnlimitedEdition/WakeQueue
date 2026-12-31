//! Transparent offline ordering of explicit technical-debt declarations.
//!
//! No scores, predictions, queue mutations, scheduling, deferral decisions or
//! execution. Risk, urgency, deadline, impact and blockers are supplied, not
//! inferred. Ordinal output is a proposal for human review only.
use crate::checks::{ImportGate, ImportVerification};
use anyhow::{ensure, Result};
use jiff::civil::Date;
use serde::{Deserialize, Serialize};
use std::cmp::Reverse;
use std::collections::{HashMap, HashSet};

pub const TRIAGE_SCHEMA_VERSION: u32 = 1;
pub const MAX_TRIAGE_BYTES: usize = 1024 * 1024;
pub const MAX_TASKS: usize = 1_000;
pub const MAX_BLOCKERS_PER_TASK: usize = 100;
pub const MAX_BLOCKER_REFS: usize = 10_000;
pub const MAX_ID_BYTES: usize = 80;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TriageManifest {
    pub schema_version: u32,
    pub evaluation_date: String,
    pub tasks: Vec<DebtTask>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DebtTask {
    pub id: String,
    pub risk: DebtRisk,
    pub status: TaskStatus,
    pub urgency: Urgency,
    pub deadline: Option<String>,
    pub impact: Option<Impact>,
    /// Explicitly declared current blockers, not a discovered graph of all
    /// dependencies. Nothing automatically clears a blocker declaration.
    pub blocking_dependencies: Vec<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DebtRisk {
    Low,
    Medium,
    High,
    Critical,
}
impl DebtRisk {
    fn order(self) -> u8 {
        match self {
            Self::Critical => 3,
            Self::High => 2,
            Self::Medium => 1,
            Self::Low => 0,
        }
    }
    fn human_review(self) -> bool {
        matches!(self, Self::Critical | Self::High)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TaskStatus {
    Open,
    Blocked,
    Completed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Urgency {
    Routine,
    Soon,
    Urgent,
}
impl Urgency {
    fn order(self) -> u8 {
        match self {
            Self::Urgent => 2,
            Self::Soon => 1,
            Self::Routine => 0,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Impact {
    Low,
    Medium,
    High,
}
impl Impact {
    // Enum order only, not numeric measures or sums of business impact.
    fn order(self) -> u8 {
        match self {
            Self::High => 3,
            Self::Medium => 2,
            Self::Low => 1,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DeadlineStatus {
    Overdue,
    DueToday,
    Upcoming,
    NotDeclared,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ReviewLane {
    HumanReviewRequired,
    RoutineReview,
    BlockedReview,
    CompletedExcluded,
}
impl ReviewLane {
    fn order(self) -> u8 {
        match self {
            Self::HumanReviewRequired => 0,
            Self::RoutineReview => 1,
            Self::BlockedReview => 2,
            Self::CompletedExcluded => 3,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TriageReason {
    HighOrCriticalRisk,
    Urgent,
    DeadlineOverdue,
    DeadlineDueToday,
    ImpactUnknown,
    DeclaredBlocked,
    BlockingDependenciesDeclared,
    SelfBlocker,
    UnknownBlocker,
    DeclaredCompletedBlocker,
    CompletedWithBlockers,
    CompletedExcluded,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TriageEntry {
    /// One-based task position in this exact input order; not a durable ID.
    pub ordinal: usize,
    pub declared_status: TaskStatus,
    pub risk: DebtRisk,
    pub urgency: Urgency,
    pub deadline_status: DeadlineStatus,
    /// None remains explicitly unknown: no impact value is imputed.
    pub impact: Option<Impact>,
    pub effective_blocked: bool,
    pub known_blocker_ordinals: Vec<usize>,
    pub unknown_blocker_count: usize,
    pub declared_completed_blocker_count: usize,
    pub lane: ReviewLane,
    pub reasons: Vec<TriageReason>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TriageSummary {
    pub schema_version: u32,
    pub task_count: usize,
    pub human_review_required_count: usize,
    pub routine_review_count: usize,
    pub blocked_review_count: usize,
    pub completed_excluded_count: usize,
    /// Review proposals only, not an execution order. Excludes consistent completed declarations.
    pub ranked_ordinals: Vec<usize>,
    pub tasks: Vec<TriageEntry>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

/// Shape preflight rejects alternate Serde encodings. Deserialize original bytes
/// to retain duplicate-member detection. Never echo untrusted parser diagnostics.
pub fn parse_triage_manifest(bytes: &[u8]) -> Result<TriageManifest> {
    ensure!(
        bytes.len() <= MAX_TRIAGE_BYTES,
        "triage manifest exceeds size limit"
    );
    {
        let shape: serde_json::Value = serde_json::from_slice(bytes)
            .map_err(|_| anyhow::anyhow!("invalid triage manifest JSON"))?;
        ensure!(valid_shape(&shape), "invalid triage manifest JSON");
    }
    let manifest: TriageManifest = serde_json::from_slice(bytes)
        .map_err(|_| anyhow::anyhow!("invalid triage manifest JSON"))?;
    manifest.validate()?;
    Ok(manifest)
}

fn valid_shape(value: &serde_json::Value) -> bool {
    use serde_json::Value;
    let Some(root) = value.as_object() else {
        return false;
    };
    root.len() == 3
        && root.get("schema_version").and_then(Value::as_u64).is_some()
        && root.get("evaluation_date").is_some_and(Value::is_string)
        && root
            .get("tasks")
            .and_then(Value::as_array)
            .is_some_and(|tasks| {
                tasks.iter().all(|value| {
                    value.as_object().is_some_and(|object| {
                        object.len() == 7
                            && ["id", "risk", "status", "urgency"]
                                .iter()
                                .all(|field| object.get(*field).is_some_and(Value::is_string))
                            && ["deadline", "impact"].iter().all(|field| {
                                object
                                    .get(*field)
                                    .is_some_and(|v| v.is_null() || v.is_string())
                            })
                            && object
                                .get("blocking_dependencies")
                                .and_then(Value::as_array)
                                .is_some_and(|refs| refs.iter().all(Value::is_string))
                    })
                })
            })
}

fn valid_id(token: &str) -> bool {
    let bytes = token.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_ID_BYTES
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes.iter().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'.' | b'_' | b'-')
        })
        && !token.contains("..")
        && !token.ends_with('.')
}

fn date(value: &str) -> Result<Date> {
    let bytes = value.as_bytes();
    ensure!(
        bytes.len() == 10
            && bytes[4] == b'-'
            && bytes[7] == b'-'
            && bytes
                .iter()
                .enumerate()
                .all(|(i, b)| i == 4 || i == 7 || b.is_ascii_digit())
            && &bytes[..4] != b"0000",
        "invalid declared calendar date"
    );
    value
        .parse::<Date>()
        .map_err(|_| anyhow::anyhow!("invalid declared calendar date"))
}

impl TriageManifest {
    fn validate(&self) -> Result<(Date, Vec<Option<Date>>)> {
        ensure!(
            self.schema_version == TRIAGE_SCHEMA_VERSION,
            "unsupported triage manifest version"
        );
        ensure!(
            (1..=MAX_TASKS).contains(&self.tasks.len()),
            "invalid task count"
        );
        let as_of = date(&self.evaluation_date)?;
        let mut ids = HashSet::with_capacity(self.tasks.len());
        let mut total_refs = 0;
        let mut deadlines = Vec::with_capacity(self.tasks.len());
        for task in &self.tasks {
            ensure!(valid_id(&task.id), "invalid task identifier");
            ensure!(ids.insert(task.id.as_str()), "duplicate task identifier");
            deadlines.push(task.deadline.as_deref().map(date).transpose()?);
            ensure!(
                task.blocking_dependencies.len() <= MAX_BLOCKERS_PER_TASK,
                "blocker count exceeds per-task limit"
            );
            total_refs += task.blocking_dependencies.len();
            ensure!(
                total_refs <= MAX_BLOCKER_REFS,
                "blocker count exceeds manifest limit"
            );
            let mut deps = HashSet::with_capacity(task.blocking_dependencies.len());
            for blocker in &task.blocking_dependencies {
                ensure!(valid_id(blocker), "invalid blocker identifier");
                ensure!(
                    deps.insert(blocker.as_str()),
                    "duplicate blocker identifier"
                );
            }
        }
        Ok((as_of, deadlines))
    }
}

fn deadline_status(as_of: Date, deadline: Option<Date>) -> DeadlineStatus {
    match deadline {
        Some(value) if value < as_of => DeadlineStatus::Overdue,
        Some(value) if value == as_of => DeadlineStatus::DueToday,
        Some(_) => DeadlineStatus::Upcoming,
        None => DeadlineStatus::NotDeclared,
    }
}

fn classify(
    task: &DebtTask,
    ordinal: usize,
    deadline_status: DeadlineStatus,
    index: &HashMap<&str, (usize, TaskStatus)>,
) -> TriageEntry {
    let mut known_blocker_ordinals = Vec::new();
    let mut unknown_blocker_count = 0;
    let mut declared_completed_blocker_count = 0;
    let mut self_blocker = false;
    for id in &task.blocking_dependencies {
        match index.get(id.as_str()) {
            Some(&(blocker_ordinal, status)) => {
                known_blocker_ordinals.push(blocker_ordinal);
                if blocker_ordinal == ordinal {
                    self_blocker = true;
                }
                if status == TaskStatus::Completed {
                    declared_completed_blocker_count += 1;
                }
            }
            None => unknown_blocker_count += 1,
        }
    }
    known_blocker_ordinals.sort_unstable();
    let effective_blocked =
        task.status == TaskStatus::Blocked || !task.blocking_dependencies.is_empty();
    let inconsistent_completed = task.status == TaskStatus::Completed && effective_blocked;
    let blocker_issue = self_blocker
        || unknown_blocker_count != 0
        || declared_completed_blocker_count != 0
        || inconsistent_completed;
    let urgent_review = task.risk.human_review()
        || task.urgency == Urgency::Urgent
        || matches!(
            deadline_status,
            DeadlineStatus::Overdue | DeadlineStatus::DueToday
        );
    let lane = if task.status == TaskStatus::Completed && !inconsistent_completed {
        ReviewLane::CompletedExcluded
    } else if blocker_issue || urgent_review {
        ReviewLane::HumanReviewRequired
    } else if effective_blocked {
        ReviewLane::BlockedReview
    } else {
        ReviewLane::RoutineReview
    };
    let mut reasons = Vec::new();
    if task.risk.human_review() {
        reasons.push(TriageReason::HighOrCriticalRisk);
    }
    if task.urgency == Urgency::Urgent {
        reasons.push(TriageReason::Urgent);
    }
    if deadline_status == DeadlineStatus::Overdue {
        reasons.push(TriageReason::DeadlineOverdue);
    }
    if deadline_status == DeadlineStatus::DueToday {
        reasons.push(TriageReason::DeadlineDueToday);
    }
    if task.impact.is_none() {
        reasons.push(TriageReason::ImpactUnknown);
    }
    if task.status == TaskStatus::Blocked {
        reasons.push(TriageReason::DeclaredBlocked);
    }
    if !task.blocking_dependencies.is_empty() {
        reasons.push(TriageReason::BlockingDependenciesDeclared);
    }
    if self_blocker {
        reasons.push(TriageReason::SelfBlocker);
    }
    if unknown_blocker_count != 0 {
        reasons.push(TriageReason::UnknownBlocker);
    }
    if declared_completed_blocker_count != 0 {
        reasons.push(TriageReason::DeclaredCompletedBlocker);
    }
    if inconsistent_completed {
        reasons.push(TriageReason::CompletedWithBlockers);
    }
    if lane == ReviewLane::CompletedExcluded {
        reasons.push(TriageReason::CompletedExcluded);
    }
    TriageEntry {
        ordinal,
        declared_status: task.status,
        risk: task.risk,
        urgency: task.urgency,
        deadline_status,
        impact: task.impact,
        effective_blocked,
        known_blocker_ordinals,
        unknown_blocker_count,
        declared_completed_blocker_count,
        lane,
        reasons,
    }
}

/// Deterministic proposal: lane, descending risk, descending urgency, earliest
/// declared deadline (not declared last), descending declared impact (unknown
/// last among otherwise tied entries), then input ordinal. No arithmetic score.
/// A valid completed declaration is excluded; contradictory completed/blocking
/// declarations instead require human review. Nothing resolves blockers.
pub fn evaluate_triage(manifest: &TriageManifest) -> Result<TriageSummary> {
    let (as_of, deadlines) = manifest.validate()?;
    let index: HashMap<&str, (usize, TaskStatus)> = manifest
        .tasks
        .iter()
        .enumerate()
        .map(|(i, t)| (t.id.as_str(), (i + 1, t.status)))
        .collect();
    let tasks: Vec<_> = manifest
        .tasks
        .iter()
        .zip(&deadlines)
        .enumerate()
        .map(|(i, (task, &deadline))| {
            classify(task, i + 1, deadline_status(as_of, deadline), &index)
        })
        .collect();
    let mut ranked: Vec<_> = tasks
        .iter()
        .filter(|row| row.lane != ReviewLane::CompletedExcluded)
        .collect();
    ranked.sort_by_key(|row| {
        let deadline = deadlines[row.ordinal - 1];
        (
            row.lane.order(),
            Reverse(row.risk.order()),
            Reverse(row.urgency.order()),
            deadline.is_none(),
            deadline,
            Reverse(row.impact.map_or(0, Impact::order)),
            row.ordinal,
        )
    });
    let count = |lane| tasks.iter().filter(|row| row.lane == lane).count();
    Ok(TriageSummary {
        schema_version: TRIAGE_SCHEMA_VERSION,
        task_count: tasks.len(),
        human_review_required_count: count(ReviewLane::HumanReviewRequired),
        routine_review_count: count(ReviewLane::RoutineReview),
        blocked_review_count: count(ReviewLane::BlockedReview),
        completed_excluded_count: count(ReviewLane::CompletedExcluded),
        ranked_ordinals: ranked.into_iter().map(|row| row.ordinal).collect(),
        tasks,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};
    fn task(id: &str) -> DebtTask {
        DebtTask {
            id: id.into(),
            risk: DebtRisk::Low,
            status: TaskStatus::Open,
            urgency: Urgency::Routine,
            deadline: None,
            impact: None,
            blocking_dependencies: vec![],
        }
    }
    fn manifest(tasks: Vec<DebtTask>) -> TriageManifest {
        TriageManifest {
            schema_version: 1,
            evaluation_date: "2026-12-31".into(),
            tasks,
        }
    }
    fn evaluate(tasks: Vec<DebtTask>) -> TriageSummary {
        let manifest = manifest(tasks);
        let before = manifest.clone();
        let r = evaluate_triage(&manifest).unwrap();
        assert_eq!(manifest, before);
        assert_eq!(r.verification, ImportVerification::UnverifiedImport);
        assert_eq!(r.gate, ImportGate::Indeterminate);
        r
    }
    fn example() -> Value {
        json!({"schema_version":1,"evaluation_date":"2026-12-31","tasks":[{"id":"private-task","risk":"medium","status":"open","urgency":"routine","deadline":null,"impact":null,"blocking_dependencies":[]}]})
    }
    fn parse(value: &Value) -> Result<TriageManifest> {
        parse_triage_manifest(&serde_json::to_vec(value).unwrap())
    }

    #[test]
    fn urgent_high_and_critical_always_before_routine_including_blocked() {
        let routine = task("routine");
        let mut blocked = task("blocked");
        blocked.status = TaskStatus::Blocked;
        let mut critical = task("critical");
        critical.risk = DebtRisk::Critical;
        critical.status = TaskStatus::Blocked;
        let mut high = task("high");
        high.risk = DebtRisk::High;
        let mut urgent = task("urgent");
        urgent.urgency = Urgency::Urgent;
        let r = evaluate(vec![routine, blocked, high, urgent, critical]);
        assert_eq!(r.ranked_ordinals, vec![5, 3, 4, 1, 2]);
        assert_eq!(r.human_review_required_count, 3);
        assert_eq!(r.routine_review_count, 1);
        assert_eq!(r.blocked_review_count, 1);
        assert!(r.tasks[4].effective_blocked);
        assert_eq!(r.tasks[4].lane, ReviewLane::HumanReviewRequired);
        assert!(r.tasks[4]
            .reasons
            .contains(&TriageReason::HighOrCriticalRisk));
    }
    #[test]
    fn due_dates_use_explicit_day_and_earliest_first_without_echo() {
        let mut future = task("future");
        future.deadline = Some("2027-01-01".into());
        let mut due = task("due");
        due.deadline = Some("2026-12-31".into());
        let mut overdue = task("overdue");
        overdue.deadline = Some("2026-12-30".into());
        let mut earlier = task("earlier");
        earlier.deadline = Some("2026-12-01".into());
        let r = evaluate(vec![future, due, overdue, earlier, task("no-deadline")]);
        assert_eq!(r.ranked_ordinals, vec![4, 3, 2, 1, 5]);
        assert_eq!(r.tasks[0].deadline_status, DeadlineStatus::Upcoming);
        assert_eq!(r.tasks[1].deadline_status, DeadlineStatus::DueToday);
        assert_eq!(r.tasks[2].deadline_status, DeadlineStatus::Overdue);
        assert_eq!(r.tasks[4].deadline_status, DeadlineStatus::NotDeclared);
        assert!(r.tasks[1].reasons.contains(&TriageReason::DeadlineDueToday));
        assert!(r.tasks[2].reasons.contains(&TriageReason::DeadlineOverdue));
        assert!(!serde_json::to_string(&r).unwrap().contains("2026-12"));
    }
    #[test]
    fn declared_impact_order_explicit_null_and_stable_ties() {
        let unknown = task("unknown");
        let mut low = task("low");
        low.impact = Some(Impact::Low);
        let mut mid = task("mid");
        mid.impact = Some(Impact::Medium);
        let mut high = task("high");
        high.impact = Some(Impact::High);
        let mut high2 = task("high2");
        high2.impact = Some(Impact::High);
        let r = evaluate(vec![unknown, low, high, mid, high2]);
        assert_eq!(r.ranked_ordinals, vec![3, 5, 4, 2, 1]);
        assert_eq!(r.tasks[0].impact, None);
        assert!(r.tasks[0].reasons.contains(&TriageReason::ImpactUnknown));
        assert_eq!(
            serde_json::to_value(&r.tasks[0]).unwrap()["impact"],
            Value::Null
        );
    }
    #[test]
    fn lexical_order_risk_then_urgency_then_deadline_not_score() {
        let mut soon = task("soon");
        soon.urgency = Urgency::Soon;
        let mut medium = task("medium");
        medium.risk = DebtRisk::Medium;
        let mut low_dated = task("low-dated");
        low_dated.deadline = Some("2027-01-01".into());
        let r = evaluate(vec![low_dated, soon, medium, task("tie1"), task("tie2")]);
        assert_eq!(r.ranked_ordinals, vec![3, 2, 1, 4, 5]);
    }
    #[test]
    fn blocker_declarations_never_automatically_clear() {
        let mut done = task("done");
        done.status = TaskStatus::Completed;
        let mut current = task("current");
        current.blocking_dependencies = vec!["pending".into()];
        let mut conflict = task("conflict");
        conflict.blocking_dependencies = vec!["done".into(), "missing".into(), "conflict".into()];
        let r = evaluate(vec![current, task("pending"), done, conflict]);
        assert_eq!(r.tasks[0].lane, ReviewLane::BlockedReview);
        assert!(r.tasks[0].effective_blocked);
        assert_eq!(r.tasks[0].known_blocker_ordinals, vec![2]);
        assert_eq!(r.tasks[3].lane, ReviewLane::HumanReviewRequired);
        assert_eq!(r.tasks[3].known_blocker_ordinals, vec![3, 4]);
        assert_eq!(r.tasks[3].unknown_blocker_count, 1);
        assert_eq!(r.tasks[3].declared_completed_blocker_count, 1);
        for reason in [
            TriageReason::SelfBlocker,
            TriageReason::UnknownBlocker,
            TriageReason::DeclaredCompletedBlocker,
        ] {
            assert!(r.tasks[3].reasons.contains(&reason));
        }
        assert_eq!(r.ranked_ordinals, vec![4, 2, 1]);
        assert_eq!(r.completed_excluded_count, 1);
    }
    #[test]
    fn inconsistent_completed_task_requires_review_otherwise_excluded() {
        let mut historical = task("historical");
        historical.status = TaskStatus::Completed;
        historical.risk = DebtRisk::Critical;
        historical.urgency = Urgency::Urgent;
        let mut inconsistent = task("contradiction");
        inconsistent.status = TaskStatus::Completed;
        inconsistent.blocking_dependencies = vec!["active".into()];
        let r = evaluate(vec![historical, inconsistent, task("active")]);
        assert_eq!(r.ranked_ordinals, vec![2, 3]);
        assert_eq!(r.tasks[0].lane, ReviewLane::CompletedExcluded);
        assert!(r.tasks[0]
            .reasons
            .contains(&TriageReason::CompletedExcluded));
        assert_eq!(r.tasks[1].lane, ReviewLane::HumanReviewRequired);
        assert!(r.tasks[1]
            .reasons
            .contains(&TriageReason::CompletedWithBlockers));
    }
    #[test]
    fn blocker_input_order_does_not_change_projection() {
        let mut target = task("target");
        target.blocking_dependencies = vec!["b".into(), "a".into()];
        let first = evaluate(vec![target.clone(), task("a"), task("b")]);
        target.blocking_dependencies.reverse();
        assert_eq!(first, evaluate(vec![target, task("a"), task("b")]));
    }
    #[test]
    fn exact_calendar_validation_no_wall_clock() {
        for invalid in [
            "2026-02-29",
            "2026-13-01",
            "2026-00-10",
            "2026-12-32",
            "0000-01-01",
            "2026-1-01",
            "2026-01-1",
            "2026-12-31T00:00:00Z",
            "+2026-12-31",
            "2026-12-31\n",
        ] {
            let mut v = example();
            v["evaluation_date"] = json!(invalid);
            assert!(parse(&v).is_err());
            let mut v = example();
            v["tasks"][0]["deadline"] = json!(invalid);
            assert!(parse(&v).is_err());
        }
        for valid in ["0001-01-01", "2028-02-29", "9999-12-31"] {
            let mut v = example();
            v["evaluation_date"] = json!(valid);
            assert!(parse(&v).is_ok());
        }
    }
    #[test]
    fn positional_tagged_unknown_and_missing_fields_are_rejected() {
        let value = example();
        assert!(parse(&json!([1, value["evaluation_date"], value["tasks"]])).is_err());
        let mut v = value.clone();
        v["tasks"][0] = json!(["private-task", "medium", "open", "routine", null, null, []]);
        assert!(parse(&v).is_err());
        for (field, variant) in [
            ("risk", "medium"),
            ("urgency", "routine"),
            ("status", "open"),
            ("impact", "low"),
        ] {
            let mut v = value.clone();
            v["tasks"][0][field] = json!({(variant):null});
            assert!(parse(&v).is_err());
            let mut v = value.clone();
            v["tasks"][0][field] = json!("private-unknown");
            assert!(parse(&v).is_err());
        }
        let mut v = value.clone();
        v["tasks"][0].as_object_mut().unwrap().remove("impact");
        assert!(parse(&v).is_err());
        let mut v = value.clone();
        v["tasks"][0].as_object_mut().unwrap().remove("deadline");
        assert!(parse(&v).is_err());
        let mut v = value;
        v["tasks"][0]["extra"] = json!("private-marker");
        assert!(parse(&v).is_err());
    }
    #[test]
    fn duplicate_keys_ids_and_blockers_do_not_silently_collapse() {
        let raw = serde_json::to_string(&example()).unwrap();
        for (old, new) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_versi\\u006fn\":1",
            ),
            (
                "\"risk\":\"medium\"",
                "\"risk\":\"low\",\"risk\":\"medium\"",
            ),
            ("\"impact\":null", "\"impact\":\"high\",\"impact\":null"),
        ] {
            let changed = raw.replacen(old, new, 1);
            assert_ne!(changed, raw);
            assert!(parse_triage_manifest(changed.as_bytes()).is_err());
        }
        let mut v = example();
        let repeated = v["tasks"][0].clone();
        v["tasks"].as_array_mut().unwrap().push(repeated);
        assert!(parse(&v).is_err());
        let mut v = example();
        v["tasks"][0]["blocking_dependencies"] = json!(["absent", "absent"]);
        assert!(parse(&v).is_err());
    }
    #[test]
    fn bounded_wire_and_direct_call_validation() {
        let raw = serde_json::to_vec(&example()).unwrap();
        let mut padded = raw.clone();
        padded.resize(MAX_TRIAGE_BYTES, b' ');
        assert!(parse_triage_manifest(&padded).is_ok());
        padded.push(b' ');
        assert!(parse_triage_manifest(&padded).is_err());
        let mut m = manifest((0..MAX_TASKS).map(|i| task(&format!("task-{i}"))).collect());
        assert_eq!(evaluate_triage(&m).unwrap().task_count, MAX_TASKS);
        m.tasks.push(task("too-many"));
        assert!(evaluate_triage(&m).is_err());
        m.tasks = (0..100)
            .map(|i| {
                let mut t = task(&format!("task-{i}"));
                t.blocking_dependencies = (0..100).map(|j| format!("block-{j}")).collect();
                t
            })
            .collect();
        assert!(evaluate_triage(&m).is_ok());
        let mut t = task("extra");
        t.blocking_dependencies.push("block-0".into());
        m.tasks.push(t);
        assert!(evaluate_triage(&m).is_err());
        m.tasks.pop();
        m.tasks[0].blocking_dependencies.push("extra-block".into());
        assert!(evaluate_triage(&m).is_err());
        let mut v = example();
        v["tasks"] = json!([]);
        assert!(parse(&v).is_err());
    }
    #[test]
    fn identifiers_and_version_strict() {
        for id in ["", "../x", "a..b", "a.", "UPPER", "é", "a/b", "a\n"] {
            let mut v = example();
            v["tasks"][0]["id"] = json!(id);
            assert!(parse(&v).is_err());
        }
        for version in [json!(0), json!(2), json!(1.0), json!("1"), json!(true)] {
            let mut v = example();
            v["schema_version"] = version;
            assert!(parse(&v).is_err());
        }
    }
    #[test]
    fn private_markers_dates_paths_and_scores_are_not_emitted() {
        let mut t = task("private-task");
        t.deadline = Some("2027-01-01".into());
        t.blocking_dependencies = vec!["private-absent".into()];
        let result = evaluate(vec![t]);
        let raw = serde_json::to_string(&result).unwrap();
        for hidden in [
            "private-task",
            "private-absent",
            "2027-01-01",
            "2026-12-31",
            "score",
            "winner",
        ] {
            assert!(!raw.contains(hidden));
        }
        for invalid in [
            b"{\"private-marker".as_slice(),
            b"{}{}".as_slice(),
            b"\xff\xfe".as_slice(),
        ] {
            assert!(!parse_triage_manifest(invalid)
                .unwrap_err()
                .to_string()
                .contains("private-marker"));
        }
    }
}
