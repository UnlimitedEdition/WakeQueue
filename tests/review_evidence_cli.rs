use serde_json::Value;
use std::fs;
use std::path::Path;
use std::process::{Command, Output};

const SAMPLE: &[u8] = include_bytes!("../examples/review-evidence.json");

fn invoke(path: &Path, dir: &Path) -> Output {
    Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("--queue")
        .arg(dir.join("unused-global-queue.json"))
        .arg("review-evidence")
        .arg("--input")
        .arg(path)
        .current_dir(dir)
        .output()
        .unwrap()
}

#[test]
fn declared_current_approval_does_not_erase_blocking_claim() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("review.json");
    fs::write(&input, SAMPLE).unwrap();
    let out = invoke(&input, temp.path());
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    let text = String::from_utf8(out.stdout).unwrap();
    let result: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(result["review_count"], 3);
    assert_eq!(result["finding_count"], 1);
    assert_eq!(result["review_claim_counts"]["stale_approval_claims"], 1);
    assert_eq!(
        result["review_claim_counts"]["current_latest_full_required_approval_claims"],
        1
    );
    assert_eq!(
        result["finding_claim_counts"]["unresolved_blocking_claims"],
        1
    );
    assert_eq!(result["current_full_claims_with_unresolved_blockers"], true);
    assert_eq!(result["verification"], "unverified_import");
    assert_eq!(result["gate"], "indeterminate");
    for marker in [
        "sample-author",
        "sample-reviewer",
        "sample-required",
        "sample-blocker",
        "245e732366921feff9d20c088f6417cf484be8a5884da95ebcf57dc9c8968c9f",
    ] {
        assert!(!text.contains(marker));
    }
    assert_eq!(fs::read(&input).unwrap(), SAMPLE);
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 1);
}

#[test]
fn invalid_review_manifest_uses_fixed_diagnostic() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("private-marker.json");
    fs::write(&path, b"{\"private-marker\":true}").unwrap();
    let out = invoke(&path, temp.path());
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert_eq!(
        String::from_utf8(out.stderr).unwrap(),
        "Error: invalid or unreadable review manifest\n"
    );
}
