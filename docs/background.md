# Why a queue for deferred coding work?

The recent discussion of technological deflation asks whether a difficult,
non-urgent task might become less expensive when development tooling improves.
[Boris Cherny's December 2026 post](https://x.com/bcherny/status/2133385146942529738)
is reported in [Benchmark](https://benchmark.rs/vesti/softver-i-servisi/sta-je-sleep-theory-oko-koje-se-u-poslednje-vreme-podigla-velika-prasina-u-strucnoj-javnosti/).
The observation motivates a practical question; it is not evidence that any
particular future model will solve a task or reduce its cost.

WakeQueue focuses on an operational gap: retain a precise task definition and
its previous outcomes so a future comparison is possible. A new model name is
an opportunity for a test, not a reason to discard acceptance criteria or leave
an incident unresolved. The cost of delay can outweigh any future reduction in
the cost of implementation. The owner remains responsible for that decision.

Other projects solve related problems. [SWE-bench](https://github.com/SWE-bench/SWE-bench)
collects real software issues for benchmarking. The
[Sleep working paper](https://github.com/Deng-Yao/Sleep) examines the broader
hypothesis. WakeQueue's small original [lab](../lab/README.md) is not a substitute
for a large independent benchmark and its case counts cannot be compared with
those datasets. Our product is a local evidence and decision workflow, not a
new general-purpose model leaderboard.

See [the experiment protocol](experiment-protocol.md) for fair comparison
conditions and [decision policy](decision-policy.md) for immediate escalation.
