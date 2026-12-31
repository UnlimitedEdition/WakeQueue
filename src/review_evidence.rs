//! Aggregate explicit frozen review declarations and finding rechecks.
//!
//! Exact digest/label comparisons are not authenticated provenance or
//! independence. Coverage and approval claims are deliberately separate;
//! nothing verifies a product, grants approval, or executes a review.
use crate::checks::{ImportGate, ImportVerification};
use anyhow::{ensure, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

pub const REVIEW_SCHEMA_VERSION: u32 = 1;
pub const MAX_REVIEW_BYTES: usize = 1024 * 1024;
pub const MAX_REVIEWS: usize = 200;
pub const MAX_SCOPE_CASES: usize = 500;
pub const MAX_REVIEW_COMPONENTS: usize = 10_000;
pub const MAX_REVIEW_ID_BYTES: usize = 80;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewScopeItem {
    pub id: String,
    pub required: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewContext {
    pub scope: Vec<ReviewScopeItem>,
    pub scope_sha256: String,
    pub source_sha256: String,
    pub criteria_sha256: String,
    pub environment_sha256: String,
    pub evidence_sha256: String,
    pub implementer_label: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReviewDisposition {
    ApprovalClaimed,
    ChangesRequested,
    Inconclusive,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeclaredCoverage {
    Reviewed,
    Blocked,
    NotReviewed,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewCoverage {
    pub case_id: String,
    pub state: DeclaredCoverage,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FindingSeverity {
    Blocking,
    Nonblocking,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewFinding {
    pub id: String,
    pub case_id: String,
    pub severity: FindingSeverity,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RecheckState {
    ResolvedClaimed,
    StillOpen,
    Inconclusive,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FindingRecheck {
    pub finding_id: String,
    pub state: RecheckState,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewRecord {
    pub id: String,
    pub reviewer_label: String,
    pub reviewed_context: ReviewContext,
    pub disposition: ReviewDisposition,
    pub coverage: Vec<ReviewCoverage>,
    pub findings: Vec<ReviewFinding>,
    pub rechecks: Vec<FindingRecheck>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewManifest {
    pub schema_version: u32,
    pub current: ReviewContext,
    /// Order is the producer's declared chronology. It is not authenticated.
    pub reviews: Vec<ReviewRecord>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ContextMismatch {
    Scope,
    Source,
    Criteria,
    Environment,
    Evidence,
    ImplementerLabel,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum LabelRelation {
    SameLabelAsImplementer,
    DifferentLabelFromImplementer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ReviewClaimClass {
    StaleContext,
    CurrentSameLabel,
    CurrentDistinctLabelSuperseded,
    CurrentDistinctLabelLatest,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CoverageState {
    Reviewed,
    Blocked,
    NotReviewed,
    Missing,
}

impl From<DeclaredCoverage> for CoverageState {
    fn from(value: DeclaredCoverage) -> Self {
        match value {
            DeclaredCoverage::Reviewed => Self::Reviewed,
            DeclaredCoverage::Blocked => Self::Blocked,
            DeclaredCoverage::NotReviewed => Self::NotReviewed,
        }
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct CoverageCounts {
    pub reviewed: usize,
    pub blocked: usize,
    pub not_reviewed: usize,
    pub missing: usize,
}

impl CoverageCounts {
    fn add(&mut self, state: CoverageState) {
        match state {
            CoverageState::Reviewed => self.reviewed += 1,
            CoverageState::Blocked => self.blocked += 1,
            CoverageState::NotReviewed => self.not_reviewed += 1,
            CoverageState::Missing => self.missing += 1,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ReviewCaseReport {
    /// Position in the review's own frozen scope.
    pub scope_case_ordinal: usize,
    pub required: bool,
    pub state: CoverageState,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ReviewRecordReport {
    pub review_ordinal: usize,
    /// First appearance of the reviewer label, not a person identity.
    pub reviewer_ordinal: usize,
    pub claim_class: ReviewClaimClass,
    pub context_mismatches: Vec<ContextMismatch>,
    pub label_relation: LabelRelation,
    pub disposition: ReviewDisposition,
    pub required_coverage: CoverageCounts,
    pub optional_coverage: CoverageCounts,
    pub cases: Vec<ReviewCaseReport>,
    /// Full required coverage and an approval disposition in this one record.
    /// This is still a declaration, including when stale or same-label.
    pub full_required_approval_claim: bool,
    pub counted_current_full_required_approval_claim: bool,
    pub introduced_finding_ordinals: Vec<usize>,
    pub rechecked_finding_ordinals: Vec<usize>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FindingClaimStatus {
    OpenClaim,
    ResolutionClaimedCurrent,
    ReReviewRequired,
    OutsideCurrentScopeReassessment,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RecheckReport {
    pub review_ordinal: usize,
    pub state: RecheckState,
    /// The frozen context matches and the two declared labels differ. This
    /// is not proof of independence. Superseding a review disposition does
    /// not erase its individual explicit recheck.
    pub current_distinct_label_claim: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct FindingReport {
    pub finding_ordinal: usize,
    pub introduced_review_ordinal: usize,
    pub introduced_case_ordinal: usize,
    pub current_case_ordinal: Option<usize>,
    pub severity: FindingSeverity,
    pub status: FindingClaimStatus,
    /// Chronology declared by the manifest. No assertion is erased.
    pub rechecks: Vec<RecheckReport>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct CurrentCaseReport {
    /// Position in the current frozen scope.
    pub case_ordinal: usize,
    pub required: bool,
    /// One contribution per latest current distinct-label review.
    pub claims: CoverageCounts,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct ReviewClaimCounts {
    pub stale_context_reviews: usize,
    pub current_same_label_reviews: usize,
    pub current_distinct_label_superseded_reviews: usize,
    pub current_distinct_label_latest_reviews: usize,
    pub approval_claims: usize,
    pub stale_approval_claims: usize,
    pub current_same_label_approval_claims: usize,
    pub current_superseded_approval_claims: usize,
    pub current_latest_partial_approval_claims: usize,
    pub current_latest_full_required_approval_claims: usize,
    pub current_latest_changes_requested: usize,
    pub current_latest_inconclusive: usize,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct FindingClaimCounts {
    pub open_claims: usize,
    pub resolution_claimed_current: usize,
    pub re_review_required: usize,
    pub outside_current_scope_reassessment: usize,
    pub unresolved_blocking_claims: usize,
    pub unresolved_nonblocking_claims: usize,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ReviewSummary {
    pub schema_version: u32,
    pub review_count: usize,
    pub finding_count: usize,
    pub required_case_count: usize,
    pub optional_case_count: usize,
    /// Coverage union, not full approval by any one reviewer.
    pub required_cases_with_review_claim: usize,
    pub required_cases_without_review_claim: usize,
    pub optional_cases_with_review_claim: usize,
    pub review_claim_counts: ReviewClaimCounts,
    pub finding_claim_counts: FindingClaimCounts,
    /// A reviewer can claim approval despite unresolved blockers or another
    /// reviewer's adverse claim. Both stay visible; no global approval.
    pub current_full_claims_with_unresolved_blockers: bool,
    pub current_cases: Vec<CurrentCaseReport>,
    pub reviews: Vec<ReviewRecordReport>,
    pub findings: Vec<FindingReport>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

fn valid_id(value: &str) -> bool {
    let bytes = value.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_REVIEW_ID_BYTES
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes.iter().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'.' | b'_' | b'-')
        })
        && !value.contains("..")
        && !value.ends_with('.')
}

fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}

/// Canonical identity of only the declared required/optional scope:
/// ASCII prefix, then one sorted ID + tab + "required"/"optional" + LF.
/// The digest neither authenticates the producer nor measures source files.
pub fn declared_scope_sha256(items: &[ReviewScopeItem]) -> Result<String> {
    ensure!(
        (1..=MAX_SCOPE_CASES).contains(&items.len()),
        "invalid review scope count"
    );
    let mut seen = HashSet::with_capacity(items.len());
    for item in items {
        ensure!(valid_id(&item.id), "invalid review scope identifier");
        ensure!(
            seen.insert(item.id.as_str()),
            "duplicate review scope identifier"
        );
    }
    ensure!(
        items.iter().any(|item| item.required),
        "review scope has no required cases"
    );
    let mut sorted: Vec<_> = items.iter().collect();
    sorted.sort_unstable_by(|a, b| a.id.cmp(&b.id));
    let mut hash = Sha256::new();
    hash.update(b"wakequeue-review-scope-v1\n");
    for item in sorted {
        hash.update(item.id.as_bytes());
        hash.update(if item.required {
            b"\trequired\n"
        } else {
            b"\toptional\n"
        });
    }
    Ok(format!("{:x}", hash.finalize()))
}

fn object<'a>(value: &'a Value, fields: &[&str]) -> Option<&'a Map<String, Value>> {
    let object = value.as_object()?;
    (object.len() == fields.len() && fields.iter().all(|key| object.contains_key(*key)))
        .then_some(object)
}

fn all_strings(value: &Value, fields: &[&str]) -> bool {
    object(value, fields).is_some_and(|object| object.values().all(Value::is_string))
}

fn context_shape(value: &Value) -> bool {
    let Some(context) = object(
        value,
        &[
            "scope",
            "scope_sha256",
            "source_sha256",
            "criteria_sha256",
            "environment_sha256",
            "evidence_sha256",
            "implementer_label",
        ],
    ) else {
        return false;
    };
    [
        "scope_sha256",
        "source_sha256",
        "criteria_sha256",
        "environment_sha256",
        "evidence_sha256",
        "implementer_label",
    ]
    .iter()
    .all(|key| context[*key].is_string())
        && context["scope"].as_array().is_some_and(|scope| {
            scope.iter().all(|item| {
                object(item, &["id", "required"])
                    .is_some_and(|item| item["id"].is_string() && item["required"].is_boolean())
            })
        })
}

fn review_shape(value: &Value) -> bool {
    let Some(review) = object(
        value,
        &[
            "id",
            "reviewer_label",
            "reviewed_context",
            "disposition",
            "coverage",
            "findings",
            "rechecks",
        ],
    ) else {
        return false;
    };
    ["id", "reviewer_label", "disposition"]
        .iter()
        .all(|key| review[*key].is_string())
        && context_shape(&review["reviewed_context"])
        && review["coverage"].as_array().is_some_and(|items| {
            items
                .iter()
                .all(|item| all_strings(item, &["case_id", "state"]))
        })
        && review["findings"].as_array().is_some_and(|items| {
            items
                .iter()
                .all(|item| all_strings(item, &["id", "case_id", "severity"]))
        })
        && review["rechecks"].as_array().is_some_and(|items| {
            items
                .iter()
                .all(|item| all_strings(item, &["finding_id", "state"]))
        })
}

fn manifest_shape(value: &Value) -> bool {
    object(value, &["schema_version", "current", "reviews"]).is_some_and(|root| {
        root["schema_version"].as_u64().is_some()
            && context_shape(&root["current"])
            && root["reviews"]
                .as_array()
                .is_some_and(|items| items.iter().all(review_shape))
    })
}

/// Preflight exact object/leaf encodings and then deserialize original bytes
/// to reject duplicate members, rather than a lossy Value reconstruction.
pub fn parse_review_manifest(bytes: &[u8]) -> Result<ReviewManifest> {
    ensure!(
        bytes.len() <= MAX_REVIEW_BYTES,
        "review manifest exceeds size limit"
    );
    const INVALID: &str = "invalid review manifest JSON";
    {
        let shape: Value = serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
        ensure!(manifest_shape(&shape), INVALID);
    }
    let manifest: ReviewManifest =
        serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID))?;
    manifest.validate()?;
    Ok(manifest)
}

fn validate_context(context: &ReviewContext) -> Result<()> {
    ensure!(
        valid_id(&context.implementer_label),
        "invalid review actor label"
    );
    ensure!(
        [
            &context.scope_sha256,
            &context.source_sha256,
            &context.criteria_sha256,
            &context.environment_sha256,
            &context.evidence_sha256,
        ]
        .iter()
        .all(|digest| valid_digest(digest)),
        "invalid review context digest"
    );
    ensure!(
        declared_scope_sha256(&context.scope)? == context.scope_sha256,
        "review scope digest mismatch"
    );
    Ok(())
}

impl ReviewManifest {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == REVIEW_SCHEMA_VERSION,
            "unsupported review manifest version"
        );
        validate_context(&self.current)?;
        ensure!(
            self.reviews.len() <= MAX_REVIEWS,
            "review count exceeds limit"
        );
        let mut components = self.current.scope.len();
        let mut review_ids = HashSet::new();
        // Prior finding association is frozen; introduce current findings only
        // after validating this record's rechecks.
        let mut prior_findings: HashMap<&str, &str> = HashMap::new();
        for review in &self.reviews {
            ensure!(
                valid_id(&review.id) && valid_id(&review.reviewer_label),
                "invalid review identifier or actor label"
            );
            ensure!(
                review_ids.insert(review.id.as_str()),
                "duplicate review identifier"
            );
            validate_context(&review.reviewed_context)?;
            let scope: HashSet<_> = review
                .reviewed_context
                .scope
                .iter()
                .map(|item| item.id.as_str())
                .collect();
            ensure!(
                [
                    review.coverage.len(),
                    review.findings.len(),
                    review.rechecks.len()
                ]
                .iter()
                .all(|&count| count <= MAX_SCOPE_CASES),
                "review record component limit exceeded"
            );
            components +=
                scope.len() + review.coverage.len() + review.findings.len() + review.rechecks.len();
            ensure!(
                components <= MAX_REVIEW_COMPONENTS,
                "review component limit exceeded"
            );
            let mut coverage = HashMap::with_capacity(review.coverage.len());
            for item in &review.coverage {
                ensure!(
                    scope.contains(item.case_id.as_str()),
                    "review coverage outside frozen scope"
                );
                ensure!(
                    coverage.insert(item.case_id.as_str(), item.state).is_none(),
                    "duplicate review coverage"
                );
            }
            let mut rechecked = HashSet::with_capacity(review.rechecks.len());
            for item in &review.rechecks {
                ensure!(
                    valid_id(&item.finding_id),
                    "invalid review finding reference"
                );
                ensure!(
                    rechecked.insert(item.finding_id.as_str()),
                    "duplicate finding recheck"
                );
                let case = prior_findings
                    .get(item.finding_id.as_str())
                    .ok_or_else(|| anyhow::anyhow!("recheck must reference an earlier finding"))?;
                ensure!(
                    coverage.get(case) == Some(&DeclaredCoverage::Reviewed),
                    "recheck requires explicit reviewed finding case"
                );
            }
            for item in &review.findings {
                ensure!(valid_id(&item.id), "invalid review finding identifier");
                ensure!(
                    matches!(
                        coverage.get(item.case_id.as_str()),
                        Some(DeclaredCoverage::Reviewed | DeclaredCoverage::Blocked)
                    ),
                    "finding requires an explicitly reviewed or blocked case"
                );
                ensure!(
                    prior_findings
                        .insert(item.id.as_str(), item.case_id.as_str())
                        .is_none(),
                    "duplicate review finding identifier"
                );
            }
        }
        Ok(())
    }
}

fn scope_eq(left: &[ReviewScopeItem], right: &[ReviewScopeItem]) -> bool {
    if left.len() != right.len() {
        return false;
    }
    let left: HashMap<_, _> = left
        .iter()
        .map(|item| (item.id.as_str(), item.required))
        .collect();
    right
        .iter()
        .all(|item| left.get(item.id.as_str()) == Some(&item.required))
}

fn context_mismatches(current: &ReviewContext, reviewed: &ReviewContext) -> Vec<ContextMismatch> {
    let mut result = Vec::new();
    for (mismatch, differs) in [
        (
            ContextMismatch::Scope,
            current.scope_sha256 != reviewed.scope_sha256
                || !scope_eq(&current.scope, &reviewed.scope),
        ),
        (
            ContextMismatch::Source,
            current.source_sha256 != reviewed.source_sha256,
        ),
        (
            ContextMismatch::Criteria,
            current.criteria_sha256 != reviewed.criteria_sha256,
        ),
        (
            ContextMismatch::Environment,
            current.environment_sha256 != reviewed.environment_sha256,
        ),
        (
            ContextMismatch::Evidence,
            current.evidence_sha256 != reviewed.evidence_sha256,
        ),
        (
            ContextMismatch::ImplementerLabel,
            current.implementer_label != reviewed.implementer_label,
        ),
    ] {
        if differs {
            result.push(mismatch);
        }
    }
    result
}

fn label_relation(review: &ReviewRecord) -> LabelRelation {
    if review.reviewer_label == review.reviewed_context.implementer_label {
        LabelRelation::SameLabelAsImplementer
    } else {
        LabelRelation::DifferentLabelFromImplementer
    }
}

fn coverage_map(review: &ReviewRecord) -> HashMap<&str, CoverageState> {
    review
        .coverage
        .iter()
        .map(|item| (item.case_id.as_str(), item.state.into()))
        .collect()
}

fn case_coverage(map: &HashMap<&str, CoverageState>, id: &str) -> CoverageState {
    map.get(id).copied().unwrap_or(CoverageState::Missing)
}

fn claim_class(current: bool, label: LabelRelation, latest: bool) -> ReviewClaimClass {
    if !current {
        ReviewClaimClass::StaleContext
    } else if label == LabelRelation::SameLabelAsImplementer {
        ReviewClaimClass::CurrentSameLabel
    } else if latest {
        ReviewClaimClass::CurrentDistinctLabelLatest
    } else {
        ReviewClaimClass::CurrentDistinctLabelSuperseded
    }
}

impl ReviewClaimCounts {
    fn add(&mut self, class: ReviewClaimClass, disposition: ReviewDisposition, full: bool) {
        if disposition == ReviewDisposition::ApprovalClaimed {
            self.approval_claims += 1;
        }
        match class {
            ReviewClaimClass::StaleContext => {
                self.stale_context_reviews += 1;
                self.stale_approval_claims +=
                    usize::from(disposition == ReviewDisposition::ApprovalClaimed);
            }
            ReviewClaimClass::CurrentSameLabel => {
                self.current_same_label_reviews += 1;
                self.current_same_label_approval_claims +=
                    usize::from(disposition == ReviewDisposition::ApprovalClaimed);
            }
            ReviewClaimClass::CurrentDistinctLabelSuperseded => {
                self.current_distinct_label_superseded_reviews += 1;
                self.current_superseded_approval_claims +=
                    usize::from(disposition == ReviewDisposition::ApprovalClaimed);
            }
            ReviewClaimClass::CurrentDistinctLabelLatest => {
                self.current_distinct_label_latest_reviews += 1;
                match disposition {
                    ReviewDisposition::ApprovalClaimed if full => {
                        self.current_latest_full_required_approval_claims += 1
                    }
                    ReviewDisposition::ApprovalClaimed => {
                        self.current_latest_partial_approval_claims += 1
                    }
                    ReviewDisposition::ChangesRequested => {
                        self.current_latest_changes_requested += 1
                    }
                    ReviewDisposition::Inconclusive => self.current_latest_inconclusive += 1,
                }
            }
        }
    }
}

fn finding_status(finding: &FindingReport) -> FindingClaimStatus {
    if finding.current_case_ordinal.is_none() {
        return FindingClaimStatus::OutsideCurrentScopeReassessment;
    }
    match finding.rechecks.last() {
        None => FindingClaimStatus::OpenClaim,
        Some(recheck) if recheck.current_distinct_label_claim => match recheck.state {
            RecheckState::ResolvedClaimed => FindingClaimStatus::ResolutionClaimedCurrent,
            RecheckState::StillOpen => FindingClaimStatus::OpenClaim,
            RecheckState::Inconclusive => FindingClaimStatus::ReReviewRequired,
        },
        // A later nonqualifying claim cannot silently close a finding or mask
        // a conflict, even if an earlier current resolution was declared.
        Some(_) => FindingClaimStatus::ReReviewRequired,
    }
}

impl FindingClaimCounts {
    fn add(&mut self, finding: &FindingReport) {
        match finding.status {
            FindingClaimStatus::OpenClaim => self.open_claims += 1,
            FindingClaimStatus::ResolutionClaimedCurrent => self.resolution_claimed_current += 1,
            FindingClaimStatus::ReReviewRequired => self.re_review_required += 1,
            FindingClaimStatus::OutsideCurrentScopeReassessment => {
                self.outside_current_scope_reassessment += 1
            }
        }
        if finding.status != FindingClaimStatus::ResolutionClaimedCurrent {
            match finding.severity {
                FindingSeverity::Blocking => self.unresolved_blocking_claims += 1,
                FindingSeverity::Nonblocking => self.unresolved_nonblocking_claims += 1,
            }
        }
    }
}

/// Evaluate one bounded declaration without reading evidence files or changing
/// records. Current review counts use only the latest matching-context record
/// per differently labeled reviewer; all historical records remain visible.
pub fn evaluate_review_evidence(manifest: &ReviewManifest) -> Result<ReviewSummary> {
    manifest.validate()?;
    let mismatch_lists: Vec<_> = manifest
        .reviews
        .iter()
        .map(|review| context_mismatches(&manifest.current, &review.reviewed_context))
        .collect();
    let mut latest = HashMap::new();
    for (index, review) in manifest.reviews.iter().enumerate() {
        if mismatch_lists[index].is_empty()
            && label_relation(review) == LabelRelation::DifferentLabelFromImplementer
        {
            latest.insert(review.reviewer_label.as_str(), index);
        }
    }

    let current_ordinals: HashMap<_, _> = manifest
        .current
        .scope
        .iter()
        .enumerate()
        .map(|(index, item)| (item.id.as_str(), index + 1))
        .collect();
    let mut current_cases: Vec<_> = manifest
        .current
        .scope
        .iter()
        .enumerate()
        .map(|(index, item)| CurrentCaseReport {
            case_ordinal: index + 1,
            required: item.required,
            claims: CoverageCounts::default(),
        })
        .collect();
    let mut counts = ReviewClaimCounts::default();
    let mut reviews = Vec::with_capacity(manifest.reviews.len());
    let mut findings: Vec<FindingReport> = Vec::new();
    let mut finding_positions: HashMap<&str, usize> = HashMap::new();
    let mut reviewer_ordinals: HashMap<&str, usize> = HashMap::new();

    for (index, review) in manifest.reviews.iter().enumerate() {
        let review_ordinal = index + 1;
        let next_reviewer_ordinal = reviewer_ordinals.len() + 1;
        let reviewer_ordinal = *reviewer_ordinals
            .entry(review.reviewer_label.as_str())
            .or_insert(next_reviewer_ordinal);
        let current = mismatch_lists[index].is_empty();
        let label = label_relation(review);
        let class = claim_class(
            current,
            label,
            latest.get(review.reviewer_label.as_str()) == Some(&index),
        );
        let coverage = coverage_map(review);
        let mut required_coverage = CoverageCounts::default();
        let mut optional_coverage = CoverageCounts::default();
        let mut cases = Vec::with_capacity(review.reviewed_context.scope.len());
        let mut own_ordinals = HashMap::new();
        for (position, case) in review.reviewed_context.scope.iter().enumerate() {
            let state = case_coverage(&coverage, &case.id);
            own_ordinals.insert(case.id.as_str(), position + 1);
            (if case.required {
                &mut required_coverage
            } else {
                &mut optional_coverage
            })
            .add(state);
            cases.push(ReviewCaseReport {
                scope_case_ordinal: position + 1,
                required: case.required,
                state,
            });
        }
        let full = review.disposition == ReviewDisposition::ApprovalClaimed
            && required_coverage.blocked == 0
            && required_coverage.not_reviewed == 0
            && required_coverage.missing == 0;
        let contributes = class == ReviewClaimClass::CurrentDistinctLabelLatest;
        if contributes {
            for (case, row) in manifest.current.scope.iter().zip(&mut current_cases) {
                row.claims.add(case_coverage(&coverage, &case.id));
            }
        }
        counts.add(class, review.disposition, full);

        let mut rechecked_finding_ordinals = Vec::new();
        for recheck in &review.rechecks {
            // The validated graph of record references only refers backward.
            let position = finding_positions[recheck.finding_id.as_str()];
            findings[position].rechecks.push(RecheckReport {
                review_ordinal,
                state: recheck.state,
                current_distinct_label_claim: current
                    && label == LabelRelation::DifferentLabelFromImplementer,
            });
            rechecked_finding_ordinals.push(position + 1);
        }
        let mut introduced_finding_ordinals = Vec::new();
        for finding in &review.findings {
            let position = findings.len();
            finding_positions.insert(finding.id.as_str(), position);
            introduced_finding_ordinals.push(position + 1);
            findings.push(FindingReport {
                finding_ordinal: position + 1,
                introduced_review_ordinal: review_ordinal,
                introduced_case_ordinal: own_ordinals[finding.case_id.as_str()],
                current_case_ordinal: current_ordinals.get(finding.case_id.as_str()).copied(),
                severity: finding.severity,
                status: FindingClaimStatus::OpenClaim,
                rechecks: Vec::new(),
            });
        }
        reviews.push(ReviewRecordReport {
            review_ordinal,
            reviewer_ordinal,
            claim_class: class,
            context_mismatches: mismatch_lists[index].clone(),
            label_relation: label,
            disposition: review.disposition,
            required_coverage,
            optional_coverage,
            cases,
            full_required_approval_claim: full,
            counted_current_full_required_approval_claim: full && contributes,
            introduced_finding_ordinals,
            rechecked_finding_ordinals,
        });
    }

    let mut finding_counts = FindingClaimCounts::default();
    for finding in &mut findings {
        finding.status = finding_status(finding);
        finding_counts.add(finding);
    }
    let required_case_count = current_cases.iter().filter(|case| case.required).count();
    let required_cases_with_review_claim = current_cases
        .iter()
        .filter(|case| case.required && case.claims.reviewed > 0)
        .count();
    let optional_cases_with_review_claim = current_cases
        .iter()
        .filter(|case| !case.required && case.claims.reviewed > 0)
        .count();
    Ok(ReviewSummary {
        schema_version: REVIEW_SCHEMA_VERSION,
        review_count: reviews.len(),
        finding_count: findings.len(),
        required_case_count,
        optional_case_count: current_cases.len() - required_case_count,
        required_cases_with_review_claim,
        required_cases_without_review_claim: required_case_count - required_cases_with_review_claim,
        optional_cases_with_review_claim,
        current_full_claims_with_unresolved_blockers: counts
            .current_latest_full_required_approval_claims
            > 0
            && finding_counts.unresolved_blocking_claims > 0,
        review_claim_counts: counts,
        finding_claim_counts: finding_counts,
        current_cases,
        reviews,
        findings,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn item(id: &str, required: bool) -> ReviewScopeItem {
        ReviewScopeItem {
            id: id.into(),
            required,
        }
    }

    fn context() -> ReviewContext {
        let scope = vec![
            item("private-a", true),
            item("private-b", true),
            item("private-c", false),
        ];
        ReviewContext {
            scope_sha256: declared_scope_sha256(&scope).unwrap(),
            scope,
            source_sha256: "1".repeat(64),
            criteria_sha256: "2".repeat(64),
            environment_sha256: "3".repeat(64),
            evidence_sha256: "4".repeat(64),
            implementer_label: "private-author".into(),
        }
    }

    fn review(
        id: &str,
        reviewer: &str,
        c: &ReviewContext,
        disposition: ReviewDisposition,
    ) -> ReviewRecord {
        ReviewRecord {
            id: id.into(),
            reviewer_label: reviewer.into(),
            reviewed_context: c.clone(),
            disposition,
            coverage: vec![
                ReviewCoverage {
                    case_id: "private-a".into(),
                    state: DeclaredCoverage::Reviewed,
                },
                ReviewCoverage {
                    case_id: "private-b".into(),
                    state: DeclaredCoverage::Reviewed,
                },
            ],
            findings: vec![],
            rechecks: vec![],
        }
    }

    fn finding(id: &str, case: &str, severity: FindingSeverity) -> ReviewFinding {
        ReviewFinding {
            id: id.into(),
            case_id: case.into(),
            severity,
        }
    }

    fn recheck(id: &str, state: RecheckState) -> FindingRecheck {
        FindingRecheck {
            finding_id: id.into(),
            state,
        }
    }

    fn manifest(c: ReviewContext, reviews: Vec<ReviewRecord>) -> ReviewManifest {
        ReviewManifest {
            schema_version: 1,
            current: c,
            reviews,
        }
    }

    fn evaluate(m: &ReviewManifest) -> ReviewSummary {
        let bytes = serde_json::to_vec(m).unwrap();
        evaluate_review_evidence(&parse_review_manifest(&bytes).unwrap()).unwrap()
    }

    #[test]
    fn full_current_distinct_claim_never_opens_gate() {
        let c = context();
        let r = evaluate(&manifest(
            c.clone(),
            vec![review(
                "r1",
                "reviewer-a",
                &c,
                ReviewDisposition::ApprovalClaimed,
            )],
        ));
        assert_eq!(r.required_case_count, 2);
        assert_eq!(r.required_cases_without_review_claim, 0);
        assert_eq!(r.optional_cases_with_review_claim, 0);
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            1
        );
        assert_eq!(r.reviews[0].optional_coverage.missing, 1);
        assert_eq!(
            r.reviews[0].claim_class,
            ReviewClaimClass::CurrentDistinctLabelLatest
        );
        assert!(r.reviews[0].counted_current_full_required_approval_claim);
        assert_eq!(r.verification, ImportVerification::UnverifiedImport);
        assert_eq!(r.gate, ImportGate::Indeterminate);
    }

    #[test]
    fn coverage_union_not_individual_full_approval() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ApprovalClaimed);
        a.coverage.truncate(1);
        let mut b = review("r2", "reviewer-b", &c, ReviewDisposition::ApprovalClaimed);
        b.coverage.remove(0);
        let r = evaluate(&manifest(c, vec![a, b]));
        assert_eq!(r.required_cases_with_review_claim, 2);
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            0
        );
        assert_eq!(
            r.review_claim_counts.current_latest_partial_approval_claims,
            2
        );
        assert_eq!(
            r.current_cases[0].claims,
            CoverageCounts {
                reviewed: 1,
                missing: 1,
                ..CoverageCounts::default()
            }
        );
        assert_eq!(r.current_cases[1].claims, r.current_cases[0].claims);
    }

    #[test]
    fn explicit_not_reviewed_blocked_and_missing_optional_remain_distinct() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ApprovalClaimed);
        a.coverage[0].state = DeclaredCoverage::Blocked;
        a.coverage[1].state = DeclaredCoverage::NotReviewed;
        let r = evaluate(&manifest(c, vec![a]));
        assert_eq!(r.required_cases_without_review_claim, 2);
        assert_eq!(
            r.review_claim_counts.current_latest_partial_approval_claims,
            1
        );
        assert_eq!(
            r.reviews[0].required_coverage,
            CoverageCounts {
                blocked: 1,
                not_reviewed: 1,
                ..CoverageCounts::default()
            }
        );
        assert_eq!(r.reviews[0].optional_coverage.missing, 1);
        assert_eq!(
            r.reviews[0]
                .cases
                .iter()
                .map(|case| case.state)
                .collect::<Vec<_>>(),
            vec![
                CoverageState::Blocked,
                CoverageState::NotReviewed,
                CoverageState::Missing
            ]
        );
        assert!(!r.reviews[0].full_required_approval_claim);
    }

    #[test]
    fn every_context_axis_invalidates_earlier_approval() {
        for (field, expected) in [
            ("source", ContextMismatch::Source),
            ("criteria", ContextMismatch::Criteria),
            ("environment", ContextMismatch::Environment),
            ("evidence", ContextMismatch::Evidence),
            ("scope", ContextMismatch::Scope),
            ("implementer", ContextMismatch::ImplementerLabel),
        ] {
            let c = context();
            let old = review("r1", "reviewer-a", &c, ReviewDisposition::ApprovalClaimed);
            let mut current = c;
            match field {
                "source" => current.source_sha256 = "a".repeat(64),
                "criteria" => current.criteria_sha256 = "b".repeat(64),
                "environment" => current.environment_sha256 = "c".repeat(64),
                "evidence" => current.evidence_sha256 = "d".repeat(64),
                "scope" => {
                    current.scope[2].required = true;
                    current.scope_sha256 = declared_scope_sha256(&current.scope).unwrap();
                }
                _ => current.implementer_label = "other-author".into(),
            }
            let r = evaluate(&manifest(current, vec![old]));
            assert_eq!(r.reviews[0].context_mismatches, vec![expected]);
            assert_eq!(r.review_claim_counts.stale_approval_claims, 1);
            assert_eq!(
                r.review_claim_counts
                    .current_latest_full_required_approval_claims,
                0
            );
            assert_eq!(r.required_cases_with_review_claim, 0);
            assert!(r.reviews[0].full_required_approval_claim);
        }
    }

    #[test]
    fn scope_order_not_semantic_but_case_requirement_changes_digest() {
        let c = context();
        let mut reordered = c.clone();
        reordered.scope.reverse();
        assert_eq!(
            declared_scope_sha256(&reordered.scope).unwrap(),
            c.scope_sha256
        );
        let mut changed = reordered.clone();
        changed.scope[0].required = true;
        assert_ne!(
            declared_scope_sha256(&changed.scope).unwrap(),
            c.scope_sha256
        );
        let r = evaluate(&manifest(
            c.clone(),
            vec![review(
                "r1",
                "reviewer",
                &reordered,
                ReviewDisposition::ApprovalClaimed,
            )],
        ));
        assert!(r.reviews[0].context_mismatches.is_empty());
        assert_eq!(r.current_cases[0].claims.reviewed, 1);
        assert_eq!(r.required_cases_with_review_claim, 2);
        assert_eq!(r.reviews[0].cases[0].state, CoverageState::Missing);
        assert_eq!(r.reviews[0].cases[1].scope_case_ordinal, 2);
    }

    #[test]
    fn same_label_claim_visible_but_never_counts_coverage_or_current_approval() {
        let c = context();
        let r = evaluate(&manifest(
            c.clone(),
            vec![review(
                "r1",
                &c.implementer_label,
                &c,
                ReviewDisposition::ApprovalClaimed,
            )],
        ));
        assert_eq!(
            r.reviews[0].label_relation,
            LabelRelation::SameLabelAsImplementer
        );
        assert_eq!(r.reviews[0].claim_class, ReviewClaimClass::CurrentSameLabel);
        assert_eq!(r.review_claim_counts.current_same_label_approval_claims, 1);
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            0
        );
        assert_eq!(r.required_cases_without_review_claim, 2);
        let mut bad = review(
            "r1",
            "PRIVATE-AUTHOR",
            &c,
            ReviewDisposition::ApprovalClaimed,
        );
        assert!(evaluate_review_evidence(&manifest(c.clone(), vec![bad.clone()])).is_err());
        bad.reviewer_label = "private-author\n".into();
        assert!(evaluate_review_evidence(&manifest(c, vec![bad])).is_err());
    }

    #[test]
    fn latest_current_record_per_label_supersedes_approval_and_old_rejection_remains_visible() {
        let c = context();
        let first = review("r1", "reviewer", &c, ReviewDisposition::ApprovalClaimed);
        let mut second = review("r2", "reviewer", &c, ReviewDisposition::ChangesRequested);
        second.coverage.truncate(1);
        second
            .findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        let mut historic = c.clone();
        historic.evidence_sha256 = "a".repeat(64);
        let third = review(
            "r3",
            "reviewer",
            &historic,
            ReviewDisposition::ApprovalClaimed,
        );
        let r = evaluate(&manifest(
            c.clone(),
            vec![first.clone(), second.clone(), third],
        ));
        assert_eq!(r.review_claim_counts.current_superseded_approval_claims, 1);
        assert_eq!(r.review_claim_counts.current_latest_changes_requested, 1);
        assert_eq!(r.review_claim_counts.stale_approval_claims, 1);
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            0
        );
        assert_eq!(r.required_cases_without_review_claim, 1);
        assert_eq!(r.reviews[0].reviewer_ordinal, r.reviews[2].reviewer_ordinal);
        assert_eq!(r.findings[0].status, FindingClaimStatus::OpenClaim);
        let fourth = review("r4", "reviewer", &c, ReviewDisposition::ApprovalClaimed);
        let r = evaluate(&manifest(c, vec![first, second, fourth]));
        assert_eq!(
            r.reviews[1].disposition,
            ReviewDisposition::ChangesRequested
        );
        assert_eq!(
            r.reviews[1].claim_class,
            ReviewClaimClass::CurrentDistinctLabelSuperseded
        );
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            1
        );
        assert!(r.current_full_claims_with_unresolved_blockers);
        assert_eq!(r.finding_claim_counts.unresolved_blocking_claims, 1);
    }

    #[test]
    fn approval_conflicting_with_another_or_same_record_blocking_claim_keeps_both() {
        let c = context();
        let a = review("r1", "reviewer-a", &c, ReviewDisposition::ApprovalClaimed);
        let mut b = review("r2", "reviewer-b", &c, ReviewDisposition::ChangesRequested);
        b.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        let r = evaluate(&manifest(c.clone(), vec![a, b]));
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            1
        );
        assert_eq!(r.review_claim_counts.current_latest_changes_requested, 1);
        assert!(r.current_full_claims_with_unresolved_blockers);
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ApprovalClaimed);
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        let r = evaluate(&manifest(c, vec![a]));
        assert_eq!(
            r.review_claim_counts
                .current_latest_full_required_approval_claims,
            1
        );
        assert_eq!(r.finding_claim_counts.unresolved_blocking_claims, 1);
        assert!(r.current_full_claims_with_unresolved_blockers);
    }

    #[test]
    fn latest_current_distinct_recheck_resolves_only_claim_and_can_reopen() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ChangesRequested);
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        let mut b = review("r2", "reviewer-b", &c, ReviewDisposition::ApprovalClaimed);
        b.rechecks
            .push(recheck("f1", RecheckState::ResolvedClaimed));
        let r = evaluate(&manifest(c.clone(), vec![a.clone(), b.clone()]));
        assert_eq!(
            r.findings[0].status,
            FindingClaimStatus::ResolutionClaimedCurrent
        );
        assert_eq!(r.finding_claim_counts.unresolved_blocking_claims, 0);
        assert_eq!(r.gate, ImportGate::Indeterminate);
        let mut reopen = review("r3", "reviewer-a", &c, ReviewDisposition::ChangesRequested);
        reopen.rechecks.push(recheck("f1", RecheckState::StillOpen));
        let r = evaluate(&manifest(c, vec![a, b, reopen]));
        assert_eq!(r.findings[0].status, FindingClaimStatus::OpenClaim);
        assert_eq!(r.findings[0].rechecks.len(), 2);
        assert_eq!(r.finding_claim_counts.unresolved_blocking_claims, 1);
    }

    #[test]
    fn later_stale_same_label_or_inconclusive_recheck_cannot_close_or_mask_conflict() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ChangesRequested);
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        let mut close = review("r2", "reviewer-b", &c, ReviewDisposition::ApprovalClaimed);
        close
            .rechecks
            .push(recheck("f1", RecheckState::ResolvedClaimed));
        let mut stale = c.clone();
        stale.evidence_sha256 = "f".repeat(64);
        for (ctx, label, state, qualifies) in [
            (stale, "reviewer-c", RecheckState::ResolvedClaimed, false),
            (
                c.clone(),
                "private-author",
                RecheckState::ResolvedClaimed,
                false,
            ),
            (c.clone(), "reviewer-c", RecheckState::Inconclusive, true),
        ] {
            let mut later = review("r3", label, &ctx, ReviewDisposition::Inconclusive);
            later.rechecks.push(recheck("f1", state));
            let r = evaluate(&manifest(c.clone(), vec![a.clone(), close.clone(), later]));
            assert_eq!(r.findings[0].status, FindingClaimStatus::ReReviewRequired);
            assert_eq!(
                r.findings[0].rechecks[1].current_distinct_label_claim,
                qualifies
            );
            assert_eq!(r.finding_claim_counts.unresolved_blocking_claims, 1);
        }
    }

    #[test]
    fn each_context_change_disqualifies_old_resolution() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ChangesRequested);
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        let mut b = review("r2", "reviewer-b", &c, ReviewDisposition::ApprovalClaimed);
        b.rechecks
            .push(recheck("f1", RecheckState::ResolvedClaimed));
        for field in [
            "scope",
            "source",
            "criteria",
            "environment",
            "evidence",
            "implementer",
        ] {
            let mut changed = c.clone();
            match field {
                "scope" => {
                    changed.scope[2].required = true;
                    changed.scope_sha256 = declared_scope_sha256(&changed.scope).unwrap();
                }
                "source" => changed.source_sha256 = "a".repeat(64),
                "criteria" => changed.criteria_sha256 = "b".repeat(64),
                "environment" => changed.environment_sha256 = "c".repeat(64),
                "evidence" => changed.evidence_sha256 = "d".repeat(64),
                _ => changed.implementer_label = "new-author".into(),
            }
            let r = evaluate(&manifest(changed, vec![a.clone(), b.clone()]));
            assert_eq!(r.findings[0].status, FindingClaimStatus::ReReviewRequired);
            assert_eq!(r.finding_claim_counts.unresolved_blocking_claims, 1);
            assert_eq!(r.review_claim_counts.stale_approval_claims, 1);
        }
    }

    #[test]
    fn removed_scope_case_preserved_and_reintroduced_case_needs_explicit_current_recheck() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ChangesRequested);
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Nonblocking));
        let mut removed = c.clone();
        removed.scope.remove(0);
        removed.scope_sha256 = declared_scope_sha256(&removed.scope).unwrap();
        let r = evaluate(&manifest(removed, vec![a.clone()]));
        assert_eq!(r.findings[0].current_case_ordinal, None);
        assert_eq!(
            r.findings[0].status,
            FindingClaimStatus::OutsideCurrentScopeReassessment
        );
        assert_eq!(r.finding_claim_counts.unresolved_nonblocking_claims, 1);
        let mut reintroduced = c.clone();
        reintroduced.evidence_sha256 = "e".repeat(64);
        let b = review(
            "r2",
            "reviewer-b",
            &reintroduced,
            ReviewDisposition::ApprovalClaimed,
        );
        let r = evaluate(&manifest(reintroduced, vec![a, b]));
        assert_eq!(r.findings[0].current_case_ordinal, Some(1));
        assert_eq!(r.findings[0].status, FindingClaimStatus::OpenClaim);
        assert_eq!(r.finding_claim_counts.unresolved_nonblocking_claims, 1);
        assert!(!r.current_full_claims_with_unresolved_blockers);
    }

    #[test]
    fn empty_review_history_is_not_present_coverage_or_approval() {
        let r = evaluate(&manifest(context(), vec![]));
        assert_eq!(r.review_count, 0);
        assert_eq!(r.required_cases_without_review_claim, 2);
        assert_eq!(r.review_claim_counts, ReviewClaimCounts::default());
        assert_eq!(r.current_cases[0].claims, CoverageCounts::default());
        assert_eq!(r.gate, ImportGate::Indeterminate);
    }

    #[test]
    fn unknown_duplicate_or_unreviewed_coverage_and_findings_rejected() {
        let c = context();
        for mutate in 0..5 {
            let mut a = review("r1", "reviewer", &c, ReviewDisposition::Inconclusive);
            match mutate {
                0 => a.coverage.push(a.coverage[0].clone()),
                1 => a.coverage[0].case_id = "missing".into(),
                2 => a
                    .findings
                    .push(finding("f1", "private-c", FindingSeverity::Blocking)),
                3 => {
                    a.coverage[0].state = DeclaredCoverage::NotReviewed;
                    a.findings
                        .push(finding("f1", "private-a", FindingSeverity::Blocking));
                }
                _ => {
                    a.findings
                        .push(finding("f1", "private-a", FindingSeverity::Blocking));
                    a.findings
                        .push(finding("f1", "private-b", FindingSeverity::Nonblocking));
                }
            }
            assert!(evaluate_review_evidence(&manifest(c.clone(), vec![a])).is_err());
        }
        let mut a = review("r1", "reviewer", &c, ReviewDisposition::Inconclusive);
        a.coverage[0].state = DeclaredCoverage::Blocked;
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        assert!(evaluate_review_evidence(&manifest(c, vec![a])).is_ok());
    }

    #[test]
    fn duplicate_review_ids_global_finding_ids_forward_and_out_of_scope_rechecks_rejected() {
        let c = context();
        let mut a = review("r1", "reviewer-a", &c, ReviewDisposition::ChangesRequested);
        a.findings
            .push(finding("f1", "private-a", FindingSeverity::Blocking));
        assert!(
            evaluate_review_evidence(&manifest(c.clone(), vec![a.clone(), a.clone()])).is_err()
        );
        let mut duplicate = review("r2", "reviewer-b", &c, ReviewDisposition::ChangesRequested);
        duplicate
            .findings
            .push(finding("f1", "private-b", FindingSeverity::Blocking));
        assert!(
            evaluate_review_evidence(&manifest(c.clone(), vec![a.clone(), duplicate])).is_err()
        );
        let mut re = review("r2", "reviewer-b", &c, ReviewDisposition::Inconclusive);
        re.rechecks
            .push(recheck("f1", RecheckState::ResolvedClaimed));
        assert!(
            evaluate_review_evidence(&manifest(c.clone(), vec![re.clone(), a.clone()])).is_err()
        );
        let mut same = a.clone();
        same.rechecks
            .push(recheck("f1", RecheckState::ResolvedClaimed));
        assert!(evaluate_review_evidence(&manifest(c.clone(), vec![same])).is_err());
        let mut twice = re.clone();
        twice.rechecks.push(twice.rechecks[0].clone());
        assert!(evaluate_review_evidence(&manifest(c.clone(), vec![a.clone(), twice])).is_err());
        let mut blocked = re.clone();
        blocked.coverage[0].state = DeclaredCoverage::Blocked;
        assert!(evaluate_review_evidence(&manifest(c.clone(), vec![a.clone(), blocked])).is_err());
        let mut absent = re.clone();
        absent.coverage.remove(0);
        assert!(evaluate_review_evidence(&manifest(c.clone(), vec![a.clone(), absent])).is_err());
        let mut removed = c.clone();
        removed.scope.remove(0);
        removed.scope_sha256 = declared_scope_sha256(&removed.scope).unwrap();
        re.reviewed_context = removed;
        re.coverage.remove(0);
        assert!(evaluate_review_evidence(&manifest(c, vec![a, re])).is_err());
    }

    #[test]
    fn strict_scope_contract_nonempty_required_unique_and_correct_digest() {
        for scope in [
            vec![],
            vec![item("a", false)],
            vec![item("a", true), item("a", false)],
            vec![item("A", true)],
            vec![item("a..b", true)],
        ] {
            assert!(declared_scope_sha256(&scope).is_err());
        }
        let mut c = context();
        c.scope[0].required = false;
        assert!(evaluate_review_evidence(&manifest(c, vec![])).is_err());
        let c = context();
        let mut a = review("r", "reviewer", &c, ReviewDisposition::ApprovalClaimed);
        a.reviewed_context.scope_sha256 = "0".repeat(64);
        assert!(evaluate_review_evidence(&manifest(c, vec![a])).is_err());
    }

    #[test]
    fn exact_wire_shapes_reject_arrays_tagged_enums_unknown_and_duplicates() {
        let c = context();
        let a = review("r", "reviewer", &c, ReviewDisposition::ApprovalClaimed);
        let m = manifest(c, vec![a]);
        let value = serde_json::to_value(&m).unwrap();
        let mut cases = vec![json!([1, [], []])];
        let mut v = value.clone();
        v["schema_version"] = json!(1.0);
        cases.push(v);
        let mut v = value.clone();
        v["current"]["scope"][0] = json!(["private-a", true]);
        cases.push(v);
        let mut v = value.clone();
        v["current"] = json!([]);
        cases.push(v);
        let mut v = value.clone();
        v["reviews"][0] = json!([]);
        cases.push(v);
        let mut v = value.clone();
        v["reviews"][0]["disposition"] = json!({"approval_claimed":null});
        cases.push(v);
        let mut v = value.clone();
        v["reviews"][0]["coverage"][0]["state"] = json!({"reviewed":null});
        cases.push(v);
        let mut v = value.clone();
        v["reviews"][0]["findings"] =
            json!([{"id":"f1","case_id":"private-a","severity":{"blocking":null}}]);
        cases.push(v);
        let mut v = value.clone();
        v["reviews"][0]["rechecks"] = json!([{"finding_id":"f1","state":{"still_open":null}}]);
        cases.push(v);
        let mut v = value.clone();
        v["reviews"][0]["private_extra"] = json!("marker");
        cases.push(v);
        for v in cases {
            assert!(parse_review_manifest(&serde_json::to_vec(&v).unwrap()).is_err());
        }
        let raw = serde_json::to_string(&m).unwrap();
        for (target, replacement) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_version\":1",
            ),
            (
                "\"reviewer_label\":\"reviewer\"",
                "\"reviewer_label\":\"other\",\"reviewer_label\":\"reviewer\"",
            ),
            (
                "\"state\":\"reviewed\"",
                "\"state\":\"blocked\",\"state\":\"reviewed\"",
            ),
        ] {
            assert!(raw.contains(target));
            assert!(parse_review_manifest(raw.replace(target, replacement).as_bytes()).is_err());
        }
    }

    #[test]
    fn component_count_and_byte_bounds_checked() {
        let c = context();
        let bytes = serde_json::to_vec(&manifest(c.clone(), vec![])).unwrap();
        let mut padded = bytes;
        padded.resize(MAX_REVIEW_BYTES, b' ');
        assert!(parse_review_manifest(&padded).is_ok());
        padded.push(b' ');
        assert!(parse_review_manifest(&padded).is_err());
        let many = (0..=MAX_REVIEWS)
            .map(|i| {
                review(
                    &format!("r-{i}"),
                    "reviewer",
                    &c,
                    ReviewDisposition::Inconclusive,
                )
            })
            .collect();
        assert!(evaluate_review_evidence(&manifest(c.clone(), many)).is_err());
        let mut scope = context();
        scope.scope = (0..MAX_SCOPE_CASES)
            .map(|i| item(&format!("a-{i}"), true))
            .collect();
        scope.scope_sha256 = declared_scope_sha256(&scope.scope).unwrap();
        let many = (0..21)
            .map(|i| {
                let mut r = review(
                    &format!("r-{i}"),
                    "reviewer",
                    &scope,
                    ReviewDisposition::Inconclusive,
                );
                r.coverage.clear();
                r
            })
            .collect();
        assert!(evaluate_review_evidence(&manifest(scope, many)).is_err());
    }

    #[test]
    fn ordinal_privacy_and_deterministic_history() {
        let c = context();
        let mut a = review(
            "private-record",
            "private-reviewer",
            &c,
            ReviewDisposition::ChangesRequested,
        );
        a.findings.push(finding(
            "private-finding",
            "private-a",
            FindingSeverity::Blocking,
        ));
        let mut b = review(
            "private-record-two",
            "private-reviewer-two",
            &c,
            ReviewDisposition::ApprovalClaimed,
        );
        b.rechecks
            .push(recheck("private-finding", RecheckState::ResolvedClaimed));
        let m = manifest(c, vec![a, b]);
        let r = evaluate(&m);
        assert_eq!(r, evaluate(&m));
        assert_eq!(r.reviews[0].introduced_finding_ordinals, vec![1]);
        assert_eq!(r.reviews[1].rechecked_finding_ordinals, vec![1]);
        let text = serde_json::to_string(&r).unwrap();
        assert!(!text.contains("private-"));
        for hash in [
            &m.current.scope_sha256,
            &m.current.source_sha256,
            &m.current.evidence_sha256,
            &m.current.criteria_sha256,
            &m.current.environment_sha256,
        ] {
            assert!(!text.contains(hash));
        }
        let mut invalid = m;
        invalid.reviews[0].reviewer_label = "private/marker".into();
        let error = evaluate_review_evidence(&invalid).unwrap_err();
        assert!(!error.to_string().contains("private"));
    }
}
