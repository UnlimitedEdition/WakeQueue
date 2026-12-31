//! Import-only file boundary for check reports. No commands, network or queue writes.
use crate::budget_simulation::{
    evaluate_budget, parse_budget_manifest, BudgetSummary, MAX_BUDGET_BYTES,
};
use crate::check_comparison::{compare_declared, CheckComparison};
use crate::checks::{evaluate_run, parse_run, CheckRun, CheckSummary};
use crate::debt_triage::{evaluate_triage, parse_triage_manifest, TriageSummary, MAX_TRIAGE_BYTES};
use crate::dependency_graph::{
    analyze_dependency_graph, parse_dependency_manifest, DependencySummary, MAX_DEPENDENCY_BYTES,
};
use crate::evidence_freshness::{
    evaluate_freshness, parse_freshness_manifest, FreshnessSummary, MAX_FRESHNESS_BYTES,
};
use crate::performance_revisions::{
    evaluate_performance, parse_performance_manifest, PerformanceSummary, MAX_PERFORMANCE_BYTES,
};
use crate::retry_recommendations::{
    evaluate_retry_recommendations, parse_retry_bindings, RetrySummary, MAX_RETRY_BINDING_BYTES,
    MAX_RETRY_QUEUE_BYTES,
};
use crate::review_evidence::{
    evaluate_review_evidence, parse_review_manifest, ReviewSummary, MAX_REVIEW_BYTES,
};
use anyhow::{ensure, Result};
use std::fs::{self, OpenOptions};
use std::io::Read;
use std::path::Path;

const INPUT_LIMIT: u64 = crate::checks::MAX_CHECK_RUN_BYTES as u64;
const REJECTED: &str = "invalid or unreadable check report";

/// Load one explicitly selected regular file and return only a structured summary.
/// Report content, path and parser diagnostics are deliberately not returned.
pub fn import(path: &Path) -> Result<CheckSummary> {
    load(path)
        .and_then(|run| evaluate_run(&run))
        .map_err(|_| anyhow::anyhow!(REJECTED))
}

/// Compare two explicitly supplied declarations without exposing their context values.
pub fn compare_files(left: &Path, right: &Path) -> Result<CheckComparison> {
    let operation = || -> Result<CheckComparison> {
        let left = load(left)?;
        let right = load(right)?;
        compare_declared(&left, &right)
    };
    operation().map_err(|_| anyhow::anyhow!(REJECTED))
}

/// Summarize an explicitly supplied dependency declaration without running tasks.
pub fn import_dependencies(path: &Path) -> Result<DependencySummary> {
    let operation = || -> Result<DependencySummary> {
        let bytes = read_bounded(path, MAX_DEPENDENCY_BYTES as u64)?;
        analyze_dependency_graph(&parse_dependency_manifest(&bytes)?)
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable dependency manifest"))
}

/// Compare frozen dependency digests with current declarations only.
pub fn import_freshness(path: &Path) -> Result<FreshnessSummary> {
    let operation = || -> Result<FreshnessSummary> {
        let bytes = read_bounded(path, MAX_FRESHNESS_BYTES as u64)?;
        evaluate_freshness(&parse_freshness_manifest(&bytes)?)
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable freshness manifest"))
}

/// Rank explicitly declared work for human triage, never for automatic execution.
pub fn import_triage(path: &Path) -> Result<TriageSummary> {
    let operation = || -> Result<TriageSummary> {
        let bytes = read_bounded(path, MAX_TRIAGE_BYTES as u64)?;
        evaluate_triage(&parse_triage_manifest(&bytes)?)
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable triage manifest"))
}

/// Replay explicitly declared budget events, never authorize spending.
pub fn import_budget(path: &Path) -> Result<BudgetSummary> {
    let operation = || -> Result<BudgetSummary> {
        let bytes = read_bounded(path, MAX_BUDGET_BYTES as u64)?;
        evaluate_budget(&parse_budget_manifest(&bytes)?)
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable budget manifest"))
}

/// Compare exact declared snapshots for human review, never wake or modify work.
pub fn import_retry_advisory(
    binding: &Path,
    queue: &Path,
    freshness: &Path,
    dependency: &Path,
) -> Result<RetrySummary> {
    let operation = || -> Result<RetrySummary> {
        let binding = read_bounded(binding, MAX_RETRY_BINDING_BYTES as u64)?;
        let queue = read_bounded(queue, MAX_RETRY_QUEUE_BYTES as u64)?;
        let freshness = read_bounded(freshness, MAX_FRESHNESS_BYTES as u64)?;
        let dependency = read_bounded(dependency, MAX_DEPENDENCY_BYTES as u64)?;
        evaluate_retry_recommendations(
            &queue,
            &freshness,
            &dependency,
            &parse_retry_bindings(&binding)?,
        )
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable retry advisory input"))
}

/// Summarize declared review claims without authenticating or approving release.
pub fn import_review_claims(path: &Path) -> Result<ReviewSummary> {
    let operation = || -> Result<ReviewSummary> {
        let bytes = read_bounded(path, MAX_REVIEW_BYTES as u64)?;
        evaluate_review_evidence(&parse_review_manifest(&bytes)?)
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable review manifest"))
}

/// Compare supplied synthetic descriptive latency series, not measured speedup.
pub fn import_performance(path: &Path) -> Result<PerformanceSummary> {
    let operation = || -> Result<PerformanceSummary> {
        let bytes = read_bounded(path, MAX_PERFORMANCE_BYTES as u64)?;
        evaluate_performance(&parse_performance_manifest(&bytes)?)
    };
    operation().map_err(|_| anyhow::anyhow!("invalid or unreadable performance manifest"))
}

fn load(path: &Path) -> Result<CheckRun> {
    parse_run(&read_bounded(path, INPUT_LIMIT)?)
}

fn read_bounded(path: &Path, limit: u64) -> Result<Vec<u8>> {
    #[cfg(windows)]
    {
        use std::path::{Component, Prefix};
        // Reject explicit UNC, device, and verbatim paths before touching them.
        // A mapped drive can still be remote; this is not a filesystem sandbox.
        if let Some(Component::Prefix(prefix)) = path.components().next() {
            ensure!(matches!(prefix.kind(), Prefix::Disk(_)), REJECTED);
        }
    }
    let initial = fs::symlink_metadata(path)?;
    ensure!(
        initial.file_type().is_file() && initial.len() <= limit,
        REJECTED
    );
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        // Never block on a substituted FIFO or follow a substituted final symlink.
        options.custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
        ensure!(
            initial.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0,
            REJECTED
        );
        options.custom_flags(FILE_FLAG_OPEN_REPARSE_POINT);
    }
    let file = options.open(path)?;
    let opened = file.metadata()?;
    ensure!(opened.is_file() && opened.len() <= limit, REJECTED);
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        ensure!(
            initial.dev() == opened.dev() && initial.ino() == opened.ino(),
            REJECTED
        );
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        ensure!(
            opened.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0,
            REJECTED
        );
    }
    let mut bytes = Vec::new();
    file.take(limit + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() as u64 <= limit, REJECTED);
    Ok(bytes)
}
