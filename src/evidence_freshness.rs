//! Offline evaluation of declared evidence dependencies against declared digests.
//!
//! Equality is not proof of provenance, complete scope or actual file contents.
//! No files, Git history, evidence attachments, queues or commands are accessed.
//! Reports contain ordinals and fixed classifications, never identifiers/digests.
use crate::checks::{ImportGate, ImportVerification};
use anyhow::{ensure, Result};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

pub const FRESHNESS_SCHEMA_VERSION: u32 = 1;
pub const MAX_FRESHNESS_BYTES: usize = 1024 * 1024;
pub const MAX_ARTIFACTS: usize = 1_000;
pub const MAX_EVIDENCE_RECORDS: usize = 1_000;
pub const MAX_REFS_PER_EVIDENCE: usize = 100;
pub const MAX_DEPENDENCY_REFS: usize = 10_000;
pub const MAX_IDENTIFIER_BYTES: usize = 80;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FreshnessManifest {
    pub schema_version: u32,
    pub artifacts: Vec<CurrentArtifact>,
    pub evidence: Vec<FrozenEvidence>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CurrentArtifact {
    pub id: String,
    /// Explicit unknown, not a wildcard or a zero digest.
    pub digest: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FrozenEvidence {
    pub id: String,
    pub scope: DependencyScope,
    pub dependencies: Vec<FrozenDependency>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DependencyScope {
    /// The producer declares this dependency list complete; not independently established.
    Declared,
    /// Scope is not known to be complete. Supplied references may still show changes.
    Unknown,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FrozenDependency {
    pub artifact_id: String,
    pub digest: Option<String>,
}

/// "Declared fresh" means only that a nonempty, declared scope has matching
/// supplied digests. It is not a verified evidence validity status.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FreshnessStatus {
    DeclaredFresh,
    Stale,
    Indeterminate,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ReferenceStatus {
    Match,
    Mismatch,
    Indeterminate,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ReferenceReason {
    ArtifactMissing,
    FrozenDigestUnknown,
    CurrentDigestUnknown,
    DigestMismatch,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceReason {
    UnknownScope,
    EmptyDependencies,
    DependencyMismatch,
    DependencyIndeterminate,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ReferenceSummary {
    /// Local reference position in the corresponding evidence record.
    pub ordinal: usize,
    /// Current artifact's 1-based manifest position, or null when absent.
    pub artifact_ordinal: Option<usize>,
    pub status: ReferenceStatus,
    pub reasons: Vec<ReferenceReason>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct FreshnessRecord {
    /// Local evidence position; not a durable identifier across reorderings.
    pub ordinal: usize,
    pub declared_scope: DependencyScope,
    pub status: FreshnessStatus,
    pub reasons: Vec<EvidenceReason>,
    pub dependencies: Vec<ReferenceSummary>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct FreshnessSummary {
    pub schema_version: u32,
    pub status: FreshnessStatus,
    pub artifact_count: usize,
    pub evidence_count: usize,
    pub dependency_count: usize,
    pub declared_fresh_count: usize,
    pub stale_count: usize,
    pub indeterminate_count: usize,
    pub evidence: Vec<FreshnessRecord>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

/// Strict object/leaf shape preflight followed by typed deserialization on the
/// original bytes, not the intermediate map (which may collapse duplicates).
/// Reject positional structs, tagged enum objects and unspecified fields.
/// Failure messages deliberately omit parser details and producer input.
pub fn parse_freshness_manifest(bytes: &[u8]) -> Result<FreshnessManifest> {
    ensure!(
        bytes.len() <= MAX_FRESHNESS_BYTES,
        "freshness manifest exceeds size limit"
    );
    {
        let shape: serde_json::Value = serde_json::from_slice(bytes)
            .map_err(|_| anyhow::anyhow!("invalid freshness manifest JSON"))?;
        ensure!(valid_shape(&shape), "invalid freshness manifest JSON");
    }
    let manifest: FreshnessManifest = serde_json::from_slice(bytes)
        .map_err(|_| anyhow::anyhow!("invalid freshness manifest JSON"))?;
    manifest.validate()?;
    Ok(manifest)
}

fn valid_shape(value: &serde_json::Value) -> bool {
    use serde_json::Value;
    let Some(root) = value.as_object() else {
        return false;
    };
    let digest_or_null = |v: &Value| v.is_null() || v.is_string();
    root.len() == 3
        && root.get("schema_version").and_then(Value::as_u64).is_some()
        && root
            .get("artifacts")
            .and_then(Value::as_array)
            .is_some_and(|items| {
                items.iter().all(|item| {
                    item.as_object().is_some_and(|object| {
                        object.len() == 2
                            && object.get("id").is_some_and(Value::is_string)
                            && object.get("digest").is_some_and(digest_or_null)
                    })
                })
            })
        && root
            .get("evidence")
            .and_then(Value::as_array)
            .is_some_and(|items| {
                items.iter().all(|item| {
                    item.as_object().is_some_and(|object| {
                        object.len() == 3
                            && object.get("id").is_some_and(Value::is_string)
                            && object.get("scope").is_some_and(Value::is_string)
                            && object
                                .get("dependencies")
                                .and_then(Value::as_array)
                                .is_some_and(|refs| {
                                    refs.iter().all(|item| {
                                        item.as_object().is_some_and(|reference| {
                                            reference.len() == 2
                                                && reference
                                                    .get("artifact_id")
                                                    .is_some_and(Value::is_string)
                                                && reference
                                                    .get("digest")
                                                    .is_some_and(digest_or_null)
                                        })
                                    })
                                })
                    })
                })
            })
}

fn valid_id(token: &str) -> bool {
    let bytes = token.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_IDENTIFIER_BYTES
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes.iter().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'.' | b'_' | b'-')
        })
        && !token.contains("..")
        && !token.ends_with('.')
}

fn valid_digest(digest: Option<&str>) -> bool {
    digest.is_none_or(|value| {
        value.len() == 64
            && value
                .bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
    })
}

impl FreshnessManifest {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == FRESHNESS_SCHEMA_VERSION,
            "unsupported freshness manifest version"
        );
        ensure!(
            self.artifacts.len() <= MAX_ARTIFACTS,
            "artifact count exceeds limit"
        );
        ensure!(
            (1..=MAX_EVIDENCE_RECORDS).contains(&self.evidence.len()),
            "invalid evidence count"
        );
        let mut ids = HashSet::with_capacity(self.artifacts.len());
        for artifact in &self.artifacts {
            ensure!(valid_id(&artifact.id), "invalid artifact identifier");
            ensure!(
                valid_digest(artifact.digest.as_deref()),
                "invalid current digest"
            );
            ensure!(
                ids.insert(artifact.id.as_str()),
                "duplicate artifact identifier"
            );
        }
        let mut evidence_ids = HashSet::with_capacity(self.evidence.len());
        let mut reference_count = 0;
        for record in &self.evidence {
            ensure!(valid_id(&record.id), "invalid evidence identifier");
            ensure!(
                evidence_ids.insert(record.id.as_str()),
                "duplicate evidence identifier"
            );
            ensure!(
                record.dependencies.len() <= MAX_REFS_PER_EVIDENCE,
                "dependency count exceeds per-evidence limit"
            );
            reference_count += record.dependencies.len();
            ensure!(
                reference_count <= MAX_DEPENDENCY_REFS,
                "dependency count exceeds manifest limit"
            );
            let mut reference_ids = HashSet::with_capacity(record.dependencies.len());
            for reference in &record.dependencies {
                ensure!(
                    valid_id(&reference.artifact_id),
                    "invalid dependency identifier"
                );
                ensure!(
                    valid_digest(reference.digest.as_deref()),
                    "invalid frozen digest"
                );
                ensure!(
                    reference_ids.insert(reference.artifact_id.as_str()),
                    "duplicate dependency identifier"
                );
            }
        }
        Ok(())
    }
}

fn compare_reference(
    ordinal: usize,
    frozen: &FrozenDependency,
    current: Option<(usize, Option<&str>)>,
) -> ReferenceSummary {
    let mut reasons = Vec::new();
    let artifact_ordinal = current.map(|(ordinal, _)| ordinal);
    let current_digest = match current {
        None => {
            reasons.push(ReferenceReason::ArtifactMissing);
            None
        }
        Some((_, digest)) => digest,
    };
    if frozen.digest.is_none() {
        reasons.push(ReferenceReason::FrozenDigestUnknown);
    }
    if current.is_some() && current_digest.is_none() {
        reasons.push(ReferenceReason::CurrentDigestUnknown);
    }
    let status = match (frozen.digest.as_deref(), current_digest) {
        (Some(old), Some(new)) if old == new => ReferenceStatus::Match,
        (Some(_), Some(_)) => {
            reasons.push(ReferenceReason::DigestMismatch);
            ReferenceStatus::Mismatch
        }
        _ => ReferenceStatus::Indeterminate,
    };
    ReferenceSummary {
        ordinal,
        artifact_ordinal,
        status,
        reasons,
    }
}

fn evaluate_record(
    ordinal: usize,
    record: &FrozenEvidence,
    artifacts: &HashMap<&str, (usize, Option<&str>)>,
) -> FreshnessRecord {
    let dependencies: Vec<_> = record
        .dependencies
        .iter()
        .enumerate()
        .map(|(index, reference)| {
            compare_reference(
                index + 1,
                reference,
                artifacts.get(reference.artifact_id.as_str()).copied(),
            )
        })
        .collect();
    let mismatched = dependencies
        .iter()
        .any(|reference| reference.status == ReferenceStatus::Mismatch);
    let uncertain = dependencies
        .iter()
        .any(|reference| reference.status == ReferenceStatus::Indeterminate);
    let mut reasons = Vec::new();
    if record.scope == DependencyScope::Unknown {
        reasons.push(EvidenceReason::UnknownScope);
    }
    if dependencies.is_empty() {
        reasons.push(EvidenceReason::EmptyDependencies);
    }
    if mismatched {
        reasons.push(EvidenceReason::DependencyMismatch);
    }
    if uncertain {
        reasons.push(EvidenceReason::DependencyIndeterminate);
    }
    // A known mismatch is informative even if another dependency or the complete
    // scope is unknown. Preserve every reason, rather than hiding uncertainty.
    let status = if mismatched {
        FreshnessStatus::Stale
    } else if !reasons.is_empty() {
        FreshnessStatus::Indeterminate
    } else {
        FreshnessStatus::DeclaredFresh
    };
    FreshnessRecord {
        ordinal,
        declared_scope: record.scope,
        status,
        reasons,
        dependencies,
    }
}

/// Evaluate all supplied declarations without altering the original evidence.
/// Unrelated artifacts do not affect a record; lack of a declared complete,
/// nonempty scope prevents freshness. Direct callers are revalidated too.
pub fn evaluate_freshness(manifest: &FreshnessManifest) -> Result<FreshnessSummary> {
    manifest.validate()?;
    let artifacts: HashMap<&str, (usize, Option<&str>)> = manifest
        .artifacts
        .iter()
        .enumerate()
        .map(|(index, artifact)| {
            (
                artifact.id.as_str(),
                (index + 1, artifact.digest.as_deref()),
            )
        })
        .collect();
    let evidence: Vec<_> = manifest
        .evidence
        .iter()
        .enumerate()
        .map(|(index, record)| evaluate_record(index + 1, record, &artifacts))
        .collect();
    let stale_count = evidence
        .iter()
        .filter(|record| record.status == FreshnessStatus::Stale)
        .count();
    let indeterminate_count = evidence
        .iter()
        .filter(|record| record.status == FreshnessStatus::Indeterminate)
        .count();
    let declared_fresh_count = evidence.len() - stale_count - indeterminate_count;
    let status = if stale_count != 0 {
        FreshnessStatus::Stale
    } else if indeterminate_count != 0 {
        FreshnessStatus::Indeterminate
    } else {
        FreshnessStatus::DeclaredFresh
    };
    Ok(FreshnessSummary {
        schema_version: FRESHNESS_SCHEMA_VERSION,
        status,
        artifact_count: manifest.artifacts.len(),
        evidence_count: evidence.len(),
        dependency_count: evidence
            .iter()
            .map(|record| record.dependencies.len())
            .sum(),
        declared_fresh_count,
        stale_count,
        indeterminate_count,
        evidence,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    const A: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    const B: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    fn example() -> Value {
        json!({"schema_version":1,"artifacts":[{"id":"private-artifact","digest":A},{"id":"unused-artifact","digest":B}],"evidence":[{"id":"private-evidence","scope":"declared","dependencies":[{"artifact_id":"private-artifact","digest":A}]}]})
    }
    fn parse(value: &Value) -> Result<FreshnessManifest> {
        parse_freshness_manifest(&serde_json::to_vec(value).unwrap())
    }
    fn evaluate(value: &Value) -> FreshnessSummary {
        let manifest = parse(value).unwrap();
        let before = manifest.clone();
        let report = evaluate_freshness(&manifest).unwrap();
        assert_eq!(manifest, before);
        assert_eq!(report.verification, ImportVerification::UnverifiedImport);
        assert_eq!(report.gate, ImportGate::Indeterminate);
        report
    }

    #[test]
    fn complete_matching_declarations_are_not_independent_verification() {
        let result = evaluate(&example());
        assert_eq!(result.status, FreshnessStatus::DeclaredFresh);
        assert_eq!(result.declared_fresh_count, 1);
        assert_eq!(
            serde_json::to_value(&result).unwrap(),
            json!({
                "schema_version":1,"status":"declared_fresh","artifact_count":2,"evidence_count":1,"dependency_count":1,
                "declared_fresh_count":1,"stale_count":0,"indeterminate_count":0,
                "evidence":[{"ordinal":1,"declared_scope":"declared","status":"declared_fresh","reasons":[],"dependencies":[{"ordinal":1,"artifact_ordinal":1,"status":"match","reasons":[]}]}],
                "verification":"unverified_import","gate":"indeterminate"
            })
        );
    }

    #[test]
    fn unrelated_changed_or_unknown_artifact_does_not_stale_declared_scope() {
        let mut value = example();
        value["artifacts"][1]["digest"] = Value::Null;
        assert_eq!(evaluate(&value).status, FreshnessStatus::DeclaredFresh);
        value["evidence"][0]["scope"] = json!("unknown");
        assert_eq!(evaluate(&value).status, FreshnessStatus::Indeterminate);
    }

    #[test]
    fn digest_mismatch_stale_and_missing_reason_preserved() {
        let mut value = example();
        value["artifacts"][0]["digest"] = json!(B);
        value["evidence"][0]["dependencies"]
            .as_array_mut()
            .unwrap()
            .push(json!({"artifact_id":"absent-artifact","digest":A}));
        let result = evaluate(&value);
        let record = &result.evidence[0];
        assert_eq!(result.status, FreshnessStatus::Stale);
        assert_eq!(
            record.reasons,
            vec![
                EvidenceReason::DependencyMismatch,
                EvidenceReason::DependencyIndeterminate
            ]
        );
        assert_eq!(record.dependencies[0].status, ReferenceStatus::Mismatch);
        assert_eq!(
            record.dependencies[0].reasons,
            vec![ReferenceReason::DigestMismatch]
        );
        assert_eq!(
            record.dependencies[1].status,
            ReferenceStatus::Indeterminate
        );
        assert_eq!(record.dependencies[1].artifact_ordinal, None);
        assert_eq!(
            record.dependencies[1].reasons,
            vec![ReferenceReason::ArtifactMissing]
        );
    }

    #[test]
    fn unknown_scope_can_be_stale_but_never_fresh() {
        let mut value = example();
        value["evidence"][0]["scope"] = json!("unknown");
        assert_eq!(
            evaluate(&value).evidence[0].reasons,
            vec![EvidenceReason::UnknownScope]
        );
        value["artifacts"][0]["digest"] = json!(B);
        let report = evaluate(&value);
        assert_eq!(report.status, FreshnessStatus::Stale);
        assert_eq!(
            report.evidence[0].reasons,
            vec![
                EvidenceReason::UnknownScope,
                EvidenceReason::DependencyMismatch
            ]
        );
    }

    #[test]
    fn empty_scope_does_not_make_a_vacuous_fresh_result() {
        let mut value = example();
        value["evidence"][0]["dependencies"] = json!([]);
        assert_eq!(evaluate(&value).status, FreshnessStatus::Indeterminate);
        assert_eq!(
            evaluate(&value).evidence[0].reasons,
            vec![EvidenceReason::EmptyDependencies]
        );
        value["evidence"][0]["scope"] = json!("unknown");
        assert_eq!(
            evaluate(&value).evidence[0].reasons,
            vec![
                EvidenceReason::UnknownScope,
                EvidenceReason::EmptyDependencies
            ]
        );
    }

    #[test]
    fn explicit_unknown_digests_are_not_equal_or_zero() {
        let mut value = example();
        value["artifacts"][0]["digest"] = Value::Null;
        let report = evaluate(&value);
        assert_eq!(report.status, FreshnessStatus::Indeterminate);
        assert_eq!(
            report.evidence[0].dependencies[0].reasons,
            vec![ReferenceReason::CurrentDigestUnknown]
        );
        value["evidence"][0]["dependencies"][0]["digest"] = Value::Null;
        let report = evaluate(&value);
        assert_eq!(report.status, FreshnessStatus::Indeterminate);
        assert_eq!(
            report.evidence[0].dependencies[0].reasons,
            vec![
                ReferenceReason::FrozenDigestUnknown,
                ReferenceReason::CurrentDigestUnknown
            ]
        );
        value["artifacts"][0]["digest"] = json!("0".repeat(64));
        assert_eq!(
            evaluate(&value).evidence[0].dependencies[0].reasons,
            vec![ReferenceReason::FrozenDigestUnknown]
        );
    }

    #[test]
    fn missing_artifact_and_frozen_unknown_both_reported() {
        let mut value = example();
        value["artifacts"] = json!([]);
        value["evidence"][0]["dependencies"][0]["digest"] = Value::Null;
        let report = evaluate(&value);
        assert_eq!(report.status, FreshnessStatus::Indeterminate);
        assert_eq!(
            report.evidence[0].dependencies[0].reasons,
            vec![
                ReferenceReason::ArtifactMissing,
                ReferenceReason::FrozenDigestUnknown
            ]
        );
        assert_eq!(report.evidence[0].dependencies[0].artifact_ordinal, None);
    }

    #[test]
    fn total_stale_precedence_does_not_erase_other_records() {
        let mut value = example();
        value["evidence"].as_array_mut().unwrap().extend([json!({"id":"stale","scope":"declared","dependencies":[{"artifact_id":"unused-artifact","digest":A}]}),json!({"id":"uncertain","scope":"unknown","dependencies":[]})]);
        let result = evaluate(&value);
        assert_eq!(result.status, FreshnessStatus::Stale);
        assert_eq!(
            (
                result.declared_fresh_count,
                result.stale_count,
                result.indeterminate_count
            ),
            (1, 1, 1)
        );
        assert_eq!(result.dependency_count, 2);
        assert_eq!(result.evidence[1].dependencies[0].artifact_ordinal, Some(2));
        assert_eq!(result.evidence[2].ordinal, 3);
    }

    #[test]
    fn positional_tagged_and_wrong_leaf_types_are_rejected() {
        let value = example();
        assert!(parse(&json!([1, value["artifacts"], value["evidence"]])).is_err());
        let mut copy = value.clone();
        copy["artifacts"][0] = json!(["private-artifact", A]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["evidence"][0] = json!([
            "private-evidence",
            "declared",
            value["evidence"][0]["dependencies"]
        ]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["evidence"][0]["dependencies"][0] = json!(["private-artifact", A]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["evidence"][0]["scope"] = json!({"declared":null});
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["artifacts"][0]["digest"] = json!([]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["evidence"][0]["dependencies"][0]["artifact_id"] = json!(true);
        assert!(parse(&copy).is_err());
        let mut copy = value;
        copy["evidence"][0]["dependencies"][0]
            .as_object_mut()
            .unwrap()
            .remove("digest");
        assert!(parse(&copy).is_err());
    }

    #[test]
    fn duplicate_keys_even_overwritten_by_null_are_rejected() {
        let raw = serde_json::to_string(&example()).unwrap();
        for (old, duplicate) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_versi\\u006fn\":1",
            ),
            (
                "\"scope\":\"declared\"",
                "\"scope\":\"unknown\",\"scope\":\"declared\"",
            ),
            ("\"digest\":", "\"digest\":null,\"digest\":"),
            ("\"evidence\":", "\"evidence\":[],\"evidence\":"),
        ] {
            let altered = raw.replacen(old, duplicate, 1);
            assert_ne!(raw, altered);
            assert!(parse_freshness_manifest(altered.as_bytes()).is_err());
        }
        let mut value = example();
        value["artifacts"][0]["raw"] = json!("private-marker");
        assert!(parse(&value).is_err());
    }

    #[test]
    fn duplicate_ids_and_refs_invalid_even_if_values_differ() {
        let original = example();
        let mut value = original.clone();
        value["artifacts"]
            .as_array_mut()
            .unwrap()
            .push(json!({"id":"private-artifact","digest":B}));
        assert!(parse(&value).is_err());
        let mut value = original.clone();
        let repeated = value["evidence"][0].clone();
        value["evidence"].as_array_mut().unwrap().push(repeated);
        assert!(parse(&value).is_err());
        let mut value = original;
        value["evidence"][0]["dependencies"]
            .as_array_mut()
            .unwrap()
            .push(json!({"artifact_id":"private-artifact","digest":B}));
        assert!(parse(&value).is_err());
    }

    #[test]
    fn id_digest_and_version_formats_are_strict() {
        for id in ["", "UPPER", "../secret", "a..b", "a.", "a/b", "é", "a\n"] {
            let mut value = example();
            value["evidence"][0]["id"] = json!(id);
            assert!(parse(&value).is_err());
        }
        for digest in [
            "a".repeat(63),
            "A".repeat(64),
            "x".repeat(64),
            "a".repeat(65),
        ] {
            let mut value = example();
            value["artifacts"][0]["digest"] = json!(digest);
            assert!(parse(&value).is_err());
        }
        for version in [json!(0), json!(2), json!(1.0), json!("1"), json!(true)] {
            let mut value = example();
            value["schema_version"] = version;
            assert!(parse(&value).is_err());
        }
    }

    #[test]
    fn empty_evidence_invalid_and_reference_limits_enforced_after_direct_construction() {
        let mut value = example();
        value["evidence"] = json!([]);
        assert!(parse(&value).is_err());
        let mut manifest = parse(&example()).unwrap();
        manifest.artifacts = (0..MAX_ARTIFACTS)
            .map(|i| CurrentArtifact {
                id: format!("artifact-{i}"),
                digest: None,
            })
            .collect();
        manifest.evidence = (0..100)
            .map(|i| FrozenEvidence {
                id: format!("record-{i}"),
                scope: DependencyScope::Declared,
                dependencies: (0..100)
                    .map(|j| FrozenDependency {
                        artifact_id: format!("artifact-{j}"),
                        digest: Some(A.into()),
                    })
                    .collect(),
            })
            .collect();
        assert_eq!(
            evaluate_freshness(&manifest).unwrap().dependency_count,
            10_000
        );
        manifest.evidence[0].dependencies.push(FrozenDependency {
            artifact_id: "extra".into(),
            digest: None,
        });
        assert!(evaluate_freshness(&manifest).is_err());
        manifest.evidence[0].dependencies.pop();
        manifest.evidence.push(FrozenEvidence {
            id: "too-many-references".into(),
            scope: DependencyScope::Unknown,
            dependencies: vec![FrozenDependency {
                artifact_id: "one".into(),
                digest: None,
            }],
        });
        assert!(evaluate_freshness(&manifest).is_err());
        manifest.evidence.pop();
        manifest.artifacts.push(CurrentArtifact {
            id: "extra-artifact".into(),
            digest: None,
        });
        assert!(evaluate_freshness(&manifest).is_err());
        manifest.artifacts.pop();
        manifest.evidence = (0..MAX_EVIDENCE_RECORDS + 1)
            .map(|i| FrozenEvidence {
                id: format!("evidence-{i}"),
                scope: DependencyScope::Unknown,
                dependencies: vec![],
            })
            .collect();
        assert!(evaluate_freshness(&manifest).is_err());
    }

    #[test]
    fn wire_size_bound_and_no_raw_input_on_error() {
        let raw = serde_json::to_vec(&example()).unwrap();
        let mut padded = raw.clone();
        padded.resize(MAX_FRESHNESS_BYTES, b' ');
        assert!(parse_freshness_manifest(&padded).is_ok());
        padded.push(b' ');
        assert!(parse_freshness_manifest(&padded).is_err());
        for data in [
            b"{\"private-marker".as_slice(),
            b"{} {}".as_slice(),
            b"\xff\xfe".as_slice(),
        ] {
            let err = parse_freshness_manifest(data).unwrap_err().to_string();
            assert!(!err.contains("private-marker"));
        }
    }

    #[test]
    fn reports_never_echo_private_ids_or_digest_values() {
        let mut value = example();
        value["artifacts"][0]["digest"] = json!(B);
        let report = serde_json::to_string(&evaluate(&value)).unwrap();
        for secret in [
            "private-artifact",
            "unused-artifact",
            "private-evidence",
            A,
            B,
        ] {
            assert!(!report.contains(secret));
        }
    }
}
