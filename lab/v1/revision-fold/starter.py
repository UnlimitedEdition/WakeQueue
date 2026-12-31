def solve(payload):
    if not payload:
        return {"version": 0, "value": None, "missing": None}
    latest = max(payload, key=lambda item: item["rev"])
    return {"version": latest["rev"], "value": latest["value"], "missing": None}
