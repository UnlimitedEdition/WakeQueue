use serde_json::{json, Value};
use std::fs;
use std::process::Command;

#[test]
fn declared_mismatch_stays_stale_and_unknown_is_not_fresh() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("freshness.json");
    let bytes = serde_json::to_vec(&json!({
        "schema_version":1,
        "artifacts":[{"id":"private-artifact","digest":"a".repeat(64)}],
        "evidence":[
            {"id":"private-record","scope":"declared","dependencies":[{"artifact_id":"private-artifact","digest":"b".repeat(64)}]},
            {"id":"private-unknown","scope":"unknown","dependencies":[]}
        ]
    })).unwrap();
    fs::write(&input, &bytes).unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("evidence-freshness")
        .arg("--input")
        .arg(&input)
        .current_dir(temp.path())
        .output()
        .unwrap();
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(!text.contains("private-"));
    assert!(!text.contains(&"a".repeat(64)));
    assert!(!text.contains(&"b".repeat(64)));
    let result: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(result["status"], "stale");
    assert_eq!(result["stale_count"], 1);
    assert_eq!(result["indeterminate_count"], 1);
    assert_eq!(result["declared_fresh_count"], 0);
    assert_eq!(result["gate"], "indeterminate");
    assert_eq!(result["verification"], "unverified_import");
    assert_eq!(fs::read(&input).unwrap(), bytes);
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 1);
}

#[test]
fn invalid_freshness_manifest_is_sanitized() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("private-marker.json");
    fs::write(&input, b"private-marker").unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("evidence-freshness")
        .arg("--input")
        .arg(&input)
        .current_dir(temp.path())
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert_eq!(
        String::from_utf8(out.stderr).unwrap(),
        "Error: invalid or unreadable freshness manifest\n"
    );
}
