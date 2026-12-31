# Synthetic pricing reference (preparatory evaluator)

Scope: narrow offline preparation for WakeQueue roadmap **57 (price/tax
arithmetic)** and **58 (discount/coupon arithmetic)**. Python 3.10+ standard
library only. No store, real prices, tax authority, charging, refund, legal
policy, financial service, payment provider, network, project discovery or
code execution is used. This checks a **declared synthetic one-line arithmetic
contract**, not the production implementation of any checkout, price list or
legally required invoice. No tax rate, currency minor-unit scale, rounding
law or coupon policy is inferred from a country, market, provider or price.
The party preparing the fixture must explicitly supply every rule and
independent expected result.

```sh
python3 -B pricing_check.py < fixtures/known-cases.json
python3 -B pricing_check.py < fixtures/wrong-expected.json
python3 -B -m unittest discover -s tests -v
```

Exit 0 means the input was evaluated; read the `verdict` field. It does not
mean a product, reference case, charge, or release passed. Exit 1 means the
manifest was malformed, unsupported or unreadable, and exit 2 means invalid
CLI usage. The CLI operates only on one bounded stdin stream, prints fixed
usage errors, and never emits arbitrary argument/input text. Use a local
synthetic file for stdin. No output file is created by the evaluator itself.

## Version 1 contract and calculation

One manifest object contains `schema_version: 1` and nonempty `cases`. See
`fixtures/known-cases.json` for every field. Each case has a private case ID,
explicit policy, controlled UTC `now`, currency, integer `unit_minor` price,
nonnegative integer `quantity`, declared coupons, and `expected`. Currency
is a literal three-letter uppercase code, **not** an ISO-registry lookup;
`minor_unit_exponent` explicitly declares the scale (0–4). For example, a
fixture declaring EUR with exponent 2 interprets `1000` as 1,000 minor
units; no floating-point number or conversion of currency is accepted.
Currency codes must agree. Percentages are integer basis points, with
10,000 = 100%. The evaluator supports 0–10,000 basis points for both tax and
percentage discount, and treats any other declared rate as outside this
prototype's arithmetic domain, not as a universal legal bound.

Every policy field is required, with only these values supported:

| Field | Declared supported options |
|---|---|
| `tax_mode` | `exclusive` (price basis excludes tax), `inclusive` (price basis already includes tax) |
| `tax_basis_points` | 0–10,000, integer |
| `rounding` | `half_up` or `half_even`, applied to nonnegative rational minor units |
| `discount_order` | `declared_order` (list order, no hidden sorting) |
| `discount_scope` | `line_price_basis` (the entire remaining line subtotal, not per unit) |
| `coupon_combination` | `stack` or `single_active` (more than one active coupon rejected) |
| `validity_window` | `start_inclusive_end_exclusive` |
| `inactive_coupon_policy` | `ignore` or `reject` |
| `duplicate_coupon_policy` | `reject` (same exact declared coupon ID, even if inactive) |
| `amount_over_balance` | `cap` (limit the fixed amount to remaining line price) or `reject` |

All operations use exact Python integers. Define `subtotal = unit_minor *
quantity`. Reject/declare indeterminate if this exceeds the supported domain.
For a structurally valid list, duplicate ID is rejected first; then inactive
coupon rejection (if declared), then the combination rule. Only active coupons
are applied. An active zero discount still counts as applied. A coupon is
active at `valid_from <= now < expires_at`; timestamps are exact UTC seconds
(`YYYY-MM-DDTHH:MM:SSZ`) with valid calendar dates and start strictly before
expiry. No current wall clock, local timezone, leap second, grace period,
probabilistic eligibility or unmentioned conditions are used. Expired means
not active; the explicit inactive rule also controls not-yet-valid coupons.

Each percentage coupon reduces the remaining line by rounding
`remaining * discount_basis_points / 10000` in the declared tie mode. A
fixed-amount coupon reduces the remaining line by its integer minor-unit
value, once per line. `cap` may reduce it to zero; `reject` rejects when the
amount exceeds remaining balance. The order of coupons matters because each
applies to the remaining amount. Total discount is original subtotal minus
remaining. The arithmetic verifies the price basis below, not any national
invoice or tax-distribution rule:

- Exclusive: `net=remaining`, `tax=round(net*tax_rate/10000)`,
  `total=net+tax`.
- Inclusive: `total=remaining`, `tax=round(total*tax_rate/(10000+tax_rate))`,
  `net=total-tax`.

Round with integer division and remainder; ties go upward or to an even
quotient as declared. All reported amounts must be integer minor units within
0–10^12, including subtotal and final total; quantity is 0–10^6. The maximum
intermediate product remains bounded by the validated operands, and Python
uses arbitrary-precision integer arithmetic; no machine integer overflow or
float conversion is relied upon. Negative input and unrecognized policies
produce an indeterminate case, not a fabricated price.

A structurally valid rejection returns only a fixed reason: duplicate coupon,
inactive coupon, multiple active coupons or amount exceeds balance, according
to the declared rules above. Expected `priced` contains all amounts and coupon
counts. Expected totals must satisfy net + tax = total and the applicable
price-basis identity; the expected applied/ignored counts must account for all
coupons. Other arithmetic and counts are compared with the independently
specified expected values rather than overwritten or generated by the
checker. Status mismatch, reason mismatch, or specific value/count discrepancy
is a failure of **that fixture comparison**. An inconsistent expected total
or unsupported case is indeterminate, never attributed to production software.

## Evidence and privacy

The 25 passing synthetic controls are independently hand-calculated in
`fixture_builder.py` (no import or call to the reference evaluator). They cover
coupon ordering, tax inclusion, round ties and neighbors, zero price/quantity,
0%/100% discounts, fixed discount cap/reject, expired/expiry/start/near-expiry
boundaries, inactive and duplicate rejection precedence, combinations, and
maximum supported amount. The wrong-expected fixture deliberately changes a
coherent set of expected values; it must produce a mismatch. The unsupported
policy fixture must be indeterminate. These are not external independently
captured checkout amounts or proof of business correctness.

JSON input is capped at 1 MiB, 24 nesting levels, 100,000 values, 1–500 cases,
and 32 coupons per case. Integers are limited to 20 digits before conversion;
NaN, Infinity, floating-point/exponent numeric literals, duplicate JSON
members, duplicate case IDs and unknown fields are not silently accepted.
Output includes only fixed strings, counts and one-based case ordinals in
findings. It omits raw prices, tax and discount rates, currency values, case
and coupon IDs, timestamps, expected/actual values, field contents, and
untrusted diagnostics. Counts may themselves describe private business
activity; review before sharing. Keep the original inputs privately for
reproduction. `verification=offline_unverified_input` is mandatory. Complete
indicates all supplied comparisons could be evaluated under the declared
scope; partial comparisons preserve both definite discrepancies and unknowns.

The report is a standalone internal format, not a verified `CheckRun` or
release gate. A reviewed future bridge must bind the private frozen criteria,
fixture and environment fingerprints, origin and validity without inventing
measurement provenance. Missing scope includes real payment/tax providers,
legal tax compliance, actual cart/line/order allocations, negative credits,
shipping, currency conversion, tiered taxes, other rounding policies,
concurrent coupon use, real system/API output capture, and independently
verified expected data. Do not infer or execute those from this preparation.
