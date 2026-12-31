use serde_json::Value;
use std::fs;
use std::path::Path;
use std::process::{Command, Output};

const FILES: [(&str, &str); 4] = [
    (
        "retry-bindings.json",
        include_str!("../examples/retry-bindings.json"),
    ),
    (
        "retry-queue.json",
        include_str!("../examples/retry-queue.json"),
    ),
    (
        "retry-freshness.json",
        include_str!("../examples/retry-freshness.json"),
    ),
    (
        "retry-dependencies.json",
        include_str!("../examples/retry-dependencies.json"),
    ),
];

fn stage(dir: &Path) {
    for (name, data) in FILES {
        fs::write(dir.join(name), data.as_bytes()).unwrap();
    }
}

fn invoke(dir: &Path) -> Output {
    Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("--queue")
        .arg(dir.join("unused-global-queue.json"))
        .arg("retry-recommendations")
        .arg("--bindings")
        .arg(dir.join("retry-bindings.json"))
        .arg("--queue-snapshot")
        .arg(dir.join("retry-queue.json"))
        .arg("--freshness-snapshot")
        .arg(dir.join("retry-freshness.json"))
        .arg("--dependency-snapshot")
        .arg(dir.join("retry-dependencies.json"))
        .current_dir(dir)
        .output()
        .unwrap()
}

#[test]
fn declared_binding_is_review_only_and_preserves_all_inputs() {
    let temp = tempfile::tempdir().unwrap();
    stage(temp.path());
    let output = invoke(temp.path());
    assert!(output.status.success());
    assert!(output.stderr.is_empty());
    let result: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(result["task_count"], 1);
    assert_eq!(result["binding_count"], 1);
    assert_eq!(result["tasks"][0]["base_status"], "retry");
    assert_eq!(result["tasks"][0]["recommendation"], "review_bounded_retry");
    assert_eq!(result["verification"], "unverified_import");
    assert_eq!(result["gate"], "indeterminate");
    for (name, data) in FILES {
        assert_eq!(fs::read(temp.path().join(name)).unwrap(), data.as_bytes());
    }
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 4);
}

#[test]
fn changed_snapshot_bytes_rejected_before_evaluation() {
    let temp = tempfile::tempdir().unwrap();
    stage(temp.path());
    fs::write(
        temp.path().join("retry-queue.json"),
        [FILES[1].1, "\n"].concat(),
    )
    .unwrap();
    let output = invoke(temp.path());
    assert_eq!(output.status.code(), Some(1));
    assert!(output.stdout.is_empty());
    assert_eq!(
        String::from_utf8(output.stderr).unwrap(),
        "Error: invalid or unreadable retry advisory input\n"
    );
}

#[test]
fn absent_input_is_a_fixed_error_not_a_new_queue() {
    let temp = tempfile::tempdir().unwrap();
    stage(temp.path());
    fs::remove_file(temp.path().join("retry-dependencies.json")).unwrap();
    let output = invoke(temp.path());
    assert_eq!(output.status.code(), Some(1));
    assert!(output.stdout.is_empty());
    assert_eq!(
        String::from_utf8(output.stderr).unwrap(),
        "Error: invalid or unreadable retry advisory input\n"
    );
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 3);
}
