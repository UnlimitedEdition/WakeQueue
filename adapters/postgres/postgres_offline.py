#!/usr/bin/env python3
"""Offline, advisory-only analysis of bounded redacted metadata projections."""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import stat
import statistics
import sys
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path, PureWindowsPath
from typing import Any

MAX_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_JSON_VALUES = 150_000
MAX_NUMBER = 10**12
MAX_INTEGER_DIGITS = 20
MAX_PLAN_NODES = 1024
TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,79}\Z")
METHODS = {"btree", "hash", "gist", "spgist", "gin", "brin", "other"}
NODE_TYPES = {
    "Seq Scan", "Index Scan", "Index Only Scan", "Bitmap Index Scan",
    "Bitmap Heap Scan", "Nested Loop", "Hash Join", "Merge Join", "Hash",
    "Sort", "Incremental Sort", "Aggregate", "Group", "Gather", "Gather Merge",
    "Limit", "Append", "Merge Append", "Materialize", "Memoize",
    "Subquery Scan", "CTE Scan", "Result", "Values Scan", "Other",
}


class InputError(ValueError):
    """A projection is invalid; never interpret malformed input as a pass."""


def fail(path: str, reason: str) -> None:
    # Paths contain fixed field names and positional indices, never input values.
    raise InputError(f"{path}: {reason}")


