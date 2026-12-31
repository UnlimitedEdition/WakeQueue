//! Independent black-box checks for the import-only disclosure boundary.
//!
//! All values are synthetic. No network, live service, real credential,
//! user files, or arbitrary plugin is involved.
use serde_json::{json, Value};
use std::{
    fs,
    path::Path,
    process::{Command, Output},
};
use tempfile::TempDir;

const MARKER: &str = "wq-private-canary-f47b";
const COMMIT: &str = "1234567890abcdef1234567890abcdef12345678";
const CRITERIA: &str = "a1234567890bcdefa1234567890bcdefa1234567890bcdefa1234567890bcdef";
const INPUT: &str = "b1234567890acdefb1234567890acdefb1234567890acdefb1234567890acdef";
const ENVIRONMENT: &str = "c1234567890abdefc1234567890abdefc1234567890abdefc1234567890abdef";
const BYTE_LIMIT: usize = 1024 * 1024;

fn envelope() -> Value {
    let id = format!("{MARKER}-case");
    json!({
        "schema_version": 1,
        "adapter": {
            "id": format!("{MARKER}-adapter"),
            "version": format!("1.0.0-{MARKER}")
        },
        "context": {
            "base_commit": COMMIT,
            "criteria_sha256": CRITERIA,
            "input_sha256": INPUT,
            "environment_sha256": ENVIRONMENT
        },
        "expected": [{"id": id.clone(), "required": true}],
        "results": [{
            "id": id,
            "execution": "completed",
            "criterion": "pass",
            "evidence": {"origin": "measured", "validity": "verified"},
            "reason_code": null
        }]
    })
}

fn fixture(dir: &TempDir, value: &Value) -> std::path::PathBuf {
    let p = dir.path().join(format!("{MARKER}-input.json"));
    fs::write(&p, serde_json::to_vec(value).unwrap()).unwrap();
    p
}

fn invoke(dir: &TempDir, input: &Path) -> Output {
    // An intentionally invalid queue proves that check neither reads nor
    // updates queue state, even on successful imports.
    let queue = dir.path().join(format!("{MARKER}-queue.json"));
    let original = b"not a queue; test sentinel";
    fs::write(&queue, original).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .current_dir(dir.path())
        .arg("--queue")
        .arg(&queue)
        .arg("check")
        .arg("--input")
        .arg(input)
        .output()
        .expect("could not invoke check");
    assert_eq!(fs::read(&queue).unwrap(), original);
    assert!(!dir
        .path()
        .join(format!("{MARKER}-queue.json.lock"))
        .exists());
    assert!(!dir.path().join("evidence").exists());
    assert_no_disclosure(&output);
    output
}

fn assert_no_disclosure(output: &Output) {
    // Diagnostics must not themselves print the synthetic canary on failure.
    for stream in [&output.stdout[..], &output.stderr[..]] {
        let rendered = String::from_utf8_lossy(stream);
        for secret in [MARKER, COMMIT, CRITERIA, INPUT, ENVIRONMENT] {
            assert!(
                !rendered.contains(secret),
                "a synthetic private input value escaped the summary boundary"
            );
        }
    }
}

fn rejected(output: &Output) {
    assert_eq!(output.status.code(), Some(1), "invalid input accepted");
    assert!(output.stdout.is_empty(), "invalid input produced a report");
    assert!(!output.stderr.is_empty(), "missing bounded error message");
    assert!(
        output.stderr.len() <= 1024,
        "unbounded rejection diagnostic"
    );
}

fn accepted(output: &Output) -> Value {
    assert_eq!(output.status.code(), Some(0), "valid import rejected");
    assert!(output.stderr.is_empty(), "unexpected success diagnostic");
    let summary: Value = serde_json::from_slice(&output.stdout)
        .expect("expected a JSON summary, not raw or verbose evidence");
    let map = summary.as_object().expect("summary must be an object");
    let required = [
        "expected_count",
        "required_count",
        "result_count",
        "missing_required",
        "skips",
        "declared_verdict",
        "verification",
        "gate",
    ];
    for key in required {
        assert!(map.contains_key(key), "required summary field missing");
    }
    for key in map.keys() {
        assert!(
            required.contains(&key.as_str()) || key == "schema_version",
            "summary returned a non-allowlisted field"
        );
    }
    if let Some(version) = map.get("schema_version") {
        assert_eq!(version, 1);
    }
    for key in [
        "expected_count",
        "required_count",
        "result_count",
        "missing_required",
        "skips",
    ] {
        assert!(summary[key].as_u64().is_some());
    }
    assert!(summary["declared_verdict"].is_string());
    assert_eq!(summary["verification"], "unverified_import");
    assert_eq!(summary["gate"], "indeterminate");
    summary
}

