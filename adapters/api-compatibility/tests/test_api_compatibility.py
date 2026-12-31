"""Synthetic directional oracle and strict import controls."""
from __future__ import annotations

from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import api_compatibility as a


MARKER = "PRIVATE-FICTION-COMPAT-UNIQUE-9Z"
MISSING = object()


def domain(kind="boolean", values=None, nullable=False):
    return {"kind": kind, "values": values, "nullable": nullable}


def field(name="field-a", required=False, values=None):
    return {"id": name, "required": required, "domain": values if values is not None else domain()}


def shape(fields=(), coverage="complete"):
    return {"field_coverage": coverage, "fields": list(fields)}


def endpoint(name="endpoint-a", request=None, responses=None, coverage="complete"):
    return {"id": name, "request": request if request is not None else shape(),
            "response_status_coverage": coverage,
            "responses": responses if responses is not None else [{"status": 200, "shape": shape()}]}


def catalog(endpoints=(), coverage="complete", scope="synthetic-scope"):
    return {"scope_id": scope, "endpoint_coverage": coverage, "endpoints": list(endpoints)}


def manifest(baseline=None, candidate=None):
    return {"schema_version": 1, "source": "synthetic",
            "baseline": baseline if baseline is not None else catalog([endpoint()]),
            "candidate": candidate if candidate is not None else catalog([endpoint()])}


def evaluate(raw):
    return a.evaluate_bytes(json.dumps(raw, separators=(",", ":")).encode())


def comparison(before, after):
    return a.shape_comparison(a.parse_shape(before, a.ParseBudget()),
                              a.parse_shape(after, a.ParseBudget()))


def run(data, *args):
    return subprocess.run([sys.executable, "-I", "-B", "-S",
                           str(ROOT / "api_compatibility.py"), *args],
                          input=data, capture_output=True, timeout=5, check=False)


