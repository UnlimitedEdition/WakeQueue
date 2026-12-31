use jiff::civil::Date;
use wakequeue::{
    comparison::{compare, Classification},
    model::{Attempt, EvidenceKind, Outcome, Queue, Task},
};

fn date(value: &str) -> Date {
    value.parse().unwrap()
}
fn task() -> Task {
    serde_json::from_str(include_str!("../examples/task.json")).unwrap()
}
fn baseline() -> Attempt {
    serde_json::from_str(include_str!("../examples/attempt.json")).unwrap()
}
fn candidate() -> Attempt {
    serde_json::from_str(include_str!("../examples/attempt-passed.json")).unwrap()
}

#[test]
fn explicitly_demo_only_by_opt_in() {
    let queue: Queue = serde_json::from_str(include_str!("../examples/demo/queue.json")).unwrap();
    let normal = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        false,
    )
    .unwrap();
    assert_eq!(normal.summary.excluded_demo, 7);
    assert_eq!(normal.summary.included_tasks, 0);
    assert!(normal.tasks.is_empty());
    let demo = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        true,
    )
    .unwrap();
    assert_eq!(demo.summary.included_demo, 7);
    assert_eq!(demo.summary.pairs, 2);
    assert_eq!(demo.summary.pass_after_fail, 1);
    assert_eq!(demo.summary.both_failed, 1);
    assert_eq!(demo.summary.missing, 5);
    assert!(demo.tasks.iter().all(|row| row.demo));
}

#[test]
fn paired_recorded_observations_preserve_unknown_usage_and_signed_deltas() {
    let mut queue = Queue::default();
    let mut task = task();
    task.demo = false;
    let id = task.id.clone();
    queue.add(task).unwrap();
    let mut a = baseline();
    a.evidence_kind = EvidenceKind::Reported;
    a.cost_micros = Some(120);
    a.tokens = Some(1100);
    let mut b = candidate();
    b.evidence_kind = EvidenceKind::Reported;
    b.cost_micros = Some(180);
    b.tokens = None;
    queue.record(&id, a, true).unwrap();
    queue.record(&id, b, true).unwrap();
    let result = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        false,
    )
    .unwrap();
    let row = &result.tasks[0];
    assert_eq!(row.classification, Classification::PassAfterFail);
    assert_eq!(row.cost_delta_micros, Some(60));
    assert_eq!(row.duration_delta_ms, Some(-300));
    assert_eq!(row.tokens_delta, None);
    assert!(result.interpretation.contains("No effect size"));
}

#[test]
fn future_attempts_are_missing_and_same_id_is_rejected() {
    let mut queue = Queue::default();
    let task = task();
    let id = task.id.clone();
    queue.add(task).unwrap();
    queue.record(&id, baseline(), true).unwrap();
    queue.record(&id, candidate(), true).unwrap();
    let result = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-30"),
        true,
    )
    .unwrap();
    assert_eq!(result.tasks[0].classification, Classification::Missing);
    assert!(result.tasks[0].candidate.is_none());
    assert_eq!(result.tasks[0].duration_delta_ms, None);
    assert_eq!(result.summary.pairs, 0);
    assert!(compare(&queue, "same", "same", date("2026-12-31"), true).is_err());
}

#[test]
fn tie_uses_last_persisted_attempt_and_different_evidence_is_not_paired_as_success() {
    let mut queue = Queue::default();
    let task = task();
    let id = task.id.clone();
    queue.add(task).unwrap();
    queue.record(&id, baseline(), true).unwrap();
    queue.record(&id, candidate(), true).unwrap();
    let mut tied = candidate();
    tied.outcome = Outcome::Failed;
    tied.summary = "A later inserted record at the exact same timestamp.".into();
    queue.record(&id, tied.clone(), true).unwrap();
    let result = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        true,
    )
    .unwrap();
    assert_eq!(result.tasks[0].classification, Classification::BothFailed);
    assert_eq!(result.tasks[0].candidate.as_ref().unwrap(), &tied);
    tied.recorded_at = "2026-12-31T10:00:00Z".parse().unwrap();
    tied.outcome = Outcome::Passed;
    tied.evidence_kind = EvidenceKind::Reported;
    queue.record(&id, tied, true).unwrap();
    let result = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        true,
    )
    .unwrap();
    assert_eq!(
        result.tasks[0].classification,
        Classification::MixedEvidence
    );
    assert_eq!(result.tasks[0].duration_delta_ms, None);
    assert_eq!(result.summary.pass_after_fail, 0);
    assert_eq!(result.summary.mixed_evidence, 1);
}

#[test]
fn unresolved_outcome_does_not_get_decisive_deltas() {
    let mut queue = Queue::default();
    let task = task();
    let id = task.id.clone();
    queue.add(task).unwrap();
    queue.record(&id, baseline(), true).unwrap();
    let mut error = candidate();
    error.outcome = Outcome::Error;
    queue.record(&id, error, true).unwrap();
    let result = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        true,
    )
    .unwrap();
    assert_eq!(result.summary.unresolved, 1);
    assert_eq!(result.tasks[0].duration_delta_ms, None);
}

#[test]
fn baseline_candidate_labels_are_roles_not_chronology() {
    let mut queue = Queue::default();
    let task = task();
    let id = task.id.clone();
    queue.add(task).unwrap();
    let mut a = baseline();
    a.recorded_at = "2026-12-31T12:00:00Z".parse().unwrap();
    let b = candidate(); // recorded earlier than baseline
    queue.record(&id, a, true).unwrap();
    queue.record(&id, b, true).unwrap();
    let report = compare(
        &queue,
        "demo-model-v1",
        "demo-model-v2",
        date("2026-12-31"),
        true,
    )
    .unwrap();
    assert_eq!(
        report.tasks[0].classification,
        Classification::PassAfterFail
    );
    assert!(report.interpretation.contains("not chronological order"));
}
