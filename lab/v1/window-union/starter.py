def solve(payload):
    lo, hi = payload["bounds"]
    return sum(max(0, min(hi, b) - max(lo, a)) for a, b in payload["windows"])
