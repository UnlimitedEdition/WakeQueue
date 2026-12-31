#!/usr/bin/env python3
"""Evaluate bounded declared transaction and lock-wait chronology offline."""
from __future__ import annotations

import json
import re
import sys
from typing import Any


MAX_INPUT = 2 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
MAX_VALUES = 100_000
MAX_DEPTH = 24
MAX_MS = 31 * 24 * 60 * 60 * 1000
MAX_TRANSACTIONS = 512
MAX_WAITS = 1024
MAX_BLOCKERS = 64
MAX_BLOCKER_REFS = 8_000
ID = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
COVERAGE = {"complete", "partial", "unknown"}
START_STATES = {"observed", "before_window", "unknown"}
END_STATES = {"completed", "open_at_window_end", "unknown"}
DURATION_KINDS = ("exact", "lower_bound", "unknown")
THRESHOLD_STATES = ("reached", "not_reached", "unknown")
ROOT_FIELDS = {"schema_version", "source", "window", "policy", "transactions", "waits"}
WINDOW_FIELDS = {"scope_id", "window_id", "duration_ms", "transaction_coverage", "wait_coverage"}
CORRELATION_FIELDS = {"scope_id", "window_id"}
EPISODE_FIELDS = {"id", "correlation", "start_state", "start_ms", "end_state", "end_ms"}
WAIT_FIELDS = EPISODE_FIELDS | {"waiter_tx_id", "blocker_sample"}
SAMPLE_FIELDS = {"sample_ms", "coverage", "transaction_ids"}


