//! Offline dependency planning for an explicit v1 declaration.
//!
//! The graph does not load or modify a task queue, execute a command, establish
//! task completion independently, or schedule work. It proposes ready ordinals
//! only. IDs are opaque private input; reports contain ordinal references only.
use crate::checks::{ImportGate, ImportVerification};
use anyhow::{ensure, Result};
use serde::{Deserialize, Serialize};
use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, HashSet, VecDeque};

pub const DEPENDENCY_SCHEMA_VERSION: u32 = 1;
pub const MAX_DEPENDENCY_BYTES: usize = 1024 * 1024;
pub const MAX_NODES: usize = 1_000;
pub const MAX_DEPS_PER_NODE: usize = 100;
pub const MAX_EDGES: usize = 10_000;
pub const MAX_ID_BYTES: usize = 80;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DependencyManifest {
    pub schema_version: u32,
    pub nodes: Vec<DependencyNode>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DependencyNode {
    pub id: String,
    pub state: TaskState,
    pub depends_on: Vec<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TaskState {
    Completed,
    Pending,
    Blocked,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum NodeStatus {
    Completed,
    Ready,
    Waiting,
    Blocked,
    BlockedByDependency,
    MissingDependency,
    Cyclic,
    Inconsistent,
    InvalidDependency,
}

impl NodeStatus {
    fn invalid(self) -> bool {
        matches!(
            self,
            Self::MissingDependency | Self::Cyclic | Self::Inconsistent | Self::InvalidDependency
        )
    }

    fn blocked(self) -> bool {
        matches!(self, Self::Blocked | Self::BlockedByDependency)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum GraphAnalysis {
    ValidDeclaration,
    IssuesDetected,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct NodeSummary {
    pub ordinal: usize,
    pub declared_state: TaskState,
    pub status: NodeStatus,
    pub known_dependency_ordinals: Vec<usize>,
    pub missing_references: usize,
    pub self_edge: bool,
    pub inconsistent_completion: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct CycleSummary {
    /// Entire strongly connected component, sorted by input ordinal.
    pub members: Vec<usize>,
    /// A representative closed path following real node -> prerequisite edges.
    pub path: Vec<usize>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct DependencySummary {
    pub schema_version: u32,
    pub analysis: GraphAnalysis,
    pub node_count: usize,
    pub edge_count: usize,
    pub missing_reference_count: usize,
    pub effective_completed_count: usize,
    pub inconsistent_completion_count: usize,
    pub topology_complete: bool,
    /// Only nodes with structurally resolvable dependency paths. This is not
    /// an execution sequence: blocked and inconsistent nodes may appear here.
    pub topological_order: Vec<usize>,
    /// Ready pending nodes in topological order; still only a proposal.
    pub ready_ordinals: Vec<usize>,
    pub cycles: Vec<CycleSummary>,
    pub nodes: Vec<NodeSummary>,
    pub verification: ImportVerification,
    pub gate: ImportGate,
}

/// Preflight exact JSON shape (Serde derives accept some alternate positional
/// and enum encodings), then parse original bytes with strict typed structs.
/// Never deserialize from the intermediate map: duplicate keys must remain
/// detectable. Parser errors and all validation errors use fixed messages.
pub fn parse_dependency_manifest(bytes: &[u8]) -> Result<DependencyManifest> {
    ensure!(
        bytes.len() <= MAX_DEPENDENCY_BYTES,
        "dependency manifest exceeds size limit"
    );
    {
        let shape: serde_json::Value = serde_json::from_slice(bytes)
            .map_err(|_| anyhow::anyhow!("invalid dependency manifest JSON"))?;
        ensure!(valid_shape(&shape), "invalid dependency manifest JSON");
    }
    let manifest: DependencyManifest = serde_json::from_slice(bytes)
        .map_err(|_| anyhow::anyhow!("invalid dependency manifest JSON"))?;
    manifest.validate()?;
    Ok(manifest)
}

fn valid_shape(value: &serde_json::Value) -> bool {
    use serde_json::Value;
    let Some(root) = value.as_object() else {
        return false;
    };
    root.len() == 2
        && root.get("schema_version").and_then(Value::as_u64).is_some()
        && root
            .get("nodes")
            .and_then(Value::as_array)
            .is_some_and(|nodes| {
                nodes.iter().all(|value| {
                    value.as_object().is_some_and(|object| {
                        object.len() == 3
                            && object.get("id").is_some_and(Value::is_string)
                            && object.get("state").is_some_and(Value::is_string)
                            && object
                                .get("depends_on")
                                .and_then(Value::as_array)
                                .is_some_and(|deps| deps.iter().all(Value::is_string))
                    })
                })
            })
}

fn valid_id(id: &str) -> bool {
    let bytes = id.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= MAX_ID_BYTES
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes.iter().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'.' | b'_' | b'-')
        })
        && !id.contains("..")
        && !id.ends_with('.')
}

impl DependencyManifest {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema_version == DEPENDENCY_SCHEMA_VERSION,
            "unsupported dependency manifest version"
        );
        ensure!(
            (1..=MAX_NODES).contains(&self.nodes.len()),
            "invalid node count"
        );
        let mut nodes = HashSet::with_capacity(self.nodes.len());
        let mut edges = 0;
        for node in &self.nodes {
            ensure!(valid_id(&node.id), "invalid node identifier");
            ensure!(nodes.insert(node.id.as_str()), "duplicate node identifier");
            ensure!(
                node.depends_on.len() <= MAX_DEPS_PER_NODE,
                "dependency count exceeds per-node limit"
            );
            edges += node.depends_on.len();
            ensure!(edges <= MAX_EDGES, "dependency count exceeds graph limit");
            let mut deps = HashSet::with_capacity(node.depends_on.len());
            for dependency in &node.depends_on {
                ensure!(valid_id(dependency), "invalid dependency identifier");
                ensure!(
                    deps.insert(dependency.as_str()),
                    "duplicate dependency identifier"
                );
            }
        }
        Ok(())
    }
}

struct Graph {
    /// Edges point from task to prerequisite; reverse edges point to dependents.
    prereqs: Vec<Vec<usize>>,
    dependents: Vec<Vec<usize>>,
    missing: Vec<usize>,
    edge_count: usize,
}

impl Graph {
    fn from_manifest(manifest: &DependencyManifest) -> Self {
        let count = manifest.nodes.len();
        let index: HashMap<&str, usize> = manifest
            .nodes
            .iter()
            .enumerate()
            .map(|(ordinal, node)| (node.id.as_str(), ordinal))
            .collect();
        let mut graph = Self {
            prereqs: vec![Vec::new(); count],
            dependents: vec![Vec::new(); count],
            missing: vec![0; count],
            edge_count: 0,
        };
        for (node, entry) in manifest.nodes.iter().enumerate() {
            graph.edge_count += entry.depends_on.len();
            for dependency in &entry.depends_on {
                if let Some(&prereq) = index.get(dependency.as_str()) {
                    graph.prereqs[node].push(prereq);
                    graph.dependents[prereq].push(node);
                } else {
                    graph.missing[node] += 1;
                }
            }
            graph.prereqs[node].sort_unstable();
        }
        // Dependents are already in ascending manifest order, from enumeration.
        graph
    }

    /// Iterative Kosaraju SCC: no unbounded call stack on a long chain.
    fn components(&self) -> Vec<Vec<usize>> {
        let n = self.prereqs.len();
        let mut visited = vec![false; n];
        let mut finish = Vec::with_capacity(n);
        for start in 0..n {
            if visited[start] {
                continue;
            }
            visited[start] = true;
            let mut stack = vec![(start, 0usize)];
            while let Some((node, cursor)) = stack.last_mut() {
                if let Some(&next) = self.prereqs[*node].get(*cursor) {
                    *cursor += 1;
                    if !visited[next] {
                        visited[next] = true;
                        stack.push((next, 0));
                    }
                } else {
                    finish.push(*node);
                    stack.pop();
                }
            }
        }
        visited.fill(false);
        let mut groups = Vec::new();
        for start in finish.into_iter().rev() {
            if visited[start] {
                continue;
            }
            visited[start] = true;
            let mut stack = vec![start];
            let mut group = Vec::new();
            while let Some(node) = stack.pop() {
                group.push(node);
                for &next in &self.dependents[node] {
                    if !visited[next] {
                        visited[next] = true;
                        stack.push(next);
                    }
                }
            }
            group.sort_unstable();
            groups.push(group);
        }
        groups.sort_by_key(|group| group[0]);
        groups
    }

    /// Deterministic representative closed path within one cyclic SCC.
    fn cycle_path(&self, members: &[usize]) -> Result<Vec<usize>> {
        let first = members[0];
        if members.len() == 1 {
            return Ok(vec![first, first]);
        }
        let member = |id: usize| members.binary_search(&id).is_ok();
        let next = self.prereqs[first]
            .iter()
            .copied()
            .find(|id| *id != first && member(*id))
            .ok_or_else(|| anyhow::anyhow!("internal cycle path invariant"))?;
        let mut visited = vec![false; self.prereqs.len()];
        let mut parent = vec![None; self.prereqs.len()];
        let mut frontier = VecDeque::from([next]);
        visited[next] = true;
        while let Some(node) = frontier.pop_front() {
            if node == first {
                break;
            }
            for &target in &self.prereqs[node] {
                if member(target) && !visited[target] {
                    parent[target] = Some(node);
                    visited[target] = true;
                    frontier.push_back(target);
                }
            }
        }
        ensure!(visited[first], "internal cycle path invariant");
        let mut reverse_path = vec![first];
        let mut cursor = first;
        while cursor != next {
            cursor =
                parent[cursor].ok_or_else(|| anyhow::anyhow!("internal cycle path invariant"))?;
            reverse_path.push(cursor);
        }
        reverse_path.reverse();
        let mut path = vec![first];
        path.extend(reverse_path);
        Ok(path)
    }

    /// Mark direct and inherited structural faults and retain a stable partial
    /// topological order of the remaining structurally resolvable graph.
    fn topology(&self, cyclic: &[bool]) -> (Vec<bool>, Vec<usize>) {
        let mut bad: Vec<bool> = self
            .missing
            .iter()
            .zip(cyclic)
            .map(|(&missing, &cycle)| missing != 0 || cycle)
            .collect();
        let mut queue: VecDeque<usize> = bad
            .iter()
            .enumerate()
            .filter_map(|(id, &is_bad)| is_bad.then_some(id))
            .collect();
        while let Some(node) = queue.pop_front() {
            for &dependent in &self.dependents[node] {
                if !bad[dependent] {
                    bad[dependent] = true;
                    queue.push_back(dependent);
                }
            }
        }
        let mut degrees: Vec<usize> = self.prereqs.iter().map(Vec::len).collect();
        let mut ready = BinaryHeap::new();
        for (node, &degree) in degrees.iter().enumerate() {
            if !bad[node] && degree == 0 {
                ready.push(Reverse(node));
            }
        }
        let mut order = Vec::new();
        while let Some(Reverse(node)) = ready.pop() {
            order.push(node);
            for &dependent in &self.dependents[node] {
                if !bad[dependent] {
                    degrees[dependent] -= 1;
                    if degrees[dependent] == 0 {
                        ready.push(Reverse(dependent));
                    }
                }
            }
        }
        (bad, order)
    }
}

fn ordinals(nodes: impl IntoIterator<Item = usize>) -> Vec<usize> {
    nodes.into_iter().map(|node| node + 1).collect()
}

/// Analyze a validated graph of declarations. Direct callers are revalidated.
/// Cycles and absent references are explicit findings, not silently dropped.
/// Declared completion can satisfy a dependent only if all of its own prerequisites
/// are structurally and logically complete. No task is executed or modified.
pub fn analyze_dependency_graph(manifest: &DependencyManifest) -> Result<DependencySummary> {
    manifest.validate()?;
    let graph = Graph::from_manifest(manifest);
    let n = manifest.nodes.len();
    let mut cyclic = vec![false; n];
    let mut cycles = Vec::new();
    for members in graph.components() {
        if members.len() > 1 || graph.prereqs[members[0]].contains(&members[0]) {
            for &member in &members {
                cyclic[member] = true;
            }
            cycles.push(CycleSummary {
                path: ordinals(graph.cycle_path(&members)?),
                members: ordinals(members),
            });
        }
    }
    let (structurally_bad, order) = graph.topology(&cyclic);
    ensure!(
        order.len() + structurally_bad.iter().filter(|&&bad| bad).count() == n,
        "internal topology invariant"
    );
    let mut status = vec![NodeStatus::InvalidDependency; n];
    for node in 0..n {
        if cyclic[node] {
            status[node] = NodeStatus::Cyclic;
        } else if graph.missing[node] != 0 {
            status[node] = NodeStatus::MissingDependency;
        }
    }
    for &node in &order {
        let deps = &graph.prereqs[node];
        let all_completed = deps.iter().all(|&id| status[id] == NodeStatus::Completed);
        let invalid_dep = deps.iter().any(|&id| status[id].invalid());
        let blocked_dep = deps.iter().any(|&id| status[id].blocked());
        status[node] = match manifest.nodes[node].state {
            TaskState::Completed if all_completed => NodeStatus::Completed,
            TaskState::Completed => NodeStatus::Inconsistent,
            _ if invalid_dep => NodeStatus::InvalidDependency,
            TaskState::Blocked => NodeStatus::Blocked,
            TaskState::Pending if all_completed => NodeStatus::Ready,
            TaskState::Pending if blocked_dep => NodeStatus::BlockedByDependency,
            TaskState::Pending => NodeStatus::Waiting,
        };
    }
    let nodes: Vec<NodeSummary> = manifest
        .nodes
        .iter()
        .enumerate()
        .map(|(node, entry)| NodeSummary {
            ordinal: node + 1,
            declared_state: entry.state,
            status: status[node],
            known_dependency_ordinals: ordinals(graph.prereqs[node].iter().copied()),
            missing_references: graph.missing[node],
            self_edge: graph.prereqs[node].contains(&node),
            inconsistent_completion: entry.state == TaskState::Completed
                && status[node] != NodeStatus::Completed,
        })
        .collect();
    Ok(DependencySummary {
        schema_version: DEPENDENCY_SCHEMA_VERSION,
        analysis: if status.iter().any(|status| status.invalid()) {
            GraphAnalysis::IssuesDetected
        } else {
            GraphAnalysis::ValidDeclaration
        },
        node_count: n,
        edge_count: graph.edge_count,
        missing_reference_count: graph.missing.iter().sum(),
        effective_completed_count: status
            .iter()
            .filter(|&&state| state == NodeStatus::Completed)
            .count(),
        inconsistent_completion_count: nodes
            .iter()
            .filter(|node| node.inconsistent_completion)
            .count(),
        topology_complete: order.len() == n,
        topological_order: ordinals(order.iter().copied()),
        ready_ordinals: ordinals(
            order
                .into_iter()
                .filter(|&node| status[node] == NodeStatus::Ready),
        ),
        cycles,
        nodes,
        verification: ImportVerification::UnverifiedImport,
        gate: ImportGate::Indeterminate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    fn node(id: &str, state: TaskState, deps: &[&str]) -> DependencyNode {
        DependencyNode {
            id: id.into(),
            state,
            depends_on: deps.iter().map(|id| (*id).into()).collect(),
        }
    }
    fn manifest(nodes: Vec<DependencyNode>) -> DependencyManifest {
        DependencyManifest {
            schema_version: 1,
            nodes,
        }
    }
    fn analyze(nodes: Vec<DependencyNode>) -> DependencySummary {
        let report = analyze_dependency_graph(&manifest(nodes)).unwrap();
        assert_eq!(report.verification, ImportVerification::UnverifiedImport);
        assert_eq!(report.gate, ImportGate::Indeterminate);
        report
    }
    fn parse(value: &Value) -> Result<DependencyManifest> {
        parse_dependency_manifest(&serde_json::to_vec(value).unwrap())
    }
    fn example() -> Value {
        json!({"schema_version":1,"nodes":[{"id":"node-private-a","state":"completed","depends_on":[]},{"id":"node-private-b","state":"pending","depends_on":["node-private-a"]}]})
    }

    #[test]
    fn readiness_does_not_execute_or_complete_a_task() {
        let source = manifest(vec![
            node("finish", TaskState::Pending, &["step"]),
            node("step", TaskState::Pending, &["start"]),
            node("start", TaskState::Completed, &[]),
        ]);
        let before = source.clone();
        let report = analyze_dependency_graph(&source).unwrap();
        assert_eq!(source, before);
        assert_eq!(report.topological_order, vec![3, 2, 1]);
        assert_eq!(report.ready_ordinals, vec![2]);
        assert_eq!(report.effective_completed_count, 1);
        assert_eq!(report.nodes[0].status, NodeStatus::Waiting);
        assert_eq!(report.nodes[1].status, NodeStatus::Ready);
        assert_eq!(report.nodes[2].status, NodeStatus::Completed);
    }

    #[test]
    fn stable_ties_and_diamond_use_exact_prerequisites() {
        let report = analyze(vec![
            node("join", TaskState::Pending, &["right", "left"]),
            node("right", TaskState::Pending, &["base"]),
            node("left", TaskState::Pending, &["base"]),
            node("base", TaskState::Completed, &[]),
            node("unrelated", TaskState::Pending, &[]),
        ]);
        assert_eq!(report.topological_order, vec![4, 2, 3, 1, 5]);
        assert_eq!(report.ready_ordinals, vec![2, 3, 5]);
        assert_eq!(report.nodes[0].known_dependency_ordinals, vec![2, 3]);
        assert_eq!(report.analysis, GraphAnalysis::ValidDeclaration);
    }

    #[test]
    fn explicit_and_inherited_blocking_never_satisfy_dependencies() {
        let report = analyze(vec![
            node("blocked", TaskState::Blocked, &[]),
            node("next", TaskState::Pending, &["blocked"]),
            node("later", TaskState::Pending, &["next"]),
            node("free", TaskState::Pending, &[]),
        ]);
        assert_eq!(report.nodes[0].status, NodeStatus::Blocked);
        assert_eq!(report.nodes[1].status, NodeStatus::BlockedByDependency);
        assert_eq!(report.nodes[2].status, NodeStatus::BlockedByDependency);
        assert_eq!(report.ready_ordinals, vec![4]);
        assert_eq!(report.effective_completed_count, 0);
    }

    #[test]
    fn inconsistent_completed_claim_is_not_a_satisfied_prerequisite() {
        let report = analyze(vec![
            node("pending", TaskState::Pending, &[]),
            node("claim", TaskState::Completed, &["pending"]),
            node("child", TaskState::Pending, &["claim"]),
            node("grandchild", TaskState::Completed, &["child"]),
        ]);
        assert_eq!(report.analysis, GraphAnalysis::IssuesDetected);
        assert!(report.topology_complete);
        assert_eq!(report.nodes[1].status, NodeStatus::Inconsistent);
        assert_eq!(report.nodes[2].status, NodeStatus::InvalidDependency);
        assert_eq!(report.nodes[3].status, NodeStatus::Inconsistent);
        assert_eq!(report.inconsistent_completion_count, 2);
        assert_eq!(report.ready_ordinals, vec![1]);
        assert_eq!(report.effective_completed_count, 0);
    }

    #[test]
    fn missing_references_and_descendants_are_not_waiting() {
        let report = analyze(vec![
            node(
                "first",
                TaskState::Completed,
                &["missing-one", "missing-two"],
            ),
            node("child", TaskState::Pending, &["first"]),
            node("free", TaskState::Pending, &[]),
        ]);
        assert_eq!(report.nodes[0].status, NodeStatus::MissingDependency);
        assert!(report.nodes[0].inconsistent_completion);
        assert_eq!(report.nodes[1].status, NodeStatus::InvalidDependency);
        assert_eq!(report.missing_reference_count, 2);
        assert_eq!(report.edge_count, 3);
        assert_eq!(report.inconsistent_completion_count, 1);
        assert_eq!(report.topological_order, vec![3]);
        assert_eq!(report.ready_ordinals, vec![3]);
        assert!(!report.topology_complete);
    }

    #[test]
    fn interdependent_cycles_with_downstream_and_unrelated_nodes() {
        let report = analyze(vec![
            node("a", TaskState::Pending, &["b"]),
            node("b", TaskState::Pending, &["c"]),
            node("c", TaskState::Pending, &["a", "d"]),
            node("d", TaskState::Pending, &["c"]),
            node("x", TaskState::Completed, &["y"]),
            node("y", TaskState::Blocked, &["x"]),
            node("dependent", TaskState::Pending, &["d", "x"]),
            node("unrelated", TaskState::Pending, &[]),
        ]);
        assert_eq!(report.cycles.len(), 2);
        assert_eq!(
            report.cycles[0],
            CycleSummary {
                members: vec![1, 2, 3, 4],
                path: vec![1, 2, 3, 1]
            }
        );
        assert_eq!(
            report.cycles[1],
            CycleSummary {
                members: vec![5, 6],
                path: vec![5, 6, 5]
            }
        );
        assert!(report.nodes[..6]
            .iter()
            .all(|node| node.status == NodeStatus::Cyclic));
        assert_eq!(report.nodes[6].status, NodeStatus::InvalidDependency);
        assert_eq!(report.ready_ordinals, vec![8]);
        assert_eq!(report.inconsistent_completion_count, 1);
    }

    #[test]
    fn self_edge_is_explicit_even_with_a_missing_reference() {
        let report = analyze(vec![node("self", TaskState::Pending, &["self", "missing"])]);
        assert_eq!(
            report.cycles,
            vec![CycleSummary {
                members: vec![1],
                path: vec![1, 1]
            }]
        );
        assert!(report.nodes[0].self_edge);
        assert_eq!(report.nodes[0].missing_references, 1);
        assert_eq!(report.nodes[0].status, NodeStatus::Cyclic);
        assert!(report.ready_ordinals.is_empty());
    }

    #[test]
    fn cycle_path_is_closed_and_contains_only_real_dependency_edges() {
        let input = manifest(vec![
            node("a", TaskState::Pending, &["a", "c"]),
            node("b", TaskState::Pending, &["a"]),
            node("c", TaskState::Pending, &["b"]),
            node("outside", TaskState::Pending, &[]),
        ]);
        let report = analyze_dependency_graph(&input).unwrap();
        let cycle = &report.cycles[0];
        assert_eq!(cycle.members, vec![1, 2, 3]);
        assert_eq!(cycle.path, vec![1, 3, 2, 1]);
        assert_eq!(cycle.path.first(), cycle.path.last());
        for edge in cycle.path.windows(2) {
            assert!(input.nodes[edge[0] - 1]
                .depends_on
                .contains(&input.nodes[edge[1] - 1].id));
        }
    }

    #[test]
    fn dependency_list_order_does_not_change_report() {
        let mut input = manifest(vec![
            node("a", TaskState::Pending, &["c", "b"]),
            node("b", TaskState::Completed, &[]),
            node("c", TaskState::Completed, &[]),
        ]);
        let first = analyze_dependency_graph(&input).unwrap();
        input.nodes[0].depends_on.reverse();
        assert_eq!(first, analyze_dependency_graph(&input).unwrap());
    }

    #[test]
    fn positional_structs_tagged_states_and_unknown_fields_are_rejected() {
        let value = example();
        assert!(parse(&json!([1, value["nodes"]])).is_err());
        let mut copy = value.clone();
        copy["nodes"][0] = json!(["node-private-a", "completed", []]);
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["nodes"][0]["state"] = json!({"completed":null});
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["nodes"][0]["depends_on"] = json!({});
        assert!(parse(&copy).is_err());
        let mut copy = value.clone();
        copy["nodes"][0]["extra"] = json!("private-input");
        assert!(parse(&copy).is_err());
        let mut copy = value;
        copy["extra"] = json!("private-input");
        assert!(parse(&copy).is_err());
    }

    #[test]
    fn duplicates_and_unknown_leaves_do_not_disappear() {
        let raw = serde_json::to_string(&example()).unwrap();
        for (old, replacement) in [
            (
                "\"schema_version\":1",
                "\"schema_version\":1,\"schema_versi\\u006fn\":1",
            ),
            (
                "\"state\":\"completed\"",
                "\"state\":{\"blocked\":null},\"state\":\"completed\"",
            ),
            (
                "\"depends_on\":[]",
                "\"depends_on\":[\"x\"],\"depends_on\":[]",
            ),
        ] {
            let duplicate = raw.replacen(old, replacement, 1);
            assert_ne!(duplicate, raw);
            assert!(parse_dependency_manifest(duplicate.as_bytes()).is_err());
        }
        let mut value = example();
        let repeated = value["nodes"][0].clone();
        value["nodes"].as_array_mut().unwrap().push(repeated);
        assert!(parse(&value).is_err());
        let mut value = example();
        value["nodes"][1]["depends_on"] = json!(["node-private-a", "node-private-a"]);
        assert!(parse(&value).is_err());
        let mut value = example();
        value["nodes"][1]["state"] = json!("unknown-private-state");
        assert!(parse(&value).is_err());
    }

    #[test]
    fn identifiers_and_schema_are_bounded_and_canonical() {
        for id in ["", "../secret", "a..b", "a.", "UPPER", "a/b", "é", "x\n"] {
            let mut value = example();
            value["nodes"][0]["id"] = json!(id);
            assert!(parse(&value).is_err());
        }
        for version in [json!(0), json!(2), json!(1.0), json!("1"), json!(true)] {
            let mut value = example();
            value["schema_version"] = version;
            assert!(parse(&value).is_err());
        }
        let mut value = example();
        value["nodes"] = json!([]);
        assert!(parse(&value).is_err());
        let mut value = example();
        value["nodes"][0]["id"] = json!("a".repeat(MAX_ID_BYTES));
        assert!(parse(&value).is_ok());
        value["nodes"][0]["id"] = json!("a".repeat(MAX_ID_BYTES + 1));
        assert!(parse(&value).is_err());
    }

    #[test]
    fn limits_preserve_maximum_chain_and_graph_edge_budget() {
        let mut nodes = Vec::new();
        for index in 0..MAX_NODES {
            nodes.push(DependencyNode {
                id: format!("node-{index}"),
                state: if index == 0 {
                    TaskState::Completed
                } else {
                    TaskState::Pending
                },
                depends_on: if index == 0 {
                    vec![]
                } else {
                    vec![format!("node-{}", index - 1)]
                },
            });
        }
        let mut input = manifest(nodes);
        let result = analyze_dependency_graph(&input).unwrap();
        assert_eq!(result.topological_order.len(), MAX_NODES);
        assert_eq!(result.ready_ordinals, vec![2]);
        input.nodes.push(node("extra", TaskState::Pending, &[]));
        assert!(analyze_dependency_graph(&input).is_err());
        let mut input = manifest(
            (0..101)
                .map(|index| DependencyNode {
                    id: format!("node-{index}"),
                    state: TaskState::Pending,
                    depends_on: (0..100).map(|index| format!("missing-{index}")).collect(),
                })
                .collect(),
        );
        assert!(analyze_dependency_graph(&input).is_err());
        input.nodes.pop();
        assert!(analyze_dependency_graph(&input).is_ok());
        input.nodes[0].depends_on.push("one-more".into());
        assert!(analyze_dependency_graph(&input).is_err());
    }

    #[test]
    fn malformed_json_and_exact_byte_limit() {
        let raw = serde_json::to_vec(&example()).unwrap();
        let mut padded = raw.clone();
        padded.resize(MAX_DEPENDENCY_BYTES, b' ');
        assert!(parse_dependency_manifest(&padded).is_ok());
        padded.push(b' ');
        assert!(parse_dependency_manifest(&padded).is_err());
        for invalid in [b"{}{}".as_slice(), b"[".as_slice(), b"\xff\xfe".as_slice()] {
            assert!(parse_dependency_manifest(invalid).is_err());
        }
    }

    #[test]
    fn output_and_errors_do_not_echo_private_ids() {
        let mut input = parse(&example()).unwrap();
        input.nodes[0].depends_on.push("secret-absent-ref".into());
        let output = serde_json::to_string(&analyze_dependency_graph(&input).unwrap()).unwrap();
        for raw in ["node-private-a", "node-private-b", "secret-absent-ref"] {
            assert!(!output.contains(raw));
        }
        input.nodes[1].id = "private-invalid-id/".into();
        assert!(!analyze_dependency_graph(&input)
            .unwrap_err()
            .to_string()
            .contains("private"));
    }
}
