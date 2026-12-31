# Split an integer credit

Task ID: `split-cents` · WakeQueue Lab v1

Distribute a credit across ordered invoice lines without losing a cent, even at large values.

## Input and output

Input has `total` (integer 0..10¹⁵) and nonempty `weights` (integers 0..10¹² with positive sum). Output an integer list in original order.

## Acceptance criteria

- Use exact arithmetic. For each line start with floor(total × weight / sum(weights)).
- Assign leftover cents, one per line, by descending integer remainder of (total × weight) divided by sum(weights), breaking ties by original index.
- The result sums to total, leaves zero-weight lines at zero and preserves the original order.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
