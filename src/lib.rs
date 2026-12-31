//! Local queue, validated data contracts, and explainable review decisions.
//! No model calls, repository modifications, or network requests are made.
pub mod budget_simulation;
pub mod check_comparison;
pub mod check_import;
pub mod checks;
pub mod comparison;
pub mod debt_triage;
pub mod decision;
pub mod dependency_graph;
pub mod evidence_freshness;
pub mod model;
pub mod performance_revisions;
pub mod retry_recommendations;
pub mod review_evidence;
pub mod store;
pub mod verifier;
