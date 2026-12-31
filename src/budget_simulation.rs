//! Replay a bounded declaration of budget reservation and usage events.
//!
//! This is a pure simulation, not a spending authority, provider metering,
//! execution engine, billing ledger or concurrent reservation service. Unknown
//! consumption and failed reconciliation lock subsequent simulated admissions;
//! existing accepted reservations may still be settled or released explicitly.
use crate::checks::{ImportGate, ImportVerification};
use anyhow::{ensure, Result};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

pub const BUDGET_SCHEMA_VERSION: u32 = 1;
pub const MAX_BUDGET_BYTES: usize = 1024 * 1024;
pub const MAX_BUDGET_EVENTS: usize = 1_000;
pub const MAX_BUDGET_ID_BYTES: usize = 80;
/// Per input dimension, not an upper bound on the sum of observed overruns.
pub const MAX_RESOURCE_VALUE: u64 = 1_000_000_000_000;

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Resources {
    pub tokens: u64,
    pub usd_micros: u64,
    pub runtime_ms: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeclaredUsage {
    pub tokens: Option<u64>,
    pub usd_micros: Option<u64>,
    pub runtime_ms: Option<u64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BudgetEventKind {
    Reserve,
    Settle,
    Release,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BudgetEvent {
    pub event_id: String,
    pub attempt_id: String,
    pub kind: BudgetEventKind,
    pub amount: DeclaredUsage,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BudgetManifest {
    pub schema_version: u32,
    pub total_cap: Resources,
    pub per_attempt_cap: Resources,
    /// Input order is the declared event order. There is no ambient clock.
    pub events: Vec<BudgetEvent>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum BudgetDimension {
    Tokens,
    UsdMicros,
    RuntimeMs,
}

const DIMENSIONS: [BudgetDimension; 3] = [
    BudgetDimension::Tokens,
    BudgetDimension::UsdMicros,
    BudgetDimension::RuntimeMs,
];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum BudgetReasonCode {
    DuplicateAttempt,
    AdmissionLocked,
    PerAttemptCapExceeded,
    TotalCommitmentCapExceeded,
    AttemptNotReserved,
    AttemptNotOpen,
    UsageExceedsReservation,
    UsageUnknown,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct BudgetReason {
    pub code: BudgetReasonCode,
    /// Empty for state-transition reasons. Otherwise fixed order of dimensions.
    pub dimensions: Vec<BudgetDimension>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum BudgetEventOutcome {
    Reserved,
    Denied,
    Settled,
    SettledWithIssues,
    Released,
    ReconciliationFailed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum BudgetVerdict {
    WithinDeclaredCaps,
    Denied,
    Overrun,
    Indeterminate,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct BudgetEventReport {
    /// One-based positions in this exact manifest, never durable identifiers.
    pub event_ordinal: usize,
    /// One-based first-appearance order of the declared attempt IDs.
    pub attempt_ordinal: usize,
    pub kind: BudgetEventKind,
    pub outcome: BudgetEventOutcome,
    pub reasons: Vec<BudgetReason>,
    pub admission_locked_after: bool,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct BudgetEventCounts {
    pub reservations_accepted: usize,
    pub reservations_denied: usize,
    /// Valid settlements, including incomplete/overrun declarations.
    pub settlements_accepted: usize,
    pub settlements_with_unknown_usage: usize,
    pub settlements_observing_overrun: usize,
    pub releases_accepted: usize,
    pub reconciliation_failures: usize,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct UnknownUsageCounts {
    pub tokens: usize,
    pub usd_micros: usize,
    pub runtime_ms: usize,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct BudgetSummary {
    pub schema_version: u32,
    pub event_count: usize,
    pub attempt_count: usize,
    pub counts: BudgetEventCounts,
    pub open_attempt_count: usize,
    pub unresolved_attempt_count: usize,
    /// Observed unknown dimensions of valid but incomplete settlements.
    /// Failed reconciliation is reported separately and may also be unaccounted.
    pub unknown_settlement_counts_by_dimension: UnknownUsageCounts,
    /// Known amounts from valid settlements only; not an invoice or upper bound.
    pub known_spent: Resources,
    /// Holds for accepted attempts that have not reached a terminal event.
    pub open_reservations: Resources,
    /// Retained reservation for each unknown dimension of accepted settlements.
    pub unresolved_holds: Resources,
    /// Known spent + open reservations + unresolved holds. This is a declared
    /// accounting commitment, NOT an upper bound on actual unknown consumption.
    pub declared_commitment: Resources,
    /// Available declared capacity, not authority to spend. Null whenever
    /// admission is locked; it cannot suggest unknown spending is zero.
    pub remaining_declared_capacity: Option<Resources>,
    pub admission_locked: bool,
    pub declared_verdict: BudgetVerdict,
    pub events: Vec<BudgetEventReport>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

impl Resources {
    fn values(self) -> [u64; 3] {
        [self.tokens, self.usd_micros, self.runtime_ms]
    }

    fn checked_add(self, other: Self) -> Result<Self> {
        self.combine(other, u64::checked_add)
    }

    fn checked_sub(self, other: Self) -> Result<Self> {
        self.combine(other, u64::checked_sub)
    }

    fn combine(self, other: Self, op: fn(u64, u64) -> Option<u64>) -> Result<Self> {
        let [left_tokens, left_usd, left_ms] = self.values();
        let [right_tokens, right_usd, right_ms] = other.values();
        let error = || anyhow::anyhow!("budget accounting arithmetic failed");
        Ok(Self {
            tokens: op(left_tokens, right_tokens).ok_or_else(error)?,
            usd_micros: op(left_usd, right_usd).ok_or_else(error)?,
            runtime_ms: op(left_ms, right_ms).ok_or_else(error)?,
        })
    }

    fn exceeding(self, cap: Self) -> Vec<BudgetDimension> {
        DIMENSIONS
            .into_iter()
            .zip(self.values().into_iter().zip(cap.values()))
            .filter_map(|(dimension, (amount, limit))| (amount > limit).then_some(dimension))
            .collect()
    }

    fn valid(self) -> bool {
        self.values().iter().all(|v| *v <= MAX_RESOURCE_VALUE)
    }
}

impl DeclaredUsage {
    fn values(self) -> [Option<u64>; 3] {
        [self.tokens, self.usd_micros, self.runtime_ms]
    }

    fn complete(self) -> bool {
        self.values().iter().all(Option::is_some)
    }

    fn valid(self) -> bool {
        self.values()
            .into_iter()
            .flatten()
            .all(|v| v <= MAX_RESOURCE_VALUE)
    }

    /// Lower-bound known contribution; unknown dimensions must be tracked and
    /// held separately (never use this projection alone for admission).
    fn known_contribution(self) -> Resources {
        Resources {
            tokens: self.tokens.unwrap_or(0),
            usd_micros: self.usd_micros.unwrap_or(0),
            runtime_ms: self.runtime_ms.unwrap_or(0),
        }
    }

    fn retained_hold(self, reservation: Resources) -> Resources {
        Resources {
            tokens: if self.tokens.is_none() {
                reservation.tokens
            } else {
                0
            },
            usd_micros: if self.usd_micros.is_none() {
                reservation.usd_micros
            } else {
                0
            },
            runtime_ms: if self.runtime_ms.is_none() {
                reservation.runtime_ms
            } else {
                0
            },
        }
    }

    fn unknown_dimensions(self) -> Vec<BudgetDimension> {
        DIMENSIONS
            .into_iter()
            .zip(self.values())
            .filter_map(|(dimension, amount)| amount.is_none().then_some(dimension))
            .collect()
    }
}

/// Reject alternate Serde encodings (positional arrays, tagged enum objects,
/// omitted nullable fields); then deserialize the original bytes, so duplicate
/// members are rejected rather than collapsed. Never return raw diagnostics.
pub fn parse_budget_manifest(bytes: &[u8]) -> Result<BudgetManifest> {
    const INVALID_JSON: &str = "invalid budget manifest JSON";
    ensure!(
        bytes.len() <= MAX_BUDGET_BYTES,
        "budget manifest exceeds size limit"
    );
    {
        let shape: serde_json::Value =
            serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID_JSON))?;
        ensure!(valid_shape(&shape), INVALID_JSON);
    }
    let manifest: BudgetManifest =
        serde_json::from_slice(bytes).map_err(|_| anyhow::anyhow!(INVALID_JSON))?;
    manifest.validate()?;
    Ok(manifest)
}

fn resources_shape(value: &serde_json::Value, nullable: bool) -> bool {
    value.as_object().is_some_and(|object| {
        object.len() == 3
            && ["tokens", "usd_micros", "runtime_ms"].iter().all(|field| {
                object
                    .get(*field)
                    .is_some_and(|v| v.as_u64().is_some() || (nullable && v.is_null()))
            })
    })
}

fn valid_shape(value: &serde_json::Value) -> bool {
    use serde_json::Value;
    let Some(root) = value.as_object() else {
        return false;
    };
    root.len() == 4
        && root.get("schema_version").and_then(Value::as_u64).is_some()
        && ["total_cap", "per_attempt_cap"]
            .iter()
            .all(|field| root.get(*field).is_some_and(|v| resources_shape(v, false)))
        && root
            .get("events")
            .and_then(Value::as_array)
            .is_some_and(|events| {
                events.iter().all(|value| {
                    value.as_object().is_some_and(|object| {
                        object.len() == 4
                            && ["event_id", "attempt_id", "kind"]
                                .iter()
                                .all(|field| object.get(*field).is_some_and(Value::is_string))
                            && object
                                .get("amount")
                                .is_some_and(|v| resources_shape(v, true))
                    })
                })
            })
}

fn valid_id(token: &str) -> bool {
    let bytes = token.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_BUDGET_ID_BYTES
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes.iter().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'.' | b'_' | b'-')
        })
        && !token.contains("..")
        && !token.ends_with('.')
}

impl BudgetManifest {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == BUDGET_SCHEMA_VERSION,
            "unsupported budget manifest version"
        );
        ensure!(
            self.total_cap.valid() && self.per_attempt_cap.valid(),
            "budget cap exceeds value limit"
        );
        ensure!(
            self.events.len() <= MAX_BUDGET_EVENTS,
            "budget event count exceeds limit"
        );
        let mut event_ids = HashSet::with_capacity(self.events.len());
        for event in &self.events {
            ensure!(
                valid_id(&event.event_id) && valid_id(&event.attempt_id),
                "invalid budget identifier"
            );
            ensure!(
                event_ids.insert(event.event_id.as_str()),
                "duplicate budget event identifier"
            );
            ensure!(event.amount.valid(), "budget amount exceeds value limit");
            match event.kind {
                BudgetEventKind::Reserve => ensure!(
                    event.amount.complete(),
                    "reservation requires known amounts"
                ),
                BudgetEventKind::Release => ensure!(
                    event.amount.complete()
                        && event.amount.known_contribution() == Resources::default(),
                    "release requires explicit zero consumption"
                ),
                BudgetEventKind::Settle => {}
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Copy)]
enum AttemptState {
    Open(Resources),
    Denied,
    Settled,
    Unresolved,
    Released,
    // Settlement/release was declared without an accepted reservation.
    Unreserved,
}

#[derive(Debug, Clone, Copy)]
struct Attempt {
    ordinal: usize,
    state: AttemptState,
}

#[derive(Default)]
struct Ledger {
    known_spent: Resources,
    open_reservations: Resources,
    unresolved_holds: Resources,
    unknown_counts: UnknownUsageCounts,
    counts: BudgetEventCounts,
    admission_locked: bool,
    ever_overrun: bool,
}

impl Ledger {
    fn commitment(&self) -> Result<Resources> {
        self.known_spent
            .checked_add(self.open_reservations)?
            .checked_add(self.unresolved_holds)
    }

    fn reserve(
        &mut self,
        amount: Resources,
        total_cap: Resources,
        per_attempt_cap: Resources,
        previous: Option<Attempt>,
        reasons: &mut Vec<BudgetReason>,
    ) -> Result<BudgetEventOutcome> {
        if previous.is_some() {
            add_state_reason(reasons, BudgetReasonCode::DuplicateAttempt);
        }
        if self.admission_locked {
            add_state_reason(reasons, BudgetReasonCode::AdmissionLocked);
        }
        add_dimension_reason(
            reasons,
            BudgetReasonCode::PerAttemptCapExceeded,
            amount.exceeding(per_attempt_cap),
        );
        add_dimension_reason(
            reasons,
            BudgetReasonCode::TotalCommitmentCapExceeded,
            self.commitment()?.checked_add(amount)?.exceeding(total_cap),
        );
        if !reasons.is_empty() {
            self.counts.reservations_denied += 1;
            return Ok(BudgetEventOutcome::Denied);
        }
        self.open_reservations = self.open_reservations.checked_add(amount)?;
        self.counts.reservations_accepted += 1;
        Ok(BudgetEventOutcome::Reserved)
    }

    fn settle(
        &mut self,
        reservation: Resources,
        amount: DeclaredUsage,
        total_cap: Resources,
        per_attempt_cap: Resources,
        reasons: &mut Vec<BudgetReason>,
    ) -> Result<BudgetEventOutcome> {
        let known = amount.known_contribution();
        // Remove this open reservation once; retain the hold on unknown
        // dimensions and account known consumption, even when over budget.
        self.open_reservations = self.open_reservations.checked_sub(reservation)?;
        self.unresolved_holds = self
            .unresolved_holds
            .checked_add(amount.retained_hold(reservation))?;
        self.known_spent = self.known_spent.checked_add(known)?;
        self.counts.settlements_accepted += 1;

        add_dimension_reason(
            reasons,
            BudgetReasonCode::UsageExceedsReservation,
            known.exceeding(reservation),
        );
        add_dimension_reason(
            reasons,
            BudgetReasonCode::PerAttemptCapExceeded,
            known.exceeding(per_attempt_cap),
        );
        add_dimension_reason(
            reasons,
            BudgetReasonCode::TotalCommitmentCapExceeded,
            self.commitment()?.exceeding(total_cap),
        );
        if !reasons.is_empty() {
            self.ever_overrun = true;
            self.counts.settlements_observing_overrun += 1;
        }

        let unknown = amount.unknown_dimensions();
        if !unknown.is_empty() {
            self.counts.settlements_with_unknown_usage += 1;
            for dimension in &unknown {
                match dimension {
                    BudgetDimension::Tokens => self.unknown_counts.tokens += 1,
                    BudgetDimension::UsdMicros => self.unknown_counts.usd_micros += 1,
                    BudgetDimension::RuntimeMs => self.unknown_counts.runtime_ms += 1,
                }
            }
            add_dimension_reason(reasons, BudgetReasonCode::UsageUnknown, unknown);
        }
        if reasons.is_empty() {
            Ok(BudgetEventOutcome::Settled)
        } else {
            self.admission_locked = true;
            Ok(BudgetEventOutcome::SettledWithIssues)
        }
    }

    fn release(&mut self, reservation: Resources) -> Result<()> {
        // The manifest has already validated an explicit zero declaration.
        self.open_reservations = self.open_reservations.checked_sub(reservation)?;
        self.counts.releases_accepted += 1;
        Ok(())
    }

    fn reconciliation_failed(
        &mut self,
        previous: Option<Attempt>,
        reasons: &mut Vec<BudgetReason>,
    ) -> BudgetEventOutcome {
        add_state_reason(
            reasons,
            if matches!(
                previous,
                None | Some(Attempt {
                    state: AttemptState::Denied | AttemptState::Unreserved,
                    ..
                })
            ) {
                BudgetReasonCode::AttemptNotReserved
            } else {
                BudgetReasonCode::AttemptNotOpen
            },
        );
        // Never apply a duplicate/uncorrelated settlement or release to known
        // totals. Actual consumption on such an event cannot be reconstructed.
        self.counts.reconciliation_failures += 1;
        self.admission_locked = true;
        BudgetEventOutcome::ReconciliationFailed
    }
}

fn add_dimension_reason(
    reasons: &mut Vec<BudgetReason>,
    code: BudgetReasonCode,
    dimensions: Vec<BudgetDimension>,
) {
    if !dimensions.is_empty() {
        reasons.push(BudgetReason { code, dimensions });
    }
}

fn add_state_reason(reasons: &mut Vec<BudgetReason>, code: BudgetReasonCode) {
    reasons.push(BudgetReason {
        code,
        dimensions: Vec::new(),
    });
}

/// Replay declarations in supplied order. An accepted reservation must fit each
/// dimension of both caps; failed reservations do not mutate existing holds.
/// Unknown usage, a failed reconciliation or observed known overrun prevents
/// further admissions but never erases earlier accounting or evidence.
pub fn evaluate_budget(manifest: &BudgetManifest) -> Result<BudgetSummary> {
    manifest.validate()?;
    let mut ledger = Ledger::default();
    let mut attempts: HashMap<&str, Attempt> = HashMap::with_capacity(manifest.events.len());
    let mut events = Vec::with_capacity(manifest.events.len());
    for (index, event) in manifest.events.iter().enumerate() {
        let previous = attempts.get(event.attempt_id.as_str()).copied();
        let attempt_ordinal = previous.map_or(attempts.len() + 1, |record| record.ordinal);
        let mut reasons = Vec::new();
        let (outcome, state) = match event.kind {
            BudgetEventKind::Reserve => {
                let amount = event.amount.known_contribution();
                let outcome = ledger.reserve(
                    amount,
                    manifest.total_cap,
                    manifest.per_attempt_cap,
                    previous,
                    &mut reasons,
                )?;
                let state = if outcome == BudgetEventOutcome::Reserved {
                    AttemptState::Open(amount)
                } else {
                    previous.map_or(AttemptState::Denied, |record| record.state)
                };
                (outcome, state)
            }
            BudgetEventKind::Settle => {
                if let Some(Attempt {
                    state: AttemptState::Open(reservation),
                    ..
                }) = previous
                {
                    let outcome = ledger.settle(
                        reservation,
                        event.amount,
                        manifest.total_cap,
                        manifest.per_attempt_cap,
                        &mut reasons,
                    )?;
                    let state = if event.amount.complete() {
                        AttemptState::Settled
                    } else {
                        AttemptState::Unresolved
                    };
                    (outcome, state)
                } else {
                    let outcome = ledger.reconciliation_failed(previous, &mut reasons);
                    (
                        outcome,
                        previous.map_or(AttemptState::Unreserved, |record| record.state),
                    )
                }
            }
            BudgetEventKind::Release => {
                if let Some(Attempt {
                    state: AttemptState::Open(reservation),
                    ..
                }) = previous
                {
                    ledger.release(reservation)?;
                    (BudgetEventOutcome::Released, AttemptState::Released)
                } else {
                    let outcome = ledger.reconciliation_failed(previous, &mut reasons);
                    (
                        outcome,
                        previous.map_or(AttemptState::Unreserved, |record| record.state),
                    )
                }
            }
        };
        attempts.insert(
            event.attempt_id.as_str(),
            Attempt {
                ordinal: attempt_ordinal,
                state,
            },
        );
        events.push(BudgetEventReport {
            event_ordinal: index + 1,
            attempt_ordinal,
            kind: event.kind,
            outcome,
            reasons,
            admission_locked_after: ledger.admission_locked,
        });
    }

    let open_attempt_count = attempts
        .values()
        .filter(|a| matches!(a.state, AttemptState::Open(_)))
        .count();
    let unresolved_attempt_count = attempts
        .values()
        .filter(|a| matches!(a.state, AttemptState::Unresolved))
        .count();
    let declared_verdict = if ledger.ever_overrun {
        BudgetVerdict::Overrun
    } else if ledger.admission_locked || open_attempt_count > 0 || manifest.events.is_empty() {
        BudgetVerdict::Indeterminate
    } else if ledger.counts.reservations_denied > 0 {
        BudgetVerdict::Denied
    } else {
        BudgetVerdict::WithinDeclaredCaps
    };
    let commitment = ledger.commitment()?;
    let remaining_declared_capacity = if ledger.admission_locked {
        None
    } else {
        Some(manifest.total_cap.checked_sub(commitment)?)
    };
    Ok(BudgetSummary {
        schema_version: BUDGET_SCHEMA_VERSION,
        event_count: events.len(),
        attempt_count: attempts.len(),
        counts: ledger.counts,
        open_attempt_count,
        unresolved_attempt_count,
        unknown_settlement_counts_by_dimension: ledger.unknown_counts,
        known_spent: ledger.known_spent,
        open_reservations: ledger.open_reservations,
        unresolved_holds: ledger.unresolved_holds,
        declared_commitment: commitment,
        remaining_declared_capacity,
        admission_locked: ledger.admission_locked,
        declared_verdict,
        events,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    fn resources(tokens: u64, usd_micros: u64, runtime_ms: u64) -> Resources {
        Resources {
            tokens,
            usd_micros,
            runtime_ms,
        }
    }

    fn usage(
        tokens: Option<u64>,
        usd_micros: Option<u64>,
        runtime_ms: Option<u64>,
    ) -> DeclaredUsage {
        DeclaredUsage {
            tokens,
            usd_micros,
            runtime_ms,
        }
    }

    fn event(
        id: usize,
        attempt: &str,
        kind: BudgetEventKind,
        amount: DeclaredUsage,
    ) -> BudgetEvent {
        BudgetEvent {
            event_id: format!("event-{id}"),
            attempt_id: attempt.to_string(),
            kind,
            amount,
        }
    }

    fn known_event(
        id: usize,
        attempt: &str,
        kind: BudgetEventKind,
        tokens: u64,
        usd: u64,
        ms: u64,
    ) -> BudgetEvent {
        event(id, attempt, kind, usage(Some(tokens), Some(usd), Some(ms)))
    }

    fn manifest(events: Vec<BudgetEvent>) -> BudgetManifest {
        BudgetManifest {
            schema_version: 1,
            total_cap: resources(100, 100, 100),
            per_attempt_cap: resources(80, 80, 80),
            events,
        }
    }

    fn simulate(events: Vec<BudgetEvent>) -> BudgetSummary {
        let input = manifest(events);
        let bytes = serde_json::to_vec(&input).unwrap();
        evaluate_budget(&parse_budget_manifest(&bytes).unwrap()).unwrap()
    }

    fn outcomes(report: &BudgetSummary) -> Vec<BudgetEventOutcome> {
        report.events.iter().map(|e| e.outcome).collect()
    }

    fn reason(code: BudgetReasonCode, dimensions: &[BudgetDimension]) -> BudgetReason {
        BudgetReason {
            code,
            dimensions: dimensions.to_vec(),
        }
    }

    #[test]
    fn exact_fit_and_unused_capacity_reclaimed() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 60, 60, 60),
            known_event(2, "b", BudgetEventKind::Reserve, 40, 40, 40),
            known_event(3, "a", BudgetEventKind::Settle, 50, 30, 10),
            known_event(4, "b", BudgetEventKind::Release, 0, 0, 0),
            known_event(5, "c", BudgetEventKind::Reserve, 50, 70, 80),
            known_event(6, "c", BudgetEventKind::Settle, 50, 70, 80),
        ]);
        assert_eq!(r.declared_verdict, BudgetVerdict::WithinDeclaredCaps);
        assert_eq!(r.counts.reservations_accepted, 3);
        assert_eq!(r.counts.settlements_accepted, 2);
        assert_eq!(r.counts.releases_accepted, 1);
        assert_eq!(r.known_spent, resources(100, 100, 90));
        assert_eq!(r.declared_commitment, r.known_spent);
        assert_eq!(r.remaining_declared_capacity, Some(resources(0, 0, 10)));
        assert_eq!(r.open_attempt_count, 0);
        assert_eq!(r.gate, ImportGate::Indeterminate);
        assert_eq!(r.verification, ImportVerification::UnverifiedImport);
    }

    #[test]
    fn each_per_attempt_dimension_checked_and_no_partial_hold() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 81, 0, 1),
            known_event(2, "b", BudgetEventKind::Reserve, 0, 81, 1),
            known_event(3, "c", BudgetEventKind::Reserve, 0, 1, 81),
        ]);
        assert_eq!(r.declared_verdict, BudgetVerdict::Denied);
        assert_eq!(r.counts.reservations_denied, 3);
        for (row, dim) in r.events.iter().zip(DIMENSIONS) {
            assert_eq!(
                row.reasons,
                vec![reason(BudgetReasonCode::PerAttemptCapExceeded, &[dim])]
            );
        }
        assert_eq!(r.declared_commitment, Resources::default());
        assert_eq!(
            r.remaining_declared_capacity,
            Some(resources(100, 100, 100))
        );
        assert!(!r.admission_locked);
    }

    #[test]
    fn spent_and_open_reservations_both_count_against_total() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 60, 40, 10),
            known_event(2, "a", BudgetEventKind::Settle, 60, 40, 10),
            known_event(3, "b", BudgetEventKind::Reserve, 40, 60, 80),
            known_event(4, "c", BudgetEventKind::Reserve, 1, 1, 11),
        ]);
        assert_eq!(r.events[3].outcome, BudgetEventOutcome::Denied);
        assert_eq!(
            r.events[3].reasons,
            vec![reason(
                BudgetReasonCode::TotalCommitmentCapExceeded,
                &DIMENSIONS
            )]
        );
        assert_eq!(r.known_spent, resources(60, 40, 10));
        assert_eq!(r.open_reservations, resources(40, 60, 80));
        assert_eq!(r.remaining_declared_capacity, Some(resources(0, 0, 10)));
        assert_eq!(r.declared_verdict, BudgetVerdict::Indeterminate);
    }

    #[test]
    fn simultaneous_total_and_attempt_denials_distinguished() {
        let mut m = manifest(vec![known_event(1, "a", BudgetEventKind::Reserve, 6, 2, 1)]);
        m.total_cap = resources(5, 100, 100);
        m.per_attempt_cap = resources(100, 1, 100);
        let r = evaluate_budget(&m).unwrap();
        assert_eq!(
            r.events[0].reasons,
            vec![
                reason(
                    BudgetReasonCode::PerAttemptCapExceeded,
                    &[BudgetDimension::UsdMicros]
                ),
                reason(
                    BudgetReasonCode::TotalCommitmentCapExceeded,
                    &[BudgetDimension::Tokens]
                )
            ]
        );
        assert_eq!(r.declared_commitment, Resources::default());
    }

    #[test]
    fn denied_or_used_attempt_cannot_be_re_reserved_and_prior_hold_preserved() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 81, 1, 1),
            known_event(2, "a", BudgetEventKind::Reserve, 1, 1, 1),
            known_event(3, "b", BudgetEventKind::Reserve, 20, 30, 40),
            known_event(4, "b", BudgetEventKind::Reserve, 1, 1, 1),
            known_event(5, "b", BudgetEventKind::Settle, 20, 30, 40),
            known_event(6, "b", BudgetEventKind::Reserve, 0, 0, 0),
        ]);
        assert_eq!(r.attempt_count, 2);
        assert_eq!(r.known_spent, resources(20, 30, 40));
        assert_eq!(r.counts.reservations_denied, 4);
        assert_eq!(r.counts.reservations_accepted, 1);
        assert_eq!(r.open_attempt_count, 0);
        assert_eq!(r.declared_verdict, BudgetVerdict::Denied);
        assert_eq!(
            outcomes(&r),
            vec![
                BudgetEventOutcome::Denied,
                BudgetEventOutcome::Denied,
                BudgetEventOutcome::Reserved,
                BudgetEventOutcome::Denied,
                BudgetEventOutcome::Settled,
                BudgetEventOutcome::Denied
            ]
        );
        for i in [1, 3, 5] {
            assert!(r.events[i]
                .reasons
                .contains(&reason(BudgetReasonCode::DuplicateAttempt, &[])));
        }
    }

    #[test]
    fn partial_unknown_consumption_keeps_only_unknown_holds_and_locks_new_admissions() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 40, 50, 60),
            known_event(2, "b", BudgetEventKind::Reserve, 20, 20, 20),
            event(
                3,
                "a",
                BudgetEventKind::Settle,
                usage(Some(30), None, Some(10)),
            ),
            known_event(4, "c", BudgetEventKind::Reserve, 0, 0, 0),
            known_event(5, "b", BudgetEventKind::Settle, 10, 10, 10),
        ]);
        assert_eq!(r.known_spent, resources(40, 10, 20));
        assert_eq!(r.unresolved_holds, resources(0, 50, 0));
        assert_eq!(r.open_reservations, Resources::default());
        assert_eq!(r.declared_commitment, resources(40, 60, 20));
        assert_eq!(r.unresolved_attempt_count, 1);
        assert_eq!(
            r.unknown_settlement_counts_by_dimension,
            UnknownUsageCounts {
                tokens: 0,
                usd_micros: 1,
                runtime_ms: 0
            }
        );
        assert_eq!(
            r.events[2].reasons,
            vec![reason(
                BudgetReasonCode::UsageUnknown,
                &[BudgetDimension::UsdMicros]
            )]
        );
        assert_eq!(
            r.events[3].reasons,
            vec![reason(BudgetReasonCode::AdmissionLocked, &[])]
        );
        assert_eq!(r.events[4].outcome, BudgetEventOutcome::Settled);
        assert_eq!(r.remaining_declared_capacity, None);
        assert!(r.admission_locked);
        assert_eq!(r.declared_verdict, BudgetVerdict::Indeterminate);
    }

    #[test]
    fn all_unknown_even_zero_reservation_not_free_and_cannot_be_released() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 0, 0, 0),
            event(2, "a", BudgetEventKind::Settle, usage(None, None, None)),
            known_event(3, "a", BudgetEventKind::Release, 0, 0, 0),
            known_event(4, "a", BudgetEventKind::Settle, 0, 0, 0),
            known_event(5, "b", BudgetEventKind::Reserve, 0, 0, 0),
        ]);
        assert_eq!(r.known_spent, Resources::default());
        assert_eq!(r.unresolved_holds, Resources::default());
        assert_eq!(
            r.unknown_settlement_counts_by_dimension,
            UnknownUsageCounts {
                tokens: 1,
                usd_micros: 1,
                runtime_ms: 1
            }
        );
        assert_eq!(r.counts.reconciliation_failures, 2);
        assert_eq!(
            r.events[2].reasons[0].code,
            BudgetReasonCode::AttemptNotOpen
        );
        assert_eq!(
            r.events[3].reasons[0].code,
            BudgetReasonCode::AttemptNotOpen
        );
        assert_eq!(r.remaining_declared_capacity, None);
        assert_eq!(r.declared_verdict, BudgetVerdict::Indeterminate);
    }

    #[test]
    fn unknown_nonzero_holds_survive_duplicate_settlement_and_release() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 10, 20, 30),
            event(2, "a", BudgetEventKind::Settle, usage(None, None, None)),
            known_event(3, "a", BudgetEventKind::Settle, 0, 0, 0),
            known_event(4, "a", BudgetEventKind::Release, 0, 0, 0),
        ]);
        assert_eq!(r.unresolved_holds, resources(10, 20, 30));
        assert_eq!(r.counts.reconciliation_failures, 2);
        assert_eq!(r.counts.settlements_accepted, 1);
        assert_eq!(r.counts.releases_accepted, 0);
        assert_eq!(r.unresolved_attempt_count, 1);
    }

    #[test]
    fn known_overrun_is_accounted_and_visible_even_with_other_unknown_usage() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 50, 60, 70),
            known_event(2, "b", BudgetEventKind::Reserve, 50, 40, 20),
            event(
                3,
                "a",
                BudgetEventKind::Settle,
                usage(Some(90), None, Some(75)),
            ),
            known_event(4, "b", BudgetEventKind::Release, 0, 0, 0),
        ]);
        assert_eq!(r.declared_verdict, BudgetVerdict::Overrun);
        assert_eq!(r.known_spent, resources(90, 0, 75));
        assert_eq!(r.unresolved_holds, resources(0, 60, 0));
        assert_eq!(r.declared_commitment, resources(90, 60, 75));
        assert_eq!(r.counts.settlements_observing_overrun, 1);
        assert_eq!(
            r.events[2].reasons,
            vec![
                reason(
                    BudgetReasonCode::UsageExceedsReservation,
                    &[BudgetDimension::Tokens, BudgetDimension::RuntimeMs]
                ),
                reason(
                    BudgetReasonCode::PerAttemptCapExceeded,
                    &[BudgetDimension::Tokens]
                ),
                reason(
                    BudgetReasonCode::TotalCommitmentCapExceeded,
                    &[BudgetDimension::Tokens]
                ),
                reason(
                    BudgetReasonCode::UsageUnknown,
                    &[BudgetDimension::UsdMicros]
                ),
            ]
        );
        // A later valid release repairs known commitment but not the historical overrun or unknown usage.
        assert!(r.admission_locked);
        assert_eq!(r.remaining_declared_capacity, None);
        assert_eq!(r.events[3].outcome, BudgetEventOutcome::Released);
    }

    #[test]
    fn known_usage_exceeding_reservation_without_exceeding_caps_is_overrun() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 10, 0, 0),
            known_event(2, "a", BudgetEventKind::Settle, 11, 0, 0),
        ]);
        assert_eq!(r.known_spent, resources(11, 0, 0));
        assert_eq!(r.declared_verdict, BudgetVerdict::Overrun);
        assert_eq!(
            r.events[1].reasons,
            vec![reason(
                BudgetReasonCode::UsageExceedsReservation,
                &[BudgetDimension::Tokens]
            )]
        );
    }

    #[test]
    fn failed_reconciliation_preserves_other_open_reservations_and_locks() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 10, 10, 10),
            known_event(2, "never-reserved", BudgetEventKind::Settle, 60, 60, 60),
            known_event(3, "b", BudgetEventKind::Reserve, 1, 1, 1),
            known_event(4, "a", BudgetEventKind::Settle, 2, 3, 4),
            known_event(5, "a", BudgetEventKind::Settle, 2, 3, 4),
            known_event(6, "a", BudgetEventKind::Release, 0, 0, 0),
        ]);
        assert_eq!(r.declared_verdict, BudgetVerdict::Indeterminate);
        assert_eq!(r.counts.reconciliation_failures, 3);
        assert_eq!(r.counts.reservations_denied, 1);
        assert_eq!(r.known_spent, resources(2, 3, 4));
        assert_eq!(r.open_reservations, Resources::default());
        assert_eq!(
            r.events[1].reasons[0].code,
            BudgetReasonCode::AttemptNotReserved
        );
        assert_eq!(
            r.events[4].reasons[0].code,
            BudgetReasonCode::AttemptNotOpen
        );
        assert_eq!(
            r.events[5].reasons[0].code,
            BudgetReasonCode::AttemptNotOpen
        );
        assert_eq!(r.remaining_declared_capacity, None);
    }

    #[test]
    fn after_denial_or_release_no_settlement_or_double_release_is_applied() {
        let r = simulate(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 80, 80, 80),
            known_event(2, "b", BudgetEventKind::Reserve, 21, 21, 21),
            known_event(3, "b", BudgetEventKind::Release, 0, 0, 0),
            known_event(4, "a", BudgetEventKind::Release, 0, 0, 0),
            known_event(5, "a", BudgetEventKind::Release, 0, 0, 0),
            known_event(6, "a", BudgetEventKind::Settle, 5, 5, 5),
        ]);
        assert_eq!(r.counts.reconciliation_failures, 3);
        assert_eq!(r.counts.releases_accepted, 1);
        assert_eq!(r.known_spent, Resources::default());
        assert_eq!(r.open_reservations, Resources::default());
        assert_eq!(r.remaining_declared_capacity, None);
    }

    #[test]
    fn empty_history_and_open_zero_reservation_are_not_completed_success() {
        let empty = simulate(Vec::new());
        assert_eq!(empty.declared_verdict, BudgetVerdict::Indeterminate);
        assert_eq!(empty.event_count, 0);
        let open = simulate(vec![known_event(1, "a", BudgetEventKind::Reserve, 0, 0, 0)]);
        assert_eq!(open.declared_verdict, BudgetVerdict::Indeterminate);
        assert_eq!(open.open_attempt_count, 1);
        assert_eq!(
            open.remaining_declared_capacity,
            Some(resources(100, 100, 100))
        );
    }

    #[test]
    fn all_zero_caps_are_valid_explicit_limits_not_unlimited() {
        let mut m = manifest(vec![
            known_event(1, "a", BudgetEventKind::Reserve, 0, 0, 1),
            known_event(2, "b", BudgetEventKind::Reserve, 0, 0, 0),
            known_event(3, "b", BudgetEventKind::Release, 0, 0, 0),
        ]);
        m.total_cap = Resources::default();
        m.per_attempt_cap = Resources::default();
        let r = evaluate_budget(&m).unwrap();
        assert_eq!(r.declared_verdict, BudgetVerdict::Denied);
        assert_eq!(r.counts.reservations_denied, 1);
        assert_eq!(r.counts.releases_accepted, 1);
        assert_eq!(r.remaining_declared_capacity, Some(Resources::default()));
    }

    #[test]
    fn structural_input_rejects_arrays_tagged_enums_missing_and_extra_fields() {
        let m = manifest(vec![event(
            1,
            "a",
            BudgetEventKind::Settle,
            usage(Some(1), None, None),
        )]);
        let value = serde_json::to_value(m).unwrap();
        let mut bad = vec![json!([]), json!([1, [], [], []])];
        for key in ["total_cap", "per_attempt_cap"] {
            let mut v = value.clone();
            v[key] = json!([1, 2, 3]);
            bad.push(v);
        }
        let mut v = value.clone();
        v["events"][0] = json!(["event-1", "a", "settle", [1, null, null]]);
        bad.push(v);
        let mut v = value.clone();
        v["events"][0]["amount"] = json!([1, null, null]);
        bad.push(v);
        let mut v = value.clone();
        v["events"][0]["kind"] = json!({"settle":null});
        bad.push(v);
        let mut v = value.clone();
        v["events"][0]["amount"]
            .as_object_mut()
            .unwrap()
            .remove("runtime_ms");
        bad.push(v);
        let mut v = value.clone();
        v["events"][0]["extra"] = json!("private-marker");
        bad.push(v);
        let mut v = value.clone();
        v["events"][0]["amount"]["tokens"] = json!(1.0);
        bad.push(v);
        let mut v = value.clone();
        v["events"][0]["amount"]["tokens"] = json!(-1);
        bad.push(v);
        for v in bad {
            assert!(parse_budget_manifest(&serde_json::to_vec(&v).unwrap()).is_err());
        }
    }

    #[test]
    fn duplicate_json_members_and_duplicate_event_ids_rejected() {
        let m = manifest(vec![known_event(1, "a", BudgetEventKind::Reserve, 1, 2, 3)]);
        let raw = serde_json::to_string(&m).unwrap();
        for (needle, replacement) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_version\":1",
            ),
            ("\"total_cap\":{", "\"total_cap\":null,\"total_cap\":{"),
            (
                "\"event_id\":\"event-1\"",
                "\"event_id\":\"x\",\"event_id\":\"event-1\"",
            ),
            ("\"tokens\":1,", "\"tokens\":2,\"tokens\":1,"),
        ] {
            assert!(raw.contains(needle));
            assert!(parse_budget_manifest(raw.replace(needle, replacement).as_bytes()).is_err());
        }
        let mut m = m;
        m.events
            .push(known_event(1, "b", BudgetEventKind::Reserve, 9, 9, 9));
        assert!(evaluate_budget(&m).is_err());
        assert!(parse_budget_manifest(&serde_json::to_vec(&m).unwrap()).is_err());
    }

    #[test]
    fn invalid_caps_amounts_and_release_cannot_treat_unknown_usage_as_zero() {
        let cases = [
            event(
                1,
                "a",
                BudgetEventKind::Reserve,
                usage(Some(0), None, Some(0)),
            ),
            event(
                1,
                "a",
                BudgetEventKind::Release,
                usage(Some(0), None, Some(0)),
            ),
            known_event(1, "a", BudgetEventKind::Release, 1, 0, 0),
            known_event(
                1,
                "a",
                BudgetEventKind::Reserve,
                MAX_RESOURCE_VALUE + 1,
                0,
                0,
            ),
            known_event(
                1,
                "a",
                BudgetEventKind::Settle,
                0,
                MAX_RESOURCE_VALUE + 1,
                0,
            ),
        ];
        for event in cases {
            let m = manifest(vec![event]);
            assert!(evaluate_budget(&m).is_err());
            assert!(parse_budget_manifest(&serde_json::to_vec(&m).unwrap()).is_err());
        }
        let mut m = manifest(vec![]);
        m.total_cap.runtime_ms = MAX_RESOURCE_VALUE + 1;
        assert!(evaluate_budget(&m).is_err());
        m.total_cap.runtime_ms = 0;
        m.per_attempt_cap.tokens = MAX_RESOURCE_VALUE + 1;
        assert!(evaluate_budget(&m).is_err());
    }

    #[test]
    fn identifiers_and_input_bounds_validated_even_on_direct_api() {
        for bad in ["", "UPPER", "a..b", "a.", "-a", "a/b", "a\n", "č"] {
            let m = manifest(vec![known_event(1, bad, BudgetEventKind::Reserve, 0, 0, 0)]);
            assert!(evaluate_budget(&m).is_err());
        }
        let m = manifest(vec![known_event(
            1,
            &"x".repeat(81),
            BudgetEventKind::Reserve,
            0,
            0,
            0,
        )]);
        assert!(evaluate_budget(&m).is_err());
        let mut m = manifest(vec![known_event(
            1,
            &"x".repeat(80),
            BudgetEventKind::Reserve,
            0,
            0,
            0,
        )]);
        assert!(evaluate_budget(&m).is_ok());
        m.schema_version = 2;
        assert!(evaluate_budget(&m).is_err());
        assert!(parse_budget_manifest(&vec![b' '; MAX_BUDGET_BYTES + 1]).is_err());
    }

    #[test]
    fn max_events_and_dimension_limits_no_overflow() {
        let mut m = manifest(Vec::new());
        m.total_cap = resources(MAX_RESOURCE_VALUE, MAX_RESOURCE_VALUE, MAX_RESOURCE_VALUE);
        m.per_attempt_cap = m.total_cap;
        // Repeated exact-zero reservations followed by large reported usage are
        // excluded by the lock after the first overrun, so reserve concurrently.
        for n in 0..500 {
            m.events.push(known_event(
                n,
                &format!("a-{n}"),
                BudgetEventKind::Reserve,
                0,
                0,
                0,
            ));
        }
        for n in 0..500 {
            m.events.push(known_event(
                500 + n,
                &format!("a-{n}"),
                BudgetEventKind::Settle,
                MAX_RESOURCE_VALUE,
                MAX_RESOURCE_VALUE,
                MAX_RESOURCE_VALUE,
            ));
        }
        let r = evaluate_budget(&m).unwrap();
        assert_eq!(r.event_count, MAX_BUDGET_EVENTS);
        assert_eq!(
            r.known_spent,
            resources(
                500 * MAX_RESOURCE_VALUE,
                500 * MAX_RESOURCE_VALUE,
                500 * MAX_RESOURCE_VALUE
            )
        );
        assert_eq!(r.counts.settlements_observing_overrun, 500);
        assert_eq!(r.declared_verdict, BudgetVerdict::Overrun);
        m.events.push(known_event(
            1_000,
            "other",
            BudgetEventKind::Reserve,
            0,
            0,
            0,
        ));
        assert!(evaluate_budget(&m).is_err());
    }

    #[test]
    fn output_fixed_ordinal_order_no_private_ids_or_per_event_amounts() {
        let m = manifest(vec![
            known_event(
                1,
                "private-attempt-abc",
                BudgetEventKind::Reserve,
                42,
                17,
                13,
            ),
            known_event(
                2,
                "private-attempt-def",
                BudgetEventKind::Reserve,
                3,
                23,
                15,
            ),
            known_event(3, "private-attempt-abc", BudgetEventKind::Settle, 1, 2, 3),
            known_event(4, "private-attempt-def", BudgetEventKind::Release, 0, 0, 0),
        ]);
        let a = evaluate_budget(&m).unwrap();
        assert_eq!(a, evaluate_budget(&m).unwrap());
        assert_eq!(
            a.events
                .iter()
                .map(|r| r.attempt_ordinal)
                .collect::<Vec<_>>(),
            vec![1, 2, 1, 2]
        );
        let raw = serde_json::to_string(&a).unwrap();
        for marker in [
            "private-attempt",
            "event-1",
            "\"event_id\"",
            "\"attempt_id\"",
            "\"amount\"",
        ] {
            assert!(!raw.contains(marker));
        }
        let value: Value = serde_json::from_str(&raw).unwrap();
        assert_eq!(value["gate"], "indeterminate");
        assert_eq!(value["verification"], "unverified_import");
        assert_eq!(value["events"][0].as_object().unwrap().len(), 6);
        let mut invalid = m;
        invalid.events[0].event_id = "private/marker".into();
        let err = parse_budget_manifest(&serde_json::to_vec(&invalid).unwrap()).unwrap_err();
        assert!(!err.to_string().contains("private"));
    }
}
