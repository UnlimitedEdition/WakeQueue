use serde_json::{json, Value};
use std::fs;
use std::process::Command;

#[test]
fn offline_graph_proposes_without_executing_or_echoing_ids() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("manifest.json");
    let bytes = serde_json::to_vec(&json!({"schema_version":1,"nodes":[
        {"id":"private-marker-1","state":"completed","depends_on":[]},
        {"id":"private-marker-2","state":"pending","depends_on":["private-marker-1"]},
        {"id":"private-marker-3","state":"pending","depends_on":["private-marker-2"]}
    ]}))
    .unwrap();
    fs::write(&input, &bytes).unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("dependency-graph")
        .arg("--input")
        .arg(&input)
        .current_dir(dir.path())
        .output()
        .unwrap();
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    assert!(!String::from_utf8_lossy(&out.stdout).contains("private-marker"));
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(report["ready_ordinals"], json!([2]));
    assert_eq!(report["verification"], "unverified_import");
    assert_eq!(report["gate"], "indeterminate");
    assert_eq!(fs::read(&input).unwrap(), bytes);
    assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
}

#[test]
fn graph_import_error_is_constant() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("synthetic-private.json");
    fs::write(&input, b"not-json synthetic-private").unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("dependency-graph")
        .arg("--input")
        .arg(&input)
        .current_dir(dir.path())
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert_eq!(
        String::from_utf8(out.stderr).unwrap(),
        "Error: invalid or unreadable dependency manifest\n"
    );
}
