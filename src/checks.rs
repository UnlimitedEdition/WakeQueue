//! Import-only v1 evidence contract. A declaration is not a verified test result.
//!
//! All imported assertions, including claims marked measured/verified by the
//! producer, remain unverified. No execution, file access or trust promotion is
//! performed here. IDs and digests are opaque metadata, never file paths.
use anyhow::{ensure, Result};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

pub const CHECK_SCHEMA_VERSION: u32 = 1;
pub const MAX_CHECK_RUN_BYTES: usize = 1024 * 1024;
pub const MAX_CHECK_CASES: usize = 1_000;
pub const MAX_CHECK_TOKEN_BYTES: usize = 80;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CheckRun {
    pub schema_version: u32,
    pub adapter: Adapter,
    pub context: CheckContext,
    pub expected: Vec<ExpectedCheck>,
    pub results: Vec<CheckResult>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Adapter {
    pub id: String,
    pub version: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CheckContext {
    pub base_commit: String,
    pub criteria_sha256: String,
    pub input_sha256: String,
    pub environment_sha256: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExpectedCheck {
    pub id: String,
    pub required: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CheckResult {
    pub id: String,
    pub execution: Execution,
    pub criterion: Criterion,
    pub evidence: CheckEvidence,
    #[serde(default)]
    pub reason_code: Option<ReasonCode>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Execution {
    Completed,
    Blocked,
    Cancelled,
    Timeout,
    NotRun,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Criterion {
    Pass,
    Fail,
    Indeterminate,
    NotApplicable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CheckEvidence {
    pub origin: EvidenceOrigin,
    pub validity: EvidenceValidity,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceOrigin {
    Measured,
    Reported,
    Demo,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceValidity {
    Verified,
    Unverified,
    Missing,
    Stale,
}

/// Fixed vocabulary: no free-text diagnostics enter an imported result.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReasonCode {
    NotApplicable,
    ToolUnavailable,
    EnvironmentUnavailable,
    InputUnavailable,
    InsufficientEvidence,
    Cancelled,
    Timeout,
    Skipped,
    StaleEvidence,
    InvalidEvidence,
    CriterionFailed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DeclaredVerdict {
    Pass,
    Fail,
    Indeterminate,
    NotRun,
    Blocked,
}

/// A successful import confirms only the structure and local consistency of
/// an untrusted declaration. This type has no verified variant by design.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ImportVerification {
    UnverifiedImport,
}

/// The independent gate for this import-only contract cannot be opened.
/// A future trusted verification path must use a distinct contract, rather
/// than deriving authorization from the producer's own evidence fields.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ImportGate {
    Indeterminate,
}

/// No untrusted identifiers, digests, paths or arbitrary data are echoed.
/// Missing required cases count absent IDs only. Skips count explicitly
/// not-run or not-applicable results, including optional cases.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct CheckSummary {
    pub expected_count: usize,
    pub required_count: usize,
    pub result_count: usize,
    pub missing_required: usize,
    pub skips: usize,
    pub declared_verdict: DeclaredVerdict,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

/// Parse a bounded, strict JSON document. First enforce JSON object shapes:
/// Serde derives may also accept positional sequences or externally tagged
/// enum objects, which this wire contract does not allow. Then deserialize the original bytes,
/// never the intermediate value (which can collapse duplicate keys). The
/// typed parser must reject all duplicates and unknown fields. Parser
/// diagnostics are not forwarded because they may contain input.
pub fn parse_run(bytes: &[u8]) -> Result<CheckRun> {
    ensure!(
        bytes.len() <= MAX_CHECK_RUN_BYTES,
        "check run exceeds size limit"
    );
    {
        let shape: serde_json::Value =
            serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!("invalid check run JSON"))?;
        ensure!(check_object_shapes(&shape), "invalid check run JSON");
    }
    let run: CheckRun =
        serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!("invalid check run JSON"))?;
    run.validate()?;
    Ok(run)
}

// The shape pass is only a structural guard; strict field validation is
// performed on the original JSON by the typed deserializer. In particular,
// this function is not a duplicate-key validator.
fn check_object_shapes(value: &serde_json::Value) -> bool {
    use serde_json::Value;
    let Some(root) = object_fields(
        value,
        &[
            "schema_version",
            "adapter",
            "context",
            "expected",
            "results",
        ],
        &[],
    ) else {
        return false;
    };
    root.get("schema_version").and_then(Value::as_u64).is_some()
        && root
            .get("adapter")
            .and_then(|v| object_fields(v, &["id", "version"], &[]))
            .is_some_and(|object| object.values().all(Value::is_string))
        && root
            .get("context")
            .and_then(|v| {
                object_fields(
                    v,
                    &[
                        "base_commit",
                        "criteria_sha256",
                        "input_sha256",
                        "environment_sha256",
                    ],
                    &[],
                )
            })
            .is_some_and(|object| object.values().all(Value::is_string))
        && root
            .get("expected")
            .and_then(Value::as_array)
            .is_some_and(|entries| {
                entries.iter().all(|entry| {
                    object_fields(entry, &["id", "required"], &[]).is_some_and(|object| {
                        object.get("id").is_some_and(Value::is_string)
                            && object.get("required").is_some_and(Value::is_boolean)
                    })
                })
            })
        && root
            .get("results")
            .and_then(Value::as_array)
            .is_some_and(|entries| {
                entries.iter().all(|entry| {
                    object_fields(
                        entry,
                        &["id", "execution", "criterion", "evidence"],
                        &["reason_code"],
                    )
                    .is_some_and(|object| {
                        ["id", "execution", "criterion"]
                            .iter()
                            .all(|key| object.get(*key).is_some_and(Value::is_string))
                            && object
                                .get("evidence")
                                .and_then(|v| object_fields(v, &["origin", "validity"], &[]))
                                .is_some_and(|evidence| evidence.values().all(Value::is_string))
                            && object
                                .get("reason_code")
                                .is_none_or(|reason| reason.is_null() || reason.is_string())
                    })
                })
            })
}

fn object_fields<'a>(
    value: &'a serde_json::Value,
    required: &[&str],
    optional: &[&str],
) -> Option<&'a serde_json::Map<String, serde_json::Value>> {
    let object = value.as_object()?;
    if required.iter().all(|key| object.contains_key(*key))
        && object
            .keys()
            .all(|key| required.contains(&key.as_str()) || optional.contains(&key.as_str()))
    {
        Some(object)
    } else {
        None
    }
}

impl CheckRun {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == CHECK_SCHEMA_VERSION,
            "unsupported check run version"
        );
        ensure!(
            valid_token(&self.adapter.id) && valid_token(&self.adapter.version),
            "invalid adapter identifier or version"
        );
        ensure!(
            matches!(self.context.base_commit.len(), 40 | 64)
                && lower_hex(&self.context.base_commit),
            "invalid base commit"
        );
        for digest in [
            &self.context.criteria_sha256,
            &self.context.input_sha256,
            &self.context.environment_sha256,
        ] {
            ensure!(
                digest.len() == 64 && lower_hex(digest),
                "invalid context digest"
            );
        }
        ensure!(
            (1..=MAX_CHECK_CASES).contains(&self.expected.len()),
            "invalid expected case count"
        );
        ensure!(
            self.results.len() <= MAX_CHECK_CASES,
            "result count exceeds limit"
        );
        let mut ids = HashSet::with_capacity(self.expected.len());
        for expected in &self.expected {
            ensure!(
                valid_token(&expected.id),
                "invalid expected case identifier"
            );
            ensure!(
                ids.insert(expected.id.as_str()),
                "duplicate expected case identifier"
            );
        }
        let mut observed = HashSet::with_capacity(self.results.len());
        for result in &self.results {
            ensure!(valid_token(&result.id), "invalid result identifier");
            ensure!(
                ids.contains(result.id.as_str()),
                "unexpected result identifier"
            );
            ensure!(
                observed.insert(result.id.as_str()),
                "duplicate result identifier"
            );
            result.validate()?;
        }
        Ok(())
    }
}

impl CheckResult {
    fn validate(&self) -> Result<()> {
        // A non-completed attempt has no completed criterion verdict. Evidence
        // of the attempt itself may still be present, e.g. an observed timeout.
        ensure!(
            self.execution == Execution::Completed || self.criterion == Criterion::Indeterminate,
            "inconsistent execution and criterion"
        );
        // NA is a completed applicability decision, not a passed test. A fixed
        // reason is mandatory; required NA never satisfies required coverage.
        ensure!(
            (self.criterion == Criterion::NotApplicable)
                == (self.reason_code == Some(ReasonCode::NotApplicable)),
            "inconsistent applicability reason"
        );
        let consistent = match self.reason_code {
            None | Some(ReasonCode::NotApplicable) => true,
            Some(
                ReasonCode::ToolUnavailable
                | ReasonCode::EnvironmentUnavailable
                | ReasonCode::InputUnavailable,
            ) => self.execution == Execution::Blocked,
            Some(ReasonCode::Cancelled) => self.execution == Execution::Cancelled,
            Some(ReasonCode::Timeout) => self.execution == Execution::Timeout,
            Some(ReasonCode::Skipped) => self.execution == Execution::NotRun,
            Some(ReasonCode::StaleEvidence) => self.evidence.validity == EvidenceValidity::Stale,
            Some(ReasonCode::InvalidEvidence | ReasonCode::InsufficientEvidence) => {
                self.criterion == Criterion::Indeterminate
                    || self.evidence.validity != EvidenceValidity::Verified
            }
            Some(ReasonCode::CriterionFailed) => self.criterion == Criterion::Fail,
        };
        ensure!(consistent, "inconsistent reason code");
        Ok(())
    }

    /// This tests the producer's own current-evidence declaration, not its
    /// independent trustworthiness. Demonstrations are never actual outcomes.
    fn claims_current(&self, criterion: Criterion) -> bool {
        self.execution == Execution::Completed
            && self.criterion == criterion
            && self.evidence.validity == EvidenceValidity::Verified
            && self.evidence.origin != EvidenceOrigin::Demo
    }

    fn is_skip(&self) -> bool {
        self.execution == Execution::NotRun || self.criterion == Criterion::NotApplicable
    }
}

fn valid_token(token: &str) -> bool {
    let bytes = token.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_CHECK_TOKEN_BYTES
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes.iter().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'.' | b'_' | b'-')
        })
        && !token.contains("..")
        && !token.ends_with('.')
}

