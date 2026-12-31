use jiff::civil::Date;
use wakequeue::{
    decision::{decide, report, Status},
    model::{Attempt, EvidenceKind, Outcome, Queue, QueueEntry, Risk, Task},
};

fn date(value: &str) -> Date {
    value.parse().unwrap()
}
fn example_task() -> Task {
    serde_json::from_str(include_str!("../examples/task.json")).unwrap()
}
fn example_attempt() -> Attempt {
    serde_json::from_str(include_str!("../examples/attempt.json")).unwrap()
}
fn example_pass() -> Attempt {
    serde_json::from_str(include_str!("../examples/attempt-passed.json")).unwrap()
}
fn entry() -> QueueEntry {
    QueueEntry {
        task: example_task(),
        attempts: Vec::new(),
    }
}

#[test]
fn fixture_covers_all_six_decisions_without_fabricated_measurements() {
    let queue: Queue = serde_json::from_str(include_str!("../examples/demo/queue.json")).unwrap();
    let snapshot = report(&queue, "demo-model-v2", date("2026-12-31")).unwrap();
    assert_eq!(snapshot.summary.total, 7);
    assert_eq!(snapshot.summary.ready, 1);
    assert_eq!(snapshot.summary.retry, 1);
    assert_eq!(snapshot.summary.waiting, 2);
    assert_eq!(snapshot.summary.blocked, 1);
    assert_eq!(snapshot.summary.review, 1);
    assert_eq!(snapshot.summary.due, 1);
    assert!(snapshot.tasks.iter().all(|entry| entry.task.demo));
    assert!(snapshot
        .tasks
        .iter()
        .flat_map(|entry| &entry.attempts)
        .all(|a| a.evidence_kind == EvidenceKind::Demo));
}

#[test]
fn risk_and_deadline_override_a_passing_attempt() {
    let mut entry = entry();
    entry.attempts.push(example_pass());
    entry.task.risk = Risk::High;
    entry.task.deadline = Some(date("2026-12-31"));
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Blocked
    );
    entry.task.risk = Risk::Critical;
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Blocked
    );
    entry.task.risk = Risk::Medium;
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Due
    );
}

#[test]
fn date_controls_first_attempt_and_ignores_future_history() {
    let mut entry = entry();
    entry.attempts.push(example_pass());
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-29")).status,
        Status::Waiting
    );
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-30")).status,
        Status::Ready
    );
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Review
    );
    let snapshot = report(
        &Queue {
            schema_version: 1,
            tasks: vec![entry],
        },
        "demo-model-v2",
        date("2026-12-30"),
    )
    .unwrap();
    assert!(snapshot.tasks[0].attempts.is_empty());
}

#[test]
fn utc_calendar_date_not_input_offset_controls_historical_visibility() {
    let mut entry = entry();
    let mut attempt = example_pass();
    attempt.recorded_at = "2026-12-31T00:15:00+02:00".parse().unwrap(); // Dec 30 UTC
    entry.attempts.push(attempt);
    let snapshot = report(
        &Queue {
            schema_version: 1,
            tasks: vec![entry],
        },
        "demo-model-v2",
        date("2026-12-30"),
    )
    .unwrap();
    assert_eq!(snapshot.tasks[0].decision.status, Status::Review);
    assert_eq!(snapshot.tasks[0].attempts.len(), 1);
}

#[test]
fn failed_model_waits_but_different_candidate_can_be_evaluated_early() {
    let mut entry = entry();
    entry.task.review_on = date("2027-01-01");
    entry.attempts.push(example_attempt());
    assert_eq!(
        decide(&entry, "demo-model-v1", date("2026-12-31")).status,
        Status::Waiting
    );
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Retry
    );
    assert_eq!(
        decide(&entry, "demo-model-v1", date("2027-01-02")).status,
        Status::Waiting
    );
    let decision = decide(&entry, "demo-model-v2", date("2026-12-31"));
    assert!(decision.reason.contains("not guaranteed"));
}

#[test]
fn infrastructure_failure_is_eligible_again_at_review_date() {
    let mut entry = entry();
    let mut attempt = example_attempt();
    attempt.outcome = Outcome::Error;
    entry.attempts.push(attempt);
    assert_eq!(
        decide(&entry, "demo-model-v1", date("2026-12-29")).status,
        Status::Waiting
    );
    assert_eq!(
        decide(&entry, "demo-model-v1", date("2026-12-30")).status,
        Status::Retry
    );
    entry.attempts[0].outcome = Outcome::Inconclusive;
    assert_eq!(
        decide(&entry, "demo-model-v1", date("2026-12-30")).status,
        Status::Retry
    );
}

#[test]
fn latest_attempt_per_model_wins_even_for_unsorted_import() {
    let mut entry = entry();
    let mut failure = example_attempt();
    failure.model = "demo-model-v2".into();
    failure.recorded_at = "2026-12-31T10:00:00Z".parse().unwrap();
    entry.attempts = vec![failure, example_pass()];
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Waiting
    );
    let snapshot = report(
        &Queue {
            schema_version: 1,
            tasks: vec![entry],
        },
        "demo-model-v3",
        date("2026-12-31"),
    )
    .unwrap();
    assert_eq!(snapshot.tasks[0].decision.status, Status::Retry);
    assert!(snapshot.tasks[0].attempts[0].recorded_at < snapshot.tasks[0].attempts[1].recorded_at);
}