fn reject_value(dir: &TempDir, value: &Value) {
    let file = fixture(dir, value);
    let before = fs::read(&file).unwrap();
    rejected(&invoke(dir, &file));
    assert_eq!(fs::read(&file).unwrap(), before);
}

#[test]
fn valid_import_omits_even_valid_private_identifiers_and_digests() {
    let dir = TempDir::new().unwrap();
    let file = fixture(&dir, &envelope());
    let before = fs::read(&file).unwrap();
    let output = invoke(&dir, &file);
    let report = accepted(&output);
    assert_eq!(report["expected_count"], 1);
    assert_eq!(report["required_count"], 1);
    assert_eq!(report["result_count"], 1);
    assert_eq!(report["missing_required"], 0);
    assert_eq!(report["skips"], 0);
    // Even a claimed measured+verified passing result cannot authenticate itself.
    assert_eq!(report["gate"], "indeterminate");
    assert_eq!(fs::read(&file).unwrap(), before);
}

#[test]
fn unknown_fields_at_each_depth_cannot_be_reported_or_interpreted() {
    let dir = TempDir::new().unwrap();
    for location in [
        "",
        "/adapter",
        "/context",
        "/expected/0",
        "/results/0",
        "/results/0/evidence",
    ] {
        let mut value = envelope();
        let object = value
            .pointer_mut(location)
            .unwrap()
            .as_object_mut()
            .unwrap();
        object.insert(
            MARKER.to_string(),
            json!({"private": MARKER, "command": ["not-a-real-executable"]}),
        );
        reject_value(&dir, &value);
    }
    // These field names must not be added to the contract as input-controlled
    // artifact references or command runners.
    for name in ["path", "url", "blob", "log", "command", "artifact"] {
        let mut value = envelope();
        value["results"][0]["evidence"][name] = json!(format!("../{MARKER}"));
        reject_value(&dir, &value);
    }
}

#[test]
fn invalid_path_like_adapter_and_case_ids_are_rejected_without_echo() {
    let dir = TempDir::new().unwrap();
    for invalid in [
        format!("../{MARKER}"),
        format!("{MARKER}/case"),
        format!("{MARKER}..case"),
        format!("{MARKER}."),
        format!("/tmp/{MARKER}"),
        format!("C:\\private\\{MARKER}"),
        format!("file:///{MARKER}"),
        format!("{MARKER}\ncase"),
    ] {
        let mut value = envelope();
        value["adapter"]["id"] = json!(invalid);
        reject_value(&dir, &value);
        let mut value = envelope();
        value["expected"][0]["id"] = json!(invalid);
        value["results"][0]["id"] = json!(invalid);
        reject_value(&dir, &value);
    }
}

#[test]
fn invalid_version_reason_and_digest_are_rejected_without_echo() {
    let dir = TempDir::new().unwrap();
    for (location, invalid) in [
        ("/adapter/version", format!("../{MARKER}")),
        ("/results/0/reason_code", MARKER.to_string()),
        ("/context/base_commit", MARKER.to_string()),
        ("/context/criteria_sha256", MARKER.to_string()),
        ("/context/input_sha256", MARKER.to_string()),
        ("/context/environment_sha256", MARKER.to_string()),
        ("/results/0/execution", MARKER.to_string()),
        ("/results/0/criterion", MARKER.to_string()),
        ("/results/0/evidence/origin", MARKER.to_string()),
        ("/results/0/evidence/validity", MARKER.to_string()),
    ] {
        let mut value = envelope();
        *value.pointer_mut(location).unwrap() = json!(invalid);
        reject_value(&dir, &value);
    }
}

