use serde_json::{json, Value};
use std::fs;
use std::process::Command;

fn invoke(path: &std::path::Path, dir: &std::path::Path) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .arg("budget-simulation")
        .arg("--input")
        .arg(path)
        .current_dir(dir)
        .output()
        .unwrap()
}

#[test]
fn unknown_consumption_locks_admission_without_modifying_input() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("budget.json");
    let bytes = serde_json::to_vec(&json!({
        "schema_version":1,
        "total_cap":{"tokens":100,"usd_micros":100,"runtime_ms":100},
        "per_attempt_cap":{"tokens":100,"usd_micros":100,"runtime_ms":100},
        "events":[
            {"event_id":"private-first","attempt_id":"private-attempt","kind":"reserve","amount":{"tokens":40,"usd_micros":30,"runtime_ms":20}},
            {"event_id":"private-second","attempt_id":"private-attempt","kind":"settle","amount":{"tokens":null,"usd_micros":20,"runtime_ms":10}},
            {"event_id":"private-third","attempt_id":"private-other","kind":"reserve","amount":{"tokens":1,"usd_micros":1,"runtime_ms":1}}
        ]
    })).unwrap();
    fs::write(&input, &bytes).unwrap();
    let out = invoke(&input, temp.path());
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(!text.contains("private-"));
    let report: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(report["counts"]["reservations_accepted"], 1);
    assert_eq!(report["counts"]["reservations_denied"], 1);
    assert_eq!(
        report["known_spent"],
        json!({"tokens":0,"usd_micros":20,"runtime_ms":10})
    );
    assert_eq!(
        report["unresolved_holds"],
        json!({"tokens":40,"usd_micros":0,"runtime_ms":0})
    );
    assert_eq!(report["remaining_declared_capacity"], Value::Null);
    assert_eq!(report["admission_locked"], true);
    assert_eq!(report["gate"], "indeterminate");
    assert_eq!(report["verification"], "unverified_import");
    assert_eq!(fs::read(&input).unwrap(), bytes);
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 1);
}

#[test]
fn invalid_budget_input_has_fixed_error() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("private-marker.json");
    fs::write(&input, b"{\"private-marker\":true}").unwrap();
    let out = invoke(&input, temp.path());
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert_eq!(
        String::from_utf8(out.stderr).unwrap(),
        "Error: invalid or unreadable budget manifest\n"
    );
}
