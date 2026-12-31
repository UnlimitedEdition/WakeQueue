//! Checks the open `- [ ]` items of a Markdown plan against Git history.
//!
//! Each item names files in backticks. The commit that last wrote the item's
//! first line marks when the item was written down; later commits that touch
//! the named files are reported. Nothing is written to the repository.

use crate::changes::{git_output, repository_root, resolve_commit};
use anyhow::{ensure, Context, Result};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    /// At least one commit touched the named files since the item was written.
    Changed,
    /// No commit touched the named files.
    Unchanged,
    /// The item names no file that can be found in the repository.
    NoFiles,
    /// The item is not committed yet, so there is no starting point.
    Uncommitted,
}

#[derive(Debug, Serialize)]
pub struct Commit {
    pub id: String,
    pub date: String,
    pub subject: String,
}

#[derive(Debug, Serialize)]
pub struct Item {
    pub line: usize,
    pub text: String,
    pub status: Status,
    pub paths: Vec<String>,
    /// File names that match more than one path; write them with a directory.
    pub ambiguous: Vec<String>,
    pub since: Option<String>,
    pub commits: usize,
    pub latest: Option<Commit>,
}

#[derive(Debug, Serialize)]
pub struct PlanReport {
    pub plan: String,
    pub items: Vec<Item>,
}

struct OpenItem {
    line: usize,
    text: String,
    tokens: Vec<String>,
}