def obj(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        fail(path, "expected object with exactly the documented fields")
    return value


def seq(value: Any, path: str, limit: int) -> list[Any]:
    if not isinstance(value, list) or len(value) > limit:
        fail(path, f"expected array of at most {limit} elements")
    return value


def token(value: Any, path: str) -> str:
    if not isinstance(value, str) or TOKEN.fullmatch(value) is None:
        fail(path, "expected opaque identifier (1–80 ASCII characters)")
    return value


def optional_token(value: Any, path: str) -> str | None:
    return None if value is None else token(value, path)


def choice(value: Any, path: str, options: set[str]) -> str:
    if not isinstance(value, str) or value not in options:
        fail(path, "unrecognized enum value")
    return value


def boolean(value: Any, path: str) -> bool:
    if type(value) is not bool:
        fail(path, "expected boolean")
    return value


def integer(value: Any, path: str, minimum: int = 0, maximum: int = MAX_NUMBER) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        fail(path, f"expected integer between {minimum} and {maximum}")
    return value


def checked_decimal(value: Decimal, path: str) -> Decimal:
    # Bound both precision and exponent before converting to an exact rational.
    if not value.is_finite():
        fail(path, "expected finite decimal")
    parts = value.as_tuple()
    if len(parts.digits) > 32 or not -18 <= parts.exponent <= 18:
        fail(path, "decimal precision or exponent limit exceeded")
    return value


def number(value: Any, path: str, minimum: int | Fraction = 0, maximum: int = MAX_NUMBER) -> Fraction:
    if type(value) not in (int, float, Decimal):
        fail(path, "expected finite number in the documented range")
    if type(value) is int:
        if not minimum <= value <= maximum:
            fail(path, "expected finite number in the documented range")
        return Fraction(value)
    try:
        decimal = checked_decimal(value if type(value) is Decimal else Decimal(str(value)), path)
    except (ValueError, InvalidOperation) as exc:
        if isinstance(exc, InputError):
            raise
        fail(path, "invalid decimal")
    exact = Fraction(decimal)
    if not minimum <= exact <= maximum:
        fail(path, "expected finite number in the documented range")
    return exact


def refs(ids: list[str], prefix: str) -> dict[str, str]:
    """Output ordinal aliases, not even syntactically valid supplied identifiers.

    The private input can be sorted locally to reconstruct this mapping.
    Nothing in this mapping is written or returned as a raw identifier.
    """
    return {identity: f"{prefix}_{i:04d}" for i, identity in enumerate(sorted(set(ids)), 1)}


def opt_int(value: Any, path: str) -> int | None:
    return None if value is None else integer(value, path)


def bounded_json(data: bytes) -> Any:
    """Decode JSON without duplicate keys, nonfinite constants or unbounded trees."""
    if len(data) > MAX_BYTES:
        fail("input", "byte limit exceeded")

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for name, value in items:
            if name in result:
                fail("input", "duplicate JSON key")
            result[name] = value
        return result

    def bad_constant(_: str) -> None:
        fail("input", "nonfinite JSON constant")

    def parse_integer(raw: str) -> int:
        if len(raw.lstrip("-")) > MAX_INTEGER_DIGITS:
            fail("input", "integer token digit limit exceeded")
        return int(raw)

    def parse_decimal(raw: str) -> Decimal:
        if len(raw) > 80:
            fail("input", "decimal token limit exceeded")
        try:
            return checked_decimal(Decimal(raw), "input")
        except InvalidOperation:
            fail("input", "invalid decimal")

    try:
        root = json.loads(data.decode("utf-8"), object_pairs_hook=pairs,
                          parse_constant=bad_constant, parse_float=parse_decimal, parse_int=parse_integer)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        if isinstance(exc, InputError):
            raise
        fail("input", "invalid UTF-8 JSON")
    stack = [(root, 1)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        if depth > MAX_JSON_DEPTH or count > MAX_JSON_VALUES:
            fail("input", "JSON depth or value limit exceeded")
        if isinstance(value, dict):
            stack.extend((x, depth + 1) for x in value.values())
        elif isinstance(value, list):
            stack.extend((x, depth + 1) for x in value)
    return root


def unique_ids(ids: list[str], path: str) -> None:
    if len(ids) != len(set(ids)):
        fail(path, "duplicate identifier")


INDEX_FIELDS = {
    "id", "relation_id", "method", "keys", "includes", "predicate_id", "options_id",
    "unique", "nulls_not_distinct", "constraint", "valid", "ready", "live",
    "definition_complete", "stats",
}
KEY_FIELDS = {"kind", "identity", "opclass_id", "collation_id", "order", "nulls"}
STATS_FIELDS = {"scans", "window_seconds", "aligned"}


def parse_index(value: Any, path: str) -> dict[str, Any]:
    item = obj(value, path, INDEX_FIELDS)
    idx = token(item["id"], path + ".id")
    relation = token(item["relation_id"], path + ".relation_id")
    method = choice(item["method"], path + ".method", METHODS)
    keys = seq(item["keys"], path + ".keys", 64)
    if not keys:
        fail(path + ".keys", "at least one key is required")
    signature_keys = []
    for i, raw in enumerate(keys):
        kp = f"{path}.keys[{i}]"
        key = obj(raw, kp, KEY_FIELDS)
        signature_keys.append((
            choice(key["kind"], kp + ".kind", {"column", "expression"}),
            token(key["identity"], kp + ".identity"),
            token(key["opclass_id"], kp + ".opclass_id"),
            optional_token(key["collation_id"], kp + ".collation_id"),
            choice(key["order"], kp + ".order", {"asc", "desc", "na"}),
            choice(key["nulls"], kp + ".nulls", {"first", "last", "na"}),
        ))
        if method == "btree" and ("na" in signature_keys[-1][-2:]):
            fail(kp, "btree keys need explicit order and null ordering")
    includes = [token(x, path + ".includes[]") for x in seq(item["includes"], path + ".includes", 64)]
    unique_ids(includes, path + ".includes")
    predicate = optional_token(item["predicate_id"], path + ".predicate_id")
    options = token(item["options_id"], path + ".options_id")
    unique = boolean(item["unique"], path + ".unique")
    nulls_equal = boolean(item["nulls_not_distinct"], path + ".nulls_not_distinct")
    if nulls_equal and not unique:
        fail(path, "nulls-not-distinct requires a unique index")
    constraint = choice(item["constraint"], path + ".constraint", {"none", "primary", "unique", "exclusion", "other", "unknown"})
    if constraint in {"primary", "unique"} and not unique:
        fail(path, "primary or unique constraint requires uniqueness")
    valid, ready, live, complete = (
        boolean(item[name], path + "." + name)
        for name in ("valid", "ready", "live", "definition_complete")
    )
    stats = obj(item["stats"], path + ".stats", STATS_FIELDS)
    scans = opt_int(stats["scans"], path + ".stats.scans")
    window = opt_int(stats["window_seconds"], path + ".stats.window_seconds")
    aligned = boolean(stats["aligned"], path + ".stats.aligned")
    signature = (relation, method, tuple(signature_keys), tuple(includes), predicate, options, unique, nulls_equal)
    reasons = []
    if method != "btree":
        reasons.append("unsupported_method")
    if not complete:
        reasons.append("definition_incomplete")
    if not (valid and ready and live):
        reasons.append("index_not_ready_valid_live")
    if constraint != "none":
        reasons.append("constraint_owned_or_unknown")
    return {
        "id": idx, "signature": signature, "reasons": reasons,
        "scans": scans, "window_seconds": window, "aligned": aligned,
    }


def evaluate_catalog(value: Any) -> dict[str, Any]:
    path = "catalog"
    cat = obj(value, path, {"server_major", "normalization", "min_window_seconds", "indexes"})
    major = integer(cat["server_major"], path + ".server_major", 11, 99)
    choice(cat["normalization"], path + ".normalization", {"opaque-catalog-v1"})
    minimum = integer(cat["min_window_seconds"], path + ".min_window_seconds", 1)
    raw_indexes = seq(cat["indexes"], "catalog.indexes", 1000)
    indexes = [parse_index(x, f"catalog.indexes[{i}]") for i, x in enumerate(raw_indexes)]
    if major < 15 and any(x["nulls_not_distinct"] for x in raw_indexes):
        fail(path, "nulls-not-distinct is not supported by the declared major version")
    unique_ids([x["id"] for x in indexes], "catalog.indexes")
    index_refs = refs([x["id"] for x in indexes], "index")
    groups = collections.defaultdict(list)
    for idx in indexes:
        groups[idx["signature"]].append(idx)
    duplicate_groups = []
    for members in groups.values():
        if len(members) < 2:
            continue
        reasons = sorted({reason for member in members for reason in member["reasons"]})
        duplicate_groups.append({
            "index_refs": sorted(index_refs[member["id"]] for member in members),
            "status": "unknown" if reasons else "candidate",
            "reason_codes": reasons or ["identical_declared_definition"],
        })
    duplicate_groups.sort(key=lambda x: x["index_refs"])
    unused = []
    for idx in sorted(indexes, key=lambda x: x["id"]):
        reasons = list(idx["reasons"])
        if idx["scans"] is None or idx["window_seconds"] is None or not idx["aligned"]:
            reasons.append("statistics_unknown_or_reset_unaligned")
        elif idx["window_seconds"] < minimum:
            reasons.append("observation_below_declared_minimum")
        elif idx["scans"] != 0:
            reasons.append("positive_scan_count")
        unused.append({
            "index_ref": index_refs[idx["id"]], "status": "unknown" if reasons else "candidate",
            "reason_codes": reasons or ["zero_scans_in_declared_window"],
            "scan_count": idx["scans"], "observation_seconds": idx["window_seconds"],
        })
    return {
        "server_major_reported": major,
        "indexes_examined": len(indexes), "min_window_seconds": minimum,
        "duplicate_definition_review": duplicate_groups, "zero_scan_review": unused,
        "limitations": [
            "No recommendation to create or delete an index.",
            "Equal projected definitions do not establish physical interchangeability.",
            "Zero recorded scans does not establish that an index is unnecessary.",
            "Missing-index recommendations require workload evidence and a separate isolated experiment.",
        ],
    }


def evaluate_plan(value: Any, position: int, plan_ref: str) -> dict[str, Any]:
    path = f"plans[{position}]"
    record = obj(value, path, {"id", "mode", "root", "divergence_ratio", "min_row_difference"})
    token(record["id"], path + ".id")
    mode = choice(record["mode"], path + ".mode", {"estimated", "observed"})
    ratio_threshold = number(record["divergence_ratio"], path + ".divergence_ratio", 1, 10**6)
    difference_threshold = number(record["min_row_difference"], path + ".min_row_difference", 1)
    nodes = []
    stack = [(record["root"], "0", path + ".root")]
    while stack:
        raw, address, np = stack.pop()
        if len(nodes) >= MAX_PLAN_NODES:
            fail(path, "plan node limit exceeded")
        node = obj(raw, np, {"Node Type", "Plan Rows", "Actual Rows", "Actual Loops", "Plans"})
        kind = choice(node["Node Type"], np + ".Node Type", NODE_TYPES)
        estimated = number(node["Plan Rows"], np + ".Plan Rows")
        actual = node["Actual Rows"]
        loops = node["Actual Loops"]
        if mode == "estimated" and (actual is not None or loops is not None):
            fail(np, "estimated plan cannot contain actual measurements")
        if (actual is None) != (loops is None):
            fail(np, "actual rows and loops must both be specified or both be null")
        if actual is not None:
            actual = number(actual, np + ".Actual Rows")
            loops = integer(loops, np + ".Actual Loops")
            if loops == 0 and actual != 0:
                fail(np, "unexecuted node cannot have nonzero actual rows")
        status = "unknown"
        multiplicative = None
        if actual is None:
            reason = "actual_rows_unavailable"
        elif loops == 0:
            reason = "node_not_executed"
        else:
            # Both Plan Rows and Actual Rows describe rows per execution of a node;
            # Actual Rows is averaged when the node executes several times.
            larger, smaller = max(actual, estimated), min(actual, estimated)
            diff = larger - smaller
            if smaller > 0:
                multiplicative = float(larger / smaller)
            exceeded = diff >= difference_threshold and (smaller == 0 or larger >= smaller * ratio_threshold)
            if exceeded:
                reason, status = "declared_row_estimate_threshold_exceeded", "candidate"
            else:
                reason, status = "declared_threshold_not_exceeded", "observed"
        nodes.append({
            "address": address, "node_type": kind, "estimated_rows_per_execution": float(estimated),
            "actual_rows_per_execution": float(actual) if actual is not None else None, "actual_loops": loops,
            "ratio": multiplicative, "status": status, "reason_code": reason,
        })
        children = seq(node["Plans"], np + ".Plans", 64)
        for i in range(len(children) - 1, -1, -1):
            stack.append((children[i], f"{address}.{i}", f"{np}.Plans[{i}]"))
    return {
        "plan_ref": plan_ref, "mode": mode, "declared_divergence_ratio": str(ratio_threshold),
        "declared_min_row_difference": str(difference_threshold), "nodes": nodes,
        "node_types": dict(sorted(collections.Counter(n["node_type"] for n in nodes).items())),
        "limitations": ["A scan or join type is an observation, not a diagnosis.",
                        "Estimate divergence is a review candidate, not proof of a slow query.",
                        "Reported measurements are not verified against a database."],
    }


def evaluate_trace(value: Any, position: int, trace_ref: str, route_ref: str) -> dict[str, Any]:
    path = f"traces[{position}]"
    trace = obj(value, path, {"id", "route_id", "context_id", "small_rows", "large_rows", "policy", "requests"})
    token(trace["id"], path + ".id")
    route = token(trace["route_id"], path + ".route_id")
    context = token(trace["context_id"], path + ".context_id")
    small, large = (integer(trace[k], path + "." + k, 1, 100_000) for k in ("small_rows", "large_rows"))
    if small >= large:
        fail(path, "large_rows must exceed small_rows")
    policy = obj(trace["policy"], path + ".policy", {"min_replicates", "min_row_delta", "min_large_calls", "min_growth_per_row"})
    replicates = integer(policy["min_replicates"], path + ".policy.min_replicates", 2, 16)
    min_delta = integer(policy["min_row_delta"], path + ".policy.min_row_delta", 1, 100_000)
    min_calls = integer(policy["min_large_calls"], path + ".policy.min_large_calls", 2, 2000)
    growth = number(policy["min_growth_per_row"], path + ".policy.min_growth_per_row", Fraction(1, 100), 100)
    requests = []
    invocation_ids = []
    invalid_context = False
    invalid_correlation = False
    incomplete = False
    for i, raw in enumerate(seq(trace["requests"], path + ".requests", 64)):
        rp = f"{path}.requests[{i}]"
        request = obj(raw, rp, {"id", "route_id", "context_id", "rows_returned", "complete", "success", "queries"})
        rid = token(request["id"], rp + ".id")
        rows = integer(request["rows_returned"], rp + ".rows_returned", 0, 100_000)
        rroute = token(request["route_id"], rp + ".route_id")
        rcontext = token(request["context_id"], rp + ".context_id")
        complete = boolean(request["complete"], rp + ".complete")
        success = boolean(request["success"], rp + ".success")
        invalid_context |= (rroute != route or rcontext != context or rows not in (small, large))
        incomplete |= not (complete and success)
        calls = collections.Counter()
        for j, raw_query in enumerate(seq(request["queries"], rp + ".queries", 2000)):
            qp = f"{rp}.queries[{j}]"
            query = obj(raw_query, qp, {"invocation_id", "request_id", "query_id"})
            invocation_ids.append(token(query["invocation_id"], qp + ".invocation_id"))
            invalid_correlation |= token(query["request_id"], qp + ".request_id") != rid
            calls[token(query["query_id"], qp + ".query_id")] += 1
        requests.append({"id": rid, "rows": rows, "calls": calls})
    unique_ids([r["id"] for r in requests], path + ".requests")
    unique_ids(invocation_ids, path + ".requests.queries")
    by_rows = {rows: [r for r in requests if r["rows"] == rows] for rows in (small, large)}
    reasons = []
    if incomplete:
        reasons.append("failed_or_incomplete_request")
    if invalid_context:
        reasons.append("route_context_or_row_count_mismatch")
    if invalid_correlation:
        reasons.append("request_correlation_mismatch")
    if not any(r["calls"] for r in requests):
        reasons.append("no_correlated_query_events")
    elif any(not r["calls"] for r in requests):
        reasons.append("query_events_absent_in_request")
    if large - small < min_delta:
        reasons.append("row_delta_below_policy")
    if any(len(v) < replicates for v in by_rows.values()):
        reasons.append("insufficient_replicates")
    base = {
        "trace_ref": trace_ref, "route_ref": route_ref,
        "declared_policy": {"min_replicates": replicates, "min_row_delta": min_delta,
                            "min_large_calls": min_calls, "min_growth_per_row": str(growth)},
        "small_rows": small, "large_rows": large,
        "small_request_count": len(by_rows[small]), "large_request_count": len(by_rows[large]),
        "limitations": ["Correlation is a producer assertion, not independently verified.",
                        "Growth is an N+1 review candidate, not proof of causation.",
                        "A threshold not exceeded does not establish absence of N+1."],
    }
    if reasons:
        return base | {"status": "unknown", "reason_codes": sorted(reasons), "query_reviews": []}
    query_ids = sorted({qid for request in requests for qid in request["calls"]})
    reviews = []
    query_refs = refs(query_ids, "query")
    for qid in query_ids:
        low = statistics.median(r["calls"][qid] for r in by_rows[small])
        high = statistics.median(r["calls"][qid] for r in by_rows[large])
        rate = (high - low) / (large - small)
        # Require every large sample to repeat the query above the minimum and
        # exceed the highest small-sample count by the declared proportional delta.
        min_high = min(r["calls"][qid] for r in by_rows[large])
        max_low = max(r["calls"][qid] for r in by_rows[small])
        conservative_delta = min_high - max_low
        candidate = min_high >= min_calls and conservative_delta >= growth * (large - small)
        reviews.append({
            "query_ref": query_refs[qid], "status": "candidate" if candidate else "observed",
            "small_median_calls": low, "large_median_calls": high,
            "median_growth_per_row": rate, "min_large_calls": min_high,
            "max_small_calls": max_low,
            "reason_code": "repeated_query_growth_threshold_exceeded" if candidate else "declared_threshold_not_exceeded",
        })
    medians = {str(rows): statistics.median(sum(r["calls"].values()) for r in by_rows[rows]) for rows in (small, large)}
    candidate_count = sum(r["status"] == "candidate" for r in reviews)
    return base | {
        "status": "candidate" if candidate_count else "observed",
        "reason_codes": ["query_growth_candidate"] if candidate_count else ["declared_threshold_not_exceeded"],
        "total_median_sql_calls_by_rows": medians, "query_reviews": reviews,
    }


def evaluate(value: Any) -> dict[str, Any]:
    root = obj(value, "input", {"schema_version", "source", "catalog", "plans", "traces"})
    integer(root["schema_version"], "schema_version", 1, 1)
    source = choice(root["source"], "source", {"synthetic", "recorded_redacted"})
    catalog = evaluate_catalog(root["catalog"])
    raw_plans = seq(root["plans"], "plans", 32)
    raw_traces = seq(root["traces"], "traces", 32)

    def get_identity(value: Any, field: str, path: str) -> str:
        if not isinstance(value, dict):
            fail(path, "expected object")
        return token(value.get(field), path + "." + field)

    plan_ids = [get_identity(x, "id", f"plans[{i}]") for i, x in enumerate(raw_plans)]
    trace_ids = [get_identity(x, "id", f"traces[{i}]") for i, x in enumerate(raw_traces)]
    route_ids = [get_identity(x, "route_id", f"traces[{i}]") for i, x in enumerate(raw_traces)]
    unique_ids(plan_ids, "plans")
    unique_ids(trace_ids, "traces")
    plan_refs, trace_refs, route_refs = refs(plan_ids, "plan"), refs(trace_ids, "trace"), refs(route_ids, "route")
    plans = [evaluate_plan(x, i, plan_refs[plan_ids[i]]) for i, x in enumerate(raw_plans)]
    traces = [evaluate_trace(x, i, trace_refs[trace_ids[i]], route_refs[route_ids[i]]) for i, x in enumerate(raw_traces)]
    return {
        "schema_version": 1, "source_reported": source, "evidence": "offline_projection_unverified",
        "catalog": catalog, "plans": plans, "traces": traces,
        "database_connected": False, "sql_executed": False, "database_mutated": False,
    }


def windows_local_path(value: str) -> None:
    """Reject explicit UNC, devices and alternate streams before any file access."""
    path = PureWindowsPath(value)
    if path.drive and not re.fullmatch(r"[A-Za-z]:", path.drive):
        fail("input", "unsupported Windows input path")
    if value.startswith(chr(92) * 2) or value.startswith("//"):
        fail("input", "unsupported Windows input path")
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    reserved |= {prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"}
    for component in path.parts:
        if component == path.anchor:
            continue
        base = component.split(".", 1)[0].rstrip(" .").upper()
        if ":" in component or base in reserved:
            fail("input", "unsupported Windows input device or stream")


def read_projection(path: Path) -> Any:
    """Read a bounded local regular file; not filesystem confinement."""
    if os.name == "nt":
        windows_local_path(str(path))
    initial = path.lstat()
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if not (stat.S_ISREG(initial.st_mode) and initial.st_size <= MAX_BYTES
            and not getattr(initial, "st_file_attributes", 0) & reparse):
        fail("input", "only a bounded regular file is accepted")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not (stat.S_ISREG(opened.st_mode) and opened.st_size <= MAX_BYTES
                and not getattr(opened, "st_file_attributes", 0) & reparse):
            fail("input", "only a bounded regular file is accepted")
        if (initial.st_dev, initial.st_ino) != (opened.st_dev, opened.st_ino):
            fail("input", "input file identity changed")
        return bounded_json(stream.read(MAX_BYTES + 1))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projection", type=Path, help="redacted JSON projection (not a DB connection)")
    args = parser.parse_args()
    try:
        result = evaluate(read_projection(args.projection))
        encoded = json.dumps(result, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False)
        if len(encoded.encode("ascii")) + 1 > MAX_OUTPUT_BYTES:
            fail("output", "byte limit exceeded")
    except InputError as exc:
        print(f"invalid projection: {exc}", file=sys.stderr)
        return 2
    except OSError:
        print("projection could not be read", file=sys.stderr)
        return 2
    print(encoded)
    return 0


if __name__ == "__main__":
    sys.exit(main())