fn lower_hex(value: &str) -> bool {
    value
        .bytes()
        .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}

/// Summarize producer declarations, not actual application correctness.
///
/// Precedence: current claimed failure, blocked attempt, no attempted case,
/// complete declared pass, otherwise indeterminate. A pass requires at least
/// one required case; every required case must claim a current pass. Optional
/// cases may be absent or explicitly skipped, but other submitted optional
/// outcomes cannot be hidden. In all cases verification and the independent gate
/// remain unverified_import and indeterminate. Directly constructed structs are
/// validated again so callers cannot bypass the import checks.
pub fn evaluate_run(run: &CheckRun) -> Result<CheckSummary> {
    run.validate()?;
    let by_id: HashMap<&str, &CheckResult> = run
        .results
        .iter()
        .map(|result| (result.id.as_str(), result))
        .collect();
    let required_count = run.expected.iter().filter(|case| case.required).count();
    let missing_required = run
        .expected
        .iter()
        .filter(|case| case.required && !by_id.contains_key(case.id.as_str()))
        .count();
    let skips = run.results.iter().filter(|result| result.is_skip()).count();
    let declared_verdict = if run
        .results
        .iter()
        .any(|result| result.claims_current(Criterion::Fail))
    {
        DeclaredVerdict::Fail
    } else if run
        .results
        .iter()
        .any(|result| result.execution == Execution::Blocked)
    {
        DeclaredVerdict::Blocked
    } else if run
        .results
        .iter()
        .all(|result| result.execution == Execution::NotRun)
    {
        // Empty result arrays are accepted, but never evidence of a pass.
        DeclaredVerdict::NotRun
    } else if required_count > 0
        && run
            .expected
            .iter()
            .all(|case| match by_id.get(case.id.as_str()) {
                Some(result) => {
                    result.claims_current(Criterion::Pass) || (!case.required && result.is_skip())
                }
                None => !case.required,
            })
    {
        DeclaredVerdict::Pass
    } else {
        DeclaredVerdict::Indeterminate
    };
    Ok(CheckSummary {
        expected_count: run.expected.len(),
        required_count,
        result_count: run.results.len(),
        missing_required,
        skips,
        declared_verdict,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    fn example() -> Value {
        json!({
            "schema_version": 1,
            "adapter": {"id": "postgres", "version": "0.1.0"},
            "context": {"base_commit": "a".repeat(40), "criteria_sha256": "b".repeat(64), "input_sha256": "c".repeat(64), "environment_sha256": "d".repeat(64)},
            "expected": [{"id": "case-1", "required": true}],
            "results": [{"id": "case-1", "execution": "completed", "criterion": "pass", "evidence": {"origin": "measured", "validity": "verified"}}]
        })
    }

    fn parse(value: &Value) -> Result<CheckRun> {
        parse_run(&serde_json::to_vec(value).unwrap())
    }

    fn summary(value: &Value) -> CheckSummary {
        let result = evaluate_run(&parse(value).unwrap()).unwrap();
        assert_eq!(result.verification, ImportVerification::UnverifiedImport);
        assert_eq!(result.gate, ImportGate::Indeterminate);
        result
    }

    fn add_case(value: &mut Value, required: bool, with_result: bool) {
        value["expected"]
            .as_array_mut()
            .unwrap()
            .push(json!({"id":"case-2", "required":required}));
        if with_result {
            let mut result = value["results"][0].clone();
            result["id"] = json!("case-2");
            value["results"].as_array_mut().unwrap().push(result);
        }
    }

    #[test]
    fn verified_claim_is_not_independently_verified() {
        let value = example();
        let summary = summary(&value);
        assert_eq!(
            serde_json::to_value(summary).unwrap(),
            json!({
                "expected_count": 1, "required_count": 1, "result_count": 1,
                "missing_required": 0, "skips": 0, "declared_verdict": "pass",
                "verification": "unverified_import", "gate": "indeterminate"
            })
        );
    }

    #[test]
    fn empty_manifest_is_invalid_but_no_results_is_not_run() {
        let mut value = example();
        value["results"] = json!([]);
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::NotRun);
        assert_eq!(summary(&value).missing_required, 1);
        value["expected"] = json!([]);
        assert!(parse(&value).is_err());
    }

    #[test]
    fn partial_required_is_indeterminate() {
        let mut value = example();
        add_case(&mut value, true, false);
        let result = summary(&value);
        assert_eq!(result.missing_required, 1);
        assert_eq!(result.skips, 0);
        assert_eq!(result.declared_verdict, DeclaredVerdict::Indeterminate);
    }

    #[test]
    fn all_optional_cannot_declare_pass() {
        let mut value = example();
        value["expected"][0]["required"] = json!(false);
        assert_eq!(
            summary(&value).declared_verdict,
            DeclaredVerdict::Indeterminate
        );
        value["results"] = json!([]);
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::NotRun);
    }

    #[test]
    fn stale_missing_unverified_or_demo_cannot_declare_pass_or_fail() {
        for criterion in ["pass", "fail"] {
            for validity in ["unverified", "missing", "stale"] {
                let mut value = example();
                value["results"][0]["criterion"] = json!(criterion);
                value["results"][0]["evidence"]["validity"] = json!(validity);
                assert_eq!(
                    summary(&value).declared_verdict,
                    DeclaredVerdict::Indeterminate
                );
            }
            let mut value = example();
            value["results"][0]["criterion"] = json!(criterion);
            value["results"][0]["evidence"]["origin"] = json!("demo");
            assert_eq!(
                summary(&value).declared_verdict,
                DeclaredVerdict::Indeterminate
            );
        }
    }

    #[test]
    fn reporting_current_failure_is_declared_fail_only() {
        let mut value = example();
        value["results"][0]["criterion"] = json!("fail");
        value["results"][0]["reason_code"] = json!("criterion_failed");
        value["results"][0]["evidence"]["origin"] = json!("reported");
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::Fail);
    }

    #[test]
    fn execution_status_and_criterion_are_separate() {
        for (execution, verdict) in [
            ("blocked", DeclaredVerdict::Blocked),
            ("cancelled", DeclaredVerdict::Indeterminate),
            ("timeout", DeclaredVerdict::Indeterminate),
            ("not_run", DeclaredVerdict::NotRun),
            ("completed", DeclaredVerdict::Indeterminate),
        ] {
            let mut value = example();
            value["results"][0]["execution"] = json!(execution);
            value["results"][0]["criterion"] = json!("indeterminate");
            assert_eq!(summary(&value).declared_verdict, verdict);
            if execution != "completed" {
                value["results"][0]["criterion"] = json!("pass");
                assert!(parse(&value).is_err());
            }
        }
    }

    #[test]
    fn required_na_and_explicit_skips_do_not_satisfy_coverage() {
        let mut value = example();
        value["results"][0]["criterion"] = json!("not_applicable");
        assert!(parse(&value).is_err());
        value["results"][0]["reason_code"] = json!("not_applicable");
        let result = summary(&value);
        assert_eq!(result.skips, 1);
        assert_eq!(result.missing_required, 0);
        assert_eq!(result.declared_verdict, DeclaredVerdict::Indeterminate);
        value["results"][0]["criterion"] = json!("indeterminate");
        value["results"][0]["execution"] = json!("not_run");
        value["results"][0]["reason_code"] = json!("skipped");
        assert_eq!(summary(&value).skips, 1);
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::NotRun);
    }

    #[test]
    fn optional_missing_or_na_is_not_a_required_success() {
        let mut value = example();
        add_case(&mut value, false, false);
        let result = summary(&value);
        assert_eq!(result.declared_verdict, DeclaredVerdict::Pass);
        assert_eq!(result.expected_count, 2);
        assert_eq!(result.result_count, 1);
        assert_eq!(result.required_count, 1);
        assert_eq!(result.missing_required, 0);
        let mut na = value["results"][0].clone();
        na["id"] = json!("case-2");
        na["criterion"] = json!("not_applicable");
        na["reason_code"] = json!("not_applicable");
        value["results"].as_array_mut().unwrap().push(na);
        assert_eq!(summary(&value).skips, 1);
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::Pass);
    }

    #[test]
    fn optional_failure_is_not_hidden_and_fail_precedes_blocked() {
        let mut value = example();
        add_case(&mut value, false, true);
        value["results"][1]["criterion"] = json!("fail");
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::Fail);
        value["results"][0]["execution"] = json!("blocked");
        value["results"][0]["criterion"] = json!("indeterminate");
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::Fail);
        value["results"][1]["evidence"]["validity"] = json!("stale");
        assert_eq!(summary(&value).declared_verdict, DeclaredVerdict::Blocked);
    }

    #[test]
    fn submitted_optional_uncertainty_is_not_hidden() {
        let mut value = example();
        add_case(&mut value, false, true);
        value["results"][1]["evidence"]["validity"] = json!("stale");
        assert_eq!(
            summary(&value).declared_verdict,
            DeclaredVerdict::Indeterminate
        );
    }

    #[test]
    fn duplicate_conflicting_and_unexpected_ids_are_rejected() {
        let mut value = example();
        value["expected"]
            .as_array_mut()
            .unwrap()
            .push(json!({"id":"case-1", "required":false}));
        assert!(parse(&value).is_err());
        let mut value = example();
        let result = value["results"][0].clone();
        value["results"].as_array_mut().unwrap().push(result);
        assert!(parse(&value).is_err());
        let mut value = example();
        value["results"][0]["id"] = json!("not-expected");
        assert!(parse(&value).is_err());
    }

    #[test]
    fn unknown_fields_and_duplicate_keys_are_never_collapsed() {
        let value = example();
        for path in [vec![], vec!["adapter"], vec!["context"]] {
            let mut copy = value.clone();
            let mut target = &mut copy;
            for key in path {
                target = &mut target[key];
            }
            target["extra"] = json!("do-not-echo-private-data");
            let error = parse(&copy).unwrap_err().to_string();
            assert_eq!(error, "invalid check run JSON");
        }
        let json = serde_json::to_string(&value).unwrap();
        for (old, duplicate) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_version\":1",
            ),
            (
                "\"version\":\"0.1.0\"",
                "\"version\":\"0.1.0\",\"version\":\"0.1.0\"",
            ),
            ("\"required\":true", "\"required\":true,\"required\":false"),
            (
                "\"criterion\":\"pass\"",
                "\"criterion\":\"pass\",\"criteri\\u006fn\":\"fail\"",
            ),
            (
                "\"origin\":\"measured\"",
                "\"origin\":\"measured\",\"origin\":\"reported\"",
            ),
            (
                "\"execution\":\"completed\"",
                "\"execution\":\"completed\",\"reason_code\":null,\"reason_code\":null",
            ),
        ] {
            let malformed = json.replacen(old, duplicate, 1);
            assert_ne!(malformed, json);
            assert!(parse_run(malformed.as_bytes()).is_err());
        }
        for path in ["expected", "results"] {
            let mut copy = value.clone();
            copy[path][0]["extra"] = json!(true);
            assert!(parse(&copy).is_err());
        }
        let mut copy = value.clone();
        copy["results"][0]["evidence"]["extra"] = json!(true);
        assert!(parse(&copy).is_err());
    }

    #[test]
    fn positional_sequences_are_rejected_at_every_struct_boundary() {
        let value = example();
        let positional = json!([
            1,
            value["adapter"],
            value["context"],
            value["expected"],
            value["results"]
        ]);
        assert!(parse(&positional).is_err());
        let mut copy = value.clone();
        copy["adapter"] = json!(["postgres", "0.1.0"]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        let c = &value["context"];
        copy["context"] = json!([
            c["base_commit"],
            c["criteria_sha256"],
            c["input_sha256"],
            c["environment_sha256"]
        ]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["expected"][0] = json!(["case-1", true]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["results"][0] = json!([
            "case-1",
            "completed",
            "pass",
            value["results"][0]["evidence"],
            null
        ]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["results"][0]["evidence"] = json!(["measured", "verified"]);
        assert!(parse(&copy).is_err());
    }

    #[test]
    fn tagged_enum_objects_are_rejected_at_every_enum_boundary() {
        for (field, tagged) in [
            ("execution", json!({"completed":null})),
            ("criterion", json!({"pass":null})),
        ] {
            let mut value = example();
            value["results"][0][field] = tagged;
            assert!(parse(&value).is_err());
        }
        for (field, tagged) in [
            ("origin", json!({"reported":null})),
            ("validity", json!({"verified":null})),
        ] {
            let mut value = example();
            value["results"][0]["evidence"][field] = tagged;
            assert!(parse(&value).is_err());
        }
        let mut value = example();
        value["results"][0]["criterion"] = json!("fail");
        value["results"][0]["reason_code"] = json!({"criterion_failed":null});
        assert!(parse(&value).is_err());
    }

    #[test]
    fn nested_leaf_types_must_match_the_wire_contract() {
        for (field, invalid) in [("id", json!(1)), ("version", json!(false))] {
            let mut value = example();
            value["adapter"][field] = invalid;
            assert!(parse(&value).is_err());
        }
        for field in [
            "base_commit",
            "criteria_sha256",
            "input_sha256",
            "environment_sha256",
        ] {
            let mut value = example();
            value["context"][field] = json!(null);
            assert!(parse(&value).is_err());
        }
        let mut value = example();
        value["expected"][0]["required"] = json!("true");
        assert!(parse(&value).is_err());
        let mut value = example();
        value["results"][0]["id"] = json!(["case-1"]);
        assert!(parse(&value).is_err());
    }

    #[test]
    fn valid_last_shape_does_not_erase_an_earlier_duplicate() {
        let value = example();
        let raw = serde_json::to_string(&value).unwrap();
        let attacker = raw.replacen(
            "\"adapter\":",
            "\"adapter\":[\"postgres\",\"0.1.0\"],\"adapter\":",
            1,
        );
        assert_ne!(raw, attacker);
        // In a map-based parser, the second value could silently replace the
        // array. The original bytes must still be rejected as a duplicate.
        let collapsed: serde_json::Value = serde_json::from_str(&attacker).unwrap();
        assert!(check_object_shapes(&collapsed));
        assert!(parse_run(attacker.as_bytes()).is_err());
    }

    #[test]
    fn token_and_digest_constraints() {
        for id in [
            "",
            "../etc",
            "case..one",
            "case.",
            "UPPER",
            "x/y",
            "x\\y",
            "x\n",
            "é",
        ] {
            let mut value = example();
            value["adapter"]["id"] = json!(id);
            assert!(parse(&value).is_err());
        }
        let mut value = example();
        value["adapter"]["id"] = json!("a".repeat(MAX_CHECK_TOKEN_BYTES));
        value["context"]["base_commit"] = json!("e".repeat(64));
        assert!(parse(&value).is_ok());
        value["adapter"]["id"] = json!("a".repeat(MAX_CHECK_TOKEN_BYTES + 1));
        assert!(parse(&value).is_err());
        for digest in ["A".repeat(64), "x".repeat(64), "a".repeat(63)] {
            let mut value = example();
            value["context"]["input_sha256"] = json!(digest);
            assert!(parse(&value).is_err());
        }
    }

    #[test]
    fn reason_contradictions_are_rejected_and_null_is_allowed() {
        for reason in [
            "not_applicable",
            "tool_unavailable",
            "environment_unavailable",
            "input_unavailable",
            "cancelled",
            "timeout",
            "skipped",
            "stale_evidence",
            "criterion_failed",
            "invalid_evidence",
            "insufficient_evidence",
            "arbitrary_value",
        ] {
            let mut value = example();
            value["results"][0]["reason_code"] = json!(reason);
            assert!(
                parse(&value).is_err(),
                "unexpected accepted reason: {reason}"
            );
        }
        let mut value = example();
        value["results"][0]["reason_code"] = Value::Null;
        assert!(parse(&value).is_ok());
    }

    #[test]
    fn parser_limits_and_revalidation_of_direct_structs() {
        let original = serde_json::to_vec(&example()).unwrap();
        let mut padded = original.clone();
        padded.resize(MAX_CHECK_RUN_BYTES, b' ');
        assert!(parse_run(&padded).is_ok());
        padded.push(b' ');
        assert!(parse_run(&padded).is_err());
        let mut malformed = original.clone();
        malformed.extend_from_slice(b"{} ");
        assert!(parse_run(&malformed).is_err());
        let mut run = parse_run(&original).unwrap();
        run.expected = (0..MAX_CHECK_CASES)
            .map(|n| ExpectedCheck {
                id: format!("case-{n}"),
                required: true,
            })
            .collect();
        run.results.clear();
        assert!(evaluate_run(&run).is_ok());
        run.expected.push(ExpectedCheck {
            id: "extra".into(),
            required: true,
        });
        assert!(evaluate_run(&run).is_err());
    }
}
