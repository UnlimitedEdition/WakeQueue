def solve(payload):
    for choice in payload["requested"]:
        if choice in payload["supported"]:
            return choice
    return payload["supported"][0]
