//! Explicit local verification of a trusted, committed candidate.
//!
//! This is not a sandbox. No model is called, no code is fetched, and no Git
//! history is modified by WakeQueue. The caller's trusted test command may
//! perform arbitrary actions under the local user's permissions.
use crate::model::{
    validate_model, validate_revision, Attempt, Evidence, EvidenceKind, Outcome, Task,
    SCHEMA_VERSION,
};
use crate::store;
use anyhow::{ensure, Context, Result};
use jiff::Timestamp;
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::fs;
use std::io::{Read, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

#[derive(Debug)]
struct ProcessResult {
    success: bool,
    exit_code: Option<i32>,
    timed_out: bool,
    launch_error_kind: Option<String>,
    duration_ms: u64,
}

#[derive(Serialize)]
struct VerificationEvidence<'a> {
    schema_version: u32,
    task_id: &'a str,
    model: &'a str,
    frozen_base_revision: &'a str,
    candidate_revision: &'a str,
    command_sha256: String,
    started_at: Timestamp,
    finished_at: Timestamp,
    outcome: Outcome,
    duration_ms: u64,
    exit_code: Option<i32>,
    timeout_seconds: u64,
    timed_out: bool,
    launch_error_kind: Option<String>,
    git_clean_before: bool,
    git_clean_after: Option<bool>,
    revision_unchanged: Option<bool>,
    stdout_stderr_captured: bool,
    interpretation: &'static str,
}

const IN_SCOPE_ENV: &[&str] = &[
    "PATH",
    "HOME",
    "USERPROFILE",
    "SystemRoot",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TMP",
    "TEMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    "CARGO_TARGET_DIR",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
];

fn scoped_env(command: &mut Command) {
    command.env_clear();
    for key in IN_SCOPE_ENV {
        if let Some(value) = std::env::var_os(key) {
            command.env(key, value);
        }
    }
}

fn git_command(cwd: &Path) -> Command {
    let mut command = Command::new("git");
    scoped_env(&mut command);
    command
        .args(["-c", "core.fsmonitor=false", "-C"])
        .arg(cwd)
        .stdin(Stdio::null())
        .stderr(Stdio::null());
    command
}

fn git_text(cwd: &Path, args: &[&str]) -> Result<String> {
    let output = git_command(cwd)
        .args(args)
        .output()
        .context("cannot invoke Git")?;
    ensure!(
        output.status.success(),
        "Git {} failed (exit {:?})",
        args.first().unwrap_or(&""),
        output.status.code()
    );
    String::from_utf8(output.stdout).context("Git output was not UTF-8")
}

fn head(cwd: &Path) -> Result<String> {
    let revision = git_text(cwd, &["rev-parse", "--verify", "HEAD"])?
        .trim()
        .to_owned();
    validate_revision(&revision)?;
    Ok(revision)
}

fn clean(cwd: &Path) -> Result<bool> {
    Ok(git_text(
        cwd,
        &[
            "status",
            "--porcelain=v1",
            "--untracked-files=normal",
            "--ignore-submodules=none",
        ],
    )?
    .is_empty())
}

fn validate_candidate(cwd: &Path, task: &Task) -> Result<String> {
    ensure!(cwd.is_dir(), "verification working directory must exist");
    let revision = head(cwd)?;
    ensure!(clean(cwd)?, "verification requires a clean Git worktree (including untracked, non-ignored files); commit changes or use an isolated checkout");
    // The base must be a commit, not merely an existing blob or a short ref.
    ensure!(
        git_text(cwd, &["cat-file", "-t", &task.base_revision])?.trim() == "commit",
        "frozen base is not a Git commit"
    );
    let status = git_command(cwd)
        .args([
            "merge-base",
            "--is-ancestor",
            &task.base_revision,
            &revision,
        ])
        .stdout(Stdio::null())
        .status()
        .context("cannot check frozen base ancestry")?;
    ensure!(
        status.success(),
        "candidate revision does not descend from the frozen base (or history is incomplete)"
    );
    Ok(revision)
}

