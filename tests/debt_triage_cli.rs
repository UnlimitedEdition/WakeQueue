use serde_json::{json, Value};
use std::fs;
use std::process::Command;
#[test]
fn blocked_high_risk_requires_human_review_and_no_ids_or_dates_leak() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("triage.json");
    let bytes = serde_json::to_vec(&json!({
        "schema_version":1, "evaluation_date":"2026-12-31",
        "tasks":[
            {"id":"private-marker","risk":"high","status":"blocked","urgency":"routine","deadline":null,"impact":null,"blocking_dependencies":["other-private"]},
            {"id":"other-private","risk":"low","status":"open","urgency":"routine","deadline":"2027-01-10","impact":"medium","blocking_dependencies":[]}
        ]
    })).unwrap();
    fs::write(&input, &bytes).unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("debt-triage")
        .arg("--input")
        .arg(&input)
        .current_dir(temp.path())
        .output()
        .unwrap();
    assert!(out.status.success());
    let text = String::from_utf8(out.stdout).unwrap();
    for hidden in [
        "private-marker",
        "other-private",
        "2026-12-31",
        "2027-01-10",
    ] {
        assert!(!text.contains(hidden));
    }
    let result: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(result["human_review_required_count"], 1);
    assert_eq!(result["ranked_ordinals"], json!([1, 2]));
    assert_eq!(result["tasks"][0]["impact"], Value::Null);
    assert_eq!(result["gate"], "indeterminate");
    assert_eq!(fs::read(&input).unwrap(), bytes);
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 1);
}
#[test]
fn invalid_triage_input_has_fixed_error() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("private-marker.json");
    fs::write(&input, b"private-marker").unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("debt-triage")
        .arg("--input")
        .arg(&input)
        .current_dir(temp.path())
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert_eq!(
        String::from_utf8(out.stderr).unwrap(),
        "Error: invalid or unreadable triage manifest\n"
    );
}
