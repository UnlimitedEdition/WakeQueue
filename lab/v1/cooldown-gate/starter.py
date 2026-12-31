def solve(p):
    if p["complete"]:
        return {"state": "closed"}
    if p["failures"] >= p["max_attempts"]:
        return {"state": "stop", "reason": "budget"}
    if p["now"] >= p["deadline"]:
        return {"state": "stop", "reason": "deadline"}
    return {"state": "ready"}
