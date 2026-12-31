# Offer seats in queue order

Task ID: `seat-offers` · WakeQueue Lab v1

A venue has expiring offers and a waiting list. Compute the next offers without changing existing reservations.

## Input and output

Input: `capacity` and `now` are nonnegative integers; `sold` is a list of distinct customer IDs; `held` is a list of objects with `id, until`; `waiting` a list with `id, joined`. Output only a list of newly offered IDs.

## Acceptance criteria

- A hold is active strictly while until > now; sold or actively held customers must never receive a new offer.
- A person may appear in sold and held or have multiple holds: count occupied places by distinct ID, not records. Negative free capacity is treated as zero.
- For each unique waiting ID take its earliest joined time. Sort eligible customers by joined time then ID (ASCII lexicographic order); emit at most the available capacity.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
