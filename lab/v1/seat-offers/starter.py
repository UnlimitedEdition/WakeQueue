def solve(payload):
    n = max(0, payload["capacity"] - len(payload["sold"]) - len(payload["held"]))
    return [x["id"] for x in payload["waiting"]][:n]
