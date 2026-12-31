def solve(payload):
    bins = {}
    for item in payload:
        key = item["bin"]
        bins[key] = bins.get(key, 0) + item["delta"]
    return {"balances": bins}
