use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
};
use tempfile::TempDir;

fn binary() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_wakequeue"))
}
fn run(queue: &Path, args: &[&str]) -> Output {
    Command::new(binary())
        .arg("--queue")
        .arg(queue)
        .args(args)
        .output()
        .unwrap()
}
fn success(output: Output) -> Output {
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    output
}
fn json(output: Output) -> Value {
    serde_json::from_slice(&output.stdout).unwrap()
}
fn path_str(path: &Path) -> &str {
    path.to_str().unwrap()
}
fn fixture(name: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("examples")
        .join(name)
}
fn setup(dir: &TempDir) -> PathBuf {
    let queue = dir.path().join("state").join("queue.json");
    success(run(&queue, &["init"]));
    queue
}

#[test]
fn complete_cli_journey_exports_stable_read_only_report() {
    let dir = TempDir::new().unwrap();
    let queue = setup(&dir);
    let task = fixture("task.json");
    let attempt = fixture("attempt.json");
    success(run(&queue, &["add", "--file", path_str(&task)]));
    success(run(
        &queue,
        &["record", "retry-parser", "--file", path_str(&attempt)],
    ));
    let before = fs::read(&queue).unwrap();
    let result = json(success(run(
        &queue,
        &[
            "wake",
            "--model",
            "demo-model-v2",
            "--date",
            "2026-12-31",
            "--json",
        ],
    )));
    assert_eq!(result["tasks"][0]["decision"]["status"], "retry");
    let report = success(run(
        &queue,
        &["report", "--model", "demo-model-v2", "--date", "2026-12-31"],
    ));
    let out = dir.path().join("report.json");
    success(run(
        &queue,
        &[
            "report",
            "--model",
            "demo-model-v2",
            "--date",
            "2026-12-31",
            "--out",
            path_str(&out),
        ],
    ));
    assert_eq!(report.stdout, fs::read(&out).unwrap());
    assert_eq!(
        result,
        serde_json::from_slice::<Value>(&report.stdout).unwrap()
    );
    assert_eq!(before, fs::read(&queue).unwrap());
    assert_eq!(
        json(success(run(&queue, &["list", "--json"])))["tasks"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
}

#[test]
fn duplicate_init_task_and_attempt_refuse_without_mutation() {
    let dir = TempDir::new().unwrap();
    let queue = setup(&dir);
    let fixture_task = fixture("task.json");
    let fixture_attempt = fixture("attempt.json");
    let before = fs::read(&queue).unwrap();
    assert!(!run(&queue, &["init"]).status.success());
    assert_eq!(before, fs::read(&queue).unwrap());
    success(run(&queue, &["add", "--file", path_str(&fixture_task)]));
    success(run(
        &queue,
        &[
            "record",
            "retry-parser",
            "--file",
            path_str(&fixture_attempt),
        ],
    ));
    let before = fs::read(&queue).unwrap();
    assert!(!run(&queue, &["add", "--file", path_str(&fixture_task)])
        .status
        .success());
    assert!(!run(
        &queue,
        &[
            "record",
            "retry-parser",
            "--file",
            path_str(&fixture_attempt)
        ]
    )
    .status
    .success());
    assert_eq!(before, fs::read(&queue).unwrap());
}

#[test]
fn stale_lock_and_report_output_alias_preserve_queue() {
    let dir = TempDir::new().unwrap();
    let queue = setup(&dir);
    let lock = queue.with_file_name("queue.json.lock");
    fs::write(&lock, "pid=123").unwrap();
    let task = fixture("task.json");
    let before = fs::read(&queue).unwrap();
    assert!(!run(&queue, &["add", "--file", path_str(&task)])
        .status
        .success());
    assert_eq!(before, fs::read(&queue).unwrap());
    fs::remove_file(lock).unwrap();
    let alias = queue.parent().unwrap().join(".").join("queue.json");
    assert!(!run(
        &queue,
        &[
            "report",
            "--model",
            "m",
            "--date",
            "2026-12-31",
            "--out",
            path_str(&alias)
        ]
    )
    .status
    .success());
    assert_eq!(before, fs::read(&queue).unwrap());
}

#[test]
fn invalid_and_oversized_import_does_not_write_state() {
    let dir = TempDir::new().unwrap();
    let queue = setup(&dir);
    let path = dir.path().join("bad.json");
    fs::write(&path, "{missing:").unwrap();
    let before = fs::read(&queue).unwrap();
    assert!(!run(&queue, &["add", "--file", path_str(&path)])
        .status
        .success());
    fs::File::create(&path)
        .unwrap()
        .set_len(wakequeue::model::MAX_JSON_BYTES + 1)
        .unwrap();
    assert!(!run(&queue, &["add", "--file", path_str(&path)])
        .status
        .success());
    assert_eq!(before, fs::read(&queue).unwrap());
    let invalid_queue = dir.path().join("unsupported.json");
    fs::write(&invalid_queue, r#"{"schema_version":999,"tasks":[]}"#).unwrap();
    assert!(!run(&invalid_queue, &["report", "--model", "m"])
        .status
        .success());
}

#[cfg(unix)]
#[test]
fn symlink_inputs_and_output_targets_are_rejected() {
    use std::os::unix::fs::symlink;
    let dir = TempDir::new().unwrap();
    let queue = setup(&dir);
    let link = dir.path().join("link.json");
    symlink(fixture("task.json"), &link).unwrap();
    assert!(!run(&queue, &["add", "--file", path_str(&link)])
        .status
        .success());
    fs::remove_file(&link).unwrap();
    symlink(&queue, &link).unwrap();
    let before = fs::read(&queue).unwrap();
    assert!(!run(
        &queue,
        &["report", "--model", "m", "--out", path_str(&link)]
    )
    .status
    .success());
    assert_eq!(before, fs::read(&queue).unwrap());
}

fn git(repo: &Path, args: &[&str]) -> Output {
    success(
        Command::new("git")
            .arg("-C")
            .arg(repo)
            .args(args)
            .output()
            .unwrap(),
    )
}

fn repo_and_task(dir: &TempDir) -> (PathBuf, PathBuf, String) {
    let queue = setup(dir);
    let repo = dir.path().join("candidate");
    fs::create_dir(&repo).unwrap();
    git(&repo, &["init", "-q"]);
    fs::write(repo.join("tracked.txt"), "fixture\n").unwrap();
    git(&repo, &["add", "tracked.txt"]);
    git(
        &repo,
        &[
            "-c",
            "user.name=WakeQueue test",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "Fixture",
        ],
    );
    let revision = String::from_utf8(git(&repo, &["rev-parse", "HEAD"]).stdout)
        .unwrap()
        .trim()
        .to_string();
    let mut task: Value = serde_json::from_str(include_str!("../examples/task.json")).unwrap();
    task["base_revision"] = Value::String(revision.clone());
    task["demo"] = Value::Bool(false);
    let task_path = dir.path().join("task.json");
    fs::write(&task_path, serde_json::to_vec(&task).unwrap()).unwrap();
    success(run(&queue, &["add", "--file", path_str(&task_path)]));
    (queue, repo, revision)
}

fn verify(queue: &Path, repo: &Path, timeout: &str, trusted: bool, command: &[&str]) -> Output {
    let mut args = vec![
        "verify",
        "retry-parser",
        "--model",
        "fixture/local",
        "--cwd",
        path_str(repo),
        "--timeout-seconds",
        timeout,
        "--json",
    ];
    if trusted {
        args.push("--trusted");
    }
    args.push("--");
    args.extend_from_slice(command);
    run(queue, &args)
}

#[test]
fn explicit_verification_records_actual_candidate_and_metadata_hash() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, base_revision) = repo_and_task(&dir);
    // A committed descendant is also acceptable, but a dirty working tree is not.
    fs::write(repo.join("tracked.txt"), "candidate fixture\n").unwrap();
    git(&repo, &["add", "tracked.txt"]);
    git(
        &repo,
        &[
            "-c",
            "user.name=WakeQueue test",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "Candidate",
        ],
    );
    let revision = String::from_utf8(git(&repo, &["rev-parse", "HEAD"]).stdout)
        .unwrap()
        .trim()
        .to_string();
    assert_ne!(base_revision, revision);
    let attempt = json(success(verify(
        &queue,
        &repo,
        "5",
        true,
        &["git", "--version"],
    )));
    assert_eq!(attempt["outcome"], "passed");
    assert_eq!(attempt["evidence_kind"], "measured");
    assert_eq!(attempt["candidate_revision"], revision);
    assert_eq!(attempt["cost_micros"], Value::Null);
    let reference = &attempt["evidence"][0];
    let path = queue
        .parent()
        .unwrap()
        .join(reference["location"].as_str().unwrap());
    let bytes = fs::read(path).unwrap();
    assert_eq!(reference["sha256"], format!("{:x}", Sha256::digest(&bytes)));
    let evidence: Value = serde_json::from_slice(&bytes).unwrap();
    assert_eq!(evidence["candidate_revision"], revision);
    assert_eq!(evidence["frozen_base_revision"], base_revision);
    assert_eq!(evidence["exit_code"], 0);
    assert_eq!(evidence["stdout_stderr_captured"], false);
    assert_eq!(evidence["git_clean_after"], true);
    let saved = json(success(run(&queue, &["list", "--json"])));
    assert_eq!(saved["tasks"][0]["attempts"].as_array().unwrap().len(), 1);
}

#[test]
fn verification_without_consent_dirty_tree_or_budget_does_not_run() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, _) = repo_and_task(&dir);
    let before = fs::read(&queue).unwrap();
    assert!(!verify(&queue, &repo, "5", false, &["git", "--version"])
        .status
        .success());
    assert!(!verify(&queue, &repo, "121", true, &["git", "--version"])
        .status
        .success());
    fs::write(repo.join("tracked.txt"), "dirty").unwrap();
    assert!(!verify(&queue, &repo, "5", true, &["git", "--version"])
        .status
        .success());
    assert_eq!(before, fs::read(&queue).unwrap());
}