fn run_command(cwd: &Path, argv: &[String], timeout_seconds: u64) -> ProcessResult {
    let started = Instant::now();
    let duration_ms = || started.elapsed().as_millis().min(u64::MAX as u128) as u64;
    let mut command = Command::new(&argv[0]);
    scoped_env(&mut command);
    command
        .args(&argv[1..])
        .current_dir(cwd)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(error) => {
            return ProcessResult {
                success: false,
                exit_code: None,
                timed_out: false,
                launch_error_kind: Some(format!("{:?}", error.kind())),
                duration_ms: duration_ms(),
            }
        }
    };
    let timeout = Duration::from_secs(timeout_seconds);
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                return ProcessResult {
                    success: status.success(),
                    exit_code: status.code(),
                    timed_out: false,
                    launch_error_kind: None,
                    duration_ms: duration_ms(),
                }
            }
            Ok(None) if started.elapsed() < timeout => thread::sleep(Duration::from_millis(20)),
            result => {
                let timed_out = matches!(result, Ok(None));
                // On Unix, best-effort kill of the process group created for the
                // command; on other platforms terminate the direct child only.
                #[cfg(unix)]
                {
                    if let Ok(pid) = i32::try_from(child.id()) {
                        // SAFETY: pid identifies the child process group we created.
                        unsafe {
                            libc::kill(-pid, libc::SIGKILL);
                        }
                    }
                }
                let _ = child.kill();
                let status = child.wait().ok();
                return ProcessResult {
                    success: false,
                    exit_code: status.and_then(|s| s.code()),
                    timed_out,
                    launch_error_kind: if let Err(e) = result {
                        Some(format!("wait:{:?}", e.kind()))
                    } else {
                        None
                    },
                    duration_ms: duration_ms(),
                };
            }
        }
    }
}

fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn prepare_evidence(queue_path: &Path) -> Result<tempfile::NamedTempFile> {
    let parent = queue_path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let directory = parent.join("evidence");
    fs::create_dir_all(&directory).context("cannot create local evidence directory")?;
    ensure!(
        fs::symlink_metadata(&directory)?.file_type().is_dir(),
        "evidence directory must be a real directory, not a symlink"
    );
    tempfile::Builder::new()
        .prefix("verify-")
        .suffix(".json")
        .tempfile_in(&directory)
        .context("cannot allocate local verification receipt")
}

fn save_evidence(queue_path: &Path, evidence: &VerificationEvidence<'_>) -> Result<Evidence> {
    let mut file = prepare_evidence(queue_path)?;
    let bytes = store::json_bytes(evidence)?;
    file.write_all(&bytes)
        .context("cannot write local verification evidence")?;
    file.as_file()
        .sync_all()
        .context("cannot sync local verification evidence")?;
    let path = file.path();
    let metadata =
        fs::symlink_metadata(path).context("receipt path disappeared during verification")?;
    ensure!(
        metadata.file_type().is_file() && metadata.len() == bytes.len() as u64,
        "receipt path changed during verification"
    );
    let mut stored = Vec::new();
    fs::File::open(path)?
        .take(bytes.len() as u64 + 1)
        .read_to_end(&mut stored)?;
    ensure!(
        stored == bytes,
        "receipt content changed during verification"
    );
    let (_file, path) = file
        .keep()
        .context("cannot keep local verification evidence")?;
    let filename = path
        .file_name()
        .and_then(|p| p.to_str())
        .context("invalid evidence filename")?;
    Ok(Evidence {
        name: "Local command verification metadata".into(),
        sha256: Some(digest(&bytes)),
        location: Some(format!("evidence/{filename}")),
    })
}

