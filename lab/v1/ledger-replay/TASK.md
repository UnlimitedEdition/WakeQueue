# Replay a delivery ledger

Task ID: `ledger-replay` · WakeQueue Lab v1

A depot occasionally receives the same movement more than once. Reconstruct balances without double-counting retransmissions.

## Input and output

Input is an array of movements `{"id":str,"bin":str,"delta":int}`. Return `{"balances": {bin: int, ...}}` or `{"error":"conflict","id":str}`.

## Acceptance criteria

- Process records in input order. The first occurrence of each id applies its signed delta.
- An exact retransmission has no effect. Reusing an id with a different bin or delta returns conflict immediately with that id.
- Keep bins whose balance reaches zero. Different ids always count separately, even when their bin and delta match.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