class InputIssue(ValueError):
    """Invalid declaration, not a verified database failure."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise InputIssue(code)


def exact(value: Any, fields: set[str], code: str) -> dict[str, Any]:
    require(type(value) is dict and set(value) == fields, code)
    return value


def choose(value: Any, choices: set[str], code: str) -> str:
    require(type(value) is str and value in choices, code)
    return value


def identity(value: Any) -> str:
    require(type(value) is str and ID.fullmatch(value) is not None, "invalid_opaque_identifier")
    return value


def array(value: Any, limit: int, code: str) -> list[Any]:
    require(type(value) is list and len(value) <= limit, code)
    return value


def integer(value: Any, minimum: int, maximum: int, code: str) -> int:
    require(type(value) is int and minimum <= value <= maximum, code)
    return value


def optional_ms(value: Any, window_ms: int) -> int | None:
    return None if value is None else integer(value, 0, window_ms, "time_outside_window")


def decode(data: bytes) -> Any:
    require(len(data) <= MAX_INPUT, "input_byte_limit")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            require(key not in result, "duplicate_json_key")
            result[key] = value
        return result

    def parse_integer(raw: str) -> int:
        require(len(raw.lstrip("-")) <= 10, "integer_token_limit")
        return int(raw)

    def noninteger(_raw: str) -> None:
        raise InputIssue("unsupported_numeric_literal")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                          parse_int=parse_integer, parse_float=noninteger, parse_constant=noninteger)
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, InputIssue):
            raise
        raise InputIssue("invalid_json") from None
    stack = [(root, 1)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        require(depth <= MAX_DEPTH and count <= MAX_VALUES, "input_structure_limit")
        if type(value) is dict:
            stack.extend((x, depth + 1) for x in value.values())
        elif type(value) is list:
            stack.extend((x, depth + 1) for x in value)
    return root


def verify_correlation(value: Any, window: dict[str, Any]) -> None:
    correlation = exact(value, CORRELATION_FIELDS, "invalid_correlation_shape")
    require(identity(correlation["scope_id"]) == window["scope_id"], "scope_identity_mismatch")
    require(identity(correlation["window_id"]) == window["window_id"], "window_identity_mismatch")


def parse_episode(value: dict[str, Any], window: dict[str, Any]) -> dict[str, Any]:
    verify_correlation(value["correlation"], window)
    start_state = choose(value["start_state"], START_STATES, "invalid_start_state")
    end_state = choose(value["end_state"], END_STATES, "invalid_end_state")
    start = optional_ms(value["start_ms"], window["duration_ms"])
    end = optional_ms(value["end_ms"], window["duration_ms"])
    require((start_state == "observed") == (start is not None), "inconsistent_start_time")
    require(end_state == "completed" or end is None, "inconsistent_end_time")
    require(start is None or end is None or start <= end, "episode_time_reversed")
    return {"start_state": start_state, "start": start, "end_state": end_state, "end": end}


def start_bound(episode: dict[str, Any]) -> int | None:
    return 0 if episode["start_state"] == "before_window" else episode["start"]


def end_bound(episode: dict[str, Any], window_ms: int) -> int | None:
    return window_ms if episode["end_state"] == "open_at_window_end" else episode["end"]


def point_within(episode: dict[str, Any], point: int, window_ms: int, conflict_code: str) -> bool:
    start, end = start_bound(episode), end_bound(episode, window_ms)
    require(start is None or point >= start, conflict_code)
    require(end is None or point <= end, conflict_code)
    return start is not None and end is not None


def compare_waiter(wait: dict[str, Any], tx: dict[str, Any], window_ms: int) -> str:
    # Two carry-in starts have unknown ordering even when both were open at zero.
    if wait["start_state"] == "before_window":
        require(tx["start_state"] != "observed", "wait_before_waiter_start")
    known_start = start_bound(wait)
    known_end = end_bound(wait, window_ms)
    for point in (known_start, known_end):
        if point is not None:
            point_within(tx, point, window_ms, "wait_outside_waiter_bounds")
    start_order_known = (
        wait["start_state"] == "observed" and tx["start_state"] in ("observed", "before_window")
    )
    end_order_known = known_end is not None and end_bound(tx, window_ms) is not None
    # At the same clock tick a completed transaction and open wait cannot
    # establish which endpoint happened first. Avoid a stronger verdict.
    if wait["end_state"] == "open_at_window_end" and tx["end_state"] == "completed":
        end_order_known = False
    return "within_declared_bounds" if start_order_known and end_order_known else "unknown"


def transaction_lookup(tx_id: str, transactions: dict[str, Any], coverage: str) -> dict[str, Any] | None:
    tx = transactions.get(tx_id)
    require(tx is not None or coverage != "complete", "transaction_reference_absent_complete_inventory")
    return tx


def parse_window(value: Any) -> dict[str, Any]:
    item = exact(value, WINDOW_FIELDS, "invalid_window_shape")
    return {
        "scope_id": identity(item["scope_id"]), "window_id": identity(item["window_id"]),
        "duration_ms": integer(item["duration_ms"], 1, MAX_MS, "invalid_window_duration"),
        "transaction_coverage": choose(item["transaction_coverage"], COVERAGE, "invalid_transaction_coverage"),
        "wait_coverage": choose(item["wait_coverage"], COVERAGE, "invalid_wait_coverage"),
    }


def parse_transactions(raw: Any, window: dict[str, Any]) -> dict[str, Any]:
    rows = array(raw, MAX_TRANSACTIONS, "transaction_count_limit")
    require(window["transaction_coverage"] != "unknown" or not rows, "unknown_transaction_inventory_has_items")
    transactions = {}
    for value in rows:
        item = exact(value, EPISODE_FIELDS, "invalid_transaction_shape")
        tx_id = identity(item["id"])
        require(tx_id not in transactions, "duplicate_transaction_id")
        transactions[tx_id] = parse_episode(item, window)
    return transactions


def parse_blocker_sample(value: Any, window: dict[str, Any], wait: dict[str, Any],
                         waiter_id: str, transactions: dict[str, Any]) -> dict[str, Any] | None:
    if value is None:
        return None
    item = exact(value, SAMPLE_FIELDS, "invalid_blocker_sample_shape")
    sample = integer(item["sample_ms"], 0, window["duration_ms"], "time_outside_window")
    coverage = choose(item["coverage"], COVERAGE, "invalid_blocker_sample_coverage")
    raw_ids = array(item["transaction_ids"], MAX_BLOCKERS, "blocker_count_limit")
    ids = [identity(tx_id) for tx_id in raw_ids]
    require(len(set(ids)) == len(ids), "duplicate_blocker_reference")
    require(waiter_id not in ids, "self_blocker_reference")
    require(coverage != "unknown" or not ids, "unknown_blocker_sample_has_items")
    complete_bounds = point_within(wait, sample, window["duration_ms"], "sample_outside_wait_bounds")
    waiter = transactions.get(waiter_id)
    waiter_bounds = (point_within(waiter, sample, window["duration_ms"], "sample_outside_waiter_bounds")
                     if waiter is not None else False)
    listed = []
    unresolved = 0
    unknown_bounds = 0
    for blocker in ids:
        tx = transaction_lookup(blocker, transactions, window["transaction_coverage"])
        if tx is None:
            unresolved += 1
        else:
            listed.append(blocker)
            if not point_within(tx, sample, window["duration_ms"], "sample_outside_blocker_bounds"):
                unknown_bounds += 1
    return {
        "coverage": coverage, "listed": listed, "unresolved": unresolved,
        "unknown_bounds": unknown_bounds, "wait_bounds_known": complete_bounds,
        "waiter_bounds_known": waiter_bounds,
    }


def parse_waits(raw: Any, window: dict[str, Any], transactions: dict[str, Any]) -> dict[str, Any]:
    rows = array(raw, MAX_WAITS, "wait_count_limit")
    require(window["wait_coverage"] != "unknown" or not rows, "unknown_wait_inventory_has_items")
    waits = {}
    total_refs = 0
    for value in rows:
        item = exact(value, WAIT_FIELDS, "invalid_wait_shape")
        wait_id = identity(item["id"])
        require(wait_id not in waits, "duplicate_wait_id")
        wait = parse_episode(item, window)
        waiter_id = identity(item["waiter_tx_id"])
        waiter = transaction_lookup(waiter_id, transactions, window["transaction_coverage"])
        chronology = (compare_waiter(wait, waiter, window["duration_ms"])
                      if waiter is not None else "unknown")
        sample = parse_blocker_sample(item["blocker_sample"], window, wait, waiter_id, transactions)
        if sample is not None:
            total_refs += len(sample["listed"]) + sample["unresolved"]
            require(total_refs <= MAX_BLOCKER_REFS, "total_blocker_reference_limit")
        waits[wait_id] = {
            **wait, "waiter": waiter_id if waiter is not None else None,
            "waiter_chronology": chronology, "sample": sample,
        }
    return waits


def duration(episode: dict[str, Any], window_ms: int, threshold: int) -> dict[str, Any]:
    start, end = start_bound(episode), end_bound(episode, window_ms)
    if start is None or end is None:
        kind, elapsed = "unknown", None
    else:
        kind = (
            "exact" if episode["start_state"] == "observed" and episode["end_state"] == "completed"
            else "lower_bound"
        )
        elapsed = end - start
    if elapsed is not None and elapsed >= threshold:
        state = "reached"
    elif elapsed is not None and kind == "exact":
        state = "not_reached"
    else:
        state = "unknown"
    return {"kind": kind, "elapsed_ms": elapsed, "threshold_state": state}


def sample_report(sample: dict[str, Any] | None, refs: dict[str, str]) -> dict[str, Any]:
    if sample is None:
        return {
            "state": "missing", "listing_coverage": None, "declared_reference_count": None,
            "listed_transaction_refs": [], "unresolved_reference_count": None,
            "unknown_blocker_bounds_count": None,
            "sample_within_declared_wait_bounds": None, "sample_within_declared_waiter_bounds": None,
        }
    coverage = sample["coverage"]
    state = (
        "unknown" if coverage == "unknown" else
        "declared_complete" if coverage == "complete" and sample["unresolved"] == 0
        and sample["unknown_bounds"] == 0 and sample["wait_bounds_known"]
        and sample["waiter_bounds_known"] else "partial"
    )
    return {
        "state": state, "listing_coverage": coverage,
        "declared_reference_count": (
            None if coverage == "unknown" else len(sample["listed"]) + sample["unresolved"]
        ),
        "listed_transaction_refs": sorted(refs[idx] for idx in sample["listed"]),
        "unresolved_reference_count": None if coverage == "unknown" else sample["unresolved"],
        "unknown_blocker_bounds_count": None if coverage == "unknown" else sample["unknown_bounds"],
        "sample_within_declared_wait_bounds": True if sample["wait_bounds_known"] else None,
        "sample_within_declared_waiter_bounds": True if sample["waiter_bounds_known"] else None,
    }


def envelope(status: str, reason: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1, "format": "wakequeue.offline_lock_observation",
        "evidence": "offline_manifest_unverified", "status": status, "reason_code": reason,
        "database_connected": False, "sql_executed": False, "monitoring_executed": False,
        "deadlock_verified": False, "blocker_root_cause_verified": False,
        "whole_scope_verdict": "not_established",
    }


def inconclusive(reason: str) -> dict[str, Any]:
    return {**envelope("inconclusive", reason), "counts": None, "transactions": [], "waits": []}


def empty_counts() -> dict[str, Any]:
    return {
        "duration_kinds": dict.fromkeys(DURATION_KINDS, 0),
        "threshold_states": dict.fromkeys(THRESHOLD_STATES, 0),
    }


def record_counts(counts: dict[str, Any], observation: dict[str, Any]) -> None:
    counts["duration_kinds"][observation["kind"]] += 1
    counts["threshold_states"][observation["threshold_state"]] += 1


def evaluate(raw: Any) -> dict[str, Any]:
    try:
        manifest = exact(raw, ROOT_FIELDS, "invalid_manifest_shape")
        require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1,
                "unsupported_version")
        choose(manifest["source"], {"synthetic", "recorded_redacted"}, "unsupported_source")
        window = parse_window(manifest["window"])
        policy = exact(manifest["policy"], {"transaction_threshold_ms", "wait_threshold_ms"},
                       "invalid_policy_shape")
        tx_threshold = integer(policy["transaction_threshold_ms"], 1, MAX_MS, "invalid_transaction_threshold")
        wait_threshold = integer(policy["wait_threshold_ms"], 1, MAX_MS, "invalid_wait_threshold")
        transactions = parse_transactions(manifest["transactions"], window)
        waits = parse_waits(manifest["waits"], window, transactions)
    except InputIssue as exc:
        return inconclusive(str(exc))

    tx_refs = {tx_id: f"transaction_{i:04d}" for i, tx_id in enumerate(sorted(transactions), 1)}
    tx_rows = []
    wait_rows = []
    counts = {
        "transactions": empty_counts(), "waits": empty_counts(),
        "waiter_bounds": {"within_declared_bounds": 0, "unknown": 0},
        "blocker_samples": {"declared_complete": 0, "partial": 0, "unknown": 0, "missing": 0},
    }
    for tx_id, ref in tx_refs.items():
        tx = transactions[tx_id]
        observed = duration(tx, window["duration_ms"], tx_threshold)
        record_counts(counts["transactions"], observed)
        tx_rows.append({"transaction_ref": ref, "start_state": tx["start_state"],
                        "end_state": tx["end_state"], "duration": observed})
    for i, wait_id in enumerate(sorted(waits), 1):
        wait = waits[wait_id]
        observed = duration(wait, window["duration_ms"], wait_threshold)
        sample = sample_report(wait["sample"], tx_refs)
        record_counts(counts["waits"], observed)
        counts["waiter_bounds"][wait["waiter_chronology"]] += 1
        counts["blocker_samples"][sample["state"]] += 1
        wait_rows.append({
            "wait_ref": f"wait_{i:04d}", "start_state": wait["start_state"],
            "end_state": wait["end_state"], "duration": observed,
            "waiter_transaction_ref": tx_refs.get(wait["waiter"]),
            "waiter_bounds": wait["waiter_chronology"], "blocker_sample": sample,
        })
    incomplete = (
        window["transaction_coverage"] != "complete" or window["wait_coverage"] != "complete"
        or not (tx_rows or wait_rows)
        or any(counts[name]["duration_kinds"]["lower_bound"] or counts[name]["duration_kinds"]["unknown"]
               for name in ("transactions", "waits"))
        or counts["waiter_bounds"]["unknown"] > 0
        or any(counts["blocker_samples"][state] > 0 for state in ("partial", "unknown", "missing"))
    )
    return {
        **envelope("evaluated", "no_episodes_declared" if not (tx_rows or wait_rows) else None),
        "listing_coverage": {"transactions": window["transaction_coverage"], "waits": window["wait_coverage"]},
        "evaluation_coverage": "partial" if incomplete else "complete_declared_observations",
        "thresholds_ms": {"transaction": tx_threshold, "wait": wait_threshold},
        "counts": counts, "transactions": tx_rows, "waits": wait_rows,
    }


def run(data: bytes) -> tuple[dict[str, Any], int]:
    try:
        report = evaluate(decode(data))
    except InputIssue as exc:
        report = inconclusive(str(exc))
    return report, 0 if report["status"] == "evaluated" else 2


def main() -> int:
    if len(sys.argv) != 1:
        report, status = inconclusive("unexpected_argument"), 2
    else:
        try:
            data = sys.stdin.buffer.read(MAX_INPUT + 1)
        except OSError:
            report, status = inconclusive("input_read_failed"), 2
        else:
            report, status = run(data)
    encoded = json.dumps(report, ensure_ascii=True, sort_keys=True).encode("ascii") + b"\n"
    if len(encoded) > MAX_OUTPUT:
        encoded = json.dumps(inconclusive("output_byte_limit"), sort_keys=True).encode("ascii") + b"\n"
        status = 2
    try:
        sys.stdout.buffer.write(encoded)
    except OSError:
        return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
