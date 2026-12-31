# Dictionary parity (preparatory evaluator)

An offline, standard-library Python 3.10+ evaluator for one explicitly
versioned translation dictionary format. It reads one bounded JSON document
from standard input. It does not discover project files, execute application
code, load plugins, contact translation services, or inspect production.

```sh
python3 -B parity.py < fixtures/equal.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means the input was evaluated, **not that parity passed**. Read the
JSON verdict. Exit 1 means input was malformed, unsupported, or outside the
contract; the report contains only a fixed error code. Unsupported command
arguments return exit 2 without echoing them.

## Version 1 input

```json
{
  "schema_version": 1,
  "baseline_locale": "en",
  "locales": [
    {
      "locale": "en",
      "fallback": null,
      "messages": {"welcome": "Hello, {person}"}
    },
    {
      "locale": "sr-Latn-RS",
      "fallback": "en",
      "messages": {"welcome": "Zdravo, {person}"}
    }
  ]
}
```

Only the displayed structural fields are accepted. The baseline must exist,
have at least one key, and have no fallback. There must be at least two
dictionaries. Locale labels are limited ASCII tags with a 2–8 letter primary
subtag and up to six 1–8 alphanumeric subtags. They are compared
case-insensitively; this is not a complete BCP 47 validator. Message keys are
exact strings, without C0/DEL control characters, up to 160 UTF-8 bytes. Keys
are case-sensitive and are not Unicode-normalized. Each value must be a
string. Duplicate structural fields and duplicate locale identities make the
manifest invalid. Duplicate message keys are retained as ambiguous and
reported, including duplicate keys encoded with a JSON Unicode escape.

The version 1 placeholder dialect is **simple named braces only**. A field is
`{identifier}` with an ASCII letter or underscore first, then up to 63
letters, numbers or underscores. `{{` and `}}` represent literal braces.
Fields may be reordered; the exact multiset, including repetitions, must
match. This format is not ICU MessageFormat, printf, JavaScript templates,
i18next, or framework-specific interpolation. Normalize dictionaries to this
declared dialect before using the evaluator. Unbalanced braces and other
brace grammar are marked unsupported; syntax without these braces is literal
text in this version. The evaluator cannot identify an undeclared dialect
or judge language quality. Empty strings are treated as literal strings;
there is no universal rule here that every value must be nonempty.

Fallback is an explicit nullable locale reference. It is checked
statically: unknown targets and cycles are findings. A missing key is
still a missing translation even when a chain reaches a unique compatible
source value. Fallback resolution follows the nearest provider along a valid
chain; ambiguous duplicate values and unsupported placeholders cannot
establish fallback parity. This does not prove that any application implements
the declared fallback rule.

## Report and limits

- `evaluation`: `complete` or `partial`, separately from `verdict` of
  `pass`, `fail`, or `indeterminate`. Unsupported placeholder comparisons
  make evaluation partial. A proven gap takes precedence over an unknown;
  otherwise an unknown prevents a pass.
- Invalid or unsupported documents have `evaluation: invalid_input` or
  `unsupported_input` and `verdict: indeterminate`, not a false zero count.
- Fixed finding categories cover missing and extra keys, ambiguous duplicate
  keys, named-placeholder mismatches, unsupported syntax and unavailable
  comparisons, invalid fallback declarations, and static fallback outcomes.
  An unresolved or resolved fallback is supplemental to the missing-key finding.
- Every locale and key reference in successful output is a 1-based ordinal.
  Locale ordinals follow manifest order. Key ordinals follow first occurrence
  in the baseline, then first occurrence of target-only keys in manifest order.
  The report is reproducible for the same ordered input; it contains no raw
  locale labels, message IDs, translation text, placeholder names, source
  paths, or parser diagnostics. Ordinals are not stable identifiers across
  arbitrary manifest reorderings. Counts and ordinal references can still
  describe application structure; review even aggregated reports before sharing.
- Limits: 1 MiB UTF-8 input; integer literals at most 20 digits before conversion; 2–32 locales; at most 2,000 message entries per
  locale and 10,000 total (duplicates count towards the limit); at most 4,096
  UTF-8 bytes per translation. At most 1,000 detailed findings are emitted.
  Counters include every evaluated finding and `findings_omitted` records
  the exact number omitted from detail.

The three synthetic fixtures exercise passing parity with reordered fields,
definite gaps with fallback and duplicates, and unsupported brace syntax.
Passing tests establish only this evaluator's declared contract. This report is
not an independent WakeQueue gate, a browser translation test, full locale
coverage, translation proofreading, or a deployed application audit.