#[test]
fn duplicate_known_object_keys_are_rejected_even_if_values_match() {
    let dir = TempDir::new().unwrap();
    let file = dir.path().join(format!("{MARKER}-duplicates.json"));
    let original = serde_json::to_string(&envelope()).unwrap();
    // Do not round-trip these malformed documents through serde_json::Value:
    // that would discard duplicate members before they reach the importer.
    for member in [
        "\"schema_version\":1".to_string(),
        format!("\"id\":\"{MARKER}-adapter\""),
        format!("\"id\":\"{MARKER}-case\""),
        format!("\"base_commit\":\"{COMMIT}\""),
        "\"origin\":\"measured\"".to_string(),
        "\"reason_code\":null".to_string(),
    ] {
        assert!(original.contains(&member));
        let twice = format!("{member},{member}");
        fs::write(&file, original.replacen(&member, &twice, 1)).unwrap();
        rejected(&invoke(&dir, &file));
    }
}

#[test]
fn ambiguous_repeated_case_ids_are_rejected() {
    let dir = TempDir::new().unwrap();
    for list in ["expected", "results"] {
        let mut value = envelope();
        let duplicate = value[list][0].clone();
        value[list].as_array_mut().unwrap().push(duplicate);
        reject_value(&dir, &value);
    }
}

#[test]
fn import_errors_do_not_echo_path_or_raw_input() {
    let dir = TempDir::new().unwrap();
    let file = dir.path().join(format!("{MARKER}-malformed.json"));
    fs::write(&file, format!("{{\"{MARKER}\":")).unwrap();
    let a = invoke(&dir, &file);
    rejected(&a);
    let missing = dir.path().join(format!("{MARKER}-missing.json"));
    let b = invoke(&dir, &missing);
    rejected(&b);
    let directory = dir.path().join(format!("{MARKER}-directory"));
    fs::create_dir(&directory).unwrap();
    let c = invoke(&dir, &directory);
    rejected(&c);
    // A different invalid field must not produce diagnostics derived from it.
    let mut value = envelope();
    value["adapter"]["id"] = json!(format!("../{MARKER}"));
    let invalid = fixture(&dir, &value);
    let d = invoke(&dir, &invalid);
    rejected(&d);
    // Import rejection is deliberately a uniform message, not a raw parser
    // or filesystem error. Any CLI usage error before import is out of scope.
    assert_eq!(a.stderr, b.stderr);
    assert_eq!(a.stderr, c.stderr);
    assert_eq!(a.stderr, d.stderr);
}

#[cfg(unix)]
#[test]
fn directly_supplied_symlink_input_is_rejected() {
    use std::os::unix::fs::symlink;
    let dir = TempDir::new().unwrap();
    let target = fixture(&dir, &envelope());
    let link = dir.path().join(format!("{MARKER}-link.json"));
    let before = fs::read(&target).unwrap();
    symlink(&target, &link).unwrap();
    rejected(&invoke(&dir, &link));
    assert_eq!(fs::read(&target).unwrap(), before);
}

#[test]
fn byte_limit_applies_to_otherwise_valid_json() {
    let dir = TempDir::new().unwrap();
    let file = dir.path().join(format!("{MARKER}-padded.json"));
    let mut bytes = serde_json::to_vec(&envelope()).unwrap();
    bytes.resize(BYTE_LIMIT, b' ');
    fs::write(&file, &bytes).unwrap();
    accepted(&invoke(&dir, &file));
    bytes.push(b' ');
    fs::write(&file, &bytes).unwrap();
    rejected(&invoke(&dir, &file));
    assert_eq!(fs::metadata(&file).unwrap().len(), BYTE_LIMIT as u64 + 1);
}

#[test]
fn case_count_limit_applies_to_unique_otherwise_valid_cases() {
    let dir = TempDir::new().unwrap();
    let mut value = envelope();
    let mut expected = Vec::new();
    let mut results = Vec::new();
    for n in 0..1001 {
        let id = format!("case-{n:04}");
        expected.push(json!({"id": id.clone(), "required": true}));
        results.push(json!({
            "id": id,
            "execution": "completed",
            "criterion": "pass",
            "evidence": {"origin": "reported", "validity": "unverified"},
            "reason_code": null
        }));
    }
    value["expected"] = json!(expected[..1000]);
    value["results"] = json!(results[..1000]);
    let file = fixture(&dir, &value);
    let report = accepted(&invoke(&dir, &file));
    assert_eq!(report["expected_count"], 1000);
    assert_eq!(report["result_count"], 1000);
    value["expected"] = json!(expected);
    value["results"] = json!(results);
    reject_value(&dir, &value);
}
