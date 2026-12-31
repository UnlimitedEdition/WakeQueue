use serde_json::{json, Value};
use std::fs;
use std::path::Path;
use std::process::{Command, Output};

const SAMPLE: &[u8] = include_bytes!("../examples/performance-manifest.json");

fn invoke(path: &Path, dir: &Path) -> Output {
    Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("--queue")
        .arg(dir.join("unused-global-queue.json"))
        .arg("performance-revisions")
        .arg("--input")
        .arg(path)
        .current_dir(dir)
        .output()
        .unwrap()
}

#[test]
fn explicit_matched_pair_and_unknown_pair_stay_descriptive() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("performance.json");
    fs::write(&input, SAMPLE).unwrap();
    let out = invoke(&input, temp.path());
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    let text = String::from_utf8(out.stdout).unwrap();
    let result: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(result["series_count"], 3);
    assert_eq!(result["numerically_compared_pairs"], 1);
    assert_eq!(
        result["comparisons"][0]["numerical_delta"],
        json!({"median_twice_ns":-20,"p95_ns":-14})
    );
    assert_eq!(
        result["comparisons"][0]["median_assessment"],
        "lower_observed_median"
    );
    assert_eq!(result["comparisons"][1]["numerical_delta"], Value::Null);
    assert_eq!(result["verification"], "unverified_import");
    assert_eq!(result["gate"], "indeterminate");
    assert!(!text.contains(&"a".repeat(40)));
    assert!(!text.contains(&"1".repeat(64)));
    assert_eq!(fs::read(&input).unwrap(), SAMPLE);
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 1);
}

#[test]
fn malformed_performance_manifest_has_fixed_error() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("private-marker.json");
    fs::write(&path, b"{\"private-marker\":true}").unwrap();
    let out = invoke(&path, temp.path());
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert_eq!(
        String::from_utf8(out.stderr).unwrap(),
        "Error: invalid or unreadable performance manifest\n"
    );
}
