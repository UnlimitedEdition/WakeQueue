# Fold a versioned record

Task ID: `revision-fold` · WakeQueue Lab v1

A replicated status board can receive revision events out of order. Expose the unambiguous prefix and identify the first missing revision.

## Input and output

Input: array of objects with positive integer `rev` and string `value`. Return `{"version":int,"value":str|null,"missing":int|null}` or `{"error":"conflict","rev":int}`.

## Acceptance criteria

- Two different values for the same revision are a conflict, even beyond a gap. If multiple revisions conflict return the lowest conflicting revision. Exact duplicates are harmless.
- Apply the longest consecutive prefix starting at revision 1, regardless of input order. Return the last applied value (null at version 0).
- Set missing to the first gap only if a higher revision exists; otherwise null. The returned version need not equal the highest received.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
