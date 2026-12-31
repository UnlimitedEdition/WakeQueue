# Choose an interface language

Task ID: `locale-choice` · WakeQueue Lab v1

A small kiosk receives an ordered list of language preferences. Choose one supported locale without losing the fallback preference.

## Input and output

Input: `supported` is a nonempty list of unique case-insensitive language tags in preferred order; `requested` is an ordered list of language tags. Output the selected string with the exact spelling in supported. Tags contain ASCII letters/digits and hyphens; this is a small product rule, not HTTP Accept-Language.

## Acceptance criteria

- Process requested tags in order. For each, try a case-insensitive exact match first.
- If no exact match, drop trailing subtags one at a time and try each resulting tag as an exact supported tag. Do not invent regional siblings.
- The wildcard * selects the first supported entry at its position. If nothing matches, return the first supported entry.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
