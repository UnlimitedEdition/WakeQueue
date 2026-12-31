use anyhow::{ensure, Context, Result};
use clap::{Parser, Subcommand};
use jiff::{civil::Date, tz::TimeZone, Timestamp};
use std::io::{self, Write};
use std::path::PathBuf;
use wakequeue::{
    comparison, decision,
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
    /// Import a bounded check report and summarize its declared results (no verified pass).
    ///
    /// Exit 0 means the report was read, not that the product passed.
    Check {
        /// Local JSON report; never executes commands or updates the queue.
        #[arg(long)]
        input: PathBuf,
    },
    /// Compare two imported declarations; matching metadata is not proof of fair conditions.
    CheckCompare {
        #[arg(long)]
        left: PathBuf,
        #[arg(long)]
        right: PathBuf,
    },
    /// Analyze declared dependencies without executing or completing tasks.
    DependencyGraph {
        #[arg(long)]
        input: PathBuf,
    },
    /// Assess declared evidence freshness without reading artifacts or executing checks.
    EvidenceFreshness {
        #[arg(long)]
        input: PathBuf,
    },
    /// Review declared technical debt priorities; never schedule or execute tasks.
    DebtTriage {
        #[arg(long)]
        input: PathBuf,
    },
    /// Replay declared budget reservations; never authorize or spend resources.
    BudgetSimulation {
        #[arg(long)]
        input: PathBuf,
    },
    /// Review linked declared changes using exact snapshots; never schedule retries.
    RetryRecommendations {
        #[arg(long)]
        bindings: PathBuf,
        #[arg(long)]
        queue_snapshot: PathBuf,
        #[arg(long)]
        freshness_snapshot: PathBuf,
        #[arg(long)]
        dependency_snapshot: PathBuf,
    },
    /// Summarize declared review history; never authenticate or approve a release.
    ReviewEvidence {
        #[arg(long)]
        input: PathBuf,
    },
    /// Summarize synthetic revision latency series without claiming a speedup.
    PerformanceRevisions {
        #[arg(long)]
        input: PathBuf,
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

fn date_or_today(date: Option<Date>) -> Date {
    date.unwrap_or_else(|| Timestamp::now().to_zoned(TimeZone::UTC).date())
}

fn execute(cli: Cli) -> Result<i32> {
    let queue_path = cli.queue;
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
        Commands::Wake { model, date, json } => {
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
        Commands::Check { input } => {
            // Do not propagate parser or I/O details: input is untrusted and may contain
            // secrets even in syntactically valid identifiers or file names.
            let summary = wakequeue::check_import::import(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::CheckCompare { left, right } => {
            let summary = wakequeue::check_import::compare_files(&left, &right)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::DependencyGraph { input } => {
            let summary = wakequeue::check_import::import_dependencies(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::EvidenceFreshness { input } => {
            let summary = wakequeue::check_import::import_freshness(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::DebtTriage { input } => {
            let summary = wakequeue::check_import::import_triage(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::BudgetSimulation { input } => {
            let summary = wakequeue::check_import::import_budget(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::RetryRecommendations {
            bindings,
            queue_snapshot,
            freshness_snapshot,
            dependency_snapshot,
        } => {
            let summary = wakequeue::check_import::import_retry_advisory(
                &bindings,
                &queue_snapshot,
                &freshness_snapshot,
                &dependency_snapshot,
            )?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::ReviewEvidence { input } => {
            let summary = wakequeue::check_import::import_review_claims(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
        }
        Commands::PerformanceRevisions { input } => {
            let summary = wakequeue::check_import::import_performance(&input)?;
            stdout(&store::json_bytes(&summary)?)?;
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
    Ok(0)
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