#[test]
fn recorded_failure_is_not_cli_success() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, _) = repo_and_task(&dir);
    let output = verify(
        &queue,
        &repo,
        "5",
        true,
        &["git", "show", "--invalid-wakequeue-test-option"],
    );
    assert_eq!(output.status.code(), Some(2));
    let attempt = json(output);
    assert_eq!(attempt["outcome"], "failed");
    assert_eq!(
        json(success(run(&queue, &["list", "--json"])))["tasks"][0]["attempts"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
}

#[cfg(unix)]
#[test]
fn timeout_and_changed_worktree_are_recorded_with_nonpass_status() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, _) = repo_and_task(&dir);
    let output = verify(&queue, &repo, "1", true, &["sh", "-c", "sleep 5"]);
    assert_eq!(output.status.code(), Some(2));
    let attempt = json(output);
    assert_eq!(attempt["outcome"], "error");
    assert!(attempt["summary"].as_str().unwrap().contains("timeout"));
    let output = verify(
        &queue,
        &repo,
        "5",
        true,
        &["sh", "-c", "printf dirty > tracked.txt"],
    );
    assert_eq!(output.status.code(), Some(2));
    assert_eq!(json(output)["outcome"], "inconclusive");
}

#[test]
fn compare_cli_is_read_only_and_keeps_demo_explicit() {
    let queue = fixture("demo/queue.json");
    let before = fs::read(&queue).unwrap();
    let output = json(success(run(
        &queue,
        &[
            "compare",
            "--baseline",
            "demo-model-v1",
            "--candidate",
            "demo-model-v2",
            "--date",
            "2026-12-31",
            "--include-demo",
            "--json",
        ],
    )));
    assert_eq!(output["summary"]["pairs"], 2);
    assert_eq!(output["summary"]["pass_after_fail"], 1);
    assert_eq!(output["summary"]["included_demo"], 7);
    assert_eq!(before, fs::read(&queue).unwrap());
    let output = json(success(run(
        &queue,
        &[
            "compare",
            "--baseline",
            "demo-model-v1",
            "--candidate",
            "demo-model-v2",
            "--date",
            "2026-12-31",
            "--json",
        ],
    )));
    assert_eq!(output["summary"]["excluded_demo"], 7);
    assert_eq!(output["summary"]["included_tasks"], 0);
}

