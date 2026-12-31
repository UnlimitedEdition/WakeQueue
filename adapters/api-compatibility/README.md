# Public API compatibility reference

Partial roadmap item **74** (W3). This source-checkout, standard-library
reference computes directional structural inclusion of two explicitly
declared synthetic API contracts. It does not open a project, parse OpenAPI,
call an endpoint, authenticate a client, send a request, or verify behavior.
Use only fictional aliases and literals; never provide real requests,
responses, credentials or customer data.

## Run

Python 3.11 or later. The program reads one bounded JSON document on standard
input and writes one JSON summary. It accepts no command-line arguments.

```sh
python3 -I -B -S api_compatibility.py < fixtures/compatible.json
python3 -I -B -S api_compatibility.py < fixtures/difference.json
python3 -I -B -S api_compatibility.py < fixtures/incomplete.json
python3 -B -m unittest discover -s tests -v
```

The fixtures are invented independent controls, not observations of services.
Their evaluations are respectively `declared_subset`,
`declared_incompatibility`, and `indeterminate`. Exit 0 means a valid
declaration was evaluated, not that compatibility passed. Exit 1 means invalid
input or failed input/output operation; no raw input or exception text is
reported. Nothing is scheduled or changed.

## Contract

Each input has exactly these root fields:

```json
{
  "schema_version": 1,
  "source": "synthetic",
  "baseline": {
    "scope_id": "fictional-api",
    "endpoint_coverage": "complete",
    "endpoints": [{
      "id": "fictional-operation",
      "request": {
        "field_coverage": "complete",
        "fields": [{
          "id": "fictional-count",
          "required": true,
          "domain": {"kind": "integer", "nullable": false, "values": [1, 2]}
        }]
      },
      "response_status_coverage": "complete",
      "responses": [{
        "status": 200,
        "shape": {"field_coverage": "complete", "fields": []}
      }]
    }]
  },
  "candidate": {
    "scope_id": "fictional-api",
    "endpoint_coverage": "complete",
    "endpoints": [{
      "id": "fictional-operation",
      "request": {
        "field_coverage": "complete",
        "fields": [{
          "id": "fictional-count",
          "required": true,
          "domain": {"kind": "integer", "nullable": false, "values": null}
        }]
      },
      "response_status_coverage": "complete",
      "responses": [{
        "status": 200,
        "shape": {"field_coverage": "complete", "fields": []}
      }]
    }]
  }
}
```

- `scope_id` is an opaque declared comparison identity, or null if unknown.
  Unknown or unequal scope identities prevent comparison. Matching aliases
  establish alignment only within the declaration, not authenticity.
- `endpoint_coverage`, `response_status_coverage`, and `field_coverage`
  are independently `complete`, `partial`, or `unknown`. Complete is a
  producer claim. Unknown listings must be empty. Complete object field
  listings can be empty, representing the closed empty object, not unknown.
  Complete status listings must have at least one distinct 100–599 integer.
- An endpoint alias or field alias begins with an ASCII alphanumeric character;
  subsequent characters may be alphanumeric, underscore, dot or hyphen.
  Maximum length is 80 characters. Double dots and trailing dots are
  rejected. Identities are case-sensitive, with no normalization. An endpoint
  alias represents the same declared operation; this tool does not discover
  methods, paths, routes or renamed endpoints.
- `request` and each status `shape` are a flat closed-object shape, or
  null when unknown/unsupported. Each response status has its own shape.
  Null shape does **not** mean a null body, no body, an empty object,
  or a permissive consumer. Bodyless responses, arrays, binary data and
  nested objects are outside this model.
- Each declared field may be present, and accepts at least one non-null
  literal. A field's `required` flag is true (always present), false
  (optional), or null (unknown). A null **value** is distinct from absence
  of a field. Fields are independent; there are no cross-field predicates,
  coercions, defaults, aliases, unions or optional object bodies.
- `domain: null` means value-domain metadata is unknown. A known domain
  declares exactly one kind, `boolean`, `integer`, or `string`, plus a
  true/false nullability flag. Its `values: null` explicitly means the
  whole **bounded** primitive domain, not unknown. A finite values list
  contains distinct, nonempty, same-kind choices; null is specified only
  by `nullable`. Boolean is distinct from integer; integer domain is
  -9,007,199,254,740,991 through +9,007,199,254,740,991 inclusive.
  The string model contains only the bounded opaque ASCII aliases above,
  not arbitrary HTTP/Unicode text. A full Boolean domain equals the
  finite list containing both true and false; the integer/string domains
  exceed the finite-choice cap. No float or numeric/string coercion.

