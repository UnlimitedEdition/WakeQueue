def solve(payload):
    cells = []
    i = 0
    end = len(payload)

    while True:
        if i < end and payload[i] == '"':
            i += 1
            chars = []
            while i < end:
                char = payload[i]
                i += 1
                if char != '"':
                    chars.append(char)
                elif i < end and payload[i] == '"':
                    chars.append('"')
                    i += 1
                else:
                    break
            else:
                return {"error": "invalid_row"}

            if i < end and payload[i] != ",":
                return {"error": "invalid_row"}
            cells.append("".join(chars))
        else:
            start = i
            while i < end and payload[i] != ",":
                if payload[i] == '"':
                    return {"error": "invalid_row"}
                i += 1
            cells.append(payload[start:i])

        if i == end:
            return {"cells": cells}
        i += 1
