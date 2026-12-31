#!/usr/bin/env python3
"""Emit an invented relative-time observation window; never observe a database."""
from __future__ import annotations

import json


def correlation():
    return {"scope_id": "synthetic_scope", "window_id": "synthetic_window"}


def episode(name, start=None, end=None, *, start_state="observed", end_state="completed"):
    return {
        "id": name, "correlation": correlation(), "start_state": start_state,
        "start_ms": start, "end_state": end_state, "end_ms": end,
    }


def sample(time, ids=(), coverage="complete"):
    return {"sample_ms": time, "coverage": coverage, "transaction_ids": list(ids)}


def wait(name, tx_id, start=None, end=None, *, blocker_sample=None,
         start_state="observed", end_state="completed"):
    return {
        **episode(name, start, end, start_state=start_state, end_state=end_state),
        "waiter_tx_id": tx_id, "blocker_sample": blocker_sample,
    }


def declaration(transactions, waits, *, tx_coverage="complete", wait_coverage="complete"):
    return {
        "schema_version": 1, "source": "synthetic",
        "window": {**correlation(), "duration_ms": 1000,
                   "transaction_coverage": tx_coverage, "wait_coverage": wait_coverage},
        "policy": {"transaction_threshold_ms": 300, "wait_threshold_ms": 100},
        "transactions": transactions, "waits": waits,
    }


def build():
    transactions = [
        episode("a", 0, 1000), episode("b", 200, 250),
        episode("c", end=50, start_state="before_window"),
        episode("d", 900, end_state="open_at_window_end"),
        episode("e", 500, end_state="unknown"),
        episode("f", start_state="before_window", end_state="open_at_window_end"),
        episode("g", end=300, start_state="unknown"),
    ]
    waits = [
        wait("a", "a", 100, 199, blocker_sample=sample(150, ("f",))),
        wait("b", "a", 300, 400, blocker_sample=sample(350, ("f",))),
        wait("c", "a", 500, 650, blocker_sample=sample(550, ("e",))),
        wait("d", "d", 900, end_state="open_at_window_end", blocker_sample=sample(999, ("f",))),
        wait("e", "c", end=40, start_state="before_window"),
        wait("f", "f", start_state="before_window", end_state="open_at_window_end",
             blocker_sample=sample(500, ("a", "missing_blocker"), coverage="partial")),
        wait("g", "missing_waiter", 800, 900),
        wait("h", "a", end=600, start_state="unknown", blocker_sample=sample(550, ("f",))),
    ]
    return declaration(transactions, waits, tx_coverage="partial")


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, sort_keys=True))
