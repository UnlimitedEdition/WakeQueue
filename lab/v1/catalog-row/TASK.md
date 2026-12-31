# Decode a quoted catalog row

Task ID: `catalog-row` · WakeQueue Lab v1

A vendor shares one line from a UTF-8 catalog. Decode commas and literal quotes without trimming meaningful spaces.

## Input and output

The payload is a string representing one record (no CR or LF). Output `{"cells":[...]}` or `{"error":"invalid_row"}`.

## Acceptance criteria

- Comma separates cells; consecutive commas make empty cells, including an empty trailing cell; an empty record is a single empty cell.
- A quoted cell starts with a double quote at the beginning of that cell. Commas inside are literal and paired double quotes inside represent a single literal double quote.
- Reject a quote inside an unquoted cell, an unterminated quoted cell, or any character other than comma/end after the closing quote. Preserve whitespace and Unicode.

Edit only `solution.py`, preserving `solve(payload)`. No network, disk access, third-party packages or clock. All inputs satisfy the stated schema; behavior outside it is not scored.
