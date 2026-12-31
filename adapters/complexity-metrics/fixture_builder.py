"""Emit the wholly fictional #28 declaration to stdout; no source discovery."""
import json


def graph(nodes, transitions, *, entry="entry", exit_node="exit"):
    return {"entry": entry, "exit": exit_node, "nodes": list(nodes),
            "edges": [{"id": f"edge-{i}", "from": start, "to": end}
                      for i, (start, end) in enumerate(transitions, 1)]}


def chain():
    return graph(("entry", "body", "exit"), (("entry", "body"), ("body", "exit")))


def manifest(expected, observations, threshold=2):
    return {"schema_version": 1, "source_kind": "synthetic",
            "expected_functions": [{"id": identity, "required": required}
                                   for identity, required in expected],
            "policy": {"max_cyclomatic": threshold},
            "observations": observations}


def observed(identity, value=None, capture="provided"):
    return {"function_id": identity, "capture": capture, "graph": value}


def build():
    expected = (
        ("fiction-chain", True), ("fiction-diamond", True), ("fiction-parallel", True),
        ("fiction-loop", True), ("fiction-three-way", False), ("fiction-trap", True),
        ("fiction-entry-loop", False), ("fiction-blocked", True),
        ("fiction-not-run", False), ("fiction-missing", True),
    )
    observations = [
        observed("fiction-chain", chain()),
        observed("fiction-diamond", graph(("entry", "condition", "a", "b", "exit"),
                 (("entry", "condition"), ("condition", "a"), ("condition", "b"),
                  ("a", "exit"), ("b", "exit")))),
        observed("fiction-parallel", graph(("entry", "condition", "exit"),
                 (("entry", "condition"), ("condition", "exit"), ("condition", "exit")))),
        observed("fiction-loop", graph(("entry", "loop", "exit"),
                 (("entry", "loop"), ("loop", "loop"), ("loop", "exit")))),
        observed("fiction-three-way", graph(("entry", "branch", "a", "b", "c", "exit"),
                 (("entry", "branch"), ("branch", "a"), ("branch", "b"), ("branch", "c"),
                  ("a", "exit"), ("b", "exit"), ("c", "exit")))),
        observed("fiction-trap", graph(("entry", "fork", "trap", "exit"),
                 (("entry", "fork"), ("fork", "trap"), ("fork", "exit"), ("trap", "trap")))),
        observed("fiction-entry-loop", graph(("entry", "exit"),
                 (("entry", "entry"), ("entry", "exit")))),
        observed("fiction-blocked", capture="blocked"),
        observed("fiction-not-run", capture="not_run"),
    ]
    return manifest(expected, observations)


if __name__ == "__main__":
    print(json.dumps(build(), sort_keys=True, indent=2))
