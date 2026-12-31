def solve(payload):
    total = payload["total"]
    weights = payload["weights"]
    return [total * w // sum(weights) for w in weights]