#[test]
fn budget_overrun_blocks_repeat_and_prior_pass_requires_review() {
    let mut entry = entry();
    let mut failure = example_attempt();
    failure.cost_micros = Some(entry.task.budget.max_cost_micros + 1);
    entry.attempts.push(failure);
    assert_eq!(
        decide(&entry, "demo-model-v1", date("2026-12-31")).status,
        Status::Blocked
    );
    assert_eq!(
        decide(&entry, "demo-model-v2", date("2026-12-31")).status,
        Status::Retry
    );
    let mut pass = example_pass();
    pass.tokens = Some(entry.task.budget.max_tokens + 1);
    entry.attempts.push(pass);
    let decision = decide(&entry, "demo-model-v2", date("2026-12-31"));
    assert_eq!(decision.status, Status::Review);
    assert!(decision.reason.contains("exceeded"));
}

#[test]
fn unknown_usage_is_not_described_as_free_or_compliant() {
    let mut entry = entry();
    entry.attempts.push(example_pass());
    let result = decide(&entry, "demo-model-v2", date("2026-12-31"));
    assert!(result.reason.contains("not fully reported"));
    assert!(result.reason.contains("Illustrative"));
}

#[test]
fn task_validation_rejects_short_revision_invalid_id_empty_criteria_and_budget() {
    let task = example_task();
    assert!(task.validate().is_ok());
    let mut invalid = task.clone();
    invalid.base_revision = "deadbeef".into();
    assert!(invalid.validate().is_err());
    invalid = task.clone();
    invalid.id = "../escape".into();
    assert!(invalid.validate().is_err());
    invalid = task.clone();
    invalid.acceptance_criteria.clear();
    assert!(invalid.validate().is_err());
    invalid = task.clone();
    invalid.budget.max_runtime_seconds = 0;
    assert!(invalid.validate().is_err());
    invalid = task.clone();
    invalid.deadline = Some(date("2026-12-01"));
    assert!(invalid.validate().is_err());
    invalid = task;
    invalid.title = "bad\u{1b}[2J".into();
    assert!(invalid.validate().is_err());
}

#[test]
fn manual_record_must_not_impersonate_measured_evidence() {
    let mut task = example_task();
    task.demo = false;
    let mut queue = Queue::default();
    let id = task.id.clone();
    queue.add(task).unwrap();
    assert!(queue.record(&id, example_attempt(), true).is_err());
    let mut fake = example_attempt();
    fake.evidence_kind = EvidenceKind::Measured;
    assert!(queue.record(&id, fake, true).is_err());
    let mut reported = example_attempt();
    reported.evidence_kind = EvidenceKind::Reported;
    assert!(queue.record(&id, reported.clone(), true).is_ok());
    assert!(queue.record(&id, reported, true).is_err());
}

#[test]
fn schema_and_risk_fields_are_required() {
    let mut task: serde_json::Value =
        serde_json::from_str(include_str!("../examples/task.json")).unwrap();
    task.as_object_mut().unwrap().remove("risk");
    assert!(serde_json::from_value::<Task>(task).is_err());
    let queue = Queue {
        schema_version: 2,
        ..Queue::default()
    };
    assert!(queue.validate().is_err());
}

#[test]
fn strict_wire_dates_and_timestamps_reject_lossy_normalization() {
    let template: serde_json::Value =
        serde_json::from_str(include_str!("../examples/task.json")).unwrap();
    for value in [
        "20261231",
        "2026-12-31T01:00:00",
        "2026-02-30",
        "1969-12-31",
    ] {
        let mut invalid = template.clone();
        invalid["review_on"] = serde_json::json!(value);
        assert!(serde_json::from_value::<Task>(invalid).is_err());
    }
    let mut invalid = template;
    invalid["deadline"] = serde_json::json!("2027-01-01T00:00:00");
    assert!(serde_json::from_value::<Task>(invalid).is_err());

    let template: serde_json::Value =
        serde_json::from_str(include_str!("../examples/attempt.json")).unwrap();
    for value in [
        "2026-12-31T01:00:00",
        "2026-12-31T01:00:00Z[UTC]",
        "2026-12-31T01:00:60Z",
        "2026-12-31T01:00:00+01",
    ] {
        let mut invalid = template.clone();
        invalid["recorded_at"] = serde_json::json!(value);
        assert!(serde_json::from_value::<Attempt>(invalid).is_err());
    }
    let mut valid = template;
    valid["recorded_at"] = serde_json::json!("2026-12-31T00:30:00.123456789+01:00");
    let actual: Attempt = serde_json::from_value(valid).unwrap();
    assert_eq!(
        actual.recorded_at.to_string(),
        "2026-12-30T23:30:00.123456789Z"
    );
}
