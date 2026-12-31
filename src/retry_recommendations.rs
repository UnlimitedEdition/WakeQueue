//! Compose the existing policy, declared freshness and dependency readiness
//! for an affected-history advisory. No policy override, queue mutation,
//! durable wake identity, scheduling or execution.
use crate::checks::{ImportGate, ImportVerification};
use crate::decision::{decide, Status};
use crate::dependency_graph::{
    analyze_dependency_graph, parse_dependency_manifest, NodeStatus, MAX_DEPENDENCY_BYTES,
    MAX_NODES,
};
use crate::evidence_freshness::{
    evaluate_freshness, parse_freshness_manifest, DependencyScope, FreshnessRecord,
    FreshnessStatus, ReferenceStatus, MAX_EVIDENCE_RECORDS, MAX_FRESHNESS_BYTES,
};
use crate::model::{parse_date, validate_model, Queue, QueueEntry, MAX_ATTEMPTS};
use anyhow::{ensure, Result};
use jiff::{civil::Date, tz::TimeZone};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

pub const RETRY_SCHEMA_VERSION: u32 = 1;
pub const MAX_RETRY_BINDING_BYTES: usize = 1024 * 1024;
pub const MAX_RETRY_QUEUE_BYTES: usize = 2 * 1024 * 1024;
pub const MAX_RETRY_TASKS: usize = 1_000;
pub const MAX_RETRY_ATTEMPTS: usize = 10_000;
pub const MAX_LINKS_PER_BINDING: usize = 100;
pub const MAX_RETRY_LINKS: usize = 10_000;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RetryBindings {
    pub schema_version: u32,
    pub evaluation_date: String,
    pub candidate_model: String,
    /// Bind exact supplied bytes to the ordinal references, not authenticity.
    pub queue_sha256: String,
    pub freshness_sha256: String,
    pub dependency_sha256: String,
    pub bindings: Vec<RetryBinding>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RetryBinding {
    pub task_ordinal: usize,
    pub attempt_ordinal: usize,
    pub node_ordinal: usize,
    pub evidence_ordinals: Vec<usize>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ChangeAssessment {
    DeclaredChange,
    NoDeclaredChange,
    Indeterminate,
    ExcludedDemo,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RetryRecommendation {
    NoNewAdvice,
    ReviewBinding,
    HumanReassessment,
    /// Existing policy is Retry; this is not a new authorization or override.
    ReviewBoundedRetry,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RetryReason {
    DemoExcluded,
    NoRelevantCandidateAttempt,
    BindingMissing,
    BindingNotLatestCandidate,
    LinkedDigestMismatch,
    EvidenceCoverageUncertain,
    NoDeclaredMismatch,
    BasePolicyNotRetry,
    DependencyNotReady,
    ReviewDateNotReached,
    PriorUsageUnknown,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct LinkedEvidence {
    pub evidence_ordinal: usize,
    pub declared_scope: DependencyScope,
    pub status: FreshnessStatus,
    pub mismatch_count: usize,
    pub unknown_reference_count: usize,
    pub coverage_uncertain: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RetryTaskReport {
    /// One-based positions in exact input bytes, not durable identities.
    pub task_ordinal: usize,
    pub latest_candidate_attempt_ordinal: Option<usize>,
    pub bound_attempt_ordinal: Option<usize>,
    pub bound_node_ordinal: Option<usize>,
    /// Always the existing base decision; no raw rationale is emitted.
    pub base_status: Status,
    pub dependency_status: Option<NodeStatus>,
    pub change: ChangeAssessment,
    pub recommendation: RetryRecommendation,
    /// Populated only for the latest relevant candidate attempt binding.
    pub linked_evidence: Vec<LinkedEvidence>,
    pub reasons: Vec<RetryReason>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct RetryCounts {
    pub declared_change: usize,
    pub no_declared_change: usize,
    pub indeterminate: usize,
    pub excluded_demo: usize,
    pub no_new_advice: usize,
    pub review_binding: usize,
    pub human_reassessment: usize,
    pub review_bounded_retry: usize,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RetrySummary {
    pub schema_version: u32,
    pub task_count: usize,
    pub binding_count: usize,
    pub counts: RetryCounts,
    pub tasks: Vec<RetryTaskReport>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

fn object_fields<'a>(
    value: &'a Value,
    required: &[&str],
    optional: &[&str],
) -> Option<&'a Map<String, Value>> {
    let object = value.as_object()?;
    if required.iter().all(|key| object.contains_key(*key))
        && object
            .keys()
            .all(|key| required.contains(&key.as_str()) || optional.contains(&key.as_str()))
    {
        Some(object)
    } else {
        None
    }
}

fn strings(object: &Map<String, Value>, fields: &[&str]) -> bool {
    fields
        .iter()
        .all(|key| object.get(*key).is_some_and(Value::is_string))
}

fn unsigned(object: &Map<String, Value>, fields: &[&str]) -> bool {
    fields
        .iter()
        .all(|key| object.get(*key).and_then(Value::as_u64).is_some())
}

fn string_array(value: &Value) -> bool {
    value
        .as_array()
        .is_some_and(|items| items.iter().all(Value::is_string))
}

fn optional_string(object: &Map<String, Value>, key: &str) -> bool {
    object.get(key).is_none_or(|v| v.is_null() || v.is_string())
}

fn optional_unsigned(object: &Map<String, Value>, key: &str) -> bool {
    object
        .get(key)
        .is_none_or(|v| v.is_null() || v.as_u64().is_some())
}

fn bindings_shape(value: &Value) -> bool {
    let Some(root) = object_fields(
        value,
        &[
            "schema_version",
            "evaluation_date",
            "candidate_model",
            "queue_sha256",
            "freshness_sha256",
            "dependency_sha256",
            "bindings",
        ],
        &[],
    ) else {
        return false;
    };
    unsigned(root, &["schema_version"])
        && strings(
            root,
            &[
                "evaluation_date",
                "candidate_model",
                "queue_sha256",
                "freshness_sha256",
                "dependency_sha256",
            ],
        )
        && root["bindings"].as_array().is_some_and(|items| {
            items.iter().all(|item| {
                object_fields(
                    item,
                    &[
                        "task_ordinal",
                        "attempt_ordinal",
                        "node_ordinal",
                        "evidence_ordinals",
                    ],
                    &[],
                )
                .is_some_and(|binding| {
                    unsigned(
                        binding,
                        &["task_ordinal", "attempt_ordinal", "node_ordinal"],
                    ) && binding["evidence_ordinals"]
                        .as_array()
                        .is_some_and(|ordinals| {
                            ordinals.iter().all(|ordinal| ordinal.as_u64().is_some())
                        })
                })
            })
        })
}

/// Reject alternate positional arrays and tagged enum encodings; typed
/// deserialization uses original bytes to retain duplicate-key rejection.
pub fn parse_retry_bindings(bytes: &[u8]) -> Result<RetryBindings> {
    ensure!(
        bytes.len() <= MAX_RETRY_BINDING_BYTES,
        "retry binding manifest exceeds size limit"
    );
    const INVALID: &str = "invalid retry binding manifest JSON";
    {
        let shape: Value = serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
        ensure!(bindings_shape(&shape), INVALID);
    }
    let bindings: RetryBindings =
        serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
    bindings.validate()?;
    Ok(bindings)
}

fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}

impl RetryBindings {
    fn validate(&self) -> Result<Date> {
        ensure!(
            self.schema_version == RETRY_SCHEMA_VERSION,
            "unsupported retry binding manifest version"
        );
        let date = parse_date(&self.evaluation_date)
            .map_err(|_| anyhow::anyhow!("invalid retry evaluation date"))?;
        validate_model(&self.candidate_model)
            .map_err(|_| anyhow::anyhow!("invalid retry candidate model"))?;
        ensure!(
            [
                &self.queue_sha256,
                &self.freshness_sha256,
                &self.dependency_sha256,
            ]
            .iter()
            .all(|digest| valid_digest(digest)),
            "invalid retry snapshot digest"
        );
        ensure!(
            self.bindings.len() <= MAX_RETRY_TASKS,
            "too many retry bindings"
        );
        let mut tasks = HashSet::new();
        let mut nodes = HashSet::new();
        let mut evidence = HashSet::new();
        let mut total_links = 0;
        for binding in &self.bindings {
            ensure!(
                (1..=MAX_RETRY_TASKS).contains(&binding.task_ordinal)
                    && (1..=MAX_ATTEMPTS).contains(&binding.attempt_ordinal)
                    && (1..=MAX_NODES).contains(&binding.node_ordinal),
                "invalid retry binding ordinal"
            );
            ensure!(
                tasks.insert(binding.task_ordinal),
                "duplicate retry task binding"
            );
            ensure!(
                nodes.insert(binding.node_ordinal),
                "duplicate retry node binding"
            );
            ensure!(
                (1..=MAX_LINKS_PER_BINDING).contains(&binding.evidence_ordinals.len()),
                "invalid retry evidence link count"
            );
            total_links += binding.evidence_ordinals.len();
            ensure!(
                total_links <= MAX_RETRY_LINKS,
                "retry evidence link limit exceeded"
            );
            for &ordinal in &binding.evidence_ordinals {
                ensure!(
                    (1..=MAX_EVIDENCE_RECORDS).contains(&ordinal),
                    "invalid retry evidence ordinal"
                );
                ensure!(evidence.insert(ordinal), "duplicate retry evidence binding");
            }
        }
        Ok(date)
    }
}

// Ordinary v1 queue snapshot: check object/leaf encoding before using the
// actual model structs and validators. Preserve existing optional defaults.
fn queue_shape(value: &Value) -> bool {
    object_fields(value, &["schema_version", "tasks"], &[]).is_some_and(|root| {
        unsigned(root, &["schema_version"])
            && root["tasks"].as_array().is_some_and(|entries| {
                entries.iter().all(|item| {
                    object_fields(item, &["task", "attempts"], &[]).is_some_and(|entry| {
                        task_shape(&entry["task"])
                            && entry["attempts"]
                                .as_array()
                                .is_some_and(|attempts| attempts.iter().all(attempt_shape))
                    })
                })
            })
    })
}

fn task_shape(value: &Value) -> bool {
    let Some(task) = object_fields(
        value,
        &[
            "id",
            "title",
            "description",
            "base_revision",
            "requirements",
            "acceptance_criteria",
            "risk",
            "review_on",
            "budget",
            "demo",
        ],
        &["deadline"],
    ) else {
        return false;
    };
    strings(
        task,
        &[
            "id",
            "title",
            "description",
            "base_revision",
            "risk",
            "review_on",
        ],
    ) && string_array(&task["requirements"])
        && string_array(&task["acceptance_criteria"])
        && task["demo"].is_boolean()
        && optional_string(task, "deadline")
        && object_fields(
            &task["budget"],
            &["max_runtime_seconds", "max_cost_micros", "max_tokens"],
            &[],
        )
        .is_some_and(|budget| {
            unsigned(
                budget,
                &["max_runtime_seconds", "max_cost_micros", "max_tokens"],
            )
        })
}

fn attempt_shape(value: &Value) -> bool {
    let Some(attempt) = object_fields(
        value,
        &[
            "model",
            "recorded_at",
            "outcome",
            "evidence_kind",
            "duration_ms",
            "summary",
            "evidence",
        ],
        &["cost_micros", "tokens", "candidate_revision"],
    ) else {
        return false;
    };
    strings(
        attempt,
        &[
            "model",
            "recorded_at",
            "outcome",
            "evidence_kind",
            "summary",
        ],
    ) && unsigned(attempt, &["duration_ms"])
        && ["cost_micros", "tokens"]
            .iter()
            .all(|key| optional_unsigned(attempt, key))
        && optional_string(attempt, "candidate_revision")
        && attempt["evidence"].as_array().is_some_and(|items| {
            items.iter().all(|item| {
                object_fields(item, &["name"], &["sha256", "location"]).is_some_and(|reference| {
                    strings(reference, &["name"])
                        && optional_string(reference, "sha256")
                        && optional_string(reference, "location")
                })
            })
        })
}

fn parse_queue_snapshot(bytes: &[u8]) -> Result<Queue> {
    ensure!(
        bytes.len() <= MAX_RETRY_QUEUE_BYTES,
        "retry queue snapshot exceeds size limit"
    );
    const INVALID: &str = "invalid retry queue snapshot";
    {
        let shape: Value = serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
        ensure!(queue_shape(&shape), INVALID);
    }
    let queue: Queue = serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
    queue.validate().map_err(|_| anyhow::anyhow!(INVALID))?;
    ensure!(
        queue.tasks.len() <= MAX_RETRY_TASKS,
        "retry queue task limit exceeded"
    );
    let attempts: usize = queue.tasks.iter().map(|entry| entry.attempts.len()).sum();
    ensure!(
        attempts <= MAX_RETRY_ATTEMPTS,
        "retry queue attempt limit exceeded"
    );
    Ok(queue)
}

fn matches_digest(bytes: &[u8], declared: &str) -> bool {
    format!("{:x}", Sha256::digest(bytes)) == declared
}

/// Same candidate selection/tie rules as the existing decision module:
/// UTC calendar date, exact model, latest timestamp, last input occurrence
/// on equal timestamps. Positions are local to this exact snapshot.
fn latest_candidate_ordinal(entry: &QueueEntry, model: &str, date: Date) -> Option<usize> {
    entry
        .attempts
        .iter()
        .enumerate()
        .filter(|(_, attempt)| {
            attempt.model == model && attempt.recorded_at.to_zoned(TimeZone::UTC).date() <= date
        })
        .max_by_key(|(index, attempt)| (attempt.recorded_at, *index))
        .map(|(index, _)| index + 1)
}

fn linked_evidence(record: &FreshnessRecord) -> LinkedEvidence {
    let mismatch_count = record
        .dependencies
        .iter()
        .filter(|reference| reference.status == ReferenceStatus::Mismatch)
        .count();
    let unknown_reference_count = record
        .dependencies
        .iter()
        .filter(|reference| reference.status == ReferenceStatus::Indeterminate)
        .count();
    LinkedEvidence {
        evidence_ordinal: record.ordinal,
        declared_scope: record.declared_scope,
        status: record.status,
        mismatch_count,
        unknown_reference_count,
        coverage_uncertain: record.declared_scope != DependencyScope::Declared
            || record.dependencies.is_empty()
            || unknown_reference_count != 0,
    }
}

fn advise_task(
    ordinal: usize,
    entry: &QueueEntry,
    model: &str,
    date: Date,
    binding: Option<&RetryBinding>,
    graph_status: Option<NodeStatus>,
    freshness: &[FreshnessRecord],
) -> RetryTaskReport {
    let latest = latest_candidate_ordinal(entry, model, date);
    let base_status = decide(entry, model, date).status;
    let mut report = RetryTaskReport {
        task_ordinal: ordinal,
        latest_candidate_attempt_ordinal: latest,
        bound_attempt_ordinal: binding.map(|b| b.attempt_ordinal),
        bound_node_ordinal: binding.map(|b| b.node_ordinal),
        base_status,
        dependency_status: graph_status,
        change: ChangeAssessment::Indeterminate,
        recommendation: RetryRecommendation::NoNewAdvice,
        linked_evidence: Vec::new(),
        reasons: Vec::new(),
    };
    if entry.task.demo {
        report.change = ChangeAssessment::ExcludedDemo;
        report.reasons.push(RetryReason::DemoExcluded);
        return report;
    }
    if latest.is_none() {
        report.reasons.push(RetryReason::NoRelevantCandidateAttempt);
        if binding.is_some() {
            report.recommendation = RetryRecommendation::ReviewBinding;
            report.reasons.push(RetryReason::BindingNotLatestCandidate);
        }
        return report;
    }
    let Some(binding) = binding else {
        report.reasons.push(RetryReason::BindingMissing);
        report.recommendation = RetryRecommendation::ReviewBinding;
        return report;
    };
    if latest != Some(binding.attempt_ordinal) {
        report.reasons.push(RetryReason::BindingNotLatestCandidate);
        report.recommendation = RetryRecommendation::ReviewBinding;
        return report;
    }
    // Binding validation establishes every ordinal range first. Sort links
    // so a different link array order cannot change the report.
    report.linked_evidence = binding
        .evidence_ordinals
        .iter()
        .map(|&position| linked_evidence(&freshness[position - 1]))
        .collect();
    report
        .linked_evidence
        .sort_unstable_by_key(|record| record.evidence_ordinal);
    let changed = report
        .linked_evidence
        .iter()
        .any(|record| record.mismatch_count > 0);
    let uncertain = report
        .linked_evidence
        .iter()
        .any(|record| record.coverage_uncertain);
    if uncertain {
        report.reasons.push(RetryReason::EvidenceCoverageUncertain);
    }
    if !changed {
        if uncertain {
            report.recommendation = RetryRecommendation::ReviewBinding;
        } else {
            report.change = ChangeAssessment::NoDeclaredChange;
            report.reasons.push(RetryReason::NoDeclaredMismatch);
        }
        return report;
    }

    report.change = ChangeAssessment::DeclaredChange;
    report.reasons.push(RetryReason::LinkedDigestMismatch);
    if base_status != Status::Retry {
        report.reasons.push(RetryReason::BasePolicyNotRetry);
    }
    if graph_status != Some(NodeStatus::Ready) {
        report.reasons.push(RetryReason::DependencyNotReady);
    }
    if date < entry.task.review_on {
        report.reasons.push(RetryReason::ReviewDateNotReached);
    }
    let prior = &entry.attempts[binding.attempt_ordinal - 1];
    let known_usage = prior.cost_micros.is_some() && prior.tokens.is_some();
    if !known_usage {
        report.reasons.push(RetryReason::PriorUsageUnknown);
    }
    report.recommendation = if !uncertain
        && base_status == Status::Retry
        && graph_status == Some(NodeStatus::Ready)
        && date >= entry.task.review_on
        && known_usage
    {
        RetryRecommendation::ReviewBoundedRetry
    } else {
        RetryRecommendation::HumanReassessment
    };
    report
}

/// Re-evaluate exact bounded snapshots; reject a digest or association mismatch
/// before reporting advice. Graph node ID must equal the queue task ID; alias
/// inference is intentionally unsupported. No claim of verified provenance.
pub fn evaluate_retry_recommendations(
    queue_bytes: &[u8],
    freshness_bytes: &[u8],
    dependency_bytes: &[u8],
    bindings: &RetryBindings,
) -> Result<RetrySummary> {
    let date = bindings.validate()?;
    ensure!(
        queue_bytes.len() <= MAX_RETRY_QUEUE_BYTES
            && freshness_bytes.len() <= MAX_FRESHNESS_BYTES
            && dependency_bytes.len() <= MAX_DEPENDENCY_BYTES,
        "retry snapshot exceeds size limit"
    );
    ensure!(
        matches_digest(queue_bytes, &bindings.queue_sha256)
            && matches_digest(freshness_bytes, &bindings.freshness_sha256)
            && matches_digest(dependency_bytes, &bindings.dependency_sha256),
        "retry snapshot digest mismatch"
    );
    let queue = parse_queue_snapshot(queue_bytes)?;
    let freshness = parse_freshness_manifest(freshness_bytes)
        .and_then(|manifest| evaluate_freshness(&manifest))
        .map_err(|_| anyhow::anyhow!("invalid retry freshness snapshot"))?;
    let graph_manifest = parse_dependency_manifest(dependency_bytes)
        .map_err(|_| anyhow::anyhow!("invalid retry dependency snapshot"))?;
    let graph = analyze_dependency_graph(&graph_manifest)
        .map_err(|_| anyhow::anyhow!("invalid retry dependency snapshot"))?;

    let mut by_task = HashMap::with_capacity(bindings.bindings.len());
    for binding in &bindings.bindings {
        let task = queue
            .tasks
            .get(binding.task_ordinal - 1)
            .ok_or_else(|| anyhow::anyhow!("retry task ordinal out of range"))?;
        ensure!(
            binding.attempt_ordinal <= task.attempts.len(),
            "retry attempt ordinal out of range"
        );
        let node = graph_manifest
            .nodes
            .get(binding.node_ordinal - 1)
            .ok_or_else(|| anyhow::anyhow!("retry node ordinal out of range"))?;
        ensure!(
            node.id == task.task.id,
            "retry graph task identity mismatch"
        );
        ensure!(
            binding
                .evidence_ordinals
                .iter()
                .all(|&ordinal| ordinal <= freshness.evidence.len()),
            "retry evidence ordinal out of range"
        );
        by_task.insert(binding.task_ordinal, binding);
    }

    let mut counts = RetryCounts::default();
    let tasks = queue
        .tasks
        .iter()
        .enumerate()
        .map(|(index, entry)| {
            let ordinal = index + 1;
            let binding = by_task.get(&ordinal).copied();
            let graph_status = binding.map(|binding| graph.nodes[binding.node_ordinal - 1].status);
            let task = advise_task(
                ordinal,
                entry,
                &bindings.candidate_model,
                date,
                binding,
                graph_status,
                &freshness.evidence,
            );
            match task.change {
                ChangeAssessment::DeclaredChange => counts.declared_change += 1,
                ChangeAssessment::NoDeclaredChange => counts.no_declared_change += 1,
                ChangeAssessment::Indeterminate => counts.indeterminate += 1,
                ChangeAssessment::ExcludedDemo => counts.excluded_demo += 1,
            }
            match task.recommendation {
                RetryRecommendation::NoNewAdvice => counts.no_new_advice += 1,
                RetryRecommendation::ReviewBinding => counts.review_binding += 1,
                RetryRecommendation::HumanReassessment => counts.human_reassessment += 1,
                RetryRecommendation::ReviewBoundedRetry => counts.review_bounded_retry += 1,
            }
            task
        })
        .collect();
    Ok(RetrySummary {
        schema_version: RETRY_SCHEMA_VERSION,
        task_count: queue.tasks.len(),
        binding_count: bindings.bindings.len(),
        counts,
        tasks,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    const MODEL: &str = "private-candidate";
    const DATE: &str = "2027-02-01";

    fn task(id: &str) -> Value {
        json!({
            "task": {
                "id": id, "title":"Private title", "description":"Private description",
                "base_revision":"1".repeat(40), "requirements":["Private requirement"],
                "acceptance_criteria":["Private criterion"], "risk":"low",
                "review_on":"2027-01-30","deadline":null,
                "budget":{"max_runtime_seconds":1,"max_cost_micros":10,"max_tokens":10},
                "demo":false
            },
            "attempts":[attempt(MODEL, "2027-01-29T00:00:00Z", "inconclusive")]
        })
    }

    fn attempt(model: &str, date: &str, outcome: &str) -> Value {
        json!({
            "model":model,"recorded_at":date,"outcome":outcome,"evidence_kind":"reported",
            "duration_ms":999,"cost_micros":10,"tokens":10,
            "summary":"Private summary","evidence":[{"name":"Private evidence","location":"private-file"}],
            "candidate_revision":null
        })
    }

    fn artifact(id: &str, digest: Option<&str>) -> Value {
        json!({"id":id,"digest":digest})
    }

    fn evidence(id: &str, scope: &str, deps: Vec<Value>) -> Value {
        json!({"id":id,"scope":scope,"dependencies":deps})
    }

    fn reference(id: &str, digest: Option<&str>) -> Value {
        json!({"artifact_id":id,"digest":digest})
    }

    fn node(id: &str, state: &str, deps: &[&str]) -> Value {
        json!({"id":id,"state":state,"depends_on":deps})
    }

    struct Fixture {
        queue: Value,
        freshness: Value,
        graph: Value,
        links: Vec<RetryBinding>,
    }

    impl Fixture {
        fn new() -> Self {
            Self {
                queue: json!({"schema_version":1,"tasks":[task("private-task")]}),
                freshness: json!({"schema_version":1,
                    "artifacts":[artifact("contract",Some(&"a".repeat(64)))],
                    "evidence":[evidence("private-frozen","declared",vec![reference("contract",Some(&"b".repeat(64)))])]
                }),
                graph: json!({"schema_version":1,"nodes":[node("private-task","pending",&[])]}),
                links: vec![RetryBinding {
                    task_ordinal: 1,
                    attempt_ordinal: 1,
                    node_ordinal: 1,
                    evidence_ordinals: vec![1],
                }],
            }
        }

        fn documents(&self) -> (Vec<u8>, Vec<u8>, Vec<u8>, RetryBindings) {
            let queue = serde_json::to_vec(&self.queue).unwrap();
            let freshness = serde_json::to_vec(&self.freshness).unwrap();
            let graph = serde_json::to_vec(&self.graph).unwrap();
            let bindings = RetryBindings {
                schema_version: 1,
                evaluation_date: DATE.into(),
                candidate_model: MODEL.into(),
                queue_sha256: digest(&queue),
                freshness_sha256: digest(&freshness),
                dependency_sha256: digest(&graph),
                bindings: self.links.clone(),
            };
            (queue, freshness, graph, bindings)
        }

        fn evaluate(&self) -> Result<RetrySummary> {
            let (q, f, g, b) = self.documents();
            let parsed = parse_retry_bindings(&serde_json::to_vec(&b).unwrap())?;
            evaluate_retry_recommendations(&q, &f, &g, &parsed)
        }

        fn report(&self) -> RetryTaskReport {
            self.evaluate().unwrap().tasks.remove(0)
        }
    }

    fn digest(bytes: &[u8]) -> String {
        format!("{:x}", Sha256::digest(bytes))
    }

    #[test]
    fn linked_latest_change_only_proposes_review_under_existing_retry() {
        let f = Fixture::new();
        let summary = f.evaluate().unwrap();
        let row = &summary.tasks[0];
        assert_eq!(row.base_status, Status::Retry);
        assert_eq!(row.change, ChangeAssessment::DeclaredChange);
        assert_eq!(row.recommendation, RetryRecommendation::ReviewBoundedRetry);
        assert_eq!(row.linked_evidence[0].mismatch_count, 1);
        assert_eq!(summary.counts.review_bounded_retry, 1);
        assert_eq!(summary.gate, ImportGate::Indeterminate);
        assert_eq!(summary.verification, ImportVerification::UnverifiedImport);
    }

    #[test]
    fn same_model_failed_stays_waiting_and_only_human_reassessment() {
        let mut f = Fixture::new();
        f.queue["tasks"][0]["attempts"][0]["outcome"] = json!("failed");
        let row = f.report();
        assert_eq!(row.base_status, Status::Waiting);
        assert_eq!(row.change, ChangeAssessment::DeclaredChange);
        assert_eq!(row.recommendation, RetryRecommendation::HumanReassessment);
        assert!(row.reasons.contains(&RetryReason::BasePolicyNotRetry));
    }

    #[test]
    fn base_policy_current_pass_by_different_model_takes_precedence() {
        let mut f = Fixture::new();
        let attempts = f.queue["tasks"][0]["attempts"].as_array_mut().unwrap();
        attempts.push(attempt("other", "2027-01-01T00:00:00Z", "passed"));
        let row = f.report();
        assert_eq!(row.base_status, Status::Review);
        assert_eq!(row.recommendation, RetryRecommendation::HumanReassessment);
        f.queue["tasks"][0]["attempts"]
            .as_array_mut()
            .unwrap()
            .push(attempt("other", "2027-01-02T00:00:00Z", "failed"));
        assert_eq!(f.report().base_status, Status::Retry);
        assert_eq!(
            f.report().recommendation,
            RetryRecommendation::ReviewBoundedRetry
        );
    }

    #[test]
    fn risk_deadline_budget_and_review_date_not_overridden() {
        let cases = [
            ("risk", "critical", Status::Blocked),
            ("risk", "high", Status::Blocked),
            ("deadline", DATE, Status::Due),
            ("review_on", "2027-02-02", Status::Waiting),
        ];
        for (field, value, expected) in cases {
            let mut f = Fixture::new();
            f.queue["tasks"][0]["task"][field] = json!(value);
            let row = f.report();
            assert_eq!(row.base_status, expected);
            assert_eq!(row.recommendation, RetryRecommendation::HumanReassessment);
        }
        let mut f = Fixture::new();
        for (field, value) in [("cost_micros", 11), ("tokens", 11), ("duration_ms", 1001)] {
            let mut over = Fixture::new();
            over.queue["tasks"][0]["attempts"][0][field] = json!(value);
            assert_eq!(over.report().base_status, Status::Blocked);
            assert_eq!(
                over.report().recommendation,
                RetryRecommendation::HumanReassessment
            );
        }
        f.queue["tasks"][0]["task"]["review_on"] = json!("2027-02-02");
        assert!(f
            .report()
            .reasons
            .contains(&RetryReason::ReviewDateNotReached));
    }

    #[test]
    fn unknown_prior_usage_keeps_human_reassessment_even_if_base_retry() {
        for field in ["cost_micros", "tokens"] {
            let mut f = Fixture::new();
            f.queue["tasks"][0]["attempts"][0][field] = Value::Null;
            let row = f.report();
            assert_eq!(row.base_status, Status::Retry);
            assert_eq!(row.recommendation, RetryRecommendation::HumanReassessment);
            assert!(row.reasons.contains(&RetryReason::PriorUsageUnknown));
        }
    }

    #[test]
    fn latest_exact_model_utc_day_and_equal_timestamp_last_ordinal() {
        let mut f = Fixture::new();
        f.queue["tasks"][0]["attempts"] = json!([
            attempt(MODEL, "2027-02-01T23:59:59Z", "failed"),
            attempt(MODEL, "2027-02-02T00:30:00+01:00", "inconclusive"),
            attempt(MODEL, "2027-02-01T23:59:59Z", "error"),
            attempt(MODEL, "2027-02-01T23:45:00-01:00", "passed"),
            attempt("PRIVATE-CANDIDATE", "2027-02-01T23:59:59Z", "failed")
        ]);
        f.links[0].attempt_ordinal = 1;
        let row = f.report();
        assert_eq!(row.latest_candidate_attempt_ordinal, Some(3));
        assert_eq!(row.base_status, Status::Retry);
        assert_eq!(row.recommendation, RetryRecommendation::ReviewBinding);
        assert!(row.linked_evidence.is_empty());
        f.links[0].attempt_ordinal = 3;
        assert_eq!(
            f.report().recommendation,
            RetryRecommendation::ReviewBoundedRetry
        );
    }

    #[test]
    fn graph_readiness_is_required_and_actual_graph_status_preserved() {
        for (nodes, status) in [
            (
                vec![node("private-task", "blocked", &[])],
                NodeStatus::Blocked,
            ),
            (
                vec![node("private-task", "completed", &[])],
                NodeStatus::Completed,
            ),
            (
                vec![node("private-task", "pending", &["missing"])],
                NodeStatus::MissingDependency,
            ),
            (
                vec![node("private-task", "pending", &["private-task"])],
                NodeStatus::Cyclic,
            ),
            (
                vec![
                    node("private-task", "pending", &["setup"]),
                    node("setup", "pending", &[]),
                ],
                NodeStatus::Waiting,
            ),
            (
                vec![
                    node("private-task", "pending", &["setup"]),
                    node("setup", "blocked", &[]),
                ],
                NodeStatus::BlockedByDependency,
            ),
            (
                vec![
                    node("private-task", "pending", &["setup"]),
                    node("setup", "completed", &[]),
                ],
                NodeStatus::Ready,
            ),
        ] {
            let mut f = Fixture::new();
            f.graph["nodes"] = json!(nodes);
            let row = f.report();
            assert_eq!(row.dependency_status, Some(status));
            assert_eq!(
                row.recommendation,
                if status == NodeStatus::Ready {
                    RetryRecommendation::ReviewBoundedRetry
                } else {
                    RetryRecommendation::HumanReassessment
                }
            );
        }
    }

    #[test]
    fn missing_digest_not_a_change_and_known_mismatch_with_unknown_is_reassessment() {
        let mut f = Fixture::new();
        f.freshness["artifacts"][0]["digest"] = Value::Null;
        let row = f.report();
        assert_eq!(row.change, ChangeAssessment::Indeterminate);
        assert_eq!(row.recommendation, RetryRecommendation::ReviewBinding);
        assert_eq!(row.linked_evidence[0].mismatch_count, 0);
        let mut f = Fixture::new();
        f.freshness["evidence"][0]["dependencies"]
            .as_array_mut()
            .unwrap()
            .push(reference("unknown-other", Some(&"c".repeat(64))));
        let row = f.report();
        assert_eq!(row.change, ChangeAssessment::DeclaredChange);
        assert_eq!(row.recommendation, RetryRecommendation::HumanReassessment);
        assert_eq!(row.linked_evidence[0].unknown_reference_count, 1);
        let mut f = Fixture::new();
        f.freshness["evidence"][0]["scope"] = json!("unknown");
        assert_eq!(
            f.report().recommendation,
            RetryRecommendation::HumanReassessment
        );
    }

    #[test]
    fn linked_unknown_record_prevents_retry_even_if_another_record_is_stale() {
        let mut f = Fixture::new();
        f.freshness["evidence"]
            .as_array_mut()
            .unwrap()
            .push(evidence("unknown-frozen", "declared", vec![]));
        f.links[0].evidence_ordinals.push(2);
        let row = f.report();
        assert_eq!(row.change, ChangeAssessment::DeclaredChange);
        assert_eq!(row.recommendation, RetryRecommendation::HumanReassessment);
        assert_eq!(row.linked_evidence.len(), 2);
        assert!(row.linked_evidence[1].coverage_uncertain);
    }

    #[test]
    fn unrelated_change_does_not_affect_linked_matching_evidence() {
        let mut f = Fixture::new();
        f.freshness["evidence"][0]["dependencies"][0]["digest"] = json!("a".repeat(64));
        f.freshness["artifacts"]
            .as_array_mut()
            .unwrap()
            .push(artifact("unrelated", Some(&"c".repeat(64))));
        f.freshness["evidence"]
            .as_array_mut()
            .unwrap()
            .push(evidence(
                "unrelated-frozen",
                "declared",
                vec![reference("unrelated", Some(&"d".repeat(64)))],
            ));
        let row = f.report();
        assert_eq!(row.change, ChangeAssessment::NoDeclaredChange);
        assert_eq!(row.recommendation, RetryRecommendation::NoNewAdvice);
        assert_eq!(row.base_status, Status::Retry);
    }

    #[test]
    fn all_tasks_visible_including_unbound_demo_and_no_candidate() {
        let mut f = Fixture::new();
        let mut urgent = task("urgent");
        urgent["task"]["risk"] = json!("high");
        let mut demo = task("demo");
        demo["task"]["demo"] = json!(true);
        let mut fresh = task("first-attempt");
        fresh["attempts"] = json!([]);
        f.queue["tasks"]
            .as_array_mut()
            .unwrap()
            .extend([urgent, demo, fresh]);
        let r = f.evaluate().unwrap();
        assert_eq!(r.task_count, 4);
        assert_eq!(r.tasks[1].base_status, Status::Blocked);
        assert_eq!(
            r.tasks[1].recommendation,
            RetryRecommendation::ReviewBinding
        );
        assert_eq!(r.tasks[2].change, ChangeAssessment::ExcludedDemo);
        assert_eq!(r.tasks[3].base_status, Status::Ready);
        assert_eq!(r.tasks[3].recommendation, RetryRecommendation::NoNewAdvice);
        assert_eq!(
            r.counts,
            RetryCounts {
                declared_change: 1,
                no_declared_change: 0,
                indeterminate: 2,
                excluded_demo: 1,
                no_new_advice: 2,
                review_binding: 1,
                human_reassessment: 0,
                review_bounded_retry: 1
            }
        );
    }

    #[test]
    fn candidate_binding_never_moves_to_future_or_other_model_attempt() {
        let mut f = Fixture::new();
        f.queue["tasks"][0]["attempts"][0]["model"] = json!("other");
        let row = f.report();
        assert_eq!(row.base_status, Status::Retry);
        assert_eq!(row.latest_candidate_attempt_ordinal, None);
        assert_eq!(row.recommendation, RetryRecommendation::ReviewBinding);
        f.queue["tasks"][0]["attempts"][0]["model"] = json!(MODEL);
        f.queue["tasks"][0]["attempts"][0]["recorded_at"] = json!("2027-02-02T00:00:00Z");
        assert_eq!(f.report().latest_candidate_attempt_ordinal, None);
        assert_eq!(
            f.report().recommendation,
            RetryRecommendation::ReviewBinding
        );
    }

    #[test]
    fn exact_raw_snapshot_hashes_prevent_ordinal_drift() {
        let f = Fixture::new();
        let (q, x, g, b) = f.documents();
        for at in 0..3 {
            let mut docs = [q.clone(), x.clone(), g.clone()];
            docs[at].push(b' ');
            let error =
                evaluate_retry_recommendations(&docs[0], &docs[1], &docs[2], &b).unwrap_err();
            assert_eq!(error.to_string(), "retry snapshot digest mismatch");
        }
        let mut f = Fixture::new();
        f.graph["nodes"]
            .as_array_mut()
            .unwrap()
            .insert(0, node("other", "pending", &[]));
        assert_eq!(
            f.evaluate().unwrap_err().to_string(),
            "retry graph task identity mismatch"
        );
    }

    #[test]
    fn binding_ordinals_ranges_uniqueness_and_nonempty_links() {
        for field in [
            "task_ordinal",
            "attempt_ordinal",
            "node_ordinal",
            "evidence_ordinal",
        ] {
            let mut f = Fixture::new();
            match field {
                "task_ordinal" => f.links[0].task_ordinal = 2,
                "attempt_ordinal" => f.links[0].attempt_ordinal = 2,
                "node_ordinal" => f.links[0].node_ordinal = 2,
                _ => f.links[0].evidence_ordinals = vec![2],
            }
            assert!(f.evaluate().is_err());
        }
        let mut f = Fixture::new();
        f.links[0].evidence_ordinals.clear();
        assert!(f.evaluate().is_err());
        f.links[0].evidence_ordinals = vec![1, 1];
        assert!(f.evaluate().is_err());
        let mut f = Fixture::new();
        f.links.push(f.links[0].clone());
        assert!(f.evaluate().is_err());
        f.links[1].task_ordinal = 2;
        assert!(f.evaluate().is_err());
        f.links[1].node_ordinal = 2;
        assert!(f.evaluate().is_err());
    }

    #[test]
    fn strict_binding_json_and_calendar_and_digest_types() {
        let (_, _, _, binding) = Fixture::new().documents();
        let value = serde_json::to_value(binding).unwrap();
        for (field, replacement) in [
            ("schema_version", json!(1.0)),
            ("evaluation_date", json!("2027-02-30")),
            ("candidate_model", json!(" private ")),
            ("queue_sha256", json!("A".repeat(64))),
            ("bindings", json!([[1, 1, 1, [1]]])),
        ] {
            let mut v = value.clone();
            v[field] = replacement;
            assert!(parse_retry_bindings(&serde_json::to_vec(&v).unwrap()).is_err());
        }
        let mut v = value.clone();
        v["bindings"][0]["task_ordinal"] = json!(0);
        assert!(parse_retry_bindings(&serde_json::to_vec(&v).unwrap()).is_err());
        let mut v = value.clone();
        v["bindings"][0]
            .as_object_mut()
            .unwrap()
            .remove("evidence_ordinals");
        assert!(parse_retry_bindings(&serde_json::to_vec(&v).unwrap()).is_err());
        let text = serde_json::to_string(&value).unwrap().replace(
            "\"task_ordinal\":1",
            "\"task_ordinal\":1,\"task_ordinal\":1",
        );
        assert!(parse_retry_bindings(text.as_bytes()).is_err());
        assert!(parse_retry_bindings(&vec![b' '; MAX_RETRY_BINDING_BYTES + 1]).is_err());
    }

    #[test]
    fn existing_queue_optionals_supported_but_alternate_encodings_and_duplicate_fields_rejected() {
        let mut f = Fixture::new();
        f.queue["tasks"][0]["task"]
            .as_object_mut()
            .unwrap()
            .remove("deadline");
        for optional in ["candidate_revision", "cost_micros", "tokens"] {
            f.queue["tasks"][0]["attempts"][0]
                .as_object_mut()
                .unwrap()
                .remove(optional);
        }
        assert_eq!(
            f.report().recommendation,
            RetryRecommendation::HumanReassessment
        );
        for (field, bad) in [
            ("outcome", json!({"inconclusive":null})),
            ("evidence_kind", json!({"reported":null})),
            ("duration_ms", json!(1.0)),
            ("evidence", json!([["name", "digest", "path"]])),
        ] {
            let mut f = Fixture::new();
            f.queue["tasks"][0]["attempts"][0][field] = bad;
            assert!(f.evaluate().is_err());
        }
        let mut f = Fixture::new();
        f.queue["tasks"][0]["task"]["budget"] = json!([1, 1, 1]);
        assert!(f.evaluate().is_err());
        let mut f = Fixture::new();
        f.queue["tasks"][0]["task"]["risk"] = json!({"low":null});
        assert!(f.evaluate().is_err());
        let (q, x, g, mut b) = Fixture::new().documents();
        let q = String::from_utf8(q).unwrap().replace(
            "\"outcome\":\"inconclusive\"",
            "\"outcome\":\"failed\",\"outcome\":\"inconclusive\"",
        );
        b.queue_sha256 = digest(q.as_bytes());
        assert!(evaluate_retry_recommendations(q.as_bytes(), &x, &g, &b).is_err());
    }

    #[test]
    fn nested_invalid_inputs_not_reparsed_via_lossy_maps() {
        let (q, x, g, mut b) = Fixture::new().documents();
        let x = String::from_utf8(x).unwrap().replace(
            "\"scope\":\"declared\"",
            "\"scope\":\"unknown\",\"scope\":\"declared\"",
        );
        b.freshness_sha256 = digest(x.as_bytes());
        assert!(evaluate_retry_recommendations(&q, x.as_bytes(), &g, &b).is_err());
        let (q, x, g, mut b) = Fixture::new().documents();
        let g = String::from_utf8(g).unwrap().replace(
            "\"state\":\"pending\"",
            "\"state\":\"blocked\",\"state\":\"pending\"",
        );
        b.dependency_sha256 = digest(g.as_bytes());
        assert!(evaluate_retry_recommendations(&q, &x, g.as_bytes(), &b).is_err());
    }

    #[test]
    fn multi_link_and_multi_task_order_deterministic_and_private() {
        let mut f = Fixture::new();
        f.freshness["evidence"]
            .as_array_mut()
            .unwrap()
            .push(evidence(
                "frozen-2",
                "declared",
                vec![reference("contract", Some(&"b".repeat(64)))],
            ));
        f.links[0].evidence_ordinals.push(2);
        let original = f.evaluate().unwrap();
        f.links[0].evidence_ordinals.reverse();
        assert_eq!(f.evaluate().unwrap(), original);
        assert_eq!(original.counts.declared_change, 1);
        let raw = serde_json::to_string(&original).unwrap();
        for marker in [
            "private-task",
            MODEL,
            "Private",
            "private-file",
            "2027-02-01",
            &"a".repeat(64),
            &"b".repeat(64),
        ] {
            assert!(!raw.contains(marker));
        }
        let (q, x, g, b) = f.documents();
        let saved = (q.clone(), x.clone(), g.clone(), b.clone());
        evaluate_retry_recommendations(&q, &x, &g, &b).unwrap();
        assert_eq!((q, x, g, b), saved);
    }

    #[test]
    fn validated_bounds_and_no_raw_validation_errors() {
        let (q, x, g, b) = Fixture::new().documents();
        let mut large = q.clone();
        large.resize(MAX_RETRY_QUEUE_BYTES + 1, b' ');
        assert_eq!(
            evaluate_retry_recommendations(&large, &x, &g, &b)
                .unwrap_err()
                .to_string(),
            "retry snapshot exceeds size limit"
        );
        let mut exact = q;
        exact.resize(MAX_RETRY_QUEUE_BYTES, b' ');
        let mut exact_binding = b.clone();
        exact_binding.queue_sha256 = digest(&exact);
        assert!(evaluate_retry_recommendations(&exact, &x, &g, &exact_binding).is_ok());
        let mut f = Fixture::new();
        f.queue["tasks"][0]["task"]["id"] = json!("private/marker");
        let error = f.evaluate().unwrap_err().to_string();
        assert_eq!(error, "invalid retry queue snapshot");
        assert!(!error.contains("private"));
        let mut f = Fixture::new();
        f.queue["tasks"] = json!((0..=MAX_RETRY_TASKS)
            .map(|i| task(&format!("t-{i}")))
            .collect::<Vec<_>>());
        assert!(f.evaluate().is_err());
    }
}