class CompatibilityTests(unittest.TestCase):
    def test_empty_complete_objects_valid(self):
        r = evaluate(manifest())
        self.assertEqual(r["evaluation"], a.SUBSET)
        self.assertEqual(r["gate"], "indeterminate")
        self.assertEqual(r["verification"], "offline_unverified_input")
        self.assertFalse(r["actual_endpoint_called"])

    def test_request_direction_requiredness(self):
        self.assertEqual(comparison(shape([field()]), shape([field(required=True)]))["outcome"], a.DIFFERENCE)
        self.assertEqual(comparison(shape([field(required=True)]), shape([field()]))["outcome"], a.SUBSET)

    def test_request_optional_add_remove(self):
        self.assertEqual(comparison(shape(), shape([field()]))["outcome"], a.SUBSET)
        self.assertEqual(comparison(shape([field()]), shape())["outcome"], a.DIFFERENCE)
        self.assertEqual(comparison(shape(), shape([field(required=True)]))["outcome"], a.DIFFERENCE)

    def test_response_direction_optional_add_remove(self):
        old = endpoint(responses=[{"status": 200, "shape": shape()}])
        new = endpoint(responses=[{"status": 200, "shape": shape([field()])}])
        self.assertEqual(evaluate(manifest(catalog([old]), catalog([new])))["evaluation"], a.DIFFERENCE)
        self.assertEqual(evaluate(manifest(catalog([new]), catalog([old])))["evaluation"], a.SUBSET)

    def test_response_required_removal(self):
        old = endpoint(responses=[{"status": 200, "shape": shape([field(required=True)])}])
        new = endpoint(responses=[{"status": 200, "shape": shape()}])
        self.assertEqual(evaluate(manifest(catalog([old]), catalog([new])))["evaluation"], a.DIFFERENCE)

    def test_response_status_direction(self):
        old = endpoint(responses=[{"status": 200, "shape": shape()}, {"status": 404, "shape": shape()}])
        new = endpoint(responses=[{"status": 200, "shape": shape()}])
        self.assertEqual(evaluate(manifest(catalog([old]), catalog([new])))["evaluation"], a.SUBSET)
        result = evaluate(manifest(catalog([new]), catalog([old])))
        self.assertEqual(result["evaluation"], a.DIFFERENCE)
        self.assertEqual(result["endpoints"][0]["response"]["statuses"][1]["reason_codes"],
                         ["candidate_status_not_accepted"])

    def test_response_per_status_shape(self):
        old = endpoint(responses=[{"status": 200, "shape": shape()}, {"status": 400, "shape": shape([field()])}])
        new = endpoint(responses=[{"status": 200, "shape": shape([field()])}, {"status": 400, "shape": shape()}])
        r = evaluate(manifest(catalog([old]), catalog([new])))
        self.assertEqual([x["outcome"] for x in r["endpoints"][0]["response"]["statuses"]],
                         [a.DIFFERENCE, a.SUBSET])

    def test_boolean_all_finite_equivalence(self):
        self.assertEqual(comparison(shape([field(values=domain())]), shape([field(values=domain(values=[False, True]))]))["outcome"], a.SUBSET)
        self.assertEqual(comparison(shape([field(values=domain())]), shape([field(values=domain(values=[True]))]))["outcome"], a.DIFFERENCE)

    def test_integer_and_string_finite_domains(self):
        for kind, values in (("integer", [1, 2]), ("string", ["one", "two"])):
            old = shape([field(values=domain(kind, values))])
            all_values = shape([field(values=domain(kind))])
            self.assertEqual(comparison(old, all_values)["outcome"], a.SUBSET)
            self.assertEqual(comparison(all_values, old)["outcome"], a.DIFFERENCE)
            narrow = shape([field(values=domain(kind, values[:1]))])
            self.assertEqual(comparison(old, narrow)["outcome"], a.DIFFERENCE)
            self.assertEqual(comparison(narrow, old)["outcome"], a.SUBSET)

    def test_type_and_null_distinct(self):
        scalar = shape([field(values=domain("integer", [1]))])
        b = shape([field(values=domain(values=[True]))])
        self.assertEqual(comparison(scalar, b)["outcome"], a.DIFFERENCE)
        nullable = shape([field(values=domain(nullable=True))])
        self.assertEqual(comparison(nullable, b)["outcome"], a.DIFFERENCE)
        self.assertIn("target_denies_source_null", comparison(nullable, b)["fields"][0]["reason_codes"])
        self.assertEqual(comparison(b, nullable)["outcome"], a.SUBSET)

    def test_unknown_domain_does_not_hide_required_difference(self):
        before = field()
        before["domain"] = None
        r = comparison(shape([before]), shape([field(required=True)]))
        self.assertEqual(r["outcome"], a.DIFFERENCE)
        self.assertIn("value_domain_unknown", r["fields"][0]["reason_codes"])
        self.assertEqual(comparison(shape([before]), shape([field()]))["outcome"], a.UNKNOWN)

    def test_unknown_requirement_conservative(self):
        self.assertEqual(comparison(shape([field(required=None)]), shape([field(required=True)]))["outcome"], a.UNKNOWN)
        self.assertEqual(comparison(shape(), shape([field(required=None)]))["outcome"], a.UNKNOWN)

    def test_null_shape_not_empty(self):
        self.assertEqual(comparison(None, shape())["outcome"], a.UNKNOWN)
        self.assertEqual(comparison(None, None)["outcome"], a.UNKNOWN)
        raw = manifest()
        raw["candidate"]["endpoints"][0]["responses"][0]["shape"] = None
        self.assertEqual(evaluate(raw)["evaluation"], a.UNKNOWN)

    def test_partial_listing_retains_known_difference(self):
        self.assertEqual(comparison(shape([field()], "partial"), shape())["outcome"], a.DIFFERENCE)
        self.assertEqual(comparison(shape([field()]), shape([], "partial"))["outcome"], a.UNKNOWN)
        self.assertEqual(comparison(shape([], "partial"), shape([field(required=True)]))["outcome"], a.UNKNOWN)
        self.assertEqual(comparison(shape([], "unknown"), shape())["outcome"], a.UNKNOWN)

    def test_partial_status_known_sibling_difference(self):
        baseline = catalog([endpoint()])
        candidate = catalog([endpoint(responses=[{"status": 201, "shape": None}], coverage="partial")])
        self.assertEqual(evaluate(manifest(baseline, candidate))["evaluation"], a.DIFFERENCE)
        baseline = catalog([endpoint(responses=[], coverage="partial")])
        self.assertEqual(evaluate(manifest(baseline, candidate))["evaluation"], a.UNKNOWN)

    def test_endpoint_add_remove_and_partial(self):
        old = catalog([endpoint()])
        new = catalog([endpoint("new")])
        r = evaluate(manifest(old, new))
        self.assertEqual(r["evaluation"], a.DIFFERENCE)
        self.assertEqual(r["endpoint_counts"][a.ADDED], 1)
        self.assertEqual(r["endpoint_counts"][a.DIFFERENCE], 1)
        r = evaluate(manifest(old, catalog([endpoint(), endpoint("new")])))
        self.assertEqual(r["evaluation"], a.SUBSET)
        r = evaluate(manifest(catalog([], "partial"), new))
        self.assertEqual(r["endpoint_counts"][a.ADDED], 0)
        self.assertEqual(r["evaluation"], a.UNKNOWN)
        self.assertEqual(evaluate(manifest(old, catalog([], "partial")))["evaluation"], a.UNKNOWN)

    def test_partial_outer_inventory_never_positive(self):
        self.assertEqual(evaluate(manifest(catalog([endpoint()], "partial"),
                                           catalog([endpoint()])))["evaluation"], a.UNKNOWN)
        self.assertEqual(evaluate(manifest(catalog(), catalog()))["evaluation"], a.UNKNOWN)

    def test_scope_correlation_block(self):
        for scope, reason in ((None, "scope_identity_unknown"), ("different", "scope_identity_mismatch")):
            r = evaluate(manifest(catalog([endpoint()]), catalog([], scope=scope)))
            self.assertEqual(r["reason_code"], reason)
            self.assertEqual(r["evaluation"], a.UNKNOWN)
            self.assertEqual(r["endpoints"], [])

    def test_invalid_shape_and_false_types(self):
        for bad in (True, [], {}, "unknown"):
            raw = manifest()
            raw["candidate"]["endpoints"][0]["request"] = bad
            self.assertEqual(evaluate(raw)["input_status"], "invalid")
        for value in (True, 200.0, "200", 99, 600):
            raw = manifest()
            raw["candidate"]["endpoints"][0]["responses"][0]["status"] = value
            self.assertEqual(evaluate(raw)["input_status"], "invalid")

    def test_invalid_source_and_version(self):
        for source in ("real", None, True):
            raw = manifest()
            raw["source"] = source
            self.assertEqual(evaluate(raw)["input_status"], "invalid")
        for version in (True, "1", 2, None):
            raw = manifest()
            raw["schema_version"] = version
            self.assertEqual(evaluate(raw)["input_status"], "invalid")

    def test_invalid_literal_types_and_cardinality(self):
        for kind, values in (("integer", [False]), ("boolean", [1]), ("string", ["\ud800"]), ("integer", []),
                             ("integer", [1, 1]), ("boolean", [True, True]), ("string", ["../x"]),
                             ("integer", [a.MAX_EXACT_INTEGER + 1]), ("integer", list(range(65)))):
            raw = manifest(catalog([endpoint(request=shape([field(values=domain(kind, values))]))]))
            self.assertEqual(evaluate(raw)["input_status"], "invalid", (kind, len(values)))

    def test_duplicate_ids_and_keys(self):
        raw = manifest(catalog([endpoint(), endpoint()]))
        self.assertEqual(evaluate(raw)["reason_code"], "duplicate_endpoint_id")
        raw = manifest(catalog([endpoint(request=shape([field(), field()]))]))
        self.assertEqual(evaluate(raw)["reason_code"], "duplicate_field_id")
        raw = manifest(catalog([endpoint(responses=[{"status": 200, "shape": shape()}] * 2)]))
        self.assertEqual(evaluate(raw)["reason_code"], "duplicate_response_status")
        self.assertEqual(a.evaluate_bytes(b'{"schema_version":1,"schema_v\\u0065rsion":1}')["reason_code"],
                         "duplicate_json_member")

    def test_inconsistent_coverage(self):
        for raw in (manifest(catalog([endpoint()], "unknown")),
                    manifest(catalog([endpoint(responses=[], coverage="complete")])),
                    manifest(catalog([endpoint(coverage="unknown")])),
                    manifest(catalog([endpoint(request=shape([field()], "unknown"))]))):
            self.assertEqual(evaluate(raw)["input_status"], "invalid")

    def test_private_marker_redaction_and_fixed_ordinals(self):
        f = field(MARKER, values=domain("string", [MARKER]))
        old = catalog([endpoint(MARKER, request=shape([f]))], scope=MARKER)
        new = catalog([endpoint(MARKER)], scope=MARKER)
        data = json.dumps(manifest(old, new)).encode()
        result = run(data)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        self.assertNotIn(MARKER.encode(), result.stdout)
        self.assertEqual(json.loads(result.stdout)["endpoints"][0]["endpoint_ordinal"], 1)
        raw = manifest()
        raw[MARKER] = MARKER
        result = run(json.dumps(raw).encode())
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(MARKER.encode(), result.stdout + result.stderr)
        result = run(b"", MARKER)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(MARKER.encode(), result.stdout + result.stderr)

    def test_strict_size_depth_numbers_encoding(self):
        valid = json.dumps(manifest()).encode()
        result = run(valid + b" " * (a.MAX_BYTES - len(valid)))
        self.assertEqual(result.returncode, 0)
        result = run(valid + b" " * (a.MAX_BYTES - len(valid) + 1))
        self.assertEqual(json.loads(result.stdout)["reason_code"], "input_byte_limit")
        for data in (b"[" * 30 + b"0" + b"]" * 30, b'{"x":NaN}', b'{"x":1.1}',
                     b'{"x":1e4}', b'{"x":' + b"9" * 60 + b"}", b'{"x":"\xff"}'):
            self.assertEqual(a.evaluate_bytes(data)["input_status"], "invalid")

    def test_budget_bounded(self):
        many = [field(f"f{i}") for i in range(a.MAX_FIELDS)]
        endpoints = [endpoint(f"e{i}", request=shape(many)) for i in range(32)]
        r = evaluate(manifest(catalog(endpoints), catalog([])))
        self.assertEqual(r["input_status"], "invalid")
        self.assertEqual(r["reason_code"], "catalog_item_limit")

    def test_status_privacy_and_order(self):
        baseline = catalog([endpoint("B", responses=[{"status": 227, "shape": shape()}]),
                            endpoint("A")])
        candidate = catalog([endpoint("A"), endpoint("B", responses=[{"status": 533, "shape": shape()}])])
        r = evaluate(manifest(baseline, candidate))
        self.assertEqual([row["outcome"] for row in r["endpoints"]], [a.DIFFERENCE, a.SUBSET])
        self.assertNotIn("227", json.dumps(r))
        self.assertNotIn("533", json.dumps(r))

    def test_boolean_two_field_exhaustive_set_oracle(self):
        # Independent literal-object enumeration, no comparison helper used by
        # the oracle. All absent/optional/required, enum and null combinations.
        possibilities = [None] + [
            FieldSpec(required, allowed, nullable)
            for required, allowed, nullable in product((False, True), ((False,), (True,), (False, True)), (False, True))
        ]

        def model(specs):
            fields = []
            values = []
            for i, spec in enumerate(specs):
                if spec is None:
                    values.append([MISSING])
                    continue
                fields.append(field(f"f{i}", spec.required, domain(values=list(spec.allowed),
                                                                  nullable=spec.nullable)))
                options = list(spec.allowed)
                if spec.nullable:
                    options.append(None)
                if not spec.required:
                    options.append(MISSING)
                values.append(options)
            accepted = {tuple((v is not MISSING, v if v is not MISSING else None) for v in pair)
                        for pair in product(*values)}
            return a.parse_shape(shape(fields), a.ParseBudget()), accepted

        models = [model(specs) for specs in product(possibilities, repeat=2)]
        for source, source_objects in models:
            for target, target_objects in models:
                expected = a.SUBSET if source_objects.issubset(target_objects) else a.DIFFERENCE
                self.assertEqual(a.shape_comparison(source, target)["outcome"], expected)

    def test_bundled_examples(self):
        cases = {"compatible.json": a.SUBSET, "difference.json": a.DIFFERENCE, "incomplete.json": a.UNKNOWN}
        for name, expected in cases.items():
            result = run((ROOT / "fixtures" / name).read_bytes())
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)["evaluation"], expected)
            self.assertEqual(json.loads(result.stdout)["gate"], "indeterminate")


class FieldSpec:
    def __init__(self, required, allowed, nullable):
        self.required = required
        self.allowed = allowed
        self.nullable = nullable


if __name__ == "__main__":
    unittest.main()