/// Runs a command only after the caller explicitly provides a trusted executable,
/// a clean Git checkout containing the frozen base, and a bounded timeout.
/// Passing a command is not approval or proof of all task criteria.
pub fn verify(
    queue_path: &Path,
    task_id: &str,
    model: &str,
    cwd: &Path,
    timeout_seconds: Option<u64>,
    argv: &[String],
) -> Result<Attempt> {
    validate_model(model)?;
    ensure!(
        !argv.is_empty() && !argv[0].trim().is_empty(),
        "a trusted command is required"
    );
    ensure!(
        argv.len() <= 256 && argv.iter().map(String::len).sum::<usize>() <= 65_536,
        "command arguments exceed verification limit"
    );
    let queue = store::load(queue_path)?;
    let task = queue.get(task_id)?.task.clone();
    ensure!(
        queue.get(task_id)?.attempts.len() < crate::model::MAX_ATTEMPTS,
        "task attempt limit reached"
    );
    let seconds = timeout_seconds.unwrap_or(task.budget.max_runtime_seconds);
    ensure!(
        (1..=task.budget.max_runtime_seconds).contains(&seconds),
        "timeout must be positive and no greater than the task runtime budget"
    );
    store::check_writer_lock(queue_path)?;
    let candidate = validate_candidate(cwd, &task)?;
    // Check directory type and write permission before running. Remove the
    // temporary file now so it cannot itself dirty the candidate checkout.
    drop(
        prepare_evidence(queue_path)
            .context("receipt preflight failed; no verification command was started")?,
    );
    // Do not hold a queue writer lock across a potentially lengthy external command.
    // A concurrent change after this preflight is handled by preserving the receipt.
    store::check_writer_lock(queue_path)?;
    let started_at = Timestamp::now();
    let process = run_command(cwd, argv, seconds);
    let finished_at = Timestamp::now();
    let after_clean = clean(cwd).ok();
    let revision_unchanged = head(cwd).ok().map(|revision| revision == candidate);
    let stable = after_clean == Some(true) && revision_unchanged == Some(true);
    let (outcome, summary) = if process.timed_out {
        (Outcome::Error, "Local command exceeded the configured timeout; process termination is best-effort and not an isolation guarantee.")
    } else if process.launch_error_kind.is_some() {
        (
            Outcome::Error,
            "Local command could not be started or monitored; no pass was inferred.",
        )
    } else if !stable {
        (Outcome::Inconclusive, "Local command completed, but the worktree or committed revision changed or could not be rechecked. Review manually.")
    } else if process.success {
        (Outcome::Passed, "Explicit local command exited successfully; this measures only that command, not independent satisfaction of all task criteria.")
    } else {
        (
            Outcome::Failed,
            "Explicit local command exited unsuccessfully.",
        )
    };
    let evidence = VerificationEvidence {
        schema_version: SCHEMA_VERSION,
        task_id,
        model,
        frozen_base_revision: &task.base_revision,
        candidate_revision: &candidate,
        command_sha256: digest(&serde_json::to_vec(argv)?),
        started_at,
        finished_at,
        outcome,
        duration_ms: process.duration_ms,
        exit_code: process.exit_code,
        timeout_seconds: seconds,
        timed_out: process.timed_out,
        launch_error_kind: process.launch_error_kind,
        git_clean_before: true,
        git_clean_after: after_clean,
        revision_unchanged,
        stdout_stderr_captured: false,
        interpretation: summary,
    };
    let reference = save_evidence(queue_path, &evidence)
        .context("verification command was already attempted and may have run; its receipt could not be saved. Review the command and local state before any retry")?;
    let receipt_path = queue_path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."))
        .join(
            reference
                .location
                .as_deref()
                .context("missing receipt path")?,
        );
    let attempt = Attempt {
        model: model.into(),
        recorded_at: finished_at,
        outcome,
        evidence_kind: EvidenceKind::Measured,
        duration_ms: process.duration_ms,
        cost_micros: None,
        tokens: None,
        summary: summary.into(),
        evidence: vec![reference],
        candidate_revision: Some(candidate),
    };
    store::mutate(queue_path, |current| {
        ensure!(
            current.get(task_id)?.task == task,
            "task changed during verification; evidence preserved separately"
        );
        current.record(task_id, attempt.clone(), false)
    }).with_context(|| format!(
        "verification command was already attempted and may have run; queue update failed. Receipt preserved at {}. Review it and resolve the queue conflict before any retry",
        receipt_path.display()
    ))?;
    Ok(attempt)
}
