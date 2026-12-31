use serde_json::{json, Value};
use std::fs;
use std::process::Command;

fn run(
    input: &std::path::Path,
    other: &std::path::Path,
    cwd: &std::path::Path,
) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("check-compare")
        .arg("--left")
        .arg(input)
        .arg("--right")
        .arg(other)
        .current_dir(cwd)
        .output()
        .expect("execute local binary")
}

#[test]
fn comparison_accepts_matching_declarations_but_never_verifies_them() {
    let dir = tempfile::tempdir().unwrap();
    let left = dir.path().join("left.json");
    let right = dir.path().join("right.json");
    let source = include_bytes!("../examples/check-run.json");
    fs::write(&left, source).unwrap();
    fs::write(&right, source).unwrap();
    let output = run(&left, &right, dir.path());
    assert!(output.status.success());
    assert!(output.stderr.is_empty());
    let value: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(value["declared_context_match"], json!(true));
    assert_eq!(value["verification"], "unverified_import");
    assert_eq!(value["gate"], "indeterminate");
    assert_eq!(value["mismatches"], json!([]));
    assert_eq!(fs::read(&left).unwrap(), source);
    assert_eq!(fs::read(&right).unwrap(), source);
    assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 2);
}

#[test]
fn changed_context_is_visible_without_echoing_values() {
    let dir = tempfile::tempdir().unwrap();
    let left = dir.path().join("left.json");
    let right = dir.path().join("right.json");
    let source = include_bytes!("../examples/check-run.json");
    let mut different: Value = serde_json::from_slice(source).unwrap();
    let marker = "a".repeat(64);
    different["context"]["criteria_sha256"] = json!(marker);
    fs::write(&left, source).unwrap();
    fs::write(&right, serde_json::to_vec(&different).unwrap()).unwrap();
    let output = run(&left, &right, dir.path());
    assert!(output.status.success());
    assert!(output.stderr.is_empty());
    let value: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(value["declared_context_match"], json!(false));
    assert_eq!(value["mismatches"], json!(["criteria_sha256"]));
    assert_eq!(value["gate"], "indeterminate");
    assert!(!String::from_utf8(output.stdout).unwrap().contains(&marker));
}

#[test]
fn invalid_second_input_reports_no_path_or_partial_summary() {
    let dir = tempfile::tempdir().unwrap();
    let left = dir.path().join("left.json");
    let right = dir.path().join("synthetic-private-marker.json");
    fs::write(&left, include_bytes!("../examples/check-run.json")).unwrap();
    fs::write(&right, b"synthetic-private-marker").unwrap();
    let output = run(&left, &right, dir.path());
    assert_eq!(output.status.code(), Some(1));
    assert!(output.stdout.is_empty());
    assert_eq!(
        String::from_utf8(output.stderr).unwrap(),
        "Error: invalid or unreadable check report\n"
    );
}
