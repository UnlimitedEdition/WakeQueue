//! Versioned JSON data contracts and shared validation rules.
use anyhow::{bail, ensure, Context, Result};
use jiff::{civil::Date, tz::TimeZone, Timestamp};
use serde::{Deserialize, Deserializer, Serialize};
use std::collections::HashSet;
use std::path::Path;

pub const SCHEMA_VERSION: u32 = 1;
pub const MAX_TASKS: usize = 10_000;
pub const MAX_ATTEMPTS: usize = 1_000;
pub const MAX_JSON_BYTES: u64 = 32 * 1024 * 1024;
/// Generated reports have room for decision metadata beyond the input queue.
pub const MAX_REPORT_BYTES: u64 = 40 * 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Risk {
    Low,
    Medium,
    High,
    Critical,
}

impl Risk {
    pub fn label(self) -> &'static str {
        match self {
            Self::Low => "low",
            Self::Medium => "medium",
            Self::High => "high",
            Self::Critical => "critical",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Outcome {
    Passed,
    Failed,
    Inconclusive,
    Error,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceKind {
    /// Directly recorded local command execution; not an independent solution audit.
    Measured,
    /// Supplied by a person or external runner, with supporting evidence references.
    Reported,
    /// Explicitly illustrative data, not an actual run.
    Demo,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Budget {
    pub max_runtime_seconds: u64,
    /// Integer millionths of a US dollar; zero denotes a zero-dollar ceiling.
    pub max_cost_micros: u64,
    pub max_tokens: u64,
}

impl Budget {
    fn validate(&self) -> Result<()> {
        ensure!(
            (1..=86_400).contains(&self.max_runtime_seconds),
            "max_runtime_seconds must be between 1 and 86400"
        );
        ensure!(
            self.max_cost_micros <= 1_000_000_000_000,
            "max_cost_micros must not exceed 1000000000000"
        );
        ensure!(
            self.max_tokens <= 1_000_000_000,
            "max_tokens must not exceed 1000000000"
        );
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Task {
    pub id: String,
    pub title: String,
    pub description: String,
    pub base_revision: String,
    pub requirements: Vec<String>,
    pub acceptance_criteria: Vec<String>,
    pub risk: Risk,
    #[serde(deserialize_with = "deserialize_date")]
    pub review_on: Date,
    #[serde(default, deserialize_with = "deserialize_optional_date")]
    pub deadline: Option<Date>,
    pub budget: Budget,
    pub demo: bool,
    /// Optional repository-relative files or directories checked by `wake --repo`.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub paths: Vec<String>,
}

impl Task {
    pub fn validate(&self) -> Result<()> {
        validate_id(&self.id)?;
        validate_text("title", &self.title, 200, false)?;
        validate_text("description", &self.description, 8192, true)?;
        validate_revision(&self.base_revision)?;
        validate_list("requirements", &self.requirements)?;
        validate_list("acceptance_criteria", &self.acceptance_criteria)?;
        validate_paths(&self.paths)?;
        validate_date(self.review_on)?;
        if let Some(deadline) = self.deadline {
            validate_date(deadline)?;
            ensure!(
                deadline >= self.review_on,
                "deadline must be on or after review_on"
            );
        }
        self.budget.validate()?;
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Evidence {
    pub name: String,
    #[serde(default)]
    pub sha256: Option<String>,
    #[serde(default)]
    pub location: Option<String>,
}

impl Evidence {
    fn validate(&self) -> Result<()> {
        validate_text("evidence name", &self.name, 200, false)?;
        if let Some(digest) = &self.sha256 {
            validate_digest(digest)?;
        }
        if let Some(path) = &self.location {
            validate_text("evidence location", path, 2048, false)?;
        }
        ensure!(
            self.sha256.is_some() || self.location.is_some(),
            "evidence must have a sha256 or location"
        );
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Attempt {
    pub model: String,
    #[serde(deserialize_with = "deserialize_timestamp")]
    pub recorded_at: Timestamp,
    pub outcome: Outcome,
    pub evidence_kind: EvidenceKind,
    pub duration_ms: u64,
    #[serde(default)]
    pub cost_micros: Option<u64>,
    #[serde(default)]
    pub tokens: Option<u64>,
    pub summary: String,
    pub evidence: Vec<Evidence>,
    /// Actual candidate revision, if known. A measured attempt always provides it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub candidate_revision: Option<String>,
}

impl Attempt {
    pub fn validate(&self, task: &Task) -> Result<()> {
        validate_model(&self.model)?;
        validate_date(self.recorded_at.to_zoned(TimeZone::UTC).date())?;
        validate_text("summary", &self.summary, 4096, true)?;
        ensure!(
            self.duration_ms <= 7 * 86_400 * 1000,
            "duration_ms exceeds seven days"
        );
        ensure!(
            self.cost_micros
                .is_none_or(|cost| cost <= 1_000_000_000_000),
            "cost_micros exceeds 1000000000000"
        );
        ensure!(
            self.tokens.is_none_or(|tokens| tokens <= 1_000_000_000),
            "tokens exceeds 1000000000"
        );
        ensure!(
            (1..=64).contains(&self.evidence.len()),
            "one to 64 evidence references required"
        );
        for reference in &self.evidence {
            reference.validate()?;
        }
        if let Some(revision) = &self.candidate_revision {
            validate_revision(revision)?;
        }
        match self.evidence_kind {
            EvidenceKind::Demo => {
                ensure!(task.demo, "demo attempts cannot be attached to real tasks")
            }
            EvidenceKind::Measured => {
                ensure!(
                    self.candidate_revision.is_some(),
                    "measured attempts must identify a candidate revision"
                );
                ensure!(
                    self.evidence
                        .iter()
                        .any(|e| e.sha256.is_some() && e.location.is_some()),
                    "measured attempts require both a digest and a local evidence location"
                );
            }
            EvidenceKind::Reported => {}
        }
        Ok(())
    }

    pub fn validate_manual(&self, task: &Task) -> Result<()> {
        ensure!(
            self.evidence_kind != EvidenceKind::Measured,
            "record accepts reported or demo evidence only; use verify for measured local execution"
        );
        self.validate(task)
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct QueueEntry {
    pub task: Task,
    pub attempts: Vec<Attempt>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Queue {
    pub schema_version: u32,
    pub tasks: Vec<QueueEntry>,
}

impl Default for Queue {
    fn default() -> Self {
        Self {
            schema_version: SCHEMA_VERSION,
            tasks: Vec::new(),
        }
    }
}

impl Queue {
    pub fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == SCHEMA_VERSION,
            "unsupported queue schema version: {} (expected {})",
            self.schema_version,
            SCHEMA_VERSION
        );
        ensure!(self.tasks.len() <= MAX_TASKS, "queue exceeds task limit");
        let mut ids = HashSet::new();
        for entry in &self.tasks {
            entry
                .task
                .validate()
                .with_context(|| format!("invalid task {:?}", entry.task.id))?;
            ensure!(
                ids.insert(&entry.task.id),
                "duplicate task id: {}",
                entry.task.id
            );
            ensure!(
                entry.attempts.len() <= MAX_ATTEMPTS,
                "too many attempts for {}",
                entry.task.id
            );
            for attempt in &entry.attempts {
                attempt
                    .validate(&entry.task)
                    .with_context(|| format!("invalid attempt for {}", entry.task.id))?;
            }
        }
        Ok(())
    }

    pub fn add(&mut self, task: Task) -> Result<()> {
        task.validate()?;
        ensure!(self.tasks.len() < MAX_TASKS, "queue is full");
        ensure!(
            !self.tasks.iter().any(|entry| entry.task.id == task.id),
            "task ID already exists: {}",
            task.id
        );
        self.tasks.push(QueueEntry {
            task,
            attempts: Vec::new(),
        });
        self.tasks.sort_by(|a, b| a.task.id.cmp(&b.task.id));
        Ok(())
    }

    pub fn get(&self, id: &str) -> Result<&QueueEntry> {
        validate_id(id)?;
        self.tasks
            .iter()
            .find(|entry| entry.task.id == id)
            .with_context(|| format!("task not found: {id}"))
    }

    pub fn record(&mut self, id: &str, attempt: Attempt, manual: bool) -> Result<()> {
        validate_id(id)?;
        let entry = self
            .tasks
            .iter_mut()
            .find(|entry| entry.task.id == id)
            .with_context(|| format!("task not found: {id}"))?;
        if manual {
            attempt.validate_manual(&entry.task)?;
        } else {
            attempt.validate(&entry.task)?;
        }
        ensure!(
            entry.attempts.len() < MAX_ATTEMPTS,
            "task attempt limit reached"
        );
        ensure!(!entry.attempts.contains(&attempt), "duplicate attempt");
        entry.attempts.push(attempt);
        entry.attempts.sort_by_key(|a| a.recorded_at);
        Ok(())
    }
}

pub fn validate_model(model: &str) -> Result<()> {
    validate_text("model", model, 200, false)?;
    ensure!(
        model.trim() == model,
        "model must not have surrounding whitespace"
    );
    Ok(())
}

pub fn validate_id(id: &str) -> Result<()> {
    ensure!(
        !id.is_empty() && id.len() <= 80 && id.as_bytes()[0].is_ascii_alphanumeric()
            && id.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_')),
        "task ID must be 1–80 ASCII characters, start with an alphanumeric character and contain only letters, digits, dots, hyphens or underscores"
    );
    Ok(())
}

pub fn validate_revision(revision: &str) -> Result<()> {
    ensure!(
        matches!(revision.len(), 40 | 64)
            && revision
                .bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f')),
        "Git revision must be a full lowercase 40- or 64-character hexadecimal object ID"
    );
    Ok(())
}

fn validate_digest(digest: &str) -> Result<()> {
    ensure!(
        digest.len() == 64
            && digest
                .bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f')),
        "SHA-256 must be 64 lowercase hexadecimal characters"
    );
    Ok(())
}

fn validate_paths(paths: &[String]) -> Result<()> {
    ensure!(paths.len() <= 64, "paths must contain at most 64 entries");
    for path in paths {
        validate_text("paths", path, 2048, false)?;
        ensure!(!path.contains('\0'), "paths must not contain NUL");
        ensure!(
            !path.starts_with(['/', '\\']) && !Path::new(path).has_root(),
            "paths must be relative: {path:?}"
        );
        ensure!(
            !path.split(['/', '\\']).any(|part| part == ".."),
            "paths must not contain '..': {path:?}"
        );
        ensure!(
            !path.trim_end_matches('/').is_empty(),
            "paths must name a file or directory: {path:?}"
        );
        ensure!(
            !path.contains('\\')
                && !path
                    .trim_end_matches('/')
                    .split('/')
                    .any(|part| part.is_empty() || part == "."),
            "paths must use '/' separators without '.' or empty components: {path:?}"
        );
    }
    Ok(())
}

fn validate_text(label: &str, text: &str, max: usize, multiline: bool) -> Result<()> {
    ensure!(!text.trim().is_empty(), "{label} must not be empty");
    ensure!(text.len() <= max, "{label} exceeds {max} UTF-8 bytes");
    if text
        .chars()
        .any(|c| c.is_control() && !(multiline && matches!(c, '\n' | '\r' | '\t')))
    {
        bail!("{label} contains forbidden control characters");
    }
    Ok(())
}

fn validate_list(label: &str, list: &[String]) -> Result<()> {
    ensure!(
        (1..=64).contains(&list.len()),
        "{label} must contain one to 64 entries"
    );
    for item in list {
        validate_text(label, item, 2048, true)?;
    }
    Ok(())
}

pub fn validate_date(date: Date) -> Result<()> {
    ensure!(
        date >= Date::new(1970, 1, 1).unwrap() && date <= Date::new(9999, 12, 31).unwrap(),
        "date must be between 1970-01-01 and 9999-12-31"
    );
    Ok(())
}

/// Require the calendar-day wire format used by reports and schemas.
pub fn parse_date(value: &str) -> Result<Date> {
    let bytes = value.as_bytes();
    ensure!(
        bytes.len() == 10
            && bytes[4] == b'-'
            && bytes[7] == b'-'
            && bytes
                .iter()
                .enumerate()
                .all(|(i, b)| matches!(i, 4 | 7) || b.is_ascii_digit()),
        "date must use YYYY-MM-DD"
    );
    let date = value.parse::<Date>().context("invalid calendar date")?;
    validate_date(date)?;
    Ok(date)
}

pub fn deserialize_date<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Date, D::Error> {
    let raw = String::deserialize(deserializer)?;
    parse_date(&raw).map_err(serde::de::Error::custom)
}

fn deserialize_optional_date<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<Date>, D::Error> {
    let raw = Option::<String>::deserialize(deserializer)?;
    raw.map(|value| parse_date(&value))
        .transpose()
        .map_err(serde::de::Error::custom)
}

fn parse_timestamp(value: &str) -> Result<Timestamp> {
    // RFC 3339 subset with an explicit offset and up to nanosecond precision.
    // Leap seconds are refused instead of silently normalizing them.
    let bytes = value.as_bytes();
    ensure!(
        bytes.len() >= 20,
        "timestamp must use RFC 3339 with explicit offset"
    );
    ensure!(value.is_ascii(), "timestamp must use ASCII RFC 3339");
    parse_date(&value[..10])?;
    ensure!(
        matches!(bytes[10], b'T' | b't')
            && bytes[13] == b':'
            && bytes[16] == b':'
            && [11, 12, 14, 15, 17, 18]
                .iter()
                .all(|i| bytes[*i].is_ascii_digit()),
        "timestamp must use RFC 3339 hours, minutes and seconds"
    );
    ensure!(
        &value[17..19] != "60",
        "leap-second timestamps are not supported"
    );
    let mut index = 19;
    if bytes[index] == b'.' {
        index += 1;
        let start = index;
        while bytes.get(index).is_some_and(u8::is_ascii_digit) {
            index += 1;
        }
        ensure!(
            (1..=9).contains(&(index - start)),
            "timestamp supports one to nine fractional digits"
        );
    }
    let zone = &bytes[index..];
    ensure!(
        matches!(zone, [b'Z' | b'z'])
            || (zone.len() == 6
                && matches!(zone[0], b'+' | b'-')
                && zone[3] == b':'
                && [1, 2, 4, 5].iter().all(|i| zone[*i].is_ascii_digit())),
        "timestamp must have Z or an explicit ±HH:MM offset"
    );
    let stamp = value
        .parse::<Timestamp>()
        .context("invalid RFC 3339 timestamp")?;
    validate_date(stamp.to_zoned(TimeZone::UTC).date())?;
    Ok(stamp)
}

fn deserialize_timestamp<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Timestamp, D::Error> {
    let raw = String::deserialize(deserializer)?;
    parse_timestamp(&raw).map_err(serde::de::Error::custom)
}
