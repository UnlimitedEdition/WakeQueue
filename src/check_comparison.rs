//! Declared context comparison for two import-only check runs.
//!
//! Equality is limited to assertions in the v1 envelope. Digests and adapter
//! identity are not independently established here. Nothing in this module
//! proves execution equivalence, ranks candidates, or promotes a gate.
use crate::checks::{evaluate_run, CheckRun, CheckSummary, ImportGate, ImportVerification};
use anyhow::Result;
use serde::Serialize;
use std::collections::BTreeMap;

/// Fixed, ordered vocabulary. Neither differing values nor case identifiers are
/// included in the serialized comparison.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ContextMismatch {
    BaseCommit,
    CriteriaSha256,
    InputSha256,
    EnvironmentSha256,
    AdapterId,
    AdapterVersion,
    ExpectedCases,
}

/// A comparison of declarations, not a statistically fair experiment.
/// The left and right labels denote argument order, not chronology or quality.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct CheckComparison {
    pub declared_context_match: bool,
    pub mismatches: Vec<ContextMismatch>,
    pub left: CheckSummary,
    pub right: CheckSummary,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

/// Revalidate both envelopes and compare their declared contexts. Result
/// coverage and outcomes are preserved as separate aggregate summaries; they
/// are not part of context equality. Adapter identity, declared commit and
/// digests, and the exact expected ID-to-required map must all match. A context
/// match does not attest to the hashes, inputs, measurement or equal resources.
pub fn compare_declared(left: &CheckRun, right: &CheckRun) -> Result<CheckComparison> {
    let left_summary = evaluate_run(left)?;
    let right_summary = evaluate_run(right)?;
    let mut mismatches = Vec::new();
    for (matches, reason) in [
        (
            left.context.base_commit == right.context.base_commit,
            ContextMismatch::BaseCommit,
        ),
        (
            left.context.criteria_sha256 == right.context.criteria_sha256,
            ContextMismatch::CriteriaSha256,
        ),
        (
            left.context.input_sha256 == right.context.input_sha256,
            ContextMismatch::InputSha256,
        ),
        (
            left.context.environment_sha256 == right.context.environment_sha256,
            ContextMismatch::EnvironmentSha256,
        ),
        (
            left.adapter.id == right.adapter.id,
            ContextMismatch::AdapterId,
        ),
        (
            left.adapter.version == right.adapter.version,
            ContextMismatch::AdapterVersion,
        ),
        (expected_equal(left, right), ContextMismatch::ExpectedCases),
    ] {
        if !matches {
            mismatches.push(reason);
        }
    }
    Ok(CheckComparison {
        declared_context_match: mismatches.is_empty(),
        mismatches,
        left: left_summary,
        right: right_summary,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

fn expected_equal(left: &CheckRun, right: &CheckRun) -> bool {
    if left.expected.len() != right.expected.len() {
        return false;
    }
    // Both runs have already rejected duplicate IDs and invalid cases. Build
    // the exact maps, not an order-sensitive list or a count-only comparison.
    // Borrowing the IDs avoids copying opaque producer metadata.
    let left: BTreeMap<&str, bool> = left
        .expected
        .iter()
        .map(|item| (item.id.as_str(), item.required))
        .collect();
    let right: BTreeMap<&str, bool> = right
        .expected
        .iter()
        .map(|item| (item.id.as_str(), item.required))
        .collect();
    left == right
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::checks::{
        parse_run, Criterion, DeclaredVerdict, EvidenceOrigin, EvidenceValidity, ExpectedCheck,
        MAX_CHECK_CASES,
    };
    use serde_json::json;

    fn sample() -> CheckRun {
        parse_run(&serde_json::to_vec(&json!({
            "schema_version": 1,
            "adapter": {"id": "postgres", "version": "0.1.0"},
            "context": {"base_commit": "a".repeat(40), "criteria_sha256": "b".repeat(64), "input_sha256": "c".repeat(64), "environment_sha256": "d".repeat(64)},
            "expected": [{"id": "case-private-1", "required": true}, {"id": "case-private-2", "required": false}],
            "results": [{"id": "case-private-1", "execution": "completed", "criterion": "pass", "evidence": {"origin": "measured", "validity": "verified"}}]
        })).unwrap()).unwrap()
    }

    fn compare_checked(left: &CheckRun, right: &CheckRun) -> CheckComparison {
        let comparison = compare_declared(left, right).unwrap();
        assert_eq!(
            comparison.verification,
            ImportVerification::UnverifiedImport
        );
        assert_eq!(comparison.gate, ImportGate::Indeterminate);
        assert_eq!(comparison.left, evaluate_run(left).unwrap());
        assert_eq!(comparison.right, evaluate_run(right).unwrap());
        assert_eq!(
            comparison.declared_context_match,
            comparison.mismatches.is_empty()
        );
        comparison
    }

    #[test]
    fn matching_context_never_proves_a_winner() {
        let left = sample();
        let mut right = left.clone();
        right.expected.reverse();
        right.results[0].criterion = Criterion::Fail;
        let comparison = compare_checked(&left, &right);
        assert!(comparison.declared_context_match);
        assert_eq!(comparison.left.declared_verdict, DeclaredVerdict::Pass);
        assert_eq!(comparison.right.declared_verdict, DeclaredVerdict::Fail);
        let object = serde_json::to_value(&comparison).unwrap();
        assert_eq!(
            object,
            json!({
                "declared_context_match": true, "mismatches": [],
                "left": {"expected_count": 2,"required_count": 1,"result_count": 1,"missing_required": 0,"skips": 0,"declared_verdict":"pass","verification":"unverified_import","gate":"indeterminate"},
                "right": {"expected_count": 2,"required_count": 1,"result_count": 1,"missing_required": 0,"skips": 0,"declared_verdict":"fail","verification":"unverified_import","gate":"indeterminate"},
                "verification": "unverified_import", "gate": "indeterminate"
            })
        );
    }

    #[test]
    fn each_declared_context_field_is_checked_separately() {
        let left = sample();
        let cases = [
            (ContextMismatch::BaseCommit, {
                let mut r = left.clone();
                r.context.base_commit = "e".repeat(40);
                r
            }),
            (ContextMismatch::CriteriaSha256, {
                let mut r = left.clone();
                r.context.criteria_sha256 = "e".repeat(64);
                r
            }),
            (ContextMismatch::InputSha256, {
                let mut r = left.clone();
                r.context.input_sha256 = "e".repeat(64);
                r
            }),
            (ContextMismatch::EnvironmentSha256, {
                let mut r = left.clone();
                r.context.environment_sha256 = "e".repeat(64);
                r
            }),
            (ContextMismatch::AdapterId, {
                let mut r = left.clone();
                r.adapter.id = "other-adapter".into();
                r
            }),
            (ContextMismatch::AdapterVersion, {
                let mut r = left.clone();
                r.adapter.version = "0.2.0".into();
                r
            }),
            (ContextMismatch::ExpectedCases, {
                let mut r = left.clone();
                r.expected[1].id = "another-case".into();
                r
            }),
        ];
        for (reason, right) in cases {
            let comparison = compare_checked(&left, &right);
            assert!(!comparison.declared_context_match);
            assert_eq!(comparison.mismatches, vec![reason]);
            // Swapping the presentation labels cannot change context match.
            assert_eq!(compare_checked(&right, &left).mismatches, vec![reason]);
        }
    }

    #[test]
    fn equal_counts_do_not_imply_equal_required_case_sets() {
        let left = sample();
        let mut right = left.clone();
        right.expected[0].required = false;
        right.expected[1].required = true;
        let comparison = compare_checked(&left, &right);
        assert_eq!(
            comparison.left.expected_count,
            comparison.right.expected_count
        );
        assert_eq!(
            comparison.left.required_count,
            comparison.right.required_count
        );
        assert_eq!(comparison.mismatches, vec![ContextMismatch::ExpectedCases]);
        right = left.clone();
        right.expected.pop();
        assert_eq!(
            compare_checked(&left, &right).mismatches,
            vec![ContextMismatch::ExpectedCases]
        );
    }

    #[test]
    fn mismatch_order_is_stable_and_metadata_is_not_echoed() {
        let left = sample();
        let mut right = left.clone();
        right.context.base_commit = "e".repeat(40);
        right.context.criteria_sha256 = "e".repeat(64);
        right.context.input_sha256 = "e".repeat(64);
        right.context.environment_sha256 = "e".repeat(64);
        right.adapter.id = "private-adapter".into();
        right.adapter.version = "private-version".into();
        right.expected[1].id = "private-extra-case".into();
        let comparison = compare_checked(&left, &right);
        let output = serde_json::to_string(&comparison).unwrap();
        assert_eq!(
            serde_json::to_value(&comparison.mismatches).unwrap(),
            json!([
                "base_commit",
                "criteria_sha256",
                "input_sha256",
                "environment_sha256",
                "adapter_id",
                "adapter_version",
                "expected_cases"
            ])
        );
        for rejected in [
            &left.context.base_commit,
            &left.context.criteria_sha256,
            &left.context.input_sha256,
            &left.context.environment_sha256,
            &right.context.base_commit,
            &right.context.criteria_sha256,
            &right.adapter.id,
            &right.adapter.version,
            &left.expected[0].id,
            &right.expected[1].id,
        ] {
            assert!(!output.contains(rejected.as_str()));
        }
        for unwanted in ["\"winner\"", "\"savings\"", "\"verified\""] {
            assert!(!output.contains(unwanted));
        }
    }

    #[test]
    fn invalid_constructed_runs_are_revalidated_on_both_sides() {
        let valid = sample();
        for invalid in [
            {
                let mut r = valid.clone();
                r.expected.push(r.expected[0].clone());
                r
            },
            {
                let mut r = valid.clone();
                r.results[0].id = "unexpected-private-case".into();
                r
            },
            {
                let mut r = valid.clone();
                r.context.base_commit = "private-invalid-value".into();
                r
            },
            {
                let mut r = valid.clone();
                r.expected.clear();
                r
            },
        ] {
            for err in [
                compare_declared(&valid, &invalid).unwrap_err(),
                compare_declared(&invalid, &valid).unwrap_err(),
            ] {
                assert!(!err.to_string().contains("private"));
            }
        }
    }

    #[test]
    fn result_coverage_and_evidence_quality_are_not_context_equivalence() {
        let left = sample();
        let mut right = left.clone();
        right.results.clear();
        let comparison = compare_checked(&left, &right);
        assert!(comparison.declared_context_match);
        assert_eq!(comparison.right.missing_required, 1);
        assert_eq!(comparison.right.declared_verdict, DeclaredVerdict::NotRun);
        right = left.clone();
        right.results[0].evidence.origin = EvidenceOrigin::Demo;
        right.results[0].evidence.validity = EvidenceValidity::Stale;
        let comparison = compare_checked(&left, &right);
        assert!(comparison.declared_context_match);
        assert_eq!(
            comparison.right.declared_verdict,
            DeclaredVerdict::Indeterminate
        );
    }

    #[test]
    fn equal_all_optional_sets_do_not_become_pass() {
        let mut left = sample();
        left.expected[0].required = false;
        let mut right = left.clone();
        right.results.clear();
        let comparison = compare_checked(&left, &right);
        assert!(comparison.declared_context_match);
        assert_eq!(
            comparison.left.declared_verdict,
            DeclaredVerdict::Indeterminate
        );
        assert_eq!(comparison.right.declared_verdict, DeclaredVerdict::NotRun);
    }

    #[test]
    fn maximum_expected_set_matches_in_reverse_order() {
        let mut left = sample();
        left.expected = (0..MAX_CHECK_CASES)
            .map(|id| ExpectedCheck {
                id: format!("case-{id}"),
                required: id % 2 == 0,
            })
            .collect();
        left.results.clear();
        let mut right = left.clone();
        right.expected.reverse();
        assert!(compare_checked(&left, &right).declared_context_match);
        right.expected[0].required = !right.expected[0].required;
        assert_eq!(
            compare_checked(&left, &right).mismatches,
            vec![ContextMismatch::ExpectedCases]
        );
    }
}
