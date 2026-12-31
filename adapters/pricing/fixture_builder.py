"""Produce manually calculated synthetic expected results; never call the evaluator."""
from copy import deepcopy
import json

NOW = "2030-01-01T00:00:00Z"
START = "2029-01-01T00:00:00Z"
END = "2031-01-01T00:00:00Z"
POLICY = {"currency": "EUR", "minor_unit_exponent": 2, "tax_mode": "exclusive", "tax_basis_points": 0,
          "rounding": "half_up", "discount_order": "declared_order", "discount_scope": "line_price_basis",
          "coupon_combination": "stack", "validity_window": "start_inclusive_end_exclusive",
          "inactive_coupon_policy": "ignore", "duplicate_coupon_policy": "reject", "amount_over_balance": "cap"}


def coupon(id, kind, value, start=START, expires=END):
    return {"id": id, "kind": kind, "value": value, "currency": "EUR" if kind == "amount" else None,
            "valid_from": start, "expires_at": expires}


def priced(subtotal, discount, net, tax, total, applied=0, ignored=0):
    return {"status": "priced", "subtotal_minor": subtotal, "discount_minor": discount,
            "net_minor": net, "tax_minor": tax, "total_minor": total,
            "applied_coupons": applied, "ignored_coupons": ignored}


def reject(reason):
    return {"status": "rejected", "reason": reason}


def case(id, price, quantity, expected, coupons=(), **changes):
    return {"case_id": id, "policy": {**POLICY, **changes}, "now": NOW, "unit_minor": price,
            "quantity": quantity, "currency": "EUR", "coupons": deepcopy(list(coupons)), "expected": expected}


def manifest():
    pct = coupon("pct", "percentage", 2000)
    fixed = coupon("fixed", "amount", 100)
    expiring = coupon("expires-now", "amount", 100, expires=NOW)
    future = coupon("starts-later", "percentage", 1000, start="2030-02-01T00:00:00Z")
    starting = coupon("starts-now", "amount", 50, start=NOW)
    over = coupon("large", "amount", 500)
    return {"schema_version": 1, "cases": [
        # 3 * 1000 = 3000. 20% = 600, then 100 off; tax 20% of 2300 = 460.
        case("stack-percent-then-fixed", 1000, 3, priced(3000,700,2300,460,2760,2), [pct,fixed], tax_basis_points=2000),
        # 100 off first; 20% of 2900 = 580; tax 20% of 2320 = 464.
        case("stack-fixed-then-percent", 1000, 3, priced(3000,680,2320,464,2784,2), [fixed,pct], tax_basis_points=2000),
        # 10% of five is exactly half a minor unit.
        case("exclusive-tax-half-up",5,1,priced(5,0,5,1,6),tax_basis_points=1000),
        case("exclusive-tax-half-even-zero",5,1,priced(5,0,5,0,5),tax_basis_points=1000,rounding="half_even"),
        # 10% of 15 is 1.5; half-even picks 2.
        case("exclusive-tax-half-even-two",15,1,priced(15,0,15,2,17),tax_basis_points=1000,rounding="half_even"),
        # Inclusive 100% tax on gross 5 has tax portion 2.5 (fictional policy).
        case("inclusive-tax-half-up",5,1,priced(5,0,2,3,5),tax_basis_points=10000,tax_mode="inclusive"),
        case("inclusive-tax-half-even",5,1,priced(5,0,3,2,5),tax_basis_points=10000,tax_mode="inclusive",rounding="half_even"),
        case("percentage-tie-up",5,1,priced(5,1,4,0,4,1),[coupon("half","percentage",1000)]),
        case("percentage-tie-even",5,1,priced(5,0,5,0,5,1),[coupon("half","percentage",1000)],rounding="half_even"),
        case("zero-quantity",500,0,priced(0,0,0,0,0,1),[over],tax_basis_points=2000),
        case("zero-price",0,5,priced(0,0,0,0,0),tax_basis_points=2000),
        case("zero-percent",500,1,priced(500,0,500,0,500,1),[coupon("zero","percentage",0)]),
        case("complete-discount",1000,2,priced(2000,2000,0,0,0,1),[coupon("all","percentage",10000)],tax_basis_points=2000),
        case("expiry-start-boundaries",500,1,priced(500,50,450,0,450,1,2),[expiring,future,starting]),
        case("expired-rejected",500,1,reject("inactive_coupon"),[expiring],inactive_coupon_policy="reject"),
        case("expired-before-now",500,1,priced(500,0,500,0,500,0,1),
             [coupon("expired","amount",1,expires="2029-12-31T23:59:59Z")]),
        case("one-second-before-expiry",500,1,priced(500,1,499,0,499,1),
             [coupon("still-valid","amount",1,expires="2030-01-01T00:00:01Z")]),
        case("duplicate-rejected",1000,1,reject("duplicate_coupon"),[pct,pct]),
        case("duplicate-before-inactive",1000,1,reject("duplicate_coupon"),[expiring,expiring],inactive_coupon_policy="reject"),
        case("noncombinable-active",1000,1,reject("multiple_active_coupons"),[pct,fixed],coupon_combination="single_active"),
        case("single-active-with-inactive",500,1,priced(500,50,450,0,450,1,1),[expiring,starting],coupon_combination="single_active"),
        case("amount-capped",200,1,priced(200,200,0,0,0,1),[over]),
        case("amount-rejected",200,1,reject("amount_exceeds_balance"),[over],amount_over_balance="reject"),
        # Gross 120 after fixed discount; inclusive 20% tax = 120*20/120 = 20.
        case("inclusive-discount",130,1,priced(130,10,100,20,120,1),[coupon("off","amount",10)],tax_basis_points=2000,tax_mode="inclusive"),
        case("maximum-supported-amount",10**12,1,priced(10**12,0,10**12,0,10**12)),
    ]}


if __name__ == "__main__":
    print(json.dumps(manifest(), indent=2, sort_keys=True))