#[test]
fn targeted_export_of_large_queue_has_explicit_scope_and_no_writes() {
    let dir = TempDir::new().unwrap();
    let queue = dir.path().join("large.json");
    let template: Value = serde_json::from_str(include_str!("../examples/task.json")).unwrap();
    let entries: Vec<Value> = (0..10_000)
        .map(|index| {
            let mut task = template.clone();
            task["id"] = Value::String(format!("task-{index:05}"));
            task["description"] = Value::String("x".repeat(2700));
            serde_json::json!({"task": task, "attempts":[]})
        })
        .collect();
    let bytes =
        serde_json::to_vec(&serde_json::json!({"schema_version":1,"tasks":entries})).unwrap();
    assert!(bytes.len() as u64 > 30_000_000);
    assert!(bytes.len() as u64 <= wakequeue::model::MAX_JSON_BYTES);
    fs::write(&queue, &bytes).unwrap();
    let full = json(success(run(
        &queue,
        &["report", "--model", "m", "--date", "2026-12-31"],
    )));
    assert_eq!(full["summary"]["total"], 10_000);
    let selected = json(success(run(
        &queue,
        &[
            "report",
            "--model",
            "m",
            "--date",
            "2026-12-31",
            "--task",
            "task-00042",
        ],
    )));
    assert_eq!(selected["generated_for"]["task_id"], "task-00042");
    assert_eq!(selected["summary"]["total"], 1);
    assert_eq!(selected["tasks"][0]["task"]["id"], "task-00042");
    assert!(
        !run(&queue, &["report", "--model", "m", "--task", "unknown"])
            .status
            .success()
    );
    assert_eq!(fs::read(&queue).unwrap(), bytes);
}

