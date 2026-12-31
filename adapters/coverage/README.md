# Offline LCOV coverage accounting (prototype)

Partial development item 30. This standard-library Python 3.10+ evaluator
counts **declared tracefile records**, not source lines, executed tests, or
independently measured program behavior. It does not instrument a project,
open source files, execute tests, access a database or make network/API requests.
The input must be a separately prepared local LCOV tracefile.

```sh
python3 -B lcov_offline.py fixtures/synthetic-7-of-10.info
python3 -B -m unittest discover -s tests -v
```

The synthetic fixture contains exactly 10 line entries, seven with nonzero hit
counts, four branch entries (two hit), and two functions (one hit). This means
70.00%, 50.00%, and 50.00% **within that declared fixture**, respectively. It
says nothing about overall software test adequacy or uninstrumented code.

## Supported input

UTF-8 LF or CRLF; a final CR is also tolerated as a terminator. Blank lines allowed; one bounded regular local file.
An optional `TN:` test name precedes each `SF:` source record, terminated by
literal `end_of_record`. Source, test and function names are opaque for this
analysis; they are never interpreted as paths, emitted, or opened. The same
source identity cannot occur twice: premerge per-source tracefiles with an
approved producer before supplying them; this parser never sums duplicate
source records or guesses how to merge them.

- `DA:line,count[,checksum]`, `LF:found`, `LH:hit`. Lines are positive integers;
  counts are nonnegative integers. The optional bounded ASCII checksum is
  accepted as opaque metadata, not verified.
- `BRDA:line,block,branch,taken`, `BRF:found`, `BRH:hit`. Block/branch are
  nonnegative integer IDs; `taken=-` means a known branch with no executed
  containing block (not hit), not missing records. Count zero is also not hit.
- Legacy `FN:start,name` or `FN:start,end,name`, `FNDA:count,name`, `FNF:found`,
  `FNH:hit`. A numeric second component followed by a comma denotes end line;
  other commas in names are retained (numeric-comma-prefixed names are outside
  this supported grammar). Require unique names per source; a count requires a
  matching definition. A declared definition without FNDA has an unknown hit
  value, **not** an assumed zero.
- Other records, including modern FNL/FNA, MC/DC, VER or extensions, are
  explicitly unsupported and rejected. Duplicate DA line numbers, BRDA
  triples, function definitions/counts or totals are rejected. A record
  without a source, invalid number, malformed/truncated record, or
  contradictory claims is invalid.

Bounds: 2 MiB input, fewer than 200,000 newline separators, 16 KiB physical
line, 1,000 sources, 100,000 detailed records, integer maximum 10^12 and at
most 13 decimal digits; identifiers are bounded printable strings. No stdin
or streaming pipe input. Final links, nonregular files, oversized files and
file replacement are rejected using available lstat/open/fstat checks; Windows
explicit UNC/device/alternate-stream paths rejected before file access.
These are not filesystem confinement or native Windows runtime validation.
Select local files only; parent links or mapped/mounted remote filesystems
can cause operating-system traffic outside the parser's control.

## Accounting and output

For each source and metric independently, compare claimed found/hit totals
against detail records. A contradiction rejects the entire report; totals
across sources cannot cancel errors. A claimed hit count for incomplete
functions must be within the known hit lower bound and the possible unknown
hits. It does not resolve missing observations.

Each metric reports:
- `recorded_found`, `recorded_known_hit`, `recorded_unknown_hit`: only
  provided detail records, not source-code estimates. If no metric data is
  present at all, these are null. Known hit counts are a lower bound if unknowns
  remain.
- `declared_found` / `declared_hit`: sums of corresponding source claims only
  when every source supplied that claim; otherwise null.
- total/reporting/complete source record counts.
- `declared_consistent`: all source records contain both claims, match detail
  records and have known hit counts; positive denominator gives a decimal
  percentage string rounded half-up to two places.
- `not_instrumented`: all source records explicitly declare and match zero
  details; percentage is null.
- `partial`: some information exists, but claims or details are incomplete;
  percentage is null even if all *provided* lines were hit.
- `unknown`: no metric data provided; percentage and counts are null.

A complete declaration can omit uninstrumented files, and no percentage
represents independently verified project coverage. A valid record with all
metrics absent gives top-level unknown; valid parsed projections otherwise
give evaluated. Empty report or unreadable path is blocked. Invalid input
produces a fixed reason code and null metric amounts, never raw input,
filenames, source/test/function names, checksums or exception text.
Exit 0 = evaluated/unknown, 2 = invalid, 3 = blocked. The gate is always
indeterminate; verification always unverified_import. No state is written.

## Limitations

There is no source inventory, compiler integration, line mapping, branch or
function coverage certification, mutation testing, or claim about the quality
of the tested application. Reports are preparatory offline evidence only.
