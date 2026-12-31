# Union of on-call windows

Task ID: `window-union` · WakeQueue Lab v1

Two service desks submit coverage windows. Return the occupied minutes inside the requested window, counting overlaps only once.

## Input and output

An object with `bounds: [lo, hi]` and `windows: [[a,b], ...]` (integer minutes, lo ≤ hi and a ≤ b). Return a nonnegative integer.

## Acceptance criteria

- All intervals are half open: [a,b). A zero-length interval covers no minutes.
- Clip each interval to the requested bounds before counting.
- The order, repetition and nesting of intervals must not change the result.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