#[test]
fn report_rejects_non_calendar_day_date() {
    let queue = fixture("demo/queue.json");
    for value in ["2026-12-31T01:00:00", "20261231", "2026-02-30"] {
        assert!(!run(&queue, &["report", "--model", "m", "--date", value])
            .status
            .success());
    }
}

#[cfg(unix)]
#[test]
fn obvious_queue_lock_and_unusable_evidence_directory_prevent_command_execution() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, _) = repo_and_task(&dir);
    let lock = queue.with_file_name("queue.json.lock");
    let marker = dir.path().join("marker");
    fs::write(&lock, "writer active").unwrap();
    let output = verify(
        &queue,
        &repo,
        "5",
        true,
        &["sh", "-c", "touch \"$1\"", "fixture", path_str(&marker)],
    );
    assert!(!output.status.success());
    assert!(!marker.exists());
    assert!(String::from_utf8_lossy(&output.stderr).contains("No verification command was started"));
    fs::remove_file(lock).unwrap();

    let evidence = queue.with_file_name("evidence");
    fs::write(&evidence, "not a directory").unwrap();
    let output = verify(
        &queue,
        &repo,
        "5",
        true,
        &["sh", "-c", "touch \"$1\"", "fixture", path_str(&marker)],
    );
    assert!(!output.status.success());
    assert!(!marker.exists());
    assert!(String::from_utf8_lossy(&output.stderr).contains("no verification command was started"));
}

#[cfg(unix)]
#[test]
fn post_execution_writer_conflict_preserves_receipt_and_warns_before_retry() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, _) = repo_and_task(&dir);
    let lock = queue.with_file_name("queue.json.lock");
    let before = fs::read(&queue).unwrap();
    let output = verify(
        &queue,
        &repo,
        "5",
        true,
        &["sh", "-c", "touch \"$1\"", "fixture", path_str(&lock)],
    );
    assert!(!output.status.success());
    assert!(lock.exists());
    let error = String::from_utf8_lossy(&output.stderr);
    assert!(
        error.contains("already attempted")
            && error.contains("Receipt preserved at")
            && error.contains("before any retry")
    );
    let evidence = queue.with_file_name("evidence");
    let files: Vec<_> = fs::read_dir(evidence)
        .unwrap()
        .map(|entry| entry.unwrap().path())
        .collect();
    assert_eq!(files.len(), 1);
    assert!(error.contains(path_str(&files[0])));
    let proof: Value = serde_json::from_slice(&fs::read(&files[0]).unwrap()).unwrap();
    assert_eq!(proof["outcome"], "passed");
    assert_eq!(fs::read(&queue).unwrap(), before);
}

#[cfg(unix)]
#[test]
fn post_execution_receipt_failure_warns_before_retry() {
    let dir = TempDir::new().unwrap();
    let (queue, repo, _) = repo_and_task(&dir);
    let evidence = queue.with_file_name("evidence");
    let before = fs::read(&queue).unwrap();
    // Trusted fixture command makes the evidence directory unavailable after preflight.
    let output = verify(
        &queue,
        &repo,
        "5",
        true,
        &[
            "sh",
            "-c",
            "rmdir \"$1\" && touch \"$1\"",
            "fixture",
            path_str(&evidence),
        ],
    );
    assert!(!output.status.success());
    assert!(evidence.is_file());
    let error = String::from_utf8_lossy(&output.stderr);
    assert!(
        error.contains("already attempted")
            && error.contains("receipt could not be saved")
            && error.contains("before any retry")
    );
    assert_eq!(fs::read(&queue).unwrap(), before);
}
