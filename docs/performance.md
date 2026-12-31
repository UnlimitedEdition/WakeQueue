# Local report benchmark

This measures the **Rust report path**, not model inference or the efficiency of
waiting. It answers a narrow question: how much wall time does a fresh CLI
process take to read, validate, classify, and serialize a queue?

## Reproduce

From the repository root, with a release toolchain and Python 3:

```sh
cargo build --release --locked
python3 scripts/bench_report.py target/release/wakequeue --runs 25
```

On Windows the binary is `target/release/wakequeue.exe`. If you set
`CARGO_TARGET_DIR`, pass the binary from that directory instead. The harness
creates deterministic, explicitly illustrative inputs in a temporary directory;
it does not open a repository or call a model.

## One measured run (31 December 2026, UTC)

WakeQueue 0.1.0 preview, optimized release build with its locked dependencies.
Rust 1.101.0; Python 3.12.16; Linux 6.18.64 on x86-64. The shared host reported
an AMD EPYC 9V45; this was not a dedicated machine. The executable was
2,294,680 bytes. These are **queue-processing** latencies, not model results.

| Tasks | Attempts | Input → output (KiB) | First (ms) | Warm median (ms) | Warm p95 (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | 1.3 → 2.6 | 2.03 | 0.99 | 1.47 |
| 100 | 300 | 129.2 → 237.3 | 2.44 | 1.76 | 2.26 |
| 1,000 | 3,000 | 1,292.7 → 2,372.3 | 12.29 | 9.61 | 16.79 |

Each row has one first run and 25 measured repeats. The SHA-256 of the exact
local executable was `f2da482f499efbe90cb94579ce063d19f0ca1d22f004b4efd29a975ef76b24d0`.
It identifies the measured binary, not an official release artifact or a promise
of bit-for-bit builds on different machines.

## Reading the numbers

- One queue contains 1, 100, or 1,000 tasks. Each task has three dated attempts.
  The mix includes non-urgent retries, passed attempts, high-risk work, and due
  dates. The candidate identifier and decision date are fixed.
- Each timed observation starts a **new process**. It includes CLI startup,
  input reads, validation, decision generation, JSON serialization, and writing
  to the OS null device. It excludes queue generation, disk persistence of a
  report, dashboard import, and network.
- **First** means the first invocation on that freshly written input, not a cold
  boot or a flushed OS cache. The input has just been written and is likely
  cached. True cold-disk latency is **not measured**.
- **Median** and **p95** summarize subsequent fresh processes with the same
  input; p95 uses the nearest-rank sample. A separate untimed run checks the
  reported task and attempt counts. No timings are subtracted.
- Shared hardware, scheduling, storage, binary changes, antivirus, and background
  work affect these figures. Use the checked-in generator and the same binary
  on your hardware before choosing limits or making a performance claim.