Duplicate endpoint aliases within a catalog, duplicate field aliases within
a shape, duplicate status codes, duplicate literals and duplicate JSON
members (including escaped spellings of identical keys) are invalid.

## Direction and proof boundary

For the declared baseline client and candidate endpoint:

1. **Request:** all structurally allowed baseline request objects must
   belong to the candidate request object language (baseline ⊆ candidate).
2. **Response:** all statuses the candidate may emit must belong to the
   baseline status set; for every shared candidate status, its object
   language must belong to the baseline response language (candidate ⊆
   baseline). This is a closed historical *consumer* contract, not a claim
   that real clients reject unknown fields. A baseline status removed from
   a complete candidate listing creates no inclusion obligation by itself;
   operational behavior may still be incompatible.

For a directed source shape A and target shape B, every possible A field
must exist in B (even if optional in A); every B-required field must be
required in A; A's possible primitive literals and null must be accepted
by B. With a complete A listing, a target-only optional field imposes
no obligation. An unknown required flag on a shared field is
conservatively indeterminate unless a known independent difference
establishes incompatibility. Unknown value-domain metadata is not filled
with defaults. Known null, kind and finite-set differences are evaluated
only from known domain declarations.

Missing baseline endpoint in a complete candidate inventory is a known
declared incompatibility even with unknown endpoint shapes. A newly
declared candidate endpoint is classified separately only if baseline
inventory is complete and had no such alias. It imposes no structural
backward-inclusion obligation for previously declared endpoints. An empty
baseline endpoint inventory never establishes a positive aggregate.

Unknown or partial listing makes that comparison indeterminate unless an
independent known incompatibility exists. A known source field absent from
a **complete** target listing is a difference; absence from a partial
target listing is unknown. A complete source missing a target-required
field establishes a difference. Shared fields and statuses are compared
even when sibling coverage is partial. Known differences retain precedence
but every available field/status reason remains visible, so an indeterminate
sibling is not silently turned into evidence. Complete declared shape and
status inclusion can only yield a `declared_subset` within this restricted
model. It cannot establish complete API behavior.

Examples: adding an optional field is accepted in requests but fails the
opposite direction when a candidate emits that field and the frozen
consumer contract is closed. Making a formerly optional response field
required is narrower and may be accepted in the response direction;
making a required field optional allows omission and is not included.
Narrowing request enums fails inclusion; narrowing response enums may
satisfy inclusion. New response status not accepted by a complete baseline
status list fails inclusion. Dropping an old status alone is not proof
of behavioral compatibility.

## Output and limits

The public summary has fixed labels, counters, reason codes and ordinal
references. Endpoint ordinals follow baseline order then unmatched
candidate order. Request field ordinals follow baseline then unmatched
candidate order. Response status and body-field ordinals follow
candidate then unmatched baseline order. The private input is needed to
correlate ordinals, which are not stable across reordering. No aliases,
literal values, raw status codes, paths or input snippets are emitted.
Association patterns and counts may themselves be sensitive.

`input_status=evaluated` permits a structural outcome (including
indeterminate scope/correlation). `input_status=invalid` always returns
fixed indeterminate output and no endpoint rows. The summary explicitly
retains `actual_endpoint_called=false`,
`actual_client_compatibility=not_established`,
`full_api_behavior=not_established`,
`verification=offline_unverified_input`, and `gate=indeterminate` for
all inputs. No actual compatibility or release claim is ever made.

Bounds: 1 MiB UTF-8 JSON, maximum 24 value-depth levels, 100,000 values,
4,096 combined listed endpoint/status/field metadata entries, 128 endpoints
per catalog, 64 statuses per endpoint, 128 fields per shape and 64 finite
choices per domain. Non-integer number tokens and nonfinite numeric
constants are invalid; integer token and value size are checked before
use. Output is capped at 4 MiB. The bounded reader consumes at most the
input limit plus one byte; the CLI has no file paths or dynamic execution
arguments. No environment, filesystem inventory or networking is required.

The unit suite includes 28,561 independently enumerated complete
two-field Boolean-object inclusion pairs, covering absence, requiredness,
optional presence, finite values and nullability, plus strict malformed,
partial, scope, directional, resource and redaction controls.

Full #74 still needs a separately authorized and reviewed actual contract
collector, parsing of the project's supported wire formats and schema
dialects, version provenance, real consumer/client contracts, semantic and
runtime compatibility verification in an appropriate isolated test
environment. This reference does not provide those capabilities.
