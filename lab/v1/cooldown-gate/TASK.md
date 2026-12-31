# Schedule the next retry

Task ID: `cooldown-gate` · WakeQueue Lab v1

A batch importer may retry only within a user-specified budget and deadline. Decide without touching a system clock.

## Input and output

Input: integer epoch minutes `now, deadline, last`; nonnegative integers `failures, max_attempts, base, cap`; boolean `complete`. Return `{"state":"closed"}`, `{"state":"stop","reason":"budget"|"deadline"}`, `{"state":"ready"}` or `{"state":"wait","at":int}`.

## Acceptance criteria

- Complete always wins. Next apply the attempt budget: stop if failures >= max_attempts.
- Compute earliest retry as now for a first attempt, otherwise last + min(cap, base × 2^(failures−1)). The deadline is exclusive: stop with deadline if max(now, earliest retry) >= deadline.
- When earliest retry <= now return ready; otherwise return wait with that minute. Inputs have failures <= 64.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
