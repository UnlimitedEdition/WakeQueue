# Technical SEO snapshot auditor (preparatory evaluator)

A Python 3.10+ standard-library tool for a **declared local snapshot
projection**, part of roadmap 22. No crawler, browser, HTTP request, DNS
lookup, external XML resource, package installation or application execution
is performed. No production site or real Google index is checked.

```sh
python3 -B audit.py < fixtures/valid.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means the manifest was evaluated, not that the site passed. Exit 1
means invalid/unsupported input, with a fixed reason; exit 2 means unsupported
CLI arguments. This is not an independently verified WakeQueue gate.

## Explicit version 1 manifest

See [valid.json](fixtures/valid.json) for a complete example. The top-level
fields are exactly:

- `schema_version`: integer 1.
- `canonical_origin`: a literal lowercase ASCII HTTPS origin, no port,
  credentials, fragment, path, or trailing slash; for example
  `https://demo.invalid`.
- `sitemap_url`: an absolute URL on that origin, expected in robots.txt.
- `robots_txt`, `sitemap_xml`: local snapshot text, or null if unavailable.
- `routes`: one or more individually declared, unique same-origin URLs.

Each route contains exactly:

- `url`, `classification` (`public` or `private`), and expected
  `lang` (ASCII locale tag, case-insensitive comparison, not a complete
  BCP 47 validator).
- `canonical_url`: exact same-origin absolute canonical URL, or null to
  explicitly expect no canonical element. A public route must name a
  declared self-canonical public route (itself or an alias target).
- `server_html` and `rendered_html`: complete supplied HTML snapshots as
  strings, or null when unavailable. The tool does not obtain or verify
  either snapshot's provenance.
- `required_text`: declared strings, normalized for whitespace;
  `required_links`: declared exact absolute same-origin URLs. Both arrays
  define checks to apply separately to the server and rendered snapshots.
  Empty arrays mean no text or link expectations were declared. The report
  records the count; it does not infer the rest of an application's contents.

URL comparison uses exact strings with a restricted ASCII HTTPS syntax,
without fragments, credentials, ordinary dot segments, or invalid percent
escapes or raw unsafe punctuation (angle/curly/square brackets, pipe, caret, backtick and quotes; percent-encoded literals remain literal URL syntax). It does not normalize equivalences, follow redirects, establish
canonical host routing, or test HTTP behavior. An unclassified sitemap URL
is **unknown**, not automatically public.

## Supported checks

### HTML snapshots

A bounded `HTMLParser` checks explicit, balanced html/head/body structure
and collects exactly one nonempty title, description meta and body h1,
the declared HTML lang, and the exact canonical link policy. A canonical
link must be absolute and match the declared origin and URL. Duplicate
attributes, ambiguous nesting, missing document structure, optional-end-tag
error recovery and unsupported declarations produce an indeterminate
snapshot; browser DOM reconstruction, full browser-valid HTML content-model/nesting validation and semantic repair are out of scope.

Public routes must not declare a global `noindex`; private routes are
expected by this manifest policy to declare global `noindex`. Supported
global robots meta tokens are standalone comma-separated index, noindex, follow, nofollow, all, none. A qualified unknown directive's parameter (such as max-snippet: noindex) is not interpreted as a separate noindex token.
Other tokens and recognized crawler-targeted directives are marked
unsupported, not interpreted as complete crawler-specific rules. A known
global noindex is still detected in a partially unsupported meta declaration.
Absence of a private global noindex is a **snapshot policy finding** only:
authentication, HTTP X-Robots-Tag, actual HTTP status, crawl behavior and
index presence are not available. A robots.txt disallow is not equivalent
to noindex or authentication.

The declared text search uses normalized structural body text, with spaces
between data chunks. Script, style, template, noscript, textarea, iframe, xmp, noembed, noframes, SVG and MathML subtrees and comments are excluded; plaintext is unsupported. This is **not visual text
visibility or meaning**; CSS hiding, accessibility names, shadow DOM,
CSS-generated content, semantic equivalence, and browser-specific parsing
are not evaluated. Links are structural body anchor hrefs, resolved against
the declared route URL when there is no base element. With a base element,
declared link checks are unknown. Link inclusion does not prove the
destination exists, returns 200 or is safe.

### robots.txt

Supported subset: zero or one `User-agent: *` group with literal ASCII
Allow/Disallow path prefixes, ignoring empty rules and comments. The longest
matching literal prefix wins; Allow wins equal-length ties. Only CR, LF and CRLF line separators are accepted; Unicode or other control line separators yield an unknown result. The exact
declared Sitemap directive must be present. Named/multiple groups, wildcard
patterns, end anchors, percent-encoded or query-dependent patterns, and
other fields are unsupported; no crawl ruling is made for such a document.
When literal rules exist, public route URLs with percent-encoded paths or
queries are also marked unsupported for path matching. Private route access
is not verified.

### Sitemap

Supported subset: one standard sitemaps.org URL set with one loc per url
record. Optional lastmod, changefreq and priority values are not assessed.
A sitemap index or extension structure is unsupported. DTD/entity
declarations and any NUL are rejected **before parsing**; the decoded Unicode manifest text is converted only to UTF-8 and incompatible XML encoding declarations are rejected. ElementTree is not used to fetch anything. Explicit depth/node/input limits apply. The auditor checks
loc syntax/origin, duplicates, declared private and noncanonical alias
entries, and absence of declared public self-canonical routes. It does not
know whether a snapshot is complete, deployed, current or indexed by Google,
and it does not request indexing.

## Outcome and bounded evidence

- `evaluation: complete` covers only this supported manifest projection;
  `partial` records unavailable or unsupported evidence. `verdict: fail`
  indicates a definite declared policy mismatch; otherwise any unknown
  prevents a pass. Invalid input uses an indeterminate verdict and fixed
  reason code, without fabricated zero counts.
- Reports contain counts, fixed issue codes and route/declared-check ordinals
  only. Route ordinals are one-based manifest positions. No URLs, HTML,
  metadata, required text/links, locale values, raw diagnostics, private
  markers or XML content are emitted. Aggregates may describe project
  structure; review them before sharing.
- Limits: 4 MiB UTF-8 manifest; JSON nesting 16; integer tokens 20 digits;
  1–128 routes; URL length 2,048 ASCII bytes; 128 KiB per HTML snapshot,
  parser nesting 128 and 20,000 start tags; 64 KiB robots; 256 KiB sitemap,
  XML nesting 16, 4,096 nodes and 500 loc records; 64 declared text or
  link expectations per array (512 UTF-8 bytes per required text); 1,000
  detailed findings. Totals still count all evaluated findings and state
  exactly how many details were omitted.

The bundled synthetic cases cover an internally consistent manifest, explicit
server/rendered and sitemap/robots policy mismatches, and unknown snapshots or
unsupported grammar. This is not full technical SEO coverage, a source-code
audit, proof of indexing, metadata search ranking advice or a live-site report.