fn open_checkbox(line: &str) -> Option<&str> {
    let line = line.trim_start();
    let marker = line.split_once(' ').filter(|(marker, _)| {
        matches!(*marker, "-" | "*" | "+")
            || marker
                .strip_suffix('.')
                .is_some_and(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
    })?;
    marker.1.trim_start().strip_prefix("[ ]").map(str::trim)
}

/// Returns the contents of the inline code spans in `line`.
fn code_spans(line: &str) -> impl Iterator<Item = &str> {
    let parts: Vec<&str> = line.split('`').collect();
    let closed = parts.len().saturating_sub(1) / 2;
    (0..closed).map(move |n| parts[2 * n + 1])
}

fn parse_items(text: &str) -> Vec<OpenItem> {
    let mut items: Vec<OpenItem> = Vec::new();
    let mut fence = false;
    let mut current: Option<usize> = None;
    for (index, line) in text.lines().enumerate() {
        let trimmed = line.trim_start();
        if trimmed.starts_with("```") || trimmed.starts_with("~~~") {
            fence = !fence;
            current = None;
        } else if fence {
        } else if let Some(body) = open_checkbox(line) {
            items.push(OpenItem {
                line: index + 1,
                text: body.to_owned(),
                tokens: code_spans(body).map(str::to_owned).collect(),
            });
            current = Some(items.len() - 1);
        } else if let Some(item) = current {
            let continuation = line.starts_with([' ', '\t'])
                && !trimmed.is_empty()
                && !trimmed.starts_with(['-', '*', '+']);
            if continuation {
                items[item]
                    .tokens
                    .extend(code_spans(line).map(str::to_owned));
            } else {
                current = None;
            }
        }
    }
    items
}

enum Match {
    One(String),
    Many,
    None,
}

/// Every tracked file and every directory that contains one.
struct Tracked(BTreeSet<String>);

impl Tracked {
    fn load(root: &Path) -> Result<Self> {
        let output = git_output(root, &["ls-files", "-z"])?;
        ensure!(output.status.success(), "cannot list tracked files");
        let mut all = BTreeSet::new();
        for name in output.stdout.split(|byte| *byte == 0) {
            let Ok(name) = std::str::from_utf8(name) else {
                continue;
            };
            let mut path = name;
            while !path.is_empty() {
                all.insert(path.to_owned());
                path = path.rsplit_once('/').map_or("", |(parent, _)| parent);
            }
        }
        Ok(Self(all))
    }

    /// Matches a full path first. A shortened one (`Button.tsx`) is accepted
    /// when exactly one tracked path ends with it.
    fn find(&self, token: &str) -> Match {
        let token = token.split_once(':').map_or(token, |(path, _)| path);
        let token = token.trim_start_matches("./").trim_end_matches('/');
        if token.is_empty() || token.starts_with('/') {
            return Match::None;
        }
        if self.0.contains(token) {
            return Match::One(token.to_owned());
        }
        if !token.contains(['.', '/', '-', '_']) {
            return Match::None;
        }
        let suffix = format!("/{token}");
        let mut found = self.0.iter().filter(|path| path.ends_with(&suffix));
        match (found.next(), found.next()) {
            (Some(path), None) => Match::One(path.clone()),
            (Some(_), Some(_)) => Match::Many,
            _ => Match::None,
        }
    }
}

/// Maps each line number of the plan to the commit that last wrote it.
fn line_commits(root: &Path, plan: &str) -> Result<BTreeMap<usize, String>> {
    let output = git_output(root, &["blame", "--porcelain", "--no-textconv", "--", plan])?;
    let mut lines = BTreeMap::new();
    if !output.status.success() {
        return Ok(lines);
    }
    for row in String::from_utf8_lossy(&output.stdout).lines() {
        let mut fields = row.split(' ');
        let (Some(id), Some(_), Some(line)) = (fields.next(), fields.next(), fields.next()) else {
            continue;
        };
        let is_id = matches!(id.len(), 40 | 64) && id.bytes().all(|b| b.is_ascii_hexdigit());
        if is_id && id.bytes().any(|b| b != b'0') {
            if let Ok(line) = line.parse() {
                lines.insert(line, id.to_owned());
            }
        }
    }
    Ok(lines)
}

fn commits_since(root: &Path, since: &str, paths: &[String]) -> Result<(usize, Option<Commit>)> {
    let range = format!("{since}..HEAD");
    let mut args = vec![
        "--literal-pathspecs",
        "log",
        "--no-show-signature",
        "--format=%h%x09%cs%x09%s",
        range.as_str(),
        "--",
    ];
    args.extend(paths.iter().map(String::as_str));
    let output = git_output(root, &args)?;
    ensure!(output.status.success(), "cannot read Git history");
    let text = String::from_utf8_lossy(&output.stdout);
    let latest = text.lines().next().and_then(|row| {
        let mut fields = row.splitn(3, '\t');
        Some(Commit {
            id: fields.next()?.to_owned(),
            date: fields.next()?.to_owned(),
            subject: fields.next()?.to_owned(),
        })
    });
    Ok((text.lines().count(), latest))
}

/// Reads `plan` and reports every open item. With `since`, all items are
/// compared with that revision instead of the commit that wrote each one.
pub fn check_plan(repo: &Path, plan: &Path, since: Option<&str>) -> Result<PlanReport> {
    let text =
        std::fs::read_to_string(plan).with_context(|| format!("cannot read {}", plan.display()))?;
    let root = repository_root(repo)?;
    let shallow = git_output(&root, &["rev-parse", "--is-shallow-repository"])?;
    ensure!(
        shallow.stdout.starts_with(b"false"),
        "shallow clone: fetch full history first (git fetch --unshallow)"
    );
    let since = match since {
        Some(revision) => Some(
            resolve_commit(&root, revision)?
                .with_context(|| format!("unknown revision {revision:?}"))?,
        ),
        None => None,
    };
    let inside = plan
        .canonicalize()?
        .strip_prefix(root.canonicalize()?)
        .ok()
        .and_then(Path::to_str)
        .map(|path| path.replace('\\', "/"));
    let written = match &inside {
        Some(path) if since.is_none() => line_commits(&root, path)?,
        _ => BTreeMap::new(),
    };
    ensure!(
        since.is_some() || inside.is_some(),
        "{} is outside the repository; pass --since <revision>",
        plan.display()
    );

    let tracked = Tracked::load(&root)?;
    let mut items = Vec::new();
    for open in parse_items(&text) {
        let mut paths = BTreeSet::new();
        let mut ambiguous = BTreeSet::new();
        for token in &open.tokens {
            match tracked.find(token) {
                Match::One(path) if Some(&path) != inside.as_ref() => {
                    paths.insert(path);
                }
                Match::Many => {
                    ambiguous.insert(token.clone());
                }
                _ => {}
            }
        }
        let paths: Vec<String> = paths.into_iter().collect();
        let start = since.clone().or_else(|| written.get(&open.line).cloned());
        let (status, commits, latest) = match (&start, paths.is_empty()) {
            (_, true) => (Status::NoFiles, 0, None),
            (None, false) => (Status::Uncommitted, 0, None),
            (Some(start), false) => match commits_since(&root, start, &paths)? {
                (0, latest) => (Status::Unchanged, 0, latest),
                (count, latest) => (Status::Changed, count, latest),
            },
        };
        items.push(Item {
            line: open.line,
            text: open.text,
            status,
            paths,
            ambiguous: ambiguous.into_iter().collect(),
            since: start,
            commits,
            latest,
        });
    }
    Ok(PlanReport {
        plan: inside.unwrap_or_else(|| plan.display().to_string()),
        items,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_list_markers_and_ignores_unclosed_code() {
        let items = parse_items("1. [ ] a `x.rs`\n* [ ] b `open\n- [x] done\n- plain\n");
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].tokens, ["x.rs"]);
        assert!(items[1].tokens.is_empty());
    }
}
