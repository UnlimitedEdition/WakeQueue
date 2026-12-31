# Offline documentation link consistency (experimental)

Partial roadmap **#32**: examine ordinary relative Markdown links against an
explicit frozen manifest. This is a bounded lexical evaluator, not a general
Markdown renderer, network link checker, repository walker, documentation
completeness audit or native verified WakeQueue evidence integration. It never
opens a referenced path or URL, resolves a symlink target, runs a snippet or
calls a service. All supplied examples are invented.

## Run the controls

Use Python 3.10 or later with no additional packages or network requests:

    python3 -B doc_links.py fixtures/golden.json
    python3 -B doc_links.py fixtures/eighty-links.json
    python3 -B -m unittest discover -s tests -v

The golden manifest declares six files, including four Markdown documents.
Two documents are analyzed; one has no snapshot and one contains unsupported
Markdown. Fourteen links are observed, with exactly six listed targets, two
absent targets, two invalid relative paths and four unverified destinations.
One fenced block and one same-line inline code span are ignored. The
eighty-links fixture observes 80 matching links, not 80 distinct files or proof
of project health. Exit zero means the offered declaration was evaluated, not
that every link, document or entire project passed.

## Input contract v1

Supply one bounded UTF-8 JSON file. The root has exactly four fields:

- schema_version: integer 1.
- source: synthetic or recorded_redacted. This producer declaration is not
  independently verified.
- files: ordered list of normalized virtual repository-relative **file** paths,
  including every Markdown document in the chosen projection.
- documents: ordered list of objects with exactly path and markdown (the
  entire available textual snapshot). Each path must be a uniquely declared
  .md or .markdown file (case-insensitive extension detection); omission from
  documents is an unknown snapshot, not an empty document. An explicitly
  empty string is a present empty snapshot.

The virtual tree grammar is case-sensitive, ASCII, slash-separated; component
characters are letters, digits, periods, underscores and hyphens, with no
empty component, dot/dot-dot segment or trailing period in a manifest path.
Absolute, drive-prefixed, backslash and other noncanonical paths are rejected.
Directories are implicit prefixes of files, never a separate manifest entry.
Duplicate file paths, duplicate snapshots, undeclared snapshots and a file
that is also a directory prefix invalidate the whole declaration. This
restricted virtual path grammar does not claim compatibility with native
filesystem names or actual repository contents. It does not decode percent
escapes, normalize Unicode, fold case or infer extensionless destinations.

Only explicitly included files can establish a listed target. A reported
missing target is missing from this manifest, not a proven missing real file;
the producer is responsible for the manifest scope, freshness and completeness.
No directories, symlinks, permissions, file contents, generated paths,
canonical web routes, links in non-Markdown files or anchor identities are
established by a listed path.

## Supported Markdown subset

The lexical scanner recognizes unescaped single-line ordinary inline links
such as a label in square brackets immediately followed by a destination in
parentheses. Labels cannot be nested or include escaping, backticks or angle
markup. Multiple links on one line, plain top-level prose, headings and
ordinary top-level list-item lines are accepted. This is not a full CommonMark
or GFM parser.

Top-level fenced code (backtick or tilde with a matching delimiter of at
least the opening length) is ignored; same-line balanced backtick code spans
are ignored too. No text inside an ignored block/span is considered a link.
An unclosed fence/span or other ambiguous syntax is not assumed safe. A single leading BOM is ignored
as a transport marker; a first-line frontmatter delimiter is unsupported even
with trailing ASCII spaces, tabs or CR. When
reference-style labels, image syntax, raw HTML/autolinks, obvious bare URLs,
blockquotes, indented/complex contexts, escapes outside a candidate,
multiline/nested brackets/parentheses or recognized frontmatter/math-block
markers are encountered, the **entire document** is marked unverified and
nothing from that source is counted as a checked link. This conservative
behavior avoids returning a partially green result from a document whose
syntax the evaluator cannot interpret. It does not guarantee detection of
every Markdown extension or raw/implicit link syntax.

Ordinary recognized link candidates are classified as follows:

- target_present: normalized virtual file listed in the manifest; does not
  establish accessibility, snapshot presence, correct contents, or real
  existence.
- target_missing: ordinary virtual file absent from the manifest; does not
  establish actual absence.
- invalid_relative_path: unsupported simple path, absolute/drive/backslash
  path, file used as a directory, or parent traversal above the declared
  root. Dot and parent segments are allowed in link destinations only when
  lexical normalization stays inside the declared root.
- unverified: external URI or scheme-relative destination, anchor (including
  a file with a fragment), query, empty destination, directory target,
  title/angle markup, encoded or otherwise unsupported destination syntax.
  No anchors, URLs or complex destinations are fetched or checked. In
  particular an external URI may have any scheme and is never opened; a
  missing local file followed by an anchor/query is not inferred from this
  unsupported destination.

The parser's strict path and lexical rules are not a substitute for actual
rendering: unsupported characters, syntax or extensions can hide links that
are outside its scope. Never use zero target_missing as a release criterion.

## Output, resource bounds and privacy

Status evaluated describes only the offered declaration. Whole-project
verdict is always not_established, including complete, empty, all-missing and
all-unverified projections. Evidence is always offline_manifest_unverified.
The four link counters sum to links_observed, and declared_documents
reconciles with both present/missing snapshots and analyzed/unverified
documents. An unverified document contributes no link counts; its unknown
number of links is not implicitly zero. Each document uses file_0001 etc.,
the **one-based ordinal of its path in files**. Link references are one-based
per analyzed document in lexical order; they identify occurrences, not unique
targets. Original path/text/URL/labels and raw diagnostics are absent from all
output; fixed categories and reference ordinals only. Aggregates may still
be private; review before sharing. Retain the original redacted projection
privately to locate a reported occurrence.

An invalid input or exceeded resource limit returns inconclusive with no
counts or dispositions. Limits: 2 MiB input, 4 MiB output, JSON depth 12 and
20,000 parsed values, 2,000 declared files, 256 snapshots, 256 KiB per snapshot,
20,000 lines per snapshot, 16 KiB per physical line, 10,000 recognized links
per document and aggregate, 1,024 characters per path, 32 components, 128
characters per component. Duplicate JSON keys, unsupported numbers, invalid
UTF-8 and surrogate code points are rejected.

Only the single selected local manifest is opened. Its final path must be a
bounded regular file, not a symlink or Windows reparse point; explicit
UNC/device/ADS paths are refused on Windows. Nonblocking/no-follow flags are
used where supported and opened identity/type/size are checked. This is
**not filesystem confinement**: parent-directory links, mapped drives,
same-inode changes and underlying filesystem races are not prevented. Keep
the selected input on a trusted local filesystem. The virtual link targets
themselves are never accessed.

CLI exit 0 means evaluated; exit 2 means inconclusive. Neither implies
verified evidence, completeness, approval of external links or any real
project-wide success. No files are changed by the evaluator.
