use anyhow::{ensure, Context, Result};
use clap::{Parser, Subcommand};
use jiff::{civil::Date, tz::TimeZone, Timestamp};
use std::io::{self, Write};
use std::path::PathBuf;
use wakequeue::plan::{self, PlanReport, Status};
use wakequeue::{
    changes, comparison, decision,
    model::{Attempt, Outcome, Task, MAX_REPORT_BYTES},
    store, verifier,
};

#[derive(Parser)]
#[command(
    name = "wakequeue",
    version,
    about = "Decide when to revisit deferred software tasks, with evidence."
)]
struct Cli {
    /// Local queue JSON file.
    #[arg(long, global = true, default_value = ".wakequeue/queue.json")]
    queue: PathBuf,
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Show which open `- [ ]` items of a Markdown plan have new commits.
    Plan {
        /// Plan file, for example TODO.md.
        file: PathBuf,
        /// Repository to check; defaults to the one containing the plan.
        #[arg(long)]
        repo: Option<PathBuf>,
        /// Compare every item with this revision instead of the commit that wrote it.
        #[arg(long)]
        since: Option<String>,
        #[arg(long)]
        json: bool,
    },
    /// Create an empty local queue; refuses to overwrite an existing file.
    Init,
    /// Freeze a task from a validated JSON file.
    Add {
        #[arg(long)]
        file: PathBuf,
    },
    /// Show stored tasks, or the full queue JSON.
    List {
        #[arg(long)]
        json: bool,
    },
    /// Record external reported or explicitly demo evidence for a task.
    Record {
        task_id: String,
        #[arg(long)]
        file: PathBuf,
    },
    /// Explain whether each task is eligible for review or retry.
    Wake {
        #[arg(long)]
        model: String,
        #[arg(long, value_parser = parse_date_arg)]
        date: Option<Date>,
        /// Check each task's `paths` for committed changes since its base revision.
        #[arg(long, conflicts_with = "json")]
        repo: Option<PathBuf>,
        #[arg(long)]
        json: bool,
    },
    /// Generate a deterministic, read-only report.
    Report {
        #[arg(long)]
        model: String,
        #[arg(long, value_parser = parse_date_arg)]
        date: Option<Date>,
        /// Limit the report to one task, with explicit scope in the report.
        #[arg(long)]
        task: Option<String>,
        /// Write JSON to this path instead of standard output.
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Compare latest recorded observations for two exact model IDs.
    Compare {
        #[arg(long)]
        baseline: String,
        #[arg(long)]
        candidate: String,
        #[arg(long, value_parser = parse_date_arg)]
        date: Option<Date>,
        /// Include explicitly illustrative task fixtures.
        #[arg(long)]
        include_demo: bool,
        #[arg(long)]
        json: bool,
    },
    /// Execute an explicit, trusted local test command (NOT a sandbox).
    Verify {
        task_id: String,
        #[arg(long)]
        model: String,
        /// Confirm that you trust the checkout and the command to run.
        #[arg(long)]
        trusted: bool,
        /// Clean committed Git checkout containing the frozen base revision.
        #[arg(long)]
        cwd: PathBuf,
        /// Maximum command runtime, no greater than the task budget.
        #[arg(long)]
        timeout_seconds: Option<u64>,
        /// Emit the recorded attempt JSON.
        #[arg(long)]
        json: bool,
        /// Explicit executable and arguments after "--"; no implicit shell.
        #[arg(last = true, required = true, num_args = 1..)]
        command: Vec<String>,
    },
}

fn stdout(bytes: &[u8]) -> Result<()> {
    io::stdout()
        .lock()
        .write_all(bytes)
        .context("cannot write output")
}

fn parse_date_arg(value: &str) -> std::result::Result<Date, String> {
    wakequeue::model::parse_date(value).map_err(|error| error.to_string())
}

/// Make a file name safe for one terminal line: control characters are escaped.
fn display_path(path: &str) -> String {
    path.chars()
        .map(|c| {
            if c.is_control() {
                format!("\\u{{{:x}}}", c as u32)
            } else {
                c.to_string()
            }
        })
        .collect()
}

fn print_plan(report: &PlanReport) {
    let groups = [
        (Status::Changed, "changed", "Changed since written"),
        (Status::Unchanged, "unchanged", "Unchanged"),
        (
            Status::Uncommitted,
            "not committed yet",
            "Not committed yet",
        ),
        (Status::NoFiles, "without files", "No tracked file named"),
    ];
    let of = |status| {
        report
            .items
            .iter()
            .filter(move |item| item.status == status)
    };
    let counts: Vec<String> = groups
        .iter()
        .filter_map(|(status, label, _)| {
            let count = of(*status).count();
            (count > 0).then(|| format!("{count} {label}"))
        })
        .collect();
    let total = report.items.len();
    let noun = if total == 1 { "item" } else { "items" };
    let detail = if counts.is_empty() {
        String::new()
    } else {
        format!(": {}", counts.join(", "))
    };
    println!(
        "{}: {total} open {noun}{detail}",
        display_path(&report.plan)
    );
    for (status, _, heading) in groups {
        if of(status).next().is_none() {
            continue;
        }
        println!("\n{heading}");
        for item in of(status) {
            let mut text: String = item.text.chars().take(100).collect();
            if text.len() < item.text.len() {
                text.push_str("...");
            }
            println!("  line {:<4} {}", item.line, display_path(&text));
            if let (Status::Changed, Some(latest)) = (item.status, &item.latest) {
                let noun = if item.commits == 1 {
                    "commit"
                } else {
                    "commits"
                };
                println!(
                    "            {} {noun}, latest {} {} {}",
                    item.commits,
                    latest.date,
                    latest.id,
                    display_path(&latest.subject)
                );
            }
            for name in &item.ambiguous {
                println!(
                    "            {} matches several files; add its directory",
                    display_path(name)
                );
            }
        }
    }
}

/// One indented line describing committed changes for a task's listed paths.
/// Returns the line and whether the check failed.
fn change_line(repo: &std::path::Path, task: &Task) -> (String, bool) {
    if task.paths.is_empty() {
        return ("  no paths listed".to_string(), false);
    }
    match changes::changed_paths(repo, &task.base_revision, &task.paths) {
        Ok(files) if files.is_empty() => {
            ("  no committed changes in listed paths".to_string(), false)
        }
        Ok(files) => {
            let names: Vec<String> = files.iter().map(|f| display_path(f)).collect();
            (
                format!(
                    "  changed since {}: {}",
                    display_path(&task.base_revision),
                    names.join(", ")
                ),
                false,
            )
        }
        Err(error) => {
            let reason = display_path(&format!("{error:#}"));
            (format!("  change check failed: {reason}"), true)
        }
    }
}

fn date_or_today(date: Option<Date>) -> Date {
    date.unwrap_or_else(|| Timestamp::now().to_zoned(TimeZone::UTC).date())
}

fn execute(cli: Cli) -> Result<i32> {
    let queue_path = cli.queue;
    let mut exit_code = 0;
    match cli.command {
        Commands::Init => {
            store::init(&queue_path)?;
            println!("Initialized {}", queue_path.display());
        }
        Commands::Add { file } => {
            let task: Task = store::read_json(&file)?;
            let id = task.id.clone();
            store::mutate(&queue_path, |queue| queue.add(task))?;
            println!("Frozen task {id}");
        }
        Commands::List { json } => {
            let queue = store::load(&queue_path)?;
            if json {
                stdout(&store::json_bytes(&queue)?)?;
            } else if queue.tasks.is_empty() {
                println!("No tasks in queue.");
            } else {
                for entry in queue.tasks {
                    println!(
                        "{} [{}{}] {} | review {} | {} attempt(s)",
                        entry.task.id,
                        entry.task.risk.label(),
                        if entry.task.demo { ", demo" } else { "" },
                        entry.task.title,
                        entry.task.review_on,
                        entry.attempts.len()
                    );
                }
            }
        }
        Commands::Record { task_id, file } => {
            let attempt: Attempt = store::read_json(&file)?;
            let model = attempt.model.clone();
            store::mutate(&queue_path, |queue| queue.record(&task_id, attempt, true))?;
            println!("Recorded evidence for {task_id} ({model})");
        }
        Commands::Plan {
            file,
            repo,
            since,
            json,
        } => {
            let repo = repo.unwrap_or_else(|| match file.parent() {
                Some(parent) if !parent.as_os_str().is_empty() => parent.to_path_buf(),
                _ => PathBuf::from("."),
            });
            let report = plan::check_plan(&repo, &file, since.as_deref())?;
            if json {
                stdout(&store::json_bytes_with_limit(&report, MAX_REPORT_BYTES)?)?;
            } else {
                print_plan(&report);
            }
        }
        Commands::Wake {
            model,
            date,
            repo,
            json,
        } => {
            let queue = store::load(&queue_path)?;
            let report = decision::report(&queue, &model, date_or_today(date))?;
            if json {
                stdout(&store::json_bytes_with_limit(&report, MAX_REPORT_BYTES)?)?;
            } else {
                println!(
                    "Candidate: {} | Review date: {}",
                    report.generated_for.model, report.generated_for.date
                );
                println!(
                    "{} tasks: {} ready, {} retry, {} waiting, {} blocked, {} review, {} due",
                    report.summary.total,
                    report.summary.ready,
                    report.summary.retry,
                    report.summary.waiting,
                    report.summary.blocked,
                    report.summary.review,
                    report.summary.due
                );
                for entry in report.tasks {
                    println!(
                        "{} [{}{}] {} — {}",
                        entry.task.id,
                        entry.decision.status.label(),
                        if entry.task.demo { ", demo" } else { "" },
                        entry.task.title,
                        entry.decision.reason
                    );
                    if let Some(repo) = repo.as_deref() {
                        let (line, failed) = change_line(repo, &entry.task);
                        println!("{line}");
                        if failed {
                            exit_code = 1;
                        }
                    }
                }
            }
        }
        Commands::Report {
            model,
            date,
            task,
            out,
        } => {
            let queue = store::load(&queue_path)?;
            let report =
                decision::report_selected(&queue, &model, date_or_today(date), task.as_deref())?;
            let bytes = store::json_bytes_with_limit(&report, MAX_REPORT_BYTES)
                .context("report exceeds output size limit; use --task ID for a narrower export")?;
            if let Some(path) = out {
                store::reject_queue_output(&queue_path, &path)?;
                store::write_atomic_with_limit(&path, &bytes, MAX_REPORT_BYTES)?;
                eprintln!("Report written to {}", path.display());
            } else {
                stdout(&bytes)?;
            }
        }
        Commands::Compare {
            baseline,
            candidate,
            date,
            include_demo,
            json,
        } => {
            let queue = store::load(&queue_path)?;
            let snapshot = comparison::compare(
                &queue,
                &baseline,
                &candidate,
                date_or_today(date),
                include_demo,
            )?;
            if json {
                stdout(&store::json_bytes_with_limit(&snapshot, MAX_REPORT_BYTES)?)?;
            } else {
                println!(
                    "Baseline: {} | Candidate: {} | Date: {}",
                    baseline, candidate, snapshot.generated_for.date
                );
                let summary = snapshot.summary;
                println!(
                    "{} included of {} tasks | {} paired | {} missing | {} demo excluded",
                    summary.included_tasks,
                    summary.total_tasks,
                    summary.pairs,
                    summary.missing,
                    summary.excluded_demo
                );
                println!("Baseline failed/candidate passed: {} | baseline passed/candidate failed: {} | both passed: {} | both failed: {} | unresolved: {} | mixed evidence: {}",
                    summary.pass_after_fail, summary.fail_after_pass, summary.both_passed, summary.both_failed, summary.unresolved, summary.mixed_evidence);
                for entry in snapshot.tasks {
                    println!(
                        "{} [{}{}] {}",
                        entry.task_id,
                        entry.classification.label(),
                        if entry.demo { ", demo" } else { "" },
                        entry.title
                    );
                }
                println!("{}", snapshot.interpretation);
            }
        }
        Commands::Verify {
            task_id,
            model,
            trusted,
            cwd,
            timeout_seconds,
            json,
            command,
        } => {
            ensure!(trusted, "verify refuses to run without --trusted; use only a trusted local checkout and command");
            let attempt = verifier::verify(
                &queue_path,
                &task_id,
                &model,
                &cwd,
                timeout_seconds,
                &command,
            )?;
            if json {
                stdout(&store::json_bytes(&attempt)?)?;
            } else {
                println!("Recorded verification for {task_id}: {:?}", attempt.outcome);
                println!("{}", attempt.summary);
                for reference in &attempt.evidence {
                    println!(
                        "Evidence: {}",
                        reference.location.as_deref().unwrap_or("(no location)")
                    );
                }
            }
            return Ok(if attempt.outcome == Outcome::Passed {
                0
            } else {
                2
            });
        }
    }
    Ok(exit_code)
}

fn main() {
    let cli = Cli::parse();
    match execute(cli) {
        Ok(code) if code != 0 => std::process::exit(code),
        Ok(_) => {}
        Err(error) => {
            eprintln!("Error: {error:#}");
            std::process::exit(1);
        }
    }
}
