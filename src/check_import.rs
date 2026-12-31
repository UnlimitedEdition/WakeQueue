//! Import-only file boundary for check reports. No commands, network or queue writes.
use crate::checks::{evaluate_run, parse_run, CheckSummary};
use anyhow::{ensure, Result};
use std::fs::{self, OpenOptions};
use std::io::Read;
use std::path::Path;

const INPUT_LIMIT: u64 = crate::checks::MAX_CHECK_RUN_BYTES as u64;
const REJECTED: &str = "invalid or unreadable check report";

/// Load one explicitly selected regular file and return only a structured summary.
/// Report content, path and parser diagnostics are deliberately not returned.
pub fn import(path: &Path) -> Result<CheckSummary> {
    read_and_evaluate(path).map_err(|_| anyhow::anyhow!(REJECTED))
}

fn read_and_evaluate(path: &Path) -> Result<CheckSummary> {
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
        initial.file_type().is_file() && initial.len() <= INPUT_LIMIT,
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
    ensure!(opened.is_file() && opened.len() <= INPUT_LIMIT, REJECTED);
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
    file.take(INPUT_LIMIT + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() as u64 <= INPUT_LIMIT, REJECTED);
    evaluate_run(&parse_run(&bytes)?)
}
